"""Application logging. `configure()` is called once at API/worker startup;
`get_logger(name)` returns a child of the `redcell` logger.

Level comes from REDCELL_LOG_LEVEL (default INFO). Set REDCELL_LOG_FORMAT=json
for structured, machine-parseable one-line-per-event logs; the default is the
human-readable text format used in local development. Pass fields through
`logger.info("msg", extra={"run_id": rid})` and they appear as structured keys."""

from __future__ import annotations

import json
import logging
import os
import sys

_configured = False

# Standard LogRecord attributes; anything else on a record (passed via `extra=`)
# is emitted as its own structured field.
_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure(level: str | None = None, fmt: str | None = None) -> None:
    global _configured
    if _configured:
        return
    level = (level or os.getenv("REDCELL_LOG_LEVEL") or "INFO").upper()
    fmt = (fmt or os.getenv("REDCELL_LOG_FORMAT") or "text").lower()
    logger = logging.getLogger("redcell")
    logger.setLevel(level)
    handler = logging.StreamHandler(sys.stderr)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger("redcell." + name)
