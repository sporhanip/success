"""Claude API 호출 공통부."""
from __future__ import annotations

import json
import os

MODEL = os.environ.get("EDITOR_MODEL", "claude-opus-5-5")
_client = None


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def check() -> str | None:
    """키와 잔액 확인. 문제가 없으면 None, 있으면 이유를 돌려줍니다."""
    import anthropic
    try:
        client().messages.create(model=MODEL, max_tokens=16, messages=[{"role": "user", "content": "hi"}])
        return None
    except anthropic.AuthenticationError:
        return "API 키가 올바르지 않습니다."
    except anthropic.APIStatusError as e:
        if "credit balance" in str(e.message):
            return "API 크레딧 잔액이 없습니다 (platform.claude.com > Plans & Billing 에서 충전)."
        return f"API 오류 ({e.status_code}): {e.message[:200]}"
    except anthropic.APIConnectionError:
        return "인터넷 연결을 확인해 주세요."


def client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(max_retries=4, timeout=600)
    return _client


def _request(system: str, user: str, effort: str, max_tokens: int, output_format: dict | None):
    output_config = {"effort": effort}
    if output_format is not None:
        output_config["format"] = output_format
    resp = client().beta.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # 안전 분류기가 거절하면 서버가 다른 모델로 이어서 처리
        system=system,
        output_config=output_config,
        messages=[{"role": "user", "content": user}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude가 요청을 거절했습니다.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("응답이 너무 길어서 잘렸습니다.")
    return "".join(b.text for b in resp.content if b.type == "text")


def ask_json(system: str, user: str, schema: dict, effort: str = "medium", max_tokens: int = 16000) -> dict:
    text = _request(system, user, effort, max_tokens, {"type": "json_schema", "schema": schema})
    return json.loads(text)


def ask_text(system: str, user: str, effort: str = "medium", max_tokens: int = 16000) -> str:
    return _request(system, user, effort, max_tokens, None)
