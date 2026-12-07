# 2026-W42 주간 실행 완료 보고

- 실행일: 2026-10-20 KST. 최신 완료 주차: **2026-W42, 10월 12~18일**.
- 논문 수집: **2026-09-21~2026-10-18**, 4주 슬라이딩 윈도우.
- 최종 상태: `succeeded`, **논문 7편 + 기술 동향 1건**. 논문 완료 카탈로그와 별도 뉴스 카탈로그 반영 완료.
- `WEEKLY_RUN.md` 전체 지침을 적용했다. 제품 소스·설정·스키마·테스트는 변경하지 않았고 작업 시작 전 변경분을 보존했다.

## 선정과 원문

기본 목표는 HF 5 / Google Research 1 / DeepMind 1이었다. 현재 수집 결과 DeepMind 후보는 0편이었고, Google Research의 **Learned Task Relationships in Multi-task Models** (`doi:10.1145/3773078.3831878`)는 지원 가능한 arXiv 원문이 없어 추출에 실패했다. 기존 통합 보충 규칙으로 DiscoveryRSI와 DLite를 포함해 **최종 HF 7 / Google Research 0 / DeepMind 0**을 처리했다. 이는 수집기에서 확보한 후보의 범위이며 해당 기관에 실제 발표가 전혀 없다는 뜻은 아니다.

아래 링크는 각 논문의 실제 추출 출처다. 7편 모두 보존된 Hugging Face Markdown을 사용했고 원문·출처·정규화 문서는 `cache/documents/`에 유지했다. 분량은 기존 검증기가 계산한 한글 문자 수이며 공백·영문을 포함한 전체 문자 수가 아니다.

| 논문 / 원문 링크 | 선정 / 원문 형식 | 한글 문자 | 설명 블록 | 주요 원문 절 |
|---|---|---:|---:|---:|
| [Harness^2: Recursive Agent Harnessing for an Open World](https://huggingface.co/papers/2610.14224) | HF / HF Markdown | 5,414 | 30 | 8 |
| [MOSS-Image Technical Report](https://huggingface.co/papers/2610.23374) | HF / HF Markdown | 5,246 | 30 | 8 |
| [Has GPT-6-Astra Achieved Embodied Intelligence?](https://huggingface.co/papers/2610.22471) | HF / HF Markdown | 5,284 | 31 | 8 |
| [Any Time, Any Space: A World-State-Centric Framework for Agentic Video Generation](https://huggingface.co/papers/2610.20571) | HF / HF Markdown | 5,259 | 30 | 8 |
| [RSI-Anything: Unlocking Recursive Self-Improvement with World Models](https://huggingface.co/papers/2610.13912) | HF / HF Markdown | 5,334 | 30 | 8 |
| [DiscoveryRSI: Recursively Learning to Discover Valuable Hypotheses](https://huggingface.co/papers/2610.23839) | HF / HF Markdown | 5,139 | 30 | 8 |
| [DLite: History-free Speculative Decoding for Agentic AI](https://huggingface.co/papers/2610.23787) | HF / HF Markdown | 5,115 | 30 | 8 |

각 논문의 `section-analyses`, `paper-analysis`, `paper-card-input`, `concept-enrichment`, `study-guide` 총 35개 artifact와 주간 종합·관계·뉴스 artifact를 작성했다. 현재 Codex 세션이 한국어 해설을 직접 작성했고 Python은 직렬화·해시·기존 검증에 사용했다. 배경·기존 접근·작동 과정·평가·수치 해석·한계와 원문 위치를 연결했다. 초록 번역은 각 `paper-analysis.json`의 `abstract_ko`에 포함된다.

## 개념과 관계

새 개념 7개를 추가하고 각 논문에서 해당 개념으로 `introduces` 관계 7개를 반영했다.

- Harness² → [Contrastive harness improvement](../../knowledge/concepts/contrastive-harness-improvement.html)
- MOSS-Image → [Intent-to-layout specification](../../knowledge/concepts/intent-to-layout-specification.html)
- 체화 평가 → [World-clock embodied evaluation](../../knowledge/concepts/world-clock-embodied-evaluation.html)
- ATAS → [Validation-gated scene-event memory](../../knowledge/concepts/validation-gated-scene-event-memory.html)
- RSI-Anything → [Compatibility-gated policy-model retention](../../knowledge/concepts/compatibility-gated-policy-model-retention.html)
- DiscoveryRSI → [Provenance-bounded hypothesis credit](../../knowledge/concepts/provenance-bounded-hypothesis-credit.html)
- DLite → [Target-conditioned local drafting](../../knowledge/concepts/target-conditioned-local-drafting.html)

결정적 논문 관계 shortlist가 비어 있어 **논문 간·개념 간 관계는 추가하지 않았다**. DiscoveryRSI가 언급한 RSI-Anything과의 향후 연계도 이미 검증된 통합 결과로 바꾸지 않았다. 주제 묶음과 읽기 순서는 학습 안내다. 기존 Orthogonal predictive factorization 개념은 RSI 가이드의 추가 읽기로 연결했다.

## 기술 동향

**FLUX 3 Image Klein 1건**, 발표일 2026-10-15, 조사일 2026-10-20. 공식 출시 자료·모델 카드·Diffusers 문서·업샘플러 카드·통합 안내·커뮤니티 MLX 이식의 원문 6개를 UTF-8 snapshot으로 보존했다. URL·시간대 포함 수집 시각·SHA-256·실제 인용문을 검증했다.

- 공식 발표: [BFL 발표문](https://bfl.ai/blog/flux-3-image-klein).
- 관심 근거: [VisualInference 커뮤니티 MLX 이식](https://huggingface.co/VisualInference/FLUX-3-Image-Klein-MLX-8bit). 같은 도메인의 공개 이식을 독립 종합 성능 검증으로 세지 않았으며 **‘주목할 기술’**로 분류했다.
- 선정 이유: 가중치·추론 코드·배치 명세·캡션 확장을 함께 학습할 수 있는 비중복 발표다. 이미 선정한 MOSS 논문 자체의 발표와는 별도 사건이다.
- 발표·배경·원리·비교·평가·활용·한계·해석 8개 절을 작성했다. MOSS와 공유하는 기존 개념 본문을 보존하고 뉴스별 해설을 누적했다. 뉴스↔위키 양방향 및 관련 논문 탐색 링크를 검증했다.
- 새 모델·추론/서빙·에이전트·비전·오디오·로보틱스를 날짜 범위 포함 일반 검색과 공식 자료로 조사했다. vLLM 0.32.0은 확인했으나 이번 선정은 FLUX에 집중했고, 출시일을 확정하지 못한 Nemotron 3.5 VL과 기술 근거 없는 투자·행사 기사는 제외했다. 추가 비중복 오디오 발표는 확보하지 못했다.
- 조사 제한: Hacker News에서 이 사건의 독립 토론을 확보하지 못했고 두 외부 도메인의 실질적 관심도 입증하지 않았다. HF raw README의 401은 공개 HTML로 복구했다. 모델 카드와 최신 Diffusers 문서의 업샘플러 자동 실행 설명 차이는 한계에 명시했다.

원문과 메타데이터: [뉴스 snapshot 디렉터리](../../analysis/news/2026-W42/) · [뉴스 artifact](../../analysis/weeks/2026-W42/news.json).

## 검증

- 개별 `--analyze-paper` 7회와 전체 `--resume` 성공. 분석·개념·학습 가이드의 스키마, 원문 인용 위치, 수치 표시, 입력 SHA 및 개념 snapshot 검증 통과.
- **223개 HTML, 내부 링크·자산 1,536개** 검사: 누락 파일·잘못된 fragment·workspace 밖 상대 경로 없음.
- **57개 페이지 × 390px·1440px**: 가로 넘침 없음. 실제 마우스 입력으로 목차 이동과 근거 접기를 확인하고 모바일 논문 표 7개의 내부 가로 스크롤을 확인했다. 격리된 headless Chrome을 사용했고 대표 스크린샷 4개를 시각 확인했다.
- `uv run ruff check --no-cache .` 통과, `uv run mypy src` **50개 소스 파일 통과**, `uv run pytest` **86개 통과**, `git diff --check` 통과.
- 재실행 불변성: 뉴스 반영 후 첫 resume에서 `runs/2026-W42.json`의 개념 카탈로그 해시만 갱신됐고 HTML·artifact·카탈로그는 동일했다. 다음 resume에서는 **447개 파일이 실행 기록까지 SHA-256 동일**했다.
- 작업 시작 시 저장한 기존 소스·테스트 해시와 일치한다. Git 추적·추적 후보 573개 파일 검사에서 20MiB 초과 파일, 원문 PDF, 재생성 캐시, 주요 인증정보 패턴이 발견되지 않았다. `.gitkeep`은 제외했다. 이는 패턴 검사이며 모든 형태의 비밀값 부재를 보증하는 정밀 보안 감사는 아니다.
- 외부 LLM API·OpenAI API·별도 LLM SDK 호출 **0회**, 파이프라인 기록 API token usage **0**. 공개 웹 조회와 로컬 검증만 수행했다. commit·push·history 변경 없음.

검증 기록: [분량·링크·검사](2026-W42-validation.json) · [화면 검사](2026-W42-ui.json) · [불변성](2026-W42-idempotency.json) · [스크린샷](2026-W42-ui/).

## 저장 공간 정리

`du -sk`의 디스크 할당량 기준이다. 작업 시작 기록 **257,052 KiB (251.03 MiB)** → 정리 직전 **287,960 KiB (281.21 MiB)** → 보고 자료 포함 최종 **269,344 KiB (263.03 MiB)**.

정리 직후는 269,320 KiB였으며, 정리 직전 대비 **18.20 MiB**의 할당 공간을 회수했다. 삭제한 파일은 **37개**, 파일 내용 합계 **15,176,425 bytes (14.47 MiB)**다. 할당량과 파일 내용 크기는 다르다. 보고서·삭제 목록을 저장하면서 소량 증가한 최종 수치를 따로 기록했다.

| 디렉터리 | 시작 KiB | 정리 전 KiB | 최종 KiB |
|---|---:|---:|---:|
| `.venv` | 136,432 | 136,432 | 136,432 |
| `cache` | 100,884 | 106,336 | 106,336 |
| `analysis` | 4,388 | 5,448 | 5,448 |
| `catalog` | 2,332 | 3,332 | 3,332 |
| `knowledge` | 248 | 288 | 288 |
| `reports` | 4,108 | 5,092 | 5,092 |
| `runs` | 6,400 | 8,964 | 8,764 |
| `src` | 1,044 | 1,044 | 1,044 |
| `tests` | 572 | 572 | 572 |
| `.mypy_cache` | 0 | 18,380 | 0 |
| `.pytest_cache` | 0 | 20 | 0 |
| `.ruff_cache` | 0 | 16 | 0 |

삭제한 것은 `.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/`, 이번 세션의 작성용 Python 임시 파일 9개와 해당 bytecode다. 정확한 상대 경로와 삭제 전 SHA를 [삭제 계획](2026-W42-cleanup-plan.json), 실행 결과를 [정리 기록](2026-W42-cleanup.json)에 보존했다. 심볼릭 링크를 따라가지 않았고 각 파일의 경로·SHA를 확인한 뒤 개별 삭제했다. `.DS_Store`는 없었다.

최근 8개 완료 주차는 **2026-W35~W42**, 보존 시작일은 **2026-08-24**다. HTTP metadata의 `retrieved_at`을 확인한 결과 516건 모두 기한 내여서 삭제 0건이다. 미완료 정식 주간 실행은 없고 임시 preview/extraction/analysis 자료도 모두 보존 범위 안이다.

`.venv`는 실행 환경, `cache/documents`는 당시 원문·provenance, `cache/analysis`는 검증·재실행 근거이므로 유지했다. `analysis/news` 원문 snapshot, 분석 artifact, 카탈로그, 개념 위키, 정식 보고서·실행 기록과 이전 완료 주차도 보존했다. 프로젝트는 1GiB 미만이며 시작 대비 증가는 12.00 MiB로 200MiB 기준 미만이다. 정리 범위를 넓힐 이유가 없다.

## 산출물과 남은 한계

- [주간 보고서](../../reports/2026-W42/index.html)
- [논문별 상세 페이지](../../reports/2026-W42/papers/)
- [기술 동향 HTML](../../reports/news/2026-W42.html)
- [개념 위키](../../knowledge/index.html) · [연구 관계 지도](../../knowledge/research-map.html)
- [주간 실행 기록](../2026-W42.json) · [뉴스 실행 기록](../news/2026-W42.json)

실행상 미완료 단계는 없다. 다만 이번 논문 출처는 HF로 편중됐고 Google Research 1편의 원문 추출 실패는 보충으로 처리했다. 일부 원문 Markdown의 표 숫자 셀이 없어 본문에서 확인한 수치만 사용했다. 모델·벤치마크·실험 결과는 독립 재현하지 않았으며 뉴스 문서의 버전 차이도 실제 모델 실행으로 해결하지 않았다. 원문 인용 일치와 artifact 검증은 논문 주장의 진실성 자체를 입증하지 않는다.
