# 2026-W37 주간 실행 완료 보고

- 상태: `succeeded`, 목표 5편 중 5편 처리 및 카탈로그 반영 완료.
- 완료 주차: 2026-W37 (2026-09-07~2026-09-13).
- 4주 수집 범위: 2026-08-17~2026-09-13, W34~W37.
- 중단 복구: 보존된 원문 5편의 원본 SHA와 추출 기록 일치를 확인하고 로컬 artifact 작성부터 재개했다.
- 실행 기록: [정식 run](../2026-W37.json), [검증 세부 기록](2026-W37-validation.json), [정리 파일 전체 목록](2026-W37-cleanup.json).

## 선정 논문과 해설

선정 출처는 모두 Hugging Face Papers다. Google Research/DeepMind의 부족분은 기존 선정 규칙에 따라 통합 후보로 보충했다. 이미 처리된 W35 논문과 중복 없이 새 논문 5편을 추가하여 처리 카탈로그는 총 10편이다. 설명 분량은 raw 원문 인용을 제외한 상세 가이드의 한글 음절 수이며, 블록 수는 설명·결과·비교·용어 항목을 센 값이다.

| 논문 | 원문 추출 출처 | 한국어 해설 | 설명 블록 |
|---|---|---:|---:|
| AutoResearch: Insight In, Hallucination Out | [arxiv_html](https://arxiv.org/html/2608.17906) | 5,344자 | 30 |
| AuK Technical Report: An Open-Source Foundational Model for Speech Generation and Editing | [huggingface_markdown](https://huggingface.co/papers/2609.08936) | 5,550자 | 31 |
| LightNav-0: Eliciting VLM Spatial Intelligence for Generalist Embodied Navigation | [arxiv_html](https://arxiv.org/html/2608.30935) | 5,344자 | 30 |
| Show-Harness: Just a VLM Agent Can Play Robots | [arxiv_html](https://arxiv.org/html/2609.10522) | 5,290자 | 30 |
| Programmable World Model | [huggingface_markdown](https://huggingface.co/papers/2609.10540) | 5,375자 | 30 |

각 논문에 `section-analyses.json`, `paper-analysis.json`, `paper-card-input.json`, `concept-enrichment.json`, `study-guide.json`을 작성했다. 초록 한국어 번역, 배경, 기존 접근, 방법별 입력·처리·출력, 실험 조건, 결과 해석과 한계를 포함한다. 저자 주장과 Codex 해석, 배경 지식은 provenance로 구분한다.

## 위키와 관계

기존 개념 11개를 보존하고 다음 6개를 추가해 총 17개다.

- Evidence-grounded autonomous research — 근거 기반 자율 연구
- Task-routed audio distillation — 작업별 분기 음성 증류
- Dual-channel navigation pointing — 내비게이션 이중 채널 가리키기
- Physically grounded semantic action interface — 물리 실행에 연결된 의미 행동
- Executable world state — 실행 가능한 세계 상태
- State-augmented box control compilation — 상태 확장 상자 제어 컴파일

논문→개념 `introduces` 관계 6건은 원문 근거를 갖춘 `paper_evidence / verified`다. Executable world state → State-augmented box control compilation의 선수 개념 관계 1건은 `model_background / suggested`로 유지했다. 논문 간 결정적 shortlist가 비어 있어 논문→논문 관계는 새로 만들지 않았다. 주제별 함께 읽기는 주간 종합에만 설명했다.

## 검증

- 원본 문서 SHA, 추출 기록, Pydantic 스키마, 원문 excerpt·섹션·줄 범위 및 정량 주장 검증 통과.
- 분석 5편의 로컬 분석 파이프라인 성공. 상세 가이드 5편의 문서·분석·paper card·개념 카탈로그 SHA 검증 통과.
- 정식 주간 HTML 1개와 논문별 HTML 5개 생성. 위키와 연구 맵을 포함한 HTML 25개의 구조·내부 링크·상대 경로·fragment 검증 통과.
- Ruff format 68파일, Ruff check 통과. mypy 48소스 파일 통과. pytest 74개 통과. `git diff --check` 통과.
- 반복 `--resume` 성공: 분석·카탈로그·위키·W35/W37 보고서와 실행 기록을 포함한 109파일의 바이트 해시 변화 없음.
- Git 대상에서 20MB 초과 파일, 새 원문 PDF·재생성 캐시, 검사한 주요 비밀키 패턴 없음.
- OpenAI API·외부 LLM API·별도 LLM SDK 호출 없음. 현재 Codex 세션이 과학적 해설을 직접 작성했고 Python은 직렬화·근거 대조·해시·렌더링을 수행했다. 파이프라인의 외부 모델 API token usage는 0이며 Codex 세션 자체의 사용량을 뜻하지 않는다.

## 이번 실행에 필요했던 코드 보완

- 장식된 arXiv 문서 제목이 전체 본문을 중복 추출하는 문제를 수정하고 parser version을 올렸다. W37 원문을 다시 추출했으며 기존 완료 주차 보고서와 artifact는 다시 쓰지 않았다.
- 새 논문에도 최소 7개 주요 절, 한글 4,500자, 단계별 깊이 및 공통 근거 검증을 적용한다. W35의 논문별 추가 검증은 유지한다.
- 개념 카탈로그의 이전 바이트를 SHA 이름의 snapshot으로 보존하고 기존 가이드는 그 입력 해시로 검증한다. snapshot 자체의 해시와 현재 링크 존재도 검사한다.
- 주간 재개가 이전 주차의 논문 관계를 제거하지 않도록 하고 전체 paper catalog로 endpoint를 검증한다.
- 연구 맵의 오래된 ‘논문 한 편’ 문구를 실제 논문 수와 관계 기준으로 교체했다.

## 제한과 수동 확인 대상

- 수집 단계의 arXiv 메타데이터 보강은 HTTP 429로 실패한 기록이 남아 있다. 기본 소스와 확보된 정확 날짜로 후보를 선정했으며 5편의 원문 수집·검증·정식 실행은 성공했다. 이 선택적 보강 실패를 성공으로 바꾸어 기록하지 않았다.
- Show-Harness의 주요 비교 표는 추출본에서 자리표시자로 남았다. 누락된 표 수치를 추측하지 않고 본문에 명시된 정밀도·플러그인·행동 표현 실험만 인용했다. 그 표 전체의 상세 순위가 필요하면 원래 렌더링된 논문을 수동 확인해야 한다.
- 논문 실험의 독립 재현은 수행하지 않았다. LightNav-0의 현실 이전은 정성 평가이고 Programmable World Model의 상태 지표는 개체별 정밀 대응을 요구하지 않는다는 범위를 해설에 명시했다.

## 저장 공간 정리

- 최초 시작: 242,428 KiB (236.7 MiB). 중단 후 재개 시점: 247,704 KiB (241.9 MiB).
- 도구 캐시 정리 직전: 249,736 KiB (243.9 MiB).
- 정리 직후: 203,848 KiB (199.1 MiB), 약 44.8 MiB 회수. 실행 보고 파일 저장 뒤 최종 측정값은 아래에 기록한다.
- 삭제: `.mypy_cache`, `.pytest_cache`, `.ruff_cache` 내부 파일과 확인된 `.DS_Store`를 합해 35파일. 직렬화 완료된 작성용 임시 Python/YAML 6파일도 삭제했다. 정확한 개별 경로와 크기는 cleanup JSON에 있다.
- HTTP 보존 시작일은 최근 완료 8주인 W30~W37의 시작 2026-07-20이다. `metadata.json.retrieved_at` 기준 만료 항목은 0건이고 미완료 정식 실행도 없다.
- W35/W37의 preview·extraction·analysis 및 대응 임시 run은 보존 범위 안이므로 삭제하지 않았다.
- `.venv`는 실행 환경, `cache/documents`는 당시 원문과 provenance, `cache/analysis`는 검증과 재개에 필요하므로 유지했다. 정식 분석·카탈로그·위키·보고서·run과 소스·설정·schema·fixture도 보존했다.
- 심볼릭 링크를 따라 삭제하지 않았고 정확한 저장소 내부 경로만 개별 삭제했다. Git commit·push·history 변경은 하지 않았다.
- 프로젝트는 1GB 미만이고 최초 시작 대비 200MB 증가 조건에도 해당하지 않는다. 다만 이전 주차의 저장 용량 기록이 없어 실제 주간 증가량은 확정하지 않는다.

아래는 도구 캐시 정리 직전/직후의 최상위 항목 용량이며 단위는 KiB다.

| 경로 | 정리 전 | 정리 후 |
|---|---:|---:|
| `.DS_Store` | 12 | 0 |
| `.git` | 1,328 | 1,328 |
| `.gitignore` | 8 | 8 |
| `.idea` | 28 | 28 |
| `.mypy_cache` | 45,780 | 0 |
| `.pytest_cache` | 24 | 0 |
| `.python-version` | 4 | 4 |
| `.ruff_cache` | 24 | 0 |
| `.venv` | 136,432 | 136,432 |
| `AGENTS.md` | 4 | 4 |
| `PROJECT_PLAN.md` | 28 | 28 |
| `README.md` | 16 | 16 |
| `WEEKLY_RUN.md` | 8 | 8 |
| `analysis` | 1,712 | 1,692 |
| `cache` | 59,664 | 59,664 |
| `catalog` | 364 | 364 |
| `config` | 4 | 4 |
| `knowledge` | 120 | 120 |
| `prompts` | 16 | 16 |
| `pyproject.toml` | 4 | 4 |
| `reports` | 1,408 | 1,380 |
| `runs` | 1,104 | 1,104 |
| `schemas` | 44 | 44 |
| `src` | 956 | 956 |
| `tests` | 516 | 516 |
| `uv.lock` | 128 | 128 |

## 산출물 경로

- [주간 보고서](../../reports/2026-W37/index.html)
- [개념 위키](../../knowledge/index.html)
- [연구 관계 지도](../../knowledge/research-map.html)
- [주간 종합 artifact](../../analysis/weeks/2026-W37/weekly-synthesis.json)

최종 프로젝트 용량: 203,864 KiB.
