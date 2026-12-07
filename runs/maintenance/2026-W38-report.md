# 2026-W38 주간 실행 완료 보고

- 최종 상태: `succeeded`, 목표 5편 모두 처리. 처리 카탈로그는 기존 10편을 보존하여 총 15편.
- 기준일: 2026-09-21. 최근 완료 ISO 주차: **2026-W38 (2026-09-14~2026-09-20)**.
- 4주 수집 범위: **2026-W35~W38 (2026-08-24~2026-09-20)**.
- [정식 실행 기록](../2026-W38.json), [논문별 분석·위키 검증 기록](2026-W38-paper-validation.json), [최종 검증](2026-W38-validation.json), [정리 내역](2026-W38-cleanup.json).

## 선정 논문과 설명 분량

선정 출처는 모두 Hugging Face Papers다. 기존 처리 식별자를 제외하고 Google Research/DeepMind 할당 부족분을 기존 통합 후보 규칙으로 보충했다. 원문은 모두 arXiv HTML이며 당시 원문 바이트, SHA, provenance와 정규화 문서를 보존했다. 아래 분량은 원문 인용을 제외한 상세 가이드의 한글 음절 수다.

| 논문 | 수집 출처 | 원문 | 한국어 해설 | 설명 블록 |
|---|---|---|---:|---:|
| Apodex 1.1: Scaling Agentic Intelligence for Complex Work | [HF Papers](https://huggingface.co/papers/2608.23283) | [arXiv HTML](https://arxiv.org/html/2608.23283) | 5,257자 | 27 |
| SoL-Pi: Recursively Scaling Auto-Research Loops for Efficient Agent Harness | [HF Papers](https://huggingface.co/papers/2609.20519) | [arXiv HTML](https://arxiv.org/html/2609.20519) | 5,119자 | 27 |
| Dream-RSI: Recursive Self-Improvement through Evolving Worlds | [HF Papers](https://huggingface.co/papers/2609.14858) | [arXiv HTML](https://arxiv.org/html/2609.14858) | 5,167자 | 27 |
| WeVisDoc: From Coverage to Capability for Robust End-to-End Document Parsing | [HF Papers](https://huggingface.co/papers/2609.20423) | [arXiv HTML](https://arxiv.org/html/2609.20423) | 5,132자 | 27 |
| JEPA-Anything: Learning Predictive Models across Different Worlds | [HF Papers](https://huggingface.co/papers/2609.20800) | [arXiv HTML](https://arxiv.org/html/2609.20800) | 5,266자 | 28 |

각 논문에 `section-analyses.json`, `paper-analysis.json`, `paper-card-input.json`, `concept-enrichment.json`, `study-guide.json`을 작성했다. 초록 한국어 번역, 배경, 기존 접근, 단계별 동작, 실험 조건, 수치와 해석, 한계, 용어와 자가 점검을 포함한다. 가이드마다 주요 절 8개를 설명하고 저자 주장·측정 결과·Codex 해석·일반 배경을 구분했다.

Apodex는 시스템, SoL-Pi와 Dream-RSI는 에이전트 하네스, WeVisDoc과 JEPA-Anything은 모델·알고리즘 논문으로 구성했다. 연구 의제나 이론 전용 논문으로 바꾸어 설명하지 않았다. 주간 종합은 주제상 함께 읽을 이유를 제시하되 직접적인 논문 확장 관계와 구분한다.

## 위키와 연구 관계

새 개념 5개를 추가하여 총 22개가 되었다.

- [Claim-scoped asymmetric verification](../../knowledge/concepts/claim-scoped-asymmetric-verification.html): 주장 단위 비대칭 검증.
- [Recoverable observation projection](../../knowledge/concepts/recoverable-observation-projection.html): 원본 재조회가 가능한 관찰 투영.
- [Discovery-tree replay policy optimization](../../knowledge/concepts/discovery-tree-replay-policy-optimization.html): 발견 이력을 재생하는 탐색 정책 최적화.
- [Residual-audited target-token allocation](../../knowledge/concepts/residual-audited-target-token-allocation.html): 검토된 잔여 오류에 따른 출력 토큰 배분.
- [Orthogonal predictive factorization](../../knowledge/concepts/orthogonal-predictive-factorization.html): 직교 예측 분해와 상태 합성.

논문→개념 `introduces` 관계 5건은 원문 근거를 갖춘 `paper_evidence / verified`로 추가했다. 기존 관계는 보존하여 전체 관계는 25건이다. 결정적 논문 shortlist가 비어 논문→논문 관계는 0건 추가했다. 새 개념 간 필수 선수 관계를 뒷받침하는 충분한 근거가 없어 개념→개념 관계도 0건 추가했다. 관계를 채우기 위한 임의 연결은 만들지 않았다.

## 검증 결과

- 원문 바이트 SHA와 정규화 문서·추출 실행 기록의 일치 확인.
- 논문별 Pydantic 스키마, 원문 excerpt·섹션·위치, 정량 주장과 모든 입력 해시 검증 통과.
- 분석 파이프라인 5편 성공, 상세 가이드 5편의 분량·주요 절·방법 설명 깊이·provenance 검증 통과.
- 주간 HTML 1개와 논문 상세 HTML 5개 생성. 위키·이전 정식 보고서까지 포함한 HTML 42개, 내부·상대 링크 및 fragment 444개 검증 통과.
- 반복 `--resume` 성공. 분석·카탈로그·위키·정식 보고서·정식 주간 및 위키 run 162파일의 바이트 해시 변화 없음.
- 저장소 전체 `ruff format --check --no-cache .`: 69파일 통과. `ruff check --no-cache .` 통과.
- mypy: 48소스 파일 통과. `uv run pytest`: **76개 통과**. `git diff --check` 통과.
- Git 추적 및 새 추적 후보 파일에 20MB 초과 파일, 원문 PDF, 재생성 캐시 본체 및 검사한 주요 비밀키 패턴 없음. 기존 `cache/.gitkeep`은 빈 디렉터리 유지 파일로 구분했다. 이 검사는 모든 가능한 비밀 형식을 증명하는 검사가 아니다.
- OpenAI API, 외부 LLM API, 별도 LLM SDK 호출 없음. 과학적 설명은 현재 Codex 세션이 작성했고 Python은 직렬화·해시·원문 대조·렌더링에 사용했다. 파이프라인 외부 모델 token usage는 0이며 Codex 세션 자체의 토큰 사용량을 의미하지 않는다. 공개 논문 수집용 네트워크 요청은 수행했다.

## 필요한 최소 코드 수정

Dream-RSI의 `Appendix C Discovered Programs`가 일반 본문으로 분류되어 긴 코드 부록이 24,000자 배치 한계를 넘었다. 공통 파서에서 설명이 붙은 Appendix 제목을 인식하고 더 깊은 하위 절에 부록 유형을 적용하도록 수정했다. 동급의 비부록 절에서는 상속을 종료한다. 파서 버전은 `document-sections-v4`로 올렸으며 Markdown/HTML 회귀 사례 2개를 추가했다.

이번 W38의 원문 5편만 저장된 원본으로 재추출했다. 원문 자체는 바꾸지 않았고 기존 완료 W35/W37 보고서와 분석 artifact를 다시 작성하지 않았다. 작업 시작 전에 이미 존재하던 소스·README·카탈로그 변경은 되돌리지 않았다. Tool 이름·입출력 schema·파일/명령 안전 정책은 변경하지 않았다.

## 실패 및 수동 검토 범위

- 선택적 arXiv 메타데이터 보강은 **HTTP 406**으로 실패했다. 다른 수집 소스의 정확 날짜와 메타데이터, 5편의 arXiv 원문으로 정식 실행은 성공했다. 실패를 성공으로 바꾸어 기록하지 않았다.
- 모든 실험 수치는 저자 보고이며 독립 재현하지 않았다.
- Apodex의 온라인 전용 종합 단계는 오프라인 성능 평가에 포함되지 않는다. 본문이 소개하는 부록 사례와 실제 부록 제목이 어긋난 부분은 사례별 성과로 연결하지 않았다.
- SoL-Pi의 효율 구성은 평균 점수·일부 과제 완료 수 하락을 동반한다. 논문의 고정 가격표와 탐색 비용 회수 문제를 현재 서비스 비용 안내로 바꾸지 않았다.
- Dream-RSI의 비악화 보장은 고정된 재생 이력에 한정되며 발견 호출 수는 전체 정책 개발 금전 비용이 아니다.
- WeVisDoc의 추가 단계 비교는 여러 개입과 계속 학습을 함께 포함한다. 재배분 하나의 인과 효과로 설명하지 않았다.
- JEPA-Anything 추출본에서 정리·증명 제목에 상위 절 내용이 반복되는 부분은 독립 증거로 중복 계산하지 않았다. 임상 예측 그림의 구체적인 평균 PRAUC는 텍스트에 없어 추측하지 않았다. 해당 그림의 세부 수치가 필요하면 원문 시각 자료 확인이 필요하다. 생물 실험을 사람 대상 임상 효능이나 치료 권고로 해석하지 않았다.
- 위 제한 외에 완료를 막는 pending artifact는 없다.

## 저장 공간 정리

- 작업 시작: **203,892 KiB (199.1 MiB)**.
- 정리 직전: **234,408 KiB (228.9 MiB)**.
- 정리 직후: **215,824 KiB (210.8 MiB)**. 약 **18.1 MiB** 회수.
- 삭제 41파일: mypy 캐시 19개, pytest 캐시 4개, Ruff 캐시 5개, `.DS_Store` 3개, 이번 작성·검증용 임시 파일 10개. 비어 있는 해당 도구 캐시 및 임시 디렉터리도 제거했다. 개별 경로와 크기는 cleanup JSON에 있다.
- HTTP 보존 기준은 완료 8주인 **W31~W38**, `retrieved_at`의 UTC 날짜 기준 **2026-07-27 이후**다. 만료 항목은 0건이고 미완료 실행은 없다.
- `reports/preview`, `reports/extraction`, `reports/analysis` 및 대응 임시 run에서 보존 기한이 지난 완료 주차는 없어 삭제하지 않았다.
- `.venv`는 실행 환경이므로 보존했다. `cache/documents`는 당시 원문·출처·정규화 문서, `cache/analysis`는 검증·재개에 필요하여 보존했다. 최근 HTTP 캐시와 정식 분석·카탈로그·위키·보고서·run, 소스·설정·schema·fixture도 보존했다.
- 심볼릭 링크를 따라가지 않고 저장소 내부의 확인된 개별 파일만 삭제했다. Git 추적 파일은 삭제 대상에서 제외했다.
- 이전 W37 보고의 최종 용량 203,864 KiB 대비 순증은 약 11.7 MiB다. 프로젝트 1GB 초과 및 주간 200MB 증가 조건에 해당하지 않는다.
- Git commit, push, history 변경은 수행하지 않았다.

## 산출물

- [주간 보고서](../../reports/2026-W38/index.html)
- [논문별 상세 페이지 디렉터리](../../reports/2026-W38/papers/)
- [개념 위키](../../knowledge/index.html)
- [연구 관계 지도](../../knowledge/research-map.html)
- [주간 종합 artifact](../../analysis/weeks/2026-W38/weekly-synthesis.json)

정리 전후 최상위 항목 용량은 KiB 기준이다.

| 경로 | 정리 전 | 정리 후 |
|---|---:|---:|
| `.DS_Store` | 12 | 0 |
| `.git` | 1,328 | 1,328 |
| `.gitignore` | 8 | 8 |
| `.idea` | 28 | 28 |
| `.mypy_cache` | 18,316 | 0 |
| `.pytest_cache` | 20 | 0 |
| `.python-version` | 4 | 4 |
| `.ruff_cache` | 20 | 0 |
| `.venv` | 136,432 | 136,432 |
| `AGENTS.md` | 4 | 4 |
| `PROJECT_PLAN.md` | 28 | 28 |
| `README.md` | 16 | 16 |
| `WEEKLY_RUN.md` | 8 | 8 |
| `analysis` | 2,472 | 2,456 |
| `cache` | 69,084 | 69,084 |
| `catalog` | 712 | 712 |
| `config` | 4 | 4 |
| `knowledge` | 148 | 148 |
| `prompts` | 16 | 16 |
| `pyproject.toml` | 4 | 4 |
| `reports` | 2,044 | 2,044 |
| `runs` | 2,052 | 1,852 |
| `schemas` | 44 | 44 |
| `src` | 956 | 956 |
| `tests` | 520 | 520 |
| `uv.lock` | 128 | 128 |

실행 보고 저장 후 최종 용량: 215,844 KiB.
