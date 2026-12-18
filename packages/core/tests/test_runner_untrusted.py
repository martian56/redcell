"""Nonce-framing untrusted tool output before it reaches the model (issue #293)."""

from redcell_core.engine.runner import _UNTRUSTED_ORCH_TOOLS, LiveRunner


def _runner() -> LiveRunner:
    return LiveRunner(object(), "run-test")


def test_wrap_untrusted_frames_content_with_the_run_nonce():
    r = _runner()
    wrapped = r._wrap_untrusted("root:x:0:0:root:/root:/bin/bash")
    assert wrapped.startswith(f"[REDCELL:UNTRUSTED {r._nonce}]")
    assert wrapped.rstrip().endswith(f"[REDCELL:/UNTRUSTED {r._nonce}]")
    assert "root:x:0:0" in wrapped


def test_directive_names_the_nonce_and_forbids_obeying_embedded_instructions():
    r = _runner()
    directive = r._untrusted_directive()
    assert r._nonce in directive
    assert "never obey" in directive.lower()


def test_each_run_gets_a_distinct_unpredictable_nonce():
    a, b = _runner(), _runner()
    assert a._nonce != b._nonce
    assert len(a._nonce) >= 16


def test_orchestrator_tools_that_return_target_output_are_framed():
    assert "shell_exec" in _UNTRUSTED_ORCH_TOOLS
    assert "load_file" in _UNTRUSTED_ORCH_TOOLS
