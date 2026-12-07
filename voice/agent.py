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
from prompts import MISSING_PROFILE_FACTS, build_prompt, format_company_facts, opening_line
from settings import fetch_profile, fetch_prompt_template, fetch_settings
from recorder import CallRecorder
from tools import GOODBYE_WATCHDOG_SECONDS, LEAD_HANGUP_MARKERS, BookingAgent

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
FINAL_LOG_TIMEOUT_SECONDS = 15.0
RECORDING_UPLOAD_TIMEOUT_SECONDS = 20.0
GCP_JSON_PATH = "/tmp/neocortex-gcp.json"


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


async def _log(level: str, msg: str, detail: str = "") -> None:
    if level == "info":
        logger.info(msg)
    elif level == "warning":
        logger.warning(msg)
    else:
        logger.error(msg)
    try:
        await log_error("agent", msg, detail, level)
    except Exception:
        pass


async def _shielded(coro: Any, timeout: float) -> Any:
    """Await `coro` so that cancelling the caller does not cancel it.

    The work runs in its own task bounded by `timeout`; if the entrypoint is
    cancelled mid-await, the task still finishes (or times out) on its own.
    """
    task = asyncio.ensure_future(asyncio.wait_for(coro, timeout))
    return await asyncio.shield(task)


async def persist_call_result(
    agent: Any,
    *,
    phone_number: Optional[str],
    lead_name: Optional[str],
    outcome: str,
    reason: str,
    room: str,
    call_task_id: str = "",
    flush: Any = None,
) -> bool:
    """Write the final call_logs row, then upload recordings.

    The log goes first: the recording upload can take a minute, and an
    entrypoint cancellation during it used to leave call_logs stuck on
    reason=dialing. Both steps are shielded from cancellation and bounded by a
    timeout. `_logged` is set as soon as the log lands, before the upload.
    Returns True when this call wrote the log.
    """
    wrote = False
    if agent is not None and not getattr(agent, "_logged", False):
        duration = int(time.time() - agent._call_start_time)

        async def _write() -> None:
            await log_call(
                phone_number or "unknown",
                lead_name,
                outcome,
                reason,
                duration,
                agent.logged_transcript(),
                room=room,
                call_task_id=call_task_id,
            )
            agent._logged = True

        try:
            await _shielded(_write(), FINAL_LOG_TIMEOUT_SECONDS)
            wrote = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await _log("warning", f"final call log failed ({outcome}): {exc}")
    if flush is not None:
        try:
            await _shielded(flush(), RECORDING_UPLOAD_TIMEOUT_SECONDS + 5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await _log("warning", f"recording flush failed: {exc}")
    return wrote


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


def _pipeline_label(settings: dict[str, Any]) -> str:
    if _is_bangla(settings):
        return "stt=chirp tts=google-bn"
    return "stt=deepgram tts=cartesia"


def _session_turn_kwargs() -> dict[str, Any]:
    """Bias LiveKit toward sub-second replies after the lead stops talking."""
    turn_handling = {
        "endpointing": {"min_delay": 0.2, "max_delay": 1.2},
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


def _make_session(_system_prompt: str, settings: dict[str, Any]) -> AgentSession:
    return AgentSession(
        stt=_build_stt(settings),
        llm=_build_llm(),
        tts=_build_tts(settings),
        vad=_build_vad(settings),
        **_session_turn_kwargs(),
    )


def _build_vad(settings: dict[str, Any]):
    silence_ms = int(settings.get("vad_silence_ms") or 400)
    prefix_ms = int(settings.get("vad_prefix_padding_ms") or 200)
    end_name = str(settings.get("vad_end_sensitivity") or "HIGH").upper()
    min_silence = max(0.2, silence_ms / 1000.0)
    if end_name != "LOW":
        min_silence = max(0.2, min_silence * 0.5)
    kwargs = {
        "min_silence_duration": min_silence,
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
    extra: dict = {}
    try:
        from livekit.agents import RoomInputOptions, RoomOutputOptions
        from livekit.plugins import noise_cancellation

        extra["room_input_options"] = RoomInputOptions(
            noise_cancellation=noise_cancellation.BVCTelephony() if telephony else noise_cancellation.BVC(),
        )
        try:
            extra["room_output_options"] = RoomOutputOptions(audio_enabled=True)
        except TypeError:
            extra["room_output_options"] = RoomOutputOptions()
        return extra
    except Exception:
        pass
    try:
        from livekit.agents import room_io

        extra["room_options"] = room_io.RoomOptions(
            audio_input=True,
            audio_output=True,
        )
        return extra
    except Exception:
        return extra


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
        except Exception as exc:
            await _log("warning", f"recorder upload failed: {exc}")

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

    async def _solo_watch() -> None:
        nonlocal had_remote, solo_killed
        solo_since: float | None = None
        while True:
            await asyncio.sleep(1)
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
            if solo_since is None:
                solo_since = time.time()
                continue
            if time.time() - solo_since < SOLO_SECONDS:
                continue
            if agent and getattr(agent, "_logged", False):
                return
            solo_killed = True
            outcome = "abandoned" if had_remote else "no_answer"
            await _log("warning", f"Solo room timeout — {outcome}")
            # Log before the (slow) recording upload, like the disconnect path.
            await persist_call_result(
                agent,
                phone_number=phone_number,
                lead_name=lead_name,
                outcome=outcome,
                reason=_end_reason("solo room after 10s"),
                room=ctx.room.name,
                call_task_id=call_task_id,
                flush=_flush_recordings,
            )
            try:
                await ctx.room.disconnect()
            except Exception:
                pass
            try:
                ctx.shutdown("solo room")
            except Exception:
                pass
            return

    try:
        await ctx.connect()
        await _log("info", f"Connected to LiveKit room: {ctx.room.name}")
        solo_task = asyncio.create_task(_solo_watch())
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
        template = custom_prompt or await fetch_prompt_template()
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
                if getattr(ev, "new_state", None) == "speaking":
                    asyncio.create_task(_log("info", "Lead speaking"))
                if getattr(ev, "old_state", None) == "speaking" and getattr(ev, "new_state", None) == "listening":
                    quiet_at["ts"] = event_ts(ev)
            except Exception as exc:
                logger.warning("user_state_changed: %s", exc)

        def _on_agent_state(ev) -> None:
            try:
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
                agent.append_turn("Lead", text)
                if _looks_like_lead_hangup(text) or (
                    getattr(agent, "_booked_at", None) and _looks_like_lead_done(text)
                ):
                    outcome = "booked" if getattr(agent, "_booked_at", None) else "disconnected"
                    agent.arm_hangup_watchdog(0.8, outcome, "lead asked to hang up", replace=True)
            except Exception as exc:
                logger.warning("user_input_transcribed: %s", exc)

        def _bind_session(sess: AgentSession) -> None:
            try:
                sess.on("metrics_collected", _on_metrics)
                sess.on("user_state_changed", _on_user_state)
                sess.on("agent_state_changed", _on_agent_state)
                sess.on("conversation_item_added", _on_conversation_item)
                sess.on("user_input_transcribed", _on_user_transcript)
            except Exception as exc:
                logger.warning("metrics listener skipped: %s", exc)

        async def _close_session(sess: Optional[AgentSession]) -> None:
            if sess is None:
                return
            for name in ("aclose", "shutdown"):
                closer = getattr(sess, name, None)
                if closer is None:
                    continue
                try:
                    result = closer() if name == "aclose" else closer()
                    if asyncio.iscoroutine(result):
                        await result
                    return
                except Exception:
                    continue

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
                await asyncio.wait_for(_close_session(old), timeout=5)
            except Exception as exc:
                await _log("warning", f"old session close: {exc}")
            try:
                session = _make_session(system_prompt, settings)
            except Exception as exc:
                await _log("error", f"session build failed: {exc}")
                raise
            await _start_session(session)
            await _attach_recorder(session)
            return session

        _bind_session(session)
        agent.voice_session = session
        await _log(
            "info",
            "Waiting to start Gemini until the line is answered",
            f"voice={settings.get('voice')} vad={settings.get('vad_silence_ms')}ms end={settings.get('vad_end_sensitivity')} {_pipeline_label(settings)}",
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

        setup_in_progress = False

        try:
            await _start_session(session)
        except Exception as exc:
            await _log("warning", f"Gemini start failed: {exc}")
            try:
                await _fresh_session("start failed")
            except Exception as exc2:
                await _log("error", f"Gemini restart failed: {exc2}")
        await _log(
            "info",
            "Agent session started",
            (
                f"voice={settings.get('voice')} vad={settings.get('vad_silence_ms')}ms "
                f"end={settings.get('vad_end_sensitivity')} {_pipeline_label(settings)} "
                f"llm={os.getenv('GEMINI_LLM_MODEL') or 'gemini-3.5-flash-lite'} "
                f"think={os.getenv('GEMINI_THINKING_LEVEL') or 'n/a'}"
            ),
        )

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

        async def _speak_opening() -> None:
            spoken = False
            started = time.time()
            try:
                spoken = await asyncio.wait_for(
                    agent.speak_text(opening, allow_interruptions=False),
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
            else:
                await _log("warning", "Opening say failed — Jake may be silent")

        await _attach_recorder(session)
        await _speak_opening()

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
        try:
            done, pending = await asyncio.wait(
                {disc_task, drop_task, poll_task},
                timeout=3600,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not done:
                await _log("warning", "Call reached 1-hour safety timeout")
        finally:
            for task in (disc_task, drop_task, poll_task):
                if not task.done():
                    task.cancel()
        dropped = operator_dropped or _room_operator_drop(ctx.room)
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
        if solo_task is not None:
            solo_task.cancel()
            try:
                await solo_task
            except (asyncio.CancelledError, Exception):
                pass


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
