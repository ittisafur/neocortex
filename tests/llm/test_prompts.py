"""Unit tests for shared voice prompt templates in `neocortex.llm.prompts`."""

from __future__ import annotations

from pathlib import Path

import neocortex.llm.prompts as prompts_mod
import neocortex.voice.internal_routes as routes_mod
from neocortex.llm.prompts import BANGLA_SYSTEM_PROMPT, DEFAULT_SYSTEM_PROMPT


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
