"""Ordered route modules. A module with `router` is mounted; otherwise `handle` is bridged.

Keep today's dispatch order. ICP import stays before scout so
`POST /api/campaigns/from-icp` is claimed before `/api/campaigns/*`.
Converted modules add `router` in their own file; do not edit this list
except to insert a new module in the right place.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from types import ModuleType

ROUTE_MODULES = (
    "neocortex.auth.routes",
    "neocortex.llm.routes",
    "neocortex.jobs.routes",
    "neocortex.knowledge.routes",
    "neocortex.knowledge.search_routes",
    "neocortex.scout.icp_routes",
    "neocortex.scout.insights_routes",
    "neocortex.scout.routes",
    "neocortex.voice.internal_routes",
    "neocortex.voice.webhook_routes",
    "neocortex.voice.routes",
)


def iter_route_modules() -> Iterator[ModuleType]:
    for name in ROUTE_MODULES:
        yield importlib.import_module(name)
