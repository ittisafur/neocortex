"""Tests for scripts/brief_bakeoff.py against a fake HTTP server."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "brief_bakeoff.py"
_SPEC = importlib.util.spec_from_file_location("brief_bakeoff", _SCRIPT)
bakeoff = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(bakeoff)


class _Handler(BaseHTTPRequestHandler):
    calls: list[dict] = []

    def log_message(self, format, *args):  # noqa: A003
        return

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).calls.append(body)
        model = body.get("model") or ""
        brief = {
            "verdict": "possible",
            "qualification": {"need": {"rating": "mixed", "reason": "I didn\'t see a way to book online.", "evidence": ["site.booking"]}},
            "headline": "Worth a call: the shop still takes work by phone",
            "angles": [
                {
                    "id": "a1",
                    "title": "Phone path",
                    "hook": "A phone is on the listing.",
                    "cost": "someone looking after hours has to wait until you open",
                    "why_now": "",
                    "service_key": "booking",
                    "evidence": ["listing.phone_present"],
                    "avoid": "",
                }
            ],
        }
        content = "```json\n" + json.dumps(brief)[:-1] + ",}\n```"
        payload = {
            "choices": [
                {
                    "message": {"content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "cost": 0.012 if "sonnet" in model else 0.001,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _serve():
    _Handler.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/v1/chat/completions"


def _lead_file(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "business": {
                    "id": "biz_bake",
                    "name": "Mill Road Plumbing",
                    "industry": "plumbing",
                    "city": "Austin",
                    "state": "TX",
                    "country": "US",
                    "website_url": "https://millroad.example",
                    "phone": "512-555-0100",
                    "review_count": 86,
                    "rating": 4.6,
                    "photo_count": 8,
                    "business_status": "OPERATIONAL",
                },
                "research": {
                    "research_status": "completed",
                    "website_status": "ok",
                    "website_title": "Mill Road Plumbing",
                    "ssl_enabled": 1,
                    "signals_json": json.dumps(
                        {
                            "website_title": "Mill Road Plumbing",
                            "has_booking": False,
                            "has_contact_form": False,
                            "has_phone_cta": True,
                            "has_viewport_meta": True,
                        }
                    ),
                },
                "contacts": [{"first_name": "Riley", "title": "Owner", "is_primary": 1}],
                "enrichment": None,
                "profile": {
                    "name": "Itti",
                    "kind": "freelancer",
                    "services": [],
                    "description": "builds voice AI and web apps",
                },
                "icp": {"target_industries": ["plumbing"]},
            }
        ),
        encoding="utf-8",
    )


def test_bakeoff_hides_model_names_and_records_cost(tmp_path, monkeypatch):
    facts = tmp_path / "lead.json"
    _lead_file(facts)
    server, url = _serve()
    try:
        out = tmp_path / "out"
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        result = bakeoff.run_bakeoff(
            facts_files=[facts],
            models=["anthropic/claude-sonnet-5.6", "deepseek/deepseek-v4.1-flash"],
            out_dir=out,
            api_key="test-key",
            url=url,
            seed=1,
        )
    finally:
        server.shutdown()
        server.server_close()

    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    compare = (out / "compare.txt").read_text(encoding="utf-8")
    blob = json.dumps(results)
    assert "claude-sonnet" not in blob
    assert "deepseek" not in blob
    assert "anthropic/" not in blob
    assert set(key.values()) == {
        "anthropic/claude-sonnet-5.6",
        "deepseek/deepseek-v4.1-flash",
    }
    assert set(key) == {"A", "B"}
    assert len(results["results"]) == 2
    for row in results["results"]:
        assert row["letter"] in key
        assert row["seconds"] >= 0
        assert row["cost"] in {0.012, 0.001}
        assert row["facts_file"] == "lead.json"
        assert "model" not in row
        assert row["cleaned"]["verdict"] in {"strong", "possible", "skip"}
        assert row["error"] == ""
    assert len(_Handler.calls) == 2
    assert {call["model"] for call in _Handler.calls} == set(key.values())
    prompt = json.dumps(_Handler.calls[0]["messages"])
    assert "Mill Road Plumbing" in prompt
    assert "listing.name" in prompt
    assert "512-555-0100" not in prompt
    assert "compare.txt" in result["compare_path"]
    assert "Worth a call" in compare or "verdict:" in compare
    assert "--- A ---" in compare
    assert "--- B ---" in compare
    for call in _Handler.calls:
        assert call["max_tokens"] == 4000
        assert call["reasoning"] == {"enabled": False}
        assert call["response_format"]["type"] == "json_schema"
        assert call["response_format"]["json_schema"]["strict"] is True
        assert call["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    for row in results["results"]:
        assert row["finish_reason"] == "stop"
        assert row["thinking_tokens"] == 0
    assert "thinking_tokens:" in compare
    assert "finish_reason:" in compare


def test_bakeoff_cli_requires_api_key(tmp_path, monkeypatch):
    facts = tmp_path / "lead.json"
    facts.write_text("{}", encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    code = bakeoff.main([str(facts), "--out", str(tmp_path / "out")])
    assert code == 1


def test_assign_letters_is_a_permutation():
    mapping = bakeoff.assign_letters(["m1", "m2", "m3"], seed=7)
    assert set(mapping) == {"m1", "m2", "m3"}
    assert set(mapping.values()) == {"A", "B", "C"}


def test_default_models_never_include_sonnet_or_opus():
    models = bakeoff.default_models()
    blob = " ".join(models).lower()
    assert "sonnet" not in blob
    assert "opus" not in blob
    assert models
    assert bakeoff._DEFAULT_MODELS == tuple(models)


def test_bakeoff_parallel_runs_all_models(tmp_path, monkeypatch):
    facts = tmp_path / "lead.json"
    _lead_file(facts)
    server, url = _serve()
    try:
        out = tmp_path / "out"
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        bakeoff.run_bakeoff(
            facts_files=[facts],
            models=["anthropic/claude-haiku-5.5", "deepseek/deepseek-v4.1-flash"],
            out_dir=out,
            api_key="test-key",
            url=url,
            seed=1,
            parallel=2,
        )
    finally:
        server.shutdown()
        server.server_close()
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert len(results["results"]) == 2
    assert len(_Handler.calls) == 2
    assert all(row["error"] == "" for row in results["results"])


def test_bakeoff_retries_json_object_after_schema_400(tmp_path):
    facts = tmp_path / "lead.json"
    _lead_file(facts)

    class _RejectSchema(_Handler):
        calls: list[dict] = []

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            type(self).calls.append(body)
            if (body.get("response_format") or {}).get("type") == "json_schema":
                raw = b'{"error":"schema"}'
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            brief = {
                "verdict": "possible",
                "qualification": {"need": {"rating": "mixed", "reason": "I didn\'t see a way to book online.", "evidence": ["site.booking"]}},
                "headline": "Worth a call: the shop still takes work by phone",
                "angles": [],
            }
            payload = {
                "choices": [
                    {
                        "message": {"content": json.dumps(brief)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"cost": 0.001, "reasoning_tokens": 0},
            }
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    _RejectSchema.calls = []
    from http.server import ThreadingHTTPServer
    import threading

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RejectSchema)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    url = f"http://{host}:{port}/v1/chat/completions"
    try:
        bakeoff.run_bakeoff(
            facts_files=[facts],
            models=["deepseek/deepseek-v4.1-flash"],
            out_dir=tmp_path / "out",
            api_key="test-key",
            url=url,
            seed=1,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert any((c.get("response_format") or {}).get("type") == "json_schema" for c in _RejectSchema.calls)
    assert any((c.get("response_format") or {}).get("type") == "json_object" for c in _RejectSchema.calls)
    results = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    assert results["results"][0]["error"] == ""
