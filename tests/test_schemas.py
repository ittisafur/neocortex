"""Shared Pydantic bases, Annotated types, and JSON-column loading."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, get_type_hints

from pydantic import TypeAdapter, ValidationError

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from neocortex.schemas import (  # noqa: E402
    CoercedInt,
    DictList,
    E164Phone,
    StrictInput,
    TolerantModel,
    TrimmedStr,
    load_json_column,
)
from neocortex.voice.phone import to_e164  # noqa: E402


class _HttpName(StrictInput):
    name: TrimmedStr
    extra_ok: str = ""


class _Lead(TolerantModel):
    title: str = ""
    rows: DictList = []


class _PhoneBody(StrictInput):
    phone: E164Phone


class _CountBody(StrictInput):
    n: CoercedInt


_LEAD_ADAPTER: TypeAdapter[_Lead] = TypeAdapter(_Lead)
_DICT_ADAPTER: TypeAdapter[dict[str, Any]] = TypeAdapter(dict[str, Any])


def test_strict_input_ignores_unknown_and_rejects_wrong_types():
    parsed = _HttpName.model_validate({"name": "  Ada  ", "ignored": 1})
    assert parsed.name == "Ada"
    try:
        _HttpName.model_validate({"name": 12})
    except ValidationError:
        pass
    else:
        raise AssertionError("strict HTTP input must reject a non-string name")


def test_tolerant_model_ignores_extra_and_drops_bad_list_items():
    parsed = _Lead.model_validate(
        {"title": "x", "rows": [{"a": 1}, "nope", 3, {"b": 2}], "extra": True}
    )
    assert parsed.title == "x"
    assert parsed.rows == [{"a": 1}, {"b": 2}]
    empty = _Lead.model_validate({"rows": "not-a-list"})
    assert empty.rows == []


def test_e164_phone_matches_today_errors_and_normalizes():
    ok = _PhoneBody.model_validate({"phone": "+1 (555) 123-4567"})
    assert ok.phone == to_e164("+1 (555) 123-4567")["phone"]
    for raw, message in (
        ("", "Phone is required"),
        ("5551234567", "Phone must include a country code, e.g. +15551234567"),
        ("+123", "Phone must be E.164, e.g. +15551234567"),
    ):
        try:
            _PhoneBody.model_validate({"phone": raw})
        except ValidationError as exc:
            err = exc.errors()[0]
            assert message in str(err.get("msg", "")) or message in str(
                (err.get("ctx") or {}).get("error", "")
            )
        else:
            raise AssertionError(f"expected rejection for {raw!r}")


def test_coerced_int_matches_int_of_query_strings():
    assert _CountBody.model_validate({"n": "12"}).n == 12
    assert _CountBody.model_validate({"n": 7}).n == 7
    try:
        _CountBody.model_validate({"n": "nope"})
    except ValidationError:
        pass
    else:
        raise AssertionError("non-integer text must fail CoercedInt")


def test_load_json_column_never_raises():
    loaded = load_json_column(_Lead, '{"title":"Acme","rows":[{"id":1},"x"]}', None)
    assert isinstance(loaded, _Lead)
    assert loaded.title == "Acme"
    assert loaded.rows == [{"id": 1}]

    via_adapter = load_json_column(_DICT_ADAPTER, '{"k": 1}', {})
    assert via_adapter == {"k": 1}

    assert load_json_column(_Lead, "", {"fallback": True}) == {"fallback": True}
    assert load_json_column(_Lead, None, []) == []
    assert load_json_column(_Lead, "{bad", "default") == "default"
    assert load_json_column(_Lead, "[1,2]", "default") == "default"
    assert load_json_column(_LEAD_ADAPTER, '{"title":"Z"}', None).title == "Z"
    assert load_json_column(object(), "[]", "safe") == "safe"


def test_models_built_at_import_and_annotations_resolve():
    assert StrictInput.model_fields is not None
    assert TolerantModel.model_config.get("extra") == "ignore"
    hints = get_type_hints(_HttpName)
    assert "name" in hints
    get_type_hints(_Lead)
    get_type_hints(_PhoneBody)
    StrictInput.model_rebuild()
    TolerantModel.model_rebuild()
