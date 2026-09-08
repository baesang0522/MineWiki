from datetime import date

from paper_review.weeks import build_week_window, recent_completed_week


def test_current_in_progress_week_is_excluded() -> None:
    assert date(2026, 9, 3).isocalendar()[:2] == (2026, 36)
    assert recent_completed_week(date(2026, 9, 3)) == "2026-W35"


def test_four_week_window_crosses_iso_year() -> None:
    window = build_week_window("2026-W01", 4)

    assert window.weeks == ("2025-W50", "2025-W51", "2025-W52", "2026-W01")
    assert window.start == date(2025, 12, 8)
    assert window.end == date(2026, 1, 4)
