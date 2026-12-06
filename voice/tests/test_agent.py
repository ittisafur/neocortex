#!/usr/bin/env python3
"""Agent-side POC tests. Run from repo root or agent/."""

from __future__ import annotations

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
            phone_number="+8801790919955",
            language="bn-IN",
            market="bd",
            timezone="Asia/Dhaka",
            time_format="12h",
        )
        self.assertIn("Assalamu alaikum", text)
        self.assertIn("call kortesi", text)
        self.assertIn("Asia/Dhaka", text)
        self.assertIn("sokal 10", text)
        self.assertIn("880 17 9091 9955", text)
        self.assertNotIn("Eastern, Central, Pacific", text)
        self.assertNotIn("Silence ~5s", text)
        self.assertEqual(spoken_phone("+8801790919955"), "880 17 9091 9955")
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


class AgentSourceTests(unittest.TestCase):
    def test_dial_first_and_state_events(self):
        source = (ROOT / "agent.py").read_text(encoding="utf-8")
        dial_at = source.index("wait_until_answered=True")
        answered_at = source.index("Call ANSWERED")
        started_at = source.index('"Agent session started"')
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
        self.assertLess(drop_block.index("await log_call("), drop_block.index("await _flush_recordings()"))
        self.assertIn('outcome = "operator_dropped" if dropped else "disconnected"', source)
        self.assertIn("try_e164", source)
        self.assertNotIn("Native-audio model — skipping generate_reply", source)
        self.assertNotIn("status_file", source)
        self.assertIn("agent.speak_text(opening, allow_interruptions=False)", source)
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
        self.assertNotIn("_mute_lead(session, False)", source)
        self.assertIn("set_audio_enabled", source)
        self.assertIn("_mute_lead", source)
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
        self.assertIn("RoomOutputOptions", source)
        self.assertIn("stt=deepgram tts=cartesia", source)
        self.assertIn("from livekit.plugins import google, silero", source)
        self.assertNotIn("from livekit.plugins import silero", source)
        self.assertIn("session build failed", source)
        self.assertIn("logged_transcript", source)
        self.assertIn('speaker == "Lead"', source)
        self.assertIn("end_name = str(settings.get(\"vad_end_sensitivity\") or \"HIGH\")", source)

    def test_end_call_speaks_once_then_shutdown(self):
        tools = (ROOT / "tools.py").read_text(encoding="utf-8")
        self.assertIn("HANGUP_LINE", tools)
        self.assertIn("speak_text(HANGUP_LINE, allow_interruptions=False)", tools)
        self.assertIn('shutdown("end_call")', tools)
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
        self.assertNotIn("generate_reply", tools)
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
            "+8801790919955": "+8801790919955",
            "+880 1790919955": "+8801790919955",
            "+880 17 9091 9955": "+8801790919955",
            "+880-1790-919955": "+8801790919955",
            "+880–1790–919955": "+8801790919955",
            "+1 (409) 916-8588": "+14099168588",
            "+1-409-916-8588": "+14099168588",
            "+880.1790.919955": "+8801790919955",
            "tel:+8801790919955": "+8801790919955",
            "TEL:+880 17 9091 9955": "+8801790919955",
            "008801790919955": "+8801790919955",
            "00 880 1790 919955": "+8801790919955",
            "+880\u00a01790919955": "+8801790919955",
            "+880\u200917 9091 9955": "+8801790919955",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(to_e164(raw), expected)

    def test_rejects_missing_country_code(self):
        from phone import COUNTRY_CODE_ERROR, to_e164

        with self.assertRaises(ValueError) as err:
            to_e164("(409) 916-8588")
        self.assertEqual(str(err.exception), COUNTRY_CODE_ERROR)
        with self.assertRaises(ValueError):
            to_e164("1790919955")

    def test_rejects_empty_and_length(self):
        from phone import to_e164

        with self.assertRaises(ValueError):
            to_e164("")
        with self.assertRaises(ValueError):
            to_e164("+123")
        with self.assertRaises(ValueError):
            to_e164("+1234567890123456")


class WorkerSourceTests(unittest.TestCase):
    def test_empty_timeout_and_redial(self):
        # sales-agent layout: TypeScript Worker at repo-root src/index.ts.
        # neocortex uses a Python Worker under src/neocortex/ — Worker contract
        # coverage lives in repo tests/voice/; skip this source-sniff here.
        worker_ts = ROOT.parent / "src" / "index.ts"
        if not worker_ts.is_file():
            self.skipTest("TypeScript Worker src/index.ts not present (neocortex Python Worker)")
        source = worker_ts.read_text(encoding="utf-8")
        self.assertIn("emptyTimeout: 45", source)
        self.assertIn('from "./phone"', source)
        self.assertIn("toE164", source)
        phone_ts = (ROOT.parent / "src" / "phone.ts").read_text(encoding="utf-8")
        self.assertIn("export function toE164", phone_ts)
        self.assertIn("tel:", phone_ts)
        self.assertIn("country code", phone_ts)
        self.assertIn("/internal/redial", source)
        self.assertIn("company_profile_id", source)
        self.assertIn("/api/profiles", source)
        self.assertIn("/internal/profile", source)
        self.assertIn("/internal/knowledge/search", source)
        self.assertIn("KNOWLEDGE_INDEX", source)
        self.assertIn("processKnowledgeIndex", source)
        self.assertIn("/api/call-status", source)
        self.assertIn("/api/call-progress", source)
        self.assertIn("/api/recordings", source)
        self.assertIn("/internal/recordings", source)
        self.assertIn("countActiveRooms", source)
        drop_fn = source[source.index("function isLineIdentity") : source.index("async function roomsForPhone")]
        self.assertIn("updateRoomMetadata", drop_fn)
        self.assertIn("removeParticipant", drop_fn)
        self.assertIn("operator_drop", drop_fn)
        self.assertIn("isLineIdentity", drop_fn)
        self.assertIn("writeCallRow", drop_fn)
        self.assertLess(drop_fn.index("updateRoomMetadata"), drop_fn.index("deleteRoom"))
        self.assertIn("sip_", drop_fn)
        self.assertIn("browser-", drop_fn)
        self.assertIn("Saving tape", source)
        self.assertIn("roomEgressConfig", source)
        self.assertIn("agentRecordingKey", source)
        self.assertNotIn('kind: "mix", r2_key: mixKey(roomName)', source)
        rec = (ROOT.parent / "src" / "recordings.ts").read_text(encoding="utf-8")
        self.assertIn("classifyRecordingKey", rec)
        self.assertIn("forcePathStyle: true", rec)
        self.assertIn("agentRecordingKey", rec)
        self.assertIn("pickTapesForCall", rec)
        self.assertIn("dedupeRecordingKinds", rec)
        self.assertIn('name.startsWith("lead.")', rec)
        self.assertIn('ext === "ogg"', rec)
        self.assertIn("roomPhase", source)
        desk = (ROOT.parent / "web" / "src" / "pages" / "DialPage.tsx").read_text(encoding="utf-8")
        query = (ROOT.parent / "web" / "src" / "lib" / "query.ts").read_text(encoding="utf-8")
        bookings = (ROOT.parent / "web" / "src" / "pages" / "BookingsPage.tsx").read_text(encoding="utf-8")
        explain = (ROOT.parent / "web" / "src" / "lib" / "explain.ts").read_text(encoding="utf-8")
        phone_web = (ROOT.parent / "web" / "src" / "lib" / "phone.ts").read_text(encoding="utf-8")
        transcript = (ROOT.parent / "web" / "src" / "components" / "TranscriptModal.tsx").read_text(encoding="utf-8")
        db = (ROOT.parent / "src" / "db" / "index.ts").read_text(encoding="utf-8")
        self.assertIn("/api/call-progress", query)
        self.assertIn("useCallProgress", desk)
        self.assertIn("company_profile_id", desk)
        self.assertNotIn('name="business_name"', desk)
        self.assertNotIn('defaultValue="our service"', desk)
        self.assertIn("toE164", phone_web)
        self.assertIn("Jake is alone", desk)
        self.assertIn("Saving tape", desk)
        self.assertIn("Hangs up the phone", desk)
        worker_explain = (ROOT.parent / "src" / "call-explain.ts").read_text(encoding="utf-8")
        self.assertIn("Jake is alone", worker_explain)
        self.assertIn("explainOutcome", explain)
        self.assertIn("/api/recordings", query)
        self.assertIn("No tape yet", transcript)
        self.assertIn("Saving tape", transcript)
        self.assertIn("ensureCallLogsRoomColumn", db)
        self.assertIn("collectRecordings", source)
        self.assertIn("Saved slots only", bookings)
        self.assertIn("outcome} = 'booked'", db)
        self.assertIn("Both sides", transcript)
        self.assertNotIn("emptyTimeout: 300", source)
        self.assertNotIn("emptyTimeout: 180", source)
        self.assertIn("formatIsoLocal", explain)
        self.assertIn("zoneParts", db)
        self.assertIn("time_format", db)
        self.assertNotIn("toISOString().slice(11, 16)", db)
        gates = (ROOT.parent / "src" / "gates.ts").read_text(encoding="utf-8")
        self.assertIn("/api/gates", source)
        self.assertIn("/internal/gates", source)
        self.assertIn("banglaBlocked", source)
        self.assertIn("coerceUnlockedSettings", source)
        self.assertIn("hello_test", source)
        self.assertIn("BANGLA_VOICES", db)
        self.assertIn("gate_en_hello_room", gates)
        self.assertIn("wantsBangla", gates)
        self.assertIn("jakeVoiced", gates)
        self.assertIn("jake_voiced", source)
        self.assertIn("bangla_unlocked", gates)
        self.assertIn("GateStrip", desk)
        self.assertIn("hello_test", desk)
        sandbox = (ROOT.parent / "web" / "src" / "pages" / "SandboxPage.tsx").read_text(encoding="utf-8")
        agent_page = (ROOT.parent / "web" / "src" / "pages" / "AgentPage.tsx").read_text(encoding="utf-8")
        self.assertIn("English hello test", sandbox)
        self.assertIn("Bangla hello", sandbox)
        self.assertIn("GateStrip", sandbox)
        self.assertIn("Bangla — locked", agent_page)
        self.assertIn("GateStrip", agent_page)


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
        self.assertEqual(data["voice"], "Puck")


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
