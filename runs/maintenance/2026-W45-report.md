# 2026-W45 주간 실행 완료

**2026-W45(11월 2~8일)** 작업을 완료했어. 최근 4주 수집 범위는 **2026-10-12~11-08(W42~W45)**이고, 논문 **7편**과 기술 동향 **1건**을 정식 보고서·위키·카탈로그에 반영했어. 최종 상태는 `succeeded`야.

## 결과 바로 보기

- [주간 보고서](../../reports/2026-W45/index.html)
- [개념 위키](../../knowledge/index.html), [연구 관계 지도](../../knowledge/research-map.html)
- [논문 밖 기술 동향](../../reports/news/2026-W45.html)
- [실행 기록](../2026-W45.json), [분석·링크 검증](2026-W45-validation.json)
- [화면 검사](2026-W45-ui.json), [최종 목록 재검사](2026-W45-ui-final-index.json), [대표 화면](2026-W45-screenshots/index-1440.png)
- [반복 실행 해시](2026-W45-idempotency.json), [안정화 기록](2026-W45-stabilization.json)
- [정리 계획](2026-W45-cleanup-plan.json), [정리 결과](2026-W45-cleanup.json), [Git 후보 검사](2026-W45-security.json)

## 선정 논문과 설명 분량

실제 구성은 **Hugging Face 6편·Google Research 1편·Google DeepMind 0편**이야. 수집은 세 출처 모두 성공했고 원시 후보는 각각 400·223·1건이었어. 기간 안의 DeepMind 후보는 **EmbeddingGemma 2(10월 27일)**였지만 이미 W44에서 처리했으므로 제외하고 기존 통합 보충 규칙으로 HF 후보를 채웠어. 최근 4주 범위는 유지했어.

| 논문 | 선정 출처 | 보존·분석한 원문 | 한글 설명 |
|---|---|---|---:|
| Democratizing Robot-Use Agents: A Unified Harness with Open Models | HF | [HF Markdown 2611.01560](https://huggingface.co/papers/2611.01560) | 5,075자 |
| VisSearch-Bench: Evaluating Long Horizon Visual Search in Multimodal Agents | HF | [arXiv HTML 2611.04894](https://arxiv.org/html/2611.04894) | 5,161자 |
| Self-Evolving Agent Harness | HF | [arXiv PDF 2610.18813](https://arxiv.org/pdf/2610.18813) | 5,104자 |
| Looking Ahead: Modeling Future Evolution in Autoregressive Video Generation | HF | [HF Markdown 2610.29989](https://huggingface.co/papers/2610.29989) | 4,983자 |
| Hy-Nomas: Towards Free-form Interactive World Generation | HF | [HF Markdown 2610.36729](https://huggingface.co/papers/2610.36729) | 5,069자 |
| Muir: Linear Attention with Sensitivity-Allocated Gating and Matched-Filter Readout | Google Research | [HF Markdown 2611.08376](https://huggingface.co/papers/2611.08376) | 5,054자 |
| Towards Foundation Decision Models: Drex | HF | [HF Markdown 2611.07854](https://huggingface.co/papers/2611.07854) | 5,055자 |

분량은 기존 `validate_study_guide`가 세는 한글 문자 수야. 각 편은 주요 원문 절 7개, 설명 블록 24~25개를 다뤘어. 초록 번역·배경·기존 접근·방법·동작 과정·평가·결과·한계를 현재 Codex 세션이 직접 작성했고 Python은 직렬화와 검사만 수행했어.

Self-Evolving Agent Harness의 최초 HTML은 본문 중간에서 끊겨 있었어. 공식 PDF 18페이지를 보존하고 본문·결론까지 추출해서 정규화 문서와 실행 입력을 복구했어. 원래 HTML 문서와 manifest도 삭제하지 않았어. [원문 복구 기록](2026-W45-source-recovery.json)에 이전·이후 SHA와 PDF SHA를 남겼어. PDF 다단 편집의 읽기 순서 위험은 남아 있으며 별도 확장 보고서 전체와 모든 참고문헌을 독립 검증한 것은 아니야.

## 개념과 관계

논문별로 다음 7개 개념을 추가하고 원문 근거를 연결했어.

1. 스냅샷 일관성을 지키는 로봇 실행 — Snapshot-consistent robot execution
2. 시각 근거 상태의 완전성 — Visual evidence state coverage
3. 새 검증 자료 기반 하네스 채택 — Fresh-validation harness admission
4. 중간 문맥을 제외한 미래 조각 감독 — Gap-conditioned future chunk supervision
5. 시간 범위가 있는 행동 조건 — Temporally scoped action conditioning
6. 민감도별 메모리 게이트 배분 — Sensitivity-allocated memory gating
7. 질문을 격리한 공유 상태 점수화 — Question-isolated shared-state scoring

뉴스에는 **결과와 과정의 공동 평가 — Outcome and process joint evaluation**를 추가했어. 기존 이름·alias와 중복되는 항목은 없었어. 뉴스 유래 개념은 `suggested`, confidence 0으로 유지했어. 논문 개념의 `verified`는 저장소의 근거 검증 상태이며 연구 결과의 독립 재현을 뜻하지 않아.

**논문→개념 소개 관계 7개**, **논문 간 신규 관계 0개**, **개념 간 신규 관계 0개**야. 이번 논문 카드의 결정적 shortlist가 비어 있어 주제 유사성만으로 관계를 만들지 않았어. 에이전트 검증, 영상의 시간 표현, 메모리·결정 읽기라는 비교는 주간 종합의 해석으로만 남겼어.

## 기술 동향

**Inkling 2 Small 1건**을 ‘주목할 기술’로 선정했어. 공식 발표일은 **2026-11-05**야.

- [공식 발표](https://thinkingmachines.ai/news/inkling-2-small/), [모델 카드](https://thinkingmachines.ai/model-card/inkling-2-small/)
- [Hacker News 관심 근거](https://news.ycombinator.com/item?id=50386338)
- [뉴스 artifact와 조사 범위](../../analysis/weeks/2026-W45/news.json)
- [원문 snapshot 메타데이터](2026-W45-news-sources.json)

모델·에이전트·비전·오디오·로보틱스를 나눠 날짜를 포함한 일반 검색과 공식 발표 확인을 수행했어. Ampersand, LFM3, T-Rex, SFX v3는 최초 발표일과 후속 안내·홍보 날짜를 구분해 제외 이유를 기록했어. Vercel Ampersand 변경 로그 열람 실패는 검증 완료로 세지 않았고 제한으로 남겼어. 모든 발표를 망라한 조사는 아니야.

선정 뉴스는 발표·배경·원리·비교·평가·활용·한계·해석의 8개 절로 작성했어. 공식 주장과 해석·예시를 구분했고, 공식 자료 2개와 HN 원문을 UTF-8 snapshot·조사 시각·SHA·발췌로 보존했어. HN 토론은 성능의 독립 검증이 아니며 외부 두 도메인의 실질적 관심을 확인하지 않아 `hot`으로 표시하지 않았어. 가중치 공개는 당시 발표의 계획과 현재 접근 가능 상태를 구분했어.

## 검증 결과

- 논문 7편의 분석·카드·개념·`study-guide-v2` 스키마, 원문 발췌·위치·수치 및 입력 SHA 검사 통과.
- 원본 source 파일의 SHA가 manifest와 일치하고 정규화 문서가 추출 실행 입력과 일치함을 7편 모두 확인했어.
- 처리 완료 카탈로그는 W45 논문 7편, 뉴스 카탈로그는 별도 1건이야. 뉴스↔개념 위키 양방향 링크도 확인했어.
- 정리 전 **308 HTML·2,378 내부 링크**, 정리 후 **290 HTML·2,330 내부 링크** 검사 통과. 줄어든 것은 삭제한 W37 임시 페이지야. 정식 보고서는 보존했어.
- 실제 Chrome에서 주간 보고서·논문·뉴스·전체 위키와 연구 지도 **81페이지 × 390px/1440px**를 검사했어. 가로 넘침과 JavaScript 예외가 없고, 목차·근거 열고 닫기를 실제 클릭으로 확인했어. 목차 앵커 이동과 표 내부 스크롤도 통과했어. 대표 화면 3개를 보존하고 육안 확인했어.
- `uv run ruff check src tests` 및 정리 후 `uv run ruff check --no-cache .` 통과. `uv run mypy`: **51개 소스 파일 통과**. `uv run pytest`: **86 passed**. `git diff --check` 통과.
- 첫 완료 뒤 뉴스 개념이 전체 개념 목록에 포함되는 통합 재실행에서 index와 실행 해시가 한 번 바뀌었어. 이후 반복 `--resume --no-open`에서는 **947개 파일 해시가 동일**했어. 변경된 최종 index만 두 화면 폭에서 다시 확인했어.
- Git 추적·비무시 파일의 20MiB 초과 파일, 원문 PDF·재생성 캐시, 인증 파일명, 주요 토큰·개인키 패턴 검사 통과. 기존 `cache/.gitkeep`은 빈 디렉터리 표식이므로 실제 캐시와 구분했어.

## 저장 공간 정리

보존 범위는 **W38~W45**, HTTP cutoff는 **2026-09-14 00:00 UTC**야. 미완료 정식 실행과 미완료 추출 실행은 없었어. HTTP 응답 **423건 모두 기한 안**이어서 삭제하지 않았어.

최종 성공과 검증 뒤 정확한 경로·크기·SHA를 기록한 **388파일**을 개별 삭제했어.

- 완료 W37의 preview/extraction/analysis 임시 보고서와 대응 실행 자료: **24파일**
- mypy·pytest·Ruff 캐시, 검사용 Chrome 프로필, 임시 helper의 bytecode: **350파일**
- 세션 작성·검사 helper 및 중복 임시 입력: **14파일**

검사용 Chrome 프로세스 종료를 확인했고 심볼릭 링크를 따라 삭제하지 않았어. 빈 하위 디렉터리만 후속 제거했어. 보존 대상 **4,894파일**의 해시는 정리 전후 동일했어. 테스트가 참조하는 `runs/extraction/2026-W35.json`도 유지했어.

`.venv`는 실행 환경, `cache/documents`는 당시 원문과 provenance, `cache/analysis`는 검증·재실행 입력이므로 보존했어. 뉴스 snapshot, 모든 분석, 카탈로그, 위키, 정식 보고서·runs, 소스·설정·스키마·fixture도 유지했어.

최초 계측 **241.03MiB(246,816KiB)** → 정리 직전 **303.43MiB(310,708KiB)** → 정리 직후 **274.55MiB(281,136KiB)**야. 약 **28.88MiB**를 회수했어. 시작 JSON의 `top_level_du`는 수집이 시작된 뒤 저장된 250,576KiB 계측이므로 최초 값과 구분해 기록했어. 최종 실행 보고와 화면 증거를 추가한 뒤의 용량은 아래 표에 별도로 기록해. 1GiB 또는 주간 200MiB 증가 기준에 해당하지 않아 삭제 범위를 확대하지 않았어.

## 남은 리스크와 변경 범위

학습·추론·벤치마크를 독립 재현하지 않았어. 영상의 물리적 그럴듯함을 정확한 시뮬레이션으로, 긴 스트림 처리를 모든 과거 사실의 정확한 기억으로, 출력 확률을 자동으로 보정된 신뢰도로 일반화하면 안 돼. 뉴스의 공개 계획과 실제 후속 배포 여부도 이 조사 시점 이후 달라질 수 있어. 비밀값 패턴 검사는 모든 형태의 인증정보 부재를 증명하지 않아.

공개 웹·논문 수집 HTTP 요청은 사용했지만 **OpenAI API·외부 LLM API·별도 LLM SDK 호출은 없고 API 토큰 사용량은 0**이야. Python이 과학적 해설을 생성하지 않았고 출처의 명령을 실행하지 않았어.

이번에는 제품 소스·테스트·설정을 수정하지 않았어. 시작 전부터 있던 수집기·테스트·지침 변경과 이전 주차 산출물은 보존했어. Git commit·push·history 변경도 하지 않았어.

## 최종 디스크 사용량

최초 **241.03MiB** → 정리 직전 **303.43MiB** → 최종 **275.02MiB**. 최초 대비 **+33.99MiB**야. 원문·상세 해설·정식 보고서와 검증 증거가 증가분에 포함돼.

| 경로 | 최초 KiB | 정리 직전 KiB | 최종 KiB |
|---|---:|---:|---:|
| `.` | 246,816 | 310,708 | 281,620 |
| `.git` | 1,724 | 1,724 | 1,724 |
| `.idea` | 28 | 28 | 28 |
| `.mypy_cache` | 0 | 18,380 | 0 |
| `.pytest_cache` | 0 | 20 | 0 |
| `.ruff_cache` | 0 | 16 | 0 |
| `.venv` | 136,432 | 136,432 | 136,432 |
| `analysis` | 8,052 | 9,248 | 9,248 |
| `cache` | 72,116 | 101,448 | 101,448 |
| `catalog` | 5,876 | 7,404 | 7,404 |
| `config` | 4 | 4 | 4 |
| `knowledge` | 384 | 428 | 428 |
| `prompts` | 16 | 16 | 16 |
| `reports` | 6,408 | 7,288 | 6,784 |
| `runs` | 13,896 | 26,392 | 16,224 |
| `schemas` | 56 | 56 | 56 |
| `src` | 1,044 | 1,044 | 1,044 |
| `tests` | 572 | 572 | 572 |
