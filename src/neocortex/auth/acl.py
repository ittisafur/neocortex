"""Row-level viewer scope for desk data (campaigns / businesses).

Machine Bearer and superadmin sessions are unrestricted; everyone else is
scoped to rows they created (campaigns.created_by_user_id).
"""

from __future__ import annotations

from typing import Any

from neocortex.auth.middleware import desk_session_user, machine_auth_ok
from neocortex.auth.roles import is_superadmin


async def viewer_scope(request: Any, env: Any) -> tuple[str | None, bool]:
    """Return ``(user_id, unrestricted)`` for the current request.

    - Machine AGENT/SCOUT Bearer → ``(None, True)``
    - Superadmin session → ``(user_id, True)``
    - Other session → ``(user_id, False)``
    - No identity (should not happen after ``require_operator_auth``) →
      ``(None, False)``
    """
    if machine_auth_ok(request, env):
        return None, True

    user = await desk_session_user(request, env)
    if user is None:
        return None, False

    user_id = str(user.get("id") or "") or None
    return user_id, is_superadmin(user.get("email"), user.get("role"))
