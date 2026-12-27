# 21 · 真实业务场景：限购、支付回调、部分退款、事件投递、限流（DB v4）

前面的阶段解决的是"一个请求内部不能出错"：整单事务、条件扣库存、幂等键。真实线上还有一类问题出在**请求之间**和**系统之间**：

- 同一个请求被重复发送很多次，甚至同时到达；
- 外部系统（支付渠道、下游服务）的通知会重复、会乱序、会迟到；
- 调用外部系统时进程可能崩溃，响应可能超时，但对方其实已经处理了；
- 流量高峰时，有人刷接口，有人双击，数据库只有一个写者。

这一阶段把这些情况都做成了可以复现的代码和测试。所有数据都是合成的，支付渠道是本地模拟的，不发任何网络请求。

| 场景 | 主要代码 | 测试 |
| --- | --- | --- |
| 秒杀每人限购 | [app/service.py](../app/service.py) 的 `_count_purchase` | `test_flash_sale_limit_holds_under_concurrency` 等 5 项 |
| 支付回调：签名、去重、乱序、取消后到账 | [app/payments.py](../app/payments.py) 的 `handle_webhook` | `test_webhook_*`、`test_cancel_and_capture_race_*` 等 8 项 |
| 部分退款：处理中、超时、崩溃接手 | [app/payments.py](../app/payments.py) 的 `create_refund` | `test_partial_refunds_*`、`test_timeout_*` 等 9 项 |
| 事务性 outbox：至少投递一次 | [app/outbox.py](../app/outbox.py) | `test_outbox_*`、`test_parallel_workers_*` 等 6 项 |
| 限流和过载保护 | [app/ratelimit.py](../app/ratelimit.py)、[app/main.py](../app/main.py) 中间件 | `test_token_bucket_*` 等 3 项 |
| 抢写锁退避 | [app/db.py](../app/db.py) 的 `_begin_immediate` | 原有 100 线程抢购测试 |
| 高峰压测 | [scripts/load_test.py](../scripts/load_test.py) | 结果见 [evidence/load-test.json](evidence/load-test.json) |

测试都在 [tests/test_realworld.py](../tests/test_realworld.py)。

---

## 1. 秒杀限购：不能先查再判断

**问题。** 商品每人限购 2 件。最直观的写法是：

```python
bought = SELECT SUM(quantity) FROM ... WHERE customer_id=?
if bought + quantity > limit: 拒绝
else: 下单
```

同一个顾客打开两个页面同时下单，两个请求都读到 `bought=0`，都通过检查，结果买了 4 件。这和"两个人抢最后一件"是同一类问题：**检查和修改之间有空隙**。

**做法。** 已购数量单独存一张计数表 `customer_product_purchases`，用一条带条件的 UPSERT 同时完成检查和修改：

```sql
INSERT INTO customer_product_purchases(customer_id, product_id, quantity) VALUES(?, ?, ?)
ON CONFLICT(customer_id, product_id)
DO UPDATE SET quantity = quantity + excluded.quantity
WHERE quantity + excluded.quantity <= ?   -- 限额
```

条件不满足时这条语句一行都不改，`rowcount` 是 0，整单回滚。这种写法在 PostgreSQL 里也成立：`ON CONFLICT ... DO UPDATE ... WHERE` 会锁住冲突行再判断条件。

**其他细节：**

- 限购写在商品上（`PUT /products/{id}/purchase-limit`），订单带可选的 `customer_id`。限购商品不带 `customer_id` 直接 422。
- 取消订单会把额度还回去；退款不还，因为现实里退货通常不恢复限购资格。
- 同一个幂等键换了顾客，返回 409。不带 `customer_id` 的老客户端，请求哈希的算法和 v3 完全一样，以前的重试结果不变。
- 限时预留流程没有顾客身份，放行会让限购被绕过，所以限购商品不能走预留。
- `/integrity` 新增核对：计数表必须等于"该顾客未取消订单里这件商品的数量之和"。

**测试里的场景：** 30 个线程同时以同一个顾客身份各买 1 件，限购 2，结果必须是正好 2 单成功、28 单 409；另一个顾客不受影响。

---

## 2. 支付回调：重复、乱序、迟到

支付渠道（支付宝、微信、Stripe 一类）通知"钱到了"的方式是回调我们的接口。它们的约定通常是：**没收到 2xx 就重试，所以同一条通知可能来很多次；不同通知之间不保证顺序。**

### 2.1 先确认回调是真的

回调接口不能用 API Key，因为渠道没有我们的 Key。改用 HMAC 签名：

- 渠道和我们共享一个密钥 `COMMERCE_WEBHOOK_SECRET`；
- 渠道发送 `X-Webhook-Timestamp` 和 `X-Webhook-Signature = HMAC-SHA256(密钥, "时间戳." + 原始请求体)`；
- 我们用同样方法算一遍，用 `hmac.compare_digest` 比较（防止按耗时猜签名）；
- 时间戳和现在相差超过 5 分钟就拒绝，防止有人截获一条旧回调反复重放。

签名要对**原始字节**算，不能先解析 JSON 再序列化，因为字段顺序和空格会变。没配置密钥时接口直接返回 503，而不是默默放行。

### 2.2 每种情况的处理

所有回调先按 `event_id` 查重：同一个 ID、内容相同，原样返回第一次的结果；内容不同，返回 409。然后：

| 情况 | 结果 | 为什么 |
| --- | --- | --- |
| 订单未付款，金额正确 | `CAPTURED`，写入 `order_payments` | 正常入账 |
| 订单已付款，又来一笔不同 ID 的付款 | `DUPLICATE_CAPTURE`，不入账，发 `payment.refund_required` 事件 | 顾客付了两次，多的那笔要退 |
| 金额和订单总额不一致 | `AMOUNT_MISMATCH`，不入账，发 `payment.review_required` | 不能自动猜哪边对 |
| 订单已取消，钱才到 | `CAPTURED_AFTER_CANCEL`，入账但状态为 `REFUND_REQUIRED` | 钱必须记下来，否则没有依据退回去 |
| 失败通知晚于成功通知到达 | `STALE_FAILURE`，忽略 | 不能把已付订单改回未付 |
| 失败通知，订单还没付款 | `FAILURE_RECORDED` | 只记录，订单保持待付款，顾客可以重新付 |
| 订单不存在 | 404，不落库 | 让渠道稍后重试 |

`payment_events` 表只能追加，触发器禁止修改和删除。

### 2.3 取消和到账同时发生

顾客点取消的同一刻，支付渠道的回调到了。两个请求都在 `BEGIN IMMEDIATE` 里执行，一定有先后：

- 取消在前：库存已返还，回调看到订单已取消，记为 `CAPTURED_AFTER_CANCEL`，等待退款；
- 回调在前：订单已付款，取消返回 409 `PAID_ORDER_REQUIRES_REFUND`。

两种结果都不丢钱、不丢货。测试把这个竞争跑 10 轮，每轮只接受这两种组合。

---

## 3. 部分退款：调用外部系统时怎么保证幂等

退款要调用支付渠道。这里有一个数据库事务解决不了的问题：**不能拿着数据库写锁去等网络**，而一旦把调用放到事务外，就会出现"我们这边没记下来，钱已经退了"或"记下来了，钱没退"的中间状态。

### 3.1 三步走

```text
事务 1：检查 → 预占退款额度 → 记一条 PENDING 退款并拿到租约（30 秒）→ 提交
事务外：调用渠道，幂等键 = 退款单号
事务 2：只有仍是 PENDING 才落定为 SUCCEEDED（退货入库）或 FAILED（还回额度）
```

关键点：

- **额度先占后用。** `order_payments.refunded_cents` 用条件更新累加：`WHERE refunded_cents + ? <= captured_cents`。10 个并发的部分退款，加起来也不会超过实付金额。
- **传给渠道的幂等键固定。** 无论重试多少次、谁来接手，都用同一个退款单号，渠道只会退一次钱。这依赖渠道支持幂等键（主流渠道都支持）。
- **落定只发生一次。** 事务 2 先检查状态还是不是 PENDING，所以两个处理者都调完渠道，也只有一个能落定。

### 3.2 每种故障怎么处理

| 故障 | 处理 | 返回 |
| --- | --- | --- |
| 同一请求在处理中又到了 | 租约未过期，不再调用渠道 | 409 `REFUND_IN_PROGRESS`，带 `Retry-After` |
| 渠道超时（不知道退没退） | 保持 PENDING，释放租约，**绝不能当成失败** | 202，客户端用原键重试 |
| 渠道已退款但响应丢了 | 同上；重试时渠道按幂等键返回原结果 | 202，重试后 200 |
| 渠道明确拒绝 | 落定 FAILED，退款额度还回去 | 200，`status=FAILED` |
| 提交事务 1 后进程崩溃 | 租约过期后，重试请求或补偿任务接手 | `POST /refunds/recover` |
| 同一幂等键换了金额 | 拒绝 | 409 `IDEMPOTENCY_CONFLICT` |

"超时不等于失败"是最容易写错的地方：如果超时就把额度还回去，顾客再发一次退款，钱就退了两次。

### 3.3 退货入库的规则

- 只有**已履约**的订单才能退货入库。未发货的订单要么整单取消，要么只退钱。否则"先退货入库，再取消订单"会把同一件货退两次。
- 每件商品累计退货数量不能超过购买数量。
- 退货入库写一条新类型的库存流水 `RETURN`。v4 迁移为此重建了 `stock_movements` 表（SQLite 不能修改 CHECK 约束），并恢复了只能追加的触发器。
- `/integrity` 新增两项核对：已退款金额等于 PENDING 和 SUCCEEDED 退款之和；退货数量不超过购买数量。

已付款的订单要先全额退款才能取消。

---

## 4. 事务性 outbox：订单成功了，消息不能丢

下单成功后要通知仓库、发短信、加积分。如果在事务提交后再直接调用下游：

- 提交后、调用前进程崩溃 → 订单有了，通知丢了；
- 先调用、再提交，提交失败 → 通知发了，订单却不存在。

**做法。** 业务事务里只多写一行 `outbox_events`，和订单一起提交或一起回滚。另一个投递进程（`app/outbox.py`）负责把事件送出去：

1. **领取用租约。** 一条 UPDATE 把一批到期事件标成"我的"（`lease_owner` 是一次性令牌，`lease_until` 是 30 秒后）。多个投递进程同时跑，不会领到同一条。
2. **写结果先核对令牌。** 投递进程卡住、租约过期、别的进程已经接手时，迟到的旧进程不能覆盖新状态（返回 `LOST_LEASE`）。
3. **失败指数退避。** 第 n 次失败后等 2×2^(n-1) 秒，封顶 300 秒，再乘 0.5～1 的随机系数，避免所有失败事件在同一秒一起重试。
4. **死信。** 失败 6 次进入 `DEAD`，等人工修好下游后用 `POST /outbox/{event_id}/requeue` 放回队列。
5. **下游去重。** 只能保证"至少一次"：送到了、还没标记 DELIVERED 时崩溃，下次会再送。所以下游（示例 `InboxConsumer`）要在同一个事务里"记录 event_id + 执行业务"，重复的直接跳过。两边合起来，效果上才是"只处理一次"。

事件 ID 由"事件类型 + 业务主键"决定（例如 `order.placed:<订单号>`），同一件事在 outbox 里最多一条。

---

## 5. 限流、过载保护和抢锁退避

**令牌桶限流。** 每个调用方（`X-Client-Id`，没有就用来源地址）一只桶，容量和补充速度用 `COMMERCE_RATE_LIMIT=容量/每秒补充` 配置。桶空了返回 429 和 `Retry-After`。只挡刷接口的人，不影响其他调用方；`/health` 不限流。调用方标识可以伪造，所以桶的数量有上限，满了先清掉已经回满的桶。

**写请求并发上限。** `COMMERCE_MAX_INFLIGHT_WRITES` 限制同时在处理的写请求数，超过直接返回 503 `OVERLOADED`。SQLite 同一时刻只有一个写者，让几百个请求排队，结果是每个都等到超时；不如早点告诉客户端"稍后再来"。读请求不受影响。

**抢写锁退避。** 原来 100 个线程同时 `BEGIN IMMEDIATE` 时，偶尔有请求等满 5 秒还抢不到锁（SQLite 的等待不保证公平），测试会随机失败。现在 BEGIN 失败时按随机抖动的指数退避重试，总时长不超过 15 秒。BEGIN 失败时事务里什么都还没做，所以重试是安全的。

**客户端也要配合。** 429 和 503 都是"可以重试"的信号，客户端应该按 `Retry-After` 加随机抖动，**用原来的幂等键**重试。压测脚本就是这样做的。

限流和并发上限都只在单个进程内生效。部署多个实例时，要把令牌桶放到 Redis 这类共享存储里。

---

## 6. 本机压测

```powershell
.\.venv\Scripts\python.exe -X utf8 -m scripts.load_test
.\.venv\Scripts\python.exe -X utf8 -m scripts.load_test --customers 600 --concurrency 96 --output runs\load.json
```

脚本会用随机端口真实启动服务（每人令牌桶 20/10，写并发上限 24），64 个并发线程依次跑 4 个场景，最后对账并排空 outbox。任何一条业务断言不成立就报错退出。

2026-12-14 本机结果（Windows，Python 3.10，单个 uvicorn 进程，完整输出见 [evidence/load-test.json](evidence/load-test.json)）：

| 场景 | 发送 | 结果 | 吞吐 / 延迟 |
| --- | --- | --- | --- |
| 秒杀限购：120 件库存，300 个顾客，20% 双击 | 655 个下单请求（含重试共 920 次） | 正好卖出 120 件，82 单；每人最多 2 件；542 次库存不足、4 次超限购 | 240 次/秒，p50 29 ms，p95 489 ms |
| 重试风暴：同一请求 | 500 次 | 只有 1 个订单，库存只扣 1 次 | 229 次/秒，p95 530 ms |
| 回调风暴：同一回调 500 次 + 20 笔重复付款 + 20 次迟到失败通知 | 540 次 | 只入账 1 次（3000 分）；20 笔记为重复付款 | 232 次/秒，p50 9 ms |
| 刷接口：一个调用方连发 300 次 | 300 次 | 275 次被 429；同时 10 个正常调用方全部 200 | — |
| 高峰后 | — | 对账健康；outbox 积压 105 条，全部投递，0 条死信 | — |

几百次 503 是写并发上限在主动削峰，客户端按原键重试后都完成了。p99 到秒级，是排队和退避的代价。

**这个数字说明什么，不说明什么：**

- 说明：在一个进程、一个 SQLite 文件、几百并发的压力下，**正确性**成立：没有超卖、没有超限购、没有重复下单、没有重复入账。
- 不说明：生产吞吐。SQLite 只有一个写者，吞吐的上限主要取决于磁盘和事务数。换成 PostgreSQL 多实例后，锁的行为不同（行锁、死锁、`SKIP LOCKED`），需要重新压测。

---

## 7. 边界

- 支付渠道是进程内模拟的，"渠道按幂等键去重"是假设，真实接入前要核对渠道文档。重启服务后模拟渠道的记录会清空。
- 限流和并发上限是单进程内存实现。
- 退货数量的检查依赖 SQLite 整个写事务持有锁；换成 PostgreSQL 需要先 `SELECT ... FOR UPDATE` 锁住订单行。
- outbox 投递是手动触发的（`POST /outbox/dispatch` 或 `python -m app.outbox`），没有常驻的后台进程。
- 没有真实账号体系：`customer_id` 由调用方传入，生产环境应该从登录态里取，不能信任请求体。
