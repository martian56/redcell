from pathlib import Path

import pytest
from redcell_core.config import Settings
from test_compose_keys import load_compose_yaml

_COMPOSE = load_compose_yaml(Path(__file__).resolve().parents[3] / "docker-compose.yml")
_SETTINGS = [
    "worker_max_jobs", "jwt_ttl_hours", "rate_limit_enabled", "llm_num_retries", "llm_timeout_seconds",
    "planning_footprint_calls", "planning_cost_cap_usd",
]


def _default(service: str, name: str) -> str:
    value = _COMPOSE["services"][service]["environment"][name]
    start = f"${{{name}:-"
    assert value.startswith(start) and value.endswith("}")
    return value[len(start):-1]


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize("field", _SETTINGS)
def test_compose_passes_the_setting_and_keeps_its_default(service, field, monkeypatch):
    name = f"REDCELL_{field.upper()}"
    monkeypatch.setenv(name, _default(service, name))
    assert getattr(Settings(_env_file=None), field) == Settings.model_fields[field].default


@pytest.mark.parametrize("service", ["api", "worker"])
def test_compose_passes_the_log_settings(service):
    assert _default(service, "REDCELL_LOG_LEVEL") == "INFO"
    assert _default(service, "REDCELL_LOG_FORMAT") == "text"


@pytest.mark.parametrize("service", ["api", "worker"])
def test_compose_mounts_the_skills_folder_where_the_app_reads_it(service):
    spec = _COMPOSE["services"][service]
    assert spec["environment"]["REDCELL_SKILLS_DIR"] == "${REDCELL_SKILLS_DIR:+/skills}"
    assert "${REDCELL_SKILLS_DIR:-redcell_skills}:/skills:ro" in spec["volumes"]
    assert "redcell_skills" in _COMPOSE["volumes"]
