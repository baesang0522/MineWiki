# Paper Review

개인용 Research Radar와 Concept Wiki다. 최근 완료된 ISO 주를 끝점으로
하는 기본 4주 창에서 공개 논문을 수집·선정·추출하고, Codex가 작성한 근거 기반 로컬 artifact를
검증해 다섯 편의 정적 주간 HTML과 개념 위키를 만든다. Python 실행 코드는 OpenAI API나
로컬 LLM을 호출하지 않는다.

## 통합 홈과 검색

저장소의 [연구 자료실](index.html)을 브라우저에서 열면 서버나 Codex 없이 최신 주간 리뷰,
전체 주차, 논문·개념·뉴스 상세 해설에 접근할 수 있다. 검색어와 주차·자료 유형·출처 필터를
함께 사용할 수 있다. 개념은 연결된 논문과 뉴스의 주차·출처로도 찾을 수 있다.

검색 결과의 ‘연구 맵’은 해당 자료의 주변 관계를 연다. 연구 맵에서 자료 유형·주차·주제를
좁히거나 노드를 선택해 다른 주차의 논문과 뉴스를 탐색할 수 있다. 실선은 검증된 관계,
점선은 제안된 관계다. 관계를 펼치면 저장된 근거가 보이고, ‘해설 전체 읽기’에서 브라우저의
뒤로 가기를 누르면 탐색하던 위치로 돌아온다.

주간 보고서, 위키, 뉴스를 발행하거나 HTML을 갱신하면 홈의 검색 목록도 함께 갱신된다.
기존 카탈로그와 발행된 HTML에서 홈만 다시 만들 때는 `uv run --locked paper-review --build-home`을 실행한다.

## 영구 데이터로 재생성

깨끗한 체크아웃에서 `uv run --locked minewiki build`를 실행하면
`data/manifest.json`의 SHA-256을 확인한 뒤 통합 홈과 검색, 주간 표지와 논문 상세,
뉴스와 `wiki/`의 개념 위키를 생성한다. 기존 `reports/` 주소를 유지하고 누락된 `knowledge/`
HTML 주소에서 새 위치로 연결한다. 실행에는 `data/`, 설정, 코드와 템플릿이 필요하다.
원문 캐시, 과거 HTML, 실행 기록이나 네트워크는 필요 없다.

기존 주간·뉴스 발행이 끝나면 `uv run --locked paper-review --migrate-data`로 발행본을 갱신한다.
같은 입력은 같은 manifest를 만들고 바뀐 파일만 반영한다. 이전 경로와 실행 이력은 보존한다.
원문 세트가 없는 논문 ID는 manifest의 `unavailable_documents`에서 확인할 수 있다.

| 레코드와 안정 ID | 기존 입력 | 영구 데이터와 파생 필드 |
| --- | --- | --- |
| 논문 · stable ID, DOI, arXiv ID | `catalog/papers/<slug>.json`, `analysis/<slug>/`, `cache/documents/<slug>/` | `data/papers/<slug>/`에 카드, 배치별 근거, 분석, 개념 보강, 상세 가이드를 원래 바이트로 보존한다. 확보한 원문·manifest·정규화 문서는 같은 폴더의 `document/`에 둔다. slug는 기존 stable ID에서 계산한다. |
| 발행 목록 · 기존 상세 URL | `catalog/processed_items.json` | `data/processed_items.json`에 처리 주차, 서지 정보와 상세 URL을 보존한다. 검색어·출처 필터·최근 항목은 빌드 시 계산한다. |
| 개념과 관계 · slug, 방향 있는 endpoint와 관계 타입 | `catalog/{concepts,relations}.json` | `data/{concepts,relations}.json`에 별칭, 설명, 근거, 검증 상태를 보존한다. 개념 페이지와 연구 맵은 파생물이다. |
| 뉴스 · 기존 ID와 앵커 | `catalog/news.json`, `analysis/news/`, 주차별 `news.json` | `data/news.json`, `data/news/`, `data/weeks/<week>/news.json`에 레코드, 원문 스냅샷과 발췌 근거를 보존한다. |
| 주간 발행 · ISO 주차 | `analysis/weeks/<week>/`, 완료 기록, 기존 표지 | `data/weeks/<week>/`에 종합·관계 판단과 `publication.json`을 둔다. 주차 범위, 선정 순서, 출처, 추출 경고로 표지를 다시 그린다. 새 발행은 이 입력을 직접 기록한다. |

상세 가이드가 참조하는 개념 버전만 `data/snapshots/<sha256>.json`에 한 번씩 보존한다.
원래 JSON의 공백과 개행도 해시에 포함된다. 이전 카탈로그를 갱신해도 잠긴 버전은 유지한다.
W38 가이드 5편의 스냅샷은 후속 스냅샷 `40c364e0…`에서 나중에 추가된
`confidence-calibration`과 `output-schema-constraints`를 제외해 복구했다.
복구 바이트의 SHA-256은 가이드에 기록된 `c3cd25e07276fa2262d0034750988875206814db779eb3623269aae82d06c8c0`와 일치한다.

## 준비와 실행

Python 3.13은 `.python-version`에 고정되어 있고 의존성과 잠금 파일은 `uv`로 관리한다.

```bash
uv sync
uv run --locked minewiki update --no-open
uv run --locked minewiki build
uv run paper-review --dry-run --week 2026-W35 --window-weeks 4 --no-open
uv run paper-review --no-open
uv run paper-review --week 2026-W35 --resume --no-open
uv run paper-review --analyze-paper 2608.16157 --no-open
uv run paper-review --build-wiki 2608.16157 --no-open
```

`minewiki update`는 미완료 주차를 먼저 찾고 완료된 추출 결과와 실행 당시 편수·윈도우를 재사용한다. `--week`를 주면 그 주차만 실행한다. `minewiki build`는 보존된 `data/`와 템플릿으로 오프라인 HTML을 다시 만든다. 기존 `paper-review`와 개별 옵션도 사용할 수 있다. `--dry-run`은 네트워크 없이 fixture로 실행한다.

종료 코드 2는 원문 해석이 필요한 상태다. `runs/pending/YYYY-Www.json`의 경로에 응답을 쓰고 같은 명령을 실행한다. 새 논문의 첫 응답은 `schemas/weekly_paper.json`에 정의된 배치 해설, 분석, 카드의 의미 필드, 개념 제안이다. Python이 기존 네 JSON 형식으로 변환하고 원문 근거가 있는 결과·한계에서 생략된 카드 값을 채운다. 이미 분리된 artifact가 있는 논문은 원래 경로와 형식을 사용한다.

다음 pending에는 상세 가이드가 참조할 입력 SHA, 기존 개념 별칭, 논문 관계 후보와 일치 이유가 들어간다. 후보가 0개이면 빈 관계 파일을 자동 생성한다. 관계 판단이 끝나면 주간 종합의 입력 해시가 정해진다. 기술 동향은 조사 결과가 0건이어도 빈 뉴스 artifact가 필요하다. 검증 오류는 코드 1이며 입력을 보정한 뒤 재실행한다. 주간 전체가 유효하면 위키를 한 번 렌더링하고 변경된 파일과 영구 데이터를 반영한다.

기본 기준 주는 진행 중인 현재 주를 제외한 최근 완료 ISO 주다. `--week YYYY-Www`는 창의
끝점이고 `--window-weeks`는 창 길이다.

`--analyze-paper`는 현재 Codex 세션이 작성해 `analysis/<safe-id>/`에 둔 구조화 artifact를
검증하고 HTML로 저장한다. Phase 3에서는 선택된 임의의 유효한 arXiv ID를 처리할 수 있으며
분석 전 Phase 2 품질 검증을 다시 통과해야
한다. OpenAI API, API 키, 별도 SDK 호출은 사용하지 않는다.

`--build-wiki`는 해당 논문의 검증된 Phase 3 artifact와 원문을 다시
검사한 뒤 `concept-enrichment.json`을 개념·관계 catalog와 `knowledge/` 정적 HTML에 원자적으로
반영한다. `--dry-run`, `--analyze-paper`, `--build-wiki`는 서로 배타적이며 이 명령들은
외부 모델을 호출하지 않는다.

## Phase 5.2 정식 학습용 상세 양식

W35 다섯 논문은 모두 `analysis/<safe-id>/study-guide.json`의 canonical 상세 양식을 사용한다.
시스템, 모델·알고리즘, agent harness, 이론·문헌 분석, research agenda 유형에 따라 방법 또는
논증과 evidence 구조를 달리하며, 기존 한 문장 요약은 각 상세 페이지의 30초 요약으로만
사용한다. 기본 및 `--resume` 주간 실행은 이 artifact 다섯 개를 모두 검증한 뒤 기존 정식 URL의
HTML을 staging에서 교체한다.

`paper_supported`, `synthesis`, `model_background`, `illustrative_example`을 텍스트와 색상으로
구분하고 앞의 두 유형에는 원문 `EvidenceReference`를 의무화한다. 원문 reference는 substring
검증용 raw 값으로 유지하지만 HTML에는 별도 display formatter가 정리한 섹션명과 짧은 excerpt만
표시한다. 문서·분석·paper card·concept catalog SHA, 위치, 수치와 유형별 coverage가 맞지 않으면
정식 렌더링 전에 실패한다. Python 실행 코드는 외부 API나 모델을 호출하지 않는다.

## Phase 3 구조화 분석

현재 Codex 세션이 `document.json`을 읽어 `section-analyses.json`과
`paper-analysis.json`을 작성한다. 실행 코드는 이 파일을 Pydantic과 JSON Schema로 읽고
원문 근거를 결정적으로 검증할 뿐, 자체적으로 LLM을 호출하지 않는다. 실행 기록에는 이를
`codex_artifact` / `codex-session`으로 명시하고 API token usage는 0으로 남긴다. 이 0은 Python
프로그램이 사용한 외부 API token이 0이라는 뜻이며, 현재 Codex 세션 자체의 사용량 측정값은
아니다.

## Phase 4 개념 위키

현재 Codex 세션이 Phase 3 분석과 `document.json`의 원문 근거를 읽어
`analysis/arxiv-2608.16157-30bf922dbb/concept-enrichment.json`을 작성한다. Python은 Pydantic
모델과 `schemas/concept_enrichment.json` 경계를 적용하고 analysis SHA, 근거 excerpt·섹션·줄
범위를 재검증한다. 검증이 끝나기 전에는 어떤 catalog도 변경하지 않는다.

개념명과 명시적 alias는 Unicode NFKC·casefold·구두점/공백 정규화 exact key로만 병합한다.
fuzzy 유사도는 자동 병합하지 않으며 여러 기존 slug와 충돌하면 해당 항목을 review 경고로
건너뛴다. 기존 레코드의 사람이 작성한 본문과 verified 상태는 보존하고 alias, source,
paper link만 집합처럼 병합한다.

Phase 4.1에서는 FreeToken baseline을 `llama.cpp`, `Ollama`, `KTransformers`, `MoE-Infinity`로
원문 근거에 맞췄고, Python에 있던 과학 메타데이터 상수를 `paper-card-input.json`으로 옮겼다.
개념 생성 시각은 실제 최초 생성 시각을 기록하고 재실행에서 보존하며, 실제 바이트가 달라질
때만 갱신 시각과 changed-files가 변한다. MoE serving과 semantic caching의 강한 prerequisite는
제거했고 bandwidth 관계는 FreeToken의 expert-miss 실행 맥락으로 좁혔다.

### 연구 그래프

[연구 맵](knowledge/research-map.html)에서 서로 다른 주차의 논문과 연결 근거를 볼 수 있다.
위키·뉴스·주간 발행과 `--build-from-data`는 [그래프 JSON](knowledge/graph.json)을 함께 만든다.
빌드는 전체 논문 카드와 개념·뉴스·관계 카탈로그만 대조한다. 기존 주간 후보 목록과 분석 해시는 유지한다.

- `nodes`의 키는 종류와 기존 ID의 조합이다. 예를 들어 `paper:arxiv:…`는 논문, `concept:<slug>`는 개념이다. `path`는 저장소 루트 기준 상세 주소다.
- 주제 태그는 `topic`, 검증된 논문 도입 관계가 있는 개념은 `technique`, 그 밖의 개념과 검토된 상위 개념은 `common_concept`로 분류한다. 두 개념 설명을 검토해 세부 기법이 어느 개념의 특수한 경우인지 확인하면 카탈로그에 `narrower_than` 방향과 판단 이유를 기록한다. `prerequisite_of`는 학습 순서를 뜻한다.
- 그래프는 기존 slug를 우선하고, 이전 이름이나 명시적 별칭은 일치하는 개념이 하나일 때 해석한다. 여러 slug에 걸친 별칭, 끊어진 참조, 검증 근거가 빠진 관계는 `warnings`에서 확인할 수 있다.
- 같은 주차에는 기존 검토 결과를 사용한다. 다른 주차끼리는 DOI·arXiv 식별자, 양쪽 논문의 검증된 공통 개념, 근거가 붙은 문제·과제·방법·구성요소·데이터셋의 정확한 일치로 후보를 만든다. 이미 검토된 논문 쌍에는 기존 관계가 우선한다. 자동 연결은 `suggested`로 표시한다.
- `edges`의 `reason`은 생성 이유, `sources`는 해당 레코드와 필드, 값 또는 원문 발췌 위치다. 뉴스는 편집된 논문 ID와 개념 해설을 사용하며, 인용이 있으면 스냅샷 경로와 원본 URL을 함께 내보낸다. 영구 데이터만 복원한 경우 뉴스 스냅샷은 `data/news/`에 있다.

## Phase 5 주간 완료와 복구

W37부터 새 논문에도 공통 상세 가이드 검증을 적용한다. 원문 근거·입력 SHA·수치와
링크 검증, 주요 절 7개 이상, 한국어 해설 4,500자 이상 및 방법 단계별 설명 깊이를
요구하며, W35의 논문별 추가 coverage 규칙도 유지한다. 개념 카탈로그를 갱신할 때에는
이전 내용을 `catalog/snapshots/<sha256>.json`에 보존하여 기존 가이드의 입력 해시를
검증할 수 있게 한다. 주간 재실행은 다른 주차의 논문 관계를 보존하고 전체 카탈로그를
기준으로 관계 endpoint를 확인한다.

W35의 다섯 논문에는 `section-analyses.json`, `paper-analysis.json`,
`paper-card-input.json`, `concept-enrichment.json`이 각각 존재한다. paper analysis의 모든 핵심
정량 주장과 scientific paper-card 필드는 원문 section·line excerpt를 가져야 하며, card와 concept
artifact는 analysis SHA에 묶인다. extraction SHA, parser/prompt/schema 또는 artifact 내용이
달라지면 검증 해시가 달라져 해당 하위 결과를 그대로 재사용하지 않는다.

주간 run record의 각 단계에는 상태, 입출력 SHA와 해당하는 cache/artifact 경로를 기록한다.
렌더링과 processed catalog는 임시 staging에서 먼저 검증한 뒤 성공 시 반영한다. 여러 파일을
파일시스템 차원의 단일 원자 transaction으로 과장하지 않으며, commit 중간 실패 시 기존 파일을
복원하는 best-effort rollback을 사용한다. `--no-open`이면 opener를 호출하지 않고, 생략하면
최종 `reports/YYYY-Www/index.html`을 기본 브라우저로 연다.

본문은 정상 섹션을 자르지 않는 24,000자 배치로 구성하고, 긴 단일 섹션만 문단 경계로 나눈다.
References는 별도 6,000자로 제한하며 Appendix는 기본 제외한다. 핵심 실험·한계 때문에 필요할
때만 `appendix_character_limit`을 명시적으로 올린다. 섹션 분석 뒤에는 그 구조화 결과만 종합
결과를 이용해 최종 분석을 작성하며 원문 순서와 위치를 유지한다.

최종 주장에는 원문 형식, 섹션 순서·제목, 줄/페이지 범위, 짧은 excerpt, 신뢰도와 이유가
붙는다. Python 검증기는 위치와 excerpt를 원문에 대조하고, 핵심 기여·결과·한계의 근거 및
정량 주장의 숫자·단위를 검사한다. 실패하면 성공 캐시를 만들지 않으며 Codex가 오류 목록을 보고
artifact를 수동 보정한 뒤 다시 검증한다.
저자 주장, 측정 결과, 모델 해석과 `paper_supported`/`model_background`를 별도로 보존한다.

성공 캐시는 `cache/analysis/<safe-id>/<analysis-key>/`에 원자적으로 쓰며 문서 SHA, parser,
배칭, 프롬프트+Schema 해시, Codex artifact 해시가 바뀌면 무효화된다. 사용자 HTML은
`reports/analysis/<week>/index.html`과 `papers/<safe-id>.html`, 실행 기록은
`runs/analysis/<week>.json`에 생성된다. 이 경로들은 로컬 생성물이므로 Git에서 제외한다.

## 실제 소스와 접근 방식

- Hugging Face Papers: 공식 `huggingface_hub.HfApi.list_daily_papers`를 주마다
  `sort="trending"`, `token=False`로 호출한다. HTML은 파싱하지 않으며 주별 순위와 등장 주를
  모두 보존한다.
- Google Research: 공식 Publications의 서버 렌더링 목록과 상세 페이지를 최소 파싱한다.
  Research Area는 `category`, Team은 `team`, 최신순은 `sort=-publication__year`로 구분하며
  기본 영역은 Machine Intelligence, NLP, Machine Perception, Data Mining and Modeling이다.
- Google DeepMind: 정확한 게시일이 창 안이면 분야나 태그 유무와 관계없이 포함한다. 상세
  페이지의 JSON-LD `ScholarlyArticle`을 우선하고 meta/HTML을 fallback으로 사용하며, 태그는
  선택 조건이 아닌 메타데이터로만 보존한다.
- arXiv: ID를 묶어 공식 Atom API로 검증·보강하고, 세 기본 소스로 5편을 채우지 못할 때만
  `cs.CL`, `cs.AI`, `cs.LG` 날짜 범위 후보를 fallback으로 사용한다. 미캐시 배치 사이에는
  3초 간격을 둔다.
- OpenAlex: DOI OR 필터를 최대 100개 이하 설정 청크로 요청해 Work ID, 날짜, 인용수,
  primary/OA 위치를 붙인다. 인용수는 정렬에 쓰지 않고 조회 시각과 함께 표시한다.

Google 공식 페이지의 정확한 날짜 → arXiv 최초 제출일 → OpenAlex 공개일 순으로 날짜를
선택한다. 끝까지 일 단위 날짜를 확인하지 못한 후보는 제외한다. DOI, arXiv ID, canonical URL
중 하나라도 겹치는 후보는 union-find로 전이적으로 다시 병합하며 모든 발견 출처를 남긴다.

## 선정과 설정 검증

기본 설정은 `7 = Hugging Face 5 + Google Research 1 + Google DeepMind 1`이다. 각 소스
정렬과 할당을 먼저 적용하고, 부족분은 게시일 → 소스 우선순위 → 소스 내부 순서 → 안정
식별자 순의 통합 풀로 채운다. 관심도 점수나 가중치는 없다.

- 설정의 `source_quotas` 합계가 `default_limit`보다 크면 설정 오류다.
- 실행 시 `--limit`이 할당량 합계보다 작으면 수정 방법을 포함한 오류로 네트워크 전에
  종료한다.
- 할당량 합계가 limit보다 작으면 남는 자리를 통합 후보로 보충한다.

## HTTP 캐시와 부분 실패

원본 응답은 파싱 결과와 분리해 `.local/http/<source>/<request-key>/body.*`와
`metadata.json`에 저장한다. 명시적 connect/read timeout, 식별 가능한 User-Agent, 제한된
429/5xx/timeout 재시도, UTF-8/content-type/크기 검증을 적용한다. 캐시에는 Authorization,
쿠키, 토큰, API 키, mailto를 저장하지 않는다. 선택적 OpenAlex 값은
`OPENALEX_API_KEY`, `OPENALEX_MAILTO` 환경변수로만 받는다.

소스 하나가 실패해도 다른 소스와 arXiv fallback으로 5편을 채울 수 있으면 프리뷰를 쓴다.
5편 미만이면 진단 HTML/JSON을 남기고 CLI는 non-zero로 종료한다. 소스별 성공·실패·캐시
사용, 수집·제외 수와 이유가 실행 기록에 남는다.

캐시와 preview 산출물은 사이트 응답과 실행 시점에 의존하는 로컬 생성물이라 Git에서
제외한다. fixture, dry-run 샘플, 빈 catalog 골격은 저장소에 둔다.

## 본문 수집과 추출

선정 순서대로 공개 `HfApi.read_paper` Markdown → `https://arxiv.org/html/<id>` → 공식 PDF를
시도한다. 한 소스가 최소 품질을 만족하면 아래 fallback은 호출하지 않는다. 제목, 비초록 본문,
설정된 최소 2,000자, 연속된 섹션 순서와 줄 또는 페이지 provenance가 있어야 성공이다.
Markdown/HTML은 heading·anchor·줄 범위를, PDF는 페이지별 텍스트와 페이지 번호를 보존한다.
References와 Appendix는 삭제하지 않고 정규화된 섹션 유형으로 구분한다.

원문은 `cache/documents/<safe-id>/source.*`, provenance는 `manifest.json`, Phase 3 입력은
`document.json`에 저장한다. 같은 원문 SHA-256과 파서 버전이면 문서를 재사용하고, 파서 버전만
달라지면 저장된 원문으로 다시 추출한다. 최초 후보가 세 원문 소스에서 모두 실패하면 Phase 1의
다음 결정적 후보를 시도하며 기본 최대 시도 수는 12다. 5편 미만이면 진단을 남기고 non-zero다.

## 개발 검증

```bash
uv run --locked ruff format --no-cache --check .
uv run --locked ruff check --no-cache .
uv run --locked mypy
uv run --locked pytest
uv run --locked minewiki build
```

단위 테스트는 저장된 최소 JSON/HTML/XML fixture와 주입 transport만 사용한다. 실제 사이트를
호출하지 않는다.

개편 전후 자료의 보존 기준, 무결성 비교 명령, 복구 절차는 [Phase 0 기준선](MIGRATION_PHASE_0.md)에
정리되어 있다. 로컬 원문과 사용자 편집본의 영구 보존 및 복구는
[Phase 7 보존 절차](MIGRATION_PHASE_7.md)를 따른다.

## 디렉터리와 보존 정책

| 기존 위치 | 현재 사용 위치 및 보존 정책 |
| --- | --- |
| `index.html` | 연구 자료실과 검색을 여는 진입점 |
| `catalog/`, `analysis/` | 발행된 카탈로그, 해설과 근거는 `data/`에서 검증하고 오프라인으로 재생성한다. 기존 경로는 주간 입력과 과거 참조를 위해 보존한다. |
| `cache/documents/` | 영구 보존 대상이다. 확보된 발행 원문은 원본, manifest, 정규화 문서를 `data/papers/<safe-id>/document/`에 함께 보존한다. 로컬 원문은 별도로 백업한다. |
| `knowledge/` | `minewiki build`가 생성하는 개념 위키와 연구 맵은 `wiki/`에 있다. 기존 페이지와 주소를 보존한다. |
| `reports/`, `runs/` | 정식 보고서 URL, 실행 이력, pending과 진단 자료를 보존한다. |
| `cache/analysis/`, `cache/http/` | 기존 파일을 보존한다. 새 HTTP 응답은 `.local/http/`에 저장한다. |
| `src/`, `tests/`, `config/`, `prompts/`, `schemas/` | 소스, 오프라인 fixture, 설정과 주간 실행 계약을 담는다. |

`uv run --locked minewiki clean-cache`는 최근 완료 ISO 8주 이전의 `.local/http/` 응답과 용량을 보여준다.
목록을 승인한 뒤 `uv run --locked minewiki clean-cache --apply --plan <확인값>`으로 실행한다.
조회 후 내용이 바뀐 파일과 새로 만료된 응답은 보존한다. 미완료 주간 실행이 있으면 정리를 보류한다.
다시 조회해 목록이 바뀌면 새 확인값이 필요하다.
수집기는 만료 응답을 자동으로 다시 가져온다. 원문, 해설 근거, 기존 캐시, 테스트 입력과 실행 이력은 별도 보존 대상이다.

## 뉴스 해설과 공통 개념 위키

Codex가 웹 조사 후 `schemas/news.json`에 맞춰
`analysis/weeks/YYYY-Www/news.json`을 작성한다. 발표·배경·원리·비교·평가·활용·한계·해석을
구분하고, 사실 주장에는 `analysis/news/`의 원문 snapshot과 SHA-256·인용 근거를 붙인다.
Python은 검색·해설 생성 대신 경계 검증과 렌더링을 수행한다. 외부 모델 API는 사용하지 않는다.

`uv run paper-review --week YYYY-Www --build-news --no-open`으로 뉴스만 반영할 수 있다.
기존 전체 `--resume`도 뉴스 artifact가 있으면 마지막에 자동 반영한다. 과거 주차 호환을 위해
없는 artifact를 강제하지 않으므로 주간 작업자는 WEEKLY_RUN.md에 따라 0건도 명시해야 한다.
논문 완료와 뉴스 반영은 별도 단계이며 뉴스 실패는 non-zero로 보고하고 재실행으로 복구한다.

뉴스는 `catalog/news.json`에 누적된다. 공식 URL·사건 키로 중복을 막고, 동일 개념은 exact
이름·alias로 병합하되 기존 위키 본문을 덮어쓰지 않는다. 개념 페이지에 발표별 설명과
근거를 더하며 뉴스↔개념, 공통 개념을 가진 논문 탐색을 제공한다. 링크는 연구 관계의 증명이
아니다. 원문 일치 검사는 주장 자체의 진실성·독립 재현을 보장하지 않는다.

## 모바일 읽기

논문·주간 보고서·뉴스·위키에 공통 반응형 CSS를 적용한다. 모바일에서는 한 열 레이아웃,
접이식 목차와 근거, 긴 표·코드의 부분 스크롤을 사용한다. 별도 모바일 파일·서버는 없다.
기존 완료 보고서도 `uv run paper-review --refresh-html --no-open`으로 재생성할 수 있다.
이 명령은 기존 분석·원문 캐시를 읽으며 분석 artifact와 카탈로그·실행 기록을 바꾸지 않는다.
원문 및 분석 입력이 없는 과거 주차는 명시적으로 실패하며 임의 내용으로 채우지 않는다.
휴대폰에 파일을 옮길 때 HTML뿐 아니라 연결된 CSS·위키·보고서 폴더 구조도 유지해야 한다.
