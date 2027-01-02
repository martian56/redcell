import re
from types import SimpleNamespace

import pytest
from redcell_core.repositories import findings, ids


def test_new_id_has_16_hex_characters():
    assert re.fullmatch(r"ev-[0-9a-f]{16}", ids.new_id("ev"))


@pytest.mark.parametrize("cited", [
    ["RC-57d2e1ab", "RC-98765432"],
    ["RC-57d2e1ab", "RC-57d2e1ab98765432"],
])
def test_finding_ids_of_both_lengths_are_recognised_in_text(cited):
    rows = [SimpleNamespace(id=fid, title="t", location="/", cwe=None) for fid in cited]
    text = f"Duplicates {cited[0]} and {cited[1]}; fix both."
    assert findings.rollup_of(rows, "Auth and session weaknesses", "/login", text) == cited
