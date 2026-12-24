"""HTTP routes for the LLM package.

The only module in `neocortex.llm` allowed to know about D1 request wiring
(besides `budget.py`'s pure I/O functions) — see the package docstring in
`neocortex.llm.__init__`.
"""

from __future__ import annotations

from fastapi import Depends
from starlette.responses import Response

from neocortex.api.deps import get_db, require_operator
from neocortex.api.errors import domain_router
from neocortex.api.responses import json_response
from neocortex.db.d1 import D1
from neocortex.llm import budget
from neocortex.llm.router import known_providers

router = domain_router(auth=require_operator)


@router.get("/api/llm/budget")
async def budget_today(db: D1 = Depends(get_db)) -> Response:
    usage: dict[str, dict] = {}
    for provider in sorted(known_providers()):
        usage[provider] = await budget.usage_today(db, provider)
    return json_response({"ok": True, "usage": usage})
