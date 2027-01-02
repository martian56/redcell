from pathlib import Path

import pytest
from redcell_core.config import Settings
from test_compose_keys import load_compose_yaml

_COMPOSE = Path(__file__).resolve().parents[3] / "docker-compose.yml"


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize("kind", ["image", "file", "audio", "video"])
def test_compose_passes_attachment_limits(service, kind):
    env = load_compose_yaml(_COMPOSE)["services"][service]["environment"]
    field = f"attachment_{kind}_max_mb"
    name = f"REDCELL_{field.upper()}"
    default = Settings.model_fields[field].default
    assert env.get(name) == f"${{{name}:-{default}}}"
