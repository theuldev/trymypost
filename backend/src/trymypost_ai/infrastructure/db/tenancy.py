"""Row-level tenancy for user-owned tables.

Every user-owned model inherits :class:`UserOwned`. While a user is active
(``use_user`` / the request dependency), the ORM:

* adds ``WHERE user_id = <current user>`` to every SELECT, UPDATE and DELETE on
  those models, so one account can never read or change another's rows, and
* stamps ``user_id`` on new rows, rejecting rows that belong to someone else.

With no active user (migrations, the task runner claiming work, tests that call
services directly) queries are not filtered; code running in that mode is
trusted system code and must call ``use_user`` before touching tenant data.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

from sqlalchemy import Column, ForeignKey, String, event
from sqlalchemy.orm import Session, declared_attr, with_loader_criteria

_current_user_id: ContextVar[Optional[str]] = ContextVar("current_user_id", default=None)


def get_current_user_id() -> Optional[str]:
    return _current_user_id.get()


def require_current_user_id() -> str:
    user_id = _current_user_id.get()
    if user_id is None:
        raise RuntimeError("No authenticated user is active in this context")
    return user_id


def singleton_id() -> str:
    """Primary key for per-user single-row tables (company profile, Gmail link, ...).

    One row per account keyed by the user id; ``"primary"`` is only used by
    system code that runs without an active user.
    """
    return _current_user_id.get() or "primary"


def set_current_user_id(user_id: Optional[str]):
    """Set the active user and return a token for ``reset_current_user_id``."""
    return _current_user_id.set(user_id)


def reset_current_user_id(token) -> None:
    _current_user_id.reset(token)


@contextmanager
def use_user(user_id: Optional[str]) -> Iterator[None]:
    token = _current_user_id.set(user_id)
    try:
        yield
    finally:
        _current_user_id.reset(token)


class UserOwned:
    """Mixin adding the tenant column. Nullable so legacy rows can exist unowned."""

    @declared_attr
    def user_id(cls):  # noqa: N805 - SQLAlchemy declared_attr convention
        return Column(
            String(36),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        )


@event.listens_for(Session, "do_orm_execute")
def _scope_to_current_user(execute_state) -> None:
    user_id = _current_user_id.get()
    if user_id is None:
        return
    if execute_state.is_column_load or execute_state.is_relationship_load:
        return
    if not (execute_state.is_select or execute_state.is_update or execute_state.is_delete):
        return
    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            UserOwned,
            lambda cls: cls.user_id == user_id,
            include_aliases=True,
        )
    )


@event.listens_for(Session, "before_flush")
def _stamp_new_rows(session, flush_context, instances) -> None:
    user_id = _current_user_id.get()
    if user_id is None:
        return
    for obj in session.new:
        if not isinstance(obj, UserOwned):
            continue
        if obj.user_id is None:
            obj.user_id = user_id
        elif obj.user_id != user_id:
            raise PermissionError("Cannot write a row owned by another user")
