# 2026-W48 주간 실행 완료 기록

- 상태: 논문·뉴스·위키 반영, 검증, 재실행 안정성 확인과 저장 공간 정리 완료.
- 기준 완료 주차: **2026-11-23~2026-11-29**. 최근 4주 수집 창: **2026-11-02~2026-11-29**, W45~W48.
- 실행일: 2026-11-30, Asia/Seoul. WEEKLY_RUN.md 전체 지침을 확인한 뒤 수집·추출을 실행하고 세션 작성 artifact로 재개했다.
- 목표 HF 5 / Google Research 1 / DeepMind 1. 실제 **HF 6 / Google Research 1 / DeepMind 0**, 총 7편. 기간 내 DeepMind 후보가 없어 기존 통합 보충 규칙으로 HF 한 편을 추가했다. 세 수집기는 모두 성공했고 추출 실패는 0건이다.

## 논문·원문·한국어 설명

한글 분량은 study-guide 검증기가 해설 본문에서 센 한글 음절 수다. 원문 문자는 추출된 section text 합계이며 중첩 HTML 구간의 반복도 포함한다. 특히 기하 증명 논문의 큰 문자 수를 고유 본문 길이로 해석하지 않는다.

| 논문 | 선정 출처 | 추출 원문 | 추출 문자 | 한국어 해설 |
|---|---|---|---:|---:|
| [OS-Omni: Benchmarking Generalist Computer-Using Agents on Long-Horizon Workflows Across Platforms](../../reports/2026-W48/papers/01-arxiv-2611.34232-f992e7398c.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.34232) | 156,808 | 4,504자 |
| [MovieRoll: A Systematic Framework for Rolling Out Long-Form Videos](../../reports/2026-W48/papers/02-arxiv-2611.21339-b2e8b52d8c.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.21339) | 164,048 | 4,541자 |
| [Depth Pro 2: Sharp and Temporally Consistent Metric Monocular Depth](../../reports/2026-W48/papers/03-arxiv-2611.26603-8b19dce801.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.26603) | 172,085 | 4,617자 |
| [High-Fidelity Image Matting with Pixel-Space Diffusion Transformers](../../reports/2026-W48/papers/04-arxiv-2611.34929-a0cc508e9c.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.34929) | 46,101 | 4,537자 |
| [Mixture-of-Loops Transformer](../../reports/2026-W48/papers/05-arxiv-2611.34923-fa05c89de4.html) | huggingface | [arxiv_pdf](https://arxiv.org/pdf/2611.34923) | 131,667 | 4,537자 |
| [The Visibility VC-Dimension of Simple Polygons is Six](../../reports/2026-W48/papers/06-arxiv-2611.31760-e876d97e9e.html) | google_research | [arxiv_html](https://arxiv.org/html/2611.31760) | 529,728 | 4,539자 |
| [LoopTitan: What Does Parameter Revisit Buy a Mixture-of-Experts?](../../reports/2026-W48/papers/07-arxiv-2611.34821-0a1c3a9733.html) | huggingface | [huggingface_markdown](https://huggingface.co/papers/2611.34821) | 202,901 | 4,551자 |

- 각 논문에 section-analyses, paper-analysis, paper-card-input, concept-enrichment, study-guide 5종, 총 35개 artifact를 작성했다. 주요 원문 구간 7개씩 상세 설명했고 근거 위치·인용·수치·해시·스키마 검증을 통과했다.
- 과학적 설명은 현재 Codex 세션이 직접 작성했다. Python은 직렬화, 검증, 해시, 기존 파이프라인 호출과 유지보수에 사용했다.
- 논문 카드 71개와 처리 카탈로그 71개에 이번 7편이 반영되었다. 정식 주간 상태는 succeeded, processed_count는 7이다.
- PixelMatte 등의 추출에서 빠진 표 본체는 수치 추정으로 메우지 않았다. 본문 수치만 채택했고 PDF 수식·제목 추출 한계 및 기하 논문의 중복 구간을 상세 가이드에 명시했다.

## 개념과 연구 관계

논문 개념 7개와 뉴스 개념 1개를 추가했다. 기존 이름과 alias를 대조했으며 기존 개념 본문은 보존했다. 공통 위키는 총 86개 개념이다.

- Versioned cross-platform final-state evaluation
- Fixed-parameter rollout gradient accumulation
- Boundary-preserving multi-view depth consistency
- Separated alpha-level and boundary calibration
- Strict-prefix loop memory with separated readout
- Visibility enclosure to certified Boolean refutation
- Budget-matched non-revisit MoE control
- Prompt-conditioned native image self-correction — 뉴스 유래 suggested 개념.

논문→개념 introduces 관계 7개를 반영했다. 결정적 논문 간 shortlist가 비어 있어 새 논문 간 관계 0개, 새 개념 간 관계 0개다. MoLT와 LoopTitan은 반복 계산이라는 읽기 주제를 공유하지만 직접적인 반박·계승 관계로 등록하지 않았다. 주간 주제 그룹과 추천 읽기 순서는 편집상 안내다.

## 논문 밖 기술 동향

**1건, SenseNova U1.6**, 주목할 기술(noteworthy). 지난 발표 보충은 0건이다.

- [공식 중국어 발표](https://sensetime.com/cn/news/sensenova-u1-6-open-source-20261124-1152)와 [영문 발표](https://www.sensetime.com/en/news/sensenova-u1-6-open-source-20261126-1454)의 본문에서 2026-11-24 공개일을 확인했다. 영문 URL의 날짜 문자열을 발표일로 쓰지 않았다.
- [공식 모델 카드·가중치](https://huggingface.co/sensenova/SenseNova-U1.6-8B-MoT)와 [ComfyUI 커뮤니티 소개](https://www.reddit.com/r/comfyui/comments/1y42ms7/sensenova_u16_is_out_natively_supported_in_comfyui/)를 확인했다. 커뮤니티 소개는 관심 신호이며 독립 성능 평가가 아니다. 외부 두 도메인의 충분한 관심이나 검증된 반응 수를 확보하지 않아 hot으로 분류하지 않았다.
- 공개 모델과 API 기반 Lite를 구분했다. 공식 중국어 발표의 Lite 평가 수치를 공개 8B 체크포인트의 직접 측정값으로 옮기지 않았다.
- 일반 신규 프로젝트, 모델, 학습·추론, 에이전트 도구, 비전·오디오·로보틱스를 나눠 검색했다. Qwen Audio 3.1 Live는 공식 변경 기록과 문서를 확인했고 이번에는 공개 시각 수정 절차를 선택했다. GLM-5.4는 공식 본문 열람 제한으로 제외했으며 로봇·투자 후보는 기술 원문 확인이 부족해 제외했다. 해당 후보 조사까지 모두 성공했다고 보고하지 않는다.
- 기존 뉴스와 논문 카탈로그의 URL·조직·모델·버전·사건을 대조해 중복을 제외했다. 뉴스는 논문 완료 카탈로그에 넣지 않았다.
- 발표·배경·원리·비교·평가·활용·한계·해석 8개 섹션, 상세 개념과 양방향 링크를 생성했다. 출처 URL·조사 시각·SHA-256·실제 인용문 검증 통과.
- 채택 출처 4개는 웹 열람 도구가 반환한 범위의 UTF-8 스냅샷으로 analysis/news/2026-W48에 보존했다. 전체 사이트 HTML이나 모든 댓글을 보관한 것은 아니다. 모델 실행과 독립 성능 재현은 하지 않았다.

## 검증 결과

- `uv run ruff check src tests`: 통과.
- `uv run mypy src`: 50개 소스 파일 통과.
- `uv run pytest`: **86 passed**, 5.06초.
- `git diff --check`: 통과. 이번 작업에서 제품 소스·테스트는 수정하지 않았고 시작 시점의 기존 변경을 보존했다.
- 정리 전 HTML 354개 / 내부 링크 2,941개, 정리 후 HTML **329개 / 2,871개** 모두 통과. 뉴스↔개념 위키 양방향 연결 통과.
- Chrome 158에서 공통 위키 전체와 이번 주간·논문·뉴스 등 **97개 페이지를 390px·1440px**로 검사했다. 문서 가로 넘침 없음. 실제 마우스 이벤트로 목차·근거 접기와 목차 앵커 이동 확인. 16건의 목차 이동 검사와 7개 넘치는 표의 내부 스크롤 검사 통과. 대표 스크린샷 3개 육안 확인.
- 뉴스 최초 반영 후 첫 재개에서 주간 목록과 실행 해시가 한 번 갱신되었다. 이어진 `--resume`은 **1,018개 파일 해시가 전부 동일**했다. 정리로 허용 삭제한 중간 자료 31개를 제외한 보존 대상 987개 해시도 동일함을 확인했다.
- Git 추적 및 비무시 미추적 파일 1,050개 검사: 20MiB 초과, 새 원문 PDF·재생성 캐시, 지정 비밀값 패턴 검출 없음. 빈 cache/.gitkeep은 데이터 캐시가 아니므로 제외했다. 패턴 검사는 임의 형태 비밀값의 부재를 증명하지 않는다.
- OpenAI·외부 LLM API 및 별도 LLM SDK 호출 **0**. 파이프라인 API 토큰 0. 논문 수집용 일반 HTTP/API와 웹 검색은 사용했다.
- Git stage·commit·push·history 변경 없음.

## 저장 공간 정리

- 작업 시작: **329,680 KiB = 321.95 MiB**.
- 정리 직전: **376,316 KiB = 367.50 MiB**.
- 정리 직후: **340,148 KiB = 332.18 MiB**.
- 정리로 **36,168 KiB = 35.32 MiB** 회수. 작업 시작 대비 **10.22 MiB** 증가로 전체 1GiB·한 주 200MiB 증가 기준 미만이다. 이 보고서 등 마지막 기록에 따른 소량 증가는 final-space.json에 기록한다.

- 파일 269개와 전용 브라우저 임시 심볼릭 링크 4개, 총 **273개**를 정확한 경로로 개별 삭제했다. 도구·브라우저 캐시 212개, 세션 임시 작성·검사 파일 12개, 만료 HTTP 응답 7건의 파일 14개, W40 중간 보고서·실행 파일 31개다.
- 심볼릭 링크는 전용 브라우저 프로필의 링크 자체만 제거했고 대상은 따라가지 않았다. 삭제 전 파일 해시와 저장소 내부 경로를 재확인했다.
- HTTP 보존 경계: **2026-10-05T00:00:00Z**, 최근 완료 W41~W48. metadata.retrieved_at 기준 만료 7건 삭제, 484건 유지. 미완료 실행과 pending 자료 없음.
- `.venv` 유지: uv 실행 환경. `cache/documents` 유지: 선정 당시 원문·provenance. `cache/analysis` 유지: 검증·재실행. `analysis/news` 유지: 출처·인용 근거.
- `runs/extraction/2026-W35.json` 유지: 테스트가 직접 참조하는 입력. 정식 보고서·실행 기록, analysis/catalog/knowledge, 코드·설정·스키마·fixture는 보존했다.
- 최상위 디렉터리별 전후 용량과 정확한 삭제 목록은 cleanup-plan.json 및 cleanup.json에 저장했다.

## 결과 경로

- [주간 보고서](../../reports/2026-W48/index.html)
- [개념 위키](../../knowledge/index.html) / [연구 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W48.html)
- [주간 실행 기록](../2026-W48.json)
- [논문·검사 결과](2026-W48-checks.json) / [내부 링크](2026-W48-links.json) / [화면 검사](2026-W48-ui.json) / [반복 실행](2026-W48-idempotency.json)
- [삭제 계획](2026-W48-cleanup-plan.json) / [정리 결과](2026-W48-cleanup.json) / [저장소 검사](2026-W48-repository-check.json) / [최종 용량](2026-W48-final-space.json)

실행 실패나 누락 artifact는 남지 않았다. 독립 학습·GPU 성능 실험, SAT 인증서 재생·Lean 빌드와 뉴스 모델 실행은 하지 않았으며 성능과 증명 검증 결과는 원문 저자 보고 범위로 읽어야 한다.
