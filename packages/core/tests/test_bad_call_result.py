import pytest
from redcell_core.engine.run.support import bad_call_result
from sqlalchemy.exc import DBAPIError


def database_error(sqlstate: str) -> DBAPIError:
    orig = Exception("<class 'x'>: value too long")
    orig.sqlstate = sqlstate
    return DBAPIError("s", {}, orig)


def test_a_bad_value_goes_back_to_the_agent():
    assert bad_call_result("nmap_scan", ValueError("bad")) == {
        "error": "nmap_scan failed: ValueError: bad. Check the arguments and try again."}


def test_a_long_detail_is_cut():
    detail = f"ValueError: {'x' * 999}"[:300]
    assert bad_call_result("t", ValueError("x" * 999)) == {
        "error": f"t failed: {detail}. Check the arguments and try again."}


def test_a_value_the_database_refuses_goes_back_to_the_agent():
    assert bad_call_result("t", database_error("22001")) == {
        "error": "t failed: value too long. Check the arguments and try again."}


@pytest.mark.parametrize("exc", [RuntimeError("x"), database_error("08006")], ids=["runtime", "connection-lost"])
def test_other_errors_are_real_failures(exc):
    assert bad_call_result("nmap_scan", exc) is None
