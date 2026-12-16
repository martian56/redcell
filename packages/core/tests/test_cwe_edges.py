"""Edge cases for CWE normalization beyond the main contract (issue #304).

Citations arrive from LLM tool calls and scanner output, so they are not
guaranteed to be strings (a model can emit the bare number 89). This module
pins the coercion behavior and the catalog's independence from the CWD.
"""

import os
from collections.abc import Iterator

import pytest
from redcell_core.cwe import load_catalog, normalize_cwe_id, validate_cwe


class TestNonStringCitations:
    def test_bare_int_citation_is_coerced(self):
        verdict = validate_cwe(89)
        assert verdict.valid is True
        assert verdict.normalized == "CWE-89"

    def test_bare_int_normalize_returns_canonical_form(self):
        assert normalize_cwe_id(89) == "CWE-89"

    def test_uncoercable_object_is_invalid_not_crash(self):
        class Uncoercable:
            def __str__(self) -> str:
                raise ValueError("no representation")

        verdict = validate_cwe(Uncoercable())
        assert verdict.valid is False
        assert verdict.normalized is None


class TestCatalogIsCwdIndependent:
    @pytest.fixture(autouse=True)
    def _restore_cwd(self) -> Iterator[None]:
        original = os.getcwd()
        yield
        os.chdir(original)

    def test_loads_from_foreign_working_directory(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        catalog = load_catalog()
        assert len(catalog) > 900
        assert validate_cwe("CWE-89").valid is True

    def test_loads_from_filesystem_root(self, monkeypatch):
        monkeypatch.chdir("/")
        assert validate_cwe("CWE-1004").valid is True


class TestPolicyEdgeCases:
    @pytest.mark.parametrize(
        ("raw", "expected_valid"),
        [
            ("CWE-CWE-89", True),  # nuclei-style repeated prefix
            ("89", True),  # bare number
            ("  CWE-89  ", True),  # surrounding whitespace
            ("CWE-abc", False),  # unparseable
            ("CWE-0", False),  # parses but absent from catalog
            ("CWE-1187", False),  # deprecated
            ("CWE-103", True),  # Draft weaknesses are valid
            ("CWE-1004", True),  # Incomplete weaknesses are valid
        ],
    )
    def test_reviewer_edge_case_matrix(self, raw, expected_valid):
        assert validate_cwe(raw).valid is expected_valid

    def test_whitespace_only_is_absent_not_invalid(self):
        assert validate_cwe("   ").valid is None

    def test_deprecated_entry_reports_its_status(self):
        verdict = validate_cwe("CWE-1187")
        assert verdict.status == "Deprecated"
