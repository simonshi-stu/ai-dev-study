from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Sku = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z0-9][A-Z0-9_-]{0,39}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,80}$")]
# SQLite INTEGER and PostgreSQL BIGINT share the same signed 64-bit bound.
# Reject larger Python ints at the API boundary, before driver adaptation.
MAX_DB_INTEGER = (1 << 63) - 1
PositiveId = Annotated[int, Field(
    strict=True, gt=0, le=MAX_DB_INTEGER,
    json_schema_extra={"x-maximum-integer": str(MAX_DB_INTEGER)})]
Price = Annotated[int, Field(strict=True, ge=1, le=100000000)]
CustomerId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,64}$")]
Cents = Annotated[int, Field(strict=True, gt=0, le=1000000000000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductCreate(Input):
    sku: Sku
    name: Name
    price_cents: Price


class ProductUpdate(Input):
    name: Name
    price_cents: Price


class Adjustment(Input):
    delta: Annotated[int, Field(strict=True, ge=-1000000000, le=1000000000)]
    request_key: Key
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

    @model_validator(mode="after")
    def nonzero(self):
        if self.delta == 0:
            raise ValueError("库存调整量不能为零")
        return self


class OrderItem(Input):
    product_id: PositiveId
    quantity: Annotated[int, Field(strict=True, ge=1, le=10000)]


class OrderCreate(Input):
    request_key: Key
    items: list[OrderItem] = Field(min_length=1, max_length=50)
    # 可选。商品设置了每人限购时必填；旧客户端不传时行为与 v3 相同。
    customer_id: CustomerId | None = None

    @model_validator(mode="after")
    def unique_products(self):
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError("同一订单中商品不能重复，请先合并数量")
        return self


class ProductRead(BaseModel):
    id: int
    sku: str
    name: str
    price_cents: int
    active: Literal[0, 1]
    available: int
    per_customer_limit: int | None = None


class PurchaseLimitUpdate(Input):
    per_customer_limit: Annotated[int, Field(strict=True, ge=1, le=10000)] | None


class MovementRead(BaseModel):
    id: int
    product_id: int
    delta: int
    kind: Literal["ADJUST", "SALE", "CANCEL", "RETURN"]
    reference: str
    reason: str
    created_at: str


class OrderSummary(BaseModel):
    id: str
    status: Literal["PLACED", "CANCELLED", "FULFILLED"]
    total_cents: int
    created_at: str


class OrderItemRead(BaseModel):
    product_id: int
    quantity: int
    unit_price_cents: int


class OrderRead(OrderSummary):
    items: list[OrderItemRead]


class StockMismatch(BaseModel):
    product_id: int
    sku: str
    available: int | None
    ledger_available: int


class OrderMismatch(BaseModel):
    order_id: str
    total_cents: int
    item_total_cents: int
    item_count: int


class LedgerMismatch(BaseModel):
    order_id: str
    product_id: int
    kind: Literal["SALE", "CANCEL", "RETURN"]
    expected_delta: int | None
    actual_delta: int | None


class IntegrityRead(BaseModel):
    healthy: bool
    products_checked: int
    orders_checked: int
    stock_mismatch_count: int
    order_mismatch_count: int
    stock_mismatches: list[StockMismatch]
    order_mismatches: list[OrderMismatch]
    ledger_mismatch_count: int
    ledger_mismatches: list[LedgerMismatch]
    business_mismatch_count: int = 0
    business_mismatches: list["BusinessMismatch"] = []
    truncated: bool


class BusinessMismatch(BaseModel):
    check: Literal["PURCHASE_COUNTER", "REFUND_TOTAL", "RETURN_QUANTITY"]
    reference: str
    expected: int | None
    actual: int | None




class ReservationCreate(OrderItem):
    request_key: Key
    ttl_seconds: Annotated[int, Field(strict=True, ge=1, le=3600)] = 900


class SimulatedPayment(Input):
    event_id: Key
    amount_cents: Annotated[int, Field(strict=True, gt=0, le=1000000000000)]


class ReservationRead(BaseModel):
    id: str
    product_id: int
    quantity: int
    unit_price_cents: int
    ttl_seconds: int
    expires_at: int
    state: Literal["HELD", "PAID", "EXPIRED"]
    order_id: str | None


class PaymentReceipt(BaseModel):
    event_id: str
    reservation_id: str
    amount_cents: int
    outcome: Literal["PAID", "ALREADY_PAID", "LATE_PAYMENT"]
    order_id: str | None


class PaymentWebhook(Input):
    """支付渠道回调。真实渠道会重复投递、乱序投递，签名校验在路由层完成。"""
    event_id: Key
    order_id: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    type: Literal["PAYMENT_CAPTURED", "PAYMENT_FAILED"]
    amount_cents: Cents


class PaymentEventRead(BaseModel):
    event_id: str
    order_id: str
    event_type: str
    amount_cents: int
    outcome: Literal["CAPTURED", "DUPLICATE_CAPTURE", "CAPTURED_AFTER_CANCEL",
                     "AMOUNT_MISMATCH", "STALE_FAILURE", "FAILURE_RECORDED"]


class RefundItem(Input):
    product_id: PositiveId
    quantity: Annotated[int, Field(strict=True, ge=1, le=10000)]


class RefundCreate(Input):
    request_key: Key
    amount_cents: Cents
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    items: list[RefundItem] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def unique_products(self):
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError("同一退款中商品不能重复")
        return self


class RefundRead(BaseModel):
    id: str
    order_id: str
    amount_cents: int
    reason: str
    status: Literal["PENDING", "SUCCEEDED", "FAILED"]
    attempts: int
    failure_code: str | None
    items: list[RefundItem]


class PaymentRead(BaseModel):
    order_id: str
    status: Literal["CAPTURED", "REFUND_REQUIRED"]
    captured_cents: int
    refunded_cents: int
    captured_event_id: str


class OutboxDispatchResult(BaseModel):
    claimed: int
    delivered: int
    retried: int
    dead: int


class OutboxStats(BaseModel):
    pending: int
    delivered: int
    dead: int


IntegrityRead.model_rebuild()
