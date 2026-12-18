import json
import logging

from redcell_core.logs import JsonFormatter, configure, get_logger


def test_json_formatter_emits_structured_fields():
    rec = logging.makeLogRecord({
        "name": "redcell.engine", "levelname": "INFO", "msg": "scanned host", "run_id": "run-1",
    })
    out = json.loads(JsonFormatter().format(rec))
    assert out["level"] == "INFO"
    assert out["logger"] == "redcell.engine"
    assert out["msg"] == "scanned host"
    assert out["run_id"] == "run-1"
    assert "ts" in out


def test_json_formatter_is_one_line():
    rec = logging.makeLogRecord({"name": "redcell", "levelname": "ERROR", "msg": "boom\nmore"})
    assert "\n" not in JsonFormatter().format(rec)


def test_get_logger_is_redcell_child():
    assert get_logger("engine.test").name == "redcell.engine.test"


def test_configure_is_idempotent():
    configure()
    n = len(logging.getLogger("redcell").handlers)
    configure()
    assert len(logging.getLogger("redcell").handlers) == n
