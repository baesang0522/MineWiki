# AGENTS.md

## 프로젝트 목적
- MineWiki는 공개 연구 자료를 수집하고 원문 근거를 검증해 한국어 주간 리뷰와 정적 개념 위키를 발행한다.
- 주간 수집과 재개는 `minewiki update`, 발행 자료 재생성은 `minewiki build`를 사용한다. 자세한 사용법은 [README](README.md)를 따른다.

## 작업 원칙
- 복잡한 작업은 먼저 관련 파일을 확인하고 Plan을 작성한다.
- 한 번에 하나의 TODO만 처리한다.
- 요청과 관계없는 리팩터링이나 포맷 변경은 하지 않는다.
- 기존 구현을 확인하지 않고 구조를 추측해서 만들지 않는다.
- 코드 수정 후 `git diff`와 관련 테스트를 확인한다.

## 발행 원칙
- 해석과 번역은 원문에 근거해 작성한다. Python 코드는 구조화된 응답의 스키마, 해시, 인용 위치와 참조를 검증한다.
- 발행 입력과 이력은 `data/`, 생성 HTML은 `index.html`과 `wiki/`에 둔다. 비공개 원문과 대기 중인 작업은 `.local/`에 보존한다.
- 함수의 입력, 결과와 실패 조건은 짧은 docstring에 설명한다.

## File Safety
- 모든 파일 접근은 workspace root 내부로 제한한다.
- path traversal과 symlink를 통한 workspace 탈출을 허용하지 않는다.
- 파일 수정 전 현재 내용을 확인한다.
- 전체 overwrite보다 `replace_text` 또는 patch 방식을 우선한다.
- destructive operation은 기본적으로 금지한다.

## Command Safety
- 명령 실행 시 cwd, timeout, exit code, stdout/stderr를 명확히 관리한다.
- `rm -rf`, `sudo`, `git reset --hard`, `git clean` 등 위험 명령은 사용자 승인 없이 실행하지 않는다.

## Python 환경
- dependency 관리는 `uv`를 사용한다.
- 패키지 추가: `uv add`
- 테스트: `uv run pytest`
- 직접 `pip install`은 특별한 이유가 없는 한 사용하지 않는다.

## 변경 시 주의
다음은 기존 주차의 재생성과 미완료 작업의 재개에 영향을 줄 수 있으므로 임의로 변경하지 않는다.
- CLI 명령, 인자 및 종료 코드
- 발행 데이터, 대기 요청 및 응답 스키마
- 자료 식별자, 근거 해시 및 내부 링크
- workspace/path validation 정책
- command 실행 정책

## 작업 완료 시
다음을 간단히 보고한다.
1. 변경한 내용
2. 변경 이유
3. 검증 결과
4. 남은 리스크
