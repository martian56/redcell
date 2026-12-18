"""Report findings carry a grounded, validated CWE citation (issue #306)."""

from redcell_core.engine.reporting.generate import _finding_citation


def test_valid_catalog_cwe_is_grounded_with_a_name():
    c = _finding_citation("CWE-89")
    assert c["cwe"] == "CWE-89"
    assert c["cweValidated"] is True
    assert c["cweName"]  # the weakness name from the catalog


def test_bare_number_is_normalized():
    c = _finding_citation("89")
    assert c["cwe"] == "CWE-89"
    assert c["cweValidated"] is True


def test_unknown_cwe_number_is_not_validated():
    c = _finding_citation("CWE-9999999")
    assert c["cweValidated"] is False
    assert c["cweName"] is None


def test_free_text_is_not_a_citation():
    c = _finding_citation("sql injection")
    assert c["cweValidated"] is False
    assert c["cweName"] is None


def test_missing_cwe():
    c = _finding_citation(None)
    assert c == {"cwe": None, "cweName": None, "cweValidated": False}
