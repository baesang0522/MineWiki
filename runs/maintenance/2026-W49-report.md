# 2026-W49 주간 실행 완료 기록

- 상태: **논문·뉴스·위키 반영, 검증, 반복 실행 확인과 저장 공간 정리 완료**.
- 기준 완료 주차: **2026-11-30~2026-12-06**. 최근 4주 수집 범위: **2026-11-09~2026-12-06**, W46~W49.
- 실행일: 2026-12-07, Asia/Seoul. WEEKLY_RUN.md를 전체 확인하고 기존 파이프라인으로 실행했다.
- 목표 및 실제 선정: **Hugging Face 5 / Google Research 1 / Google DeepMind 1**, 총 7편. 출처 보충 없음. 세 수집기 모두 성공, 원문 추출 실패 0건.
- 제품 소스·테스트는 이번 작업에서 수정하지 않았다. 시작 시점에 있던 WEEKLY_RUN.md, 수집기와 테스트 등의 변경을 보존했다. Git stage·commit·push·history 변경 없음.

## 논문과 설명 분량

분량은 검증기가 해설 본문에서 센 한글 음절 수다. 원문 문자는 추출 section text 합계이며 중복 구간과 수식 표현이 포함될 수 있어 고유 본문 길이와 같지 않다.

| 논문 | 선정 출처 | 원문 출처 | 추출 문자 | 한국어 해설 |
| --- | --- | --- | ---: | ---: |
| [Freehand: The Bitter Lesson Comes to Agent Harnesses](../../reports/2026-W49/papers/01-arxiv-2612.02442-bff2bc4099.html) | Hugging Face | [arXiv HTML](https://arxiv.org/html/2612.02442) | 116,328 | 4,719자 |
| [Lumine 2: An Open Generalist Agent for Completing Full-Length AAA Games](../../reports/2026-W49/papers/02-arxiv-2612.02332-9b4f7ae21d.html) | Hugging Face | [HF Markdown](https://huggingface.co/papers/2612.02332) | 202,819 | 4,778자 |
| [PaddleOCR-VL-1.8: Higher Accuracy, Faster Inference and Broader Language Coverage for Document Parsing](../../reports/2026-W49/papers/03-arxiv-2612.04209-6917e53060.html) | Hugging Face | [HF Markdown](https://huggingface.co/papers/2612.04209) | 146,581 | 4,818자 |
| [PrevisWorld: Benchmarking Agentic Video Creation through Multi-Level 3D Previsualization](../../reports/2026-W49/papers/04-arxiv-2612.02018-c5f2a59a23.html) | Hugging Face | [HF Markdown](https://huggingface.co/papers/2612.02018) | 144,046 | 4,696자 |
| [Neso: Unlocking Robot-Use Capability in LLMs Efficiently via Reinforcement Learning](../../reports/2026-W49/papers/05-arxiv-2612.02557-9f55300505.html) | Hugging Face | [HF Markdown](https://huggingface.co/papers/2612.02557) | 133,271 | 4,792자 |
| [Camera3R: Feed-Forward 3D Reconstruction from Heterogeneous Camera Models](../../reports/2026-W49/papers/06-arxiv-2611.13453-2750248d97.html) | Google Research | [arXiv HTML](https://arxiv.org/html/2611.13453) | 54,745 | 4,516자 |
| [Video models are in-context learners](../../reports/2026-W49/papers/07-arxiv-2611.40122-f940ba7007.html) | Google DeepMind | [arXiv HTML](https://arxiv.org/html/2611.40122) | 156,819 | 4,590자 |

- 각 논문에 section-analyses, paper-analysis, paper-card-input, concept-enrichment, study-guide 5종, 총 **35개 artifact**를 작성했다. 주요 원문 구간 7개씩 상세 설명했다.
- 근거 위치·실제 인용·수치·입력 해시·스키마·설명 분량 검증 통과. 정식 주간 상태 succeeded, processed_count 7. 논문 카드와 완료 카탈로그는 총 **78편**이다.
- 과학적 해설은 현재 Codex 세션이 직접 작성했다. Python은 직렬화, 기존 검증기·파이프라인 호출, 해시와 유지보수에만 사용했다.
- Freehand의 권한·격리·예산 경계, Lumine의 장비·인간 개입, PaddleOCR의 벤치마크 보정 옵션과 처리량의 제외 비용, PrevisWorld의 단계별 목표와 text-only 기준선, Neso의 진척 보상과 검증 성공, Camera3R의 알려진 카메라 범주, 비디오 문맥 학습의 오라클 선택을 구분해 설명했다.

## 개념과 관계

기존 개념 이름과 alias를 대조하고 논문 개념 7개, 뉴스 개념 1개를 추가했다. 위키는 총 **94개 개념**이다.

- Metered task-adaptive harness control
- Reasoning-event promotion with recurrent-state rewind
- Local-successor and global-precedence document ordering
- Stage-scoped creative-control evaluation
- Verified-progress curriculum for robot-use policies
- Camera-routed low-rank geometric adaptation
- Spatiotemporal example conditioning for video in-context learning
- Chunk-controlled block-causal audio encoding — 뉴스 유래 suggested 개념.

논문→개념 introduces 관계 **7개**를 반영했다. 기존 결정적 생성기의 논문 간 shortlist가 비어 있어 새 논문 간 관계 **0개**, 새 개념 간 관계 **0개**다. 행동 시스템·관측 표현·시각 평가라는 주제 묶음은 편집상 읽기 안내이며 계승·반박 관계로 등록하지 않았다.

## 논문 밖 기술 동향

**1건: Kanana-2-audio-encoder**, 주목할 기술(noteworthy). 지난 발표 보충 0건.

- [공식 발표](https://www.kakaocorp.com/page/detail/12215?lang=KOR)와 [공식 모델 카드](https://huggingface.co/kakaocorp/kanana-2-audio-encoder-mediumplus)에서 **2026-12-04** 공개를 확인했다. 음성 특징 추출 부품과 텍스트·오디오 생성기를 구분했다.
- 모델 페이지의 조사 당시 좋아요 **7개**, 최근 한 달 다운로드 **121회**를 제한적 관심 신호로 기록했다. 다운로드를 고유 이용자 수로 세지 않았고 회사 보도자료 재전재를 독립적인 관심이나 평가로 세지 않았다. 인기 뉴스로 분류하지 않았다.
- 새 모델, 학습·추론, 에이전트 도구, 비전·오디오·로보틱스와 신규 프로젝트 일반 검색을 나눠 수행했다. Flexion FUSE, Mistral multimodal embed 등도 살펴봤으며 이번에는 청크별 문맥과 지연을 구분하는 오디오 설계를 학습 주제로 선택했다. 출시 추적기와 목록만 있는 후보, 기술 근거가 부족한 제품·투자 소식은 제외했다.
- 기존 뉴스 9건과 논문 카탈로그의 모델·버전·공식 URL·발표 사건을 대조해 중복을 제외했다. 뉴스는 논문 완료 카탈로그에 넣지 않았다.
- 발표·배경·원리·비교·평가·활용·한계·해석의 **8개 섹션**, 상세 개념, 뉴스↔위키 양방향 연결을 생성했다. 출처 URL·조사 시각·SHA-256·실제 인용문 검증 통과.
- 두 공식 출처의 짧은 원문 발췌를 `analysis/news/2026-W49/`에 UTF-8으로 보존했다. 전체 페이지 복제본은 아니다.
- **조사 제한:** 카카오 개발기 본문은 웹 도구에 반환되지 않았고 Tiny 개별 모델 카드 열람도 실패했다. 해당 자료를 완독한 것으로 처리하지 않았다. 공식 발표와 Medium Plus 카드에서 확인한 범위만 정리했고 독립 성능 평가는 확보하지 못했다.

## 검증

- `uv run ruff check src tests`: 통과.
- `uv run mypy src`: **50개 소스 파일** 통과.
- `uv run pytest`: **86 passed**, 5.40초.
- `git diff --check`: 통과. 제품 소스와 테스트의 기존 변경은 보존했다.
- 정리 전 HTML **362개 / 내부 링크 3,197개**, 정리 후 **338개 / 3,130개** 모두 통과. 파일 경로·앵커와 뉴스↔개념 위키 연결 확인.
- Chrome **158.0.8127.108**에서 위키 전체와 이번 주간·논문·뉴스 **105개 페이지**를 **390px·1440px**로 검사했다. 가로 넘침 없음. 실제 마우스 이벤트로 목차·근거 펼침과 닫힘, **16건의 목차 앵커 이동**, **7개 넘치는 표의 내부 스크롤**을 검증했다. 대표 스크린샷 3개 육안 확인.
- 뉴스 최초 반영 뒤 첫 재개에서 주간 목록과 실행 해시가 한 번 갱신됐다. 다음 `--resume`은 **1,224개 파일 해시가 전부 동일**했다. 정리로 허용 삭제한 중간 자료 30개를 제외한 **1,194개 보존 파일**도 해시가 동일하다.
- Git 추적 및 비무시 미추적 파일 **1,145개** 검사: 20MiB 초과, 원문 PDF·재생성 캐시, 지정 비밀값 패턴 검출 없음. 빈 `cache/.gitkeep`은 제외했다. 패턴 검사는 모든 형태의 비밀값 부재를 증명하지는 않는다.
- OpenAI·외부 LLM API 및 별도 LLM SDK 호출 **0**. 주간 파이프라인 API 토큰 **0**. 수집용 일반 HTTP/API와 웹 검색은 사용했다.
- 초안 스키마와 임시 링크 검사기의 앵커 경로 처리 오류는 수정 후 검증을 통과했다. 실행 실패·누락 artifact·pending은 남지 않았다.

## 저장 공간 정리

- 작업 시작: **355,952 KiB = 347.61 MiB**.
- 정리 직전: **402,284 KiB = 392.86 MiB**.
- 정리 직후: **355,348 KiB = 347.02 MiB**.
- **46,936 KiB = 45.84 MiB 회수**. 마지막 보고·검사 기록의 소량 증가는 final-space.json에 따로 기록했다. 전체 1GiB 및 한 주 200MiB 증가 기준 미만이다.

정확한 경로 **430개**를 확인한 뒤 개별 삭제했다.

- 만료 HTTP 응답 **89건의 파일 178개**. `metadata.retrieved_at` 기준 **2026-10-12T00:00:00Z** 이전 항목만 삭제했고 **429건** 유지.
- 정식 보고서가 있는 완료 W41의 preview/extraction/analysis와 대응 임시 runs **30개**. 최근 완료 8주 **W42~W49** 보존.
- 검사 도구 캐시 **24개**.
- 이번 세션의 작성·검사 스크립트와 격리 브라우저 임시 파일 등 **197개**. 여기에는 브라우저 심볼릭 링크 **4개**가 포함되며 링크 자체만 지우고 대상은 따라가지 않았다.
- `.DS_Store` **1개**.

삭제 전 모든 파일의 해시와 저장소 내부 경로를 재확인했다. 미완료 실행과 pending은 없었다. `.venv`는 실행 환경, `cache/documents`는 당시 원문과 provenance, `cache/analysis`는 검증·재실행 근거, `analysis/news`는 출처 근거이므로 보존했다. 테스트가 직접 읽는 `runs/extraction/2026-W35.json`, 정식 보고서·실행 기록, analysis/catalog/knowledge, 소스·설정·schema·fixture도 보존했다.

## 결과와 검증 기록

- [주간 보고서](../../reports/2026-W49/index.html) / [개념 위키](../../knowledge/index.html) / [연구 지도](../../knowledge/research-map.html)
- [기술 동향](../../reports/news/2026-W49.html) / [주간 실행 기록](../2026-W49.json)
- [논문·검사 결과](2026-W49-checks.json) / [최종 내부 링크 검사](2026-W49-links-final.json) / [화면 검사](2026-W49-ui.json) / [반복 실행](2026-W49-idempotency.json)
- [삭제 계획과 디렉터리별 용량](2026-W49-cleanup-plan.json) / [정리 결과](2026-W49-cleanup.json) / [저장소 검사](2026-W49-repository-check.json) / [최종 용량](2026-W49-final-space.json)
- [논문 모바일 화면](2026-W49-paper-mobile.png) / [뉴스 모바일 화면](2026-W49-news-mobile.png) / [주간 데스크톱 화면](2026-W49-weekly-desktop.png)

학습·GPU 추론·게임 플레이·실물 로봇·상용 비디오 API 실험과 뉴스 모델 실행은 독립 재현하지 않았다. 성능은 원문 저자의 조건부 보고이며 새 환경의 정확도·지연·안전성을 보장하지 않는다.
