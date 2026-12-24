"""Pure tests for `neocortex.llm.router` — no fakes, no I/O, plain CPython."""

from __future__ import annotations

import pytest

from neocortex.llm.router import known_providers, next_tier, route
from neocortex.llm.types import Tier


def test_analysis_default_chain_order_and_content():
    chain = route("analysis")

    assert [plan.tier for plan in chain] == [Tier.NONE, Tier.CHEAP, Tier.FREE, Tier.CHEAP]
    assert [plan.provider for plan in chain] == [
        "rules",
        "openrouter",
        "workers-ai",
        "deepseek",
    ]

    rules, openrouter, workers_ai, deepseek = chain
    assert rules.model == "deterministic-scoring"
    assert rules.daily_cap_credits is None
    assert openrouter.model == "deepseek/deepseek-chat-v3"
    assert workers_ai.model == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert deepseek.model == "deepseek-chat"


def test_analysis_quality_floor_free_drops_rules_tier():
    chain = route("analysis", quality_floor=Tier.FREE)

    assert all(plan.tier is not Tier.NONE for plan in chain)
    assert [plan.provider for plan in chain] == ["openrouter", "workers-ai", "deepseek"]


def test_analysis_quality_floor_cheap_keeps_only_cheap_tier():
    chain = route("analysis", quality_floor=Tier.CHEAP)

    assert [plan.provider for plan in chain] == ["openrouter", "deepseek"]
    assert all(plan.tier is Tier.CHEAP for plan in chain)


def test_embedding_chain_is_single_free_workers_ai_entry():
    chain = route("embedding")

    assert len(chain) == 1
    plan = chain[0]
    assert plan.tier is Tier.FREE
    assert plan.provider == "workers-ai"
    assert plan.model == "@cf/baai/bge-m3"


def test_classification_chain_starts_with_rules_and_ends_with_deepseek():
    chain = route("classification")

    assert chain[0].provider == "rules"
    assert chain[0].tier is Tier.NONE
    assert chain[-1].provider == "deepseek"
    assert chain[-1].tier is Tier.CHEAP


@pytest.mark.parametrize("task", ["dossier", "icp_generation"])
def test_dossier_and_icp_chains_have_no_deterministic_rules_step(task):
    chain = route(task)

    assert all(plan.provider != "rules" for plan in chain)
    assert chain[0].provider == "openrouter"
    assert chain[0].tier is Tier.CHEAP
    assert chain[-1].tier is Tier.CHEAP


def test_route_unknown_task_raises_value_error():
    with pytest.raises(ValueError, match="unknown task"):
        route("not-a-real-task")


def test_next_tier_degradation_order():
    assert next_tier(Tier.NONE) is Tier.FREE
    assert next_tier(Tier.FREE) is Tier.CHEAP
    assert next_tier(Tier.CHEAP) is None


def test_lead_brief_pitch_and_fact_check_chains():
    brief = route("lead_brief")
    pitch = route("pitch")
    check = route("fact_check")
    assert [plan.model for plan in brief] == [
        "deepseek/deepseek-v4.1-flash",
        "anthropic/claude-haiku-5.5",
        "@cf/zai-org/glm-4.7-flash",
    ]
    assert [plan.model for plan in pitch] == [plan.model for plan in brief]
    assert check[0].model == "anthropic/claude-haiku-5.5"
    assert check[1].model == "deepseek/deepseek-v4.1-flash"
    assert check[2].provider == "workers-ai"
    assert check[2].model == "@cf/zai-org/glm-4.7-flash"
    assert route("analysis")[2].model == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    analysis = route("analysis")
    assert analysis[1].model == "deepseek/deepseek-chat-v3"


def test_known_providers_excludes_rules():
    providers = known_providers()

    assert "rules" not in providers
    assert {"workers-ai", "openrouter", "deepseek", "gemini"} <= providers
