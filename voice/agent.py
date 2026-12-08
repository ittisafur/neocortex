from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import ssl
import time
from typing import Any, Optional

import certifi
from dotenv import load_dotenv

_orig_ssl = ssl.create_default_context


def _certifi_ssl(purpose=ssl.Purpose.SERVER_AUTH, **kwargs):
    if not kwargs.get("cafile") and not kwargs.get("capath") and not kwargs.get("cadata"):
        kwargs["cafile"] = certifi.where()
    return _orig_ssl(purpose, **kwargs)


ssl.create_default_context = _certifi_ssl

from livekit import agents, api
from livekit.agents import AgentSession
from livekit.plugins import google, silero

from api_client import worker_configured, worker_request
from db import init_db, log_call, log_error
from metrics import event_ts, record_metrics_event, record_turn_gap
from phone import try_e164
from prompts import MISSING_PROFILE_FACTS, build_prompt, format_company_facts, opening_line, template_is_current
from settings import fetch_profile, fetch_prompt_template, fetch_settings
from recorder import CallRecorder
from tools import (
    GOODBYE_WATCHDOG_SECONDS,
    LEAD_HANGUP_MARKERS,
    RECORDING_UPLOAD_TIMEOUT_SECONDS,
    BookingAgent,
    persist_call_result,
)

load_dotenv(".env")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("neocortex-agent")

AGENT_NAME = os.getenv("AGENT_NAME", "outbound-caller")
SOLO_SECONDS = 10
OPERATOR_DROP_DRAIN_SECONDS = 0.8
MAX_ATTEMPTS = 3
REDIAL_SLEEP_SECONDS = 7
GOODBYE_MARKERS = (
    "hanging up",
    "talk soon",
    "thanks for your time",
)
SESSION_START_TIMEOUT = 12
OPENING_SAY_TIMEOUT = 15
HELLO_TEST_LISTEN_SECONDS = 12
GCP_JSON_PATH = "/tmp/neocortex-gcp.json"
# livekit-agents' streaming TurnDetector (1.6.10 and 1.9.x) rejects a VAD whose
# min_silence_duration is below (MIN_SILENCE_DURATION_MS + 50) / 1000 = 0.25s
# (voice/audio_recognition.py::_check_vad_silence_requirement). Keep a margin.
MIN_VAD_SILENCE_S = 0.3
# Jake must be audibly speaking within this long of the answer, else retry once.
OPENER_DEADLINE_SECONDS = 8.0
# After the opener, this long with no speech from either side means a dead line.
DEAD_AIR_SECONDS = 30.0
SOLO_POLL_SECONDS = 0.5
HANGUP_API_TIMEOUT_SECONDS = 3.0
LOG_DRAIN_SECONDS = 3.0
SIP_CALL_STATUS_ATTR = "sip.callStatus"
# English runs speech-to-speech (Gemini Live or OpenAI realtime through LiveKit
# Inference, billed to the LiveKit project, no provider key). Bangla, and the
# Settings rollback switch voice_engine=pipeline, keep the STT -> LLM -> TTS chain.
ENGINE_REALTIME = "realtime"
ENGINE_PIPELINE = "pipeline"
GEMINI_THINKING_MODEL = "google/gemini-3.8-live-extended-thinking"
GEMINI_REALTIME_MODELS = frozenset(
    {"google/gemini-4-live", "google/gemini-3.8-live", GEMINI_THINKING_MODEL}
)
OPENAI_REALTIME_MODELS = frozenset({"openai/gpt-realtime-2.1", "openai/gpt-realtime-2.1-mini"})
REALTIME_MODELS = GEMINI_REALTIME_MODELS | OPENAI_REALTIME_MODELS
DEFAULT_REALTIME_MODEL = "google/gemini-4-live"
DEFAULT_OPENAI_VOICE = "cedar"
OPENAI_VOICES = frozenset(
    {"cedar", "marin", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "alloy"}
)
DEFAULT_GEMINI_VOICE = "Charon"
# Gemini Live voices (livekit.plugins.google.realtime.api_proto.Voice).
GEMINI_VOICES = frozenset(
    {
        "Achernar", "Achird", "Algenib", "Algieba", "Alnilam", "Aoede", "Autonoe",
        "Callirrhoe", "Charon", "Despina", "Enceladus", "Erinome", "Fenrir", "Gacrux",
        "Iapetus", "Kore", "Laomedeia", "Leda", "Orus", "Pulcherrima", "Puck",
        "Rasalgethi", "Sadachbia", "Sadaltager", "Schedar", "Sulafat", "Umbriel",
        "Vindemiatrix", "Zephyr", "Zubenelgenubi",
    }
)
_GEMINI_VOICE_BY_KEY = {v.lower(): v for v in GEMINI_VOICES}
REALTIME_TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"
# The opener plays uninterruptible for this long after its audio starts, so
# line noise or a reflexive "hello?" at pickup cannot cut it; then it opens to
# barge-in (tools.BookingAgent.speak_text flips SpeechHandle.allow_interruptions).
OPENER_GRACE_SECONDS = 1.5
# Smart barge-in: stop on a real interruption, ride over "uh-huh"/"okay".
# Keys per livekit-agents 1.9 InterruptionOptions (voice/turn.py).
INTERRUPTION_OPTIONS: dict[str, Any] = {
    "mode": "adaptive",
    "min_duration": 0.4,
    "backchannel_boundary": (0.5, 1.0),
    "resume_false_interruption": True,
    "false_interruption_timeout": 1.5,
}
ENDPOINTING_OPTIONS: dict[str, Any] = {"min_delay": 0.2, "max_delay": 1.2}
SIP_ENDED_STATUSES = frozenset({"hangup", "disconnected"})


def _metadata_operator_drop(raw: Any) -> bool:
    if isinstance(raw, dict):
        return bool(raw.get("operator_drop"))
    text = str(raw or "").strip()
    if not text:
        return False
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return "operator_drop" in text.lower()
    return bool(isinstance(data, dict) and data.get("operator_drop"))


def _room_operator_drop(room: Any) -> bool:
    return _metadata_operator_drop(getattr(room, "metadata", None))


def _looks_like_goodbye(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in GOODBYE_MARKERS)


def _looks_like_lead_hangup(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in LEAD_HANGUP_MARKERS)


def _looks_like_lead_done(text: str) -> bool:
    low = (text or "").lower()
    return any(
        marker in low
        for marker in (
            "that's all",
            "thats all",
            "we're good",
            "we are good",
            "all set",
            "you can go",
            "sounds good",
            "perfect",
            "thanks jake",
            "thank you",
        )
    )


_PENDING_LOGS: set[asyncio.Task] = set()


async def _ship_log(level: str, msg: str, detail: str) -> None:
    try:
        await asyncio.wait_for(log_error("agent", msg, detail, level), timeout=10)
    except Exception:
        pass


async def _log(level: str, msg: str, detail: str = "") -> None:
    """Log locally now; ship to the Worker in the background.

    Each Worker round trip takes 1-5 s. Awaiting it inline delayed the
    opener after answer and every hang-up path (the solo watcher waited
    on one before it even started persisting the call).
    """
    if level == "info":
        logger.info(msg)
    elif level == "warning":
        logger.warning(msg)
    else:
        logger.error(msg)
    try:
        task = asyncio.get_running_loop().create_task(_ship_log(level, msg, detail))
    except RuntimeError:
        return
    _PENDING_LOGS.add(task)
    task.add_done_callback(_PENDING_LOGS.discard)


async def _drain_logs(timeout: float = LOG_DRAIN_SECONDS) -> None:
    pending = [t for t in _PENDING_LOGS if not t.done()]
    if pending:
        await asyncio.wait(pending, timeout=timeout)


def _vad_min_silence(settings: dict[str, Any]) -> float:
    """VAD min_silence_duration in seconds, never below MIN_VAD_SILENCE_S."""
    silence_ms = int(settings.get("vad_silence_ms") or 400)
    end_name = str(settings.get("vad_end_sensitivity") or "HIGH").upper()
    min_silence = silence_ms / 1000.0
    if end_name != "LOW":
        min_silence *= 0.5
    return max(MIN_VAD_SILENCE_S, min_silence)


def _sip_call_ended(attributes: Any) -> bool:
    """True when a SIP participant's attributes say the phone leg is over."""
    try:
        status = str((attributes or {}).get(SIP_CALL_STATUS_ATTR) or "").strip().lower()
    except AttributeError:
        return False
    return status in SIP_ENDED_STATUSES


def _is_lead_participant(participant: Any, sip_identity: Optional[str]) -> bool:
    """The lead is the dialled SIP leg (or, in the sandbox, any SIP/browser caller)."""
    identity = str(getattr(participant, "identity", "") or "")
    if sip_identity:
        return identity == sip_identity
    low = identity.lower()
    return low.startswith("sip_") or low.startswith("browser-")


def _dead_air_outcome(lead_spoke: bool) -> str:
    return "abandoned" if lead_spoke else "no_answer"


async def _release_session(sess: Any, agent: Any) -> None:
    """Tear down a session, including one whose start() failed part-way.

    In livekit-agents 1.6.10 AgentActivity.start() sets agent._activity before
    _start_session() runs, so a start that raises (e.g. the TurnDetector VAD
    check) leaves agent._activity set while AgentSession._started stays False.
    AgentSession.aclose() returns early for a session that never started, so
    the stale activity survives and the next start() with the same agent
    raises "cannot start agent: an activity is already running".
    """
    if sess is None:
        return
    if getattr(sess, "_started", False):
        try:
            await sess.aclose()
        except Exception as exc:
            logger.warning("session aclose failed: %s", exc)
    else:
        activity = getattr(sess, "_activity", None)
        if activity is not None:
            try:
                await activity.aclose()
            except Exception as exc:
                logger.warning("half-started activity close failed: %s", exc)
            try:
                sess._activity = None
            except Exception:
                pass
        room_io = getattr(sess, "_room_io", None)
        if room_io is not None:
            try:
                await room_io.aclose()
            except Exception as exc:
                logger.warning("half-started room io close failed: %s", exc)
            try:
                sess._room_io = None
            except Exception:
                pass
        try:
            from livekit.agents import get_job_context

            job_ctx = get_job_context(required=False)
        except Exception:
            job_ctx = None
        # Let the replacement session become primary (recording, session host).
        if job_ctx is not None and getattr(job_ctx, "_primary_agent_session", None) is sess:
            job_ctx._primary_agent_session = None
    # Fallback when the activity's own aclose() raised before clearing it.
    stale = getattr(agent, "_activity", None) if agent is not None else None
    if stale is not None and getattr(stale, "_session", None) is sess:
        agent._activity = None


def _filter_kwargs(fn, kwargs: dict) -> dict:
    try:
        params = inspect.signature(fn).parameters
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return kwargs
        return {k: v for k, v in kwargs.items() if k in params}
    except (TypeError, ValueError):
        return kwargs


def _is_bangla(settings: dict[str, Any] | None = None, language: str | None = None) -> bool:
    lang = language if language is not None else str((settings or {}).get("language") or os.getenv("GEMINI_LANGUAGE") or "en-US")
    return lang.lower().startswith("bn")


def _ensure_gcp_credentials() -> bool:
    existing = (os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or "").strip()
    if existing and os.path.isfile(existing):
        return True
    raw = (os.getenv("GOOGLE_CREDENTIALS") or os.getenv("GCP_SERVICE_ACCOUNT_JSON") or "").strip()
    if raw.startswith("{"):
        with open(GCP_JSON_PATH, "w", encoding="utf-8") as fh:
            fh.write(raw)
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = GCP_JSON_PATH
        return True
    return bool(existing and os.path.isfile(existing))


def _stt_model(settings: dict[str, Any]) -> str:
    if _is_bangla(settings):
        return "chirp_3"
    return "deepgram/nova-3:en"


def _build_stt(settings: dict[str, Any]):
    if not _is_bangla(settings):
        return _stt_model(settings)
    if not _ensure_gcp_credentials():
        raise RuntimeError(
            "Bangla STT needs a GCP service account (GOOGLE_APPLICATION_CREDENTIALS, GOOGLE_CREDENTIALS, or GCP_SERVICE_ACCOUNT_JSON). Gemini GOOGLE_API_KEY is not enough."
        )
    kwargs = {"model": "chirp_3", "languages": "bn-IN", "language": "bn-IN", "detect_language": False}
    try:
        return google.STT(**_filter_kwargs(google.STT.__init__, kwargs))
    except Exception:
        kwargs["model"] = "chirp"
        return google.STT(**_filter_kwargs(google.STT.__init__, kwargs))


def _bangla_voice(settings: dict[str, Any]) -> str:
    voice = str(settings.get("voice") or "bn-IN-Wavenet-A")
    if voice.startswith("bn-IN-"):
        return voice
    return "bn-IN-Wavenet-A"


def _build_tts(settings: dict[str, Any] | None = None):
    settings = settings or {}
    if _is_bangla(settings):
        if not _ensure_gcp_credentials():
            raise RuntimeError(
                "Bangla TTS needs a GCP service account (GOOGLE_APPLICATION_CREDENTIALS, GOOGLE_CREDENTIALS, or GCP_SERVICE_ACCOUNT_JSON). Will not fall back to English Cartesia."
            )
        voice = _bangla_voice(settings)
        kwargs: dict[str, Any] = {
            "language": "bn-IN",
            "voice_name": voice,
            "gender": "male" if voice.endswith("-B") else "female",
            "use_streaming": False,
        }
        return google.TTS(**_filter_kwargs(google.TTS.__init__, kwargs))
    try:
        from livekit.agents import inference

        return inference.TTS(
            model="cartesia/sonic-3",
            voice="9626c31c-bec5-4cca-baa8-f8ba9e84c8bc",
            language="en",
        )
    except Exception:
        return "cartesia/sonic-3"


def _voice_engine(settings: dict[str, Any]) -> str:
    """realtime unless the call is Bangla or Settings rolled back to the pipeline."""
    if _is_bangla(settings) or str(settings.get("market") or "").strip().lower() == "bd":
        return ENGINE_PIPELINE
    engine = str(settings.get("voice_engine") or "").strip().lower()
    return ENGINE_PIPELINE if engine == ENGINE_PIPELINE else ENGINE_REALTIME


def _is_gemini(model: str) -> bool:
    return model.startswith("google/")


def _realtime_model(settings: dict[str, Any]) -> str:
    model = str(settings.get("voice_model") or "").strip()
    return model if model in REALTIME_MODELS else DEFAULT_REALTIME_MODEL


def _realtime_voice(settings: dict[str, Any]) -> str:
    """A voice the model's provider has; anything else maps to its default.

    An OpenAI voice on a Gemini model is Charon, a Gemini voice (or bn-IN-*)
    on an OpenAI model is cedar. Legacy "Alnilam" is a real Gemini voice.
    """
    voice = str(settings.get("voice") or "").strip().lower()
    if _is_gemini(_realtime_model(settings)):
        return _GEMINI_VOICE_BY_KEY.get(voice, DEFAULT_GEMINI_VOICE)
    return voice if voice in OPENAI_VOICES else DEFAULT_OPENAI_VOICE


def _realtime_model_kwargs(settings: dict[str, Any]) -> dict[str, Any]:
    """inference.RealtimeModel kwargs, only the ones the provider supports.

    OpenAI hands turn-taking to LiveKit (turn_detection=None) so silero VAD +
    the turn detector drive turns and adaptive barge-in, and transcribes the
    caller with gpt-4o-mini-transcribe (user_input_transcribed keeps firing).

    Gemini Live through Inference keeps its own server-side turn detection
    (livekit-agents pins can_disable_turn_detection=False for google/ models;
    the docs list Gemini as not supporting client-side turn-taking), so
    turn_detection stays unset; the gateway transcribes the caller with the
    default input transcription. reasoning applies only to the
    extended-thinking model: keep it at the lowest effort.
    """
    model = _realtime_model(settings)
    kwargs: dict[str, Any] = {"model": model, "voice": _realtime_voice(settings)}
    if _is_gemini(model):
        if model == GEMINI_THINKING_MODEL:
            from openai.types.realtime import RealtimeReasoning

            kwargs["reasoning"] = RealtimeReasoning(effort="low")
        return kwargs
    from openai.types.realtime import AudioTranscription

    kwargs.update(
        turn_detection=None,
        input_audio_transcription=AudioTranscription(model=REALTIME_TRANSCRIBE_MODEL, language="en"),
        speed=1.0,
    )
    return kwargs


def _build_realtime(settings: dict[str, Any]):
    from livekit.agents import inference

    return inference.RealtimeModel(**_realtime_model_kwargs(settings))


def _engine_label(settings: dict[str, Any]) -> str:
    """engine=... model=... voice=... for the session logs."""
    if _voice_engine(settings) == ENGINE_REALTIME:
        model = _realtime_model(settings).split("/", 1)[-1]
        return f"engine=realtime model={model} voice={_realtime_voice(settings)}"
    llm_model = os.getenv("GEMINI_LLM_MODEL") or "gemini-3.5-flash-lite"
    return f"engine=pipeline model={llm_model} voice={_pipeline_voice(settings)} {_pipeline_label(settings)}"


def _pipeline_voice(settings: dict[str, Any]) -> str:
    return _bangla_voice(settings) if _is_bangla(settings) else "cartesia"


def _pipeline_label(settings: dict[str, Any]) -> str:
    if _is_bangla(settings):
        return "stt=chirp tts=google-bn"
    return "stt=deepgram tts=cartesia"


def _session_turn_kwargs() -> dict[str, Any]:
    """Bias LiveKit toward sub-second replies after the lead stops talking."""
    turn_handling = {
        "endpointing": dict(ENDPOINTING_OPTIONS),
        "interruption": dict(INTERRUPTION_OPTIONS),
        "preemptive_generation": {"enabled": True, "preemptive_tts": True},
    }
    # Prefer turn_handling (1.6+); fall back to deprecated flat kwargs.
    probe = _filter_kwargs(AgentSession.__init__, {"turn_handling": turn_handling})
    if "turn_handling" in probe:
        return probe
    return _filter_kwargs(
        AgentSession.__init__,
        {
            "preemptive_generation": True,
            "min_endpointing_delay": 0.2,
            "max_endpointing_delay": 1.2,
        },
    )


def _realtime_turn_handling(settings: dict[str, Any]) -> dict[str, Any]:
    if _is_gemini(_realtime_model(settings)):
        # Gemini's server VAD decides turns and barge-in; a TurnDetector or
        # adaptive interruption options would only be ignored with a warning.
        return {"turn_detection": "realtime_llm"}

    from livekit.agents import inference

    return {
        "turn_detection": inference.TurnDetector(),
        "endpointing": dict(ENDPOINTING_OPTIONS),
        "interruption": dict(INTERRUPTION_OPTIONS),
    }


def _turns_label(settings: dict[str, Any]) -> str:
    if _voice_engine(settings) == ENGINE_REALTIME and _is_gemini(_realtime_model(settings)):
        return "turns=gemini-server-vad"
    return f"interruption={INTERRUPTION_OPTIONS}"


def _make_session(_system_prompt: str, settings: dict[str, Any]) -> AgentSession:
    if _voice_engine(settings) == ENGINE_REALTIME:
        # No STT/TTS: the realtime model hears and speaks. On OpenAI silero VAD
        # plus the turn detector decide turns and feed adaptive interruption
        # handling; Gemini Live keeps its own server-side turn detection.
        return AgentSession(
            llm=_build_realtime(settings),
            vad=_build_vad(settings),
            turn_handling=_realtime_turn_handling(settings),
        )
    return AgentSession(
        stt=_build_stt(settings),
        llm=_build_llm(),
        tts=_build_tts(settings),
        vad=_build_vad(settings),
        **_session_turn_kwargs(),
    )


def _build_vad(settings: dict[str, Any]):
    prefix_ms = int(settings.get("vad_prefix_padding_ms") or 200)
    kwargs = {
        "min_silence_duration": _vad_min_silence(settings),
        "prefix_padding_duration": max(0.1, prefix_ms / 1000.0),
    }
    return silero.VAD.load(**_filter_kwargs(silero.VAD.load, kwargs))


def _build_llm():
    # Voice needs sub-second TTFT. Benchmarks on this key:
    #   gemini-3.5-flash-lite ~0.8s | gemini-3.8-flash ~5s (thinking-heavy).
    # gemini-2.5-flash 404s for new keys.
    model = (os.getenv("GEMINI_LLM_MODEL") or "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    base: dict[str, Any] = {"model": model, "temperature": 0.4}
    # Only pin thinking on 3.x flash (not lite) — lite rejects thinkingConfig.
    wants_think = "flash-lite" not in model.lower() and "3." in model
    if wants_think:
        level = (os.getenv("GEMINI_THINKING_LEVEL") or "low").strip().lower() or "low"
        if level not in ("low", "medium", "high"):
            level = "low"
        with_think = {**base, "thinking_config": {"thinking_level": level}}
        filtered = _filter_kwargs(google.LLM.__init__, with_think)
        if "thinking_config" in filtered:
            try:
                return google.LLM(**filtered)
            except TypeError:
                logger.warning("google.LLM rejected thinking_config — model-only")
    return google.LLM(**_filter_kwargs(google.LLM.__init__, base))


def _room_start_kwargs(*, telephony: bool = False):
    from livekit.agents import room_io

    try:
        from livekit.plugins import noise_cancellation

        noise = noise_cancellation.BVCTelephony() if telephony else noise_cancellation.BVC()
        return {
            "room_options": room_io.RoomOptions(
                audio_input=room_io.AudioInputOptions(noise_cancellation=noise),
                audio_output=True,
            )
        }
    except Exception as exc:
        logger.warning("noise cancellation unavailable: %s", exc)
    try:
        return {"room_options": room_io.RoomOptions(audio_input=True, audio_output=True)}
    except Exception:
        return {}


async def entrypoint(ctx: agents.JobContext) -> None:
    await _log("info", f"Job started — room: {ctx.room.name}")
    phone_number: Optional[str] = None
    lead_name = "there"
    business_name = ""
    service_type = ""
    company_profile_id = ""
    requested_service = ""
    custom_prompt: Optional[str] = None
    attempt = 1
    hello_test = False
    meta_language = ""
    meta_market = ""
    call_opener = ""
    messaging_angle = ""
    pain_points: list[str] = []
    qualification_questions: list[str] = []
    lead_company_name = ""
    call_task_id = ""
    scout_handoff_id = ""

    if ctx.job.metadata:
        try:
            data = json.loads(ctx.job.metadata)
            phone_number = try_e164(data.get("phone_number")) or data.get("phone_number")
            lead_name = data.get("lead_name", lead_name)
            company_profile_id = str(data.get("company_profile_id") or "").strip()
            requested_service = str(data.get("requested_service") or data.get("service_type") or "").strip()
            custom_prompt = data.get("system_prompt")
            attempt = max(1, int(data.get("attempt") or 1))
            hello_test = bool(data.get("hello_test"))
            meta_language = str(data.get("language") or "").strip()
            meta_market = str(data.get("market") or "").strip()
            call_opener = str(data.get("call_opener") or "").strip()
            messaging_angle = str(data.get("messaging_angle") or "").strip()
            lead_company_name = str(data.get("company_name") or "").strip()
            call_task_id = str(data.get("call_task_id") or "").strip()
            scout_handoff_id = str(data.get("scout_handoff_id") or "").strip()
            raw_pains = data.get("pain_points") or []
            pain_points = [str(p).strip() for p in raw_pains if str(p).strip()] if isinstance(raw_pains, list) else []
            raw_qs = data.get("qualification_questions") or []
            qualification_questions = [str(q).strip() for q in raw_qs if str(q).strip()] if isinstance(raw_qs, list) else []
        except (json.JSONDecodeError, AttributeError, TypeError, ValueError):
            await _log("warning", "Invalid JSON in job metadata")

    agent: Optional[BookingAgent] = None
    session: Optional[AgentSession] = None
    sip_in_progress = False
    setup_in_progress = True
    had_remote = False
    solo_killed = False
    operator_dropped = False
    operator_drop_event = asyncio.Event()
    solo_task: Optional[asyncio.Task] = None
    dead_air_task: Optional[asyncio.Task] = None
    # Set once the phone leg is answered (or the sandbox browser joined).
    answered = False
    # One teardown per call: the first of lead drop / SIP hangup status / dead
    # air / solo room / "Jake could not speak" wins; the main path joins it.
    end_task: Optional[asyncio.Task] = None
    call_over = asyncio.Event()
    lead_identity: Optional[str] = f"sip_{phone_number}" if phone_number else None
    speech: dict[str, Any] = {"last": time.monotonic(), "user": "listening", "agent": "initializing", "lead_spoke": False}

    async def _request_redial() -> None:
        if hello_test or not phone_number or attempt >= MAX_ATTEMPTS:
            return
        if not worker_configured():
            await _log("warning", "redial skipped — worker not configured")
            return
        await asyncio.sleep(REDIAL_SLEEP_SECONDS)
        try:
            await worker_request(
                "POST",
                "/internal/redial",
                {
                    "phone": phone_number,
                    "lead_name": lead_name,
                    "company_profile_id": company_profile_id,
                    "requested_service": requested_service or service_type,
                    "system_prompt": custom_prompt,
                    "attempt": attempt + 1,
                    "language": meta_language,
                    "market": meta_market,
                    "call_opener": call_opener,
                    "messaging_angle": messaging_angle,
                    "pain_points": pain_points,
                    "qualification_questions": qualification_questions,
                    "company_name": lead_company_name,
                    "scout_handoff_id": scout_handoff_id,
                    "call_task_id": call_task_id,
                },
            )
            await _log("info", f"Redial queued attempt {attempt + 1} for {phone_number}")
        except Exception as exc:
            await _log("warning", f"redial request failed: {exc}")

    def _end_reason(default: str) -> str:
        turns = list(getattr(agent, "_turns", None) or [])
        has_jake = any(line.startswith("Jake:") for line in turns)
        has_lead = any(line.startswith("Lead:") for line in turns)
        if not has_jake and has_lead:
            return "Jake never spoke — lead heard silence"
        if not has_jake:
            return "Jake never spoke"
        if "solo room" in default and had_remote:
            return "Line dropped — Jake was alone after the phone left"
        return default

    async def _flush_recordings() -> None:
        rec = getattr(agent, "recorder", None) if agent else None
        if rec is None:
            return
        try:
            uploaded = await asyncio.wait_for(rec.flush_and_upload(), timeout=RECORDING_UPLOAD_TIMEOUT_SECONDS)
            await _log("info", f"uploaded {uploaded} recording files")
            errors = list(getattr(rec, "upload_errors", None) or [])
            if errors:
                await _log("warning", f"recorder upload failed: {'; '.join(errors)}"[:500])
        except asyncio.TimeoutError:
            # str(TimeoutError()) is empty: that is the blank 2026-12-07 log line.
            await _log("warning", f"recorder upload failed: timed out after {RECORDING_UPLOAD_TIMEOUT_SECONDS:.0f}s")
        except Exception as exc:
            await _log("warning", f"recorder upload failed: {exc!r}"[:500])

    def _mark_operator_drop() -> None:
        nonlocal operator_dropped
        operator_dropped = True
        if not operator_drop_event.is_set():
            operator_drop_event.set()

    async def _interrupt_speech() -> None:
        sess = session
        if sess is None:
            return
        for name in ("interrupt",):
            fn = getattr(sess, name, None)
            if fn is None:
                continue
            try:
                result = fn()
                if asyncio.iscoroutine(result):
                    await result
                return
            except Exception:
                continue

    async def _hang_up(reason: str) -> None:
        """Drop the phone leg and the room now (both API calls time-bounded)."""
        try:
            # JobContext.delete_room: server-side delete disconnects everyone,
            # including the SIP participant (the carrier gets a BYE).
            await asyncio.wait_for(asyncio.shield(ctx.delete_room()), timeout=HANGUP_API_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("delete_room failed: %r", exc)
        if agent is not None:
            try:
                # Existing hang-up helper: removes the SIP participant (if the
                # delete above failed), leaves the room, shuts the session/job.
                await asyncio.wait_for(agent._disconnect(reason), timeout=HANGUP_API_TIMEOUT_SECONDS + 2)
            except Exception as exc:
                logger.warning("agent disconnect failed: %r", exc)
            return
        try:
            await ctx.room.disconnect()
        except Exception:
            pass
        try:
            ctx.shutdown(reason)
        except Exception:
            pass

    async def _end_call_now(outcome: str, reason: str) -> None:
        """Log the outcome and tear the call down together, then upload."""
        try:
            await _log("warning", f"Ending call — {outcome}: {reason}")
            if agent is not None:
                agent._ending = True
            log_first = persist_call_result(
                agent,
                phone_number=phone_number,
                lead_name=lead_name,
                outcome=outcome,
                reason=reason,
                room=ctx.room.name,
                call_task_id=call_task_id,
            )
            await asyncio.gather(log_first, _hang_up(outcome), return_exceptions=True)
        finally:
            call_over.set()
        # Upload after: the log is already written (persist skips it), so this
        # only flushes. Also joined by the shutdown callback if we get cancelled.
        await persist_call_result(
            agent,
            phone_number=phone_number,
            lead_name=lead_name,
            outcome=outcome,
            reason=reason,
            room=ctx.room.name,
            call_task_id=call_task_id,
            flush=_flush_recordings,
        )

    def _request_end(outcome: str, reason: str) -> Optional[asyncio.Task]:
        nonlocal end_task
        if end_task is not None:
            return end_task
        if operator_dropped:
            return None
        if agent is not None and (getattr(agent, "_logged", False) or getattr(agent, "_ending", False)):
            # end_call / booking watchdog already owns the hang-up.
            return None
        end_task = asyncio.create_task(_end_call_now(outcome, reason))
        return end_task

    def _lead_left_outcome() -> str:
        if agent is not None and getattr(agent, "_booked_at", None):
            return "booked"
        turns = list(getattr(agent, "_turns", None) or [])
        if any(line.startswith("Jake:") for line in turns):
            return "disconnected"
        return "abandoned"

    def _lead_gone(why: str) -> None:
        nonlocal had_remote
        if not answered or call_over.is_set() or end_task is not None:
            return
        had_remote = True
        logger.info("Lead left — %s", why)
        _request_end(_lead_left_outcome(), _end_reason(why))

    def _on_participant_disconnected(participant: Any, *_args: Any) -> None:
        try:
            if _is_lead_participant(participant, lead_identity):
                _lead_gone("lead hung up")
        except Exception as exc:
            logger.warning("participant_disconnected: %s", exc)

    def _on_participant_attributes(changed: Any, participant: Any = None, *_args: Any) -> None:
        try:
            if participant is not None and _is_lead_participant(participant, lead_identity) and _sip_call_ended(changed):
                status = str((changed or {}).get(SIP_CALL_STATUS_ATTR) or "")
                _lead_gone(f"sip.callStatus={status}")
        except Exception as exc:
            logger.warning("participant_attributes_changed: %s", exc)

    def _mark_speech(old: Any, new: Any, who: str) -> None:
        speech[who] = str(new or "")
        active = ("speaking", "thinking")
        if str(new or "") in active or str(old or "") in active:
            speech["last"] = time.monotonic()
        if who == "user" and new == "speaking":
            speech["lead_spoke"] = True

    async def _dead_air_watch() -> None:
        """After the opener: no speech either way for DEAD_AIR_SECONDS = dead line."""
        speech["last"] = time.monotonic()
        while not call_over.is_set():
            await asyncio.sleep(1)
            now = time.monotonic()
            if speech["user"] == "speaking" or speech["agent"] in ("speaking", "thinking"):
                speech["last"] = now
                continue
            if now - speech["last"] < DEAD_AIR_SECONDS:
                continue
            await _log("warning", f"Dead line — no speech for {DEAD_AIR_SECONDS:.0f}s after the opener")
            _request_end(
                _dead_air_outcome(bool(speech["lead_spoke"])),
                f"dead line — no speech for {DEAD_AIR_SECONDS:.0f}s after the opener",
            )
            return

    async def _solo_watch() -> None:
        """Backstop for a missed participant_disconnected event.

        It used to take SOLO_SECONDS plus a full poll tick to arm, then await
        a 1-5 s Worker log round trip before it even started persisting.
        """
        nonlocal had_remote, solo_killed
        solo_since: float | None = None
        while True:
            await asyncio.sleep(SOLO_POLL_SECONDS)
            if call_over.is_set() or end_task is not None:
                return
            if operator_dropped or _room_operator_drop(ctx.room):
                _mark_operator_drop()
                return
            if setup_in_progress or sip_in_progress:
                solo_since = None
                continue
            remotes = len(getattr(ctx.room, "remote_participants", {}) or {})
            if remotes > 0:
                had_remote = True
                solo_since = None
                continue
            now = time.monotonic()
            if solo_since is None:
                solo_since = now
            if now - solo_since < SOLO_SECONDS:
                continue
            if agent and (getattr(agent, "_logged", False) or getattr(agent, "_ending", False)):
                return
            solo_killed = True
            outcome = "abandoned" if had_remote else "no_answer"
            await _log("warning", f"Solo room timeout — {outcome}")
            # _end_call_now logs before the (slow) recording upload.
            _request_end(outcome, _end_reason("solo room after 10s"))
            return

    try:
        await ctx.connect()
        await _log("info", f"Connected to LiveKit room: {ctx.room.name}")
        solo_task = asyncio.create_task(_solo_watch())
        ctx.room.on("participant_disconnected", _on_participant_disconnected)
        ctx.room.on("participant_attributes_changed", _on_participant_attributes)
        await _log("info", "Fetching settings")
        settings = await fetch_settings()
        if meta_language:
            settings["language"] = meta_language
        if meta_market:
            settings["market"] = meta_market
            if not meta_language:
                settings["language"] = "bn-IN" if meta_market.lower() == "bd" else settings.get("language") or "en-US"
            if meta_market.lower() == "bd":
                settings["timezone"] = settings.get("timezone") if str(settings.get("timezone") or "").startswith("Asia/") else "Asia/Dhaka"
        await _log("info", "Fetching prompt")
        template = custom_prompt
        if not template:
            template = await fetch_prompt_template()
            if template and not template_is_current(template, str(settings.get("language") or "en-US")):
                # The Worker caches the template in D1; an older copy lacks the
                # speech-to-speech guidance (or is the wrong language).
                await _log("warning", "Worker prompt template is stale — using the built-in template")
                template = None
        persona = str(settings.get("persona_name") or "Jake")
        profile = await fetch_profile(company_profile_id) if company_profile_id else None
        if profile:
            business_name = str(profile.get("name") or "").strip() or persona
            service_type = requested_service
            if not service_type:
                services = profile.get("services") or []
                first = services[0] if services else None
                if isinstance(first, str):
                    service_type = first
                elif isinstance(first, dict):
                    service_type = str(first.get("name") or "")
            service_type = service_type or business_name
            company_facts = format_company_facts(profile, service_type)
            sales_tone = str(profile.get("sales_tone") or "")
        else:
            await _log("error", f"company profile missing: {company_profile_id or 'none'}")
            business_name = persona
            service_type = requested_service or "this call"
            company_facts = MISSING_PROFILE_FACTS
            sales_tone = ""
        await _log("info", "Building agent")
        lead_bits = []
        if lead_company_name:
            lead_bits.append(f"Prospect company: {lead_company_name}")
        if messaging_angle:
            lead_bits.append(f"Messaging angle: {messaging_angle}")
        if pain_points:
            lead_bits.append("Observed pain points:\n" + "\n".join(f"- {p}" for p in pain_points))
        if qualification_questions:
            lead_bits.append("Prefer these qualification questions:\n" + "\n".join(f"- {q}" for q in qualification_questions))
        if call_opener:
            lead_bits.append(f"Preferred spoken opener (use as first words when possible): {call_opener}")
        system_prompt = build_prompt(
            lead_name=lead_name,
            business_name=business_name,
            service_type=service_type,
            custom_prompt=template,
            persona_name=persona,
            phone_number=phone_number,
            language=str(settings.get("language") or "en-US"),
            market=str(settings.get("market") or "us"),
            timezone=str(settings.get("timezone") or ""),
            time_format=str(settings.get("time_format") or "12h"),
            company_facts=company_facts,
            sales_tone=sales_tone,
            profile=profile,
            lead_context="\n".join(lead_bits),
        )
        agent = BookingAgent(
            instructions=system_prompt,
            ctx=ctx,
            phone_number=phone_number,
            lead_name=lead_name,
            market=str(settings.get("market") or "us"),
            language=str(settings.get("language") or "en-US"),
            profile_id=company_profile_id,
            call_task_id=call_task_id,
        )
        agent.sip_identity = f"sip_{phone_number}" if phone_number else None
        agent.room_name = ctx.room.name
        agent.recorder = CallRecorder(
            ctx.room.name,
            phone_number or "",
            language=str(settings.get("language") or "en-US"),
        )
        agent.recorder.attach(ctx.room)

        async def _flush_on_shutdown() -> None:
            await _flush_recordings()

        try:
            ctx.add_shutdown_callback(_flush_on_shutdown)
        except Exception as exc:
            logger.warning("shutdown flush hook skipped: %s", exc)
        await _log("info", "Agent constructed")

        try:
            session = _make_session(system_prompt, settings)
        except Exception as exc:
            await _log("error", f"session build failed: {exc}")
            ctx.shutdown("session build failed")
            return
        agent.voice_session = session

        def _on_metrics(ev) -> None:
            try:
                record_metrics_event(ev)
            except Exception as exc:
                logger.warning("metrics_collected: %s", exc)

        quiet_at: dict[str, float | None] = {"ts": None}

        def _on_user_state(ev) -> None:
            try:
                _mark_speech(getattr(ev, "old_state", None), getattr(ev, "new_state", None), "user")
                if getattr(ev, "new_state", None) == "speaking":
                    asyncio.create_task(_log("info", "Lead speaking"))
                if getattr(ev, "old_state", None) == "speaking" and getattr(ev, "new_state", None) == "listening":
                    quiet_at["ts"] = event_ts(ev)
            except Exception as exc:
                logger.warning("user_state_changed: %s", exc)

        def _on_agent_state(ev) -> None:
            try:
                _mark_speech(getattr(ev, "old_state", None), getattr(ev, "new_state", None), "agent")
                if getattr(ev, "new_state", None) == "speaking":
                    asyncio.create_task(_log("info", "Jake speaking"))
                agent.notify_agent_state(str(getattr(ev, "new_state", "") or ""))
                if getattr(ev, "new_state", None) == "speaking" and quiet_at["ts"] is not None:
                    record_turn_gap(quiet_at["ts"], event_ts(ev))
                    quiet_at["ts"] = None
            except Exception as exc:
                logger.warning("agent_state_changed: %s", exc)

        def _item_text(item: Any) -> str:
            text = getattr(item, "text_content", None) or getattr(item, "textContent", None) or ""
            if text:
                return str(text)
            parts: list[str] = []
            for content in getattr(item, "content", None) or []:
                if isinstance(content, str):
                    parts.append(content)
                    continue
                snippet = getattr(content, "transcript", None) or getattr(content, "text", None)
                if snippet:
                    parts.append(str(snippet))
            return " ".join(parts)

        def _on_conversation_item(ev) -> None:
            try:
                item = getattr(ev, "item", ev)
                role = str(getattr(item, "role", "") or "").lower()
                speaker = "Jake" if role in ("assistant", "agent", "model") else "Lead"
                text = _item_text(item)
                if speaker == "Lead":
                    if _looks_like_lead_hangup(text) or (
                        getattr(agent, "_booked_at", None) and _looks_like_lead_done(text)
                    ):
                        outcome = "booked" if getattr(agent, "_booked_at", None) else "disconnected"
                        agent.arm_hangup_watchdog(0.8, outcome, "lead asked to hang up", replace=True)
                    return
                agent.append_turn(speaker, text)
                if speaker == "Jake" and _looks_like_goodbye(text) and getattr(agent, "_booked_at", None):
                    agent.arm_hangup_watchdog(
                        GOODBYE_WATCHDOG_SECONDS, "booked", "goodbye phrase watchdog", replace=False
                    )
            except Exception as exc:
                logger.warning("conversation_item_added: %s", exc)

        def _on_user_transcript(ev) -> None:
            try:
                if getattr(ev, "is_final", True) is False:
                    return
                text = getattr(ev, "transcript", "") or ""
                if text.strip():
                    logger.info("Lead heard: %s", text[:80])
                    speech["last"] = time.monotonic()
                    speech["lead_spoke"] = True
                agent.append_turn("Lead", text)
                if _looks_like_lead_hangup(text) or (
                    getattr(agent, "_booked_at", None) and _looks_like_lead_done(text)
                ):
                    outcome = "booked" if getattr(agent, "_booked_at", None) else "disconnected"
                    agent.arm_hangup_watchdog(0.8, outcome, "lead asked to hang up", replace=True)
            except Exception as exc:
                logger.warning("user_input_transcribed: %s", exc)

        def _winding_down() -> bool:
            return call_over.is_set() or bool(getattr(agent, "_ending", False) or getattr(agent, "_logged", False))

        def _on_speech_done(handle: Any) -> None:
            try:
                if getattr(handle, "interrupted", False) and not _winding_down():
                    asyncio.create_task(_log("info", "Lead interrupted Jake", f"speech={getattr(handle, 'id', '')}"))
            except Exception as exc:
                logger.warning("speech done: %s", exc)

        def _on_speech_created(ev) -> None:
            try:
                handle = getattr(ev, "speech_handle", None)
                if handle is not None and hasattr(handle, "add_done_callback"):
                    handle.add_done_callback(_on_speech_done)
            except Exception as exc:
                logger.warning("speech_created: %s", exc)

        def _on_false_interruption(ev) -> None:
            try:
                resumed = bool(getattr(ev, "resumed", False))
                msg = "False interruption — resumed" if resumed else "False interruption — not resumed"
                asyncio.create_task(_log("info", msg))
            except Exception as exc:
                logger.warning("agent_false_interruption: %s", exc)

        def _on_overlapping_speech(ev) -> None:
            # Adaptive detector verdict on speech over Jake.
            try:
                delay = float(getattr(ev, "detection_delay", 0.0) or 0.0)
                if getattr(ev, "is_interruption", False):
                    asyncio.create_task(_log("info", "Barge-in detected", f"detection_delay={delay:.2f}s"))
                elif not getattr(ev, "agent_ended", False):
                    asyncio.create_task(
                        _log("info", "Backchannel ignored — Jake kept talking", f"detection_delay={delay:.2f}s")
                    )
            except Exception as exc:
                logger.warning("overlapping_speech: %s", exc)

        def _bind_session(sess: AgentSession) -> None:
            try:
                sess.on("metrics_collected", _on_metrics)
                sess.on("user_state_changed", _on_user_state)
                sess.on("agent_state_changed", _on_agent_state)
                sess.on("conversation_item_added", _on_conversation_item)
                sess.on("user_input_transcribed", _on_user_transcript)
                sess.on("speech_created", _on_speech_created)
                sess.on("agent_false_interruption", _on_false_interruption)
                sess.on("overlapping_speech", _on_overlapping_speech)
            except Exception as exc:
                logger.warning("metrics listener skipped: %s", exc)

        async def _start_session(sess: AgentSession) -> None:
            agent.voice_session = sess
            _bind_session(sess)
            await asyncio.wait_for(
                sess.start(room=ctx.room, agent=agent, **_room_start_kwargs(telephony=bool(phone_number))),
                timeout=SESSION_START_TIMEOUT,
            )
            identity = agent.sip_identity
            rio = getattr(sess, "room_io", None)
            if identity and rio is not None and hasattr(rio, "set_participant"):
                try:
                    rio.set_participant(identity)
                    await _log("info", f"Focused SIP participant {identity}")
                except Exception as exc:
                    await _log("warning", f"set_participant: {exc}")

        async def _attach_recorder(sess: AgentSession) -> None:
            if agent.recorder is None:
                return
            try:
                await asyncio.wait_for(agent.recorder.attach_session(sess), timeout=5)
            except Exception as exc:
                await _log("warning", f"session recorder attach failed: {exc}")

        async def _mute_lead(sess: AgentSession, enabled: bool) -> None:
            inp = getattr(sess, "input", None)
            setter = getattr(inp, "set_audio_enabled", None) if inp is not None else None
            if not callable(setter):
                return
            try:
                setter(enabled)
            except Exception as exc:
                await _log("warning", f"set_audio_enabled({enabled}): {exc}")

        async def _fresh_session(reason: str) -> AgentSession:
            nonlocal session
            await _log("warning", f"Restarting Gemini session — {reason}")
            old = session
            try:
                # A failed start() leaves agent._activity set and aclose() is a
                # no-op for a never-started session; release both explicitly.
                await asyncio.wait_for(_release_session(old, agent), timeout=5)
            except Exception as exc:
                await _log("warning", f"old session close: {exc!r}")
            if getattr(agent, "_activity", None) is not None:
                agent._activity = None
            try:
                session = _make_session(system_prompt, settings)
            except Exception as exc:
                await _log("error", f"session build failed: {exc}")
                raise
            await _start_session(session)
            await _attach_recorder(session)
            return session

        agent.voice_session = session
        await _log(
            "info",
            "Waiting to start Gemini until the line is answered",
            f"{_engine_label(settings)} vad={settings.get('vad_silence_ms')}ms end={settings.get('vad_end_sensitivity')}",
        )

        sip_identity = agent.sip_identity
        if phone_number:
            trunk_id = os.getenv("OUTBOUND_TRUNK_ID", "")
            if not trunk_id:
                await _log("error", "OUTBOUND_TRUNK_ID not set — cannot place outbound call")
                ctx.shutdown("missing trunk id")
                return
            await _log("info", f"Dialing {phone_number} via SIP trunk {trunk_id}")
            sip_in_progress = True
            try:
                from google.protobuf.duration_pb2 import Duration

                await ctx.api.sip.create_sip_participant(
                    api.CreateSIPParticipantRequest(
                        room_name=ctx.room.name,
                        sip_trunk_id=trunk_id,
                        sip_call_to=phone_number,
                        participant_identity=sip_identity,
                        wait_until_answered=True,
                        ringing_timeout=Duration(seconds=40),
                    )
                )
            except Exception as exc:
                await _log("error", f"SIP dial FAILED for {phone_number}: {exc}")
                outcome = "failed"
                retryable = False
                try:
                    reason = str(exc)
                    lowered = reason.lower()
                    retryable = any(
                        token in lowered
                        for token in ("408", "480", "486", "503", "resource_exhausted", "timed out", "timeout")
                    ) or "480" in reason
                    outcome = "no_answer" if retryable else "failed"
                    await log_call(
                        phone_number,
                        lead_name,
                        outcome,
                        reason[:500],
                        0,
                        "",
                        room=ctx.room.name,
                        call_task_id=call_task_id,
                    )
                    if agent:
                        agent._logged = True
                except Exception:
                    pass
                sip_in_progress = False
                if retryable:
                    await _request_redial()
                ctx.shutdown("sip dial failed")
                return
            finally:
                sip_in_progress = False
            answered = True
            await _log("info", f"Call ANSWERED — {phone_number}")
            try:
                await ctx.wait_for_participant(identity=sip_identity)
            except Exception as exc:
                await _log("warning", f"wait_for_participant: {exc}")
        else:
            await _log("info", "Sandbox — waiting for browser")
            try:
                await ctx.wait_for_participant()
            except Exception as exc:
                await _log("warning", f"wait_for_participant: {exc}")
            answered = True

        setup_in_progress = False

        opening = opening_line(
            settings.get("persona_name") or "Jake",
            business_name,
            service_type,
            language=str(settings.get("language") or "en-US"),
            custom_opener=call_opener or None,
        )

        async def _report_gate(gate: str, heard: bool) -> None:
            if not heard or not worker_configured():
                return
            try:
                await worker_request(
                    "POST",
                    "/internal/gates",
                    {"gate": gate, "room": ctx.room.name, "jake_voiced": True},
                )
            except Exception as exc:
                await _log("warning", f"gate {gate} report failed: {exc}")

        async def _jake_heard() -> bool:
            rec = agent.recorder
            if rec is None:
                return False
            await asyncio.sleep(0.4)
            return bool(rec.jake_voiced())

        async def _speak_opening() -> bool:
            spoken = False
            started = time.time()
            try:
                spoken = await asyncio.wait_for(
                    agent.speak_text(opening, interruptible_after=OPENER_GRACE_SECONDS),
                    timeout=OPENING_SAY_TIMEOUT,
                )
            except Exception as exc:
                await _log("warning", f"opening say error: {exc}")
            finally:
                await _mute_lead(session, True)
            heard = await _jake_heard()
            if spoken and heard:
                if not any(line.startswith("Jake:") for line in agent._turns):
                    agent.append_turn("Jake", opening)
                await _log("info", f"Opening spoken ({time.time() - started:.1f}s)")
                await _report_gate("bn_hello" if _is_bangla(settings) else "en_hello", True)
                return True
            # speak_text() can also return True after 0.8 s with no "speaking"
            # state at all; only count it when the agent really played audio.
            if spoken and agent.audio_started.is_set():
                # Audio went out (agent state hit "speaking"); only the tap missed it.
                if not any(line.startswith("Jake:") for line in agent._turns):
                    agent.append_turn("Jake", opening)
                await _log("warning", "Opening played but the recorder caught no Jake audio")
                return True
            await _log("warning", "Opening say failed — Jake may be silent")
            return False

        async def _bring_up(fresh: bool, reason: str) -> bool:
            """Start (or restart) the session and play the opener.

            True once Jake has played audio. False if he is not audible within
            OPENER_DEADLINE_SECONDS, the start failed, or the call ended meanwhile.
            """
            agent.audio_started.clear()

            async def _run() -> bool:
                if fresh:
                    await _fresh_session(reason)
                else:
                    try:
                        await _start_session(session)
                    except Exception as exc:
                        await _log("warning", f"Gemini start failed: {exc}")
                        raise
                await _log(
                    "info",
                    f"Agent session started {_engine_label(settings)}",
                    (
                        f"vad={settings.get('vad_silence_ms')}ms "
                        f"end={settings.get('vad_end_sensitivity')} min_silence={_vad_min_silence(settings):.2f}s "
                        f"{_turns_label(settings)} "
                        f"think={os.getenv('GEMINI_THINKING_LEVEL') or 'n/a'}"
                    ),
                )
                await _attach_recorder(session)
                return await _speak_opening()

            run = asyncio.create_task(_run())
            voiced = asyncio.create_task(agent.audio_started.wait())
            over = asyncio.create_task(call_over.wait())
            try:
                await asyncio.wait({run, voiced, over}, timeout=OPENER_DEADLINE_SECONDS, return_when=asyncio.FIRST_COMPLETED)
                if not run.done() and agent.audio_started.is_set() and not call_over.is_set():
                    # Jake is audible: let the opener finish (bounded by OPENING_SAY_TIMEOUT).
                    await asyncio.wait({run, over}, return_when=asyncio.FIRST_COMPLETED)
                if call_over.is_set():
                    return False
                if run.done():
                    try:
                        return bool(run.result())
                    except Exception as exc:
                        if fresh:
                            await _log("error", f"Gemini restart failed: {exc!r}")
                        return False
                await _log("warning", f"Jake not audible {OPENER_DEADLINE_SECONDS:.0f}s after start")
                return False
            finally:
                for t in (voiced, over):
                    t.cancel()
                if not run.done():
                    run.cancel()
                    try:
                        await run
                    except (asyncio.CancelledError, Exception):
                        pass

        jake_spoke = await _bring_up(False, "")
        if not jake_spoke and end_task is None and not call_over.is_set():
            await _log("warning", "Jake silent after answer — retrying once with a fresh session")
            jake_spoke = await _bring_up(True, "opener did not play")
        if not jake_spoke:
            if end_task is None and not call_over.is_set():
                await _log("error", "Jake could not speak after one retry — hanging up")
                _request_end("failed", "agent could not speak")
            if end_task is not None:
                try:
                    await asyncio.shield(end_task)
                except Exception:
                    pass
            return

        if not hello_test:
            dead_air_task = asyncio.create_task(_dead_air_watch())

        if hello_test:
            await _log("info", f"Hello test — listening {HELLO_TEST_LISTEN_SECONDS}s then hangup")
            await asyncio.sleep(HELLO_TEST_LISTEN_SECONDS)
            await persist_call_result(
                agent,
                phone_number=phone_number,
                lead_name=lead_name,
                outcome="disconnected",
                reason="hello test",
                room=ctx.room.name,
                call_task_id=call_task_id,
                flush=_flush_recordings,
            )
            try:
                await ctx.room.disconnect()
            except Exception:
                pass
            ctx.shutdown("hello test")
            return

        disconnect_event = asyncio.Event()

        def _on_disconnected(*_args) -> None:
            disconnect_event.set()

        def _on_metadata(*args) -> None:
            raw = args[-1] if args else getattr(ctx.room, "metadata", None)
            if _metadata_operator_drop(raw) or _room_operator_drop(ctx.room):
                _mark_operator_drop()

        ctx.room.on("disconnected", _on_disconnected)
        try:
            ctx.room.on("room_metadata_changed", _on_metadata)
        except Exception:
            pass

        async def _poll_operator_drop() -> None:
            while not disconnect_event.is_set() and not operator_drop_event.is_set():
                if _room_operator_drop(ctx.room):
                    _mark_operator_drop()
                    return
                await asyncio.sleep(0.4)

        disc_task = asyncio.create_task(disconnect_event.wait())
        drop_task = asyncio.create_task(operator_drop_event.wait())
        poll_task = asyncio.create_task(_poll_operator_drop())
        over_task = asyncio.create_task(call_over.wait())
        try:
            done, pending = await asyncio.wait(
                {disc_task, drop_task, poll_task, over_task},
                timeout=3600,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                await _log("warning", "Call reached 1-hour safety timeout")
        finally:
            for task in (disc_task, drop_task, poll_task, over_task):
                if not task.done():
                    task.cancel()
        dropped = (operator_dropped or _room_operator_drop(ctx.room)) and end_task is None
        if end_task is not None:
            # Lead drop / SIP hangup / dead air / solo room already logged and
            # tore down the call; wait for its upload.
            try:
                await asyncio.shield(end_task)
            except Exception:
                pass
        else:
            if dropped:
                await _log("info", "Operator dropped — saving tape")
                await _interrupt_speech()
                await asyncio.sleep(OPERATOR_DROP_DRAIN_SECONDS)
            await _log("info", "Session ending")
            # Persist transcript before slow R2 upload / aclose — entrypoint cancel
            # was leaving call_logs stuck on reason=dialing with empty transcript.
            await persist_call_result(
                agent,
                phone_number=phone_number,
                lead_name=lead_name,
                outcome="operator_dropped" if dropped else "disconnected",
                reason="operator dropped the room" if dropped else _end_reason("remote hangup or session end"),
                room=ctx.room.name,
                call_task_id=call_task_id,
                flush=_flush_recordings,
            )
        heard = bool(agent.recorder and agent.recorder.jake_voiced())
        if heard and getattr(agent, "_booked_at", None) and not _is_bangla(settings):
            await _report_gate("en_booking", True)
        if dropped:
            try:
                await ctx.room.disconnect()
            except Exception:
                pass
            try:
                ctx.shutdown("operator drop")
            except Exception:
                pass
        if solo_killed and not had_remote and not dropped:
            await _request_redial()
        try:
            await asyncio.wait_for(session.aclose(), timeout=8)
        except Exception:
            try:
                session.shutdown(drain=True)
            except Exception:
                pass
    finally:
        for watcher in (solo_task, dead_air_task):
            if watcher is None:
                continue
            watcher.cancel()
            try:
                await watcher
            except (asyncio.CancelledError, Exception):
                pass
        await _drain_logs()


def _worker_options() -> agents.WorkerOptions:
    kwargs: dict = {
        "entrypoint_fnc": entrypoint,
        "agent_name": AGENT_NAME,
        "num_idle_processes": 0,
    }
    try:
        from livekit.agents import JobExecutorType

        kwargs["job_executor_type"] = JobExecutorType.THREAD
    except Exception:
        pass
    return agents.WorkerOptions(**_filter_kwargs(agents.WorkerOptions, kwargs))


if __name__ == "__main__":
    init_db()
    agents.cli.run_app(_worker_options())
