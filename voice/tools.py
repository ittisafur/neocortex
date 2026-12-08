from __future__ import annotations

import asyncio
import logging
# Aliased: book_appointment/check_availability take an LLM-facing `time`
# argument, which would shadow a bare `time` module inside those methods.
import time as _time
from typing import Any, Optional

from livekit import agents
from livekit.agents import Agent, function_tool

from db import check_slot, get_next_available, insert_appointment, log_call, log_error
from api_client import TOOL_TIMEOUT_SECONDS, worker_configured, worker_request
from knowledge import NO_COMPANY_INFO
from prompts import opening_line

logger = logging.getLogger("neocortex-tools")

HANGUP_LINE = "I'm hanging up now, thanks."
BOOK_WATCHDOG_SECONDS = 8.0
GOODBYE_WATCHDOG_SECONDS = 1.5
LEAD_HANGUP_MARKERS = (
    "hang up",
    "hangup",
    "you can hang",
    "you can cut",
    "cut off",
)


# Spoken when a tool's Worker call fails or exceeds TOOL_TIMEOUT_SECONDS. The
# tool returns it to the model as an instruction, so Jake says it in his own
# voice (realtime has no TTS for say()) instead of going quiet.
TOOL_TROUBLE_LINE = "I'm having trouble pulling that up right now."
AVAILABILITY_FALLBACK = (
    f'The calendar did not answer. Say: "{TOOL_TROUBLE_LINE}" Then ask once whether a different '
    "day or time works, or whether they'd like a quick follow-up instead. "
    "Do not say any slot is free or booked."
)
BOOKING_FALLBACK = (
    f'The booking did not save. Say: "{TOOL_TROUBLE_LINE}" Do not say it is booked or confirmed. '
    "Offer a quick follow-up to lock the time in; if they agree, call end_call(outcome='callback_requested')."
)

FINAL_LOG_TIMEOUT_SECONDS = 15.0
# Uploads run concurrently (recorder.UPLOAD_REQUEST_TIMEOUT_SECONDS each).
RECORDING_UPLOAD_TIMEOUT_SECONDS = 30.0


async def _warn(msg: str) -> None:
    logger.warning(msg)
    try:
        await log_error("agent", msg, "", "warning")
    except Exception:
        pass


def _warn_later(msg: str) -> None:
    """Ship a warning without making the lead wait on the Worker round trip."""
    logger.warning(msg)
    try:
        asyncio.get_running_loop().create_task(_ship_warning(msg))
    except RuntimeError:
        pass


async def _ship_warning(msg: str) -> None:
    try:
        await asyncio.wait_for(log_error("agent", msg, "", "warning"), timeout=10)
    except Exception:
        pass


def is_realtime_session(session: Any) -> bool:
    """True when the session runs a speech-to-speech model (no TTS for say())."""
    try:
        from livekit.agents import llm as lk_llm

        return isinstance(getattr(session, "llm", None), lk_llm.RealtimeModel)
    except Exception:
        return False


def verbatim_instructions(text: str) -> str:
    return f'Say exactly this, word for word, and nothing else: "{text}"'


def server_owns_turns(session: Any) -> bool:
    """True when the realtime model keeps its own server-side turn detection.

    Gemini Live through LiveKit Inference does; the framework then refuses
    allow_interruptions=False (it warns and plays the line interruptible).
    """
    caps = getattr(getattr(session, "llm", None), "capabilities", None)
    return getattr(caps, "turn_detection", False) is True


def speak_line(session: Any, text: str, interruptible: bool = True) -> Any:
    """Speak a fixed line on either engine and return its SpeechHandle.

    The pipeline reads it through TTS with say(). A realtime model has no TTS,
    so it is asked to say the line verbatim with generate_reply(); tool calls
    are off for that reply. When the model owns turn-taking (Gemini) the line
    is always interruptible, so allow_interruptions is left out.
    """
    if is_realtime_session(session):
        kwargs: dict[str, Any] = {
            "instructions": verbatim_instructions(text),
            "tool_choice": "none",
        }
        if not server_owns_turns(session):
            kwargs["allow_interruptions"] = interruptible
        return session.generate_reply(**kwargs)
    return session.say(text, allow_interruptions=interruptible)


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
        duration = int(_time.time() - agent._call_start_time)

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
            await _warn(f"final call log failed ({outcome}): {exc}")
    if flush is not None:
        try:
            await _shielded(flush(), RECORDING_UPLOAD_TIMEOUT_SECONDS + 5)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await _warn(f"recording flush failed: {exc}")
    return wrote


class BookingAgent(Agent):
    """Voice agent with the booking, knowledge and end-call tools attached as methods."""

    def __init__(
        self,
        instructions: str,
        ctx: agents.JobContext,
        phone_number: Optional[str] = None,
        lead_name: Optional[str] = None,
        market: str = "us",
        language: str = "en-US",
        profile_id: str = "",
        call_task_id: str = "",
    ) -> None:
        super().__init__(instructions=instructions)
        self.job_ctx = ctx
        self.phone_number = phone_number
        self.lead_name = lead_name
        self.market = market or "us"
        self.language = language or "en-US"
        self.profile_id = profile_id or ""
        self.call_task_id = call_task_id or ""
        self.voice_session: Any = None
        self._call_start_time = _time.time()
        self._logged = False
        self._ending = False
        self._booked_at: float | None = None
        self._hangup_task: Optional[asyncio.Task] = None
        self._turns: list[str] = []
        self.sip_identity: Optional[str] = None
        self.recorder: Any = None
        self.room_name: str = ""
        self.audio_started = asyncio.Event()
        self.audio_idle = asyncio.Event()
        self.audio_idle.set()

    def notify_agent_state(self, new_state: str) -> None:
        if new_state == "speaking":
            self.audio_idle.clear()
            self.audio_started.set()
        else:
            self.audio_idle.set()

    def append_turn(self, speaker: str, text: str) -> None:
        cleaned = " ".join((text or "").split())
        if not cleaned:
            return
        line = f"{speaker}: {cleaned}"
        if speaker != "Lead":
            # Echo artifacts: the same Jake line can be reported again after an
            # interleaved Lead turn, so compare against the last line from
            # this speaker, not just the previous line.
            prefix = f"{speaker}: "
            last_same = next((t for t in reversed(self._turns) if t.startswith(prefix)), None)
            if last_same == line:
                return
        self._turns.append(line)

    def transcript_text(self) -> str:
        return "\n".join(self._turns)

    def logged_transcript(self) -> str:
        rec = self.recorder
        if rec is not None:
            merged = rec.merged_transcript(self.transcript_text())
            if merged:
                return merged
        return self.transcript_text()

    def arm_hangup_watchdog(self, delay: float, outcome: str, reason: str, *, replace: bool = False) -> None:
        if self._logged or self._ending:
            return
        if self._hangup_task and not self._hangup_task.done():
            if not replace:
                return
            self._hangup_task.cancel()

        async def _run() -> None:
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return
            if self._logged or self._ending:
                return
            final = outcome
            if self._booked_at and outcome in ("disconnected", "abandoned"):
                final = "booked"
            await self.finish_call(final, reason)

        self._hangup_task = asyncio.create_task(_run())

    async def speak_text(
        self,
        text: str,
        *,
        allow_interruptions: bool = True,
        interruptible_after: float | None = None,
    ) -> bool:
        """Speak `text` and wait for playout. True once audio really played.

        With `interruptible_after`, the line starts uninterruptible and opens to
        barge-in that many seconds after its audio starts (line noise at pickup
        cannot cut the opener, a real "who is this?" a moment later can).
        """
        session = self.voice_session
        spoken = (text or "").strip()
        if session is None or not spoken:
            return False
        self.audio_started.clear()
        t0 = _time.time()
        handle = None
        grace: Optional[asyncio.Task] = None
        try:
            handle = speak_line(session, spoken, allow_interruptions and interruptible_after is None)
            if asyncio.iscoroutine(handle):
                handle = await handle
            if allow_interruptions and interruptible_after is not None:
                grace = asyncio.create_task(self._open_to_barge_in(handle, interruptible_after))
            await _wait_playout(handle)
        except Exception as exc:
            logger.warning("speak_line failed: %s", exc)
            return False
        finally:
            if grace is not None and not grace.done():
                grace.cancel()
        elapsed = _time.time() - t0
        err = _speech_error(handle)
        if err is not None:
            logger.warning("speak_line error after %.2fs: %s", elapsed, err)
            return False
        if self.audio_started.is_set():
            try:
                await asyncio.wait_for(self.audio_idle.wait(), timeout=10.0)
            except asyncio.TimeoutError:
                pass
            return True
        if elapsed >= 0.8:
            logger.info("speak_line finished in %.2fs without speaking state", elapsed)
            return True
        logger.warning("speak_line too fast (%.2fs) — no audio", elapsed)
        return False

    async def _open_to_barge_in(self, handle: Any, delay: float) -> None:
        """Flip a playing SpeechHandle to interruptible `delay` s after audio starts."""
        await self.audio_started.wait()
        await asyncio.sleep(max(0.0, delay))
        try:
            handle.allow_interruptions = True
            logger.info("opener open to barge-in after %.1fs", delay)
        except Exception as exc:
            logger.warning("allow_interruptions flip failed: %s", exc)

    async def _speak_goodbye(self) -> None:
        await self.speak_text(HANGUP_LINE, allow_interruptions=False)

    async def _disconnect(self, reason: str = "end_call") -> None:
        room = getattr(self.job_ctx, "room", None)
        identity = self.sip_identity
        if room is not None and identity:
            try:
                from livekit import api

                await self.job_ctx.api.room.remove_participant(
                    api.RoomParticipantIdentity(room=room.name, identity=identity)
                )
            except Exception as exc:
                logger.warning("remove SIP participant failed: %s", exc)
        try:
            await self.job_ctx.room.disconnect()
        except Exception:
            pass
        session = self.voice_session
        if session is not None:
            try:
                session.shutdown()
            except Exception:
                try:
                    session.shutdown(drain=True)
                except Exception:
                    pass
        try:
            self.job_ctx.shutdown(reason)
        except Exception:
            pass

    async def _flush_recorder(self) -> None:
        try:
            uploaded = await asyncio.wait_for(
                self.recorder.flush_and_upload(), timeout=RECORDING_UPLOAD_TIMEOUT_SECONDS
            )
            logger.info("uploaded %s recording files", uploaded)
            errors = list(getattr(self.recorder, "upload_errors", None) or [])
            if errors:
                await _warn(f"recorder upload failed: {'; '.join(errors)}"[:500])
        except asyncio.TimeoutError:
            await _warn(f"recorder upload failed: timed out after {RECORDING_UPLOAD_TIMEOUT_SECONDS:.0f}s")
        except Exception as exc:
            await _warn(f"recorder upload failed: {exc!r}"[:500])

    async def finish_call(self, outcome: str, reason: str = "") -> str:
        """Speak the hangup line once, log the transcript, then leave the room."""
        if self._ending or self._logged:
            return "Call ended."
        self._ending = True
        if self._booked_at and outcome in ("disconnected", "abandoned"):
            outcome = "booked"
        await self._speak_goodbye()
        self.append_turn("Jake", HANGUP_LINE)
        # Log first (shielded, time-limited), then upload recordings: the
        # upload can take a minute and a cancelled job used to lose the log.
        await persist_call_result(
            self,
            phone_number=self.phone_number,
            lead_name=self.lead_name,
            outcome=outcome,
            reason=reason,
            room=self.room_name,
            call_task_id=getattr(self, "call_task_id", "") or "",
            flush=self._flush_recorder if self.recorder is not None else None,
        )
        if (
            outcome == "booked"
            and self.recorder is not None
            and self.recorder.jake_voiced()
            and not str(getattr(self, "language", "en-US") or "").lower().startswith("bn")
        ):
            try:
                if worker_configured():
                    await worker_request(
                        "POST",
                        "/internal/gates",
                        {"gate": "en_booking", "room": self.room_name or "", "jake_voiced": True},
                    )
            except Exception as exc:
                logger.warning("en_booking gate failed: %s", exc)
        await self._disconnect()
        return "Call ended."

    @function_tool
    async def check_availability(self, date: str, time: str, timezone: str = "") -> str:
        """Check whether a date/time slot is free. date=YYYY-MM-DD, time=HH:MM 24h.
        timezone is whatever zone the prompt locked (IANA like Asia/Dhaka, or a named zone).
        Call this BEFORE confirming any slot with the lead.
        In the same turn, say a short lead-in out loud first ("One sec, let me check."), then call this."""

        async def _lookup() -> str:
            if await check_slot(date, time):
                zone = f" {timezone}" if timezone else ""
                return f"available{zone}"
            next_slot = await get_next_available(date, time, timezone, getattr(self, "market", "us"))
            return f"unavailable: next available slot is {next_slot}"

        try:
            return await asyncio.wait_for(_lookup(), timeout=TOOL_TIMEOUT_SECONDS)
        except Exception as exc:
            _warn_later(f"check_availability failed: {exc!r}"[:300])
            return AVAILABILITY_FALLBACK

    @function_tool
    async def book_appointment(
        self,
        name: str,
        date: str,
        time: str,
        service: str,
        phone: str = "",
        timezone: str = "",
    ) -> str:
        """Book after the lead verbally confirms date, time, and service.
        Pass timezone as whatever IANA or label the prompt locked.
        Omit phone when the lead confirms the number you dialled; the tool uses that number.
        Only pass phone if they give a different callback number with country code.
        In the same turn, say a short lead-in out loud first ("Okay, locking that in."), then call this."""
        resolved = (phone or "").strip() or (self.phone_number or "").strip()
        if not resolved:
            return "Need a phone number — confirm the dialled number or ask once for a callback number."
        try:
            booking_id = await asyncio.wait_for(
                insert_appointment(name, resolved, date, time, service, timezone),
                timeout=TOOL_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            _warn_later(f"book_appointment failed: {exc!r}"[:300])
            return BOOKING_FALLBACK
        self._booked_at = _time.time()
        self.arm_hangup_watchdog(BOOK_WATCHDOG_SECONDS, "booked", "booked watchdog", replace=True)
        zone = f" {timezone}" if timezone else ""
        return f"Confirmed. Booking ID {booking_id}. {date} at {time}{zone} for {service}."

    @function_tool
    async def search_company_knowledge(self, question: str) -> str:
        """Look up approved brochure or PDF snippets for this company. Use for details not in company facts. Returns snippet text only.
        In the same turn, say a short lead-in out loud first ("Good question, let me look."), then call this."""
        profile_id = str(getattr(self, "profile_id", "") or "").strip()
        query = (question or "").strip()
        if not profile_id or not query or not worker_configured():
            return NO_COMPANY_INFO
        try:
            data = await worker_request(
                "POST",
                "/internal/knowledge/search",
                {"profile_id": profile_id, "question": query},
                timeout=1.5,
            )
            text = data.get("text") if isinstance(data, dict) else data
            cleaned = str(text or "").strip()
            return cleaned or NO_COMPANY_INFO
        except Exception:
            return NO_COMPANY_INFO

    @function_tool
    async def end_call(self, outcome: str, reason: str = "") -> str:
        """End the call and log the outcome. ALWAYS call this before hanging up.
        Do not speak a goodbye — this tool says it once. outcome: booked | not_interested | wrong_number | voicemail | no_answer | callback_requested"""
        return await self.finish_call(outcome, reason)


def _speech_error(handle: Any) -> Any:
    fn = getattr(handle, "exception", None)
    if not callable(fn):
        return None
    try:
        return fn()
    except Exception:
        return None


async def _wait_playout(handle: Any) -> None:
    if handle is None:
        return
    if asyncio.iscoroutine(handle):
        handle = await handle
    if handle is None:
        return
    for name in ("wait_for_playout", "wait_if_not_interrupted"):
        wait = getattr(handle, name, None)
        if wait is None:
            continue
        result = wait()
        if asyncio.iscoroutine(result):
            await result
        return
    if asyncio.iscoroutine(handle):
        await handle
