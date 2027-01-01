"""Words picked from a text for keyword knowledge search (issue #1134). No database."""

from redcell_core.repositories.memory import MAX_TERMS, knowledge_terms


def test_terms_are_lowercased_and_punctuation_is_trimmed():
    assert knowledge_terms("Use the nmap scan on Apache 2.4.49, then CVE-2021-41773.") == [
        "nmap", "scan", "apache", "2.4.49", "cve-2021-41773",
    ]


def test_terms_are_deduped_case_insensitively():
    assert knowledge_terms("nginx NGINX nginx.") == ["nginx"]


def test_no_terms_from_empty_or_stop_words_only():
    assert knowledge_terms("") == []
    assert knowledge_terms("a an to") == []


def test_terms_are_capped_at_max_terms():
    terms = knowledge_terms(" ".join(f"word{i}" for i in range(100)))
    assert len(terms) == MAX_TERMS
    assert terms[0] == "word0" and terms[-1] == f"word{MAX_TERMS - 1}"
