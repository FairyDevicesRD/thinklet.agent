"""protocol/ のスキーマと golden JSON(examples/)の整合性を確認する。"""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from thinklet_agent_server.main import PROTOCOL_REVISION

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol"


def _load_schemas() -> dict[str, Draft202012Validator]:
    out: dict[str, Draft202012Validator] = {}
    for path in sorted((PROTOCOL / "schemas").glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        out[schema["properties"]["type"]["const"]] = Draft202012Validator(schema)
    return out


SCHEMAS = _load_schemas()


def _examples(kind: str) -> list[Path]:
    return sorted((PROTOCOL / "examples" / kind).glob("*.json"))


def test_revision_matches_code():
    assert (PROTOCOL / "PROTOCOL_REVISION").read_text(encoding="utf-8").strip() == PROTOCOL_REVISION


def test_every_schema_has_a_valid_example():
    types_with_examples = {
        json.loads(p.read_text(encoding="utf-8"))["type"] for p in _examples("valid")
    }
    assert set(SCHEMAS) == types_with_examples


@pytest.mark.parametrize("path", _examples("valid"), ids=lambda p: p.name)
def test_valid_examples_pass(path: Path):
    msg = json.loads(path.read_text(encoding="utf-8"))
    errors = list(SCHEMAS[msg["type"]].iter_errors(msg))
    assert not errors, [e.message for e in errors]


@pytest.mark.parametrize("path", _examples("invalid"), ids=lambda p: p.name)
def test_invalid_examples_are_rejected(path: Path):
    msg = json.loads(path.read_text(encoding="utf-8"))
    assert list(SCHEMAS[msg["type"]].iter_errors(msg)), f"{path.name} はスキーマを通ってしまった"
