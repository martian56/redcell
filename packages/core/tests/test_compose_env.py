from pathlib import Path

import pytest
import yaml
from redcell_core.config import Settings

_COMPOSE = Path(__file__).resolve().parents[3] / "docker-compose.yml"


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize("kind", ["image", "file", "audio", "video"])
def test_compose_passes_attachment_limits(service, kind):
    env = yaml.safe_load(_COMPOSE.read_text())["services"][service]["environment"]
    field = f"attachment_{kind}_max_mb"
    name = f"REDCELL_{field.upper()}"
    default = Settings.model_fields[field].default
    assert env.get(name) == f"${{{name}:-{default}}}"
