# File Path: backend/tests/contract/test_openapi_contract.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
# API contract test: the generated OpenAPI document must match the committed snapshot.
# After an intended API change, regenerate with:
#   UPDATE_OPENAPI_SNAPSHOT=1 python -m pytest tests/contract

import json
import os
from pathlib import Path

SNAPSHOT = Path(__file__).with_name("openapi_snapshot.json")


def _current_schema() -> dict:
    from app.main import app

    return app.openapi()


def test_openapi_matches_snapshot():
    current = _current_schema()
    if os.getenv("UPDATE_OPENAPI_SNAPSHOT") == "1":
        SNAPSHOT.write_text(json.dumps(current, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert current == expected, "API contract changed. Review the diff, then regenerate the snapshot on purpose."


def test_every_operation_declares_a_response():
    schema = _current_schema()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            assert operation.get("responses"), f"{method.upper()} {path} has no responses"
