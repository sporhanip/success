# PC의 로컬 Codex에 입력할 요청

이 요청은 휴대폰과 USB로 연결된 윈도우 PC에서 실행한 Codex에 입력합니다. 클라우드 채팅에서는 그 PC의 Mobile MCP 도구가 자동으로 연결되지 않습니다.

```text
Mobile MCP를 사용해 연결된 안드로이드 Chrome 앱의 실제 이용 동선을 분석해줘.
사이트: https://moa-video-studio-practice.modernabode18.chatgpt.site
저장소: https://github.com/sporhanip/success

먼저 Mobile MCP의 기기 목록 도구를 실행하고 실제 연결된 기기를 확인해줘.
도구가 없거나 실행이 실패하면 중단하고 정확한 오류를 알려줘. 연결을 추측하지 마.
저장소에 접근할 수 있으면 .agents/skills/mobile-moa-viewer/SKILL.md와
docs/mobile-mcp/RUN-REPORT-TEMPLATE.md를 읽고 따라줘.

Chrome 실행 → 영상관 열기 → 영상 목록 → '도서관' 검색 →
'없는영상123' 검색 → 검색 지우기 → 영상 재생 → 일시정지 → 목록 복귀를 진행해줘.
각 단계 전후의 실제 화면을 Mobile MCP로 확인하고 도구명, 동작, 관찰 결과를 기록해줘.
재생 버튼을 누른 것과 실제 영상 시간이 진행되는 것을 구분해서 검증해줘.

로그인이 필요하면 내가 휴대폰에서 직접 로그인하도록 멈춰줘.
비밀번호·OTP를 입력하거나 로그인 화면을 기록하지 마.
운영자 화면, SNS 게시, 다른 앱의 개인 정보에는 접근하지 마.

실제로 관찰한 내용만 한국어 동선 보고서로 작성해줘.
실패하거나 확인하지 못한 단계는 그대로 표시하고 가짜 결과를 만들지 마.
기기 일련번호와 계정 이메일은 보고서에서 빼줘.
원본 영상이나 화면 캡처는 GitHub에 올리지 말고 비식별 텍스트 보고서를 사용해줘.

보고서를 docs/mobile-mcp/runs/실제실행일-moa-viewer.md에 저장하고
스킬에서 실제 화면과 다른 부분이 있으면 근거와 함께 수정해줘.
저장소 쓰기 권한이 확인되면 기존 코드는 보존하고 과제 파일만 커밋해줘.
권한이 없으면 로컬 파일을 남기고 파일 위치를 알려줘.
완료되면 실제 실행 결과, GitHub 반영 여부, 제출 URL을 구분해서 알려줘.
```

## PowerShell에서 다시 실행할 때

```powershell
$env:Path += ";C:\Android\platform-tools"
codex.cmd -C "$env:USERPROFILE\mobile-test"
```

등록 상태만 확인되었고 첫 서버 실행에는 패키지를 내려받는 시간이 들 수 있습니다. 오류가 나오면 그대로 확인하며, Windows 보안 설정을 임의로 해제하지 않습니다.
