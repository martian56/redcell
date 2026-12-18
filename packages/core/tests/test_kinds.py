from redcell_core.engine.kinds import KINDS, OrchestratorContext, get_kind


def test_registry_has_core_kinds():
    assert set(KINDS) >= {"general", "network", "osint", "code"}


def test_osint_is_passive():
    o = get_kind("osint")
    assert o.uses_browser and o.seeds_hosts and not o.exploits and not o.mounts_source
    p = o.orchestrator_system(OrchestratorContext(goal="Profile", scope=["acme.com"], targets=[]))
    assert "OSINT engagement" in p
    assert "passive" in p.lower()


def test_get_kind_falls_back_to_general():
    assert get_kind(None).id == "general"
    assert get_kind("").id == "general"
    assert get_kind("does-not-exist").id == "general"
    assert get_kind("CODE").id == "code"


def test_mobile_is_a_static_kind_on_the_mobile_image():
    m = get_kind("mobile")
    assert m.id == "mobile" and m.available is True
    assert not m.uses_browser and not m.seeds_hosts and not m.exploits and not m.mounts_source
    assert m.image_setting == "mobile_docker_image"
    p = m.orchestrator_system(OrchestratorContext(goal="Review app", scope=[], targets=[],
                                                   files=["app.apk"]))
    assert "mobile application security review" in p
    assert "/root/assessment/: app.apk" in p


def test_default_kind_uses_the_kali_image_setting():
    assert get_kind("network").image_setting == "docker_image"
    assert get_kind("general").image_setting == "docker_image"


def test_general_is_full_capability():
    g = get_kind("general")
    assert g.uses_browser and g.seeds_hosts and g.exploits and not g.mounts_source
    assert "authorized security engagement" in g.orchestrator_system(
        OrchestratorContext(goal="G", scope=[], targets=[]))


def test_network_and_code_flags():
    net = get_kind("network")
    assert net.uses_browser and net.seeds_hosts and net.exploits and not net.mounts_source
    code = get_kind("code")
    assert code.mounts_source and not code.uses_browser and not code.seeds_hosts and not code.exploits


def test_offensive_prompts_carry_tradecraft():
    ctx = OrchestratorContext(goal="G", scope=["*.x"], targets=["x"])
    for kind in ("network", "general"):
        p = get_kind(kind).orchestrator_system(ctx)
        assert "not a scan pipeline" in p
        assert "probe by hand" in p
        assert "CHAIN" in p
    ex = get_kind("network").executor_system("web-exploit", "test auth")
    assert "test by hand" in ex


def test_prompts_reflect_kind():
    net = get_kind("network").orchestrator_system(
        OrchestratorContext(goal="G", scope=["*.x"], targets=["x"]))
    assert "authorized red-team engagement" in net
    code = get_kind("code").orchestrator_system(
        OrchestratorContext(goal="Review", scope=[], targets=[], source="/src"))
    assert "source-code security review" in code


def test_shared_sections_are_reused_across_kinds():
    from redcell_core.engine.kinds import SECTIONS

    used = {}
    for kind in KINDS.values():
        for audience, names in (("orchestrator", kind.orchestrator_sections),
                                ("executor", kind.executor_sections)):
            for name in names:
                if (audience, name) in SECTIONS:
                    used.setdefault((audience, name), set()).add(kind.id)
    assert set(used) == set(SECTIONS)
    assert used[("orchestrator", "operator_comms")] == set(KINDS)
    assert used[("orchestrator", "task_plan")] == set(KINDS)
    assert used[("orchestrator", "plain_text")] == set(KINDS)


def test_no_em_dash_in_any_prompt():
    ctx = OrchestratorContext(goal="G", scope=["s"], targets=["t"], brief="b", instruction="i",
                              files=["f"], source="/src")
    for kind in KINDS.values():
        for mode in ("full", "no_exploit", "read_only"):
            assert "\u2014" not in kind.orchestrator_system(OrchestratorContext(**{**ctx.__dict__, "mode": mode}))
        assert "\u2014" not in kind.executor_system("n", "o")


def test_kind_rejects_unknown_or_shadowed_sections():
    import pytest
    from redcell_core.engine.kinds import Kind
    from redcell_core.engine.kinds.sections import orchestrator

    with pytest.raises(KeyError):
        Kind(id="bad", label="Bad", orchestrator_sections=("no_such_section",), executor_sections=())
    with pytest.raises(ValueError):
        Kind(id="bad", label="Bad", orchestrator_sections=("plain_text",), executor_sections=(),
             sections=(orchestrator("plain_text", "x"),))


def test_new_kind_from_existing_sections_assembles(monkeypatch):
    from redcell_core.engine.kinds import Kind
    from redcell_core.engine.kinds.base import PLAIN_TEXT
    from redcell_core.engine.kinds.sections import executor, orchestrator

    scratch = Kind(
        id="scratch",
        label="Scratch",
        orchestrator_sections=("scratch_role", "objective", "scope_targets", "run_brief", "header_end",
                               "operator_comms", "task_plan", "finish_objective", "plain_text"),
        executor_sections=("scratch_role", "manual_testing", "report"),
        sections=(
            orchestrator("scratch_role", "You lead a scratch engagement.\n\n"),
            executor("scratch_role", lambda ctx: f"You are '{ctx.name}'. Objective: {ctx.objective}\n"),
        ),
        default_skills=("Web application reconnaissance",),
        exploits=False,
    )
    monkeypatch.setitem(KINDS, "scratch", scratch)
    kind = get_kind("scratch")
    assert kind is scratch
    prompt = kind.orchestrator_system(OrchestratorContext(goal="Map it", scope=["a.test"], targets=[],
                                                          brief="be quick"))
    assert prompt.startswith("You lead a scratch engagement.\n\nObjective: Map it\nScope: a.test\n")
    assert "Engagement brief: be quick" in prompt
    assert "update_plan" in prompt
    assert prompt.endswith(PLAIN_TEXT)
    ex = kind.executor_system("probe", "check login")
    assert ex.startswith("You are 'probe'. Objective: check login\n")
    assert "test by hand" in ex
    assert ex.endswith("When done, call report with a concise summary and any finding.")
