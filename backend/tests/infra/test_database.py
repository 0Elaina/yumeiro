from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from yumeiro.infra.database import NAMING_CONVENTION, Base, get_db_session


class _TempBase(DeclarativeBase):
    metadata = Base.metadata.__class__(naming_convention=NAMING_CONVENTION)
    type_annotation_map = Base.type_annotation_map


class _SampleParent(_TempBase):
    __tablename__ = "sample_parents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column()


class _SampleChild(_TempBase):
    __tablename__ = "sample_children"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("sample_parents.id"), index=True)


def test_base_naming_convention_and_timestamptz_mapping() -> None:
    parent_table = _TempBase.metadata.tables["sample_parents"]
    child_table = _TempBase.metadata.tables["sample_children"]

    assert parent_table.primary_key.name == "pk_sample_parents"
    assert any(c.name == "uq_sample_parents_slug" for c in parent_table.constraints)
    assert any(
        fk.name == "fk_sample_children_parent_id_sample_parents"
        for fk in child_table.foreign_key_constraints
    )
    assert any(idx.name == "idx_sample_children_parent_id" for idx in child_table.indexes)

    created_col_type = parent_table.c.created_at.type
    assert isinstance(created_col_type, DateTime)
    assert created_col_type.timezone is True


class _FakeSession:
    def __init__(self) -> None:
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


@pytest.mark.asyncio
async def test_get_db_session_explicit_commit_and_rollback_on_error() -> None:
    session = _FakeSession()
    fake_request: Any = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(db=SimpleNamespace(session_factory=lambda: session))
        )
    )

    gen = get_db_session(fake_request)
    yielded = await anext(gen)
    assert yielded is session
    with pytest.raises(StopAsyncIteration):
        await anext(gen)
    assert session.committed is False
    assert session.rolled_back is False

    err_session = _FakeSession()
    err_request: Any = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(db=SimpleNamespace(session_factory=lambda: err_session))
        )
    )
    err_gen = get_db_session(err_request)
    await anext(err_gen)
    with pytest.raises(RuntimeError):
        await err_gen.athrow(RuntimeError("boom"))
    assert err_session.rolled_back is True
