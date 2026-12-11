"""Public command for fixture, Phase 2 extraction, and explicit Phase 3 analysis."""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from paper_review.analysis_pipeline import AnalysisPipelineError, run_analysis
from paper_review.config import AppSettings, SettingsError, load_settings
from paper_review.extraction_pipeline import ExtractionPipelineResult
from paper_review.identifiers import normalize_arxiv_id
from paper_review.llm.codex_artifact import CodexArtifactProvider
from paper_review.logging import configure_logging
from paper_review.models import ExtractionRunRecord, WeeklyPipelineRun
from paper_review.news_pipeline import run_news
from paper_review.pipeline import PipelineError, PipelineResult, run_dry_run
from paper_review.rendering.refresh import build_home, refresh_html
from paper_review.storage.archive import verify_data
from paper_review.storage.document_store import stable_path_slug
from paper_review.storage.http_cache import HttpResponseCache, cache_cutoff
from paper_review.storage.json_store import StorageError, load_model, resolve_in_workspace
from paper_review.storage.weekly_lock import weekly_lock
from paper_review.weekly_pipeline import (
    ACTION_REQUIRED_EXIT_CODE,
    ActionRequiredError,
    WeeklyPipelineError,
    WeeklyPipelineResult,
    run_weekly,
)
from paper_review.weeks import parse_iso_week, recent_completed_week
from paper_review.wiki_pipeline import WikiPipelineError, run_wiki


def parse_week(value: str) -> str:
    """Validate a CLI ISO week value, including year-specific week 53 validity."""
    try:
        parse_iso_week(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def positive_limit(value: str) -> int:
    """Parse a positive candidate limit for argparse."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit은 양의 정수여야 합니다.") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("limit은 양의 정수여야 합니다.")
    return parsed


def valid_window_weeks(value: str) -> int:
    """Parse an ISO-week window length supported by settings validation."""
    parsed = positive_limit(value)
    if parsed > 52:
        raise argparse.ArgumentTypeError("window-weeks는 52 이하여야 합니다.")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    """Build the single public command parser; no stage subcommands are exposed."""
    parser = argparse.ArgumentParser(
        prog="paper-review", description="개인용 LLM Research Radar와 Concept Wiki"
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=("update", "build", "clean-cache"),
        help="주간 작업 재개, 오프라인 빌드, 만료된 HTTP 캐시 점검",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--migrate-data", action="store_true", help="발행 자료와 근거를 data/에 보존")
    mode.add_argument(
        "--build-from-data", action="store_true", help="data/에서 발행 위키 전체 재생성"
    )
    mode.add_argument("--build-home", action="store_true", help="통합 홈과 검색 목록만 갱신")
    mode.add_argument("--dry-run", action="store_true", help="fixture만으로 Phase 0 흐름 실행")
    mode.add_argument(
        "--refresh-html", action="store_true", help="기존 주간 보고서·위키 화면만 갱신"
    )
    mode.add_argument(
        "--build-news", action="store_true", help="뉴스 artifact 검증·해설 HTML·개념 위키 반영"
    )
    mode.add_argument(
        "--analyze-paper",
        metavar="ARXIV_ID",
        help="캐시된 Phase 2 원문 한 편을 명시적으로 Phase 3 분석",
    )
    mode.add_argument(
        "--build-wiki",
        metavar="ARXIV_ID",
        help="검증된 FreeToken 분석으로 Phase 4 개념 위키 구축",
    )
    parser.add_argument("--week", type=parse_week, help="처리할 ISO 주차 (YYYY-Www)")
    parser.add_argument(
        "--window-weeks",
        type=valid_window_weeks,
        help="기준 주를 포함할 완료 ISO 주 수",
    )
    parser.add_argument("--limit", type=positive_limit, help="선정할 논문 수")
    parser.add_argument("--resume", action="store_true", help="기존 완료 추출 기록에서 재개")
    parser.add_argument("--no-open", action="store_true", help="완료 후 브라우저를 열지 않음")
    parser.add_argument("--apply", action="store_true", help="clean-cache에서 만료된 캐시 삭제")
    parser.add_argument("--plan", metavar="SHA256", help="clean-cache 조회에서 출력한 확인값")
    return parser


def clean_cache(root: Path, runs_path: Path, cache_path: Path, *, plan: str | None) -> None:
    """Report expired managed HTTP entries, deferring while any weekly run is incomplete."""
    with weekly_lock(root) as locked:
        pending = resolve_in_workspace(root, runs_path / "pending")
        if (
            not locked
            or any(pending.glob("*.json"))
            or any(
                load_model(resolve_in_workspace(root, p), WeeklyPipelineRun).status != "succeeded"
                for p in resolve_in_workspace(root, Path(".local/logs")).glob("????-W??.json")
                if not resolve_in_workspace(root, Path("data/weeks") / p.stem / "run.json").exists()
            )
            or any(
                not resolve_in_workspace(root, Path("data/weeks") / p.stem / "run.json").is_file()
                for step in ("preview", "extraction")
                for p in resolve_in_workspace(root, runs_path / step).glob("????-W??.json")
            )
        ):
            print("미완료 주간 실행 또는 다른 정리 명령이 있어 HTTP 캐시 정리를 보류했어.")
            return
        cache = resolve_in_workspace(root, cache_path)
        if (
            cache_path != Path(".local/cache/http")
            or cache != root / cache_path
            or cache.is_symlink()
        ):
            raise StorageError("정리 대상은 심볼릭 링크가 없는 .local/cache/http 경로여야 합니다")
        entries, token = HttpResponseCache(cache).prune(
            cache_cutoff(datetime.now(UTC)), approved_plan=plan
        )
    for files, size in entries:
        print(f"{', '.join(str(path.relative_to(root)) for path in files)}\t{size} bytes")
    action = "삭제" if plan is not None else "삭제 후보"
    print(f"HTTP 캐시 {action} {len(entries)}건, {sum(size for _, size in entries)} bytes")
    if plan is None:
        print(f"삭제 확인값: --plan {token}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run a fixture flow or real metadata preview without opening a browser."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command and any(
        (
            args.migrate_data,
            args.build_from_data,
            args.build_home,
            args.dry_run,
            args.refresh_html,
            args.build_news,
            args.analyze_paper,
            args.build_wiki,
        )
    ):
        parser.error("명령과 개별 실행 모드는 함께 사용할 수 없습니다")
    if (args.apply or args.plan is not None) and args.command != "clean-cache":
        parser.error("--apply와 --plan은 clean-cache에서만 사용할 수 있습니다")
    if args.apply != (args.plan is not None):
        parser.error("--apply와 조회한 확인값 --plan을 함께 지정해야 합니다")
    logger = configure_logging()
    root = Path.cwd().resolve()

    try:
        if args.migrate_data:
            from paper_review.storage.publication import migrate_data

            manifest = migrate_data(root, AppSettings())
            print(f"발행 파일 {len(manifest.files)}개를 보존했습니다.")
            if manifest.unavailable_documents:
                print(
                    f"백업 복구가 필요한 원문: {len(manifest.unavailable_documents)}편",
                    file=sys.stderr,
                )
            return 0
        settings = load_settings(resolve_in_workspace(root, Path("config/settings.yaml")))
        if args.command == "clean-cache":
            clean_cache(root, settings.paths.runs, settings.paths.http_cache, plan=args.plan)
            return 0
        week = args.week or recent_completed_week()
        limit = args.limit or settings.default_limit
        window_weeks = args.window_weeks or settings.default_window_weeks
        if args.command == "update":
            runs = resolve_in_workspace(root, settings.paths.runs)
            if not args.week:
                pending_weeks = {
                    p.stem
                    for p in resolve_in_workspace(root, runs / "pending").glob("????-W??.json")
                }
                pending_weeks.update(
                    p.stem
                    for p in resolve_in_workspace(root, runs / "extraction").glob("????-W??.json")
                    if not resolve_in_workspace(
                        root, Path("data/weeks") / p.stem / "run.json"
                    ).exists()
                )
                if pending_weeks:
                    week = min(pending_weeks)
                    parse_iso_week(week)
            previous = resolve_in_workspace(
                root, settings.paths.runs / "extraction" / f"{week}.json"
            )
            if previous.exists():
                extraction = load_model(previous, ExtractionRunRecord)
                limit = args.limit or extraction.requested_count
                window_weeks = args.window_weeks or len(extraction.window_weeks)
            else:
                publication = Path("weeks") / week / "publication.json"
                if resolve_in_workspace(root, Path("data") / publication).is_file():
                    verify_data(root).require(publication)
                    print(f"{week} 영구 데이터 검증 완료. HTML 재생성은 build를 실행해.")
                    return 0
        if args.build_home:
            build_home(root, settings)
            print(f"통합 홈을 갱신했습니다: {root / 'index.html'}")
            return 0
        if args.build_from_data or args.command == "build":
            count = refresh_html(root, settings)
            print(f"영구 데이터에서 발행 파일 {count}개를 생성했습니다.")
            return 0
        if args.refresh_html:
            print(f"기존 발행 파일 {refresh_html(root, settings)}개를 갱신했습니다.")
            return 0
        if args.build_news:
            path = run_news(root, settings, week)
            print(f"뉴스 해설과 개념 위키를 반영했습니다: {path}")
            return 0
        if args.resume:
            logger.info("resume_requested")
        mode = (
            "wiki"
            if args.build_wiki
            else (
                "analysis" if args.analyze_paper else ("dry_run" if args.dry_run else "extraction")
            )
        )
        logger.info(f"{mode}_started week={week} window_weeks={window_weeks} limit={limit}")
        if args.build_wiki:
            wiki_result = run_wiki(root, settings, week, args.build_wiki)
            logger.info(
                f"wiki_finished concepts={wiki_result.concept_count} "
                f"relations={wiki_result.relation_count} papers={wiki_result.paper_count}"
            )
            print(f"FreeToken 개념 위키를 구축했습니다 ({wiki_result.concept_count}개 개념).")
            print(f"위키: {wiki_result.index_path}")
            print(f"실행 기록: {wiki_result.run_path}")
            return 0
        if args.analyze_paper:
            if settings.analysis.provider != "codex_artifact":
                raise SettingsError("Phase 3 provider는 현재 codex_artifact만 지원합니다")
            arxiv_id = normalize_arxiv_id(args.analyze_paper)
            if arxiv_id is None:
                raise ValueError("--analyze-paper에는 유효한 arXiv ID가 필요합니다")
            stable_id = f"arxiv:{arxiv_id}"
            slug = stable_path_slug(stable_id)
            inputs = settings.paths.analysis_artifacts
            if not resolve_in_workspace(root, inputs / slug).exists():
                archive = verify_data(root)
                for name in ("paper-analysis.json", "section-analyses.json"):
                    archive.require(Path("papers") / slug / name)
                inputs = settings.paths.papers
            provider = CodexArtifactProvider(root, inputs, stable_id)
            analysis_result = run_analysis(
                root,
                settings,
                week,
                args.analyze_paper,
                provider,
            )
            logger.info(
                "analysis_finished "
                f"paper={analysis_result.analysis.stable_id} "
                f"cache_used={analysis_result.cache_used}"
            )
            print(f"{analysis_result.analysis.title} 구조화 분석을 완료했습니다.")
            print(f"보고서: {analysis_result.index_path}")
            print(f"실행 기록: {analysis_result.run_path}")
            return 0
        result: PipelineResult | ExtractionPipelineResult | WeeklyPipelineResult
        if args.dry_run:
            result = run_dry_run(root, settings, week, limit, window_weeks)
        else:
            weekly = (
                partial(run_weekly, require_news=True, reuse_extraction=True)
                if args.command == "update"
                else run_weekly
            )
            result = weekly(
                root,
                settings,
                week,
                limit,
                window_weeks,
                resume=args.resume,
                no_open=args.no_open,
            )
    except ActionRequiredError as exc:
        logger.warning(f"action_required manifest={exc.path}")
        print(f"작업 필요: {exc}", file=sys.stderr)
        return ACTION_REQUIRED_EXIT_CODE
    except (
        AnalysisPipelineError,
        WikiPipelineError,
        WeeklyPipelineError,
        SettingsError,
        StorageError,
        PipelineError,
        OSError,
        ValueError,
    ) as exc:
        logger.error(f"pipeline_failed error={exc}")
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    logger.info(f"pipeline_finished selected={result.selected_count} complete={result.complete}")
    print(f"{result.selected_count}건을 {'선택했습니다.' if args.dry_run else '처리했습니다.'}")
    print(f"보고서: {result.index_path}")
    print(f"실행 기록: {result.run_path}")
    if not result.complete:
        print(
            f"오류: 요청 {limit}건 중 {result.selected_count}건만 선정했습니다. "
            "실행 기록의 소스별 오류와 제외 사유를 확인하세요.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
