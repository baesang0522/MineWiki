# 2026-W46 주간 실행 완료 기록

- 상태: 논문·뉴스·위키 반영, 검증, 저장 공간 정리 완료.
- 기준 완료 주차: 2026-11-09~2026-11-15. 수집 창: 2026-10-19~2026-11-15, W43~W46.
- 실행: 2026-11-18, Asia/Seoul. 데몬 재시작 후 기존 수집 실행 결과를 복구해 이어서 처리했으며 중복 수집하지 않았다.
- 출처 목표 HF 5 / Google Research 1 / DeepMind 1에서 실제 HF 6 / Google Research 1 / DeepMind 0으로 보충했다. 기간 내 DeepMind 후보 EmbeddingGemma 2(arxiv:2610.37364)는 W44 처리 완료 항목이었다. 수집기 자체는 모두 성공했다.

## 선정 논문과 원문·해설

한국어 분량은 study-guide 검증기가 해설 본문에서 집계한 한글 음절 수다. 인용문·제목·영문을 포함한 파일 크기와 다르다.

| 논문 | 선정 출처 | 추출 원문 | 원문 본문 문자 | 한국어 해설 |
|---|---|---|---:|---:|
| [Gamer: A Generalist Vision-Language-Action Foundation Model for Long-Horizon Real-Time Game Agent](../../reports/2026-W46/papers/01-arxiv-2611.18397-8c03a18234.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.18397) | 225,823 | 4,608자 |
| [Learning Heterogeneous Tactile Representation for General Dexterous Manipulation](../../reports/2026-W46/papers/02-arxiv-2611.12806-71c6dbfd3e.html) | huggingface | [arxiv_pdf](https://arxiv.org/pdf/2611.12806) | 100,997 | 4,719자 |
| [MACaQ: Fast, Model Agnostic Calibrated Quantization for Low-Precision Weights and Activations](../../reports/2026-W46/papers/03-arxiv-2611.10649-0722169f9d.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.10649) | 58,436 | 4,707자 |
| [e-means: outperforming k-means (in one-tenth the epochs)](../../reports/2026-W46/papers/04-arxiv-2611.09501-a03804672a.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.09501) | 134,518 | 4,566자 |
| [SpecPilot: Autonomous Algorithm Discovery and Systems Optimization for Speculative Decoding](../../reports/2026-W46/papers/05-arxiv-2611.02501-0148df21db.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.02501) | 83,384 | 4,583자 |
| [2D Gum-Net: Unsupervised Dense Elastic Image Registration via Symmetric Correlation and Spectral Pooling](../../reports/2026-W46/papers/06-arxiv-2611.12805-60941e0e40.html) | google_research | [arxiv_html](https://arxiv.org/html/2611.12805) | 50,182 | 4,638자 |
| [AllocFlow: End-to-End Portfolio Trading Action Generation from Raw Market Data](../../reports/2026-W46/papers/07-arxiv-2611.19937-663d45f632.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.19937) | 107,865 | 4,547자 |

- 각 논문에 section-analyses, paper-analysis, paper-card-input, concept-enrichment, study-guide 5종을 작성하고 CLI 분석·위키·주간 파이프라인으로 검증했다. 상세 가이드는 원문 주요 구간 7개씩 설명한다.
- 모든 과학적 설명은 현재 Codex 세션이 작성했다. Python은 구조화·직렬화·해시·검증·렌더링·유지보수에만 사용했다.
- 부분 표 누락, 본문 표현 충돌, 실험별 조건 차이는 각 가이드의 미검증·한계 항목에 남겼다.

## 개념·관계

논문 개념 7개와 뉴스 개념 1개를 추가했다. 기존 개념과 alias를 비교했으며 기존 본문은 보존했다.
- Memory-linked real-time policy optimization
- Geometry-normalized tactile latent prediction
- Layer-local online quantization transforms
- Budget-conditioned EMA clustering
- Ceiling-guided exact-verification optimization
- Symmetric-correlation elastic registration
- Joint flow portfolio policies
- Time-grounded simulative reasoning — PAN 2 뉴스 유래, suggested.

- 논문→개념 introduces 관계 7개. 논문 간 후보 shortlist 0개로 새 논문 간 관계 0개, 새 개념 간 관계 0개.
- 주제 묶음과 추천 읽기 순서는 편집상 분류이며 입증된 연구 관계로 등록하지 않았다.
- 공통 위키 78개 개념, 전체 논문 카드 64개.

## 기술 동향

1건: **PAN 2 — 행동의 결과를 영상으로 검토하는 공개 세계 모델**, 주목할 기술(noteworthy).

- 공식 발표: [IFM, 2026-11-10](https://ifm.ai/pan2/press-release/), [기술 블로그](https://ifm.ai/blog/pan2/), [공식 모델 카드](https://huggingface.co/IFM/PAN2).
- 관심 근거: [별도 ComfyUI 구현](https://github.com/UnlimitedEditing/ComfyUI-PAN2), [비공식 커뮤니티 설명](https://comfyui-wiki.com/en/news/2026-11-10-pan-2). 조사 시점 포트의 별 0개를 확인했으며 인기나 독립 성능 검증으로 해석하지 않았다.
- 일반 신규 모델, 학습·추론, 에이전트 도구, 비전·로봇, 음성을 나눠 검색했다. Gemini 4 Hydrogen과 Scribe v3의 공식 발표도 확인했지만 이번에는 공개 설계와 구현을 검토하기 좋은 PAN 2를 선택했다. Inkling 2 Small은 W45, LingBot-Touch는 이번 논문과 겹쳐 동일 발표를 중복 추가하지 않았다. 지난 발표 보충 0건.
- 8개 해설 섹션, 상세 개념, URL·조사 시각·SHA-256·실제 인용문을 검증하고 뉴스↔개념 링크를 생성했다.
- 제한: 직접 HTTP는 403으로 실패했다. 웹 열람 도구로 채택 자료를 모두 읽었으며 반환 원문을 analysis/news/2026-W46에 UTF-8로 보존했다. 이는 열람 범위 스냅샷이며 전체 사이트 HTML 보관이 아니다. HN/HF 게시물에서 채택할 반응 수를 확보하지 못했다.

## 검증

- Ruff 통과: `uv run ruff check src tests`.
- mypy 통과: 51개 소스 파일.
- pytest 통과: 86개, 4.56초.
- `git diff --check` 통과. 이번 실행에서 제품 소스·테스트는 수정하지 않았고 시작 시점의 기존 수정·미추적 파일을 보존했다.
- 정리 전 HTML 331개 / 내부 링크 2,656개, 정리 후 HTML 313개 / 내부 링크 2,607개 모두 통과. 뉴스↔위키 양방향 연결 통과.
- Chrome에서 위키 전체와 이번 논문·뉴스 등 89개 페이지를 390px, 1440px로 검사했다. 가로 넘침 없음, 실제 마우스 입력으로 목차·근거 접기와 목차 이동 정상, 넘치는 표의 내부 스크롤 정상. 대표 스크린샷 3개도 육안 확인했다.
- 뉴스 최초 반영 뒤 한 차례 주간 목록·실행 해시가 갱신됐다. 이어진 반복 `--resume`은 1,002개 파일의 해시가 동일했다. 정리로 허용 삭제된 21개 중간 보고서 파일을 제외한 보존 대상 해시도 다시 대조해 동일함을 확인했다.
- Git 추적·미추적 비무시 파일 954개 검사: 20MiB 초과 파일, 원문 PDF·재생성 캐시, 검사 패턴에 맞는 비밀값 없음. 기존 빈 cache/.gitkeep은 캐시 데이터가 아니므로 제외했다. 패턴 검사는 임의 형태 비밀값의 부재를 증명하지 않는다.
- 외부 LLM API/SDK 호출 0, 파이프라인 보고 API 토큰 0. 논문 수집을 위한 일반 HTTP/API와 웹 검색은 사용했다. Git stage·commit·push·history 변경 없음.

## 저장 공간

- 작업 시작: 281,620 KiB = 275.02 MiB.
- 정리 직전: 360,316 KiB = 351.87 MiB.
- 정리 직후: 329,636 KiB = 321.91 MiB. 상세 실행 기록 추가에 따른 소량 증가는 최종 용량 JSON에 기록한다.
- 정리로 30,680 KiB(29.96 MiB) 감소. 작업 시작 대비 약 46.9 MiB 증가로 200MiB 증가·전체 1GiB 기준 미만.
- 파일 246개 개별 삭제: 도구·전용 브라우저 캐시 193개, 세션 임시 작성·검사 파일 13개, 만료 HTTP 응답 8건의 파일 16개, W38 중간 보고서·실행 파일 24개. 심볼릭 링크를 따라 삭제하지 않았다.
- HTTP 보존 경계: 2026-09-21T00:00:00Z, 최근 완료 W39~W46. metadata.retrieved_at 기준 8건 만료 삭제, 457건 유지. 미완료 주간 실행 없음.
- `.venv` 유지: uv 실행 환경. `cache/documents` 유지: 당시 원문·provenance. `cache/analysis` 유지: 검증·재실행. `analysis/news` 유지: 출처·인용 근거. `runs/extraction/2026-W35.json` 유지: 테스트 fixture.
- 정식 주간 보고서와 실행 기록, analysis/catalog/knowledge, 코드·설정·스키마는 보존했다. 삭제 목록과 최상위 디렉터리별 전후 용량은 cleanup-plan.json과 cleanup.json에 저장했다.

## 결과 경로

- [주간 보고서](../../reports/2026-W46/index.html)
- [개념 위키](../../knowledge/index.html)
- [연구 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W46.html)
- [주간 실행 기록](../2026-W46.json)
- [검사 결과](2026-W46-checks.json) / [링크](2026-W46-links.json) / [화면](2026-W46-ui.json) / [반복 실행](2026-W46-idempotency.json)
- [삭제 목록](2026-W46-cleanup-plan.json) / [정리 결과](2026-W46-cleanup.json) / [저장소 점검](2026-W46-repository-check.json)

독립 학습·GPU 성능·로봇·거래 실험과 뉴스 모델 실행은 하지 않았다. 성능은 원문 저자 보고이며 상세 가이드의 조건·한계를 함께 읽어야 한다.
