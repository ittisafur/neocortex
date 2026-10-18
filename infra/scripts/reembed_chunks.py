#!/usr/bin/env python3
"""Re-upsert D1 knowledge_chunks into Vectorize with profile_id metadata.

Cloudflare Vectorize excludes vectors upserted *before* a metadata index
existed from filter queries until those vectors are re-upserted. After a
D1 import of Atlas chunks, run this script so
`filter: {"profile_id": ...}` semantic search works again.

Default path (no Workers AI token required):
  1. SELECT chunks from remote D1 (`neocortex-db`)
  2. `wrangler vectorize get-vectors` for existing embeddings
  3. Rebuild NDJSON `{id, values, metadata}` matching ingestion.py
  4. `wrangler vectorize upsert`

If a chunk has no vector yet, set CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID
and the script embeds via Workers AI REST (`@cf/baai/bge-m3`).

Usage (from repo root):
  python3 infra/scripts/reembed_chunks.py
  python3 infra/scripts/reembed_chunks.py --profile-id prof_...
  python3 infra/scripts/reembed_chunks.py --dry-run
  python3 infra/scripts/reembed_chunks.py --list-orphans
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent / "out"
DEFAULT_INDEX = "neocortex-index"
DEFAULT_DB = "neocortex-db"
DEFAULT_PROFILE = "prof_13b7210a-abbe-4a4a-8661-d2ad1960d7bb"
EMBEDDING_MODEL = "@cf/baai/bge-m3"
TEXT_META_MAX = 500  # matches neocortex.knowledge.ingestion process_document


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
    """Wrangler prints emoji banners before JSON; find the first JSON value."""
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


def fetch_chunks(database: str, profile_id: str) -> list[dict[str, Any]]:
    # Escape single quotes for SQL string literal.
    safe = profile_id.replace("'", "''")
    rows = _d1_json(
        database,
        "SELECT id, profile_id, document_id, chunk_index, text "
        f"FROM knowledge_chunks WHERE profile_id='{safe}' "
        "ORDER BY chunk_index",
    )
    return rows


def list_vector_ids(index: str) -> list[str]:
    out = _run(["npx", "wrangler", "vectorize", "list-vectors", index, "--json"])
    data = json.loads(_strip_wrangler_banner(out))
    return [v["id"] for v in data.get("vectors") or []]


def get_vectors(index: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch vectors by id. wrangler get-vectors has no --json; stdout is a JSON array after the banner."""
    by_id: dict[str, dict[str, Any]] = {}
    # Batch to keep argv reasonable
    batch_size = 20
    for start in range(0, len(ids), batch_size):
        batch = ids[start : start + batch_size]
        cmd = ["npx", "wrangler", "vectorize", "get-vectors", index, "--ids", *batch]
        out = _run(cmd)
        arr = json.loads(_strip_wrangler_banner(out))
        if not isinstance(arr, list):
            raise RuntimeError(f"unexpected get-vectors shape: {type(arr)}")
        for vec in arr:
            by_id[str(vec["id"])] = vec
    return by_id


def embed_texts_workers_ai(texts: list[str]) -> list[list[float]]:
    """Embed via Cloudflare Workers AI REST API (needs token + account)."""
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    if not token or not account:
        raise RuntimeError(
            "Missing vectors for some chunks and CLOUDFLARE_API_TOKEN / "
            "CLOUDFLARE_ACCOUNT_ID are not set. Export both to embed via "
            f"Workers AI ({EMBEDDING_MODEL}), or ensure vectors already exist "
            "in the index so get-vectors can re-upsert them."
        )
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{account}"
        f"/ai/run/{EMBEDDING_MODEL}"
    )
    body = json.dumps({"text": texts}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Workers AI embed failed HTTP {exc.code}: {detail}") from exc

    # Response shapes vary: {result: {data: [...]}} or {result: [[...], ...]} or {data: ...}
    result = raw.get("result", raw)
    data = result.get("data") if isinstance(result, dict) else result
    if data is None:
        raise RuntimeError(f"unexpected AI response: {raw!r}"[:800])
    return [list(v) for v in data]


def build_upsert_records(
    chunks: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (records, missing_ids). Records match ingestion.py upsert shape."""
    missing: list[str] = []
    need_embed: list[tuple[int, dict[str, Any]]] = []
    records: list[dict[str, Any] | None] = [None] * len(chunks)

    for i, chunk in enumerate(chunks):
        cid = str(chunk["id"])
        meta = {
            "profile_id": str(chunk["profile_id"]),
            "document_id": str(chunk["document_id"]),
            "text": str(chunk.get("text") or "")[:TEXT_META_MAX],
        }
        vec = existing.get(cid)
        values = (vec or {}).get("values") if vec else None
        if values:
            records[i] = {"id": cid, "values": list(values), "metadata": meta}
        else:
            missing.append(cid)
            need_embed.append((i, chunk))

    if need_embed:
        texts = [str(c.get("text") or "") for _, c in need_embed]
        print(f"embedding {len(texts)} missing chunk(s) via Workers AI…", file=sys.stderr)
        vectors = embed_texts_workers_ai(texts)
        if len(vectors) != len(need_embed):
            raise RuntimeError(
                f"embed count mismatch: got {len(vectors)} for {len(need_embed)} texts"
            )
        for (i, chunk), values in zip(need_embed, vectors):
            if not values:
                raise RuntimeError(f"empty embedding for {chunk['id']}")
            records[i] = {
                "id": str(chunk["id"]),
                "values": list(values),
                "metadata": {
                    "profile_id": str(chunk["profile_id"]),
                    "document_id": str(chunk["document_id"]),
                    "text": str(chunk.get("text") or "")[:TEXT_META_MAX],
                },
            }

    out = [r for r in records if r is not None]
    return out, missing


def write_ndjson(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")


def upsert_file(index: str, ndjson_path: Path) -> None:
    _run(
        [
            "npx",
            "wrangler",
            "vectorize",
            "upsert",
            index,
            f"--file={ndjson_path}",
        ],
        capture=False,
    )


def index_info(index: str) -> dict[str, Any]:
    out = _run(["npx", "wrangler", "vectorize", "info", index])
    # Table output — parse vectorCount with a simple regex
    m = re.search(r"\|\s*(\d+)\s*\|\s*(\d+)\s*\|", out)
    # dimensions | vectorCount | ...
    # Actually the table has multiple rows; find vectorCount header line then next
    # Fallback: look for "vectorCount" nearby numbers in JSON if present
    try:
        data = json.loads(_strip_wrangler_banner(out))
        return data if isinstance(data, dict) else {"raw": out}
    except ValueError:
        pass
    info: dict[str, Any] = {"raw": out.strip()}
    # Parse the info table row: dimensions, vectorCount, mutation, datetime
    row = re.search(
        r"│\s*(\d+)\s*│\s*(\d+)\s*│\s*([0-9a-f-]+)\s*│\s*([^\n│]+)\s*│",
        out,
    )
    if row:
        info["dimensions"] = int(row.group(1))
        info["vectorCount"] = int(row.group(2))
        info["processedUpToMutation"] = row.group(3).strip()
        info["processedUpToDatetime"] = row.group(4).strip()
    return info


def verify_filter(
    index: str,
    profile_id: str,
    sample_id: str,
    *,
    attempts: int = 6,
    delay_s: float = 10.0,
) -> bool:
    """Query by vector-id with profile_id filter; True if any match returned.

    Upserts are async — poll briefly until the mutation is searchable.
    """
    filt = json.dumps({"profile_id": profile_id}, separators=(",", ":"))
    for attempt in range(1, attempts + 1):
        out = _run(
            [
                "npx",
                "wrangler",
                "vectorize",
                "query",
                index,
                f"--vector-id={sample_id}",
                "--top-k=5",
                "--return-metadata=all",
                f"--filter={filt}",
            ]
        )
        lower = out.lower()
        if "could not find any relevant vectors" not in lower:
            print(out, file=sys.stderr)
            try:
                data = json.loads(_strip_wrangler_banner(out))
                matches = data.get("matches") if isinstance(data, dict) else None
                if isinstance(matches, list) and matches:
                    return True
            except ValueError:
                pass
            if sample_id in out or "score" in lower:
                return True
        print(
            f"verify attempt {attempt}/{attempts}: no filtered hits yet; "
            f"sleeping {delay_s:.0f}s…",
            file=sys.stderr,
        )
        if attempt < attempts:
            time.sleep(delay_s)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-id", default=DEFAULT_PROFILE)
    parser.add_argument("--database", default=DEFAULT_DB)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch + write NDJSON only; skip upsert/verify",
    )
    parser.add_argument(
        "--list-orphans",
        action="store_true",
        help="List Vectorize ids not present in D1 for this profile (no deletes)",
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip post-upsert filtered query check",
    )
    args = parser.parse_args(argv)

    chunks = fetch_chunks(args.database, args.profile_id)
    print(f"D1 chunks for {args.profile_id}: {len(chunks)}", file=sys.stderr)
    if not chunks:
        print("No chunks found; nothing to do.", file=sys.stderr)
        return 1

    vz_ids = list_vector_ids(args.index)
    chunk_ids = {str(c["id"]) for c in chunks}
    orphans = sorted(set(vz_ids) - chunk_ids)
    if args.list_orphans or orphans:
        print(
            f"Vectorize total={len(vz_ids)}; profile chunks in index="
            f"{len(chunk_ids & set(vz_ids))}; orphans (not in this profile)="
            f"{len(orphans)}",
            file=sys.stderr,
        )
        for oid in orphans:
            print(f"  orphan: {oid}", file=sys.stderr)
        if args.list_orphans and not chunks:
            return 0

    existing = get_vectors(args.index, [str(c["id"]) for c in chunks])
    print(f"fetched {len(existing)} existing vectors", file=sys.stderr)

    records, previously_missing = build_upsert_records(chunks, existing)
    if previously_missing:
        print(
            f"previously missing from index (embedded): {len(previously_missing)}",
            file=sys.stderr,
        )

    ndjson_path = OUT_DIR / f"reembed_{args.profile_id}.ndjson"
    write_ndjson(ndjson_path, records)
    print(f"wrote {len(records)} records → {ndjson_path}", file=sys.stderr)

    if args.dry_run:
        print("dry-run: skipping upsert", file=sys.stderr)
        return 0

    upsert_file(args.index, ndjson_path)
    info = index_info(args.index)
    count = info.get("vectorCount", "?")
    print(f"index vectorCount after upsert: {count}", file=sys.stderr)

    if args.skip_verify:
        return 0

    sample = str(chunks[0]["id"])
    ok = verify_filter(args.index, args.profile_id, sample)
    if ok:
        print(
            f"VERIFY OK: filtered query by profile_id returned hits (sample={sample})",
            file=sys.stderr,
        )
        return 0

    print(
        "VERIFY FAILED: filtered query returned no hits. "
        "Metadata index may still be propagating — wait a few minutes and re-run "
        f"`npx wrangler vectorize query {args.index} --vector-id {sample} "
        f"--filter '{{\"profile_id\":\"{args.profile_id}\"}}' --return-metadata all`",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
