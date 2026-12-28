"""B: П4b не WARN-ит суточную смену (worked ≈ span + 1440), но ловит прочих рассогласований."""

from types import SimpleNamespace

from attendance.checks_p4 import check4_edited


def _row(worked, cin="08:01", cout="08:04", pairs=1):
    return SimpleNamespace(
        employee_id=1,
        day=18,
        cin=cin,
        cout=cout,
        worked=worked,
        worked_min=worked,
        pairs=pairs,
        source="decision:t",
        state="",
        tag="правка",
        span=3,
        span_min=3,
    )


def test_overnight_shift_no_warn():
    assert check4_edited([_row(1443)]) == []


def test_exact_day_no_warn():
    assert check4_edited([_row(1440, cin="05:02", cout="05:02")]) == []


def test_mismatch_still_warns():
    assert len(check4_edited([_row(60)])) == 1
