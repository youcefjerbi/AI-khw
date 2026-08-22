"""Dependency-free deficit history, divergence detection, and HTML rendering."""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from html import escape
from numbers import Real


@dataclass(frozen=True)
class NeedReading:
    """A need's current deficit and optional 0-100 urgency score."""

    deficit: float
    urgency: float | None = None


@dataclass(frozen=True)
class TrajectoryPoint:
    tick: int
    agent: str
    resource: str
    deficit: float
    delta: float | None
    urgency: float
    urgency_level: str
    growth_streak: int
    growing_for_two_ticks: bool


class DeficitDashboard:
    """Build per-agent, per-resource trajectories from complete tick snapshots."""

    def __init__(
        self,
        urgency_bands: tuple[float, float, float] = (20.0, 50.0, 80.0),
    ) -> None:
        medium, high, critical = urgency_bands
        if not 0 <= medium < high < critical:
            raise ValueError("urgency_bands must be non-negative and increasing")
        self._urgency_bands = urgency_bands
        self._ticks: list[int] = []
        self._series: dict[tuple[str, str], list[TrajectoryPoint]] = {}

    def add_tick(
        self,
        tick: int,
        needs: Mapping[
            str,
            Mapping[str, NeedReading | Real | Mapping[str, Real | None]],
        ],
    ) -> tuple[TrajectoryPoint, ...]:
        """Add one tick and return its calculated trajectory points."""

        if isinstance(tick, bool) or not isinstance(tick, int):
            raise TypeError("tick must be an integer")
        if self._ticks and tick <= self._ticks[-1]:
            raise ValueError("ticks must be added in strictly increasing order")

        readings = self._normalize_needs(needs)
        previous_tick = self._ticks[-1] if self._ticks else None
        points: list[TrajectoryPoint] = []

        for agent, resource, reading in readings:
            history = self._series.get((agent, resource), [])
            previous = history[-1] if history and history[-1].tick == previous_tick else None
            delta = reading.deficit - previous.deficit if previous else None
            streak = previous.growth_streak + 1 if delta is not None and delta > 0 else 0
            urgency = reading.deficit if reading.urgency is None else reading.urgency
            points.append(
                TrajectoryPoint(
                    tick=tick,
                    agent=agent,
                    resource=resource,
                    deficit=reading.deficit,
                    delta=delta,
                    urgency=urgency,
                    urgency_level=self._urgency_level(urgency),
                    growth_streak=streak,
                    growing_for_two_ticks=streak >= 2,
                )
            )

        self._ticks.append(tick)
        for point in points:
            self._series.setdefault((point.agent, point.resource), []).append(point)
        return tuple(points)

    @classmethod
    def from_ticks(
        cls,
        snapshots: Iterable[Mapping[str, object]],
        urgency_bands: tuple[float, float, float] = (20.0, 50.0, 80.0),
    ) -> "DeficitDashboard":
        dashboard = cls(urgency_bands=urgency_bands)
        for snapshot in snapshots:
            tick = snapshot.get("tick")
            needs = snapshot.get("needs")
            if isinstance(tick, bool) or not isinstance(tick, int):
                raise TypeError("each snapshot tick must be an integer")
            if not isinstance(needs, Mapping):
                raise TypeError("each snapshot needs value must be a mapping")
            dashboard.add_tick(tick, needs)
        return dashboard

    def history(self, agent: str, resource: str) -> tuple[TrajectoryPoint, ...]:
        return tuple(self._series.get((agent, resource), ()))

    def rows(self) -> tuple[TrajectoryPoint, ...]:
        return tuple(
            sorted(
                (point for history in self._series.values() for point in history),
                key=lambda point: (point.tick, point.agent, point.resource),
            )
        )

    def flagged_needs(self, tick: int | None = None) -> tuple[TrajectoryPoint, ...]:
        """Return needs growing for at least two consecutive ticks."""

        selected_tick = self._ticks[-1] if tick is None and self._ticks else tick
        return tuple(
            point
            for point in self.rows()
            if point.tick == selected_tick and point.growing_for_two_ticks
        )

    def to_dict(self) -> dict:
        return {
            "ticks": list(self._ticks),
            "rows": [asdict(point) for point in self.rows()],
            "flagged": [asdict(point) for point in self.flagged_needs()],
        }

    def render_html(self, title: str = "Deficit trajectory dashboard") -> str:
        rows = "\n".join(self._render_row(point) for point in self.rows())
        flagged = self.flagged_needs()
        noun = "need" if len(flagged) == 1 else "needs"
        alert = f"{len(flagged)} {noun} grew for 2+ consecutive ticks."
        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>
    :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
    body {{ max-width: 1100px; margin: 2rem auto; padding: 0 1rem; }}
    .alert {{ border-left: .4rem solid #d97706; padding: .8rem 1rem; background: #d9770618; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 1rem; }}
    th, td {{ padding: .55rem; border-bottom: 1px solid #8886; text-align: left; }}
    th {{ position: sticky; top: 0; background: Canvas; }}
    .flag {{ background: #dc262620; font-weight: 650; }}
    .delta-up, .urgency-critical {{ color: #dc2626; font-weight: 700; }}
    .delta-down {{ color: #15803d; }}
    .urgency-high {{ color: #d97706; font-weight: 650; }}
  </style>
</head>
<body>
  <h1>{escape(title)}</h1>
  <p class="alert">{escape(alert)}</p>
  <table>
    <thead>
      <tr><th>Tick</th><th>Agent</th><th>Resource</th><th>Deficit</th>
      <th>Delta</th><th>Urgency</th><th>Growth streak</th><th>Status</th></tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
</body>
</html>
"""

    def _normalize_needs(
        self,
        needs: Mapping[
            str,
            Mapping[str, NeedReading | Real | Mapping[str, Real | None]],
        ],
    ) -> list[tuple[str, str, NeedReading]]:
        normalized: list[tuple[str, str, NeedReading]] = []
        for agent, resources in needs.items():
            if not isinstance(agent, str) or not agent:
                raise ValueError("agent names must be non-empty strings")
            if not isinstance(resources, Mapping):
                raise TypeError(f"resources for agent {agent!r} must be a mapping")
            for resource, raw_reading in resources.items():
                if not isinstance(resource, str) or not resource:
                    raise ValueError("resource names must be non-empty strings")
                normalized.append((agent, resource, self._coerce_reading(raw_reading)))
        return sorted(normalized, key=lambda item: (item[0], item[1]))

    @staticmethod
    def _coerce_reading(
        raw_reading: NeedReading | Real | Mapping[str, Real | None],
    ) -> NeedReading:
        if isinstance(raw_reading, NeedReading):
            reading = raw_reading
        elif isinstance(raw_reading, Real) and not isinstance(raw_reading, bool):
            reading = NeedReading(float(raw_reading))
        elif isinstance(raw_reading, Mapping):
            if "deficit" not in raw_reading:
                raise ValueError("reading mappings must contain a deficit")
            deficit = raw_reading["deficit"]
            urgency = raw_reading.get("urgency")
            if (
                isinstance(deficit, bool)
                or not isinstance(deficit, Real)
                or isinstance(urgency, bool)
                or urgency is not None
                and not isinstance(urgency, Real)
            ):
                raise TypeError("deficit and urgency must be numbers")
            reading = NeedReading(
                float(deficit),
                None if urgency is None else float(urgency),
            )
        else:
            raise TypeError("readings must be numbers, NeedReading, or mappings")

        values = (reading.deficit, reading.urgency)
        if any(
            value is not None and (value < 0 or not math.isfinite(value))
            for value in values
        ):
            raise ValueError("deficit and urgency must be finite and non-negative")
        return reading

    def _urgency_level(self, urgency: float) -> str:
        medium, high, critical = self._urgency_bands
        if urgency >= critical:
            return "critical"
        if urgency >= high:
            return "high"
        if urgency >= medium:
            return "medium"
        return "low"

    @staticmethod
    def _render_row(point: TrajectoryPoint) -> str:
        row_class = ' class="flag"' if point.growing_for_two_ticks else ""
        if point.delta is None:
            delta = "—"
            delta_class = ""
        else:
            delta = f"{point.delta:+.2f}"
            delta_class = (
                "delta-up"
                if point.delta > 0
                else "delta-down"
                if point.delta < 0
                else ""
            )
        status = "FLAG: growing 2+ ticks" if point.growing_for_two_ticks else "—"
        return (
            f"      <tr{row_class}><td>{point.tick}</td>"
            f"<td>{escape(point.agent)}</td><td>{escape(point.resource)}</td>"
            f"<td>{point.deficit:.2f}</td><td class=\"{delta_class}\">{delta}</td>"
            f"<td class=\"urgency-{point.urgency_level}\">"
            f"{point.urgency:.2f} ({point.urgency_level})</td>"
            f"<td>{point.growth_streak}</td><td>{status}</td></tr>"
        )
