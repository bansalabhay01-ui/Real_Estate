"""The exact Claude request the wrapper sends, checked offline through a fake HTTP transport (no key, no cost)."""

import json

import anthropic
import httpx2
import pytest

from app.ai.llm_client import LLMClient, LLMError
from app.utils import RateLimit


def claude_wrapper(handler, model: str) -> LLMClient:
    client = LLMClient()
    client.provider, client.model = "anthropic", model
    client._claude_client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return client


def reply(stop_reason: str = "end_turn", text: str = "Here are two homes in Pune.") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}] if text else [],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        },
    )


def test_opus_request_uses_low_effort_and_refusal_fallback():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        seen["beta"] = request.headers.get("anthropic-beta", "")
        return reply()

    wrapper = claude_wrapper(handler, "claude-opus-5-5")
    text = wrapper.generate("system prompt", [{"role": "user", "content": "3BHK in Pune?"}])

    assert text == "Here are two homes in Pune."
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "system prompt"
    assert body["messages"] == [{"role": "user", "content": "3BHK in Pune?"}]
    assert body["output_config"] == {"effort": "low"}
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    assert "temperature" not in body  # removed from the API; sending it is a 400


def test_haiku_request_has_no_fallback():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        return reply()

    claude_wrapper(handler, "claude-haiku-5-5").generate("s", [{"role": "user", "content": "hi"}])
    assert "fallbacks" not in seen["body"]
    assert seen["body"]["output_config"] == {"effort": "low"}


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (reply(stop_reason="refusal", text=""), "declined"),
        (httpx2.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "bad key"}}), "API key"),
        (httpx2.Response(429, json={"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}), "rate limit"),
        (reply(text=""), "empty"),
    ],
)
def test_failures_become_llm_errors(response, message):
    wrapper = claude_wrapper(lambda request: response, "claude-opus-5-5")
    with pytest.raises(LLMError, match=message):
        wrapper.generate("s", [{"role": "user", "content": "hi"}])


SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"], "additionalProperties": False}


def test_json_request_uses_structured_outputs_with_low_effort():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        return reply(text='{"city": "Pune"}')

    wrapper = claude_wrapper(handler, "claude-opus-5-5")
    assert wrapper.generate_json("extract", [{"role": "user", "content": "Pune mein"}], SCHEMA) == {"city": "Pune"}
    body = seen["body"]
    assert body["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert body["fallbacks"] == "default" and "temperature" not in body


def test_json_answers_that_are_cut_off_or_not_json_are_errors():
    cut_off = claude_wrapper(lambda request: reply(stop_reason="max_tokens", text='{"city": "Pu'), "claude-opus-5-5")
    with pytest.raises(LLMError, match="cut off"):
        cut_off.generate_json("s", [{"role": "user", "content": "hi"}], SCHEMA)
    prose = claude_wrapper(lambda request: reply(text="Sorry, I can't help with that."), "claude-opus-5-5")
    with pytest.raises(LLMError, match="JSON"):
        prose.generate_json("s", [{"role": "user", "content": "hi"}], SCHEMA)


def test_json_from_models_without_a_schema_is_unwrapped():
    from app.ai.llm_client import _json_object

    assert _json_object('```json\n{"type": "broker"}\n```', "groq") == {"type": "broker"}
    assert _json_object('Here you go: {"a": 1}', "gemini") == {"a": 1}
    with pytest.raises(LLMError):
        _json_object("[1, 2]", "groq")


def test_past_the_daily_limit_callers_fall_back_to_templates():
    sent = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return reply(text='{"city": "Pune"}')

    wrapper = claude_wrapper(handler, "claude-haiku-5-5")
    wrapper._budget = RateLimit(2, 3600)
    wrapper.generate("s", [{"role": "user", "content": "hi"}])
    wrapper.generate_json("s", [{"role": "user", "content": "Pune mein"}], SCHEMA)
    with pytest.raises(LLMError, match="LLM_DAILY_LIMIT"):
        wrapper.generate("s", [{"role": "user", "content": "hi"}])
    assert len(sent) == 2  # the third call never left the server


def test_on_a_stage_one_failed_call_is_not_tried_again(monkeypatch):
    """LLM_TIMEOUT_SECONDS and LLM_RETRIES reach the Claude client, so weak Wi-Fi costs seconds and then a template answers."""
    from dataclasses import replace

    from app.ai import llm_client

    sent, made = [], {}
    real = anthropic.Anthropic

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        raise httpx2.ReadTimeout("too slow", request=request)

    def client(**kwargs):
        made.update(kwargs)
        return real(**kwargs, http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))

    monkeypatch.setattr(llm_client, "settings", replace(llm_client.settings, anthropic_api_key="test-key", llm_timeout_seconds=8, llm_retries=0))
    monkeypatch.setattr(llm_client.anthropic, "Anthropic", client)
    wrapper = LLMClient()
    wrapper.provider, wrapper.model = "anthropic", "claude-opus-5-5"
    with pytest.raises(LLMError, match="timeout"):
        wrapper.generate("s", [{"role": "user", "content": "hi"}])
    assert (made["timeout"], made["max_retries"]) == (8.0, 0)
    assert len(sent) == 1


# ---------------------------------------------------------------- the Groq request, checked offline too


def groq_wrapper(monkeypatch, model: str, *answers) -> tuple[LLMClient, list[dict]]:
    """A Groq client that gets `answers` one by one, and the list its requests are written to."""
    import httpx

    from app.ai import llm_client

    waiting, sent = list(answers), []

    def post(url, *, json, headers, timeout):
        sent.append(json)
        status, content = waiting.pop(0)
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(llm_client.httpx, "post", post)
    wrapper = LLMClient()
    wrapper.provider, wrapper.model = "groq", model
    return wrapper, sent


def test_groq_leaves_room_for_the_models_thinking(monkeypatch):
    """gpt-oss thinks first, inside the same token limit, so 512 tokens for the JSON alone could run out."""
    from app.ai.llm_client import DEFAULT_MODELS

    wrapper, sent = groq_wrapper(monkeypatch, DEFAULT_MODELS["groq"], (200, '{"city": "Pune"}'))
    assert wrapper.generate_json("extract", [{"role": "user", "content": "Pune mein"}], SCHEMA, max_tokens=512) == {"city": "Pune"}
    body = sent[0]
    assert body["model"] == "openai/gpt-oss-120b"
    assert (body["reasoning_effort"], body["include_reasoning"]) == ("low", False)
    assert body["max_completion_tokens"] == 1024
    assert body["response_format"] == {"type": "json_object"}
    assert json.dumps(SCHEMA) in body["messages"][0]["content"]


def test_other_groq_models_get_no_thinking_settings(monkeypatch):
    wrapper, sent = groq_wrapper(monkeypatch, "some/other-model", (200, "Hello"))
    assert wrapper.generate("s", [{"role": "user", "content": "hi"}], max_tokens=300) == "Hello"
    assert sent[0]["max_completion_tokens"] == 300
    assert "reasoning_effort" not in sent[0] and "include_reasoning" not in sent[0]


def test_groqs_smaller_model_steps_in_when_the_main_one_is_at_its_limit(monkeypatch):
    wrapper, sent = groq_wrapper(monkeypatch, "openai/gpt-oss-120b", (429, ""), (200, "Two homes in Pune."))
    assert wrapper.generate("s", [{"role": "user", "content": "3BHK in Pune?"}]) == "Two homes in Pune."
    assert [body["model"] for body in sent] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


def test_both_groq_models_at_their_limit_is_an_llm_error(monkeypatch):
    wrapper, sent = groq_wrapper(monkeypatch, "openai/gpt-oss-120b", (429, ""), (429, ""))
    with pytest.raises(LLMError, match="rate limit"):
        wrapper.generate("s", [{"role": "user", "content": "hi"}])
    assert len(sent) == 2
