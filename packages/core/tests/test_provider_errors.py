"""Readable model provider errors (issue #438)."""

from redcell_core.engine.provider_errors import (
    AUTH,
    OTHER,
    PERMISSION,
    RATE_LIMITED,
    RAW_LIMIT,
    UNAVAILABLE,
    describe_provider_error,
    is_fatal_provider_error,
)

FAKE_PROJ_KEY = "sk-" + "proj-" + "abcdefghijklmnop" + "1234"
FAKE_OR_KEY = "sk-or-" + "v1-" + "0123456789abcdef"
FAKE_JWT = ".".join(["eyJhbGci" + "OiJIUzI1NiJ9", "payload", "sig"])
FAKE_GOOGLE_KEY = "AIza" + "SyA1234567890" + "abcdefghijklmnopqrs"
FAKE_HEADER_KEY = "secret" + "value123"
FAKE_SECRET = "mysuper" + "secretkey"

SAMPLE = (
    'litellm.APIError: APIError: OpenrouterException - {"error":{"message":"Provider returned error",'
    '"code":403,"metadata":{"raw":"{\\"error\\":{\\"message\\":\\"Your access has been restricted due to '
    'repeated policy violations.\\",\\"type\\":\\"permission_error\\",\\"param\\":null,\\"code\\":'
    '\\"user_blocked\\"}}","provider_name":"Google AI Studio","is_byok":false}},"user_id":"user_1"}'
    ' {"error":{"message":"Provider returned error","code":502,"metadata":{"raw":"upstream timed out",'
    '"provider_name":"Google Vertex"}}}'
)


class APIError(Exception):
    __module__ = "litellm.exceptions"


class AuthenticationError(Exception):
    __module__ = "litellm.exceptions"

    def __init__(self, message, status_code=401):
        super().__init__(message)
        self.status_code = status_code


def test_sample_digs_out_the_innermost_message():
    info = describe_provider_error(APIError(SAMPLE))
    assert info.reason == "Your access has been restricted due to repeated policy violations."
    assert info.kind == PERMISSION
    assert info.code == 403
    assert info.provider == "Google AI Studio"
    assert info.from_provider
    assert info.fatal


def test_sample_as_a_string_gives_the_same_reason():
    info = describe_provider_error(SAMPLE)
    assert info.reason == "Your access has been restricted due to repeated policy violations."
    assert info.kind == PERMISSION


def test_truncated_payload_still_yields_the_reason():
    cut = SAMPLE[:SAMPLE.index("provider_name") + 20]
    info = describe_provider_error(cut)
    assert info.reason == "Your access has been restricted due to repeated policy violations."
    assert info.kind == PERMISSION
    assert info.code == 403


def test_activity_line_leads_with_the_reason_and_trims_the_raw_payload():
    line = describe_provider_error(APIError(SAMPLE)).activity_line()
    assert line.startswith("engine error: the model provider refused the request")
    assert "Your access has been restricted due to repeated policy violations." in line.split("Raw error:")[0]
    raw = line.split("Raw error: ", 1)[1]
    assert len(raw) <= RAW_LIMIT + 3
    assert "502" not in raw


def test_chat_message_says_what_failed_why_and_what_to_do():
    text = describe_provider_error(APIError(SAMPLE)).chat_message()
    assert text == (
        "The run stopped because the model provider refused the request (Google AI Studio, HTTP 403). "
        "The provider said: Your access has been restricted due to repeated policy violations. "
        "Check the provider account or pick another model, then Resume."
    )


def test_plain_string_keeps_its_text():
    info = describe_provider_error("something odd happened")
    assert info.reason == "something odd happened"
    assert info.kind == OTHER
    assert info.code is None
    assert not info.from_provider
    assert not info.fatal


def test_authentication_error_is_named_and_fatal():
    exc = AuthenticationError(
        "litellm.AuthenticationError: AuthenticationError: OpenAIException - Error code: 401 - "
        f"{{'error': {{'message': 'Incorrect API key provided: {FAKE_PROJ_KEY}. You can find "
        "your API key at https://platform.openai.com/account/api-keys.', 'type': 'invalid_request_error', "
        "'code': 'invalid_api_key'}}"
    )
    info = describe_provider_error(exc)
    assert info.kind == AUTH
    assert info.code == 401
    assert info.fatal
    assert is_fatal_provider_error(exc)
    assert info.reason.startswith("Incorrect API key provided")
    for text in (info.reason, info.activity_line(), info.chat_message()):
        assert FAKE_PROJ_KEY not in text
        assert FAKE_PROJ_KEY[8:] not in text


def test_rate_limit_is_named_and_not_fatal():
    info = describe_provider_error(
        'litellm.RateLimitError: RateLimitError: OpenrouterException - {"error":{"message":'
        '"Rate limit exceeded: free-models-per-min.","code":429,"metadata":{"headers":{}}}}'
    )
    assert info.kind == RATE_LIMITED
    assert info.code == 429
    assert info.reason == "Rate limit exceeded: free-models-per-min."
    assert not info.fatal


def test_server_error_is_provider_unavailable():
    info = describe_provider_error('litellm.ServiceUnavailableError: {"error":{"message":"Overloaded","code":503}}')
    assert info.kind == UNAVAILABLE
    assert info.code == 503
    assert not info.fatal


def test_garbage_never_raises():
    odd = [None, "", 0, b"\xff\xfe", object(), "{" * 5000, '{"error":', '{"message": 12}',
           "\\\\\\\"message\\\\\\\":", ["list"], {"error": {"message": "dict input"}}]
    for value in odd:
        info = describe_provider_error(value)
        assert isinstance(info.reason, str)
        assert isinstance(info.activity_line(), str)
        assert isinstance(info.chat_message(), str)


def test_keys_and_bearer_tokens_are_redacted():
    text = (
        f'litellm.APIError: OpenrouterException - {{"error":{{"message":"bad key {FAKE_OR_KEY} '
        f'sent with Authorization: Bearer {FAKE_JWT}","code":401}}}} '
        f"api_key={FAKE_GOOGLE_KEY} x-api-key: {FAKE_HEADER_KEY}"
    )
    info = describe_provider_error(text, secrets=[FAKE_SECRET])
    line = info.activity_line() + info.chat_message() + info.reason
    for leaked in (FAKE_OR_KEY[9:], FAKE_JWT.split(".")[0], FAKE_GOOGLE_KEY[:17], FAKE_HEADER_KEY):
        assert leaked not in line
    assert "[redacted]" in line


def test_explicit_secrets_are_redacted():
    info = describe_provider_error(f"upstream echoed {FAKE_SECRET} back", secrets=[FAKE_SECRET, ""])
    assert FAKE_SECRET not in info.activity_line()
    assert FAKE_SECRET not in info.reason


class RateLimitError(Exception):
    __module__ = "litellm.exceptions"

    def __init__(self, message, status_code=429):
        super().__init__(message)
        self.status_code = status_code


def test_own_429_status_wins_over_nested_permission_markers():
    exc = RateLimitError('litellm.RateLimitError: {"error":{"message":"Slow down","code":403,'
                         '"metadata":{"raw":"permission_error forbidden"}}}')
    info = describe_provider_error(exc)
    assert info.kind == RATE_LIMITED
    assert info.code == 429
    assert not info.fatal
    assert not is_fatal_provider_error(exc)


def test_deeply_nested_json_keeps_an_explicit_refusal_fatal():
    for status, kind in ((401, AUTH), (403, PERMISSION)):
        exc = AuthenticationError("litellm.AuthenticationError: " + '{"a":' * 4000 + "1" + "}" * 4000, status_code=status)
        info = describe_provider_error(exc)
        assert info.kind == kind
        assert info.code == status
        assert info.fatal
        assert info.from_provider


def test_deeply_nested_json_does_not_defeat_the_message():
    text = '{"error":{"message":"Invalid API key","code":401,"x":' + "[" * 900 + "]" * 900 + "}}"
    info = describe_provider_error(text)
    assert info.kind == AUTH
    assert info.reason == "Invalid API key"


def test_json_escaped_forms_of_a_configured_key_are_redacted():
    key = "CUSTOM" + "/" + "KEY123"
    escaped = key.replace("/", "\\/")
    nested = escaped.replace("\\", "\\\\")
    text = ('litellm.APIError: {"error":{"message":"bad key ' + escaped + '","metadata":{"raw":"{\\"key\\":\\"'
            + nested + '\\"}"},"code":401}}')
    info = describe_provider_error(text, secrets=[key])
    for out in (info.raw, info.reason, info.activity_line(), info.chat_message()):
        assert "KEY123" not in out
