"""All docker-compose*.yml files reject duplicate mapping keys at any depth."""

import io
from collections.abc import Hashable
from pathlib import Path
from typing import Any

import pytest
import yaml
from yaml.constructor import ConstructorError

_ROOT = Path(__file__).resolve().parents[3]
_COMPOSE_FILES = sorted(_ROOT.glob("docker-compose*.yml"))
_MERGE_TAG = "tag:yaml.org,2002:merge"
_VALUE_TAG = "tag:yaml.org,2002:value"
_STR_TAG = "tag:yaml.org,2002:str"


class _NamedStringIO(io.StringIO):
    def __init__(self, content: str, name: str) -> None:
        super().__init__(content)
        self.name = name


class _UniqueKeySafeLoader(yaml.SafeLoader):
    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self._checked_nodes: set[yaml.MappingNode] = set()

    def _reject_duplicate_keys(self, node: yaml.MappingNode, deep: bool) -> None:
        if node in self._checked_nodes:
            return
        self._checked_nodes.add(node)
        seen: dict[tuple[bool, type, Any], int] = {}
        for key_node, value_node in node.value:
            is_merge = key_node.tag == _MERGE_TAG
            if is_merge:
                token: tuple[bool, type, Any] = (True, str, "<<")
                label: Any = "<<"
            else:
                if key_node.tag == _VALUE_TAG:
                    key_node.tag = _STR_TAG
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, Hashable):
                    continue
                token = (False, type(key), key)
                label = key
            line = key_node.start_mark.line + 1
            if token in seen:
                raise ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"duplicate key {label!r} (first defined on line {seen[token]})",
                    key_node.start_mark,
                )
            seen[token] = line
            if is_merge:
                self._check_merge_target(value_node, deep)

    def _check_merge_target(self, value_node: yaml.Node, deep: bool) -> None:
        if isinstance(value_node, yaml.MappingNode):
            self._reject_duplicate_keys(value_node, deep)
        elif isinstance(value_node, yaml.SequenceNode):
            for subnode in value_node.value:
                if isinstance(subnode, yaml.MappingNode):
                    self._reject_duplicate_keys(subnode, deep)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        if isinstance(node, yaml.MappingNode):
            self._reject_duplicate_keys(node, deep)
        return super().construct_mapping(node, deep=deep)


def load_yaml_strict(text: str, name: str = "<string>") -> Any:
    return yaml.load(_NamedStringIO(text, name), Loader=_UniqueKeySafeLoader)


def load_compose_yaml(path: Path) -> Any:
    return load_yaml_strict(path.read_text(encoding="utf-8"), name=path.name)


def test_compose_file_list_includes_main_compose_file() -> None:
    assert _ROOT / "docker-compose.yml" in _COMPOSE_FILES


@pytest.mark.parametrize("path", _COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_files_have_no_duplicate_keys(path: Path) -> None:
    assert isinstance(load_compose_yaml(path), dict)


def test_rejects_duplicate_top_level_key() -> None:
    content = (
        "services:\n"
        "  api:\n"
        "    image: app\n"
        "services:\n"
        "  worker:\n"
        "    image: worker\n"
    )
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content, name="sample.yml")
    message = str(exc_info.value)
    assert "'services'" in message
    assert "line 1" in message
    assert "line 4" in message


def test_rejects_duplicate_nested_mapping_key() -> None:
    content = (
        "services:\n"
        "  init-secrets:\n"
        "    environment:\n"
        "      POSTGRES_PASSWORD: ''\n"
        "    command: ['true']\n"
        "    environment:\n"
        "      REDCELL_ADMIN_PASSWORD: ''\n"
    )
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content, name="sample.yml")
    message = str(exc_info.value)
    assert "'environment'" in message
    assert "line 3" in message
    assert "line 6" in message


def test_rejects_duplicate_key_in_sequence_item_mapping() -> None:
    content = (
        "services:\n"
        "  api:\n"
        "    configs:\n"
        "      - source: cfg\n"
        "        target: /a\n"
        "        target: /b\n"
    )
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content, name="sample.yml")
    message = str(exc_info.value)
    assert "'target'" in message
    assert "line 5" in message
    assert "line 6" in message


def test_rejects_duplicate_quoted_and_unquoted_key() -> None:
    content = "name: redcell\n\"name\": other\n"
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content)
    message = str(exc_info.value)
    assert "'name'" in message
    assert "line 1" in message
    assert "line 2" in message


def test_rejects_duplicate_merge_key() -> None:
    content = (
        "x-a: &a\n"
        "  image: app\n"
        "x-b: &b\n"
        "  restart: 'no'\n"
        "services:\n"
        "  api:\n"
        "    <<: *a\n"
        "    <<: *b\n"
    )
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content)
    message = str(exc_info.value)
    assert "'<<'" in message
    assert "line 7" in message
    assert "line 8" in message


def test_rejects_duplicate_key_inside_inline_merge_mapping() -> None:
    content = (
        "services:\n"
        "  api:\n"
        "    <<: {image: a, image: b}\n"
        "    image: c\n"
    )
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content)
    message = str(exc_info.value)
    assert "'image'" in message
    assert "line 3" in message


def test_accepts_valid_compose_yaml_with_merge_keys_and_overrides() -> None:
    content = (
        "x-base: &base\n"
        "  image: app\n"
        "  environment:\n"
        "    A: '1'\n"
        "x-mid: &mid\n"
        "  <<: *base\n"
        "  image: mid\n"
        "x-extra: &extra\n"
        "  image: extra\n"
        "  restart: 'no'\n"
        "services:\n"
        "  api:\n"
        "    <<: *mid\n"
        "    command: ['run']\n"
        "  worker:\n"
        "    <<: [*mid, *extra]\n"
        "    image: worker\n"
    )
    parsed = load_yaml_strict(content)
    assert parsed["services"]["api"]["image"] == "mid"
    assert parsed["services"]["api"]["environment"] == {"A": "1"}
    assert parsed["services"]["worker"]["image"] == "worker"
    assert parsed["services"]["worker"]["restart"] == "no"


def test_compose_value_tag_duplicate_is_rejected() -> None:
    content = "=: first\n\"=\": second\n"
    with pytest.raises(ConstructorError) as exc_info:
        load_yaml_strict(content)
    message = str(exc_info.value)
    assert "'='" in message
    assert "line 1" in message
    assert "line 2" in message
