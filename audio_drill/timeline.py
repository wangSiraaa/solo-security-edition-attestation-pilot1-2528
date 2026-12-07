"""确定性逻辑时间线。

样件可用期、交班窗口、午夜缩短时限、早晨复验都按同一台逻辑时钟判定，
保证演练与测试可重复；不读取真实墙钟，避免结果随运行时间漂移。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8), name="Asia/Shanghai-drill")


def at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """构造演练用的 +08:00 逻辑时刻。"""

    return datetime(year, month, day, hour, minute, tzinfo=CST)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text)


@dataclass
class LogicalTimeline:
    current: datetime

    @classmethod
    def start(cls) -> "LogicalTimeline":
        # 晚班交班当日 2026-12-07 20:30（+08:00）。
        return cls(at(2026, 12, 7, 20, 30))

    def now(self) -> datetime:
        return self.current

    def advance(self, *, minutes: int = 0, hours: int = 0, days: int = 0) -> datetime:
        self.current += timedelta(minutes=minutes, hours=hours, days=days)
        return self.current

    def set(self, dt: datetime) -> datetime:
        self.current = dt
        return self.current
