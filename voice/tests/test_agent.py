#!/usr/bin/env python3
"""Agent-side POC tests. Run from repo root or agent/."""

from __future__ import annotations

import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

for key in (
    "WORKER_URL",
    "AGENT_API_TOKEN",
    "LIVEKIT_URL",
    "LIVEKIT_API_KEY",
    "LIVEKIT_API_SECRET",
    "GOOGLE_API_KEY",
    "GEMINI_TTS_VOICE",
    "AGENT_PERSONA",
    "GEMINI_LANGUAGE",
    "VAD_SILENCE_MS",
    "VAD_END_SENSITIVITY",
    "VAD_PREFIX_PADDING_MS",
):
    os.environ.pop(key, None)


class PromptTests(unittest.TestCase):
    def test_interpolates_lead(self):
        from prompts import build_prompt

        text = build_prompt(
            lead_name="Samira",
            business_name="Acme Studio",
            service_type="tax review",
            phone_number="+15551234567",
        )
        self.assertIn("Samira", text)
        self.assertIn("Acme Studio", text)
        self.assertIn("tax review", text)
        self.assertIn("Jake", text)
        self.assertNotIn("Priya", text)
        self.assertIn("end_call", text)
        self.assertIn("check_availability", text)
        self.assertIn("search_company_knowledge", text)
        self.assertIn("Keep answers concise", text)
        self.assertNotIn("Never exceed 25 words", text)
        self.assertIn("I don't want to guess", text)
        self.assertIn("What day works best", text)
        self.assertNotIn("Qualify once", text)
        self.assertIn("+15551234567", text)
        self.assertIn("1 555 123 4567", text)
        self.assertIn("never ask them to recite digits", text)
        self.assertIn("Got a minute?", text)
        self.assertIn("calling about", text)
        self.assertNotIn("is this Samira?", text)
        self.assertNotIn("I'm hanging up now, thanks.", text)
        self.assertIn("Do not speak a goodbye", text)
        self.assertIn("Eastern, Central, Pacific", text)
        self.assertIn("Do not ask again", text)
        self.assertIn("Speak unhurried", text)
        self.assertIn("No follow-up question", text)
        self.assertIn("Speak first", text)
        self.assertIn("Your first words must be exactly", text)
        self.assertNotIn("The system speaks the opening", text)
        self.assertNotIn("Stay silent until the lead", text)
        self.assertNotIn("Opening that already played", text)
        self.assertIn("Do not invent a day", text)
        self.assertNotIn("Speak first the instant", text)
        self.assertNotIn("Silence ~5s", text)
        self.assertIn("12-hour", text)
        self.assertIn("America/Chicago", text)

    def test_bangla_market_prompt(self):
        from prompts import build_prompt, opening_line, spoken_phone

        text = build_prompt(
            lead_name="Rahim",
            business_name="Acme Studio",
            service_type="tax review",
            phone_number="+8801700000001",
            language="bn-IN",
            market="bd",
            timezone="Asia/Dhaka",
            time_format="12h",
        )
        self.assertIn("Assalamu alaikum", text)
        self.assertIn("call kortesi", text)
        self.assertIn("Asia/Dhaka", text)
        self.assertIn("sokal 10", text)
        self.assertIn("880 17 0000 0001", text)
        self.assertNotIn("Eastern, Central, Pacific", text)
        self.assertNotIn("Silence ~5s", text)
        self.assertEqual(spoken_phone("+8801700000001"), "880 17 0000 0001")
        bn = opening_line("Jake", "Acme Studio", "demo consult", "bn-IN")
        self.assertIn("Assalamu alaikum", bn)
        self.assertIn("Acme Studio theke", bn)
        self.assertIn("Ek minit time ache?", bn)
        self.assertNotIn("Got a minute?", bn)

    def test_clock_style_24h(self):
        from prompts import build_prompt, clock_style

        self.assertEqual(clock_style("12h"), "12-hour (AM/PM)")
        self.assertEqual(clock_style("24h"), "24-hour")
        text = build_prompt(time_format="24h", market="us")
        self.assertIn("24-hour", text)
        self.assertNotIn("12-hour (AM/PM)", text)

    def test_profile_opening_never_says_our_company(self):
        from prompts import build_prompt, opening_line

        profile = {
            "name": "Acme Roofing",
            "description": "Residential roofs",
            "pricing": "$189 inspect",
            "hours": "Mon-Fri 8-6",
            "services": [{"name": "roof inspect", "description": "Full roof check"}],
            "sales_tone": "Direct and local.",
            "objection_responses": [{"objection": "Busy", "response": "Two minutes now, or tomorrow morning?"}],
        }
        text = build_prompt(
            lead_name="Samira",
            business_name="Acme Roofing",
            service_type="roof inspect",
            profile=profile,
        )
        self.assertIn("Acme Roofing", text)
        self.assertIn("Hi, this is Jake from Acme Roofing, calling about roof inspect", text)
        self.assertIn("search_company_knowledge", text)
        self.assertIn("$189 inspect", text)
        self.assertIn("Two minutes now", text)
        opening = opening_line("Jake", "Acme Roofing", "roof inspect")
        self.assertNotIn("our company", opening)
        self.assertNotIn("our service", opening)
        missing = build_prompt(persona_name="Jake")
        self.assertNotIn("from our company", missing)
        self.assertIn("No approved company profile is loaded", missing)


    def test_freelancer_profile_speaks_as_i(self):
        from prompts import build_prompt

        text = build_prompt(profile={"name": "Jane Doe Design", "kind": "freelancer"})
        self.assertIn("Seller: Jane Doe Design is an independent freelancer", text)
        self.assertIn('first-person singular ("I"', text)
        self.assertIn('Never say "we" or "our team"', text)
        self.assertIn("Follow the Seller line in company facts", text)

    def test_agency_profile_speaks_as_we(self):
        from prompts import build_prompt

        text = build_prompt(profile={"name": "Northwind Studio", "kind": "agency"})
        self.assertIn("Seller: Northwind Studio is a small agency", text)
        self.assertIn('"we", "our team"', text)
        self.assertNotIn("is an independent freelancer", text)

    def test_profile_without_kind_reads_as_freelancer(self):
        from prompts import seller_line

        self.assertIn("independent freelancer", seller_line({"name": "Legacy Co"}))
        self.assertEqual(seller_line(None), "")


class MemoryDbTests(unittest.IsolatedAsyncioTestCase):
    async def test_slot_and_booking(self):
        from datetime import datetime, timedelta

        import db
        from api_client import _MEM

        _MEM["appointments"].clear()
        _MEM["call_logs"].clear()
        day = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertTrue(await db.check_slot(day, "10:00"))
        bid = await db.insert_appointment("Alex", "+15555550123", day, "10:00", "consult")
        self.assertEqual(len(bid), 8)
        self.assertFalse(await db.check_slot(day, "10:00"))
        nxt = await db.get_next_available(day, "10:00")
        self.assertIn("at", nxt)
        await db.log_call("+15555550123", "Alex", "booked", "test", 12, "Jake: hi\nLead: hello")
        self.assertEqual(_MEM["call_logs"][0]["outcome"], "booked")
        self.assertIn("Jake: hi", _MEM["call_logs"][0]["transcript"])


class BookingFallbackTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from tools import BookingAgent
        except ImportError:
            # CI sets REQUIRE_LIVEKIT=1 so a broken install fails loudly
            # instead of silently skipping every agent test.
            if os.getenv("REQUIRE_LIVEKIT"):
                raise
            cls.BookingAgent = None
        else:
            cls.BookingAgent = BookingAgent

    async def test_book_uses_dialled_number(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        BookingAgent = self.BookingAgent
        agent = BookingAgent.__new__(BookingAgent)
        agent.phone_number = "+15551234567"
        agent.lead_name = "Sam"
        agent._logged = False
        agent._ending = False
        agent._hangup_task = None
        agent._booked_at = None
        with patch("tools.insert_appointment", new=AsyncMock(return_value="abcd1234")) as mock:
            result = await BookingAgent.book_appointment(
                agent, name="Sam", date="2026-08-16", time="10:00", service="consult"
            )
        mock.assert_awaited_once_with("Sam", "+15551234567", "2026-08-16", "10:00", "consult", "")
        self.assertIsNotNone(agent._booked_at)
        self.assertIn("abcd1234", result)

    async def test_book_prefers_explicit_phone(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        BookingAgent = self.BookingAgent
        agent = BookingAgent.__new__(BookingAgent)
        agent.phone_number = "+15551234567"
        agent._logged = False
        agent._ending = False
        agent._hangup_task = None
        agent._booked_at = None
        with patch("tools.insert_appointment", new=AsyncMock(return_value="zzzz9999")) as mock:
            await BookingAgent.book_appointment(
                agent,
                name="Sam",
                date="2026-08-16",
                time="10:00",
                service="consult",
                phone="+15559876543",
            )
        mock.assert_awaited_once_with("Sam", "+15559876543", "2026-08-16", "10:00", "consult", "")

    async def test_knowledge_timeout_and_empty(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        from knowledge import NO_COMPANY_INFO

        BookingAgent = self.BookingAgent
        agent = BookingAgent.__new__(BookingAgent)
        agent.profile_id = "profile-1"
        with patch("tools.worker_configured", return_value=True), patch(
            "tools.worker_request", new=AsyncMock(side_effect=TimeoutError())
        ):
            timed_out = await BookingAgent.search_company_knowledge(agent, "What is the warranty?")
        self.assertEqual(timed_out, NO_COMPANY_INFO)
        with patch("tools.worker_configured", return_value=True), patch(
            "tools.worker_request", new=AsyncMock(return_value={"text": ""})
        ):
            empty = await BookingAgent.search_company_knowledge(agent, "What is the warranty?")
        self.assertEqual(empty, NO_COMPANY_INFO)
        agent.profile_id = ""
        self.assertEqual(await BookingAgent.search_company_knowledge(agent, "warranty"), NO_COMPANY_INFO)

    def test_opening_line(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        from tools import opening_line

        text = opening_line("Jake", "Acme Studio", "demo consult")
        self.assertIn("Jake", text)
        self.assertIn("Acme Studio", text)
        self.assertIn("demo consult", text)
        self.assertIn("calling about", text)
        self.assertIn("Got a minute?", text)
        self.assertNotIn("AI call assistant", text)

    def test_transcript_turns(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        from tools import HANGUP_LINE

        agent = self.BookingAgent.__new__(self.BookingAgent)
        agent._turns = []
        agent.append_turn("Jake", "Hi, is this Sam?")
        agent.append_turn("Lead", "Yes")
        agent.append_turn("Jake", "Hi, is this Sam?")
        agent.append_turn("Jake", HANGUP_LINE)
        agent.append_turn("Lead", "Hello?")
        agent.append_turn("Lead", "Hello?")
        agent.append_turn("Lead", "Hello?")
        text = agent.transcript_text()
        self.assertEqual(text.count("Hi, is this Sam?"), 1)
        self.assertEqual(text.count("Lead: Hello?"), 3)
        self.assertIn("Lead: Yes", text)
        self.assertIn(HANGUP_LINE, text)


    async def test_book_confirms_and_arms_watchdog(self):
        # Regression: the LLM-facing `time` argument shadowed the time module,
        # so `time.time()` raised after the insert and the lead heard
        # "Technical issue" even though the booking was saved.
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        BookingAgent = self.BookingAgent
        agent = BookingAgent.__new__(BookingAgent)
        agent.phone_number = "+15551234567"
        agent._logged = False
        agent._ending = False
        agent._hangup_task = None
        agent._booked_at = None
        with patch("tools.insert_appointment", new=AsyncMock(return_value="BK123456")), patch.object(
            BookingAgent, "arm_hangup_watchdog"
        ) as arm:
            result = await BookingAgent.book_appointment(
                agent, name="Sam", date="2026-08-16", time="10:00", service="consult", timezone="America/Chicago"
            )
        self.assertTrue(result.startswith("Confirmed."), result)
        self.assertNotIn("Technical issue", result)
        self.assertIn("10:00 America/Chicago", result)
        self.assertIsInstance(agent._booked_at, float)
        arm.assert_called_once()

    def test_book_tool_keeps_time_argument_name(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        import inspect

        params = inspect.signature(self.BookingAgent.book_appointment).parameters
        self.assertIn("time", params)
        params = inspect.signature(self.BookingAgent.check_availability).parameters
        self.assertIn("time", params)

    def test_transcript_drops_jake_repeat_across_lead_turn(self):
        if not self.BookingAgent:
            self.skipTest("livekit-agents is not installed")
        agent = self.BookingAgent.__new__(self.BookingAgent)
        agent._turns = []
        agent.append_turn("Jake", "What day works best?")
        agent.append_turn("Lead", "Tuesday")
        agent.append_turn("Jake", "What day works best?")
        agent.append_turn("Jake", "Morning or afternoon?")
        agent.append_turn("Lead", "Tuesday")
        agent.append_turn("Jake", "What day works best?")
        self.assertEqual(
            agent._turns,
            [
                "Jake: What day works best?",
                "Lead: Tuesday",
                "Jake: Morning or afternoon?",
                "Lead: Tuesday",
                "Jake: What day works best?",
            ],
        )


class PersistCallResultTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import tools as tools_mod
        except ImportError:
            if os.getenv("REQUIRE_LIVEKIT"):
                raise
            cls.mod = None
        else:
            cls.mod = tools_mod

    def setUp(self):
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def _fake_agent(self):
        import time as _t
        from types import SimpleNamespace

        return SimpleNamespace(
            _logged=False,
            _call_start_time=_t.time() - 5,
            logged_transcript=lambda: "Jake: hi",
        )

    async def test_logs_before_flush_and_marks_logged(self):
        events: list[str] = []
        fake = self._fake_agent()

        async def fake_log(*args, **kwargs):
            events.append("log")

        async def fake_flush():
            events.append(f"flush logged={fake._logged}")

        with patch.object(self.mod, "log_call", new=fake_log):
            wrote = await self.mod.persist_call_result(
                fake,
                phone_number="+15551234567",
                lead_name="Sam",
                outcome="no_answer",
                reason="solo room after 10s",
                room="call-1",
                call_task_id="task-1",
                flush=fake_flush,
            )
        self.assertTrue(wrote)
        self.assertEqual(events, ["log", "flush logged=True"])

    async def test_passes_call_task_id(self):
        fake = self._fake_agent()
        mock = AsyncMock()
        with patch.object(self.mod, "log_call", new=mock):
            await self.mod.persist_call_result(
                fake, phone_number=None, lead_name="Sam", outcome="abandoned", reason="r", room="call-1", call_task_id="task-9"
            )
        args, kwargs = mock.call_args
        self.assertEqual(args[0], "unknown")
        self.assertEqual(args[2], "abandoned")
        self.assertEqual(kwargs["room"], "call-1")
        self.assertEqual(kwargs["call_task_id"], "task-9")

    async def test_skips_log_when_already_logged_but_still_flushes(self):
        fake = self._fake_agent()
        fake._logged = True
        mock = AsyncMock()
        flush = AsyncMock()
        with patch.object(self.mod, "log_call", new=mock):
            wrote = await self.mod.persist_call_result(
                fake, phone_number="+1", lead_name="", outcome="x", reason="", room="r", flush=flush
            )
        self.assertFalse(wrote)
        mock.assert_not_awaited()
        flush.assert_awaited_once()

    async def test_log_survives_caller_cancellation(self):
        import asyncio

        fake = self._fake_agent()
        started = asyncio.Event()
        finished = asyncio.Event()

        async def slow_log(*args, **kwargs):
            started.set()
            await asyncio.sleep(0.05)
            finished.set()

        with patch.object(self.mod, "log_call", new=slow_log):
            task = asyncio.create_task(
                self.mod.persist_call_result(
                    fake, phone_number="+1", lead_name="", outcome="no_answer", reason="", room="r"
                )
            )
            await started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(finished.wait(), timeout=1)
            await asyncio.sleep(0)
        self.assertTrue(fake._logged)

    async def test_log_failure_still_flushes(self):
        fake = self._fake_agent()
        flush = AsyncMock()
        with patch.object(self.mod, "log_call", new=AsyncMock(side_effect=RuntimeError("worker down"))), patch.object(
            self.mod, "_warn", new=AsyncMock()
        ):
            wrote = await self.mod.persist_call_result(
                fake, phone_number="+1", lead_name="", outcome="x", reason="", room="r", flush=flush
            )
        self.assertFalse(wrote)
        self.assertFalse(fake._logged)
        flush.assert_awaited_once()

    async def test_log_is_bounded_by_timeout(self):
        import asyncio

        fake = self._fake_agent()

        async def hang(*args, **kwargs):
            await asyncio.sleep(10)

        with patch.object(self.mod, "log_call", new=hang), patch.object(
            self.mod, "FINAL_LOG_TIMEOUT_SECONDS", 0.05
        ), patch.object(self.mod, "_warn", new=AsyncMock()):
            wrote = await asyncio.wait_for(
                self.mod.persist_call_result(
                    fake, phone_number="+1", lead_name="", outcome="x", reason="", room="r"
                ),
                timeout=2,
            )
        self.assertFalse(wrote)
        self.assertFalse(fake._logged)

    async def test_end_call_logs_before_upload(self):
        # end_call path (finish_call): the log must land before the recording
        # upload, and a hung upload must not hang the call forever.
        import asyncio

        BookingAgent = self.mod.BookingAgent
        events: list[str] = []
        bot = BookingAgent.__new__(BookingAgent)
        bot._turns = []
        bot._logged = False
        bot._ending = False
        bot._booked_at = None
        bot._call_start_time = 0.0
        bot.phone_number = "+15551234567"
        bot.lead_name = "Sam"
        bot.room_name = "call-1"
        bot.call_task_id = "task-7"
        bot.language = "en-US"

        class Rec:
            def merged_transcript(self, live=""):
                return live

            def jake_voiced(self):
                return False

            async def flush_and_upload(self):
                events.append(f"upload logged={bot._logged}")
                await asyncio.sleep(10)
                return 0

        bot.recorder = Rec()

        async def fake_log(*args, **kwargs):
            events.append(f"log task={kwargs.get('call_task_id')} outcome={args[2]}")

        async def fake_disconnect():
            events.append("disconnect")

        bot._speak_goodbye = AsyncMock()
        bot._disconnect = fake_disconnect
        with patch.object(self.mod, "log_call", new=fake_log), patch.object(
            self.mod, "RECORDING_UPLOAD_TIMEOUT_SECONDS", 0.05
        ):
            result = await asyncio.wait_for(BookingAgent.finish_call(bot, "not_interested", "no"), timeout=3)
        self.assertEqual(result, "Call ended.")
        self.assertEqual(
            events,
            ["log task=task-7 outcome=not_interested", "upload logged=True", "disconnect"],
        )
        self.assertTrue(bot._logged)

    def test_redial_carries_full_metadata(self):
        source = (ROOT / "agent.py").read_text(encoding="utf-8")
        block = source[source.index("async def _request_redial") : source.index("def _end_reason")]
        for key in (
            '"call_opener": call_opener',
            '"messaging_angle": messaging_angle',
            '"pain_points": pain_points',
            '"qualification_questions": qualification_questions',
            '"company_name": lead_company_name',
            '"scout_handoff_id": scout_handoff_id',
            '"call_task_id": call_task_id',
        ):
            self.assertIn(key, block)
        self.assertIn('call_task_id = str(data.get("call_task_id") or "").strip()', source)


class LogCallPayloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_log_call_sends_call_task_id(self):
        import db

        with patch("db.worker_configured", return_value=True), patch(
            "db.worker_request", new=AsyncMock()
        ) as req:
            await db.log_call("+15551234567", "Sam", "booked", "demo", 12, "Jake: hi", room="call-1", call_task_id="task-1")
        method, path, payload = req.call_args.args
        self.assertEqual((method, path), ("POST", "/internal/calls"))
        self.assertEqual(payload["call_task_id"], "task-1")
        self.assertEqual(payload["room"], "call-1")


class AgentSourceTests(unittest.TestCase):
    def test_dial_first_and_state_events(self):
        source = (ROOT / "agent.py").read_text(encoding="utf-8")
        dial_at = source.index("wait_until_answered=True")
        answered_at = source.index("Call ANSWERED")
        started_at = source.index("Agent session started")
        self.assertGreater(answered_at, dial_at)
        self.assertGreater(started_at, answered_at)
        self.assertIn("Waiting to start Gemini until the line is answered", source)
        self.assertIn("_fresh_session", source)
        self.assertIn("_speak_opening", source)
        self.assertIn("Sandbox — waiting for browser", source)
        self.assertIn("SESSION_START_TIMEOUT", source)
        self.assertNotIn("STALE_SESSION_SECONDS", source)
        self.assertNotIn("during ring", source)
        self.assertIn("user_state_changed", source)
        self.assertIn("agent_state_changed", source)
        self.assertIn("metrics_collected", source)
        self.assertIn("conversation_item_added", source)
        self.assertIn("user_input_transcribed", source)
        self.assertIn("agent._logged", source)
        self.assertIn("fetch_settings", source)
        self.assertIn("fetch_prompt_template", source)
        self.assertIn("fetch_profile", source)
        self.assertIn("company_profile_id", source)
        self.assertIn("format_company_facts", source)
        self.assertNotIn('business_name = "our company"', source)
        self.assertNotIn('service_type = "our service"', source)
        self.assertIn("SOLO_SECONDS", source)
        self.assertIn("/internal/redial", source)
        self.assertIn("attempt", source)
        self.assertIn("480", source)
        self.assertIn("Duration(seconds=40)", source)
        self.assertIn("goodbye phrase watchdog", source)
        self.assertNotIn('"we\'ll confirm"', source)
        self.assertIn("lead asked to hang up", source)
        self.assertIn("CallRecorder", source)
        self.assertIn("attach_session", source)
        self.assertIn("_looks_like_lead_hangup", source)
        self.assertIn("Opening spoken", source)
        self.assertIn("opening_line", source)
        self.assertIn("Jake never spoke", source)
        self.assertIn("solo_killed and not had_remote", source)
        self.assertIn("operator_drop", source)
        self.assertIn("OPERATOR_DROP_DRAIN_SECONDS", source)
        self.assertIn("_room_operator_drop", source)
        self.assertIn("Operator dropped — saving tape", source)
        self.assertIn("operator dropped the room", source)
        drop_block = source[source.index("Operator dropped — saving tape") :]
        # Transcript must hit D1 before R2 flush — entrypoint cancel left dialing stubs.
        # persist_call_result logs first, then flushes (behaviour covered by PersistCallResultTests).
        self.assertIn("await persist_call_result(", drop_block)
        self.assertNotIn("await _flush_recordings()", drop_block[: drop_block.index("await persist_call_result(")])
        # Solo room, lead drop, SIP hangup status, dead air and "Jake could not
        # speak" all end through _end_call_now: the log and the hang-up run
        # together, the recording upload only after both.
        solo_block = source[source.index("Solo room timeout") : source.index("    try:\n        await ctx.connect()")]
        self.assertIn("_request_end(outcome", solo_block)
        end_block = source[source.index("async def _end_call_now") : source.index("def _request_end")]
        log_at = end_block.index("persist_call_result(")
        hang_at = end_block.index("_hang_up(outcome)")
        flush_at = end_block.index("flush=_flush_recordings")
        self.assertLess(log_at, hang_at)
        self.assertLess(hang_at, flush_at)
        self.assertNotIn("flush=", end_block[log_at:hang_at])
        self.assertIn("ctx.delete_room()", source)
        self.assertIn('ctx.room.on("participant_disconnected", _on_participant_disconnected)', source)
        self.assertIn('ctx.room.on("participant_attributes_changed", _on_participant_attributes)', source)
        self.assertIn('_request_end("failed", "agent could not speak")', source)
        self.assertIn("_dead_air_watch", source)
        self.assertIn("ctx.add_shutdown_callback(_flush_on_shutdown)", source)
        # Handlers are bound once, in _start_session (double-binding duplicated Lead lines).
        self.assertEqual(source.count("_bind_session(sess)"), 1)
        self.assertNotIn("_bind_session(session)", source)
        self.assertIn('outcome="operator_dropped" if dropped else "disconnected"', source)
        self.assertIn("try_e164", source)
        self.assertNotIn("Native-audio model — skipping generate_reply", source)
        self.assertNotIn("status_file", source)
        self.assertIn("agent.speak_text(opening, interruptible_after=OPENER_GRACE_SECONDS)", source)
        self.assertNotIn("agent.speak_text(opening, allow_interruptions=True)", source)
        self.assertNotIn("opening_in_progress", source)
        self.assertIn("gemini-3.5-flash-lite", source)
        self.assertIn("preemptive_generation", source)
        self.assertIn("GEMINI_THINKING_LEVEL", source)
        self.assertIn("_session_turn_kwargs", source)
        self.assertIn("Lead heard:", source)
        user_state_block = source[
            source.index("def _on_user_state") : source.index("def _on_agent_state")
        ]
        self.assertIn("Lead speaking", user_state_block)
        self.assertNotIn("asyncio.create_task(_interrupt_speech())", user_state_block)
        self.assertNotIn("_set_lead_audio_enabled(session, False)", source)
        self.assertIn("set_audio_enabled", source)
        self.assertIn("_set_lead_audio_enabled", source)
        self.assertNotIn("_mute_lead", source)
        self.assertIn("First audio after answer", source)
        self.assertIn("Reply audio after lead speech", source)
        self.assertIn("Model error", source)
        self.assertIn("lead_audio=", source)
        self.assertIn("NUDGE_SECONDS", source)
        self.assertIn("HOLD_SILENCE_SECONDS", source)
        self.assertIn("HOLD_MAX_SECONDS", source)
        self.assertIn("VOICEMAIL_WINDOW_SECONDS", source)
        self.assertIn("class CallWatch", source)
        self.assertIn("NO_REPLY_HANGUP_SECONDS", source)
        self.assertNotIn("REPLY_DEADLINE_SECONDS", source)
        self.assertIn('sess.on("error"', source)
        self.assertIn('sess.on("close"', source)
        self.assertIn("tool_execution_updated", source)
        self.assertIn("stale_session_ids", source)
        self.assertIn("_attach_recorder", source)
        self.assertIn("inference.TTS", source)
        self.assertNotIn("_nudge_if_quiet", source)
        self.assertNotIn("speaking_rate=", source)
        self.assertNotIn('opening say failed', source)
        self.assertIn("notify_agent_state", source)
        self.assertIn("telephony=bool(phone_number)", source)
        self.assertIn("deepgram/nova-3", source)
        self.assertIn("cartesia/sonic-3", source)
        self.assertIn("google.LLM", source)
        self.assertIn("google.STT", source)
        self.assertIn("google.TTS", source)
        self.assertIn("chirp_3", source)
        self.assertIn("bn-IN-Wavenet-A", source)
        self.assertIn("Will not fall back to English Cartesia", source)
        self.assertIn("GOOGLE_CREDENTIALS", source)
        self.assertIn("GCP_SERVICE_ACCOUNT_JSON", source)
        self.assertIn("/internal/gates", source)
        self.assertIn("hello_test", source)
        self.assertIn("HELLO_TEST_LISTEN_SECONDS", source)
        self.assertIn("jake_voiced()", source)
        self.assertIn("spoken and heard", source)
        self.assertNotIn("deepgram/nova-3:multi", source)
        open_call = source.rindex("await _speak_opening()")
        self.assertLess(source.rindex("await _attach_recorder(session)", 0, open_call), open_call)
        self.assertNotIn("Modality.TEXT", source)
        self.assertNotIn("GeminiTTS", source)
        self.assertNotIn("tts=half-cascade", source)
        self.assertIn("set_participant", source)
        self.assertIn("BVCTelephony", source)
        self.assertIn("room_options", source)
        self.assertNotIn("RoomInputOptions", source)
        self.assertIn("stt=deepgram tts=cartesia", source)
        self.assertIn("from livekit.plugins import google, silero", source)
        self.assertNotIn("from livekit.plugins import silero", source)
        self.assertIn("session build failed", source)
        # logged_transcript() is read inside tools.persist_call_result.
        self.assertIn("persist_call_result", source)
        self.assertIn('speaker == "Lead"', source)
        self.assertIn("end_name = str(settings.get(\"vad_end_sensitivity\") or \"HIGH\")", source)

    def test_end_call_speaks_once_then_shutdown(self):
        tools = (ROOT / "tools.py").read_text(encoding="utf-8")
        self.assertIn("HANGUP_LINE", tools)
        self.assertIn("speak_text(HANGUP_LINE, allow_interruptions=False)", tools)
        self.assertIn('async def _disconnect(self, reason: str = "end_call")', tools)
        self.assertIn("self.job_ctx.shutdown(reason)", tools)
        self.assertIn("_booked_at", tools)
        self.assertIn("arm_hangup_watchdog", tools)
        self.assertIn("finish_call", tools)
        self.assertIn("BOOK_WATCHDOG_SECONDS = 8.0", tools)
        self.assertIn("LEAD_HANGUP_MARKERS", tools)
        self.assertIn("you can hang", tools)
        self.assertIn("remove_participant", tools)
        self.assertIn("replace=True", tools)
        self.assertIn("from prompts import opening_line", tools)
        self.assertIn("search_company_knowledge", tools)
        self.assertIn("/internal/knowledge/search", tools)
        self.assertIn("timeout=1.5", tools)
        self.assertIn("async def speak_text", tools)
        self.assertIn("/internal/gates", tools)
        self.assertIn("en_booking", tools)
        # generate_reply only speaks fixed lines on a realtime model (speak_line).
        self.assertEqual(tools.count("session.generate_reply("), 1)
        self.assertIn("def speak_line", tools)
        self.assertNotIn("user_input=", tools)
        self.assertIn("audio_started", tools)
        self.assertIn("_speech_error", tools)
        self.assertIn("logged_transcript", tools)
        self.assertIn("merged_transcript", (ROOT / "recorder.py").read_text(encoding="utf-8"))
        prompts = (ROOT / "prompts.py").read_text(encoding="utf-8")
        self.assertIn("def opening_line", prompts)
        self.assertIn("Got a minute?", prompts)
        self.assertIn("calling about", prompts)
        self.assertIn("Assalamu alaikum", prompts)
        self.assertNotIn("Speak the hangup line first", tools)
        self.assertLess(tools.index("await self._speak_goodbye()"), tools.index("await self._disconnect()"))


class PhoneNormalizeTests(unittest.TestCase):
    def test_android_iphone_paste_formats(self):
        from phone import to_e164

        cases = {
            "+8801700000001": "+8801700000001",
            "+880 1700000001": "+8801700000001",
            "+880 17 0000 0001": "+8801700000001",
            "+880-1700-000001": "+8801700000001",
            "+880–1700–000001": "+8801700000001",
            "+1 (555) 010-0123": "+15550100123",
            "+1-555-010-0123": "+15550100123",
            "+880.1700.000001": "+8801700000001",
            "tel:+8801700000001": "+8801700000001",
            "TEL:+880 17 0000 0001": "+8801700000001",
            "008801700000001": "+8801700000001",
            "00 880 1700 000001": "+8801700000001",
            "+880\u00a01700000001": "+8801700000001",
            "+880\u200917 0000 0001": "+8801700000001",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(to_e164(raw), expected)

    def test_rejects_missing_country_code(self):
        from phone import COUNTRY_CODE_ERROR, to_e164

        with self.assertRaises(ValueError) as err:
            to_e164("(555) 010-0123")
        self.assertEqual(str(err.exception), COUNTRY_CODE_ERROR)
        with self.assertRaises(ValueError):
            to_e164("1700000001")

    def test_rejects_empty_and_length(self):
        from phone import to_e164

        with self.assertRaises(ValueError):
            to_e164("")
        with self.assertRaises(ValueError):
            to_e164("+123")
        with self.assertRaises(ValueError):
            to_e164("+1234567890123456")


class RecorderTests(unittest.TestCase):
    def test_kind_and_wav(self):
        from recorder import CallRecorder, _kind_for

        self.assertEqual(_kind_for("sip_+15551234567"), "lead")
        self.assertEqual(_kind_for("browser-12"), "lead")
        self.assertEqual(_kind_for("agent-AJ_abc"), "jake")
        rec = CallRecorder("call-1", "+15551234567")
        wav = rec._wav_bytes(b"\x00\x00" * 16, 16000)
        self.assertTrue(wav.startswith(b"RIFF"))
        rec._pcm["sip_1"] = bytearray(b"\x00\x00" * 8)
        rec._rate["sip_1"] = 16000
        rec._pcm["jake"] = bytearray(b"\x10\x00" * 8)
        rec._rate["jake"] = 16000
        mix = rec._mix()
        self.assertIsNotNone(mix)
        self.assertTrue(mix.startswith(b"RIFF"))
        loud = bytearray()
        import struct

        for _ in range(8000):
            loud.extend(struct.pack("<h", 8000))
        rec._pcm["jake"] = loud
        rec._rate["jake"] = 16000
        self.assertTrue(rec.jake_voiced())
        rec._pcm["jake"] = bytearray(b"\x00\x00" * 8000)
        self.assertFalse(rec.jake_voiced())
        rec._pcm["sip_1"] = loud
        rec._rate["sip_1"] = 16000
        self.assertTrue(rec.lead_voiced())
        rec._pcm["sip_1"] = bytearray(b"\x00\x00" * 8000)
        self.assertFalse(rec.lead_voiced())
        rec._segments = [("lead", "Hello?"), ("lead", "Hello?"), ("lead", "Hallelujah")]
        merged = rec.merged_transcript("Jake: Hi\nLead: Hello?")
        self.assertIn("Jake: Hi", merged)
        self.assertEqual(merged.count("Lead: Hello?"), 2)
        self.assertIn("Lead: Hallelujah", merged)
        src = (ROOT / "recorder.py").read_text(encoding="utf-8")
        self.assertIn("transcribe_pcm", src)
        self.assertIn("_transcribe_captured", src)
        self.assertIn("merged_transcript", src)
        self.assertIn("RecorderIO", src)
        self.assertIn("_rio_mono_wav", src)
        self.assertIn("chirp_3", src)
        self.assertIn("languages", src)
        self.assertNotIn('payloads.append(("mix", rio_bytes, "audio/ogg"))', src)


def _import_agent_module():
    """Import voice/agent.py without reading any local .env into the test env."""
    try:
        with patch("dotenv.load_dotenv"):
            import agent as agent_mod
    except ImportError:
        if os.getenv("REQUIRE_LIVEKIT"):
            raise
        return None
    return agent_mod


class VadFloorTests(unittest.TestCase):
    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def _required(self) -> float:
        # Same formula as livekit-agents 1.6.10 AudioRecognition._check_vad_silence_requirement.
        from livekit.agents.inference.eot.base import MIN_SILENCE_DURATION_MS

        return (MIN_SILENCE_DURATION_MS + 50) / 1000

    def test_high_sensitivity_400ms_clears_turn_detector_floor(self):
        # The 2026-12-07 call: vad_silence_ms=400, end=HIGH -> 0.2s -> start() raised.
        got = self.mod._vad_min_silence({"vad_silence_ms": 400, "vad_end_sensitivity": "HIGH"})
        self.assertGreaterEqual(got, 0.25)
        self.assertGreaterEqual(got, self._required())
        self.assertEqual(got, self.mod.MIN_VAD_SILENCE_S)

    def test_floor_holds_for_any_setting(self):
        self.assertGreaterEqual(self.mod.MIN_VAD_SILENCE_S, self._required())
        for ms in (0, 50, 100, 200, 400, 499):
            for end in ("HIGH", "MEDIUM", "LOW", "", None):
                got = self.mod._vad_min_silence({"vad_silence_ms": ms, "vad_end_sensitivity": end})
                self.assertGreaterEqual(got, self._required(), (ms, end))

    def test_larger_windows_pass_through(self):
        self.assertAlmostEqual(self.mod._vad_min_silence({"vad_silence_ms": 400, "vad_end_sensitivity": "LOW"}), 0.4)
        self.assertAlmostEqual(self.mod._vad_min_silence({"vad_silence_ms": 1000, "vad_end_sensitivity": "HIGH"}), 0.5)

    def test_built_vad_carries_the_floor(self):
        vad = self.mod._build_vad({"vad_silence_ms": 400, "vad_end_sensitivity": "HIGH"})
        self.assertGreaterEqual(vad.min_silence_duration, self._required())


class SessionRestartTests(unittest.IsolatedAsyncioTestCase):
    """After a failed start, the same agent must be able to start again.

    livekit-agents 1.6.10 and 1.9.1 left agent._activity set when start()
    raised, and aclose() returned immediately because _started was still
    False. 1.9.7 clears that stale activity itself. Either way we still
    call _release_session, and a replacement session must start.
    """

    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    async def _failed_start(self):
        from livekit.agents import Agent, AgentSession
        from livekit.plugins import silero

        agent = Agent(instructions="test")
        bad = AgentSession(vad=silero.VAD.load(min_silence_duration=0.2))
        with self.assertRaisesRegex(ValueError, "too low for the TurnDetector"):
            await bad.start(agent=agent)
        self.assertFalse(bad._started)
        return agent, bad

    async def test_plain_aclose_on_failed_start(self):
        from livekit.agents import AgentSession
        from livekit.plugins import silero

        agent, bad = await self._failed_start()
        stale_before = agent._activity is not None
        await bad.aclose()  # no-op when the session never reached _started
        good = AgentSession(vad=silero.VAD.load(min_silence_duration=self.mod.MIN_VAD_SILENCE_S))
        if stale_before and agent._activity is not None:
            # Installed SDK still leaks the activity (1.6.10 / 1.9.1).
            with self.assertRaisesRegex(RuntimeError, "an activity is already running"):
                await good.start(agent=agent)
            await self.mod._release_session(bad, agent)
            good = AgentSession(vad=silero.VAD.load(min_silence_duration=self.mod.MIN_VAD_SILENCE_S))
        else:
            # 1.9.7 clears the stale activity; aclose is enough for restart.
            self.assertIsNone(agent._activity)
        try:
            if not good._started:
                await asyncio.wait_for(good.start(agent=agent), timeout=20)
            self.assertTrue(good._started)
        finally:
            await self.mod._release_session(good, agent)

    async def test_release_session_allows_restart_with_same_agent(self):
        from livekit.agents import AgentSession
        from livekit.plugins import silero

        agent, bad = await self._failed_start()
        await self.mod._release_session(bad, agent)
        self.assertIsNone(agent._activity)
        self.assertIsNone(getattr(bad, "_activity", None))
        good = AgentSession(vad=silero.VAD.load(min_silence_duration=self.mod.MIN_VAD_SILENCE_S))
        try:
            await asyncio.wait_for(good.start(agent=agent), timeout=20)
            self.assertTrue(good._started)
            self.assertIs(agent._activity, good._activity)
        finally:
            await self.mod._release_session(good, agent)
        self.assertFalse(good._started)
        self.assertIsNone(agent._activity)

    async def test_release_session_tolerates_none(self):
        await self.mod._release_session(None, None)


class CallControlHelperTests(unittest.TestCase):
    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def test_sip_call_status_hangup(self):
        ended = self.mod._sip_call_ended
        self.assertTrue(ended({"sip.callStatus": "hangup"}))
        self.assertTrue(ended({"sip.callStatus": "Disconnected"}))
        self.assertFalse(ended({"sip.callStatus": "active"}))
        self.assertFalse(ended({"sip.callStatus": "ringing"}))
        self.assertFalse(ended({"other": "hangup"}))
        self.assertFalse(ended(None))
        self.assertFalse(ended("hangup"))

    def test_lead_participant_identity(self):
        from types import SimpleNamespace as P

        is_lead = self.mod._is_lead_participant
        self.assertTrue(is_lead(P(identity="sip_+15550001111"), "sip_+15550001111"))
        self.assertFalse(is_lead(P(identity="sip_+15550002222"), "sip_+15550001111"))
        self.assertFalse(is_lead(P(identity="agent-AJ_x"), "sip_+15550001111"))
        # Sandbox: no dialled identity, any SIP/browser caller is the lead.
        self.assertTrue(is_lead(P(identity="browser-12"), None))
        self.assertFalse(is_lead(P(identity="agent-AJ_x"), None))

    def test_dead_air_outcome(self):
        self.assertEqual(self.mod._dead_air_outcome(False), "no_answer")
        self.assertEqual(self.mod._dead_air_outcome(True), "abandoned")
        self.assertEqual(self.mod._silence_outcome(False, False), "no_answer")
        self.assertEqual(self.mod._silence_outcome(True, False), "failed")
        self.assertEqual(self.mod._silence_outcome(True, True), "abandoned")

    def test_hold_and_voicemail_markers(self):
        self.assertTrue(self.mod._looks_like_hold("Hold on a second"))
        self.assertTrue(self.mod._looks_like_hold("please wait"))
        self.assertFalse(self.mod._looks_like_hold("Tuesday works"))
        self.assertTrue(self.mod._looks_like_voicemail("Please leave a message after the tone"))
        self.assertFalse(self.mod._looks_like_voicemail("I can talk now"))
        self.assertFalse(self.mod._looks_like_voicemail("I'm not available Tuesday, what about Wednesday?"))
        for line in ("I can't wait a week, tomorrow is better", "Give me a quote for Tuesday", "Call me in a minute", "wait and see"):
            self.assertFalse(self.mod._looks_like_hold(line), line)
        for line in ("Give me a second", "just a moment", "Wait a minute", "Can you hold?", "Hang on"):
            self.assertTrue(self.mod._looks_like_hold(line), line)
        for line in (
            "Sorry, I can't take your call right now, can you call tomorrow?",
            "He's out. Would you like to leave a message?",
            "Can I take your name and leave a message for him",
        ):
            self.assertFalse(self.mod._looks_like_voicemail(line), line)
        for line in ("We can't take your call. Please leave your name and number.", "You've reached the voicemail of Sam", "Record at the beep, after the beep"):
            self.assertTrue(self.mod._looks_like_voicemail(line), line)
        for line in ("Uh-huh", "mm-hmm, okay", "Yeah, thank you"):
            self.assertTrue(self.mod._looks_like_backchannel(line), line)
        for line in ("OK I'm back", "Tuesday works", ""):
            self.assertFalse(self.mod._looks_like_backchannel(line), line)

    def test_timing_budgets(self):
        self.assertLessEqual(self.mod.OPENER_DEADLINE_SECONDS, 8.0)
        self.assertEqual(self.mod.DEAD_AIR_SECONDS, 30.0)
        self.assertEqual(self.mod.HOLD_SILENCE_SECONDS, 60.0)
        self.assertEqual(self.mod.HOLD_PROMPT_EVERY_SECONDS, 90.0)
        self.assertEqual(self.mod.HOLD_MAX_SECONDS, 300.0)
        self.assertEqual(self.mod.VOICEMAIL_WINDOW_SECONDS, 60.0)
        self.assertEqual(self.mod.NUDGE_SECONDS, 12.0)
        self.assertEqual(self.mod.NO_REPLY_HANGUP_SECONDS, 45.0)
        self.assertEqual(self.mod.NO_REPLY_FALLBACK_WAIT_SECONDS, 10.0)
        self.assertEqual(self.mod.LEAD_TURNS_BEFORE_NO_REPLY_HANGUP, 3)
        self.assertLess(self.mod.NUDGE_SECONDS, self.mod.DEAD_AIR_SECONDS)
        self.assertLessEqual(self.mod.SOLO_POLL_SECONDS, 0.5)
        self.assertLessEqual(self.mod.HANGUP_API_TIMEOUT_SECONDS, 3.0)


class LogShippingTests(unittest.IsolatedAsyncioTestCase):
    async def test_log_does_not_wait_for_worker(self):
        mod = _import_agent_module()
        if not mod:
            self.skipTest("livekit-agents is not installed")
        gate = asyncio.Event()
        shipped: list[str] = []

        async def slow_log_error(source, msg, detail="", level="error"):
            await gate.wait()
            shipped.append(msg)

        with patch.object(mod, "log_error", new=slow_log_error):
            await asyncio.wait_for(mod._log("warning", "Solo room timeout — abandoned"), timeout=0.5)
            self.assertEqual(shipped, [])
            gate.set()
            await mod._drain_logs(timeout=1)
        self.assertEqual(shipped, ["Solo room timeout — abandoned"])


class WorkerErrorTests(unittest.TestCase):
    def test_error_carries_status_and_body(self):
        import httpx

        from api_client import WorkerRequestError

        req = httpx.Request("POST", "https://worker.invalid/internal/recordings")
        res = httpx.Response(413, text='{"error": "payload too large"}', request=req)
        err = WorkerRequestError("POST", "/internal/recordings", res)
        self.assertIsInstance(err, httpx.HTTPStatusError)
        self.assertEqual(err.status_code, 413)
        self.assertIn("HTTP 413", str(err))
        self.assertIn("payload too large", repr(err))
        empty = WorkerRequestError("POST", "/x", httpx.Response(502, text="", request=req))
        self.assertIn("<empty body>", str(empty))


class RecorderFlushTests(unittest.IsolatedAsyncioTestCase):
    def _recorder(self):
        import struct

        from recorder import CallRecorder

        rec = CallRecorder("call-test-1", "")
        pcm = bytearray()
        for i in range(1600):
            pcm.extend(struct.pack("<h", 3000 if i % 2 else -3000))
        rec._pcm["sip_lead"] = bytearray(pcm)
        rec._rate["sip_lead"] = 16000
        rec._pcm["agent-1"] = bytearray(pcm)
        rec._rate["agent-1"] = 16000
        return rec

    async def test_single_flight_concurrent_uploads_and_error_detail(self):
        import httpx

        import recorder as recorder_mod
        from api_client import WorkerRequestError

        rec = self._recorder()
        calls: list[str] = []
        inflight = {"now": 0, "max": 0}

        async def fake_request(method, path, payload=None, timeout=8.0):
            calls.append(payload["kind"])
            inflight["now"] += 1
            inflight["max"] = max(inflight["max"], inflight["now"])
            await asyncio.sleep(0.05)
            inflight["now"] -= 1
            if payload["kind"] == "mix":
                req = httpx.Request("POST", "https://worker.invalid/internal/recordings")
                raise WorkerRequestError(path=path, method=method, response=httpx.Response(503, text="R2 recordings bucket is not bound", request=req))
            return {"ok": True}

        with patch.object(recorder_mod, "worker_configured", return_value=True), patch.object(
            recorder_mod, "worker_request", new=fake_request
        ), patch.object(recorder_mod.CallRecorder, "_rio_mono_wav", return_value=None):
            first, second = await asyncio.gather(rec.flush_and_upload(), rec.flush_and_upload())
        self.assertEqual((first, second), (2, 2))
        self.assertEqual(sorted(calls), ["jake", "lead", "mix"])  # once, not twice
        self.assertEqual(inflight["max"], 3)  # concurrent, not serial
        self.assertEqual(len(rec.upload_errors), 1)
        self.assertIn("mix", rec.upload_errors[0])
        self.assertIn("HTTP 503", rec.upload_errors[0])
        self.assertIn("R2 recordings bucket is not bound", rec.upload_errors[0])

    async def test_flush_skips_offline_stt_by_default(self):
        import recorder as recorder_mod

        rec = self._recorder()
        stt = AsyncMock()
        with patch.object(recorder_mod.CallRecorder, "_transcribe_captured", new=stt), patch.object(
            recorder_mod, "worker_configured", return_value=False
        ):
            await rec.flush_and_upload()
        stt.assert_not_called()


class _FakeEmitter:
    def __init__(self):
        self.handlers: dict[str, list] = {}

    def on(self, event, cb=None):
        self.handlers.setdefault(event, []).append(cb)
        return cb

    def off(self, event, cb=None):
        pass

    def fire(self, event, *args):
        for cb in list(self.handlers.get(event, [])):
            cb(*args)


class _FakeSession(_FakeEmitter):
    """Just enough AgentSession for entrypoint(): start/say/state events."""

    def __init__(
        self,
        *,
        start_error=None,
        speaks=True,
        aclose_sleep=0.0,
        close_delay=0.0,
        close_on_cancel=False,
    ):
        super().__init__()
        from types import SimpleNamespace

        self.start_error = start_error
        self.speaks = speaks
        self.aclose_sleep = aclose_sleep
        self.close_delay = close_delay
        self.close_on_cancel = close_on_cancel
        self._started = False
        self._activity = None
        self.input = SimpleNamespace(audio=None)
        self.output = SimpleNamespace(audio=None)
        self.closed = False
        self.nudges: list[dict] = []
        self.said: list[str] = []
        self._close_emitted = False

    async def start(self, **_kw):
        if self.start_error is not None:
            raise self.start_error
        self._started = True

    def say(self, text, allow_interruptions=True):
        from types import SimpleNamespace

        self.said.append(str(text))
        sess = self

        async def _play():
            if sess.speaks:
                sess.fire("agent_state_changed", SimpleNamespace(old_state="listening", new_state="speaking", created_at=None))
                await asyncio.sleep(0.05)
                sess.fire("agent_state_changed", SimpleNamespace(old_state="speaking", new_state="listening", created_at=None))

        task = asyncio.ensure_future(_play())

        async def wait_for_playout():  # coroutine, like SpeechHandle.wait_for_playout
            await task

        return SimpleNamespace(wait_for_playout=wait_for_playout, exception=lambda: None)

    def generate_reply(self, **kwargs):
        from types import SimpleNamespace

        # Nudge asks for a reply; tests fire Jake speaking when they want audio.
        self.nudges.append(kwargs)
        return SimpleNamespace(wait_for_playout=AsyncMock(), exception=lambda: None)

    def _emit_close(self):
        from types import SimpleNamespace

        if self._close_emitted:
            return
        self._close_emitted = True
        self.closed = True
        self._started = False
        self.fire("close", SimpleNamespace(reason=SimpleNamespace(value="user_initiated")))

    async def aclose(self):
        try:
            if self.aclose_sleep:
                await asyncio.sleep(self.aclose_sleep)
            self.closed = True
            self._started = False
            if self.close_delay:
                # Reviewer case: aclose() returns, then close arrives later.
                async def _later():
                    await asyncio.sleep(self.close_delay)
                    self._emit_close()

                asyncio.create_task(_later())
                return
            self._emit_close()
        except asyncio.CancelledError:
            if self.close_on_cancel:
                delay = self.close_delay or 0.05

                async def _later():
                    await asyncio.sleep(delay)
                    self._emit_close()

                asyncio.create_task(_later())
            raise

    def shutdown(self, drain=True):
        self.closed = True


class _FakeClock:
    """Manual clock for watchdog tests. sleep() waits until advance()."""

    def __init__(self, start: float = 1000.0):
        self.t = start
        self._event: asyncio.Event | None = None

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        if self._event is None:
            self._event = asyncio.Event()
        target = self.t + float(seconds)
        while self.t + 1e-12 < target:
            self._event.clear()
            await self._event.wait()

    def advance(self, dt: float) -> None:
        self.t += float(dt)
        if self._event is not None:
            self._event.set()


class EntrypointFlowTests(unittest.IsolatedAsyncioTestCase):
    """Drive the real entrypoint() against a fake JobContext/session."""

    LEAD = "sip_+15550100000"

    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def _ctx(self):
        import json
        from types import SimpleNamespace

        room = _FakeEmitter()
        room.name = "call-test-flow"
        room.metadata = ""
        room.local_participant = None
        room.remote_participants = {}
        room.disconnect = AsyncMock()
        lead = SimpleNamespace(identity=self.LEAD, attributes={}, track_publications={})
        events: list[tuple[float, str]] = []
        t0 = asyncio.get_running_loop().time()

        def mark(what):
            events.append((asyncio.get_running_loop().time() - t0, what))

        async def create_sip_participant(_req):
            room.remote_participants[self.LEAD] = lead
            mark("answered")

        def delete_room(*_a, **_k):
            mark("delete_room")
            fut = asyncio.get_running_loop().create_future()
            fut.set_result(None)
            return fut

        ctx = SimpleNamespace(
            room=room,
            job=SimpleNamespace(metadata=json.dumps({"phone_number": "+15550100000", "lead_name": "Sam"})),
            connect=AsyncMock(),
            wait_for_participant=AsyncMock(),
            delete_room=delete_room,
            add_shutdown_callback=lambda cb: None,
            shutdown=lambda reason="": mark(f"shutdown:{reason}"),
            api=SimpleNamespace(
                sip=SimpleNamespace(create_sip_participant=create_sip_participant),
                room=SimpleNamespace(remove_participant=AsyncMock()),
            ),
        )
        return ctx, lead, events

    async def _run(self, sessions, driver, clock=None, **consts):
        ctx, lead, events = self._ctx()
        logged: list[tuple[str, str]] = []
        made = iter(sessions)
        self.agent_logs: list[str] = []
        self.clock = clock

        async def fake_log_call(phone, lead_name, outcome, reason, *a, **k):
            events.append((asyncio.get_running_loop().time(), f"log:{outcome}"))
            logged.append((outcome, reason))

        async def quiet(*_a, **_k):
            return None

        async def capture_log(level, msg, detail=""):
            self.agent_logs.append(str(msg))

        import tools as tools_mod

        patches = [
            patch.dict(os.environ, {"OUTBOUND_TRUNK_ID": "ST_test"}),
            patch.object(self.mod, "_make_session", side_effect=lambda *_a: next(made)),
            patch.object(self.mod, "log_error", new=quiet),
            patch.object(self.mod, "_log", new=capture_log),
            patch.object(tools_mod, "log_call", new=fake_log_call),
            patch.object(self.mod.CallRecorder, "attach_session", new=quiet),
            patch.object(self.mod.CallRecorder, "flush_and_upload", new=AsyncMock(return_value=0)),
        ]
        patches += [patch.object(self.mod, k, v) for k, v in consts.items()]
        if clock is not None:
            patches.append(patch.object(self.mod, "_monotonic", clock.now))
            patches.append(patch.object(self.mod, "_sleep", clock.sleep))
        for p in patches:
            p.start()
        try:
            entry = asyncio.create_task(self.mod.entrypoint(ctx))
            await driver(ctx, lead, events, entry)
            await asyncio.wait_for(entry, timeout=20)
        finally:
            for p in reversed(patches):
                p.stop()
        return ctx, events, logged

    @staticmethod
    async def _until(events, what, timeout=10.0):
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while not any(w == what for _, w in events):
            if loop.time() > end:
                raise AssertionError(f"{what} never happened: {events}")
            await asyncio.sleep(0.02)
        return next(t for t, w in events if w == what)

    async def _after_opener(self, events) -> None:
        await self._until(events, "answered")
        await asyncio.sleep(0.6)

    async def _lead_leaves(self, ctx, lead, events) -> None:
        ctx.room.remote_participants.pop(self.LEAD, None)
        ctx.room.fire("participant_disconnected", lead)
        await self._until(events, "delete_room", timeout=3)

    async def _advance(self, clock, seconds: float, step: float = 0.25) -> None:
        left = float(seconds)
        while left > 1e-9:
            chunk = min(step, left)
            clock.advance(chunk)
            left -= chunk
            await asyncio.sleep(0.01)

    async def _advance_until(self, clock, events, what: str, limit: float, step: float = 0.25) -> None:
        spent = 0.0
        while spent < limit and not any(w == what for _, w in events):
            clock.advance(step)
            spent += step
            await asyncio.sleep(0.01)
        if not any(w == what for _, w in events):
            try:
                await self._until(events, what, timeout=3)
            except AssertionError:
                raise AssertionError(f"{what} never happened after {limit}s: {events}")

    async def test_agent_that_cannot_speak_retries_once_then_hangs_up_failed(self):
        bad = [_FakeSession(start_error=ValueError("vad too low")), _FakeSession(start_error=ValueError("vad too low"))]

        async def driver(ctx, lead, events, entry):
            await self._until(events, "delete_room")

        ctx, events, logged = await self._run(bad, driver)
        self.assertEqual(logged[0], ("failed", "agent could not speak"))
        self.assertEqual(len(logged), 1)
        answered = next(t for t, w in events if w == "answered")
        hung = next(t for t, w in events if w == "delete_room")
        self.assertLess(hung - answered, 3.0)

    async def test_silent_opener_is_bounded_by_deadline(self):
        mute = [_FakeSession(speaks=False), _FakeSession(speaks=False)]

        async def driver(ctx, lead, events, entry):
            await self._until(events, "delete_room", timeout=12)

        _ctx, events, logged = await self._run(mute, driver, OPENER_DEADLINE_SECONDS=0.5)
        self.assertEqual(logged[0][0], "failed")

    async def test_lead_disconnect_tears_down_within_two_seconds(self):
        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(0.5)  # opener plays
            ctx.room.remote_participants.pop(self.LEAD, None)
            events.append((asyncio.get_running_loop().time(), "lead_left"))
            ctx.room.fire("participant_disconnected", lead)
            await self._until(events, "delete_room", timeout=3)

        _ctx, events, logged = await self._run([_FakeSession()], driver)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")
        left = next(t for t, w in events if w == "lead_left")
        hung = next(t for t, w in events if w == "delete_room")
        self.assertLess(hung - left, 2.0)

    async def test_sip_call_status_hangup_ends_call(self):
        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(0.5)
            ctx.room.fire("participant_attributes_changed", {"sip.callStatus": "hangup"}, lead)
            await self._until(events, "delete_room", timeout=3)

        _ctx, _events, logged = await self._run([_FakeSession()], driver)
        self.assertEqual([o for o, _ in logged], ["disconnected"])

    async def test_dead_air_after_opener_hangs_up_no_answer(self):
        async def driver(ctx, lead, events, entry):
            await self._until(events, "delete_room", timeout=8)

        _ctx, _events, logged = await self._run([_FakeSession()], driver, DEAD_AIR_SECONDS=1.5)
        self.assertEqual(logged[0][0], "no_answer")
        self.assertIn("dead line", logged[0][1])

    async def test_thinking_is_not_speech_for_dead_air(self):
        from types import SimpleNamespace

        sess = _FakeSession()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            sess.fire(
                "agent_state_changed",
                SimpleNamespace(old_state="listening", new_state="thinking", created_at=None),
            )
            await self._until(events, "delete_room", timeout=6)

        _ctx, _events, logged = await self._run([sess], driver, DEAD_AIR_SECONDS=1.0, THINKING_MAX_SECONDS=1.5)
        self.assertEqual(logged[0][0], "no_answer")
        self.assertIn("dead line", logged[0][1])

    @staticmethod
    def _lead_turn(sess, *, end="listening", text=None):
        from types import SimpleNamespace

        sess.fire(
            "user_state_changed",
            SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
        )
        if text is not None:
            sess.fire(
                "user_input_transcribed",
                SimpleNamespace(transcript=text, is_final=True),
            )
        sess.fire(
            "user_state_changed",
            SimpleNamespace(old_state="speaking", new_state=end, created_at=None),
        )

    @staticmethod
    def _jake_speaks(sess):
        from types import SimpleNamespace

        sess.fire(
            "agent_state_changed",
            SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
        )
        sess.fire(
            "agent_state_changed",
            SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
        )

    async def test_no_reply_after_lead_speech_hangs_up(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Are you still there?")
            await self._advance_until(clock, events, "delete_room", 40)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "failed")
        self.assertIn("dead line", logged[0][1])
        self.assertTrue(sess.nudges)

    async def test_lead_hello_loop_does_not_keep_jake_silent(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            # Keep talking so 30s dead air cannot fire; the 45s rule should.
            for _ in range(8):
                self._lead_turn(sess, text="Hello?")
                await self._advance(clock, 6)
            await self._advance_until(clock, events, "delete_room", 30)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "failed")
        self.assertIn("no reply audio", logged[0][1])
        self.assertTrue(sess.nudges)
        self.assertIn(self.mod.FALLBACK_REPLY_LINE, sess.said)

    async def test_no_reply_rule_waits_while_lead_is_speaking(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hello?")
            self._lead_turn(sess, text="Hello?")
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "user_input_transcribed",
                SimpleNamespace(transcript="Hello?", is_final=True),
            )
            await self._advance(clock, 50)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            await self._advance_until(clock, events, "delete_room", 70)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "failed")
        self.assertIn("no reply audio", logged[0][1])

    async def test_jake_reply_clears_reply_deadline(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Tuesday works")
            self._jake_speaks(sess)
            await self._advance(clock, 20)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "disconnected")
        self.assertEqual(len(logged), 1)

    async def test_hold_does_not_nudge_or_hang_up_early(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            await self._advance(clock, 70)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertFalse(sess.nudges)
            self.assertIn(self.mod.HOLD_STILL_HERE_LINE, sess.said)
            await self._advance_until(clock, events, "delete_room", 250)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "callback_requested")
        self.assertIn("hold", logged[0][1])
        self.assertIn(self.mod.HOLD_GOODBYE_LINE, sess.said)
        self.assertFalse(sess.nudges)
        self.assertFalse(any("Hold on" in line for line in self.agent_logs))

    async def test_hold_survives_background_speech_without_new_words(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            await self._advance(clock, 70)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertFalse(sess.nudges)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_uh_huh_does_not_end_a_hold(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            await self._advance(clock, 65)
            self._lead_turn(sess, text="Uh-huh")
            await self._advance(clock, 50)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertFalse(sess.nudges)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_long_noisy_hold_does_not_count_as_no_reply(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            self._lead_turn(sess, text="")
            self._lead_turn(sess, text="")
            await self._advance(clock, 50)
            self._lead_turn(sess, text="OK I'm back")
            await self._advance(clock, 20)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertTrue(sess.nudges)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        # The lead came back, got no answer and left: that is a failed call, not a hang-up by us.
        self.assertEqual(logged[0][0], "failed")
        self.assertNotIn("no reply audio", logged[0][1])

    async def test_slow_thinking_reply_is_not_hung_up_at_thirty_seconds(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Tuesday works")
            sess.fire("agent_state_changed", SimpleNamespace(old_state="listening", new_state="thinking", created_at=None))
            await self._advance(clock, 45)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            await self._advance_until(clock, events, "delete_room", 40)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "failed")

    async def test_tool_that_never_ends_does_not_keep_a_dead_line_open(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Tuesday works")
            sess.fire("tool_execution_updated", SimpleNamespace(update=SimpleNamespace(type="tool_call_started")))
            await self._advance(clock, 20)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            await self._advance_until(clock, events, "delete_room", 60)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)

    async def test_hold_ends_on_a_real_lead_turn(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            self._lead_turn(sess, text="Tuesday works")
            self._jake_speaks(sess)
            await self._advance(clock, 20)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_hold_cancel_after_late_transcript_still_nudges(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Hold on a second")
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            sess.fire(
                "user_input_transcribed",
                SimpleNamespace(transcript="Tuesday works", is_final=True),
            )
            await self._advance(clock, 13)
            self.assertTrue(sess.nudges)
            self._jake_speaks(sess)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_slow_reply_is_not_hung_up(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="What times do you have?")
            await self._advance(clock, 15)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self._jake_speaks(sess)
            await self._advance(clock, 5)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_tool_turn_pauses_nudge_and_dead_air(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Can you check Tuesday?")
            sess.fire(
                "tool_execution_updated",
                SimpleNamespace(update=SimpleNamespace(type="tool_call_started")),
            )
            sess.fire(
                "agent_state_changed",
                SimpleNamespace(old_state="listening", new_state="thinking", created_at=None),
            )
            await self._advance(clock, 40)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertFalse(sess.nudges)
            sess.fire(
                "tool_execution_updated",
                SimpleNamespace(update=SimpleNamespace(type="tool_call_ended")),
            )
            self._jake_speaks(sess)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_no_reply_rule_waits_while_tool_runs(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            for _ in range(3):
                self._lead_turn(sess, text="Hello?")
            sess.fire(
                "tool_execution_updated",
                SimpleNamespace(update=SimpleNamespace(type="tool_call_started")),
            )
            sess.fire(
                "agent_state_changed",
                SimpleNamespace(old_state="listening", new_state="thinking", created_at=None),
            )
            await self._advance(clock, 50)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            sess.fire(
                "tool_execution_updated",
                SimpleNamespace(update=SimpleNamespace(type="tool_call_ended")),
            )
            await self._advance_until(clock, events, "delete_room", 70)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "failed")
        self.assertIn("no reply audio", logged[0][1])

    async def test_voicemail_greeting_is_not_nudged(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="Please leave a message after the tone")
            await self._advance(clock, 35)
            self.assertFalse(any("Nudging Jake" in line for line in self.agent_logs))
            await self._advance_until(clock, events, "delete_room", 40)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "voicemail")
        self.assertTrue(
            self.mod.VOICEMAIL_LINE in sess.said
            or any("voicemail" in str(n.get("instructions", "")).lower() for n in sess.nudges)
        )

    async def test_voicemail_greeting_still_speaking_past_dead_air(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "user_input_transcribed",
                SimpleNamespace(transcript="Please leave a message after the tone", is_final=True),
            )
            await self._advance(clock, 40)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            await self._advance_until(clock, events, "delete_room", 70)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "voicemail")
        self.assertTrue(
            self.mod.VOICEMAIL_LINE in sess.said
            or any("voicemail" in str(n.get("instructions", "")).lower() for n in sess.nudges)
        )

    async def test_not_available_tuesday_is_not_voicemail(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, text="I'm not available Tuesday, what about Wednesday?")
            await self._advance(clock, 13)
            self.assertTrue(sess.nudges)
            self._jake_speaks(sess)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "disconnected")

    async def test_no_transcript_keeps_call_alive_on_speech_events(self):
        from types import SimpleNamespace

        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            await self._advance(clock, 40)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            await self._advance_until(clock, events, "delete_room", 40)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "failed")

    async def test_lead_away_after_speech_still_arms_reply_watch(self):
        sess = _FakeSession()
        clock = _FakeClock()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            self._lead_turn(sess, end="away", text="Hello?")
            await self._advance_until(clock, events, "delete_room", 40)

        _ctx, _events, logged = await self._run([sess], driver, clock=clock)
        self.assertEqual(logged[0][0], "failed")
        self.assertTrue(sess.nudges)

    async def test_late_close_after_restart_does_not_hang_up(self):
        first = _FakeSession(speaks=False, close_delay=0.35)
        second = _FakeSession(speaks=True)

        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(1.3)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            self.assertFalse(any("session closed" in line for line in self.agent_logs))
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run(
            [first, second], driver, OPENER_DEADLINE_SECONDS=0.4
        )
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")
        self.assertNotIn("session closed", logged[0][1])

    async def test_late_close_after_release_timeout_does_not_hang_up(self):
        first = _FakeSession(
            speaks=False, aclose_sleep=0.6, close_delay=0.1, close_on_cancel=True
        )
        second = _FakeSession(speaks=True)

        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(1.6)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run(
            [first, second],
            driver,
            OPENER_DEADLINE_SECONDS=0.4,
            SESSION_RELEASE_TIMEOUT=0.2,
        )
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0][0], "disconnected")
        self.assertNotIn("session closed", logged[0][1])

    async def test_old_session_error_and_speech_are_ignored_after_restart(self):
        from types import SimpleNamespace

        first = _FakeSession(speaks=False, close_delay=0.2)
        second = _FakeSession(speaks=True)

        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(1.2)
            first.fire(
                "error",
                SimpleNamespace(error=SimpleNamespace(type="llm_error", recoverable=True)),
            )
            first.fire(
                "agent_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            first.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            await asyncio.sleep(0.2)
            self.assertFalse(any(w == "delete_room" for _, w in events), events)
            await self._lead_leaves(ctx, lead, events)

        await self._run([first, second], driver, OPENER_DEADLINE_SECONDS=0.4)
        self.assertFalse(any(line.startswith("Model error llm_error") for line in self.agent_logs))
        diag = next(line for line in self.agent_logs if line.startswith("Call diagnostics "))
        self.assertIn("model_errors=0", diag)

    async def test_session_close_after_answer_hangs_up(self):
        from types import SimpleNamespace

        sess = _FakeSession()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            sess.fire("close", SimpleNamespace(reason=SimpleNamespace(value="error")))
            await self._until(events, "delete_room", timeout=3)

        _ctx, _events, logged = await self._run([sess], driver)
        self.assertEqual(logged[0], ("failed", "session closed"))

    async def test_opener_retry_survives_old_session_close(self):
        mute = [_FakeSession(speaks=False), _FakeSession(speaks=True)]

        async def driver(ctx, lead, events, entry):
            await self._until(events, "answered")
            await asyncio.sleep(1.2)
            await self._lead_leaves(ctx, lead, events)

        _ctx, _events, logged = await self._run(mute, driver, OPENER_DEADLINE_SECONDS=0.4)
        self.assertEqual(logged[0][0], "disconnected")
        self.assertNotIn("session closed", logged[0][1])

    async def test_diagnostics_log_latency_and_lead_audio_without_pii(self):
        from types import SimpleNamespace

        sess = _FakeSession()

        async def driver(ctx, lead, events, entry):
            await self._after_opener(events)
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "user_state_changed",
                SimpleNamespace(old_state="speaking", new_state="listening", created_at=None),
            )
            sess.fire(
                "agent_state_changed",
                SimpleNamespace(old_state="listening", new_state="speaking", created_at=None),
            )
            sess.fire(
                "error",
                SimpleNamespace(error=SimpleNamespace(type="realtime_model_error", recoverable=True)),
            )
            await self._lead_leaves(ctx, lead, events)

        await self._run([sess], driver)
        joined = "\n".join(self.agent_logs)
        self.assertTrue(any(line.startswith("First audio after answer ") for line in self.agent_logs))
        self.assertTrue(any(line.startswith("Reply audio after lead speech ") for line in self.agent_logs))
        self.assertTrue(any(line.startswith("Model error realtime_model_error ") for line in self.agent_logs))
        diag = next(line for line in self.agent_logs if line.startswith("Call diagnostics "))
        self.assertIn("lead_audio=yes", diag)
        self.assertIn("model_errors=1", diag)
        self.assertNotIn("+1555", diag)
        self.assertNotIn("Sam", diag)
        self.assertNotRegex(diag, r"Jake:|Lead:")
        self.assertNotIn("+15550100000", joined.split("Call diagnostics")[-1])


class DeployWorkflowTests(unittest.TestCase):
    def test_voice_pytest_pipefail_and_not_a_deployment(self):
        text = (ROOT.parent / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
        self.assertIn("set -o pipefail", text)
        self.assertIn("deployment: false", text)
        self.assertIn("REQUIRE_LIVEKIT", text)


class KnowledgeFilterTests(unittest.TestCase):
    def test_below_threshold_inactive_and_empty(self):
        from knowledge import NO_COMPANY_INFO, filter_hits, format_snippets

        active = {"knowledge/p/d/brochure.pdf"}
        low = filter_hits([{"text": "secret price list", "score": 0.1, "key": "knowledge/p/d/brochure.pdf"}], active)
        self.assertEqual(format_snippets(low), NO_COMPANY_INFO)
        inactive = filter_hits([{"text": "old policy", "score": 0.9, "key": "knowledge/p/gone/old.pdf"}], active)
        self.assertEqual(format_snippets(inactive), NO_COMPANY_INFO)
        empty = filter_hits([], active)
        self.assertEqual(format_snippets(empty), NO_COMPANY_INFO)
        kept = filter_hits([{"text": "We serve Austin", "score": 0.91, "key": "knowledge/p/d/brochure.pdf"}], active)
        self.assertIn("Austin", format_snippets(kept))
        self.assertIn("brochure.pdf", format_snippets(kept))


class SettingsFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_env_settings_without_worker(self):
        from settings import fetch_settings

        data = await fetch_settings()
        self.assertEqual(data["persona_name"], "Jake")
        self.assertEqual(data["voice"], "Charon")
        self.assertEqual(data["voice_engine"], "realtime")
        self.assertEqual(data["voice_model"], "google/gemini-4-live")


class _FakeHandle:
    """Just enough SpeechHandle: playout, interruption flag, done callbacks."""

    def __init__(self, task, allow_interruptions):
        self._task = task
        self.allow_interruptions = allow_interruptions
        self.interrupted = False
        self.id = "speech_fake"

    async def wait_for_playout(self):
        await self._task

    def exception(self):
        return None

    def add_done_callback(self, cb):
        self._task.add_done_callback(lambda _t: cb(self))


class _FakeRealtimeSession(_FakeSession):
    """A session whose llm is a RealtimeModel: say() raises, generate_reply() speaks."""

    def __init__(self, **kw):
        super().__init__(**kw)
        from unittest.mock import MagicMock

        from livekit.agents import llm as lk_llm

        self.llm = MagicMock(spec=lk_llm.RealtimeModel)
        self.replies: list[dict] = []
        self.handles: list[_FakeHandle] = []
        self.play_seconds = 0.05

    def say(self, *_a, **_k):
        raise RuntimeError("trying to generate speech from text without a TTS model")

    def generate_reply(self, **kwargs):
        from types import SimpleNamespace

        self.replies.append(kwargs)
        sess = self

        async def _play():
            if sess.speaks:
                sess.fire("agent_state_changed", SimpleNamespace(old_state="listening", new_state="speaking", created_at=None))
                await asyncio.sleep(sess.play_seconds)
                sess.fire("agent_state_changed", SimpleNamespace(old_state="speaking", new_state="listening", created_at=None))

        handle = _FakeHandle(asyncio.ensure_future(_play()), kwargs.get("allow_interruptions", True))
        self.handles.append(handle)
        self.fire("speech_created", SimpleNamespace(speech_handle=handle, source="generate_reply", user_initiated=True))
        return handle


class EngineSelectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def test_english_defaults_to_realtime(self):
        engine = self.mod._voice_engine
        self.assertEqual(engine({"language": "en-US", "market": "us"}), "realtime")
        self.assertEqual(engine({}), "realtime")
        # Missing or unknown values from /internal/settings fall back to realtime.
        self.assertEqual(engine({"language": "en-US", "voice_engine": ""}), "realtime")
        self.assertEqual(engine({"language": "en-US", "voice_engine": "turbo"}), "realtime")
        self.assertEqual(engine({"language": "en-US", "voice_engine": "REALTIME"}), "realtime")

    def test_bangla_always_runs_the_pipeline(self):
        engine = self.mod._voice_engine
        self.assertEqual(engine({"language": "bn-IN", "market": "bd"}), "pipeline")
        self.assertEqual(engine({"language": "en-US", "market": "bd"}), "pipeline")
        self.assertEqual(engine({"language": "bn-IN", "voice_engine": "realtime"}), "pipeline")

    def test_settings_rollback_to_pipeline(self):
        self.assertEqual(self.mod._voice_engine({"language": "en-US", "voice_engine": "pipeline"}), "pipeline")
        self.assertEqual(self.mod._voice_engine({"language": "en-US", "voice_engine": " Pipeline "}), "pipeline")

    MINI = "openai/gpt-realtime-2.1-mini"

    def test_invalid_voice_maps_to_cedar_on_openai(self):
        voice = lambda v: self.mod._realtime_voice({"voice": v, "voice_model": self.MINI})  # noqa: E731
        for other in ("Alnilam", "Puck", "Charon", "bn-IN-Wavenet-A", "", None, "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc"):
            self.assertEqual(voice(other), "cedar", other)
        for name in ("cedar", "marin", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "alloy"):
            self.assertEqual(voice(name), name)
        self.assertEqual(voice("Marin"), "marin")

    def test_voice_maps_to_charon_on_gemini(self):
        for model in ("google/gemini-4-live", "google/gemini-3.8-live", "google/gemini-3.8-live-extended-thinking", None):
            voice = lambda v: self.mod._realtime_voice({"voice": v, "voice_model": model})  # noqa: E731
            for other in ("cedar", "marin", "bn-IN-Wavenet-A", "", None):
                self.assertEqual(voice(other), "Charon", (model, other))
            for name in ("Charon", "Puck", "Fenrir", "Orus", "Kore", "Aoede", "Leda", "Zephyr", "Alnilam"):
                self.assertEqual(voice(name), name, (model, name))
            self.assertEqual(voice("alnilam"), "Alnilam")  # canonical casing for the API

    def test_realtime_model_setting(self):
        model = self.mod._realtime_model
        self.assertEqual(self.mod.DEFAULT_REALTIME_MODEL, "google/gemini-4-live")
        self.assertEqual(model({}), "google/gemini-4-live")
        for known in (
            "google/gemini-4-live",
            "google/gemini-3.8-live",
            "google/gemini-3.8-live-extended-thinking",
            "openai/gpt-realtime-2.1-mini",
            "openai/gpt-realtime-2.1",
        ):
            self.assertEqual(model({"voice_model": known}), known)
        self.assertEqual(model({"voice_model": "gpt-4o"}), "google/gemini-4-live")
        self.assertEqual(model({"voice_model": "google/gemini-live"}), "google/gemini-4-live")

    def test_realtime_kwargs_per_provider(self):
        from openai.types.realtime import AudioTranscription, RealtimeReasoning

        gemini = self.mod._realtime_model_kwargs({"voice_model": "google/gemini-4-live", "voice": "cedar"})
        self.assertEqual(gemini, {"model": "google/gemini-4-live", "voice": "Charon"})
        flash = self.mod._realtime_model_kwargs({"voice_model": "google/gemini-3.8-live", "voice": "Puck"})
        self.assertEqual(flash, {"model": "google/gemini-3.8-live", "voice": "Puck"})
        thinking = self.mod._realtime_model_kwargs({"voice_model": "google/gemini-3.8-live-extended-thinking"})
        self.assertEqual(set(thinking), {"model", "voice", "reasoning"})
        self.assertEqual(thinking["reasoning"], RealtimeReasoning(effort="low"))
        openai = self.mod._realtime_model_kwargs({"voice_model": self.MINI, "voice": "Charon"})
        self.assertEqual(
            openai,
            {
                "model": self.MINI,
                "voice": "cedar",
                "turn_detection": None,
                "input_audio_transcription": AudioTranscription(model="gpt-4o-mini-transcribe", language="en"),
                "speed": 1.0,
            },
        )

    def test_engine_label_for_session_log(self):
        label = self.mod._engine_label({"language": "en-US", "voice": "cedar"})
        self.assertEqual(label, "engine=realtime model=gemini-4-live voice=Charon")
        legacy = self.mod._engine_label({"language": "en-US", "voice": "Alnilam"})
        self.assertEqual(legacy, "engine=realtime model=gemini-4-live voice=Alnilam")
        thinking = self.mod._engine_label({"voice": "Puck", "voice_model": "google/gemini-3.8-live-extended-thinking"})
        self.assertEqual(thinking, "engine=realtime model=gemini-3.8-live-extended-thinking voice=Puck")
        mini = self.mod._engine_label({"voice": "marin", "voice_model": self.MINI})
        self.assertEqual(mini, "engine=realtime model=gpt-realtime-2.1-mini voice=marin")
        swapped = self.mod._engine_label({"voice": "Alnilam", "voice_model": self.MINI})
        self.assertEqual(swapped, "engine=realtime model=gpt-realtime-2.1-mini voice=cedar")
        self.assertTrue(self.mod._engine_label({"language": "bn-IN", "market": "bd"}).startswith("engine=pipeline"))

    def test_turn_handling_per_provider(self):
        from livekit.agents import inference

        self.assertEqual(self.mod._realtime_turn_handling({}), {"turn_detection": "realtime_llm"})
        openai = self.mod._realtime_turn_handling({"voice_model": self.MINI})
        self.assertIsInstance(openai["turn_detection"], inference.TurnDetector)
        self.assertEqual(openai["interruption"], self.mod.INTERRUPTION_OPTIONS)
        self.assertEqual(self.mod._turns_label({}), "turns=gemini-server-vad")
        self.assertTrue(self.mod._turns_label({"voice_model": self.MINI}).startswith("interruption="))

    def test_make_session_routes_per_engine(self):
        from unittest.mock import MagicMock

        captured: list[dict] = []

        def fake_session(**kwargs):
            captured.append(kwargs)
            return MagicMock()

        with patch.object(self.mod, "AgentSession", side_effect=fake_session), patch.object(
            self.mod, "_build_realtime", return_value="RT"
        ), patch.object(self.mod, "_build_vad", return_value="VAD"), patch.object(
            self.mod, "_build_stt", return_value="STT"
        ), patch.object(self.mod, "_build_tts", return_value="TTS"), patch.object(
            self.mod, "_build_llm", return_value="LLM"
        ), patch.object(self.mod, "_realtime_turn_handling", return_value={"turn_detection": "TD"}):
            self.mod._make_session("", {"language": "en-US", "market": "us"})
            self.mod._make_session("", {"language": "en-US", "voice_engine": "pipeline"})
            self.mod._make_session("", {"language": "bn-IN", "market": "bd"})
        realtime, rollback, bangla = captured
        self.assertEqual(realtime, {"llm": "RT", "vad": "VAD", "turn_handling": {"turn_detection": "TD"}})
        for pipeline in (rollback, bangla):
            self.assertEqual((pipeline["stt"], pipeline["llm"], pipeline["tts"], pipeline["vad"]), ("STT", "LLM", "TTS", "VAD"))

    async def test_real_realtime_session_has_no_stt_tts_and_client_turns(self):
        from livekit.agents import inference

        with patch.dict(os.environ, {"LIVEKIT_API_KEY": "test-key", "LIVEKIT_API_SECRET": "test-secret"}):
            sess = self.mod._make_session(
                "", {"language": "en-US", "market": "us", "voice": "Alnilam", "voice_model": self.MINI}
            )
        self.assertIsInstance(sess.llm, inference.RealtimeModel)
        self.assertIsNone(sess.stt)
        self.assertIsNone(sess.tts)
        self.assertIsNotNone(sess.vad)
        self.assertEqual(sess.llm._opts.voice, "cedar")
        self.assertEqual(sess.llm.model, "openai/gpt-realtime-2.1-mini")
        caps = sess.llm.capabilities
        self.assertFalse(caps.turn_detection)  # server-side turn detection off
        self.assertTrue(caps.user_transcription)  # user_input_transcribed keeps firing
        self.assertIsInstance(sess.options.turn_handling["turn_detection"], inference.TurnDetector)

    async def test_real_gemini_session_keeps_server_turns(self):
        from livekit.agents import inference

        with patch.dict(os.environ, {"LIVEKIT_API_KEY": "test-key", "LIVEKIT_API_SECRET": "test-secret"}):
            sess = self.mod._make_session("", {"language": "en-US", "market": "us", "voice": "cedar"})
        self.assertIsInstance(sess.llm, inference.RealtimeModel)
        self.assertIsNone(sess.stt)
        self.assertIsNone(sess.tts)
        self.assertIsNotNone(sess.vad)
        self.assertEqual(sess.llm.model, "google/gemini-4-live")
        self.assertEqual(sess.llm._opts.voice, "Charon")
        self.assertIsNone(sess.llm._opts.reasoning)
        caps = sess.llm.capabilities
        # Gemini Live through Inference keeps its own turn detection; the
        # framework cannot hand turns to the client for google/ models.
        self.assertTrue(caps.turn_detection)
        self.assertFalse(caps.can_disable_turn_detection)
        self.assertTrue(caps.user_transcription)
        self.assertEqual(sess.options.turn_handling["turn_detection"], "realtime_llm")

    async def test_real_gemini_thinking_session_uses_low_reasoning(self):
        with patch.dict(os.environ, {"LIVEKIT_API_KEY": "test-key", "LIVEKIT_API_SECRET": "test-secret"}):
            sess = self.mod._make_session(
                "", {"language": "en-US", "voice": "Puck", "voice_model": "google/gemini-3.8-live-extended-thinking"}
            )
        self.assertEqual(sess.llm.model, "google/gemini-3.8-live-extended-thinking")
        self.assertEqual(sess.llm._opts.voice, "Puck")
        self.assertEqual(sess.llm._opts.reasoning.effort, "low")


class InterruptionConfigTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    EXPECTED = {
        "mode": "adaptive",
        "min_duration": 0.4,
        "backchannel_boundary": (0.5, 1.0),
        "resume_false_interruption": True,
        "false_interruption_timeout": 1.5,
    }

    def test_options_use_real_keys(self):
        from livekit.agents.voice.turn import InterruptionOptions

        self.assertEqual(self.mod.INTERRUPTION_OPTIONS, self.EXPECTED)
        self.assertLessEqual(set(self.mod.INTERRUPTION_OPTIONS), set(InterruptionOptions.__annotations__))

    def test_both_engines_carry_the_interruption_options(self):
        openai = {"voice_model": "openai/gpt-realtime-2.1-mini"}
        self.assertEqual(self.mod._realtime_turn_handling(openai)["interruption"], self.EXPECTED)
        self.assertEqual(self.mod._session_turn_kwargs()["turn_handling"]["interruption"], self.EXPECTED)

    async def test_session_resolves_the_options(self):
        with patch.dict(os.environ, {"LIVEKIT_API_KEY": "test-key", "LIVEKIT_API_SECRET": "test-secret"}):
            sess = self.mod._make_session("", {"language": "en-US", "voice_model": "openai/gpt-realtime-2.1-mini"})
        resolved = sess.options.interruption
        for key, value in self.EXPECTED.items():
            self.assertEqual(resolved[key], value, key)
        self.assertTrue(resolved["enabled"])

    def test_opener_grace(self):
        self.assertEqual(self.mod.OPENER_GRACE_SECONDS, 1.5)


class SpeakLineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    def _agent(self, session):
        from tools import BookingAgent

        agent = BookingAgent.__new__(BookingAgent)
        agent.voice_session = session
        agent.audio_started = asyncio.Event()
        agent.audio_idle = asyncio.Event()
        agent.audio_idle.set()
        session.on("agent_state_changed", lambda ev: agent.notify_agent_state(ev.new_state))
        return agent

    def test_speak_line_routes_per_engine(self):
        from unittest.mock import MagicMock

        from tools import speak_line

        rt = _FakeRealtimeSession()
        rt.generate_reply = MagicMock(return_value="handle")
        rt.say = MagicMock()
        self.assertEqual(speak_line(rt, "Hi, this is Jake.", False), "handle")
        rt.say.assert_not_called()
        kwargs = rt.generate_reply.call_args.kwargs
        self.assertIn('"Hi, this is Jake."', kwargs["instructions"])
        self.assertIn("word for word", kwargs["instructions"])
        self.assertIs(kwargs["allow_interruptions"], False)
        self.assertEqual(kwargs["tool_choice"], "none")

        pipe = _FakeSession()
        pipe.say = MagicMock(return_value="h2")
        pipe.generate_reply = MagicMock()
        self.assertEqual(speak_line(pipe, "Hi.", True), "h2")
        pipe.say.assert_called_once_with("Hi.", allow_interruptions=True)
        pipe.generate_reply.assert_not_called()

    def test_speak_line_leaves_interruptions_to_gemini(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from tools import server_owns_turns, speak_line

        rt = _FakeRealtimeSession()
        self.assertFalse(server_owns_turns(rt))
        rt.llm.capabilities = SimpleNamespace(turn_detection=True)
        self.assertTrue(server_owns_turns(rt))
        rt.generate_reply = MagicMock(return_value="handle")
        self.assertEqual(speak_line(rt, "Hi, this is Jake.", False), "handle")
        kwargs = rt.generate_reply.call_args.kwargs
        self.assertNotIn("allow_interruptions", kwargs)  # the framework would refuse False
        self.assertEqual(kwargs["tool_choice"], "none")
        self.assertIn('"Hi, this is Jake."', kwargs["instructions"])

    async def test_opener_opens_to_barge_in_after_grace(self):
        rt = _FakeRealtimeSession()
        rt.play_seconds = 0.4
        agent = self._agent(rt)
        spoken = await agent.speak_text("Hi, this is Jake.", interruptible_after=0.1)
        self.assertTrue(spoken)
        self.assertIs(rt.replies[0]["allow_interruptions"], False)  # starts protected
        self.assertTrue(rt.handles[0].allow_interruptions)  # opened after the grace

    async def test_short_line_never_opens_before_grace(self):
        rt = _FakeRealtimeSession()
        rt.play_seconds = 0.05
        agent = self._agent(rt)
        await agent.speak_text("Hi.", interruptible_after=1.5)
        self.assertFalse(rt.handles[0].allow_interruptions)

    async def test_goodbye_uses_generate_reply_on_realtime(self):
        from tools import HANGUP_LINE

        rt = _FakeRealtimeSession()
        agent = self._agent(rt)
        await agent._speak_goodbye()
        self.assertEqual(len(rt.replies), 1)
        self.assertIn(HANGUP_LINE, rt.replies[0]["instructions"])
        self.assertIs(rt.replies[0]["allow_interruptions"], False)

    async def test_goodbye_uses_say_on_pipeline(self):
        from unittest.mock import MagicMock

        from tools import HANGUP_LINE

        pipe = _FakeSession()
        agent = self._agent(pipe)
        real_say = pipe.say
        pipe.say = MagicMock(side_effect=real_say)
        await agent._speak_goodbye()
        pipe.say.assert_called_once_with(HANGUP_LINE, allow_interruptions=False)


class RealtimeEntrypointTests(unittest.IsolatedAsyncioTestCase):
    """entrypoint() on a realtime session: opener via generate_reply, events logged."""

    LEAD = EntrypointFlowTests.LEAD

    def setUp(self):
        self.mod = _import_agent_module()
        if not self.mod:
            self.skipTest("livekit-agents is not installed")

    async def test_opener_and_interruption_logging(self):
        from types import SimpleNamespace

        import tools as tools_mod

        rt = _FakeRealtimeSession()
        rt.play_seconds = 0.3
        ctx, lead, events = EntrypointFlowTests._ctx(self)
        logged: list[tuple[str, str]] = []
        messages: list[str] = []

        async def fake_log_call(phone, lead_name, outcome, reason, *a, **k):
            logged.append((outcome, reason))

        async def record_log(source, msg, detail="", level="error"):
            messages.append(msg)

        patches = [
            patch.dict(os.environ, {"OUTBOUND_TRUNK_ID": "ST_test"}),
            patch.object(self.mod, "_make_session", side_effect=lambda *_a: rt),
            patch.object(self.mod, "log_error", new=record_log),
            patch.object(tools_mod, "log_call", new=fake_log_call),
            patch.object(self.mod.CallRecorder, "attach_session", new=AsyncMock()),
            patch.object(self.mod.CallRecorder, "flush_and_upload", new=AsyncMock(return_value=0)),
            patch.object(self.mod, "OPENER_GRACE_SECONDS", 0.1),
        ]
        for p in patches:
            p.start()
        try:
            entry = asyncio.create_task(self.mod.entrypoint(ctx))
            await EntrypointFlowTests._until(events, "answered")
            for _ in range(100):
                if any(m.startswith("Opening") for m in messages):
                    break
                await asyncio.sleep(0.02)
            rt.fire("agent_false_interruption", SimpleNamespace(resumed=True))
            rt.fire("overlapping_speech", SimpleNamespace(is_interruption=True, agent_ended=False, detection_delay=0.2))
            rt.fire("overlapping_speech", SimpleNamespace(is_interruption=False, agent_ended=False, detection_delay=0.3))
            # A reply the lead talked over.
            cut = rt.generate_reply(instructions="x", allow_interruptions=True)
            cut.interrupted = True
            await cut.wait_for_playout()
            await asyncio.sleep(0.05)
            ctx.room.remote_participants.pop(self.LEAD, None)
            ctx.room.fire("participant_disconnected", lead)
            await asyncio.wait_for(entry, timeout=15)
        finally:
            for p in reversed(patches):
                p.stop()
        opener = rt.replies[0]
        self.assertIn("Got a minute?", opener["instructions"])
        self.assertIs(opener["allow_interruptions"], False)
        self.assertTrue(rt.handles[0].allow_interruptions)
        self.assertEqual(opener["tool_choice"], "none")
        self.assertTrue(any(m.startswith("Agent session started engine=") for m in messages), messages)
        self.assertIn("False interruption — resumed", messages)
        self.assertIn("Barge-in detected", messages)
        self.assertIn("Backchannel ignored — Jake kept talking", messages)
        self.assertIn("Lead interrupted Jake", messages)
        self.assertEqual(logged[0][0], "disconnected")


class ToolTimeoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from tools import BookingAgent
        except ImportError:
            if os.getenv("REQUIRE_LIVEKIT"):
                raise
            self.skipTest("livekit-agents is not installed")
        self.BookingAgent = BookingAgent

    def _agent(self):
        agent = self.BookingAgent.__new__(self.BookingAgent)
        agent.phone_number = "+15551234567"
        agent.market = "us"
        agent._logged = False
        agent._ending = False
        agent._hangup_task = None
        agent._booked_at = None
        return agent

    def test_tool_budget_is_four_seconds(self):
        from api_client import TOOL_TIMEOUT_SECONDS

        self.assertEqual(TOOL_TIMEOUT_SECONDS, 4.0)

    async def test_slow_availability_speaks_fallback(self):
        import tools as tools_mod

        async def slow(*_a, **_k):
            await asyncio.sleep(5)
            return True

        with patch.object(tools_mod, "TOOL_TIMEOUT_SECONDS", 0.05), patch.object(tools_mod, "check_slot", new=slow), patch.object(
            tools_mod, "log_error", new=AsyncMock()
        ):
            result = await self.BookingAgent.check_availability(self._agent(), "2026-12-09", "10:00", "America/Chicago")
        self.assertEqual(result, tools_mod.AVAILABILITY_FALLBACK)
        self.assertIn(tools_mod.TOOL_TROUBLE_LINE, result)
        self.assertNotIn("available America", result)

    async def test_failed_availability_speaks_fallback(self):
        import tools as tools_mod

        with patch.object(tools_mod, "check_slot", new=AsyncMock(side_effect=RuntimeError("HTTP 503"))), patch.object(
            tools_mod, "log_error", new=AsyncMock()
        ):
            result = await self.BookingAgent.check_availability(self._agent(), "2026-12-09", "10:00")
        self.assertEqual(result, tools_mod.AVAILABILITY_FALLBACK)

    async def test_slow_booking_speaks_fallback_and_is_not_booked(self):
        import tools as tools_mod

        async def slow(*_a, **_k):
            await asyncio.sleep(5)
            return "BK1"

        agent = self._agent()
        with patch.object(tools_mod, "TOOL_TIMEOUT_SECONDS", 0.05), patch.object(
            tools_mod, "insert_appointment", new=slow
        ), patch.object(tools_mod, "log_error", new=AsyncMock()):
            result = await self.BookingAgent.book_appointment(
                agent, name="Sam", date="2026-12-09", time="10:00", service="consult"
            )
        self.assertEqual(result, tools_mod.BOOKING_FALLBACK)
        self.assertIn(tools_mod.TOOL_TROUBLE_LINE, result)
        self.assertIsNone(agent._booked_at)
        self.assertIsNone(agent._hangup_task)

    async def test_tool_worker_calls_use_the_tool_timeout(self):
        import db as db_mod
        from api_client import TOOL_TIMEOUT_SECONDS

        req = AsyncMock(return_value={"available": True, "booking_id": "BK1", "next": "x"})
        with patch.object(db_mod, "worker_configured", return_value=True), patch.object(db_mod, "worker_request", new=req):
            await db_mod.check_slot("2026-12-09", "10:00")
            await db_mod.get_next_available("2026-12-09", "10:00")
            await db_mod.insert_appointment("Sam", "+15551234567", "2026-12-09", "10:00", "consult")
        self.assertEqual([c.kwargs.get("timeout") for c in req.await_args_list], [TOOL_TIMEOUT_SECONDS] * 3)

    def test_tool_descriptions_ask_for_a_spoken_lead_in(self):
        for name in ("check_availability", "book_appointment", "search_company_knowledge"):
            doc = getattr(self.BookingAgent, name).__doc__ or ""
            self.assertIn("lead-in out loud first", doc, name)


class StageMetricsTests(unittest.TestCase):
    def test_realtime_ttft_and_eou_delay_rows(self):
        from metrics import stage_rows

        RealtimeModelMetrics = type("RealtimeModelMetrics", (), {"ttft": 0.42})
        EOUMetrics = type("EOUMetrics", (), {"end_of_utterance_delay": 0.31, "transcription_delay": 0.0})
        self.assertEqual(
            stage_rows(RealtimeModelMetrics()), [{"type": "realtime_ttft", "reply_gap_ms": 420.0, "stage_ms": 420.0}]
        )
        self.assertEqual(stage_rows(EOUMetrics()), [{"type": "eou_delay", "reply_gap_ms": 310.0, "stage_ms": 310.0}])
        no_audio = type("RealtimeModelMetrics", (), {"ttft": -1})
        self.assertEqual(stage_rows(no_audio()), [])

    def test_record_posts_stage_rows(self):
        import metrics as metrics_mod

        posted: list[dict] = []

        async def fake_post(row):
            posted.append(row)

        RealtimeModelMetrics = type(
            "RealtimeModelMetrics", (), {"ttft": 0.5, "duration": 1.2, "input_tokens": 10, "output_tokens": 20}
        )
        with patch.object(metrics_mod, "_post", new=fake_post):
            metrics_mod.record_metrics_event(type("Ev", (), {"metrics": RealtimeModelMetrics()})())
        types = [row["type"] for row in posted]
        self.assertIn("realtime_ttft", types)
        self.assertIn("RealtimeModelMetrics", types)


class RealtimePromptTests(unittest.TestCase):
    def test_how_you_sound_section(self):
        from prompts import build_prompt

        text = build_prompt(lead_name="Sam", business_name="Acme", service_type="audit")
        self.assertIn("HOW YOU SOUND", text)
        self.assertIn("contractions", text)
        self.assertIn("At most one per turn", text)
        self.assertIn("Never use the same one twice in a row", text)
        self.assertIn("Do not restart your sentence", text)
        self.assertIn("Before any tool call, say a short lead-in", text)
        self.assertNotIn("No filler", text)
        self.assertIn("Relaxed, friendly, and direct.", text)
        # Booking, timezone and seller framing are unchanged.
        self.assertIn("ALWAYS call check_availability", text)
        self.assertIn("Eastern, Central, Pacific", text)
        self.assertIn("Follow the Seller line in company facts", text)

    def test_stale_worker_template_detection(self):
        from prompts import BANGLA_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT, template_is_current

        self.assertTrue(template_is_current(DEFAULT_SYSTEM_PROMPT, "en-US"))
        stale = DEFAULT_SYSTEM_PROMPT.replace("HOW YOU SOUND", "STYLE")
        self.assertFalse(template_is_current(stale, "en-US"))
        self.assertFalse(template_is_current("", "en-US"))
        self.assertTrue(template_is_current(BANGLA_SYSTEM_PROMPT, "bn-IN"))
        self.assertFalse(template_is_current(DEFAULT_SYSTEM_PROMPT, "bn-IN"))

    def test_worker_copy_matches(self):
        import importlib.util

        from prompts import BANGLA_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT

        path = ROOT.parent / "src" / "neocortex" / "llm" / "prompts.py"
        spec = importlib.util.spec_from_file_location("worker_prompts", path)
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        self.assertEqual(worker.DEFAULT_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT)
        self.assertEqual(worker.BANGLA_SYSTEM_PROMPT, BANGLA_SYSTEM_PROMPT)


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
