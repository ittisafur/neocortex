"""Pydantic models for LLM provider payloads."""

from __future__ import annotations

from typing import Any

from neocortex.schemas import TolerantModel


class ChatCompletionPayload(TolerantModel):
    """OpenAI-style completion or Workers AI `{response}` body.

    `choices` stays loosely typed: a non-list truthy value falls through to
    `response`, matching `extract_message_text`.
    """

    choices: Any = None
    response: Any = ""
