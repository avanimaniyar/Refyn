from datetime import UTC, datetime, timedelta, timezone

from app.exports.report import score, timestamp


def test_report_formats_scores_without_hiding_small_changes():
    assert score(None) == "Unavailable"
    assert score(100) == "100.00%"
    assert score(99.8703) == "99.8703%"
    assert (
        score(0.00001, " percentage points", signed=True) == "+1e-05 percentage points"
    )
    assert (
        score(-0.055248, " percentage points", signed=True)
        == "-0.0552 percentage points"
    )


def test_report_timestamps_make_the_timezone_explicit():
    instant = datetime(2026, 12, 6, 17, 48, 37, tzinfo=UTC)
    assert timestamp(instant) == "06 Dec 2026, 17:48:37 UTC"
    local = instant.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert timestamp(local) == "06 Dec 2026, 23:18:37 UTC+05:30"
