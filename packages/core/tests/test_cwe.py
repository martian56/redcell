"""Tests for CWE citation validation (redcell issue #304).

A finding's CWE id is free text produced by a model or a scanner, so it can cite
a weakness that does not exist, cite a deprecated weakness, or be written in a
loose form ("cwe-89", "CWE-CWE-89", "89"). These tests pin the agreed policy:

- Citations are normalized to the canonical "CWE-<n>" form.
- A citation is valid only when it parses AND exists in the catalog AND is not
  deprecated. Draft and Incomplete weaknesses are real and remain valid.
- A finding with no CWE citation at all is not an error (verdict: absent).
- A finding with an invalid citation is never dropped; the raw text is kept so
  the report can surface it.
"""

from redcell_core.cwe import CweVerdict, normalize_cwe_id, validate_cwe


class TestNormalize:
    def test_none_and_blank_are_absent(self):
        assert normalize_cwe_id(None) is None
        assert normalize_cwe_id("") is None
        assert normalize_cwe_id("   ") is None

    def test_canonical_form_is_unchanged(self):
        assert normalize_cwe_id("CWE-89") == "CWE-89"

    def test_case_is_normalized(self):
        assert normalize_cwe_id("cwe-89") == "CWE-89"
        assert normalize_cwe_id("Cwe-89") == "CWE-89"

    def test_surrounding_whitespace_is_stripped(self):
        assert normalize_cwe_id("  CWE-89  ") == "CWE-89"

    def test_trailing_weakness_name_is_ignored(self):
        assert normalize_cwe_id("CWE-942: Permissive Cross-domain Policy") == "CWE-942"
        assert normalize_cwe_id("CWE-79 (Cross-site Scripting)") == "CWE-79"
        assert normalize_cwe_id("cwe-89 SQL Injection") == "CWE-89"
        assert normalize_cwe_id("CWE-79 - Stored XSS") == "CWE-79"
        assert normalize_cwe_id("CWE-89.5") is None
        assert normalize_cwe_id("CWE-89abc") is None

    def test_named_citation_validates_like_the_plain_id(self):
        named = validate_cwe("CWE-434: Unrestricted Upload of File with Dangerous Type")
        plain = validate_cwe("CWE-434")
        assert named.valid is True
        assert (named.normalized, named.name) == (plain.normalized, plain.name)

    def test_repeated_prefix_is_collapsed(self):
        # The nuclei scanner emits "CWE-CWE-89" for some templates.
        assert normalize_cwe_id("CWE-CWE-89") == "CWE-89"

    def test_bare_number_is_accepted(self):
        assert normalize_cwe_id("89") == "CWE-89"

    def test_non_numeric_is_not_parseable(self):
        assert normalize_cwe_id("CWE-abc") is None
        assert normalize_cwe_id("CWE-") is None
        assert normalize_cwe_id("89.5") is None
        assert normalize_cwe_id("CWE-89; CWE-79") is None


class TestValidate:
    def test_known_stable_weakness_is_valid(self):
        verdict = validate_cwe("CWE-89")
        assert isinstance(verdict, CweVerdict)
        assert verdict.valid is True
        assert verdict.normalized == "CWE-89"
        assert verdict.name
        assert verdict.status == "Stable"

    def test_draft_and_incomplete_weaknesses_are_valid(self):
        assert validate_cwe("CWE-103").valid is True  # Draft
        assert validate_cwe("CWE-1004").valid is True  # Incomplete

    def test_unknown_id_is_invalid(self):
        verdict = validate_cwe("CWE-9999")
        assert verdict.valid is False
        assert verdict.normalized == "CWE-9999"

    def test_deprecated_weakness_is_invalid(self):
        verdict = validate_cwe("CWE-1187")
        assert verdict.valid is False
        assert verdict.normalized == "CWE-1187"

    def test_unparseable_text_is_invalid(self):
        verdict = validate_cwe("CWE-abc")
        assert verdict.valid is False
        assert verdict.normalized is None

    def test_missing_citation_is_absent_not_invalid(self):
        verdict = validate_cwe(None)
        assert verdict.valid is None
        assert verdict.reason


class TestCatalog:
    def test_catalog_contains_known_ids(self):
        assert validate_cwe("CWE-79").valid is True

    def test_every_catalog_entry_has_id_name_and_status(self):
        from redcell_core.cwe import load_catalog

        catalog = load_catalog()
        assert len(catalog) > 900
        for cid, entry in catalog.items():
            assert cid.startswith("CWE-")
            assert entry["name"]
            assert entry["status"] in {"Draft", "Incomplete", "Deprecated", "Stable"}
