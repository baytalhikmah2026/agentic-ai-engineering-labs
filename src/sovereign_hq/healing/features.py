"""A small feature store for carrier performance, and the steward that keeps it healthy.

Features are ready-made facts the agents and models read (a carrier's on-time share per day).
The steward fills days the daily job missed, widens a column when the source starts sending
decimals, deletes features older than their time-to-live, and flags carriers whose recent
features have drifted far from the training-time baseline.
"""

import random
import statistics
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

TABLE = "carrier_features"
WIDENING = {("INTEGER", "DOUBLE")}  # the only type change that can't lose information here
DRIFT_Z = 3.0  # a live mean more than 3 baseline standard deviations away counts as drift


class SchemaChangeRefused(RuntimeError):
    """The requested type change could lose information (for example DOUBLE -> INTEGER)."""


class DeliveryLog:
    """The raw source: what each carrier's deliveries looked like on a given day (simulated).

    The same carrier and day always give the same numbers. From `decimals_from` the source
    reports the on-time share with one decimal; from `storm_from` one carrier runs late.
    """

    def __init__(
        self,
        carriers: dict[str, dict[str, str]],
        decimals_from: date | None = None,
        storm_from: date | None = None,
        storm_carrier: str = "CAR-04",
    ) -> None:
        self.carriers = carriers
        self.decimals_from = decimals_from
        self.storm_from = storm_from
        self.storm_carrier = storm_carrier

    def rows(self, day: date) -> list[dict[str, Any]]:
        result = []
        for carrier_id, carrier in sorted(self.carriers.items()):
            rng = random.Random(f"{carrier_id}-{day.isoformat()}")
            on_time = float(carrier["on_time_pct"]) + rng.uniform(-3, 3)
            delay = round(rng.uniform(0.5, 3.0), 1)
            if self.storm_from and day >= self.storm_from and carrier_id == self.storm_carrier:
                on_time -= 25
                delay += 6
            decimals = self.decimals_from is not None and day >= self.decimals_from
            value = round(on_time, 1) if decimals else round(on_time)
            result.append(
                {"carrier_id": carrier_id, "day": day, "on_time_pct": value, "avg_delay_h": delay}
            )
        return result


@dataclass(frozen=True)
class Drift:
    carrier_id: str
    baseline_mean: float
    live_mean: float
    z: float

    @property
    def drifted(self) -> bool:
        return abs(self.z) > DRIFT_Z


class FeatureStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))
        self.con.execute(
            f"CREATE TABLE IF NOT EXISTS {TABLE} (carrier_id VARCHAR, day DATE, "
            "on_time_pct INTEGER, avg_delay_h DOUBLE, written_at TIMESTAMP)"
        )
        self.con.execute(
            "CREATE TABLE IF NOT EXISTS schema_log (version INTEGER, change VARCHAR, at TIMESTAMP)"
        )

    def close(self) -> None:
        self.con.close()

    def column_type(self, column: str) -> str:
        row = self.con.execute(
            "SELECT data_type FROM information_schema.columns WHERE table_name = ? "
            "AND column_name = ?",
            [TABLE, column],
        ).fetchone()
        return row[0] if row else ""

    def schema_version(self) -> int:
        count = self.con.execute("SELECT count(*) FROM schema_log").fetchone()
        return 1 + (count[0] if count else 0)

    def evolve(self, column: str, new_type: str) -> bool:
        """Widen a column in place (INTEGER -> DOUBLE) and log it; refuse narrowing."""
        old_type = self.column_type(column)
        if old_type == new_type:
            return False
        if (old_type, new_type) not in WIDENING:
            raise SchemaChangeRefused(f"{column}: {old_type} -> {new_type} could lose information")
        self.con.execute(f"ALTER TABLE {TABLE} ALTER COLUMN {column} TYPE {new_type}")
        change = f"{column} {old_type} -> {new_type}"
        self.con.execute(
            "INSERT INTO schema_log VALUES (?, ?, ?)",
            [self.schema_version(), change, datetime.now(UTC).replace(tzinfo=None)],
        )
        return True

    def write_day(self, day: date, rows: list[dict[str, Any]]) -> list[str]:
        """Replace one day's features; widen the schema first if the values need it."""
        changes = []
        needs_decimals = any(isinstance(row["on_time_pct"], float) for row in rows)
        if needs_decimals and self.evolve("on_time_pct", "DOUBLE"):
            changes.append("on_time_pct INTEGER -> DOUBLE")
        now = datetime.now(UTC).replace(tzinfo=None)
        self.con.execute(f"DELETE FROM {TABLE} WHERE day = ?", [day])
        self.con.executemany(
            f"INSERT INTO {TABLE} VALUES (?, ?, ?, ?, ?)",
            [
                [row["carrier_id"], day, row["on_time_pct"], row["avg_delay_h"], now]
                for row in rows
            ],
        )
        return changes

    def days(self) -> set[date]:
        return {row[0] for row in self.con.execute(f"SELECT DISTINCT day FROM {TABLE}").fetchall()}

    def missing_days(self, start: date, end: date) -> list[date]:
        """Days between start and end (both included) with no features at all."""
        present = self.days()
        every_day = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        return [day for day in every_day if day not in present]

    def backfill(self, log: DeliveryLog, start: date, end: date) -> list[date]:
        """Recompute the missing days from the raw source."""
        missing = self.missing_days(start, end)
        for day in missing:
            self.write_day(day, log.rows(day))
        return missing

    def purge(self, today: date, ttl_days: int) -> int:
        """Delete features older than their time-to-live; returns how many rows went."""
        limit = today - timedelta(days=ttl_days - 1)
        old = self.con.execute(f"SELECT count(*) FROM {TABLE} WHERE day < ?", [limit]).fetchone()
        self.con.execute(f"DELETE FROM {TABLE} WHERE day < ?", [limit])
        return old[0] if old else 0

    def values(self, carrier_id: str, start: date, end: date) -> list[float]:
        rows = self.con.execute(
            f"SELECT on_time_pct FROM {TABLE} WHERE carrier_id = ? AND day BETWEEN ? AND ? "
            "ORDER BY day",
            [carrier_id, start, end],
        ).fetchall()
        return [float(row[0]) for row in rows]

    def drift(self, carriers: list[str], today: date, live_days: int, ttl_days: int) -> list[Drift]:
        """Compare each carrier's last `live_days` with the older days still in the store."""
        live_start = today - timedelta(days=live_days - 1)
        base_start = today - timedelta(days=ttl_days - 1)
        report = []
        for carrier_id in carriers:
            baseline = self.values(carrier_id, base_start, live_start - timedelta(days=1))
            live = self.values(carrier_id, live_start, today)
            if len(baseline) < 2 or not live:
                continue
            spread = statistics.stdev(baseline) or 1.0
            base_mean, live_mean = statistics.fmean(baseline), statistics.fmean(live)
            report.append(Drift(carrier_id, base_mean, live_mean, (live_mean - base_mean) / spread))
        return report
