"""LLM completion payload model."""

from neocortex.llm.complete import extract_message_text
from neocortex.llm.schemas import ChatCompletionPayload


def test_chat_completion_payload_reads_openai_and_workers_shapes():
    openai = ChatCompletionPayload.model_validate(
        {"choices": [{"message": {"content": "hello"}}], "extra": 1}
    )
    assert openai.choices[0]["message"]["content"] == "hello"
    workers = ChatCompletionPayload.model_validate({"response": "from-ai"})
    assert workers.response == "from-ai"
    assert extract_message_text({"response": "from-ai"}) == "from-ai"


def test_chat_completion_payload_bad_optional_field_falls_back():
    parsed = ChatCompletionPayload.model_validate({"choices": None, "response": None})
    assert parsed.choices is None
    assert extract_message_text({"choices": None, "response": None}) == ""
    assert extract_message_text({"choices": "ab", "response": "r"}) == "r"
