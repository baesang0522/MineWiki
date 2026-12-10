# MineWiki 레거시 자료 보존 및 복구

공개 기준 커밋 `94277ee`에서 논문 78편, 개념 94개, 뉴스 10건, 정식 주간 보고서 12개를 확인했다.
`analysis/` 465개, `catalog/` 134개, `runs/` 9개는 `data/`의 manifest에 있는 파일과
SHA-256이 같았다. 공개 보존본에서 원문·manifest·정규화 문서 세트 5편을 확보했고,
나머지 73편은 공개 복사본에서 확인할 수 없었다. 실제 로컬 원문과 미완료 작업의 보존 상태는
해당 자료가 있는 워크스페이스에서 아래 절차를 실행해 확인한다.

## 보존 위치와 판정

| 기존 위치 | 보존 위치 및 기준 |
| --- | --- |
| `catalog/`, `analysis/`, `runs/`의 발행 자료 | `data/manifest.json`에 등재되고 내용이 같은 파일은 기존 경로와 `data/` 경로를 대응시킨다. SHA가 잠긴 과거 개념 스냅샷, 출처, 발행 이력도 파일별로 검증한다. |
| `cache/documents/<safe-id>/` | 이미 공개된 동일 바이트는 `data/papers/<safe-id>/document/`에서 가져온다. 나머지는 `.local/sources/<safe-id>/`에 보존한다. 원문, 출처 manifest, 정규화 문서가 한 세트다. |
| `catalog/`, `analysis/`, `knowledge/`, `reports/`, `runs/` 및 `cache/`의 고유 파일 | `.local/jobs/legacy/<기존 경로>`에 보존한다. 사용자 편집본과 재생성 가능 여부가 확인되지 않은 산출물도 바이트 그대로 복구할 수 있다. |
| `runs/pending/`, 진행 중인 분석, `cache/analysis/` | `.local/jobs/legacy/`에 원래 경로대로 보존한다. 미완료 작업이 참조하는 분석 입력, 원문, 검토 결과와 함께 복구한다. |
| `wiki/`의 렌더링 결과 | 공개 발행 자료에서 `uv run --locked minewiki build`로 재생성한다. 기존 `knowledge/`와 `reports/`의 고유 파일은 보존하여 과거 판본과 수동 편집을 복구할 수 있다. |
| `cache/http/` | 다시 수집할 수 있는 HTTP 응답 캐시다. 보존 도구가 읽는 범위에서 제외된다. |

보존 목록의 `files`에 파일별 SHA-256, 크기, Git 추적 여부와 최종 복구 원본 경로가 나온다.
공개본으로만 복구하는 원문 사본의 Git 추적 여부는 `null`이다. `unpublished_documents`는
공개 manifest에서 빠진 논문 ID, `unavailable_documents`는 현재 자료로 원문 세트를 확보할 수
없는 ID다. 손상, 참조 오류, 충돌, Git 추적 파일 누락은 `issues`에 기록된다.
상세 가이드의 입력 문서 SHA, 원문 SHA·크기, 정규화 문서의 출처와 파서 버전,
논문 및 관계의 근거 검증에는 Phase 0 검사를 사용한다.

## 보존 및 복구

작업과 발행을 잠시 멈추고, 실제 원문과 레거시 자료가 들어 있는 별도 워크스페이스에서 실행한다.
명령은 목록과 해시를 JSON으로 출력하므로 결과도 접근을 제한한 위치에 보관한다.

```bash
uv run --locked python -m paper_review.preservation_migration audit
uv run --locked python -m paper_review.preservation_migration migrate
uv run --locked python -m paper_review.preservation_migration verify
```

1. `audit`에서 확보하지 못한 ID와 오류를 확인한다. 누락은 신뢰할 수 있는 기존 백업에서
   복원하고, 서로 다른 원문이나 기존 보존본이 충돌하면 각각을 별도로 확보한 뒤
   가이드와 원문 manifest가 가리키는 입력을 확인한다. 오류나 미확보 ID가 하나라도 남으면
   `migrate`는 완료 목록을 만들지 않는다. 명령의 종료 코드는 성공 0, 조사로 확인된
   무결성 문제 1, 파일 접근·실행 또는 복구 검증 실패 2다.
2. `migrate`는 원본을 유지하고 필요한 비공개 복사본을 저장한다. 목적지에서 다시 복구해
   검증한 다음 `.local/jobs/legacy-preservation.json`을 확정한다. 같은 입력으로 재실행하면
   검증된 파일을 재사용한다. 입력이 바뀌면 기존 목록과 충돌하므로 새 작업 복사본에서
   다시 조사한다. 작업 중에는 검사용 임시 복사본을 위한 디스크 공간이 필요하다.
3. 동일한 `data/`와 `.local/sources/`, `.local/jobs/legacy/`,
   `.local/jobs/legacy-preservation.json`을 접근 제한된 별도 백업에 함께 보관한다.
   목록의 SHA-256을 신뢰할 수 있는 곳에 따로 기록한다. Git에서 제외된 원문과 복구 자료는
   비공개 백업으로 옮긴다.
4. 레거시 디렉터리가 없는 격리된 복사본에 백업을 가져와 `verify`를 실행한다. 복구에 쓰는
   모든 파일의 크기·SHA-256과 논문·개념·뉴스·주차 식별자 및 참조 관계를 검증한다.
   원래 구조로 작업을 재개해야 하면 `uv run --locked python -m
   paper_review.preservation_migration restore`를 실행해 `.local/recovery/`에 복구한다.
   기존 복구 파일과 내용이 다르면 충돌로 중단한다.

`verify`가 통과한 목록에서 `target`이 `data/`로 시작하는 레거시 경로가 바이트 중복 제거
후보다. `.local/`에 대응되는 고유 파일은 별도 백업이 검증될 때까지 보존해야 한다.
미확보 원문, 충돌이 있는 자료, 실행 중인 작업의 입력과 현재 운영이 참조하는 레거시 경로는
폐기 대상에서 제외한다. 실제 경로 전환과 폐기는 후속 Phase에서 수행한다.
