# 2026-W40 주간 실행 보고

- 기준 완료 주차: **2026-W40, 2026-09-28~10-04**. 실행일: 2026-10-06 KST.
- 최근 4주 수집 범위: **2026-09-07~10-04, W37~W40**.
- 논문 **7편**, 기술 동향 **1건**을 반영했다. 논문 완료 카탈로그와 뉴스 카탈로그는 분리되어 있다.
- 초기 출처 할당은 HF 5·Google Research 1·DeepMind 1이었다. DeepMind의 **Economic Policy for AGI**는 지원되는 arXiv 원문 경로가 없어 추출에 실패했다. 기존 통합 보충 규칙으로 OneStreamer를 선정해 **최종 HF 6·Google Research 1·DeepMind 0**이다. 이 실패 기록은 추출 실행 기록에 보존했다.

## 논문과 해설

분량은 인용 원문을 제외한 학습 가이드의 한국어 글자 수다. 모든 가이드는 주요 원문 절 8~9개를 해설하고 배경·방법·평가·한계·저자 결론·해석을 구분한다.

| 논문 | 선정 출처 | 보존 원문 | 한국어 해설 |
|---|---|---|---:|
| The Other Half of the Memory Wall: Serving 35B MoEs from SSD with Trained Routing Prediction | Hugging Face | [HF Markdown](https://huggingface.co/papers/2609.18063) | 5,574자 |
| VisionHOPE: Visual Backbones as Self-Modifying Learning Systems | Hugging Face | [arXiv HTML](https://arxiv.org/html/2609.33325) | 5,412자 |
| Raven: The Harness of Harnesses for Composable Agentic Intelligence | Hugging Face | [arXiv HTML](https://arxiv.org/html/2609.33439) | 5,480자 |
| Context Language Models | Hugging Face | [arXiv HTML](https://arxiv.org/html/2609.37725) | 5,621자 |
| RRSI: Regularized Recursive Self-Improvement of Agent Harnesses | Hugging Face | [arXiv HTML](https://arxiv.org/html/2609.24972) | 5,411자 |
| CinematicVQA: Benchmarking Film-Grammar Reasoning in Large Vision-Language Models | Google Research | [arXiv HTML](https://arxiv.org/html/2609.28813) | 5,419자 |
| OneStreamer: Unifying Perception, Memory, and Proactive Response in Streaming Video Interaction | Hugging Face 통합 보충 | [arXiv HTML](https://arxiv.org/html/2610.01762) | 5,648자 |

각 논문의 section-analyses, paper-analysis, paper-card-input, concept-enrichment, study-guide를 현재 세션이 직접 작성했다. Python은 직렬화·해시 계산·검증에 사용했으며 과학적 해설을 자동 생성하지 않았다. 7편 각각의 분석 CLI와 전체 주간 검증이 통과했다.

## 개념과 관계

새 논문 개념 7개를 추가했다.

- Prediction as routing prefetch
- Stability-matched self-referential memory
- Contract-aware harness composition
- Model-editable live context
- Regularized harness evolution
- Technique-perception-narrative graph
- Evidence-timed caption memory

각 논문에서 해당 개념으로 가는 `introduces` 관계 7개를 근거와 함께 반영했다. 최종 카탈로그는 개념 32개, 연구 관계 32개, 논문 카드 22개다. 결정적 논문 비교 shortlist에는 이번 7편 사이 후보가 없어 논문 간 직접 관계와 개념 간 계승 관계를 임의로 만들지 않았다. 주제별 묶음과 읽기 순서는 주간 종합에 따로 기록했다.

뉴스에서 유래한 **Verifier-gated task synthesis**는 `suggested`, confidence 0으로 추가했다. 뉴스→개념→뉴스 연결을 확인했으며 Raven·RRSI로 가는 관련 논문 링크는 탐색용으로만 사용한다. 기존 사람이 작성한 개념 본문은 유지했다.

## 기술 동향

**Holo4 1건**, 공식 공개일 2026-09-28, ‘주목할 기술’로 선정했다.

- [Hcompany 공식 발표](https://hcompany.ai/newsroom/holo4): 화면·코드·MCP·API를 함께 사용하는 모델, 과제·검사기 구성, 학습 및 평가 조건을 확인했다.
- [공식 HF 게시물](https://huggingface.co/blog/hcompany/holo4): 조사 당시 추천 81개. 회사의 재게시이므로 독립 보도로 계산하지 않았다.
- [Hacker News](https://news.ycombinator.com/item?id=49885972): 조사 당시 4점, 댓글 없는 `discuss` 표시. 외부 관심은 제한적이며 인기 순위를 주장하지 않았다.

모델·학습·추론·에이전트·비전·오디오·로보틱스 범위로 조사했다. Phonon2와 Praxis는 해당 주의 정확한 최초 공개일을 확정하지 못했고, Forge는 제품 통합 소개에 비해 기술 세부가 부족해 제외했다. ROS 주간 소식의 이전 행사 발표와 기존 Jev 사건도 이번 주 새 발표로 중복 계산하지 않았다. 독립 성능 재현은 확인하지 못했다.

후속 웹 도구 재열람에서 인증 토큰 만료가 발생했지만, 앞서 수행한 검색과 원문 확인을 바탕으로 공식·HF·HN 페이지를 직접 다시 내려받아 확인했다. UTF-8 snapshot 3개와 URL·조사 시각·SHA-256·실제 인용문을 `analysis/news/2026-W40/`와 뉴스 artifact에 보존했다. 미공개 알고리즘이나 전체 학습 코드 공개 여부는 추측하지 않았다.

## 수정한 실행 문제

1. Google Research·DeepMind의 변하는 논문 목록이 오래된 HTTP 캐시에서 재사용되었다. 목록 요청만 새로 가져오도록 수정했고 상세 페이지 캐시는 유지했다. 회귀 검사로 두 요청의 캐시 정책을 확인했다.
2. 뉴스가 개념 카탈로그를 바꾸면 학습 가이드가 잠근 이전 SHA snapshot이 사라져 반복 실행이 실패했다. 뉴스 반영에도 기존 위키와 동일한 변경 전 bytes 보존을 추가했다. 이미 누락된 이번 주 snapshot은 직전 카탈로그를 복원한 bytes의 SHA가 가이드의 잠긴 SHA와 정확히 일치하는지 확인한 후 복구했다. 원본 bytes 보존과 재실행 불변성을 테스트했다.

Tool 이름·입출력 스키마·경로 및 명령 안전 정책은 변경하지 않았다. 기존 미추적 뉴스 구현과 이전 주차 산출물을 보존했다.

## 검증

- `uv run pytest`: **86 passed**.
- Ruff 검사·포맷 검사 통과, mypy **51개 소스 파일** 통과, `git diff --check` 통과.
- 정식 보고서와 공통 위키 HTML **62개**, 로컬 링크 **733개**, 누락 경로·fragment 오류 **0개**.
- 반복 `--resume` 뒤 분석·카탈로그·위키·이번 주 보고서·실행 기록 **215개 파일의 SHA가 동일**.
- 브라우저 연결이 없어 별도의 임시 Playwright 환경과 설치된 Chrome을 사용했다. 사용자 브라우저 프로필은 사용하지 않았다.
- **43페이지 × 390px·1440px = 86개 화면 검사**: 페이지 가로 넘침 없음. 목차 이동과 접기, 근거 접기 확인. 모바일에서 넓은 결과 표 7개가 표 안에서 가로 스크롤됨을 확인했다. 대표 화면 PNG도 직접 검토했다.
- Git 대상·새 미추적 파일에서 20MiB 초과 파일, 원문 PDF, 재생성 캐시, 대표 비밀키 패턴 없음. 기존 `cache/.gitkeep`은 캐시 내용이 아닌 빈 구조 보존 파일이다.
- OpenAI API·외부 LLM API·별도 LLM SDK 호출 **없음**, 파이프라인 API 토큰 사용 **0**. 공개 논문 수집과 웹 페이지 HTTP 조회는 수행했다.

## 남은 검토 사항

- DeepMind 후보는 지원 원문 경로 부족으로 제외하고 보충했다. 본문이 존재하지 않는다는 의미는 아니다.
- 논문 실험과 회사 성능 주장은 독립 재현하지 않았다.
- RRSI 초록의 최대 향상과 상세 표 수치가 달라 충돌로 보존했다.
- CinematicVQA의 원본 영상 단위 학습·평가 분리는 본문만으로 확정하지 못했다.
- CLM의 접미 캐시는 근사이며 정보 삭제를 보장하지 않는다. Raven의 계획 점수는 전체 업무 성공률이 아니다. OneStreamer의 전체 영상 대비 우월성에는 하위 지표 예외가 있고 응답 지연과 온라인 기억 비용은 별도 조건이다.

## 산출물과 정리 기록

- [주간 보고서](../../reports/2026-W40/index.html)
- [개념 위키](../../knowledge/index.html), [연구 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W40.html)
- [검증 기록](2026-W40-validation.json), [화면 검사](2026-W40-ui.json)
- [정리 전후 용량과 개별 삭제 목록](2026-W40-cleanup.json)

작업 시작 프로젝트 용량은 234,996KiB였다. 정리 직전 261,700KiB에서 정리 후 242,968KiB로 18,732KiB(약 18.3MiB)를 회수했다. 도구 캐시 3종과 검증을 마친 임시 작성 파일 등 40개 파일을 삭제했다. 정리 전후 최상위 디렉터리별 용량과 정확한 삭제 경로는 위 정리 기록에 남긴다. `.venv`, 논문 원문·provenance, 분석 캐시, 뉴스 원문, 정식 분석·위키·보고서·카탈로그를 보존한다. HTTP 캐시 보존 기준은 최근 완료 8주인 W33~W40의 시작일 2026-08-10이며, 확인한 445개 항목에는 만료 항목이 없었다. 미완료 실행도 없었다. Git commit·push·history 변경은 수행하지 않았다.
