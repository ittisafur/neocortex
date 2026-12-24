"""Database session behaviour: AUTOCOMMIT rollback, row_to_dict, NULL, FKs."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import DBAPIError

from neocortex.db.models import Session as SessionRow
from neocortex.db.models import User
from neocortex.db.session import Database, row_to_dict
from db_support import make_binding, make_engine


def test_session_module_imports_in_plain_cpython():
    import neocortex.db.session as session_mod

    assert hasattr(session_mod, "Database")
    assert hasattr(session_mod, "row_to_dict")


def test_rollback_does_not_undo_writes():
    engine = make_engine()
    db = Database(engine)
    with pytest.raises(RuntimeError, match="boom"):
        with db.session() as session:
            session.add(
                User(
                    id="u1",
                    email="a@example.com",
                    name="",
                    password_hash="x",
                    role="operator",
                    expires_at="",
                    created_at="t",
                    updated_at="t",
                )
            )
            session.flush()
            raise RuntimeError("boom")

    with db.session() as session:
        row = session.get(User, "u1")
        assert row is not None
        assert row.email == "a@example.com"


def test_row_to_dict_returns_plain_column_dict():
    engine = make_engine()
    db = Database(engine)
    with db.session() as session:
        user = User(
            id="u1",
            email="a@example.com",
            name="Ada",
            password_hash="x",
            role="operator",
            expires_at="",
            created_at="t0",
            updated_at="t1",
        )
        session.add(user)
        session.flush()
        data = row_to_dict(user)

    assert data == {
        "id": "u1",
        "email": "a@example.com",
        "name": "Ada",
        "password_hash": "x",
        "role": "operator",
        "created_at": "t0",
        "updated_at": "t1",
        "expires_at": "",
    }
    assert type(data) is dict


def test_null_round_trips_on_nullable_columns():
    engine = make_engine()
    db = Database(engine)
    with db.session() as session:
        session.add(
            User(
                id="u1",
                email="a@example.com",
                name="",
                password_hash="x",
                role="operator",
                expires_at="",
                created_at="t",
                updated_at="t",
            )
        )
        # No relationship() (D1 param limit / SPEC), so flush the parent first.
        session.flush()
        session.add(
            SessionRow(
                id="s1",
                user_id="u1",
                token="tok",
                expires_at="later",
                ip_address=None,
                user_agent=None,
                created_at="t",
            )
        )

    with db.session() as session:
        row = session.get(SessionRow, "s1")
        assert row is not None
        data = row_to_dict(row)
        assert data["ip_address"] is None
        assert data["user_agent"] is None


def test_fk_errors_surface_as_dbapi_error():
    engine = make_engine()
    db = Database(engine)
    with pytest.raises(DBAPIError):
        with db.session() as session:
            session.add(
                SessionRow(
                    id="s1",
                    user_id="missing",
                    token="tok",
                    expires_at="later",
                    ip_address="",
                    user_agent="",
                    created_at="t",
                )
            )
            session.flush()


@pytest.mark.asyncio
async def test_database_detects_sqlalchemy_engine_on_binding_and_legacy_d1_sees_same_data():
    engine = make_engine()
    binding = make_binding(engine)
    db = Database(binding)
    with db.session() as session:
        session.add(
            User(
                id="u1",
                email="a@example.com",
                name="",
                password_hash="x",
                role="operator",
                expires_at="",
                created_at="t",
                updated_at="t",
            )
        )

    from neocortex.db.d1 import D1

    row = await D1(binding).first("SELECT id, email FROM users WHERE id = ?", "u1")
    assert row == {"id": "u1", "email": "a@example.com"}

    legacy = await db.first("SELECT email FROM users WHERE id = ?", "u1")
    assert legacy == {"email": "a@example.com"}


def test_session_import_loads_d1_dialect_at_module_top():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    script = (
        "import sys; sys.path.insert(0, 'src'); "
        "import neocortex.db.session; "
        "assert 'sqlalchemy_cloudflare_d1' in sys.modules"
    )
    subprocess.check_call([sys.executable, "-c", script], cwd=root)


def test_duplicate_insert_error_hides_password_hash():
    engine = make_engine()
    db = Database(engine)
    secret = "SECRET_HASH_VALUE_xyz"
    with db.session() as session:
        session.add(
            User(
                id="u1",
                email="a@example.com",
                name="",
                password_hash=secret,
                role="operator",
                expires_at="",
                created_at="t",
                updated_at="t",
            )
        )
    with pytest.raises(DBAPIError) as caught:
        with db.session() as session:
            session.add(
                User(
                    id="u2",
                    email="a@example.com",
                    name="",
                    password_hash=secret,
                    role="operator",
                    expires_at="",
                    created_at="t",
                    updated_at="t",
                )
            )
    assert secret not in str(caught.value)
    assert "hide_parameters" in str(caught.value)


def test_unset_server_default_raises_detached_after_session_close():
    from sqlalchemy.orm.exc import DetachedInstanceError

    from neocortex.db.models import Job

    engine = make_engine()
    db = Database(engine)
    with db.session() as session:
        job = Job(id="j1", type="spike", created_at="t", updated_at="t")
        session.add(job)
        session.flush()
    with pytest.raises(DetachedInstanceError):
        _ = job.status


def test_sqlalchemy_engine_probe_requires_engine_type():
    engine = make_engine()

    class _RpcStub:
        sqlalchemy_engine = object()

        def prepare(self, sql: str):
            raise AssertionError("production D1 path should run, not this stub")

    stub = _RpcStub()
    db = Database(stub)
    assert db._engine is not stub.sqlalchemy_engine
    assert db._engine.dialect.name == "cloudflare_d1"


def test_shared_dialect_does_not_retain_bindings():
    import gc
    import weakref

    from db_support import make_d1_binding

    refs = []
    for i in range(5):
        binding = make_d1_binding()
        db = Database(binding)
        with db.session() as session:
            session.add(
                User(
                    id=f"u{i}",
                    email=f"u{i}@example.com",
                    name="",
                    password_hash="x",
                    role="operator",
                    expires_at="",
                    created_at="t",
                    updated_at="t",
                )
            )
        refs.append(weakref.ref(binding))
        del session
        del db
        del binding
    gc.collect()
    assert all(ref() is None for ref in refs)


def test_two_d1_bindings_stay_isolated():
    from db_support import make_d1_binding

    a = Database(make_d1_binding())
    b = Database(make_d1_binding())
    with a.session() as session:
        session.add(
            User(
                id="u1",
                email="a@example.com",
                name="",
                password_hash="x",
                role="operator",
                expires_at="",
                created_at="t",
                updated_at="t",
            )
        )
    with a.session() as session:
        assert session.get(User, "u1") is not None
    with b.session() as session:
        assert session.get(User, "u1") is None
