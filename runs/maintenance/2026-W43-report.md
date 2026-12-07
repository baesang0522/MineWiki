# 2026-W43 주간 실행 결과

완료 주차는 **2026-W43(2026-10-19~25)**, 논문 수집 범위는 **2026-09-28~10-25(W40~W43)**야. 논문 7편과 기술 동향 1건을 반영했고 파이프라인 최종 상태는 `succeeded`야. 원문 접근이 실패한 뉴스 후보의 조사 제한은 아래에 남겼어.

## 산출물

- [주간 보고서](../../reports/2026-W43/index.html)
- [개념 위키](../../knowledge/index.html), [연구 관계 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W43.html)
- [정식 실행 기록](../2026-W43.json)
- [검증 기록](2026-W43-validation.json), [실제 브라우저 검사](2026-W43-ui.json)
- [반복 실행 해시 검사](2026-W43-idempotency.json), [저장 공간 정리](2026-W43-cleanup.json), [Git 후보 검사](2026-W43-security.json)

## 선정 논문과 설명 분량

7편 모두 Hugging Face에서 선정했어. Google Research·DeepMind는 최근 4주 유효 후보가 각각 0편이라 기존 통합 보충 규칙을 적용했어. 기본 목표 5:1:1 대신 실제 구성은 **7:0:0**이야. 수집 자체는 세 출처 모두 성공했으며, 수집 응답의 원시 후보 수는 HF 400·Google Research 222·DeepMind 0, 기간·식별자 처리 후 유효 후보는 HF 99·나머지 0이었어.

| 논문 | 보존 원문 출처 | 한국어 해설 분량 |
|---|---|---:|
| StartLux-Decision: AutoThink Decision Models with Reinforcement Learning for Calibrated Deliberative Decisions | [HF Markdown / 2610.17309](https://huggingface.co/papers/2610.17309) | 5,183자 |
| Prism: Dynamic Sparse Attention for Native 2K Joint Video-Audio Generation Model Training | [HF Markdown / 2610.05416](https://huggingface.co/papers/2610.05416) | 5,112자 |
| Next-Concept Modeling: Fast, Parallel Coarse-to-Fine Text Generation | [HF Markdown / 2610.14162](https://huggingface.co/papers/2610.14162) | 5,211자 |
| Scaling in Games: Continued Pre-Training For Embodied Agents In Diverse Virtual Worlds | [HF Markdown / 2610.28698](https://huggingface.co/papers/2610.28698) | 5,240자 |
| WorldSonus: Bringing Sound to Worlds | [HF Markdown / 2610.08760](https://huggingface.co/papers/2610.08760) | 5,199자 |
| WeVisOne-VL: Unified Visual Perception from Objects to Pixels | [arXiv HTML / 2610.31329](https://arxiv.org/html/2610.31329) | 5,145자 |
| F2G-Pose: Geometry-Aware Foundation Feature Lifting for Direct RGB-D Category-Level Object Pose Estimation | [HF Markdown / 2610.31623](https://huggingface.co/papers/2610.31623) | 5,159자 |

분량은 기존 `validate_study_guide`가 세는 설명 본문의 한글 문자 수야. 편당 설명 블록 28개, 주요 원문 절 7개를 다뤘어. 배경·기존 방식·방법·흐름·평가·결과·한계와 한국어 초록을 현재 세션에서 직접 작성했고, Python은 직렬화·해시·스키마·인용 대조에 사용했어. 설명 분량이나 인용 일치만으로 과학적 주장의 참을 보장하지는 않아.

## 개념과 관계

논문에서 다음 개념 7개를 새로 반영했어.

1. 선택 정책 인지 신뢰도 보정 — Policy-aware confidence calibration
2. 시청각 안내 적응형 어텐션 블록 — Audiovisual-guided adaptive attention blocks
3. 다중 해상도 잔차 텍스트 생성 — Multiscale residual text generation
4. 인터페이스 적응과 세계 특화 단계 — Interface-to-world transfer phases
5. 두 시간 해상도의 인과 시청각 조건 — Two-timescale causal audiovisual conditioning
6. 인스턴스 토큰 기반 픽셀 연결 — Instance-token pixel grounding
7. 실제 기하에 연결한 시각 특징 리프팅 — Metric-grounded visual feature lifting

뉴스에서 **전달 표현을 제한한 부품별 증류(Interface-bounded component distillation)**를 추가했어. 기존 이름·alias와 중복을 확인했고 `suggested`, 신뢰도 0 상태를 유지했어. 학습용으로 붙인 이름이며 정착된 표준 용어라고 주장하지 않아.

논문→개념 `introduces` 관계는 7개 추가했어. 결정적 shortlist가 비어 **새 논문 간 관계 0개, 개념 간 관계 0개**야. 효율·시각·시청각이라는 주제 유사성만으로 직접 계승 관계를 만들지 않았어. 기존 개념 본문은 보존했고 뉴스와 새 개념 사이의 양방향 링크를 확인했어.

## 기술 동향과 조사 제한

**Pocket TTS small 1건**, 분류는 ‘주목할 기술’이야. 공식 공개일은 2026-10-20이며 이번 주차 안의 발표야.

- [공식 발표](https://kyutai.org/blog/2026-10-20-pocket-tts-small/): 본체·헤드·디코더를 따로 줄이는 과정을 다룬 기술 블로그야. 논문 발표로 표시하지 않았어.
- [공식 저장소](https://github.com/kyutai-labs/pocket-tts): 소형 영어 모델과 공개 코드·학습 코드·가중치 연결·CLI·Python 인터페이스를 확인했어.
- [커뮤니티 관심 근거](https://huggingface.co/Jarvis-Story/pocket-tts-onnx-2026-10): 10월 체크포인트의 ONNX 변환 공개물이야. 생태계 활용 신호이며 1.9M 모델의 채택량·독립 평가로 해석하지 않았어.
- 발표·배경·원리·비교·평가·활용·한계·해석의 8개 섹션, 개념 설명, 공식 주장과 해석 구분을 작성했어. 원문 snapshot 4개와 조사 시각·SHA-256·실제 인용을 `analysis/news/sources/2026-W43/`에 보존했어. 동적 본문 파일도 확보했어.

일반 신규 프로젝트 검색과 모델·에이전트 도구·추론 인프라·비전·오디오·로보틱스를 나눠 조사했어. vLLM의 해당 주간 추론·양자화 글도 검토했지만 이번에는 음성 합성의 상세 설명을 우선했어. CADRE는 공식 페이지의 날짜·제목만 읽히고 본문을 확보하지 못했고, Dessa는 공식 페이지 접근에 실패해 선정에서 제외했어. 검색에 등장한 MiniMax/Kimi 등의 모든 후보를 원문 검증하지는 않았어. **이 실패 후보들까지 조사 완료로 처리하지 않았어.** 관심 신호가 부족해 인기 순위나 `hot` 판정은 하지 않았어.

## 검증

- 분석·한국어 초록·section analysis·paper card·concept enrichment·study-guide-v2·주간 종합·연구 관계·뉴스 artifact의 스키마, 원문 인용 위치, 수치 근거, 입력 SHA 검증 통과.
- 최종 `--resume --no-open` 성공, 처리 완료 카탈로그에 7편 반영. 뉴스는 별도 `catalog/news.json`에 반영.
- 정리 전 HTML 256개, 로컬 링크·자산 1,822개 통과. 정리 후 남은 HTML 242개, 링크·자산 1,781개 재검사 통과. 뉴스↔개념 링크도 양방향 확인.
- 실제 Chrome 155에서 새 주간·논문·뉴스 및 전체 위키·연구 지도 **65페이지 × 390px/1440px** 확인. 가로 넘침·JavaScript 예외 없음. 실제 마우스로 목차·근거 펼침/접기를 검사했고 넘치는 표의 내부 스크롤 이동 확인. 대표 화면 PNG 보존 및 육안 확인.
- `uv run ruff check src tests`와 임시 파일 정리 후 `uv run ruff check --no-cache .` 통과. `uv run mypy`: 소스 51개 통과. `uv run pytest`: **86 passed**. `git diff --check` 통과.
- 첫 추가 resume에서 뉴스 탐색 링크와 개념 단계 해시가 반영돼 주간 index·실행 기록이 갱신됐어. **그다음 resume에서는 파일 627개의 해시가 모두 동일**했어. 정리로 의도적으로 삭제한 옛 임시 경로 17개를 제외한 보존 파일도 이후 변경이 없음을 확인했어.
- Git 추적 및 비무시 후보의 20MB 초과 파일·원문 PDF·재생성 캐시·주요 인증정보 패턴 검사 통과. 빈 `cache/.gitkeep`만 허용했어. 패턴 검사는 모든 종류의 비밀값 부재를 증명하는 검사는 아니야.

## 보존과 정리

보존 기준은 **W36~W43**, HTTP 기준 시각은 **2026-08-31 이후**야. 미완료 정식 실행은 없었어. HTTP 550건은 모두 기간 안이라 삭제 0건이야.

정확한 경로·파일 크기·해시와 심볼릭 링크 여부를 검사한 뒤 **69개 파일**을 개별 삭제했어. `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, W35의 preview/extraction/analysis 임시 보고서와 대응 runs, 이번 세션의 작성·검사 스크립트 및 임시 다운로드 사본이 대상이야. 정식 보고서·실행 기록은 보존했고, 디렉터리는 비었을 때만 제거했어.

`.venv`는 실행 환경이므로 유지했어. `cache/documents`는 당시 원문·provenance·정규화 문서, `cache/analysis`는 검증·재실행 자료이므로 모두 보존했어. 분석 artifact, 뉴스 근거 snapshot, 카탈로그, 위키, 정식 보고서, 정식 runs, 소스·설정·스키마·fixture도 유지했어.

용량 수치와 최상위 디렉터리별 전후 비교는 아래 자동 계측 표 및 `2026-W43-cleanup.json`에 기록해. `du -sk`의 디스크 사용량 기준이며 파일 바이트 합계와 다를 수 있어.

## 미검증과 남은 리스크

모델을 설치·학습·추론하거나 논문 성능을 독립 재현하지 않았어. 일반 웹·공개 저장소·수집 엔드포인트 요청은 사용했지만 **OpenAI API·외부 LLM API·별도 LLM SDK 호출은 없었고 파이프라인 API 토큰 사용량은 0**이야.

원문과 평가 조건의 해석은 가이드에 보존했어. 특히 StartLux의 개발용 DI와 독립 평가, Prism의 GPU 수와 비실시간 생성, NCM의 데이터셋별 학습, 게임 전이의 가상 환경 범위, WorldSonus의 제한된 기억, WeVis의 상자 보상과 마스크 평가 차이, F2G의 분할 RGB-D 입력과 외부 사전학습은 일반화할 때 주의해야 해.

기존 Google 수집기 2곳과 수집기 테스트의 미커밋 수정은 작업 시작 전부터 있던 내용 그대로야. 이번 작업에서 소스·설정·테스트를 추가 수정하지 않았고, commit·push·history 변경도 하지 않았어.

## 디스크 사용량 계측

작업 시작 **263.03 MiB** → 정리 직전 **294.88 MiB** → 최종 **275.44 MiB**. 정리 직후 회수량은 **19.46 MiB**, 산출물·검증 기록을 포함한 순증가는 **12.41 MiB**야. 1GiB/주간 200MiB 경고 기준에는 해당하지 않아.

| 경로 | 시작 KiB | 정리 직전 KiB | 최종 KiB |
|---|---:|---:|---:|
| `.git` | 1,724 | 1,724 | 1,724 |
| `.gitignore` | 8 | 8 | 8 |
| `.idea` | 28 | 28 | 28 |
| `.mypy_cache` | 0 | 18,380 | 0 |
| `.pytest_cache` | 0 | 20 | 0 |
| `.python-version` | 4 | 4 | 4 |
| `.ruff_cache` | 0 | 16 | 0 |
| `.venv` | 136,432 | 136,432 | 136,432 |
| `AGENTS.md` | 4 | 4 | 4 |
| `PROJECT_PLAN.md` | 28 | 28 | 28 |
| `README.md` | 20 | 20 | 20 |
| `WEEKLY_RUN.md` | 12 | 12 | 12 |
| `analysis` | 5,448 | 6,560 | 6,560 |
| `cache` | 106,336 | 114,264 | 114,264 |
| `catalog` | 3,332 | 4,492 | 4,492 |
| `config` | 4 | 4 | 4 |
| `knowledge` | 288 | 332 | 332 |
| `prompts` | 16 | 16 | 16 |
| `pyproject.toml` | 4 | 4 | 4 |
| `reports` | 5,092 | 5,832 | 5,588 |
| `runs` | 8,764 | 11,972 | 10,732 |
| `schemas` | 56 | 56 | 56 |
| `src` | 1,044 | 1,044 | 1,044 |
| `tests` | 572 | 572 | 572 |
| `uv.lock` | 128 | 128 | 128 |
