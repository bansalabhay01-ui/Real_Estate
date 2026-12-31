"""One wrapper for every LLM call, so the provider can be switched by changing a key in backend/.env.

With LLM_PROVIDER=auto (the default) the first key that is set wins: ANTHROPIC_API_KEY (Claude), then
GEMINI_API_KEY, then GROQ_API_KEY. LLM_MODEL overrides the provider's default model.
With no key, or LLM_PROVIDER=none, available() is False and callers use their template fallback.
Every failure raises LLMError, so callers fall back the same way and the demo never breaks.

generate() returns reply text; generate_json() returns a JSON object for extraction and classification. Callers
still check every value, because only Claude's structured outputs guarantee the schema.
"""

import json
import logging
import re

import anthropic
import httpx

from ..config import settings
from ..utils import RateLimit

log = logging.getLogger("leadops.llm")

DEFAULT_MODELS = {
    "anthropic": "claude-opus-5-5",  # best quality; LLM_MODEL=claude-haiku-5-5 costs much less
    "gemini": "gemini-flash-latest",
    "groq": "openai/gpt-oss-120b",  # Groq switched llama-3.3-70b-versatile off on 16 Aug 2026
}

# Groq's free plan limits each model separately, so a smaller model can answer while the main one is at its limit.
GROQ_BACKUP_MODEL = "openai/gpt-oss-20b"
# Groq's gpt-oss models think before they answer, and the thinking uses up the same token limit as the answer. Without extra
# room a small limit can run out before the JSON is finished, and the call fails.
GROQ_THINKING_TOKENS = 512

# Claude models that take output_config.effort (older models reject it).
_EFFORT_MODEL_PREFIXES = (
    "claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-mythos-5",
    "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8", "claude-sonnet-4-6",
)  # fmt: skip
# Claude models that support Anthropic's server-side refusal fallback (fallbacks="default").
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-sonnet-5-5"}


# How many calls one IP address may cause in 24 hours. IDs from a browser are free to make up, so the address is what counts.
CALLS_PER_PERSON = RateLimit(settings.llm_person_daily_limit, 24 * 3600)


class LLMError(Exception):
    """Any LLM failure: no provider, network error, timeout, rate limit, refusal or empty answer."""


class LLMRateLimit(LLMError):
    """Gemini or Groq said "too many requests" (429)."""


class LLMClient:
    def __init__(self) -> None:
        self.provider = self._pick_provider()
        self.model = settings.llm_model or DEFAULT_MODELS.get(self.provider or "", "")
        self._claude_client: anthropic.Anthropic | None = None
        self._budget = RateLimit(settings.llm_daily_limit, 24 * 3600)

    def _spend_one_call(self) -> None:
        """Past LLM_DAILY_LIMIT calls in 24 hours, every caller falls back to its template until older calls age out."""
        if not self._budget.allow("calls"):
            raise LLMError(f"LLM_DAILY_LIMIT reached ({settings.llm_daily_limit} calls in 24 hours)")

    @staticmethod
    def _pick_provider() -> str | None:
        keys = {"anthropic": settings.anthropic_api_key, "gemini": settings.gemini_api_key, "groq": settings.groq_api_key}
        choice = settings.llm_provider
        if choice in ("none", "off", "template"):
            return None
        if choice in keys:  # a forced provider still needs its key
            return choice if keys[choice] else None
        return next((name for name, key in keys.items() if key), None)

    def available(self) -> bool:
        return self.provider is not None

    def describe(self) -> str:
        return f"{self.provider}:{self.model}" if self.provider else "template"

    def generate(self, system: str, messages: list[dict[str, str]], *, max_tokens: int = 1024) -> str:
        """Reply text for a conversation.

        messages: [{"role": "user" | "assistant", "content": "..."}], oldest first, ending with the user.
        max_tokens applies to Gemini and Groq; Claude gets a generous cap because its thinking counts too.
        """
        if self.provider is None:
            raise LLMError("No LLM provider is configured")
        self._spend_one_call()
        if self.provider == "anthropic":
            text = self._claude(system, messages)
        elif self.provider == "gemini":
            text = self._gemini(system, messages)
        else:
            text = self._groq(system, messages, max_tokens)
        text = text.strip()
        if not text:
            raise LLMError(f"{self.provider} returned an empty answer")
        return text

    def generate_json(self, system: str, messages: list[dict[str, str]], schema: dict, *, max_tokens: int = 1024) -> dict:
        """A JSON object that follows `schema` (a JSON Schema whose objects all set additionalProperties: false).

        Claude gets it as a structured output, so its answer always parses. Gemini and Groq get their JSON mode
        with the schema in the system prompt. Any failure, including JSON that doesn't parse, raises LLMError.
        """
        if self.provider is None:
            raise LLMError("No LLM provider is configured")
        self._spend_one_call()
        if self.provider == "anthropic":
            text = self._claude(system, messages, json_schema=schema)
        else:
            described = f"{system}\n\nReply with only a JSON object that follows this JSON schema:\n{json.dumps(schema)}"
            if self.provider == "gemini":
                text = self._gemini(described, messages, json_mode=True)
            else:
                text = self._groq(described, messages, max_tokens, json_mode=True)
        return _json_object(text, self.provider)

    # ---------------------------------------------------------------- Claude (Anthropic SDK)

    def _claude(self, system: str, messages: list[dict[str, str]], *, json_schema: dict | None = None) -> str:
        if self._claude_client is None:
            # Chat should fall back to a template quickly rather than keep a visitor waiting.
            self._claude_client = anthropic.Anthropic(
                api_key=settings.anthropic_api_key, timeout=float(settings.llm_timeout_seconds), max_retries=settings.llm_retries
            )
        params: dict = {"model": self.model, "max_tokens": 16000, "system": system, "messages": messages}
        output_config: dict = {}
        if self.model.startswith(_EFFORT_MODEL_PREFIXES):
            output_config["effort"] = "low"  # short replies and small JSON objects: quick and cheap
        if json_schema is not None:  # structured outputs: the answer is guaranteed to follow the schema
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        if output_config:
            params["output_config"] = output_config
        try:
            if self.model in _FALLBACK_MODELS:
                # If Claude's safety checks decline a message, Anthropic re-runs it on its recommended
                # fallback model inside the same call instead of returning a refusal.
                response = self._claude_client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
                )
            else:
                response = self._claude_client.messages.create(**params)
        except anthropic.AuthenticationError as exc:
            raise LLMError("Claude rejected the API key (check ANTHROPIC_API_KEY)") from exc
        except anthropic.NotFoundError as exc:
            raise LLMError(f"Claude model not found: {self.model} (check LLM_MODEL)") from exc
        except anthropic.RateLimitError as exc:
            raise LLMError("Claude rate limit or credit limit reached") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Claude API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:  # includes timeouts
            raise LLMError("Could not reach the Claude API (network problem or timeout)") from exc
        if response.stop_reason == "refusal":
            raise LLMError("Claude declined to answer this message")
        if json_schema is not None and response.stop_reason == "max_tokens":
            raise LLMError("Claude's JSON answer was cut off")
        return "".join(block.text for block in response.content if block.type == "text")

    # ---------------------------------------------------------------- Gemini and Groq (REST)

    def _gemini(self, system: str, messages: list[dict[str, str]], *, json_mode: bool = False) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            # Room for the model's thinking as well as the reply; keep replies short through the prompt.
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 4096},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        data = self._post("Gemini", url, body, {"x-goog-api-key": settings.gemini_api_key})
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            reason = (data.get("candidates") or [{}])[0].get("finishReason", "unknown")
            raise LLMError(f"Gemini returned no answer (finish reason: {reason})") from exc
        return "".join(part.get("text", "") for part in parts if not part.get("thought"))

    def _groq(self, system: str, messages: list[dict[str, str]], max_tokens: int, *, json_mode: bool = False) -> str:
        try:
            return self._groq_call(self.model, system, messages, max_tokens, json_mode)
        except LLMRateLimit:
            if self.model == GROQ_BACKUP_MODEL:
                raise
            log.warning("%s is at its Groq limit, asking %s instead", self.model, GROQ_BACKUP_MODEL)
            return self._groq_call(GROQ_BACKUP_MODEL, system, messages, max_tokens, json_mode)

    def _groq_call(self, model: str, system: str, messages: list[dict[str, str]], max_tokens: int, json_mode: bool) -> str:
        body = {
            "model": model,
            "messages": [{"role": "system", "content": system}, *messages],
            "temperature": 0.4,
            "max_completion_tokens": max_tokens,
        }
        if model.startswith("openai/gpt-oss"):  # short replies and small JSON objects need little thinking
            body["reasoning_effort"] = "low"
            body["include_reasoning"] = False
            body["max_completion_tokens"] = max_tokens + GROQ_THINKING_TOKENS
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {settings.groq_api_key}"}
        data = self._post("Groq", "https://api.groq.com/openai/v1/chat/completions", body, headers)
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("Groq returned no answer") from exc

    @staticmethod
    def _post(name: str, url: str, body: dict, headers: dict[str, str]) -> dict:
        try:
            response = httpx.post(url, json=body, headers=headers, timeout=float(settings.llm_timeout_seconds))
        except httpx.HTTPError as exc:
            raise LLMError(f"Could not reach {name} ({exc.__class__.__name__})") from exc
        if response.status_code == 429:
            raise LLMRateLimit(f"{name} rate limit reached: {response.text[:300]}")
        if response.status_code >= 400:
            raise LLMError(f"{name} API error {response.status_code}: {response.text[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise LLMError(f"{name} sent a response that isn't JSON") from exc


def _json_object(text: str, provider: str | None) -> dict:
    """The JSON object in an answer; tolerates a ```json fence or words around it from models without a schema."""
    cleaned = re.sub(r"^```(?:json)?|```$", "", (text or "").strip()).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end < start:
        raise LLMError(f"{provider} didn't return a JSON object")
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"{provider} returned JSON that doesn't parse") from exc
    if not isinstance(value, dict):
        raise LLMError(f"{provider} returned JSON that isn't an object")
    return value


llm = LLMClient()
