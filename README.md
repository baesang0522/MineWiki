# MineWiki

MineWiki는 논문과 기술 뉴스를 원문 근거에 연결해 한국어 주간 리뷰와 개념 위키로 발행한다. 브라우저에서 [연구 자료실](index.html)을 열면 주차·유형·출처로 검색할 수 있다. [연구 맵](wiki/research-map.html)에서는 논문과 개념 사이의 관계를 선택해 근거와 상세 해설을 읽을 수 있다.

## 시작하기

Python 3.13과 `uv`를 사용한다. 저장소 루트에서 다음 명령으로 잠긴 의존성을 설치하고 위키를 빌드한다.

```bash
uv sync --locked
uv run --locked minewiki build
```

빌드는 `data/manifest.json`의 파일 해시를 검증하고 홈·검색, 개념·뉴스, 주간 표지와 논문 상세, 연구 맵을 오프라인으로 재생성한다.

## 주간 수집과 재개

```bash
uv run --locked minewiki update --no-open
```

1. 미완료 작업이 있으면 오래된 주차부터 재개한다. 새로 수집할 때는 최근 완료된 ISO 주까지 4주간의 후보에서 이미 처리한 논문을 제외한다. 특정 주차를 선택하려면 `--week YYYY-Www`를 붙인다.
2. 종료 코드 2이면 `.local/jobs/pending/YYYY-Www.json`에서 요청한 입력 경로와 해시를 확인한다. Codex가 선택한 논문의 원문을 읽고 한국어 분석, 개념·관계, 상세 가이드와 주간 종합을 작성한다. 인용문과 수치에는 섹션·줄 또는 쪽 위치를 붙인다.
3. 같은 주차의 기술 뉴스를 최대 3건 조사한다. 공식 발표와 독립적인 관심 근거를 구분해 기록한다. 선정이 0건이어도 조사 범위와 제외 사유를 담은 뉴스 응답을 작성한다.
4. 같은 `update` 명령을 다시 실행한다. 코드 1이면 진단에 표시된 입력을 수정한다. 코드 0이면 홈에서 주간 표지, 논문·뉴스·개념 링크를 확인한다. Python은 스키마, 입력 해시와 인용 근거를 검증하고 HTML을 발행한다. 해석 작성에는 현재 Codex 세션을 사용한다.

조사 기준, 응답 형식, 검증 항목과 결과 보고는 [주간 발행 지침](src/WEEKLY_OPERATIONS.md)에 정리돼 있다.

## 저장 위치

| 위치 | 내용 |
| --- | --- |
| `data/papers/`, `data/snapshots/` | 논문 카드, 섹션 분석, 상세 가이드, 공개 원문 세트, 가이드가 참조하는 개념 버전 |
| `data/processed_items.json`, `data/concepts.json`, `data/relations.json` | 처리 이력, 개념·별칭, 관계와 근거 |
| `data/news.json`, `data/news/`, `data/weeks/` | 뉴스와 출처, 주차별 선정·종합·발행 기록 |
| `index.html`, `wiki/` | 통합 검색, 주간 리뷰, 뉴스, 개념 위키, 연구 맵 |
| `.local/sources/`, `.local/jobs/`, `.local/logs/` | 비공개 원문과 정규화 문서, 대기·재개 입력, 실행 기록 |
| `.local/cache/` | HTTP 응답과 분석 캐시 |
| `config/`, `src/paper_review/resources/` | 수집 설정, 설치 패키지에 포함된 프롬프트·스키마 |

기존 사용자 체크아웃은 업데이트 전에 비공개 원문, 직접 편집한 내용과 미완료 작업의 백업·복구를 확인한다. 파일별 대조 및 이전 순서는 [로컬 자료 이전 절차](src/MIGRATION.md)를 따른다.

## 캐시 정리

`uv run --locked minewiki clean-cache`로 최근 완료 ISO 8주보다 오래된 HTTP 응답과 용량을 확인한다. 표시된 목록을 승인한 뒤 `uv run --locked minewiki clean-cache --apply --plan <확인값>`을 실행한다. 미완료 주간 작업이 있으면 정리를 보류한다. 원문과 검증 근거는 계속 보관한다.

## 개발 검증

```bash
uv run --locked ruff format --no-cache --check .
uv run --locked ruff check --no-cache .
uv run --locked mypy
uv run --locked pytest
uv run --locked minewiki build
```

오프라인 테스트는 고정 입력과 주입한 수집 응답을 사용한다. 발행 결과는 전체 체크아웃의 루트 구조, 내부 링크, 연구 맵, 검색과 함께 검사한다.
