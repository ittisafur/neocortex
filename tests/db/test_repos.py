"""Repo write shape, D1 dialect path, and schema-default conventions."""

from __future__ import annotations

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError

from neocortex.db.repos.jobs import JobsRepo
from neocortex.db.repos.sessions import SessionsRepo
from neocortex.db.repos.users import UsersRepo
from neocortex.db.session import Database
from db_support import make_d1_binding, make_engine


def _statements(engine) -> list[str]:
    seen: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    return seen


def _dml(statements: list[str]) -> list[str]:
    out = []
    for sql in statements:
        head = sql.lstrip().split(None, 1)[0].upper()
        if head in {"SELECT", "INSERT", "UPDATE", "DELETE"}:
            out.append(sql)
    return out


async def _user(repo: UsersRepo, user_id: str = "u1") -> None:
    await repo.create(
        id=user_id,
        email=f"{user_id}@example.com",
        password_hash="hash",
    )


@pytest.mark.asyncio
async def test_writes_by_id_are_one_core_statement_and_missing_id_is_noop():
    engine = make_engine()
    db = Database(engine)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)
    jobs = JobsRepo(db)
    await _user(users)
    await sessions.create(user_id="u1", token="tok", expires_at="later")
    job_id = await jobs.create(id="j1", type="spike")

    seen = _statements(engine)

    seen.clear()
    await jobs.update_status(job_id, "queued")
    dml = _dml(seen)
    assert len(dml) == 1
    sql = dml[0].upper()
    assert sql.startswith("UPDATE")
    assert "STATUS" in sql and "ERROR" in sql and "UPDATED_AT" in sql

    seen.clear()
    await jobs.set_workflow_instance(job_id, "")
    dml = _dml(seen)
    assert len(dml) == 1
    sql = dml[0].upper()
    assert sql.startswith("UPDATE")
    assert "WORKFLOW_INSTANCE_ID" in sql and "UPDATED_AT" in sql

    seen.clear()
    await users.delete_by_id("missing")
    dml = _dml(seen)
    assert len(dml) == 1
    assert dml[0].lstrip().upper().startswith("DELETE")

    seen.clear()
    await jobs.update_status("missing", "failed", error="gone")
    dml = _dml(seen)
    assert len(dml) == 1
    assert dml[0].lstrip().upper().startswith("UPDATE")

    seen.clear()
    await jobs.set_workflow_instance("missing", "wf")
    dml = _dml(seen)
    assert len(dml) == 1
    assert dml[0].lstrip().upper().startswith("UPDATE")

    await _user(users, "u2")
    await sessions.create(user_id="u2", token="tok2", expires_at="later")

    seen.clear()
    await users.set_role("u2", "operator")
    dml = _dml(seen)
    assert len(dml) == 2
    assert dml[0].lstrip().upper().startswith("UPDATE")
    assert "ROLE" in dml[0].upper() and "UPDATED_AT" in dml[0].upper()
    assert dml[1].lstrip().upper().startswith("DELETE")

    seen.clear()
    await users.set_password_hash("u2", "hash")
    dml = _dml(seen)
    assert len(dml) == 2
    assert dml[0].lstrip().upper().startswith("UPDATE")
    assert "PASSWORD_HASH" in dml[0].upper() and "UPDATED_AT" in dml[0].upper()
    assert dml[1].lstrip().upper().startswith("DELETE")

    seen.clear()
    await users.set_role("missing", "admin")
    dml = _dml(seen)
    assert len(dml) == 2
    assert dml[0].lstrip().upper().startswith("UPDATE")

    seen.clear()
    await users.set_password_hash("missing", "other")
    dml = _dml(seen)
    assert len(dml) == 2
    assert dml[0].lstrip().upper().startswith("UPDATE")


@pytest.mark.asyncio
async def test_writes_by_id_leave_unrelated_rows_unchanged():
    engine = make_engine()
    db = Database(engine)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)
    jobs = JobsRepo(db)

    await users.create(id="u1", email="u1@example.com", password_hash="hash-1", role="operator")
    await users.create(id="u2", email="u2@example.com", password_hash="hash-2", role="operator")
    await sessions.create(id="s1", user_id="u1", token="tok-1", expires_at="later")
    await sessions.create(id="s2", user_id="u2", token="tok-2", expires_at="later")
    await jobs.create(id="j1", type="spike", entity_id="a")
    await jobs.create(id="j2", type="spike", entity_id="b")

    other_user = await users.get_by_id("u2")
    other_session = await sessions.get_by_token("tok-2")
    other_job = await jobs.get("j2")
    assert other_user is not None and other_session is not None and other_job is not None

    await users.set_role("u1", "admin")
    assert (await users.get_by_id("u1"))["role"] == "admin"
    assert await sessions.get_by_token("tok-1") is None
    assert await users.get_by_id("u2") == other_user
    assert await sessions.get_by_token("tok-2") == other_session

    await sessions.create(id="s1b", user_id="u1", token="tok-1b", expires_at="later")
    await users.set_password_hash("u1", "hash-1b")
    assert (await users.get_by_id("u1"))["password_hash"] == "hash-1b"
    assert await sessions.get_by_token("tok-1b") is None
    assert await users.get_by_id("u2") == other_user
    assert await sessions.get_by_token("tok-2") == other_session

    await jobs.update_status("j1", "running", error="working")
    updated_job = await jobs.get("j1")
    assert updated_job is not None
    assert updated_job["status"] == "running"
    assert updated_job["error"] == "working"
    assert await jobs.get("j2") == other_job

    await jobs.set_workflow_instance("j1", "wf-1")
    assert (await jobs.get("j1"))["workflow_instance_id"] == "wf-1"
    assert await jobs.get("j2") == other_job

    before_missing_user = await users.get_by_id("u1")
    before_missing_other = await users.get_by_id("u2")
    before_missing_job = await jobs.get("j1")
    before_missing_other_job = await jobs.get("j2")
    await users.set_role("missing", "admin")
    await users.set_password_hash("missing", "nope")
    await users.delete_by_id("missing")
    await jobs.update_status("missing", "failed", error="gone")
    await jobs.set_workflow_instance("missing", "wf-missing")
    assert await users.get_by_id("u1") == before_missing_user
    assert await users.get_by_id("u2") == before_missing_other
    assert await jobs.get("j1") == before_missing_job
    assert await jobs.get("j2") == before_missing_other_job
    assert await sessions.get_by_token("tok-2") == other_session

    await users.delete_by_id("u1")
    assert await users.get_by_id("u1") is None
    assert await users.get_by_id("u2") == other_user
    assert await sessions.get_by_token("tok-2") == other_session

    await sessions.create(id="s3", user_id="u2", token="tok-3", expires_at="later")
    kept = await sessions.get_by_token("tok-2")
    await sessions.delete_by_token("tok-3")
    assert await sessions.get_by_token("tok-3") is None
    assert await sessions.get_by_token("tok-2") == kept

    await users.create(id="u3", email="u3@example.com", password_hash="hash-3")
    await sessions.create(id="s4", user_id="u3", token="tok-4", expires_at="later")
    kept = await sessions.get_by_token("tok-2")
    await sessions.delete_by_user_id("u3")
    assert await sessions.get_by_token("tok-4") is None
    assert await sessions.get_by_token("tok-2") == kept


@pytest.mark.asyncio
async def test_sessions_create_defaults_store_empty_string_not_null():
    engine = make_engine()
    db = Database(engine)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)
    await _user(users)
    await sessions.create(user_id="u1", token="tok", expires_at="later")
    row = await sessions.get_by_token("tok")
    assert row is not None
    assert row["ip_address"] == ""
    assert row["user_agent"] == ""


@pytest.mark.asyncio
async def test_repos_crud_through_d1_dialect_binding():
    binding = make_d1_binding()
    assert not hasattr(binding, "sqlalchemy_engine")
    db = Database(binding)
    users = UsersRepo(db)
    sessions = SessionsRepo(db)
    jobs = JobsRepo(db)

    await users.create(
        id="u1",
        email="a@example.com",
        name="Ada",
        password_hash="hash",
        role="operator",
    )
    got = await users.get_by_id("u1")
    assert got is not None
    assert got["email"] == "a@example.com"
    await users.set_role("u1", "admin")
    assert (await users.get_by_id("u1"))["role"] == "admin"
    await users.set_password_hash("u1", "hash2")
    await users.delete_by_id("u1")
    assert await users.get_by_id("u1") is None

    await users.create(id="u2", email="b@example.com", password_hash="hash")
    await sessions.create(
        id="s1", user_id="u2", token="tok", expires_at="later"
    )
    session = await sessions.get_by_token("tok")
    assert session is not None
    assert session["user_id"] == "u2"
    await sessions.delete_by_token("tok")
    assert await sessions.get_by_token("tok") is None
    await sessions.create(user_id="u2", token="tok2", expires_at="later")
    await sessions.delete_by_user_id("u2")
    assert await sessions.get_by_token("tok2") is None

    job_id = await jobs.create(id="j1", type="spike", payload={"a": 1})
    job = await jobs.get(job_id)
    assert job is not None
    assert job["payload"] == {"a": 1}
    await jobs.update_status(job_id, "running")
    await jobs.set_workflow_instance(job_id, "wf-1")
    job = await jobs.get(job_id)
    assert job["status"] == "running"
    assert job["workflow_instance_id"] == "wf-1"

    with pytest.raises(OperationalError) as caught:
        await users.create(id="u3", email="b@example.com", password_hash="SECRET_HASH")
    assert "SECRET_HASH" not in str(caught.value)
