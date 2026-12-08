"""工位登记：维护员在哪台终端、哪个工位签到，决定其能执行什么。"""

from __future__ import annotations

from .errors import NotCheckedInAtStation
from .model import Station, Terminal


class StationRegistry:
    def __init__(
        self,
        stations: list[Station],
        terminals: list[Terminal],
    ) -> None:
        self.stations = {s.station_id: s for s in stations}
        self.terminals = {t.terminal_id: t for t in terminals}

    def check_in(
        self, staff_id: str, station_id: str, terminal_id: str
    ) -> Station:
        station = self.stations[station_id]
        terminal = self.terminals[terminal_id]
        if terminal.station_id != station_id:
            raise NotCheckedInAtStation(
                f"终端 {terminal_id} 不属于工位 {station_id}"
            )
        station.checkins[staff_id] = terminal_id
        return station

    def require_context(
        self, staff_id: str, station_id: str, terminal_id: str
    ) -> tuple[Station, Terminal]:
        """返回 (工位, 终端)，并保证“人—工位—终端”三者登记一致。"""
        station = self.stations.get(station_id)
        if station is None:
            raise NotCheckedInAtStation(f"未知工位 {station_id}")
        terminal = self.terminals.get(terminal_id)
        if terminal is None:
            raise NotCheckedInAtStation(f"未知终端 {terminal_id}")
        if station.checked_in_terminal(staff_id) != terminal_id:
            raise NotCheckedInAtStation(
                f"维护员 {staff_id} 未在工位 {station_id} 的终端 {terminal_id} 登记当班"
            )
        if terminal.station_id != station_id:
            raise NotCheckedInAtStation(
                f"终端 {terminal_id} 与工位 {station_id} 不匹配"
            )
        return station, terminal
