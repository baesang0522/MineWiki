# Personal LLM Research Radar & Concept Wiki

이 문서는 개편 전 설계 기록이다. 현재 실행 명령과 저장·보존 정책은 [README](README.md),
주간 운영 절차는 [WEEKLY_RUN](WEEKLY_RUN.md)을 따른다.

## 1. 목표

로컬에서 `paper-review` 명령 하나를 실행하면 최근 완료된 4개 ISO 주의 딥러닝 연구 자료를 수집하고, 이미 처리한 자료를 제외한 5건을 골라 한국어 분석 보고서와 개인용 개념 위키를 HTML로 생성한다. LLM·컨텍스트·에이전트를 주요 관심사로 두되 컴퓨터 비전, 멀티모달, 생성 모델, 강화학습, 표현 학습, 추론·서빙 최적화, 분산학습, 모델 압축, 검색·추천, 평가 방법론을 제외하지 않는다.

초기 버전에는 서버, 웹 애플리케이션, 메일 발송, 벡터 데이터베이스, 로컬 데이터베이스를 사용하지 않는다.

프로젝트와 의존성은 `uv`로 관리하며 Python 버전은 이미 고정된 3.13을 사용한다. 필요한 라이브러리는 `uv add <package>`로 추가하고 `pyproject.toml`과 `uv.lock`을 함께 유지한다.

## 2. 단순화 원칙

- 기본 수집 범위는 최근 완료된 ISO 주를 기준점으로 하는 4주 슬라이딩 윈도우다.
- Hugging Face Papers 후보는 4개 주의 `trending` 순위를 합치되 별도 관심도 점수를 계산하지 않는다.
- 자체 관심도 점수나 가중치 공식을 만들지 않는다.
- 제목과 초록을 LLM에 보내 관련성을 채점하지 않는다.
- 중복 검사는 LLM이 아니라 Python 코드로 한다.
- 실행 시작 시 기존 DOI와 arXiv ID를 한 번 읽어 `set`으로 만든다.
- 후보를 순서대로 확인하여 이미 처리한 자료는 건너뛰고 5건이 찰 때까지 다음 순위를 선택한다.
- DOI가 없는 논문은 arXiv ID를 사용하고, 둘 다 없으면 정규화한 원문 URL을 보조 식별자로 사용한다.
- 사용자가 읽는 결과물은 HTML만 생성한다.
- 기계가 사용하는 상태와 LLM 중간 결과만 JSON으로 저장할 수 있다.
- 전체 처리는 재실행 가능하고, 이미 성공한 단계는 캐시를 재사용한다.

## 3. 기본 주간 구성

기본 목표는 매주 5건이다.

1. 최근 완료된 ISO 주와 그 이전 3개 주의 후보를 수집한다.
2. 기존 처리 목록과 대조한다.
3. 중복을 제외하면서 상위 5건을 채운다.
4. Hugging Face Papers, Google Research, Google DeepMind의 기본 할당량을 우선 채우고, 특정 소스 후보가 부족하면 다른 소스의 다음 후보로 보충한다.
5. 전체 후보가 부족하면 arXiv 최신 목록에서 보충한다.

초기 MVP는 논문 5편만 처리한다. OKF 같은 논문 외 자료를 위한 Industry Radar는 후속 기능으로 별도 섹션에 추가하며, 논문 5편 쿼터를 줄이지 않는다.

## 4. 수집 범위

### 기본 소스

- Hugging Face Papers의 최근 4개 완료 ISO 주 weekly trending
- Google Research Publications의 최근 4주 자료
- Google DeepMind Publications의 최근 4주 자료
- arXiv 메타데이터 및 원문
- OpenAlex의 DOI, 인용수 등 보조 메타데이터

### 후속 소스

- OpenAI, Anthropic, Meta AI 등의 공식 연구 발표
- OpenReview
- SSRN
- 주요 공식 GitHub 규격과 기술 보고서

Google Research는 딥러닝 전반의 공식 Research Area와 Team 필터를 사용한다. Google DeepMind는 정확한 게시일이 창 안이면 태그 유무와 관계없이 포함하고, 존재하는 공식 태그는 메타데이터로만 보존한다. 제목·초록 LLM 평가나 분야별 자체 가중치는 사용하지 않는다.

4주 창 판정에는 `공식 게시일 → arXiv 최초 제출일 → DOI 온라인 공개일` 순서로 확인된 정확한 날짜를 사용하고 날짜의 출처도 저장한다. 연도만 있는 항목은 4주 안에 공개됐다고 추정하지 않으며, 다른 메타데이터에서도 정확한 날짜를 확인하지 못하면 이번 후보군에서 제외한다.

## 5. 전체 처리 흐름

1. 최근 완료된 ISO 주를 기준 주로 계산하고, 기준 주를 포함한 최근 4개 완료 ISO 주의 시작일과 종료일을 구한다.
2. `catalog/processed_items.json`에서 기존 DOI, arXiv ID, 원문 URL을 한 번에 읽는다.
3. 식별자를 정규화해 메모리의 Python `set`으로 만든다.
4. Hugging Face Papers의 4개 주별 trending, Google Research, Google DeepMind에서 해당 날짜 범위의 후보를 가져온다.
5. 소스 내부 중복과 소스 간 중복을 DOI, arXiv ID, canonical URL 순서로 합치되, 발견된 모든 출처와 출처별 순위는 보존한다.
6. Hugging Face 후보는 `주간 최고 순위 오름차순 → 가장 최근 등장 주 내림차순`으로 정렬하고, Google Research와 Google DeepMind 후보는 공식 게시일 내림차순으로 정렬한다.
7. 기본 할당량 `Hugging Face 3편 + Google Research 1편 + Google DeepMind 1편`을 소스별 순서대로 채운다.
8. 이미 처리된 후보나 이번 실행에서 선택된 중복 후보는 건너뛰고 같은 소스의 다음 순위로 이동한다.
9. 어떤 소스가 할당량을 채우지 못하면 나머지 소스의 미선택 후보를 `게시일 내림차순 → 소스 우선순위 → 소스 내부 순위`로 합쳐 5편이 될 때까지 보충한다.
10. 그래도 5편이 채워지지 않으면 같은 4주 범위의 arXiv 보조 후보로 채운다.
11. 선정된 5건만 본문을 가져오고 섹션을 추출한다.
12. 논문별로 근거 중심 분석을 수행한다.
13. 분석 결과에서 기반 이론, 알고리즘, 기존 수집 논문과의 관계 후보를 만든다.
14. 기존 개념 및 논문 관계를 연결하거나 새로운 관계를 생성한다.
15. 논문별 HTML과 기준 주차 통합 `index.html`을 생성한다.
16. 성공적으로 보고서가 만들어진 항목과 관계의 근거·검증 상태를 카탈로그에 원자적으로 반영한다.
17. 완성된 주간 `index.html`을 Chrome으로 연다. Chrome을 찾을 수 없는 환경에서는 기본 브라우저로 대체하며, 자동 열기가 실패해도 보고서 생성은 성공으로 처리한다.

기본 할당량과 소스 우선순위는 설정에서 바꿀 수 있지만, 관심도 점수나 가중치 계산으로 대체하지 않는다. 보고서 디렉터리의 `YYYY-Www`는 4주 창의 마지막 완료 ISO 주를 뜻한다.

## 6. 중복 처리와 파일 기반 상태

로컬 DB는 사용하지 않는다. 처리 이력, 개념, 연구 관계를 작은 JSON 카탈로그로 관리한다.

### `catalog/processed_items.json`

성공적으로 처리된 연구 자료의 식별자와 결과 위치를 보관한다.

```json
{
  "items": [
    {
      "doi": "10.0000/example",
      "arxiv_id": "2608.12345",
      "source_url": "https://arxiv.org/abs/2608.12345",
      "discovered_from": ["huggingface", "google_research"],
      "published_date": "2026-08-20",
      "date_source": "arxiv_submitted",
      "title": "Example Paper",
      "processed_week": "2026-W35",
      "report_path": "reports/2026-W35/papers/2608.12345.html"
    }
  ]
}
```

### `runs/YYYY-Www.json`

기준 주와 4주 창의 시작·종료일, 소스별 후보와 선정 결과, 각 단계의 성공·실패를 기록한다. 중단 후 재실행할 때 성공한 추출과 분석 결과를 재사용한다.

fixture dry-run 기록은 `runs/dry-run/YYYY-Www.json`에 격리한다. 같은 이유로 dry-run HTML은
`reports/dry-run/YYYY-Www/`에 생성하며, 실제 처리 카탈로그를 읽거나 수정하지 않는다.

### `catalog/relations.json`

수집 논문끼리의 관계와 논문에서 배경 개념으로 이어지는 관계를 저장한다. 각 관계에는 출발 항목, 도착 항목, 관계 유형, 생성 방식, 근거, 신뢰도, 검증 상태를 기록한다. HTML을 파싱해 관계를 복원하지 않는다.

### `catalog/papers/<stable-id>.json`

성공적으로 분석한 각 논문의 비교용 카드를 저장한다. 문제, 방법, 핵심 구성요소, 데이터셋, 평가 지표, 결론, 한계, 개념 ID, 참고문헌 DOI/arXiv ID와 근거 위치를 구조화한다. 이후 새 논문과의 관계 탐색에서는 긴 HTML이나 원문 전체 대신 이 카드를 먼저 사용한다.

중복 검사 규칙:

1. DOI, arXiv ID, canonical URL을 각각 정규화한 별도 집합으로 관리한다.
2. 후보가 가진 식별자 중 하나라도 처리 이력이나 이번 실행의 선택 항목과 같으면 중복이다.
3. 식별자를 부분적으로 공유하는 후보들은 전이적으로 하나의 논문으로 병합한다.
4. 병합 시 발견된 모든 출처, 출처별 순위, Hugging Face 등장 주를 보존한다.
5. 대표 안정 식별자는 DOI, arXiv ID, canonical URL 순으로 정하지만 나머지 식별자를 버리지 않는다.
6. 제목 유사도만으로 자동 중복 판정하지 않는다.

처리 목록은 임시 파일에 완전한 JSON을 쓴 뒤 교체하는 방식으로 갱신하여 중간 실패로 파일이 깨지지 않게 한다.

## 7. 논문 분석 전략

### 7.1 1차: 논문 근거 분석

입력은 논문 본문과 메타데이터로 제한한다.

출력 항목:

- 한 문장 요약
- Abstract 한국어 번역
- 문제 정의
- 주요 기여
- 섹션별 요약
- 방법론과 알고리즘
- 실험 설정
- 핵심 결과와 수치
- 한계와 실패 사례
- 저자가 직접 언급하거나 언급하지 않았어도 관련 있어 보이는 기반 연구
- 각 주장에 대한 섹션명 또는 페이지 근거
- 본문에서 확인되지 않은 내용

외부 지식으로 논문의 빈칸을 추측하지 않는다.

### 7.2 2차: 개념 연결과 학습용 해설

1차 분석 결과를 바탕으로 관련 기반 이론과 알고리즘을 설명한다.

출력 항목:

- 기반 개념 이름
- 관계 유형: 사용, 응용, 확장, 수정, 결합, 대체, 평가, 반박
- 논문에서 실제로 변경된 구성요소
- 변경되지 않은 구성요소
- 연결 근거와 신뢰도
- 직관적 설명
- 핵심 수식 또는 절차
- 작은 예시
- 선수 개념
- 원 논문 또는 공식 참고 자료

`Transformer의 고도화`처럼 넓게 표현하지 않고, `Transformer 기반이며 그중 KV cache 선택 정책을 수정한 추론 최적화`처럼 관계 범위를 좁혀 작성한다.

### 7.3 3차: 수집 연구 간 관계 정리

새 논문을 전체 과거 논문과 매번 LLM으로 비교하지 않는다. 먼저 Python으로 비교 대상을 좁힌 뒤 LLM은 소수 후보 사이의 관계만 판정한다.

후보 축소 순서:

1. 참고문헌 DOI/arXiv ID가 기존 처리 목록을 직접 가리키는지 확인
2. 기존 논문 카드에서 개념 태그가 겹치는 논문 조회
3. 공통 참고문헌, 태스크, 데이터셋, 모델 계열이 겹치는 논문 조회
4. 필요할 때만 제목·요약의 로컬 텍스트 유사도로 상위 후보 보강
5. 축소된 후보에 대해서만 LLM이 본문 근거를 비교

이 텍스트 유사도는 이미 선정·분석된 논문 사이의 관계 후보를 줄이는 데만 사용하며, 수집 후보의 관심도 평가나 5편 선정에는 사용하지 않는다.

논문 간 관계 유형:

- `cites`: 참고문헌에서 직접 인용
- `uses`: 기존 방법이나 모델을 사용
- `extends`: 기존 방법을 확장
- `modifies`: 특정 구성요소를 수정
- `compares_with`: 실험에서 직접 비교
- `reproduces`: 재현 또는 반복 검증
- `contradicts`: 결과나 결론이 충돌
- `same_problem`: 같은 문제를 다른 방식으로 다룸
- `shared_foundation`: 같은 기반 개념을 공유

관계의 생성 방식은 `explicit_citation`, `metadata_match`, `llm_inferred`, `model_background`로 구분한다. 직접 인용과 본문 비교 근거가 있는 관계는 `verified`, 개념이나 Codex의 내장 지식에서 제안된 연결은 `suggested`로 저장한다.

Codex의 내장 지식 자체를 목록이나 지식 그래프로 추출할 수 있다고 가정하지 않는다. Codex는 잘 알려진 배경 이론, 고전 논문, 연결 가능성을 제안할 수 있지만 모델 지식에는 시점 제한과 오류 가능성이 있다. 따라서 내장 지식 기반 연결은 반드시 별도 표시하고, DOI·arXiv·공식 출처로 확인되기 전에는 수집 논문과 동등한 근거로 취급하지 않는다.

초기에는 벡터 DB를 두지 않는다. `concepts.json`, `relations.json`, 참고문헌 식별자와 작은 로컬 텍스트 인덱스로 충분히 후보를 좁힌다. 논문 수가 커져 검색 품질이나 속도가 실제 문제가 될 때만 임베딩 인덱스를 선택 기능으로 검토한다.

## 8. HTML 개념 위키

사용자용 개념 문서는 `knowledge/concepts/<slug>.html`에 저장한다.

각 HTML 개념 문서에는 다음을 포함한다.

1. 개념명과 별칭
2. 한눈에 보기
3. 왜 필요한가
4. 핵심 아이디어
5. 동작 단계
6. 핵심 수식
7. 작은 예시
8. 장점과 한계
9. 선수 및 관련 개념 링크
10. 이 개념을 사용하는 논문 링크
11. 관련 논문과 관계 유형
12. 참고 자료
13. 생성일, 수정일, 신뢰도

`knowledge/index.html`은 모든 개념을 태그와 선수 관계별로 탐색할 수 있는 시작 페이지다. 정적 HTML과 CSS만 사용하며 별도 서버 없이 브라우저에서 `file://`로 정상 동작해야 한다.

`knowledge/research-map.html`은 수집 논문을 주제 묶음과 시간순으로 보여주고, 논문 간 관계를 목록 또는 간단한 정적 그래프로 탐색하게 한다. 각 연결은 관계 유형과 근거로 이동할 수 있어야 하며, `suggested` 관계는 `verified` 관계와 시각적으로 구분한다.

개념의 식별자, 별칭, 링크, 출처는 `catalog/concepts.json`에 저장한다. HTML을 다시 파싱해 상태를 알아내지 않는다. 기존 개념이 있으면 중복 파일을 만들지 않고 논문 연결 정보만 병합한다. 사람이 작성한 설명 본문은 자동으로 덮어쓰지 않는다.

## 9. HTML 보고서

주간 결과:

```text
reports/YYYY-Www/
├── index.html
├── assets/
│   └── style.css
└── papers/
    ├── 01-<slug>.html
    ├── 02-<slug>.html
    └── ...
```

fixture dry-run에는 같은 구조를 `reports/dry-run/YYYY-Www/` 아래 사용해 향후 live 산출물과
충돌하지 않게 한다.

`index.html`에는 다음을 포함한다.

- 이번 주 선정 논문 5편
- 각 논문의 선정 순위와 원문 링크
- 한 문장 요약
- 논문 사이의 공통 흐름
- 새 논문과 기존 수집 논문 사이의 관계
- 추천 읽기 순서
- 새로 생성되거나 갱신된 개념
- 처리 실패와 불확실성

각 논문 HTML에는 논문 근거 분석, 개념 해설, 관련 연구를 분리해 표시한다. 관계마다 유형, 근거, 검증 상태를 보여준다. 외부 링크는 클릭 가능해야 하고, 섹션 이동을 위한 목차를 제공한다.

## 10. 저장 구조

```text
paper_review/
├── AGENTS.md
├── README.md
├── pyproject.toml
├── config/
│   └── settings.yaml
├── prompts/
│   ├── paper_analysis.txt
│   └── concept_enrichment.txt
├── schemas/
│   ├── paper_analysis.json
│   └── concept_enrichment.json
├── src/paper_review/
│   ├── cli.py
│   ├── config.py
│   ├── models.py
│   ├── collectors/
│   ├── extractors/
│   ├── llm/
│   ├── knowledge/
│   ├── rendering/
│   └── storage/
├── catalog/
│   ├── processed_items.json
│   ├── concepts.json
│   ├── relations.json
│   └── papers/
├── runs/
├── cache/
├── knowledge/
│   ├── index.html
│   ├── research-map.html
│   ├── assets/
│   └── concepts/
├── reports/
│   └── YYYY-Www/
├── tests/
│   └── fixtures/
├── PROJECT_PLAN.md
└── CODEX_BUILD_PROMPT.md
```

## 11. 주요 데이터 모델

- `ResearchItem`: 논문과 향후 Industry Radar 자료의 공통 메타데이터
- `PaperCandidate`: DOI, arXiv ID, 제목, 초록, 저자, 날짜, 원문 URL, trending 순위
- `DocumentSection`: 섹션 제목, 순서, 페이지 범위, 본문
- `PaperAnalysis`: 논문 근거 분석의 구조화된 결과
- `PaperCard`: 기존 연구와 비교하기 위한 문제, 방법, 구성요소, 데이터셋, 결과, 개념, 참고문헌 요약
- `ConceptRelation`: 개념, 관계 유형, 근거, 신뢰도
- `ResearchRelation`: 출발·도착 연구 ID, 관계 유형, 생성 방식, 근거, 신뢰도, 검증 상태
- `ConceptRecord`: 개념 식별자, 별칭, 출처, HTML 경로
- `WeeklyDigest`: 4주 창에서 선정한 자료와 읽기 순서
- `RunRecord`: 기준 주차, 창 시작·종료일, 단계, 상태, 오류, 캐시 위치

Pydantic 모델과 JSON Schema로 외부 데이터와 LLM 응답을 검증한다. JSON은 내부 데이터이며 최종 사용자 결과물은 HTML이다.

## 12. LLM 제공자

`LLMProvider` 인터페이스는 다음 기능만 담당한다.

- `analyze_paper(document)`
- `enrich_concepts(analysis, existing_concepts)`
- `infer_research_relations(analysis, shortlisted_items)`
- `synthesize_weekly_digest(items)`

관심도 평가 함수는 두지 않는다. 현재 구현은 Codex 세션이 작성한 로컬 구조화 artifact를
Python이 검증하는 `codex_artifact` 경계를 사용하며 별도 API·SDK를 호출하지 않는다. 이후 다른
제공자를 추가할 수 있도록 모델 이름과 추론 강도 표시는 설정에서 관리한다.

## 13. 품질 및 안전 규칙

- 초록만으로 전체 논문의 결론을 단정하지 않는다.
- 수치, 데이터셋, 비교 모델은 본문 근거와 함께 기록한다.
- 저자의 주장, 재현된 사실, LLM의 해석을 구분한다.
- 찾지 못한 내용은 `확인되지 않음`으로 표시한다.
- PDF 또는 본문 추출 실패 시 초록만으로 정상 완료 처리하지 않는다.
- 중복 검사와 후보 선택에는 LLM을 사용하지 않는다.
- 외부 네트워크는 단위 테스트에서 호출하지 않고 fixture로 대체한다.
- 비밀키와 로그인 토큰을 저장소에 기록하지 않는다.
- HTML에 삽입되는 외부 텍스트를 이스케이프해 스크립트 실행을 막는다.

## 14. 단계별 구축 계획

### Phase 0: 프로젝트 골격

- 기존 `uv python pin 3.13` 설정을 유지하고 `uv` 기반 프로젝트 초기화
- Python 패키지와 단일 CLI 생성
- 설정 로딩과 Pydantic 모델 작성
- 파일 기반 JSON 카탈로그와 실행 기록 구현
- fixture 기반 dry-run 구현
- HTML 템플릿과 샘플 보고서 생성
- 테스트 및 포맷팅 환경 구성

의존성 추가와 실행은 각각 `uv add`, `uv run`을 기준으로 문서화한다. 별도의 `requirements.txt`를 주 의존성 원본으로 두지 않는다.

완료 기준: 네트워크와 LLM 없이 `paper-review --dry-run`을 실행하면 fixture에서 중복을 제외한 5건을 선택하고 샘플 `index.html`을 생성한다.

### Phase 1: 후보 수집과 중복 제외

- 최근 완료된 4개 ISO 주의 날짜 범위 계산
- Hugging Face Papers의 주별 trending 수집 및 4주 후보 병합
- Google Research Publications 수집기
- Google DeepMind Publications 수집기
- 소스별 공식 분류·태그와 게시일 필터
- 기본 `3/1/1` 할당량 및 부족분 보충 규칙
- OpenAlex DOI 메타데이터 보강
- DOI, arXiv ID, canonical URL 정규화
- 기존 처리 `set`과 대조하며 5건 채우기

완료 기준: 최근 4개 완료 ISO 주의 세 소스 후보에서 기존 논문과 소스 간 중복을 건너뛰고 다음 순위로 5건을 재현 가능하게 선택한다.

### Phase 2: 본문과 섹션 추출

- Hugging Face paper Markdown을 입력 형식으로 우선 활용
- arXiv HTML 또는 PDF fallback
- 제목, 섹션, 페이지 근거 보존
- 추출 결과를 내부 캐시에 저장

완료 기준: fixture 논문에서 Abstract, Method, Experiments, Conclusion을 식별하고 위치를 추적한다.

### Phase 3: Codex 논문 분석

- 현재 Codex 세션이 작성한 로컬 구조화 artifact를 Python이 검증·저장
- 논문 한 편당 독립 실행
- 섹션별 분석 후 전체 종합
- JSON Schema 검증과 제한적 재시도
- 근거 누락 검사

완료 기준: 샘플 논문 한 편의 구조화 분석과 사용자용 HTML 보고서를 생성한다.

### Phase 4: 개념 위키

- 개념 관계 추출
- `catalog/concepts.json`에서 기존 개념과 별칭 탐색
- 참고문헌·공통 개념 기반 관련 논문 후보 축소
- 축소된 후보에 대한 논문 관계 판정
- `catalog/relations.json`에 근거와 검증 상태 저장
- `knowledge/research-map.html` 생성 및 갱신
- 신규 개념 HTML 생성
- 기존 개념의 논문 링크 병합
- `knowledge/index.html` 갱신

완료 기준: 논문에서 기반 개념과 기존 수집 연구를 연결하고, 근거와 검증 상태를 구분해 브라우저로 탐색 가능한 개념 위키를 생성한다.

현재 FreeToken 한 편에서는 로컬 `concept-enrichment.json`만 사용하며 외부 API·SDK를 호출하지
않는다. paper→concept와 근거가 충분한 concept→concept만 저장하고, paper card가 한 편인 동안
paper→paper 후보와 관계는 만들지 않는다.

### Phase 5: 전체 주간 실행

- 누락된 로컬 Codex artifact를 `runs/pending/<week>.json`과 action-required exit 2로 요청
- `--resume`에서 extraction SHA와 analysis/card/concept/관계/종합 artifact 결합을 재검증
- 논문별 HTML과 주간 통합 HTML 생성
- 결정적 shortlist 안에서만 논문 관계를 판정하고, 관계 없음도 정상 상태로 허용
- 독립된 주제, 공통 흐름과 근거가 설명된 추천 읽기 순서 작성
- 다섯 편 전체 성공 시에만 staging과 best-effort rollback 경계에서 처리 카탈로그 반영
- 기본 실행은 최종 HTML을 브라우저로 열고 `--no-open`에서는 opener를 호출하지 않음

Python은 OpenAI API나 로컬 LLM을 호출하지 않는다. Codex 환경에서는 현재 세션이 pending
artifact를 직접 작성하고 resume까지 이어갈 수 있지만, 일반 터미널에서는 필요한 artifact가
이미 존재해야 전체 실행이 완료된다. W35 실제 다섯 편은 이 경계로 분석·위키·주간 HTML과
처리 catalog까지 완료했다.

완료 기준: `paper-review` 명령 하나로 `reports/YYYY-Www/index.html`을 생성하고 브라우저에서 연다.

### Phase 5.2: 정식 canonical 학습용 상세 양식

- 기존 `PaperAnalysis`는 사실·근거 색인으로 유지하고 W35 다섯 편에 별도 `StudyGuide` 적용
- 선수 개념, 입력→출력 method walkthrough, 실험 읽기, 수치의 조건·의미, 주요 섹션 해설 제공
- 논문 근거, Codex 종합, 일반 배경, 교육용 예시를 provenance와 텍스트 레이블로 분리
- 문서·분석·paper card·concept catalog SHA와 모든 근거 위치·excerpt·정량 값을 렌더링 전에 검증
- 시스템·모델·agent harness·이론 분석·research agenda의 서로 다른 설명 구조 보존
- raw evidence와 사용자 표시용 정제 evidence를 분리하고 raw LaTeX command 노출 차단
- 기본 및 resume 주간 실행에서 기존 정식 URL의 다섯 paper HTML을 canonical 양식으로 생성
- 처리 identity·원문 URL·개념·관계의 의미는 변경하지 않음

완료 기준: 다섯 정식 페이지가 논문 유형에 맞는 상세 설명을 제공하고, 동일 artifact의 resume
재실행 결과가 결정적이며 processed catalog의 ID와 URL이 유지된다.

### Phase 6: 확장

- Industry Radar 수집
- 이메일 발송 또는 초안 생성
- 로컬 스케줄링
- 개념 검색과 학습 진도
- 논문 수 증가 시 선택 가능한 임베딩 인덱스
- 선택 가능한 로컬 LLM 제공자
- 모델별 품질과 사용량 비교

## 15. CLI

일상적으로 사용하는 명령은 하나다.

```text
paper-review
```

인자 없이 실행하면 최근 완료된 ISO 주를 끝점으로 하는 4주 슬라이딩 윈도우에 대해 전체 파이프라인을 수행하고 완성된 HTML을 Chrome으로 연다. Chrome을 사용할 수 없으면 기본 브라우저로 대체한다.

필요한 경우에만 옵션을 사용한다.

```text
paper-review --dry-run
paper-review --week 2026-W35
paper-review --window-weeks 4
paper-review --limit 1
paper-review --resume
paper-review --no-open
```

단계별 실행 기능은 내부 디버깅 용도로만 둔다. 정식 상세 페이지는 별도 preview 옵션이 아니라
기본 주간 pipeline의 canonical 출력이다.

## 16. MVP 완료 정의

- 최근 완료된 4개 ISO 주의 Hugging Face, Google Research, Google DeepMind 후보를 가져온다.
- LLM 관심도 평가와 자체 가중치 점수를 사용하지 않는다.
- 파일 기반 처리 목록을 한 번 읽어 중복을 제외한다.
- 중복을 건너뛰고 다음 순위로 정확히 5건을 채운다.
- 선정된 자료만 본문을 내려받고 분석한다.
- 논문 근거 분석과 배경 개념 해설을 구분한다.
- 새 논문과 기존 수집 논문의 관계를 후보 축소 후 판정하고, 근거와 검증 상태를 기록한다.
- 개념 위키와 주간 보고서를 HTML로 생성한다.
- 동일 주차 재실행이 안전하며 성공 항목을 중복 처리하지 않는다.
- 네트워크 실패가 카탈로그 파일을 손상시키지 않는다.

## 17. 후속 결정 사항

- Industry Radar에서 감시할 공식 출처
- 개념 설명의 수식 깊이
- 개념 HTML의 사용자 수정 영역과 자동 생성 영역 구분 방식
- 회사 메일 발송 방식과 보안 정책
