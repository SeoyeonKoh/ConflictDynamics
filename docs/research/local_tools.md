# 로컬 도구

## Stacklit

2026-12-24에 공식 npm `stacklit@0.5.0`을 프로젝트 전용 `.local-tools/`에 설치했다. `./scripts/stacklit`으로 실행하며 전역 npm·사용자 MCP 설정은 변경하지 않았다.

- `init`으로 stacklit.json·DEPENDENCIES.md·로컬 stacklit.html 생성.
- Codex용 프로젝트 AGENTS.md에 코드 지도 연결. 기존 AGENT.md와 다른 파일이며 기존 연구 정책은 덮어쓰지 않았다.
- 버전 출력·실제 query·impact 실행 확인. 생성 시 parse error0건.
- `./scripts/stacklit generate` 또는 `./scripts/stacklit refresh`로 변경 뒤 갱신한다. 자동 git hook은 설치하지 않았다.
- 캐시 폴더 쓰기는 샌드박스에서 거부돼 캐시 없이 생성했다. 지도 생성·질의에는 성공했다.
- `STACKLIT_MAP_ICONS=off`를 wrapper에서 적용한다. 앱 실행·개입 실험을 대신하는 도구가 아니라 코드 탐색 도구다.

## Caveman·Ponytail

두 SKILL.md가 로컬 설치돼 있고 현재 세션에서 읽었다. 짧은 한국어 응답·최소 변경 원칙을 적용한다. 이 호스트가 별도의 전역 on/off 상태를 반환한 것은 아니므로 설치와 전역 토글 상태를 같은 의미로 보고하지 않는다.
