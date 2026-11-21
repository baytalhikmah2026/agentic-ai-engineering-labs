"""Feature store steward: gaps backfilled, columns widened safely, old rows expired, drift shown."""

from datetime import date, timedelta

import pytest

from sovereign_hq.healing.features import DeliveryLog, FeatureStore, SchemaChangeRefused

CARRIERS = {"CAR-01": {"on_time_pct": "94"}, "CAR-04": {"on_time_pct": "90"}}
TODAY = date(2026, 12, 1)


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def test_gaps_are_backfilled_and_the_column_widens_for_decimals(tmp_path):
    store = FeatureStore(tmp_path / "features.duckdb")
    log = DeliveryLog(CARRIERS, decimals_from=ago(0))
    for days in (4, 2, 1):  # the job didn't run 3 days ago
        store.write_day(ago(days), log.rows(ago(days)))
    assert store.missing_days(ago(4), ago(1)) == [ago(3)]
    assert store.backfill(log, ago(4), ago(1)) == [ago(3)]
    assert store.column_type("on_time_pct") == "INTEGER" and store.schema_version() == 1
    assert store.write_day(TODAY, log.rows(TODAY)) == ["on_time_pct INTEGER -> DOUBLE"]
    assert store.column_type("on_time_pct") == "DOUBLE" and store.schema_version() == 2
    with pytest.raises(SchemaChangeRefused):
        store.evolve("on_time_pct", "INTEGER")  # narrowing could cut off the decimals
    store.close()


def test_old_rows_expire_and_the_stormy_carrier_drifts(tmp_path):
    store = FeatureStore(tmp_path / "features.duckdb")
    log = DeliveryLog(CARRIERS, storm_from=ago(6), storm_carrier="CAR-04")
    for days in range(20, -1, -1):
        store.write_day(ago(days), log.rows(ago(days)))
    assert store.purge(TODAY, ttl_days=14) == 7 * 2  # 7 days too old, 2 carriers each
    assert min(store.days()) == ago(13)
    report = {row.carrier_id: row for row in store.drift(sorted(CARRIERS), TODAY, 7, 14)}
    assert report["CAR-04"].drifted and report["CAR-04"].z < 0
    assert not report["CAR-01"].drifted
    store.close()
