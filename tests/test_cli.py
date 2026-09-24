from datetime import date
from pathlib import Path

import pytest

from paper_review.cli import build_parser, main
from paper_review.weekly_pipeline import WeeklyPipelineResult
from paper_review.weeks import recent_completed_week


def test_recent_completed_week_crosses_iso_year() -> None:
    assert recent_completed_week(date(2027, 1, 1)) == "2026-W52"


def test_week_and_window_weeks_parse_and_validate() -> None:
    args = build_parser().parse_args(["--dry-run", "--week", "2026-W35", "--window-weeks", "4"])
    assert args.week == "2026-W35"
    assert args.window_weeks == 4
    analysis_args = build_parser().parse_args(["--analyze-paper", "2608.16157", "--no-open"])
    assert analysis_args.analyze_paper == "2608.16157"
    wiki_args = build_parser().parse_args(["--build-wiki", "2608.16157", "--no-open"])
    assert wiki_args.build_wiki == "2608.16157"

    with pytest.raises(SystemExit):
        build_parser().parse_args(["--dry-run", "--analyze-paper", "2608.16157"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--analyze-paper", "2608.16157", "--build-wiki", "2608.16157"])

    with pytest.raises(SystemExit):
        build_parser().parse_args(["--dry-run", "--week", "2026-W54"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--dry-run", "--window-weeks", "0"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--dry-run", "--window-weeks", "53"])


def test_no_argument_command_runs_full_weekly_pipeline(monkeypatch: object) -> None:
    called: list[tuple[str, int]] = []

    def fake_weekly(
        root: Path,
        settings: object,
        week: str,
        limit: int,
        window_weeks: int,
        *,
        resume: bool,
        no_open: bool,
    ) -> WeeklyPipelineResult:
        del root, settings, window_weeks
        assert not resume
        assert not no_open
        called.append((week, limit))
        return WeeklyPipelineResult(Path("report.html"), Path("run.json"), 5, True)

    monkeypatch.setattr("paper_review.cli.run_weekly", fake_weekly)  # type: ignore[attr-defined]
    assert main([]) == 0
    assert called and called[0][1] == 7
