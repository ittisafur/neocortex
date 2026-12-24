"""Worker env as one frozen Settings object. Bindings stay on `env`."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, SecretStr

from neocortex.obs import log_error

_DEFAULT_SEED_EMAIL = "admin@neocortex.local"
_DEFAULT_RESEND_FROM = "Neocortex <sales-agent@ittisafur.com>"
_DEFAULT_R2_BUCKET = "neocortex-recordings"

_SECRET_FIELDS = frozenset(
    {
        "SEED_ADMIN_PASSWORD",
        "AGENT_API_TOKEN",
        "SCOUT_API_TOKEN",
        "OPENROUTER_API_KEY",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
        "RESEND_API_KEY",
        "ZADARMA_API_KEY",
        "ZADARMA_API_SECRET",
        "GOOGLE_MAPS_API_KEY",
        "GEOAPIFY_API_KEY",
        "FOURSQUARE_API_KEY",
        "APIFY_API_TOKEN",
        "EXA_API_KEY",
        "TAVILY_API_KEY",
        "BRAVE_API_KEY",
        "SERPAPI_API_KEY",
        "SERPER_API_KEY",
        "FIRECRAWL_API_KEY",
        "HUNTER_API_KEY",
        "TOMBA_API_KEY",
        "TOMBA_API_SECRET",
        "TREG_API_KEY",
        "ZEROBOUNCE_API_KEY",
        "VERIFALIA_USERNAME",
        "VERIFALIA_PASSWORD",
        "PDL_API_KEY",
        "MILLIONVERIFIER_API_KEY",
        "MY_ADDR_API_SECRET",
    }
)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    if isinstance(value, str):
        return value
    return str(value)


def _or_default(value: Any, default: str) -> str:
    text = _as_text(value)
    return text if text else default


def _parse_positive_int(raw: Any, fallback: int) -> int:
    if raw is None or not str(raw).strip():
        return fallback
    try:
        n = int(str(raw).strip(), 10)
    except (TypeError, ValueError):
        return fallback
    return n if n > 0 else fallback


class Settings(BaseModel):
    """Config and secrets from the Worker `env`. Bindings are not fields."""

    model_config = ConfigDict(
        frozen=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    ENVIRONMENT: str = "unknown"
    SEED_ADMIN_EMAIL: str = _DEFAULT_SEED_EMAIL
    SEED_ADMIN_PASSWORD: SecretStr = SecretStr("")
    AGENT_API_TOKEN: SecretStr = SecretStr("")
    SCOUT_API_TOKEN: SecretStr = SecretStr("")
    OPENROUTER_API_KEY: SecretStr = SecretStr("")
    OPENROUTER_MODEL: str = ""
    AGENT_NAME: str = "outbound-caller"
    AGENT_MARKET: str = ""
    AGENT_PERSONA: str = "Jake"
    AGENT_TIMEZONE: str = ""
    GEMINI_LANGUAGE: str = "en-US"
    TIME_FORMAT: str = ""
    VAD_SILENCE_MS: str = "400"
    VAD_END_SENSITIVITY: str = "HIGH"
    VAD_PREFIX_PADDING_MS: str = "200"
    LIVEKIT_URL: str = ""
    LIVEKIT_API_KEY: SecretStr = SecretStr("")
    LIVEKIT_API_SECRET: SecretStr = SecretStr("")
    LIVEKIT_AGENT_ID: str = ""
    R2_ACCESS_KEY_ID: SecretStr = SecretStr("")
    R2_SECRET_ACCESS_KEY: SecretStr = SecretStr("")
    R2_ENDPOINT: str = ""
    R2_BUCKET: str = _DEFAULT_R2_BUCKET
    RESEND_API_KEY: SecretStr = SecretStr("")
    RESEND_FROM: str = _DEFAULT_RESEND_FROM
    ZADARMA_API_KEY: SecretStr = SecretStr("")
    ZADARMA_API_SECRET: SecretStr = SecretStr("")
    SALES_AGENT_COMPANY_PROFILE_ID: str = ""
    CAMPAIGN_ENRICH_ENQUEUE_CAP: int = 50
    ENRICH_FINDER_RPM: int = 25
    ENRICH_FINDER_DAY_CREDITS: int = 200
    ENRICH_VERIFIER_RPM: int = 30
    ENRICH_VERIFIER_DAY_CREDITS: int = 500
    WORKERS_AI_RPM: int = 10
    WORKERS_AI_DAY_CREDITS: int = 100
    GOOGLE_MAPS_API_KEY: SecretStr = SecretStr("")
    GEOAPIFY_API_KEY: SecretStr = SecretStr("")
    FOURSQUARE_API_KEY: SecretStr = SecretStr("")
    APIFY_API_TOKEN: SecretStr = SecretStr("")
    EXA_API_KEY: SecretStr = SecretStr("")
    TAVILY_API_KEY: SecretStr = SecretStr("")
    BRAVE_API_KEY: SecretStr = SecretStr("")
    SERPAPI_API_KEY: SecretStr = SecretStr("")
    SERPER_API_KEY: SecretStr = SecretStr("")
    FIRECRAWL_API_KEY: SecretStr = SecretStr("")
    HUNTER_API_KEY: SecretStr = SecretStr("")
    TOMBA_API_KEY: SecretStr = SecretStr("")
    TOMBA_API_SECRET: SecretStr = SecretStr("")
    TREG_API_KEY: SecretStr = SecretStr("")
    ZEROBOUNCE_API_KEY: SecretStr = SecretStr("")
    VERIFALIA_USERNAME: SecretStr = SecretStr("")
    VERIFALIA_PASSWORD: SecretStr = SecretStr("")
    PDL_API_KEY: SecretStr = SecretStr("")
    MILLIONVERIFIER_API_KEY: SecretStr = SecretStr("")
    MY_ADDR_API_SECRET: SecretStr = SecretStr("")
    GOOGLE_PLACES_CAP: str = ""
    GEOAPIFY_CAP: str = ""
    FOURSQUARE_CAP: str = ""
    APIFY_CAP: str = ""
    EXA_CAP: str = ""
    TAVILY_CAP: str = ""
    BRAVE_CAP: str = ""
    SERPAPI_CAP: str = ""
    SERPER_CAP: str = ""
    FIRECRAWL_CAP: str = ""
    HUNTER_CAP: str = ""
    TOMBA_CAP: str = ""
    TREG_CAP: str = ""
    ZEROBOUNCE_CAP: str = ""
    VERIFALIA_CAP: str = ""

    def __repr__(self) -> str:
        parts = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if name in _SECRET_FIELDS:
                parts.append(f"{name}=SecretStr('**********')")
            else:
                parts.append(f"{name}={value!r}")
        return f"Settings({', '.join(parts)})"

    def __str__(self) -> str:
        return self.__repr__()

    @classmethod
    def from_env(cls, env: Any) -> Settings:
        """Build from `env`. Missing or malformed optional values never raise."""
        data: dict[str, Any] = {}
        failed: list[str] = []
        for name, field in cls.model_fields.items():
            try:
                raw = getattr(env, name, None)
                data[name] = _coerce_field(name, field.annotation, field.default, raw)
            except Exception:
                failed.append(name)
                data[name] = field.default
        if failed:
            log_error(
                "settings_field_error",
                RuntimeError("settings field failed"),
                fields=failed,
            )
        return cls.model_validate(data)


def _coerce_field(name: str, annotation: Any, default: Any, raw: Any) -> Any:
    if annotation is SecretStr:
        return SecretStr(_as_text(raw))
    if annotation is int:
        fallback = default if isinstance(default, int) else 0
        return _parse_positive_int(raw, fallback)
    if name == "ENVIRONMENT":
        return "unknown" if raw is None else _as_text(raw)
    if name.endswith("_CAP") or name == "OPENROUTER_MODEL":
        return _as_text(raw).strip()
    if isinstance(default, str) and default:
        return _or_default(raw, default)
    return _as_text(raw)
