#!/usr/bin/env python3
"""Backfill soft FKs on neocortex-db after Scout/Atlas/Voice import.

Targets (unambiguous matches only):
  - campaigns.icp_id ← icps.id when atlas_icp_id matches an existing ICP,
    or when atlas_profile_id has exactly one approved ICP
  - call_tasks.business_id ← businesses.id when phone normalizes to a unique
    E.164 among businesses

Dry-run by default (prints planned UPDATEs). Pass --apply to execute via
`wrangler d1 execute … --remote` in small batches.

Requires migration 0006 (`campaigns.icp_id` column). If missing, the script
exits with apply instructions.

Usage (from repo root):
  python3 infra/scripts/backfill_fks.py
  python3 infra/scripts/backfill_fks.py --apply
  python3 infra/scripts/backfill_fks.py --database neocortex-db --batch-size 25
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = "neocortex-db"
DEFAULT_BATCH = 25


def _run(cmd: list[str], *, capture: bool = True) -> str:
    print("+", " ".join(cmd), file=sys.stderr)
    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        text=True,
        capture_output=capture,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{err}")
    return proc.stdout or ""


def _strip_wrangler_banner(stdout: str) -> str:
    for i, ch in enumerate(stdout):
        if ch in "{[":
            return stdout[i:]
    raise ValueError(f"no JSON in wrangler output:\n{stdout[:500]}")


def _d1_json(database: str, sql: str) -> list[dict[str, Any]]:
    out = _run(
        [
            "npx",
            "wrangler",
            "d1",
            "execute",
            database,
            "--remote",
            "--json",
            f"--command={sql}",
        ]
    )
    payload = json.loads(_strip_wrangler_banner(out))
    if not isinstance(payload, list) or not payload:
        raise RuntimeError(f"unexpected d1 response: {payload!r}")
    block = payload[0]
    if not block.get("success", True):
        raise RuntimeError(f"d1 error: {block}")
    return list(block.get("results") or [])


def _d1_execute(database: str, sql: str) -> None:
    """Run a non-SELECT statement (no --json required for apply path)."""
    _run(
        [
            "npx",
            "wrangler",
            "d1",
            "execute",
            database,
            "--remote",
            f"--command={sql}",
        ],
        capture=True,
    )


def _sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def table_columns(database: str, table: str) -> set[str]:
    rows = _d1_json(database, f"PRAGMA table_info({table});")
    return {str(r["name"]) for r in rows}


def to_e164(phone: str) -> str | None:
    """Normalize US-centric phone strings to +E.164; None if unusable."""
    if not phone or not str(phone).strip():
        return None
    digits = re.sub(r"\D+", "", str(phone))
    if not digits:
        return None
    if len(digits) == 10:
        digits = "1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if 8 <= len(digits) <= 15:
        return "+" + digits
    return None


def plan_campaign_icp_updates(
    campaigns: list[dict[str, Any]],
    icps_by_id: dict[str, dict[str, Any]],
    approved_by_profile: dict[str, list[str]],
) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Return (updates, skips). updates = (campaign_id, icp_id, reason)."""
    updates: list[tuple[str, str, str]] = []
    skips: list[str] = []
    for camp in campaigns:
        cid = str(camp["id"])
        current = str(camp.get("icp_id") or "")
        if current:
            continue
        atlas_icp = str(camp.get("atlas_icp_id") or "").strip()
        profile = str(camp.get("atlas_profile_id") or "").strip()

        if atlas_icp and atlas_icp in icps_by_id:
            updates.append((cid, atlas_icp, "atlas_icp_id→icps.id"))
            continue

        if profile:
            approved = approved_by_profile.get(profile) or []
            if len(approved) == 1:
                updates.append((cid, approved[0], "single approved icp for atlas_profile_id"))
                continue
            if len(approved) > 1:
                skips.append(f"{cid}: ambiguous ({len(approved)} approved icps for {profile})")
                continue

        if atlas_icp and atlas_icp not in icps_by_id:
            skips.append(f"{cid}: atlas_icp_id={atlas_icp} not in icps")
            continue

        skips.append(f"{cid}: no atlas_icp_id / approved profile icp")
    return updates, skips


def plan_call_task_business_updates(
    tasks: list[dict[str, Any]],
    phone_to_biz: dict[str, list[str]],
) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Return (updates, skips). updates = (task_id, business_id, reason)."""
    updates: list[tuple[str, str, str]] = []
    skips: list[str] = []
    for task in tasks:
        tid = str(task["id"])
        current = str(task.get("business_id") or "")
        if current:
            continue
        e164 = to_e164(str(task.get("phone") or ""))
        if not e164:
            skips.append(f"{tid}: unparseable phone {task.get('phone')!r}")
            continue
        matches = phone_to_biz.get(e164) or []
        if len(matches) == 1:
            updates.append((tid, matches[0], f"unique phone {e164}"))
        elif len(matches) == 0:
            skips.append(f"{tid}: no business for phone {e164}")
        else:
            skips.append(f"{tid}: ambiguous phone {e164} → {len(matches)} businesses")
    return updates, skips


def apply_updates(
    database: str,
    table: str,
    column: str,
    updates: list[tuple[str, str, str]],
    batch_size: int,
) -> int:
    applied = 0
    for start in range(0, len(updates), batch_size):
        batch = updates[start : start + batch_size]
        stmts: list[str] = []
        for row_id, value, _reason in batch:
            stmts.append(
                f"UPDATE {table} SET {column}={_sql_quote(value)} "
                f"WHERE id={_sql_quote(row_id)} AND ({column}='' OR {column} IS NULL);"
            )
        sql = " ".join(stmts)
        _d1_execute(database, sql)
        applied += len(batch)
        print(f"applied {table}.{column}: {applied}/{len(updates)}", file=sys.stderr)
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=DEFAULT_DB)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute UPDATEs on remote D1 (default: dry-run print only)",
    )
    args = parser.parse_args(argv)

    cols = table_columns(args.database, "campaigns")
    if "icp_id" not in cols:
        print(
            "ERROR: campaigns.icp_id missing. Apply migration 0006 first:\n"
            "  npx wrangler d1 migrations apply neocortex-db --remote\n"
            "  # or: uv run pywrangler d1 migrations apply neocortex-db --remote",
            file=sys.stderr,
        )
        return 2

    campaigns = _d1_json(
        args.database,
        "SELECT id, icp_id, atlas_icp_id, atlas_profile_id FROM campaigns;",
    )
    icp_rows = _d1_json(
        args.database,
        "SELECT id, profile_id, status FROM icps;",
    )
    icps_by_id = {str(r["id"]): r for r in icp_rows}
    approved_by_profile: dict[str, list[str]] = {}
    for r in icp_rows:
        if str(r.get("status") or "").lower() != "approved":
            continue
        approved_by_profile.setdefault(str(r["profile_id"]), []).append(str(r["id"]))

    camp_updates, camp_skips = plan_campaign_icp_updates(
        campaigns, icps_by_id, approved_by_profile
    )
    empty_icp = sum(1 for c in campaigns if not str(c.get("icp_id") or ""))

    tasks = _d1_json(
        args.database,
        "SELECT id, phone, company_name, business_id FROM call_tasks;",
    )
    businesses = _d1_json(
        args.database,
        "SELECT id, phone FROM businesses WHERE phone != '';",
    )
    phone_to_biz: dict[str, list[str]] = {}
    for b in businesses:
        e164 = to_e164(str(b.get("phone") or ""))
        if not e164:
            continue
        phone_to_biz.setdefault(e164, []).append(str(b["id"]))

    task_updates, task_skips = plan_call_task_business_updates(tasks, phone_to_biz)
    empty_biz = sum(1 for t in tasks if not str(t.get("business_id") or ""))

    print("=== campaigns.icp_id ===")
    print(f"rows with empty icp_id: {empty_icp}")
    print(f"planned UPDATEs (unambiguous): {len(camp_updates)}")
    for cid, icp_id, reason in camp_updates:
        sql = (
            f"UPDATE campaigns SET icp_id={_sql_quote(icp_id)} "
            f"WHERE id={_sql_quote(cid)} AND (icp_id='' OR icp_id IS NULL);"
        )
        print(f"-- {reason}")
        print(sql)
    if camp_skips:
        print(f"skipped (ambiguous/missing): {len(camp_skips)}")
        for line in camp_skips:
            print(f"  skip: {line}")

    print("=== call_tasks.business_id ===")
    print(f"rows with empty business_id: {empty_biz}")
    print(f"planned UPDATEs (unique E.164): {len(task_updates)}")
    for tid, biz_id, reason in task_updates:
        sql = (
            f"UPDATE call_tasks SET business_id={_sql_quote(biz_id)} "
            f"WHERE id={_sql_quote(tid)} AND (business_id='' OR business_id IS NULL);"
        )
        print(f"-- {reason}")
        print(sql)
    if task_skips:
        print(f"skipped (ambiguous/missing): {len(task_skips)}")
        for line in task_skips:
            print(f"  skip: {line}")

    if not args.apply:
        print(
            "\nDry-run only. Re-run with --apply to execute planned UPDATEs.",
            file=sys.stderr,
        )
        return 0

    n_camp = apply_updates(
        args.database, "campaigns", "icp_id", camp_updates, args.batch_size
    )
    n_task = apply_updates(
        args.database, "call_tasks", "business_id", task_updates, args.batch_size
    )
    print(
        f"\nApplied: campaigns.icp_id={n_camp}, call_tasks.business_id={n_task}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 — CLI surface
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
