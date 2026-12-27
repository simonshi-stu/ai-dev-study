"""每个操作独立连接；所有写操作在一个明确的事务内完成。"""
from contextlib import contextmanager
from pathlib import Path
import random
import sqlite3
import time
from urllib.parse import quote

# 抢写锁的总时长上限（秒）。每次 BEGIN 内部还会再等 busy_timeout。
BEGIN_RETRY_SECONDS = 15.0

MIGRATIONS = (
    (1, Path(__file__).with_name("schema.sql")),
    (2, Path(__file__).with_name("migrations") / "002_history_guards.sql"),
    (3, Path(__file__).with_name("migrations") / "003_reservations.sql"),
    (4, Path(__file__).with_name("migrations") / "004_realworld.sql"),
)


class Database:
    def __init__(self, path, read_only=False):
        self.path = str(path)
        self.read_only = read_only
        self.begin_retry_seconds = BEGIN_RETRY_SECONDS

    def connect(self):
        if self.read_only:
            uri = "file:" + quote(Path(self.path).resolve().as_posix(), safe="/:") + "?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
            connection.execute("PRAGMA query_only=ON")
        else:
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def initialize(self, allow_upgrade=True):
        if self.read_only:
            raise RuntimeError("read-only databases cannot be initialized or migrated")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            latest = MIGRATIONS[-1][0]
            if version > latest:
                raise RuntimeError("数据库版本高于当前应用支持版本，请使用匹配版本的应用")
            if 0 < version < latest and not allow_upgrade:
                raise RuntimeError("已有数据库需要升级：先停止服务，执行 python -m app.migrate --apply")
            connection.execute("PRAGMA journal_mode=WAL")
            pending = [path.read_text(encoding="utf-8") for number, path in MIGRATIONS if number > version]
            if pending:
                try:
                    # executescript 自身会隐式提交已有事务，因此把 BEGIN/COMMIT 包进同一个脚本。
                    connection.executescript("BEGIN IMMEDIATE;\n" + "\n".join(pending)
                                             + f"\nPRAGMA user_version={latest};\nCOMMIT;")
                except BaseException:
                    connection.rollback()
                    raise

    @contextmanager
    def connection(self):
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def read_snapshot(self):
        """一次核对中的多条查询读取同一快照，并在连接级禁止写入。"""
        with self.connection() as connection:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def _begin_immediate(self, connection):
        """抢写锁失败时退避重试。

        BEGIN 失败时事务里还什么都没做，所以重试是安全的。SQLite 自带的 busy_timeout
        在大量线程同时排队时不保证公平，个别请求会一直抢不到；加随机抖动可以把
        同时醒来的请求错开。总等待时间有上限，超过就把繁忙交给调用方（HTTP 503）。
        """
        deadline = time.monotonic() + self.begin_retry_seconds
        delay = 0.005
        while True:
            try:
                connection.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                busy = (getattr(exc, "sqlite_errorcode", 0) & 0xFF) in (5, 6) or "locked" in str(exc).lower()
                if not busy or time.monotonic() >= deadline:
                    raise
                time.sleep(random.uniform(0, delay))
                delay = min(delay * 2, 0.2)

    @contextmanager
    def transaction(self):
        with self.connection() as connection:
            self._begin_immediate(connection)
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

