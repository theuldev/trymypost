"""OAuth redirect transactions, the part every provider shares (Google today, Instagram next).

The browser leaves for the provider's consent page and comes back to a public callback that has no bearer
token, so a transaction remembers which account started it. The book keeps that bookkeeping and nothing
provider specific:

* one pending transaction per account: a second start is refused until the first ends or expires;
* a random ``state``, found in constant time, redeemed once even if the callback is hit twice;
* ten minutes to finish; finished transactions are forgotten one TTL later, or when the same account
  starts again (only the latest attempt is ever polled);
* ``status`` and ``cancel`` only answer for the account that owns the transaction.

What a provider does with the authorization code (exchange it, read the profile, persist the login) is the
``exchange`` coroutine handed to ``complete``. Secrets are excluded from ``repr``.
"""

from __future__ import annotations

import hmac
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

TRANSACTION_TTL = timedelta(minutes=10)


@dataclass
class OAuthTransaction:
    user_id: str
    client_id: str
    client_secret: str = field(repr=False)
    verifier: str = field(repr=False)
    state: str = field(repr=False)
    redirect_uri: str
    expires_at: datetime
    status: str = "pending"
    redeemed: bool = False
    email: str | None = None
    error: str | None = None


Exchange = Callable[[OAuthTransaction, str], Awaitable[tuple[str, "str | None"]]]
"""Redeem the code of a pending transaction: ``("connected", account label)`` or ``("failed", code)``."""


class OAuthTransactionBook:
    def __init__(
        self,
        *,
        clock: Callable[[], datetime] | None = None,
        ttl: timedelta = TRANSACTION_TTL,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._ttl = ttl
        self._transactions: dict[str, OAuthTransaction] = {}

    def reserve(self, user_id: str) -> tuple[str, str]:
        """A new ``(transaction id, state)`` for ``user_id``.

        Raises ``RuntimeError("oauth_already_pending")`` while the account has a pending transaction. The
        account's finished transactions are dropped: only the latest attempt is ever polled. Nothing is
        stored until ``add``, so a provider that fails to build its consent URL leaves no transaction.
        """
        self._expire_old()
        if any(tx.status == "pending" and tx.user_id == user_id for tx in self._transactions.values()):
            raise RuntimeError("oauth_already_pending")
        for key, finished in list(self._transactions.items()):
            if finished.user_id == user_id:
                del self._transactions[key]
        return secrets.token_urlsafe(24), secrets.token_urlsafe(32)

    def expiry(self) -> datetime:
        """When a transaction started now stops being redeemable."""
        return self._clock() + self._ttl

    def add(self, transaction_id: str, transaction: OAuthTransaction) -> None:
        self._transactions[transaction_id] = transaction

    async def complete(
        self, state: str, code: str, error: str | None, exchange: Exchange
    ) -> OAuthTransaction | None:
        """Finish the transaction identified by ``state`` (called from the public callback).

        ``None`` when no transaction has that state. A transaction that is not pending any more, or was
        already redeemed, is returned as it stands: a code is redeemed once.
        """
        transaction = self._find_by_state(state)
        if transaction is None:
            return None
        if transaction.redeemed or transaction.status != "pending":
            return transaction  # a code can only be redeemed once
        transaction.redeemed = True  # before the first await: a second hit never exchanges again
        if transaction.expires_at <= self._clock():
            result: tuple[str, str | None] = ("expired", "oauth_transaction_expired")
        elif error:
            result = ("failed", "oauth_consent_denied")
        else:
            result = await exchange(transaction, code)
        transaction.status = result[0]
        if result[0] == "connected":
            transaction.email, transaction.error = result[1], None
        else:
            transaction.email, transaction.error = None, result[1]
        return transaction

    def status(self, user_id: str, transaction_id: str) -> dict[str, str | None]:
        transaction = self._transactions.get(transaction_id)
        if transaction is None or transaction.user_id != user_id:
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        if transaction.status == "pending" and transaction.expires_at <= self._clock():
            transaction.status = "expired"
            transaction.error = "oauth_transaction_expired"
        if transaction.status == "expired":
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        return {"status": transaction.status, "email": transaction.email, "error": transaction.error}

    def cancel(self, user_id: str, transaction_id: str) -> None:
        transaction = self._transactions.get(transaction_id)
        if (
            transaction is not None
            and transaction.user_id == user_id
            and transaction.status == "pending"
            and not transaction.redeemed
        ):
            transaction.status = "failed"
            transaction.error = "oauth_cancelled"

    def clear(self) -> None:
        self._transactions.clear()

    def _find_by_state(self, state: str) -> OAuthTransaction | None:
        if not state:
            return None
        for transaction in self._transactions.values():
            if hmac.compare_digest(transaction.state.encode(), state.encode()):
                return transaction
        return None

    def _expire_old(self) -> None:
        now = self._clock()
        for key, transaction in list(self._transactions.items()):
            if transaction.expires_at + self._ttl <= now:
                del self._transactions[key]
