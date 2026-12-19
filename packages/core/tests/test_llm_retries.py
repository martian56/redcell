import httpx
import litellm
import pytest
from redcell_core.config import settings
from redcell_core.engine import llm as llm_mod
from redcell_core.engine.llm import LlmClient
from redcell_core.schemas import LlmSettings

_REQUEST = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

BLOCKED = (
    'OpenrouterException - {"error":{"message":"Provider returned error","code":403,"metadata":{"raw":'
    '"{\\"error\\":{\\"message\\":\\"Your access has been restricted due to repeated policy violations.\\",'
    '\\"type\\":\\"permission_error\\",\\"code\\":\\"user_blocked\\"}}","provider_name":"Google"}}}'
)


def _response():
    return {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 1}}


def _client() -> LlmClient:
    return LlmClient(LlmSettings(provider="openrouter", model="m", api_key="x"))


@pytest.fixture
def calls(monkeypatch):
    seen: list[dict] = []
    plan: list = []

    async def acompletion(**kwargs):
        seen.append(kwargs)
        step = plan.pop(0) if plan else None
        if isinstance(step, BaseException):
            raise step
        return _response()

    async def no_sleep(_seconds):
        seen.append({"slept": _seconds})

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    monkeypatch.setattr(llm_mod.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(llm_mod, "estimate_cost", lambda *a, **k: 0.0)
    monkeypatch.setattr(settings, "llm_num_retries", 2)
    return seen, plan


def _attempts(seen):
    return [c for c in seen if "slept" not in c]


def test_kwargs_leave_retries_to_the_client_and_keep_the_timeout():
    kw = _client()._kwargs()
    assert kw["num_retries"] == 0
    assert kw["timeout"] > 0


@pytest.mark.asyncio
async def test_transient_errors_are_retried(calls):
    seen, plan = calls
    plan.extend([litellm.APIError(status_code=502, message="bad gateway", llm_provider="openrouter", model="m"),
                 litellm.Timeout(message="timed out", llm_provider="openrouter", model="m")])
    out = await _client().complete([])
    assert out["content"] == "ok"
    assert len(_attempts(seen)) == 3
    assert {"slept": 1} not in seen


@pytest.mark.asyncio
async def test_rate_limits_back_off_between_retries(calls):
    seen, plan = calls
    plan.extend([litellm.RateLimitError(message="slow down", llm_provider="openrouter", model="m")] * 3)
    with pytest.raises(litellm.RateLimitError):
        await _client().complete([])
    assert len(_attempts(seen)) == 3
    assert [c for c in seen if "slept" in c] == [{"slept": 1}]


@pytest.mark.asyncio
async def test_blocked_account_is_not_retried(calls):
    seen, plan = calls
    plan.append(litellm.APIError(status_code=502, message=BLOCKED, llm_provider="openrouter", model="m"))
    with pytest.raises(litellm.APIError):
        await _client().complete([])
    assert len(_attempts(seen)) == 1


@pytest.mark.asyncio
async def test_bad_key_is_not_retried(calls):
    seen, plan = calls
    plan.append(litellm.AuthenticationError(message="Incorrect API key provided", llm_provider="openai",
                                            model="m"))
    with pytest.raises(litellm.AuthenticationError):
        await _client().complete([])
    assert len(_attempts(seen)) == 1


@pytest.mark.asyncio
async def test_permission_denied_is_not_retried(calls):
    seen, plan = calls
    plan.append(litellm.PermissionDeniedError(message="forbidden", llm_provider="openai", model="m",
                                              response=httpx.Response(403, request=_REQUEST)))
    with pytest.raises(litellm.PermissionDeniedError):
        await _client().complete([])
    assert len(_attempts(seen)) == 1


@pytest.mark.asyncio
async def test_retry_stops_when_a_later_attempt_is_refused(calls):
    seen, plan = calls
    plan.extend([litellm.Timeout(message="timed out", llm_provider="openrouter", model="m"),
                 litellm.AuthenticationError(message="invalid api key", llm_provider="openai", model="m")])
    with pytest.raises(litellm.AuthenticationError):
        await _client().complete([])
    assert len(_attempts(seen)) == 2


@pytest.mark.asyncio
async def test_rate_limit_mentioning_a_refusal_is_still_retried(calls):
    seen, plan = calls
    plan.append(litellm.RateLimitError(message='{"error":{"message":"slow down","code":403,"type":"permission_error"}}',
                                       llm_provider="openrouter", model="m"))
    out = await _client().complete([])
    assert out["content"] == "ok"
    assert len(_attempts(seen)) == 2
