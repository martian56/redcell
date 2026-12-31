"""The planner fallback fills draft fields from the operator's text."""

import pytest
from redcell_core.engine.planning.heuristics import enrich_proposal, provisional_name
from redcell_core.schemas import SessionProposal


def test_fills_from_bare_domain_when_model_returns_nothing():
    p = enrich_proposal(None, "do a full pentest on Ufazien, its domain is ufazien.com")
    assert p is not None
    assert p.kind == "network"
    assert p.scope == ["ufazien.com"]
    assert p.targets == ["https://ufazien.com"]
    assert p.name == "Ufazien assessment"


def test_fills_gaps_but_keeps_model_values():
    model = SessionProposal(name="Custom name", scope=["keep.example.com"], brief="focus on auth")
    p = enrich_proposal(model, "target is app.acme.com")
    assert p.name == "Custom name"          # not overwritten
    assert p.scope == ["keep.example.com"]  # not overwritten
    assert p.brief == "focus on auth"       # preserved
    assert p.targets == ["https://app.acme.com"]  # gap filled


def test_git_url_is_a_code_review():
    p = enrich_proposal(None, "review the code at https://github.com/org/repo")
    assert p is not None
    assert p.kind == "code"
    assert p.source == "https://github.com/org/repo"
    assert p.scope == [] and p.targets == []


def test_scp_style_git_address_is_a_code_review():
    p = enrich_proposal(None, "review git@github.com:org/repo.git.")
    assert p is not None
    assert p.kind == "code"


@pytest.mark.parametrize("before,source,after", [
    ("", "https://git.acme.io/team/repo.git", ""),
    ("", "https://git.acme.io/team/repo.git", "/"),
    ("", "https://git.acme.io/team/repo.git", "?ref=main"),
    ("", "https://git.acme.io/team/repo.git", "#main"),
    ("", "ssh://" + "git" + "@git.acme.io:2222/team/repo.git", ""),
    ("[", "https://git.acme.io/repo.git", "]"),
])
def test_clone_addresses_are_a_code_review(before, source, after):
    p = enrich_proposal(None, f"review {before}{source}{after}, please")
    assert p is not None
    assert p.kind == "code"
    assert p.source == source


@pytest.mark.parametrize("url", ["https://acme.github.io/app", "https://acme.gitbook.io/docs", "https://acme.io/.git/config",
                                 "https://www.git.acme.io/login"])
def test_git_inside_a_host_name_is_not_a_repository(url):
    p = enrich_proposal(None, f"scan {url}")
    assert p is not None
    assert p.kind == "network"
    assert p.targets == [url]
    assert p.source is None


def test_cidr_goes_to_scope():
    p = enrich_proposal(None, "assess the 10.0.0.0/24 range")
    assert p is not None
    assert "10.0.0.0/24" in p.scope


def test_no_target_no_proposal():
    assert enrich_proposal(None, "hi, can you help me plan something later?") is None


def test_general_kind_is_preserved_and_filled():
    model = SessionProposal(name="Footprint", kind="general", brief="map public footprint")
    p = enrich_proposal(model, "subject is Globex, globex.com")
    assert p.kind == "general"
    assert "globex.com" in p.scope
    assert p.targets == ["https://globex.com"]


def test_general_task_without_host_still_drafts():
    model = SessionProposal(name="Threat model", kind="general", brief="threat model our product")
    p = enrich_proposal(model, "help me threat model our product")
    assert p is not None
    assert p.kind == "general"


def test_osint_kind_is_preserved_and_filled():
    model = SessionProposal(name="Footprint Globex", kind="osint", brief="public footprint")
    p = enrich_proposal(model, "profile Globex, their domain is globex.com")
    assert p.kind == "osint"
    assert "globex.com" in p.scope


def test_osint_person_without_host_still_drafts():
    model = SessionProposal(name="Profile", kind="osint", brief="profile a person")
    p = enrich_proposal(model, "profile the username jdoe across platforms")
    assert p is not None
    assert p.kind == "osint"


def test_mobile_kind_is_preserved():
    model = SessionProposal(name="App review", kind="mobile", brief="static review of the apk")
    p = enrich_proposal(model, "pentest my android app, I'll upload the APK")
    assert p is not None
    assert p.kind == "mobile"


def test_provisional_name_follows_the_target_or_the_first_words():
    assert provisional_name("pentest https://shop.acme.io please") == "Acme assessment"
    assert provisional_name("Test https://shop.example.co.uk/login") == "Example assessment"
    assert provisional_name("pentest example.com.au") == "Example assessment"
    assert provisional_name("pentest www.net.de") == "Net assessment"
    assert provisional_name("HTB box at 10.10.11.5") == "10.10.11.5 assessment"
    assert provisional_name("look into the phishing campaign against our finance team now") == (
        "Look into the phishing campaign against...")
    assert provisional_name("") == "New session"
    assert provisional_name("Scan 192.168.1.0/24") == "192.168.1.0/24 assessment"
    assert provisional_name("sweep 10.0.0.0/8 today") == "10.0.0.0/8 assessment"


def test_a_bare_ip_becomes_the_target():
    p = enrich_proposal(None, "solve the CTF machine at 10.10.11.5")
    assert p.targets == ["10.10.11.5"] and p.scope == ["10.10.11.5"] and p.kind == "network"
