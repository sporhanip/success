# Mobile MCP 과제 · 모아 영상관

**상태: 스킬 준비 완료 / 실제 휴대폰 동선 기록 대기.**

안드로이드 Chrome에서 모아 영상관의 탐색·검색·재생 동선을 실제로 관찰하고 재사용 가능한 스킬로 정리하는 과제입니다.

- [재사용 스킬](../../.agents/skills/mobile-moa-viewer/SKILL.md)
- [로컬 Codex 실행 요청문](LOCAL-CODEX-PROMPT.md)
- [동선 보고서 양식](RUN-REPORT-TEMPLATE.md)
- [시청자 영상관](https://moa-video-studio-practice.modernabode18.chatgpt.site)

## 지금 확인된 내용

사용자가 제공한 PowerShell 출력에서 안드로이드 ADB 연결 상태 `device`, Node.js 24.16.0, Codex CLI 0.174.0, Mobile MCP 등록 상태 `enabled`를 확인했습니다. 기기 일련번호는 기록하지 않습니다. 이는 Mobile MCP를 통한 실제 앱 탐색 완료를 뜻하지 않습니다.

## 실행 순서

1. 휴대폰을 등록한 윈도우 PC에 연결하고 잠금을 풉니다.
2. PC의 로컬 Codex에서 Mobile MCP 도구로 기기 목록을 조회합니다.
3. 실행 요청문과 스킬에 따라 Chrome에서 사이트를 탐색합니다.
4. 관찰한 내용을 보고서에 기록하고 GitHub에 올립니다.
5. 실제 결과 파일이 등록된 뒤 이 폴더의 링크를 제출합니다.

## 제출물

저장소: https://github.com/sporhanip/success

스킬 준비본이 올라간 것과 실제 동선 분석 제출이 완료된 것은 구분합니다. `runs/`에 실제 결과가 없으면 실기 수행은 미완료 상태입니다.

현재 저장소는 비공개입니다. 평가자가 접근하려면 별도 열람 권한이 필요합니다. 이 작업은 저장소 공개 범위를 변경하지 않습니다.

원본 영상, 사용자 미디어, 로그인 캡처, 비밀키는 제출물에 포함하지 않습니다. 기존 영상 편집기 코드는 이 과제 작업에서 수정하지 않습니다.
