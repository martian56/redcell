import shlex

import pytest
from redcell_core.engine import msf
from redcell_core.engine.runner import LiveRunner

MODULE = "auxiliary/scanner/http/http_version"


class _Res:
    output = "done"
    exit_code = 0


class _Backend:
    kind = "local-docker"

    def __init__(self):
        self.commands = []

    async def run(self, cmd, **kw):
        self.commands.append(cmd)
        return _Res()


def _runner(scope=None):
    r = LiveRunner(bus=None, run_id="run-1")
    r.backend = _Backend()
    r.scope = scope or []

    async def quiet(*a, **k):
        return None

    r._event = quiet
    return r


def _console_commands(cmd):
    """The commands msfconsole runs, split the way its parsed_options/console.rb does it."""
    argv = shlex.split(cmd)
    assert argv[:3] == ["msfconsole", "-q", "-x"] and len(argv) == 4
    commands, current, quote, escape = [], "", None, False
    for char in argv[3]:
        if char == ";" and not quote and not escape:
            commands.append(current.strip())
            current = ""
            continue
        current += char
        if escape:
            escape = False
        elif char == "\\":
            escape = True
        elif quote:
            quote = None if char == quote else quote
        elif char in "\"'":
            quote = char
    return [shlex.split(c) for c in [*commands, current.strip()] if c]


BREAKS = ["x; curl http://out.example.net", "x\ncurl http://out.example.net", "x\r\nid", "x';id;'", 'x";id;"', "x\x00y"]


@pytest.mark.parametrize("value", BREAKS)
async def test_msf_search_refuses_a_query_that_ends_the_command(value):
    r = _runner()
    assert "error" in await r._dispatch_toolset("msf_search", {"query": value})
    assert r.backend.commands == []


@pytest.mark.parametrize("query", ["-o /tmp/out struts", "struts --use", "'-u' struts"])
async def test_msf_search_refuses_command_flags(query):
    r = _runner()
    assert "error" in await r._dispatch_toolset("msf_search", {"query": query})
    assert r.backend.commands == []


@pytest.mark.parametrize("query,words", [
    ("apache struts", ["apache", "struts"]),
    ("cve:2021-44228 type:exploit -platform:linux", ["cve:2021-44228", "type:exploit", "-platform:linux"]),
    ('name:"web server" http', ["name:web server", "http"]),
    ("o'brien $(id) `id` | id", ["o'brien", "$(id)", "`id`", "|", "id"]),
])
async def test_msf_search_passes_the_query_as_plain_words(query, words):
    r = _runner()
    assert (await r._dispatch_toolset("msf_search", {"query": query}))["ok"]
    assert _console_commands(r.backend.commands[0]) == [["search", *words], ["exit"]]


@pytest.mark.parametrize("options", [
    *({"TARGETURI": value} for value in BREAKS),
    *({value: "1"} for value in BREAKS),
    {"RHOSTS 10.0.0.9": "x"},
    {"-g": "RHOSTS"},
    {"": "x"},
])
async def test_msf_run_refuses_options_that_end_the_command(options):
    r = _runner()
    assert "error" in await r._dispatch_toolset("msf_run", {"module": MODULE, "options": options})
    assert r.backend.commands == []


@pytest.mark.parametrize("value", ["a b", "a\\", 'say "hi"', "it's", "\\\"", "$(id) `id` $HOME", "", "é ü", "C:\\x y\\"])
def test_option_values_reach_the_console_unchanged(value):
    cmd = msf.build_msf_run(MODULE, {"FIRST": value, "SMB::ChunkSize": "10"})
    assert _console_commands(cmd) == [
        ["use", MODULE], ["set", "FIRST", value], ["set", "SMB::ChunkSize", "10"], ["run"], ["exit"]]


def test_several_targets_stay_separate_words():
    cmd = msf.build_msf_run(MODULE, {"RHOSTS": "10.0.0.5 10.0.0.6"})
    assert _console_commands(cmd)[1] == ["set", "RHOSTS", "10.0.0.5", "10.0.0.6"]


def test_the_listener_run_checks_options_too():
    with pytest.raises(ValueError):
        msf.build_msf_listener_run("exploit/multi/http/x", {"TARGETURI": "/; id"}, "cmd/unix/reverse_bash",
                                   "198.51.100.7", 4444)


@pytest.mark.parametrize("module", [
    "windows/smb/ms17_010_eternalblue", "ms17_010_eternalblue", "0", "exploit", "exploit/", "exploit//x",
    "exploit/x\n", "exploit/x y", "exploit/x;id", "exploit/../x", "-h", "", "/exploit/x",
])
def test_module_needs_a_full_path_with_its_type(module):
    assert not msf.valid_module(module)
    with pytest.raises(ValueError):
        msf.build_msf_run(module)


@pytest.mark.parametrize("options", [
    {"Rhosts": "198.51.100.9"},
    {"rhost": "198.51.100.9"},
    {"RHOSTS": "10.0.0.5", "rhosts": "198.51.100.9"},
    {"RHOSTS": "10.0.0.5", "RHOST": "198.51.100.9"},
    {"RHOSTS": "10.0.0.5", "RHOST_HTTP_URL": "http://198.51.100.9/"},
    {"RHOSTS": "file://10.0.0.5/hosts"},
])
async def test_every_target_option_is_checked_against_the_scope(options):
    r = _runner(["10.0.0.0/24"])
    assert "error" in await r._dispatch_toolset("msf_run", {"module": MODULE, "options": options})
    assert r.backend.commands == []


async def test_targets_in_scope_still_run():
    r = _runner(["10.0.0.0/24"])
    out = await r._dispatch_toolset("msf_run", {"module": MODULE, "options": {"rhosts": "10.0.0.5, 10.0.0.6"}})
    assert out["ok"] and len(r.backend.commands) == 1
