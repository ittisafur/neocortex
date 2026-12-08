"""Unit tests for shared voice prompt templates in `neocortex.llm.prompts`."""

from __future__ import annotations

from pathlib import Path

import neocortex.llm.prompts as prompts_mod
import neocortex.voice.internal_routes as routes_mod
from neocortex.llm.prompts import BANGLA_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT, seller_framing


def test_default_system_prompt_has_key_placeholders():
    for marker in ("{persona_name}", "{business_name}", "{company_facts}"):
        assert marker in DEFAULT_SYSTEM_PROMPT


def test_bangla_system_prompt_has_key_placeholders():
    for marker in ("{persona_name}", "{business_name}", "{company_facts}"):
        assert marker in BANGLA_SYSTEM_PROMPT


def test_internal_routes_imports_prompts_from_shared_module():
    assert routes_mod.DEFAULT_SYSTEM_PROMPT is prompts_mod.DEFAULT_SYSTEM_PROMPT
    assert routes_mod.BANGLA_SYSTEM_PROMPT is prompts_mod.BANGLA_SYSTEM_PROMPT
    source = Path(routes_mod.__file__).read_text(encoding="utf-8")
    assert "from neocortex.llm.prompts import" in source
    assert "DEFAULT_SYSTEM_PROMPT =" not in source


def test_seller_framing_freelancer_is_first_person_singular():
    line = seller_framing("freelancer", "Jane Doe Design")
    assert line.startswith("Seller: Jane Doe Design is an independent freelancer")
    assert '"I"' in line
    assert 'Never say "we" or "our team"' in line


def test_seller_framing_agency_speaks_as_the_team():
    line = seller_framing("agency", "Northwind Studio")
    assert line.startswith("Seller: Northwind Studio is a small agency")
    assert '"we", "our team"' in line


def test_seller_framing_unknown_kind_is_neutral():
    assert seller_framing("", "X") == ""
    assert seller_framing(None, "X") == ""
    assert seller_framing("enterprise", "X") == ""


def test_voice_templates_defer_to_seller_line_and_are_accepted():
    for template in (DEFAULT_SYSTEM_PROMPT, BANGLA_SYSTEM_PROMPT):
        assert "Follow the Seller line in company facts" in template
        assert routes_mod._template_body_ok(template)
    assert "someone from the team" not in DEFAULT_SYSTEM_PROMPT


def test_stale_stored_template_without_seller_line_is_refreshed():
    stale = DEFAULT_SYSTEM_PROMPT.replace("Follow the Seller line in company facts", "")
    assert not routes_mod._template_body_ok(stale)


def test_english_template_has_speech_guidance_and_still_passes_self_heal():
    assert "HOW YOU SOUND" in DEFAULT_SYSTEM_PROMPT
    assert "Before any tool call, say a short lead-in" in DEFAULT_SYSTEM_PROMPT
    assert "Do not restart your sentence" in DEFAULT_SYSTEM_PROMPT
    assert routes_mod._template_body_ok(DEFAULT_SYSTEM_PROMPT)


def test_voice_agent_copy_matches_worker_templates():
    import importlib.util

    path = Path(__file__).resolve().parents[2] / "voice" / "prompts.py"
    spec = importlib.util.spec_from_file_location("voice_prompts", path)
    assert spec and spec.loader
    voice = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(voice)
    assert voice.DEFAULT_SYSTEM_PROMPT == DEFAULT_SYSTEM_PROMPT
    assert voice.BANGLA_SYSTEM_PROMPT == BANGLA_SYSTEM_PROMPT


def test_stored_english_template_without_speech_section_is_refreshed():
    import asyncio
    from unittest.mock import AsyncMock, patch

    stale = DEFAULT_SYSTEM_PROMPT.replace("HOW YOU SOUND", "")
    repo = AsyncMock()
    repo.get.return_value = {"body": stale}
    with patch.object(routes_mod, "PromptTemplatesRepo", return_value=repo):
        body = asyncio.run(routes_mod.get_prompt_template(object(), "en-US"))
    assert body == DEFAULT_SYSTEM_PROMPT
    repo.upsert.assert_awaited_once_with("default", DEFAULT_SYSTEM_PROMPT)
