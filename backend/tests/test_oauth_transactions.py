"""The provider-independent OAuth transaction bookkeeping (``OAuthTransactionBook``), without any provider."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from trymypost_ai.integrations.oauth_transactions import OAuthTransaction, OAuthTransactionBook

ALICE, BOB = "user-alice", "user-bob"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def book(clock: Clock) -> OAuthTransactionBook:
    return OAuthTransactionBook(clock=clock)


def open_transaction(book: OAuthTransactionBook, user_id: str = ALICE) -> tuple[str, OAuthTransaction]:
    transaction_id, state = book.reserve(user_id)
    transaction = OAuthTransaction(
        user_id=user_id,
        client_id="client",
        client_secret="secret",
        verifier="",
        state=state,
        redirect_uri="https://api.example.test/callback",
        expires_at=book.expiry(),
    )
    book.add(transaction_id, transaction)
    return transaction_id, transaction


class Exchange:
    """Records the codes it was asked to redeem and answers with ``result``."""

    def __init__(self, result: tuple[str, str | None] = ("connected", "@account")) -> None:
        self.result = result
        self.codes: list[str] = []

    async def __call__(self, transaction: OAuthTransaction, code: str) -> tuple[str, str | None]:
        self.codes.append(code)
        await asyncio.sleep(0)
        return self.result


async def test_a_completed_transaction_reports_the_account_to_its_owner_only(book):
    transaction_id, transaction = open_transaction(book)
    exchange = Exchange()

    finished = await book.complete(transaction.state, "code-1", None, exchange)

    assert finished is transaction and exchange.codes == ["code-1"]
    assert book.status(ALICE, transaction_id) == {"status": "connected", "email": "@account", "error": None}
    assert book.status(BOB, transaction_id)["status"] == "expired"  # never someone else's


async def test_a_code_is_redeemed_once_even_when_the_callback_is_hit_twice_at_the_same_time(book):
    _, transaction = open_transaction(book)
    exchange = Exchange()

    await asyncio.gather(
        book.complete(transaction.state, "code-1", None, exchange),
        book.complete(transaction.state, "code-1", None, exchange),
    )

    assert exchange.codes == ["code-1"]


async def test_an_unknown_or_empty_state_finds_nothing(book):
    open_transaction(book)
    exchange = Exchange()

    assert await book.complete("not-the-state", "code", None, exchange) is None
    assert await book.complete("", "code", None, exchange) is None
    assert exchange.codes == []


async def test_a_refused_consent_and_an_expired_transaction_never_redeem_the_code(book, clock):
    first_id, first = open_transaction(book)
    exchange = Exchange()
    await book.complete(first.state, "", "access_denied", exchange)
    assert book.status(ALICE, first_id)["error"] == "oauth_consent_denied"

    second_id, second = open_transaction(book)
    clock.advance(minutes=11)
    await book.complete(second.state, "code", None, exchange)

    assert exchange.codes == []
    assert book.status(ALICE, second_id) == {"status": "expired", "email": None, "error": "oauth_transaction_expired"}


async def test_a_failed_exchange_keeps_only_its_code(book):
    transaction_id, transaction = open_transaction(book)

    await book.complete(transaction.state, "code", None, Exchange(("failed", "oauth_scope_missing")))

    assert book.status(ALICE, transaction_id) == {"status": "failed", "email": None, "error": "oauth_scope_missing"}


def test_one_pending_transaction_per_account_and_the_latest_attempt_replaces_the_finished_ones(book, clock):
    first_id, _ = open_transaction(book)
    with pytest.raises(RuntimeError, match="oauth_already_pending"):
        book.reserve(ALICE)
    open_transaction(book, BOB)  # another account is not blocked

    book.cancel(ALICE, first_id)
    assert book.status(ALICE, first_id)["error"] == "oauth_cancelled"
    second_id, _ = open_transaction(book)

    assert book.status(ALICE, first_id)["status"] == "expired"  # forgotten: only the latest attempt is polled
    assert book.status(ALICE, second_id)["status"] == "pending"


def test_cancel_only_works_for_the_owner_and_a_pending_transaction_that_times_out_expires(book, clock):
    transaction_id, _ = open_transaction(book)

    book.cancel(BOB, transaction_id)
    assert book.status(ALICE, transaction_id)["status"] == "pending"

    clock.advance(minutes=10)
    assert book.status(ALICE, transaction_id)["status"] == "expired"
    book.reserve(ALICE)  # an expired transaction no longer blocks a new start


def test_reserving_stores_nothing_until_the_transaction_is_added(book):
    transaction_id, _ = book.reserve(ALICE)

    assert book.status(ALICE, transaction_id)["status"] == "expired"
    book.reserve(ALICE)  # nothing pending was left behind


def test_clear_forgets_every_transaction(book):
    transaction_id, _ = open_transaction(book)

    book.clear()

    assert book.status(ALICE, transaction_id)["status"] == "expired"
    book.reserve(ALICE)


def test_secrets_stay_out_of_the_repr(book):
    _, transaction = open_transaction(book)

    text = repr(transaction)

    assert "secret" not in text and transaction.state not in text
