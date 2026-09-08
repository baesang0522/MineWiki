"""ISO-week sliding-window calculations."""

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class IsoWeekWindow:
    """Inclusive Monday-Sunday date range for consecutive completed ISO weeks."""

    reference_week: str
    start: date
    end: date
    weeks: tuple[str, ...]


def iso_week_label(value: date) -> str:
    """Return a date's ISO year and week in ``YYYY-Www`` form."""
    year, week, _ = value.isocalendar()
    return f"{year}-W{week:02d}"


def recent_completed_week(today: date | None = None) -> str:
    """Return the ISO week immediately before the week containing ``today``."""
    current = today or date.today()
    previous_sunday = current - timedelta(days=current.isoweekday())
    return iso_week_label(previous_sunday)


def parse_iso_week(value: str) -> date:
    """Return the Monday of a valid ``YYYY-Www`` label."""
    if len(value) != 8 or value[4:6] != "-W" or not (value[:4] + value[6:]).isdigit():
        raise ValueError("주차는 YYYY-Www 형식이어야 합니다 (예: 2026-W35).")
    try:
        return date.fromisocalendar(int(value[:4]), int(value[6:]), 1)
    except ValueError as exc:
        raise ValueError(f"존재하지 않는 ISO 주차입니다: {value}") from exc


def build_week_window(reference_week: str, window_weeks: int) -> IsoWeekWindow:
    """Build an inclusive sliding window ending at ``reference_week``."""
    if window_weeks < 1:
        raise ValueError("window_weeks는 양의 정수여야 합니다.")
    reference_monday = parse_iso_week(reference_week)
    start = reference_monday - timedelta(weeks=window_weeks - 1)
    weeks = tuple(iso_week_label(start + timedelta(weeks=index)) for index in range(window_weeks))
    return IsoWeekWindow(
        reference_week=reference_week,
        start=start,
        end=reference_monday + timedelta(days=6),
        weeks=weeks,
    )
