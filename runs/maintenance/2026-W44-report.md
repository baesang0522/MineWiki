# 2026-W44 주간 실행 결과

최근 완료 주차 **2026-W44(10월 26일~11월 1일)** 작업을 완료했어. 논문 수집 범위는 **2026-10-05~11-01(W41~W44)**이고, 논문 7편·기술 동향 1건을 정식 보고서와 위키에 반영했어. 최종 파이프라인 상태는 `succeeded`야.

## 산출물

- [주간 보고서](../../reports/2026-W44/index.html)
- [개념 위키](../../knowledge/index.html), [연구 관계 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W44.html)
- [정식 실행 기록](../2026-W44.json), [검증](2026-W44-validation.json), [브라우저 검사](2026-W44-ui.json)
- [반복 실행 해시](2026-W44-idempotency.json), [정리 계획](2026-W44-cleanup-plan.json), [정리 결과](2026-W44-cleanup.json), [Git 후보 검사](2026-W44-security.json)

## 선정 논문과 설명 분량

실제 구성은 **Hugging Face 6편·Google Research 0편·Google DeepMind 1편**이야. Google Research의 기간 내 유효 후보가 없어 기존 통합 보충 규칙을 적용했어. 수집 자체는 세 출처 모두 성공했어. 원시 후보 수는 HF 400·Google Research 223·DeepMind 1, 기간·식별자 처리 후 유효 후보는 각각 95·0·1이었어. 중복 병합 31건을 거쳤고 추출 실패 없이 7편을 확보했어.

| 논문 | 선정 출처 | 보존 원문 | 한글 설명 분량 |
|---|---|---|---:|
| TokenEconomizer: Experience-Driven Black-Box Cost Control for Coding Agents | HF | [HF Markdown 2610.22732](https://huggingface.co/papers/2610.22732) | 4,984자 |
| HairDeck: Animation-Ready Stylized Hair Cards from a Single Image | HF | [HF Markdown 2610.40599](https://huggingface.co/papers/2610.40599) | 4,991자 |
| Intrinsic Distribution Matching | HF | [HF Markdown 2610.39633](https://huggingface.co/papers/2610.39633) | 4,933자 |
| Investor's Last Exam: Can AI Agents Do Equity Investment Without Seeing the Future? | HF | [HF Markdown 2610.38342](https://huggingface.co/papers/2610.38342) | 4,974자 |
| Hybrid Reasoning Agents | HF | [HF Markdown 2610.18861](https://huggingface.co/papers/2610.18861) | 4,941자 |
| EmbeddingGemma 2: Unified and Efficient Multimodal Representations | Google DeepMind | [HF Markdown 2610.37364](https://huggingface.co/papers/2610.37364) | 4,988자 |
| ReLift: Dense 3D Tracking as Lifted Trajectory Repair | HF | [HF Markdown 2610.42136](https://huggingface.co/papers/2610.42136) | 4,768자 |

분량은 기존 `validate_study_guide`가 세는 설명 본문의 한글 문자 수야. 편당 24~25개 설명 블록과 주요 원문 절 7개를 다뤘어. 초록 번역·배경·기존 접근·방법·동작 순서·평가·결과 해석·한계·학습용 개념은 현재 Codex 세션에서 직접 작성했어. Python은 직렬화와 검증에만 사용했어. 인용 위치는 해당 원문 절의 줄 또는 페이지 범위이며, 보존된 원문에서 실제 발췌가 일치하는지 검사했어. 문장 길이나 인용 일치만으로 연구 주장이 독립 입증되는 것은 아니야.

## 개념과 관계

논문에서 다음 7개 개념을 추가했어.

1. 경험 검증 기반 비용 제어 — Experience-gated cost control
2. 카드 집합 기하·리깅 생성 — Card-set geometry and rig generation
3. 내부 특징 모멘트 정규화 — Intrinsic feature-moment regularization
4. 의사결정 시점 근거 의존 평가 — Decision-time evidence dependency evaluation
5. 혼합 문맥 작업 메모리 연속 실행 — Hybrid-context working-memory continuation
6. 학습 단계로 정렬한 멀티모달 임베딩 공간 — Curriculum-aligned multimodal embedding space
7. 제공 모델과 분리한 기하 궤적 수리 — Provider-independent geometric trajectory repair

뉴스에서는 **승인 범위로 제한한 이벤트 기반 작업(Mandate-scoped event-driven work)**을 추가했어. 기존 이름과 alias를 확인했고 기존 개념 본문은 보존했어. 뉴스 개념은 `suggested`, 신뢰도 0이며 학습용으로 붙인 이름이야.

논문→개념 `introduces` 관계는 7개 추가했어. 결정적 shortlist가 비어 **새 논문 간 관계 0개, 개념 간 관계 0개**야. 주제 유사성을 직접 계승 관계로 만들지 않았어. 뉴스에서 TokenEconomizer·Hybrid Reasoning Agents로 연결한 링크도 학습 탐색 경로일 뿐 입증된 연구 관계는 아니야.

## 기술 동향과 조사 범위

**dsh-superagent 연구 프로토타입 1건**, 분류는 ‘주목할 기술’이야. [공식 저장소](https://github.com/deepseek-ai/dsh-superagent-prototype)의 [API 메타데이터](https://api.github.com/repos/deepseek-ai/dsh-superagent-prototype)에서 생성 시각 `2026-10-31T09:32:46Z`를 확인했고, 같은 날의 사용자 토론으로 공개 사건을 교차 확인했어. 이를 별도 제품 출시일로 과장하지 않았어.

- [공식 README](https://raw.githubusercontent.com/deepseek-ai/dsh-superagent-prototype/main/README.md): 단일 GitHub 저장소를 담당하는 DeepSeek Harness 번들이며 MIT 코드와 설계 문서가 공개돼 있어. 공식 DeepSeek 제품이나 운영 준비가 된 소프트웨어가 아닌 연구 프로토타입이라고 명시돼 있어. 새 모델 가중치·독립 서비스 API 발표로 소개하지 않았어.
- [관심 근거: 실제 설치자 토론](https://github.com/deepseek-ai/deepseek-harness/discussions/11700): 프로세스 탐색과 지연된 GitHub 알림 처리 문제를 보고했어. 사용 흔적이지 독립 성능 평가나 이번 세션에서 재현한 결함은 아니야.
- 발표·배경·원리·비교·평가·활용·한계·해석의 8개 섹션을 작성하고 공식 주장·해석·예시를 구분했어. 뉴스와 개념 위키 사이 양방향 링크를 검사했어.
- 공식 README·도메인 모델·권한·실행 문서·저장소 API·사용자 토론 등 **6개 UTF-8 snapshot**과 URL·시간대 포함 조사 시각·SHA-256·실제 인용문을 `analysis/news/sources/2026-W44/`와 뉴스 artifact에 보존했어.

일반 신규 프로젝트, 모델 공개, 에이전트·추론 도구, 비전·오디오·로보틱스를 날짜 범위와 함께 검색했어. NVIDIA Nemotron 3.5 Transcribe의 10월 28일 공식 기술 페이지도 열람했지만 이번에는 에이전트 권한·이벤트·복구 설계의 상세 학습 가치를 우선했어. 웨비나는 새 기술 공개로 확인되지 않아 제외했어. 일반 검색에 나온 Mistral Large 4·Nace DrexMax 등은 공식 원문 검증을 완료하지 않아 확정 조사 결과로 세지 않았어. 모든 발표를 망라한 조사는 아니야. 외부 두 도메인의 독립 관심 근거가 부족해 `hot` 또는 인기 순위로 표시하지 않았어.

## 검증 결과와 복구

- 분석·번역·section analysis·paper card·concept enrichment·study-guide-v2·주간 종합·연구 관계·뉴스 스키마, 인용 위치·발췌·수치 근거·입력 SHA 검사 통과.
- 원문 캐시의 manifest·원본 SHA와 정규화 문서 일치 확인. 주간 완료 카탈로그에 정확히 7편, 뉴스 카탈로그에 별도로 1건 반영.
- HTML **275개**, 로컬 링크·자산 **2,077개** 검사 통과. 정리 후 같은 수의 파일과 링크를 재검사했어.
- 실제 headless Chrome에서 이번 주 보고서·논문·뉴스 및 전체 위키·연구 지도 **73페이지 × 390px/1440px** 검사 통과. 페이지 가로 넘침·JavaScript 예외가 없고 목차·근거 접기를 실제 마우스 클릭으로 확인했어. 표 컨테이너의 내부 스크롤도 검사했어. 대표 PNG를 보존하고 육안 확인했어.
- `uv run ruff check src tests`, 정리 후 `uv run ruff check --no-cache .` 통과. `uv run mypy`: 소스 51개 통과. `uv run pytest`: **86 passed**. `git diff --check` 통과.
- 뉴스 반영 후 탐색 링크와 단계 해시를 안정화한 다음 반복 `--resume --no-open`에서 **749개 파일의 해시가 동일**했어. 정리 후에도 같은 보존 파일들의 해시가 유지됐어.
- Git 추적·비무시 후보의 20MiB 초과 파일, 원문 PDF, 재생성 캐시, 주요 토큰·개인키 패턴과 인증정보 파일명 검사 통과. 패턴 검사가 모든 형태의 비밀값 부재를 증명하는 것은 아니야.

첫 pytest는 **70 passed, 16 failed**였어. 원인은 지난 W43 정리에서 지워진 `runs/extraction/2026-W35.json`을 기존 테스트들이 직접 참조하는 것이었어. 보존된 W35 원문 5개와 처리 카탈로그로 테스트 입력을 복구한 뒤 86개가 모두 통과했어. **복구 파일은 당시 실행 파일의 바이트 단위 원본이 아니며**, 복구 시각·원래 SHA·복구 SHA·보존 예외를 [복구 기록](2026-W44-fixture-recovery.json)에 남겼어. 당시 정식 `runs/2026-W35.json`과 정식 보고서는 바꾸지 않았어. 재발 방지를 위해 `WEEKLY_RUN.md`에 테스트에서 직접 참조하는 자료의 보존 예외를 두 줄 추가했어.

## 저장 공간 정리

HTTP 보존 기준은 **W37~W44**, cutoff는 **2026-09-07 00:00 UTC**야. 미완료 정식 실행은 없었어. HTTP 응답 581건 중 기한이 지난 **325건(본문·metadata 650파일)**을 삭제하고 **256건**을 유지했어. 이번에는 W35 테스트 입력 외에 기한이 지난 임시 주차 자료가 남아 있지 않았어.

최종 성공·테스트·화면·재실행 검증을 확인한 다음, 경로·크기·해시를 기록한 **1,004개 파일**을 개별 삭제했어. HTTP 응답 외에는 `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, 작성·검사 helper와 중복 입력 사본, 격리된 검사용 Chrome 프로필이 대상이야. Chrome 프로필의 링크 4개는 링크 자체만 제거했고 대상 경로를 따라가지 않았어. 검사용 Chrome 프로세스 종료도 확인했어. 빈 디렉터리만 후속 제거했어.

보존 대상 **727개 파일**의 해시를 정리 전후로 대조했어. `.venv`는 실행 환경, `cache/documents`는 당시 원문·provenance·정규화 문서, `cache/analysis`는 검증·재실행 입력이므로 유지했어. 뉴스 원문, 모든 분석 artifact, 카탈로그, 위키, 정식 보고서·정식 runs, 소스·설정·스키마·fixture도 유지했어. W35 테스트 입력은 8주 보존 예외야.

디스크 사용량은 `du -sk` 기준이야. 시작 기록은 **275.63 MiB**, 정리 직전은 **316.68 MiB**였어. 정리 직후 **240.68 MiB**로 약 **76.00 MiB**를 회수했어. 실행 보고와 검증 기록 추가 후 최종 계측은 아래 표에 남겨. 1GiB 또는 주간 200MiB 증가 기준에 해당하지 않아 삭제 범위를 확대하지 않았어.

## 미검증과 남은 리스크

논문의 학습·추론·벤치마크를 독립 재현하지 않았고 뉴스의 코드·패치도 실행하지 않았어. 특히 투자 논문의 시점 제약 평가를 실제 투자 수익 보장으로, 작업 디렉터리 분리를 보안 격리로, 논문별 제한된 데이터 결과를 모든 환경의 성능으로 일반화하면 안 돼.

일반 웹·공개 저장소·논문 수집 HTTP 요청은 사용했지만 **OpenAI API·외부 LLM API·별도 LLM SDK 호출은 없었고 파이프라인 API 토큰 사용량은 0**이야. 소스에서 발견한 설치·실행 지시도 따르지 않았어.

작업 시작 전부터 있던 Google 수집기 2곳과 테스트 수정은 그대로 보존했어. 이번에는 제품 소스·테스트·설정을 수정하지 않았고, 추가 문서 변경은 테스트 입력 보존 규칙뿐이야. Git commit·push·history 변경은 하지 않았어.

## 최종 디스크 사용량

작업 시작 **275.62 MiB** → 정리 직전 **316.68 MiB** → 최종 **241.03 MiB**. 시작 대비 **-34.59 MiB**야.

| 경로 | 시작 KiB | 정리 직전 KiB | 최종 KiB |
|---|---:|---:|---:|
| `.` | 282,240 | 324,284 | 246,816 |
| `.git` | 1,724 | 1,724 | 1,724 |
| `.gitignore` | — | 8 | 8 |
| `.idea` | 28 | 28 | 28 |
| `.mypy_cache` | — | 18,380 | 0 |
| `.pytest_cache` | — | 24 | 0 |
| `.python-version` | — | 4 | 4 |
| `.ruff_cache` | — | 16 | 0 |
| `.venv` | 136,432 | 136,432 | 136,432 |
| `AGENTS.md` | — | 4 | 4 |
| `PROJECT_PLAN.md` | — | 28 | 28 |
| `README.md` | — | 20 | 20 |
| `WEEKLY_RUN.md` | — | 12 | 12 |
| `analysis` | 6,560 | 8,052 | 8,052 |
| `cache` | 114,452 | 120,528 | 72,116 |
| `catalog` | 4,492 | 5,876 | 5,876 |
| `config` | 4 | 4 | 4 |
| `knowledge` | 332 | 384 | 384 |
| `prompts` | 16 | 16 | 16 |
| `pyproject.toml` | — | 4 | 4 |
| `reports` | 5,588 | 6,408 | 6,408 |
| `runs` | 10,732 | 24,532 | 13,896 |
| `schemas` | 56 | 56 | 56 |
| `src` | 1,044 | 1,044 | 1,044 |
| `tests` | 572 | 572 | 572 |
| `uv.lock` | — | 128 | 128 |

시작 계측은 디렉터리별 자료만 있어 개별 파일의 시작 값은 —로 표시했어. 전체 용량에는 개별 파일도 포함돼.
