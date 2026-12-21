"""Claude through the official SDK. Credentials are resolved by the SDK, never by this code."""

from typing import Any

import anthropic

from vibe_audit.llm.gateway import Reply


class AnthropicProvider:
    name = "anthropic"

    def __init__(self) -> None:
        self.client = anthropic.Anthropic(timeout=120.0, max_retries=2)

    def send(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_output_tokens: int,
        effort: str,
    ) -> Reply:
        response = self.client.beta.messages.create(
            model=model,
            max_tokens=max_output_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            # On a policy decline the API retries on Anthropic's recommended fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        usage = response.usage
        input_tokens = (
            usage.input_tokens
            + (usage.cache_creation_input_tokens or 0)
            + (usage.cache_read_input_tokens or 0)
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            return Reply(response.model, None, input_tokens, usage.output_tokens, refused=True)
        text = next((b.text for b in response.content if b.type == "text"), None)
        return Reply(response.model, text, input_tokens, usage.output_tokens)
