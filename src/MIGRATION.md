# MineWiki 레거시 자료 보존 및 복구

이 절차는 자료 소유자가 **기존 체크아웃을 업데이트하기 전에** 수행한다. 작업을 멈추고 Git 추적 파일의 수정본과 Git 제외 자료를 포함한 비공개 백업을 만든다. 이미 업데이트했다면 백업 당시 코드와 자료를 격리한 복사본에서 진행한다.

공개 기준 커밋 `94277ee`에서 논문 78편, 개념 94개, 뉴스 10건, 정식 주간 보고서 12개를 확인했다.
`analysis/` 465개, `catalog/` 134개, `runs/` 9개는 `data/`의 manifest에 있는 파일과
SHA-256이 같았다. 공개 보존본에서 원문·manifest·정규화 문서 세트 5편을 확보했고,
나머지 73편은 공개 복사본에서 확인할 수 없었다. 실제 로컬 원문과 미완료 작업의 보존 상태는
해당 자료가 있는 워크스페이스에서 아래 절차를 실행해 확인한다.

## 보존 위치와 판정

| 기존 위치 | 보존 위치 및 기준 |
| --- | --- |
| `catalog/`, `analysis/`, `runs/`의 발행 자료 | `data/manifest.json`에 등재되고 내용이 같은 파일은 기존 경로와 `data/` 경로를 대응시킨다. SHA가 잠긴 과거 개념 스냅샷, 출처, 발행 이력도 파일별로 검증한다. |
| `cache/documents/<safe-id>/` | 누락 파일은 SHA-256을 확인한 공개본으로 개별 보충한다. 기존 로컬 파일의 해시가 공개본과 다르면 충돌을 보고한다. 비공개 파일은 `.local/sources/<safe-id>/`에 보존한다. 원문, 출처 manifest, 정규화 문서가 한 세트다. |
| `catalog/`, `analysis/`, `knowledge/`, `reports/`, `runs/` 및 `cache/`의 고유 파일 | `.local/jobs/legacy/<기존 경로>`에 보존한다. 사용자 편집본과 재생성 가능 여부가 확인되지 않은 산출물도 바이트 그대로 복구할 수 있다. |
| `runs/pending/`, 진행 중인 분석, `cache/analysis/` | 대기 요청과 추출 기록, 확보된 원문 및 분석 입력을 원래 경로대로 복구한다. 발행 카드가 없는 논문도 추출 기록과 대조한다. 아직 생성할 산출물은 대기 요청에 남긴다. |
| `wiki/`의 렌더링 결과 | 공개 발행 자료에서 `uv run --locked minewiki build`로 재생성한다. 기존 `knowledge/`와 `reports/`의 고유 파일은 보존하여 과거 판본과 수동 편집을 복구할 수 있다. |
| `cache/http/` | 응답 본문은 열지 않는다. 경로 또는 Git 추적 이력이 발견되면 `manual_retention`에 기록한다. 원래 위치에 유지하고 별도로 백업·복구를 확인한다. |

보존 목록의 `files`에 파일별 SHA-256, 크기, Git 추적 여부, 복구 원본 경로, 처리 방침과 근거가 나온다.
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
   검증된 파일을 재사용한다. 입력이 바뀌었거나 공개 manifest 해시가 없는 버전 1 목록을
   사용 중이면 기존 백업을 보관하고, 원본과 같은 시점의 공개 자료를 갖춘 새 작업 복사본에서
   다시 조사한다. Git에서 제외되는 `.preservation-*/` 검사용 임시 공간이 필요하다.
3. 동일한 `data/`와 `.local/sources/`, `.local/jobs/legacy/`,
   `.local/jobs/legacy-preservation.json`을 접근 제한된 별도 백업에 함께 보관한다.
   목록의 SHA-256을 신뢰할 수 있는 곳에 따로 기록한다. Git에서 제외된 원문과 복구 자료는
   비공개 백업으로 옮긴다.
4. 레거시 디렉터리가 없는 격리된 복사본에 백업을 가져와 `verify`를 실행한다. 복구에 쓰는
   백업 당시의 `data/manifest.json` SHA-256, 모든 파일의 크기·SHA-256,
   논문·개념·뉴스·주차 식별자와 참조 관계를 검증한다.
   원래 구조로 작업을 재개해야 하면 `uv run --locked python -m
   paper_review.preservation_migration restore`를 실행해 `.local/recovery/`에 복구한다.
   기존 복구 경로에 목록 밖 파일이나 내용이 다른 파일이 있으면 경로를 보고하고 중단한다.
   복구가 끝나면 실제 목적지의 파일과 해시가 목록과 일치하는지 확인한다.

`verify`가 통과한 목록의 `remove_candidate`는 내용이 같은 공개 사본이 있고 기본 운영 경로와
검사된 자료에서 참조하지 않는 기존 파일이다. `retain`의 `reason`에는 미완료 작업, 운영 참조,
비공개 백업 필요 등 보류 근거가 나온다. 운영 경로를 별도로 설정했다면 해당 참조도 확인한다.
`manual_retention`에 남은 경로의 보존은 자동 검증 범위 밖이다. 실제 경로 전환과 폐기는
아래 확인을 마친 뒤 소유자가 승인한 경로에서만 수행한다.

## 전환 전후 대조

이전 레이아웃에서 아래 명령으로 파일의 크기·SHA-256, 논문·개념·뉴스·주차 ID와 참조를 기록한다.
기준 목록을 비공개 백업에 보관하고, 같은 시점의 복원본 루트에서 두 번째 명령을 실행한다.

```bash
uv run --locked python -m paper_review.preservation scan > /path/to/private/baseline.json
uv run --locked python -m paper_review.preservation compare < /path/to/private/baseline.json
```

누락·변경·새 오류와 기존 오류 중 근거 누락을 확인한다. 공개 기준선은 논문 78편, 개념 94개,
뉴스 10건, 주간 보고서 12개다. 기준 커밋 `d704256f24880b63096d0255fd060cc50ce1ab91`의
추적본은 `git archive <커밋> -- <기존 경로>`로 꺼낼 수 있다. 로컬 수정본과 미추적 파일은
별도 백업에서 복원해야 한다. 사용자가 수정한 `prompts/`와 `schemas/`도 따로 대조한다.

1. `verify`와 `restore`가 성공하고 모든 원문과 미완료 작업의 입력이 복구되는지 확인한다.
   비공개 원문은 `.local/sources/`, 진행 중 작업은 `.local/jobs/`에서 재개한다.
   백업의 `.local/jobs/legacy/`에는 과거 상대 경로가 보존되므로 대기 작업이 가리키는 원문과
   응답 해시를 대조하고 새 작업 위치에서 재개를 검증한다.
2. `manual_retention`에 남은 `cache/http/`는 소유자가 개별 확인한다. 재사용할 응답은
   본문·메타데이터 쌍을 같은 상대 경로로 `.local/cache/http/`에 복사하고 크기와 SHA-256을 대조한다.
   기존 대상과 내용이 다르거나 링크·알 수 없는 파일이 있으면 중단하고 원본을 보존한다.
   만료 응답은 새 위치에서 `minewiki clean-cache`가 제시한 파일과 용량을 확인해 정리한다.
3. 새 체크아웃에서 `uv run --locked minewiki build`와 오프라인 재개를 확인한다.
   자료 소유자가 백업·복구 결과와 삭제할 개별 경로를 확인하고 승인한 뒤에만 기존 원본을 정리한다.
   승인이나 복구 검증이 남은 자료는 보존하고 이전을 미완료로 기록한다.
