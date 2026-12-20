# GitHub 기여 표시 점검 — 2026-12-20

## 실제 확인

- 인증된 CLI 계정은 SeoyeonKoh이다.
- 기존 커밋35b4b3d의 GitHub author.login은 null이었다. git author.name은 고서연이지만 도구가 자동 생성한 로컬 컴퓨터 이메일을 사용했다.
- 점검 시 고서연 author 커밋47개 중45개는 .local,2개는 .lan 주소였다. 현재 실험 브랜치의 master 이후32개는 같은 .local 주소를 사용했다. 이는 당시 snapshot이며 후속 커밋 수와 구분한다.
- 커밋은 experiment/handoff-baseline에 보존돼 있으며 master에는 아직 병합되지 않았다.

## 이번에 적용한 수정

- 이 저장소의 미래 커밋 identity만 확인된 계정 ID/username의 GitHub noreply 주소로 설정했다. 전역 git 설정·다른 사람의 작성자·과거 해시를 변경하지 않았다.
- [기여 지도](contribution_map.md)를 만들어 연구 결정·YAML·실행기·테스트·실패 분석을 직접 검토할 수 있게 연결했다.
- 기존 커밋은 삭제되지 않았다. 이번 수정은 과거 커밋의 계정 연결이나 기본 브랜치의 contributor 수를 자동 소급 수정하지 않는다.

## GitHub 표시 조건

[공식 contributor 안내](https://docs.github.com/en/repositories/viewing-activity-and-data-for-your-repository/viewing-a-projects-contributors)에 따르면 기본 브랜치에 병합되지 않았거나 작성 이메일이 계정과 연결되지 않으면 contributor graph에 나타나지 않을 수 있다.
[공식 누락 기여 안내](https://docs.github.com/en/account-and-profile/how-tos/contribution-settings/troubleshooting-missing-contributions)는 .local 같은 일반 컴퓨터 주소를 GitHub 계정에 추가해 연결할 수 없다고 설명한다.

현재 확인한 두 원인은 별개다. 미래 이메일을 고쳐도 미병합 브랜치가 곧바로 기본 브랜치 통계에 합산되는 것은 아니다.
기본 브랜치 변경·자동 병합·force push는 하지 않는다. 검토용 PR과 기여 지도는 코드와 근거를 확인할 수 있게 만드는 것이지 수치 증가를 보장하는 조치가 아니다.

과거 귀속을 고치려면 기존 커밋 보존·동일 tree 검증·작성자 확인과 함께 별도 이력 수정 방안을 검토해야 한다. 공유 master 이력을 수정하거나 커밋 수를 맞추기 위한 빈 커밋·허위 분할은 하지 않는다.
