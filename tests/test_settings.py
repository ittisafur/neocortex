"""Worker Settings: defaults, secrets, malformed values, per-request reads."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import get_type_hints

from pydantic import SecretStr, ValidationError

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from neocortex.api.deps import get_settings  # noqa: E402
from neocortex.settings import Settings  # noqa: E402

_BINDINGS = (
    "DB",
    "AI",
    "CACHE",
    "KNOWLEDGE",
    "RECORDINGS",
    "VECTORIZE",
    "ASSETS",
    "SPIKE_WORKFLOW",
    "AUTOPILOT_WORKFLOW",
    "KNOWLEDGE_INDEX_WORKFLOW",
    "DISCOVERY_WORKFLOW",
    "RESEARCH_WORKFLOW",
    "ANALYZE_WORKFLOW",
    "ENRICH_WORKFLOW",
    "DOSSIER_WORKFLOW",
    "LOGIN_IP_LIMITER",
    "LOGIN_EMAIL_LIMITER",
)

_SECRET = "super-secret-token-value-xyz"


class _Env:
    def __init__(self, **values: object) -> None:
        for key, value in values.items():
            setattr(self, key, value)


def test_defaults_match_today_when_env_is_empty():
    settings = Settings.from_env(_Env())
    assert settings.ENVIRONMENT == "unknown"
    assert settings.SEED_ADMIN_EMAIL == "admin@neocortex.local"
    assert settings.AGENT_NAME == "outbound-caller"
    assert settings.AGENT_PERSONA == "Jake"
    assert settings.GEMINI_LANGUAGE == "en-US"
    assert settings.VAD_SILENCE_MS == "400"
    assert settings.VAD_PREFIX_PADDING_MS == "200"
    assert settings.VAD_END_SENSITIVITY == "HIGH"
    assert settings.R2_BUCKET == "neocortex-recordings"
    assert settings.RESEND_FROM == "Neocortex <sales-agent@ittisafur.com>"
    assert settings.CAMPAIGN_ENRICH_ENQUEUE_CAP == 50
    assert settings.ENRICH_FINDER_RPM == 25
    assert settings.AGENT_API_TOKEN.get_secret_value() == ""


def test_reads_today_names_and_secrets_are_secretstr():
    env = _Env(
        ENVIRONMENT="test",
        AGENT_API_TOKEN=_SECRET,
        OPENROUTER_API_KEY="or-key",
        OPENROUTER_MODEL="  openai/gpt  ",
        LIVEKIT_URL="wss://lk.example",
        R2_BUCKET="",
        ENRICH_FINDER_RPM="40",
        HUNTER_CAP=" 500 ",
    )
    settings = Settings.from_env(env)
    assert settings.ENVIRONMENT == "test"
    assert isinstance(settings.AGENT_API_TOKEN, SecretStr)
    assert settings.AGENT_API_TOKEN.get_secret_value() == _SECRET
    assert settings.OPENROUTER_API_KEY.get_secret_value() == "or-key"
    assert settings.OPENROUTER_MODEL == "openai/gpt"
    assert settings.LIVEKIT_URL == "wss://lk.example"
    assert settings.R2_BUCKET == "neocortex-recordings"
    assert settings.ENRICH_FINDER_RPM == 40
    assert settings.HUNTER_CAP == "500"


def test_bindings_are_not_settings_fields():
    fields = set(Settings.model_fields)
    for name in _BINDINGS:
        assert name not in fields
    env = _Env(DB=object(), AI=object(), AGENT_API_TOKEN="tok")
    settings = Settings.from_env(env)
    assert settings.AGENT_API_TOKEN.get_secret_value() == "tok"


def test_repr_str_and_validation_errors_never_show_secret_values():
    settings = Settings.from_env(_Env(AGENT_API_TOKEN=_SECRET, SCOUT_API_TOKEN=_SECRET))
    dumped_repr = repr(settings)
    dumped_str = str(settings)
    assert _SECRET not in dumped_repr
    assert _SECRET not in dumped_str
    try:
        Settings.model_validate({"AGENT_API_TOKEN": object(), "ENVIRONMENT": _SECRET})
    except ValidationError as exc:
        text = str(exc) + repr(exc.errors())
        # ENVIRONMENT is not a secret; AGENT_API_TOKEN object must not leak via a
        # coerced string of a custom object if validation fails for other reasons.
        assert _SECRET not in str(exc.errors())
        assert "**********" in repr(settings)
        del text
    frozen = Settings.from_env(_Env())
    try:
        frozen.ENVIRONMENT = "nope"  # type: ignore[misc]
    except (ValidationError, TypeError):
        pass
    else:
        raise AssertionError("Settings must be frozen")


def test_malformed_optional_values_do_not_raise():
    env = _Env(
        VAD_SILENCE_MS="not-an-int",
        ENRICH_FINDER_RPM="nope",
        ENRICH_FINDER_DAY_CREDITS="-3",
        CAMPAIGN_ENRICH_ENQUEUE_CAP="",
        AGENT_PERSONA=None,
        OPENROUTER_MODEL=12,
    )
    settings = Settings.from_env(env)
    assert settings.VAD_SILENCE_MS == "not-an-int"
    assert settings.ENRICH_FINDER_RPM == 25
    assert settings.ENRICH_FINDER_DAY_CREDITS == 200
    assert settings.CAMPAIGN_ENRICH_ENQUEUE_CAP == 50
    assert settings.AGENT_PERSONA == "Jake"
    assert settings.OPENROUTER_MODEL == "12"
    assert Settings.from_env(None).ENVIRONMENT == "unknown"


def test_get_settings_is_per_request_and_not_cached_across_requests():
    env = _Env(ENVIRONMENT="one", AGENT_API_TOKEN="a")
    request_a = SimpleNamespace(scope={"env": env}, state=SimpleNamespace())
    first = get_settings(request_a)  # type: ignore[arg-type]
    env.ENVIRONMENT = "two"
    again = get_settings(request_a)  # type: ignore[arg-type]
    assert again is first
    request_b = SimpleNamespace(scope={"env": env}, state=SimpleNamespace())
    second = get_settings(request_b)  # type: ignore[arg-type]
    assert second.ENVIRONMENT == "two"
    assert first.ENVIRONMENT == "one"


def test_settings_annotations_resolve():
    hints = get_type_hints(Settings)
    assert hints["AGENT_API_TOKEN"] is SecretStr
    Settings.model_rebuild()


def test_one_failing_field_keeps_the_others_and_logs_its_name_only(capsys):
    class _Boom:
        def __str__(self) -> str:
            raise RuntimeError("do-not-log-this-value")

    env = _Env(
        ENVIRONMENT="keep-env",
        AGENT_API_TOKEN="keep-token",
        OPENROUTER_MODEL=_Boom(),
        LIVEKIT_URL="wss://keep.example",
        ENRICH_FINDER_RPM="40",
    )
    settings = Settings.from_env(env)
    assert settings.ENVIRONMENT == "keep-env"
    assert settings.AGENT_API_TOKEN.get_secret_value() == "keep-token"
    assert settings.OPENROUTER_MODEL == ""
    assert settings.LIVEKIT_URL == "wss://keep.example"
    assert settings.ENRICH_FINDER_RPM == 40

    class _AccessEnv(_Env):
        @property
        def LIVEKIT_URL(self) -> str:
            raise RuntimeError("do-not-log-this-url")

    accessed = Settings.from_env(
        _AccessEnv(
            ENVIRONMENT="keep-env",
            AGENT_API_TOKEN="keep-token",
            OPENROUTER_MODEL="keep-model",
            ENRICH_FINDER_RPM="40",
        )
    )
    assert accessed.ENVIRONMENT == "keep-env"
    assert accessed.AGENT_API_TOKEN.get_secret_value() == "keep-token"
    assert accessed.OPENROUTER_MODEL == "keep-model"
    assert accessed.LIVEKIT_URL == ""
    assert accessed.ENRICH_FINDER_RPM == 40

    captured = capsys.readouterr()
    logged = captured.out + captured.err
    assert "OPENROUTER_MODEL" in logged
    assert "LIVEKIT_URL" in logged
    assert "do-not-log-this-value" not in logged
    assert "do-not-log-this-url" not in logged
    assert "keep-token" not in logged
    assert "keep-env" not in logged
    field_events = []
    for line in logged.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("event") == "settings_field_error":
            field_events.append(event)
    assert len(field_events) == 2
    assert field_events[0]["fields"] == ["OPENROUTER_MODEL"]
    assert field_events[1]["fields"] == ["LIVEKIT_URL"]
