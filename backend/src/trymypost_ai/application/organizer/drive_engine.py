"""Runtime of the Drive integration: connection lifecycle, sync runs, move worker, loop.

One ``DriveSyncEngine`` exists per account (``DriveRuntime.engine_for``). It owns that account's
only ``DriveClient``, which every sync, move and thumbnail request shares so the OAuth access
token is refreshed once, not per call. Everything an engine does runs as its owner: background
tasks are started inside ``use_user(owner)``, and ``_session`` refuses to open a database session
in any other account's context, so one account's engine can never read or write another's rows.

Concurrency model:

* ``_sync_lock`` serializes whole sync runs (including thumbnails): concurrent requests queue
  instead of overlapping.
* ``_state_lock`` is held while a run changes posts from what Drive reported and while a move
  job executes, so the two never interleave (a full import must not read a file that is
  half-way through the app's own move, or it would mistake the echo for an external one).
  Thumbnail downloads run outside it.
* Nothing here is started by importing the module; the loops are created by the application
  lifespan (for accounts that already have a connection) or when an account connects, and are
  cancelled on disconnect or shutdown.
* Other workers (the AI caption worker) share this engine's client through ``get_client``
  and are told a sync run finished through ``add_sync_listener``; the notification is a
  background task, never awaited while the sync lock is held.

Nothing in this module logs or returns tokens, client secrets or Drive's signed thumbnail
URLs; failures are reduced to short machine codes before they are stored or logged.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer import (
    drive_links,
    drive_moves,
    drive_queue,
    drive_state,
    drive_sync,
    service,
    thumbnails,
)
from trymypost_ai.application.organizer.drive_folders import folder_map
from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStore,
    CredentialStoreError,
)
from trymypost_ai.infrastructure.config import APP_CACHE_DIR
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    DriveConnection,
    DriveSyncState,
)
from trymypost_ai.infrastructure.db.tenancy import (
    get_current_user_id,
    require_current_user_id,
    singleton_id,
    use_user,
)
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveClient,
    DriveError,
    DriveFile,
    DriveNotAFolderError,
    DriveNotFoundError,
    DriveTransientError,
)
from trymypost_ai.integrations.drive_credentials import (
    DriveCredentials,
    create_drive_oauth_manager,
    delete_drive_credentials,
    load_drive_credentials,
    make_token_provider,
    store_drive_credentials,
)
from trymypost_ai.integrations.google_oauth import (
    AuthorizedAccount,
    GoogleOAuthManager,
    revoke_token,
)

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 60
MAX_BACKOFF_SECONDS = 10 * 60
THUMBNAIL_MISS_TTL = timedelta(seconds=30)

ClientFactory = Callable[[CredentialReference], DriveClient]
Sleep = Callable[[float], Awaitable[None]]


# --------------------------------------------------------------------------- route-facing errors


class NotConnected(service.Conflict):
    def __init__(self) -> None:
        super().__init__("drive_not_connected")


class NotConfigured(service.Conflict):
    def __init__(self) -> None:
        super().__init__("not_configured")


class ReconnectRequired(service.Conflict):
    def __init__(self) -> None:
        super().__init__("needs_reconnect")


class FolderNotFound(service.NotFound):
    def __init__(self) -> None:
        super().__init__("folder_not_found")


class InvalidFolderReference(service.Invalid):
    """The pasted text holds no Drive folder link or id."""

    def __init__(self) -> None:
        super().__init__("invalid_folder_reference")


class NotAFolder(service.Invalid):
    def __init__(self) -> None:
        super().__init__("not_a_folder")


class DriveUnavailable(service.OrganizerError):
    """Drive could not be reached or is rate limiting us (HTTP 503)."""

    def __init__(self) -> None:
        super().__init__("drive_unavailable")


class DriveRejected(service.OrganizerError):
    """Drive refused the request (HTTP 502)."""

    def __init__(self) -> None:
        super().__init__("drive_error")


# --------------------------------------------------------------------------- results


@dataclass
class SyncOutcome:
    """What a sync run did. ``status`` is one of ok, error, needs_reconnect, disconnected,
    not_configured."""

    status: str
    report: drive_sync.SyncReport | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def error_code(error: BaseException) -> str:
    """A short, secret-free code for the failure; this is all that is stored or shown."""
    if isinstance(error, DriveTransientError):
        return "drive_rate_limited" if error.status_code in (403, 429) else "drive_unavailable"
    if isinstance(error, DriveNotFoundError):
        return "folder_not_found"
    if isinstance(error, DriveError):
        return f"drive_error_{error.status_code}" if error.status_code else "drive_error"
    if isinstance(error, CredentialStoreError):
        return "credential_store_unavailable"
    return "sync_failed"


def next_delay(interval: float, failures: int) -> float:
    """Seconds until the next loop pass: the interval, doubled per consecutive failure, capped
    at 10 minutes (but never shorter than the interval itself)."""
    if failures <= 0:
        return float(interval)
    return float(max(interval, min(MAX_BACKOFF_SECONDS, interval * 2**failures)))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- engine


_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class DriveSyncEngine:
    def __init__(
        self,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        store: CredentialStore | None = None,
        oauth_transport: httpx.AsyncBaseTransport | None = None,
        client_factory: ClientFactory | None = None,
        cache_dir: Path | str | None = None,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Sleep | None = None,
    ) -> None:
        if not _USER_ID.fullmatch(user_id):  # also used as a directory name
            raise ValueError("invalid user id")
        self.user_id = user_id
        self._session_factory = session_factory
        self._store = store
        self._oauth_transport = oauth_transport
        self._client_factory = client_factory
        self._cache_dir = cache_dir
        self._clock = clock
        self._sleep = sleep or self._wait_or_wake

        self._sync_lock = asyncio.Lock()
        self._state_lock = asyncio.Lock()
        self._thumb_lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._active_syncs = 0
        self._tasks: set[asyncio.Task[Any]] = set()
        self._sync_task: asyncio.Task[Any] | None = None
        self._kick_task: asyncio.Task[Any] | None = None
        self._moves_requested = False
        self._loop_task: asyncio.Task[Any] | None = None
        self._client: DriveClient | None = None
        self._client_ref: str | None = None
        self._thumb_misses: dict[str, datetime] = {}
        self._sync_listeners: list[Callable[[], Any]] = []

    # ------------------------------------------------------------------ plumbing

    @property
    def cache_dir(self) -> Path:
        """This account's thumbnail cache; no other account's engine ever reads or writes it."""
        base = self._cache_dir if self._cache_dir is not None else APP_CACHE_DIR
        return Path(base) / self.user_id

    def _session(self) -> AsyncSession:
        """A database session, only inside the owner's context (fails closed)."""
        if get_current_user_id() != self.user_id:
            raise RuntimeError("Drive engine used outside its owner's context")
        return self._session_factory()

    @property
    def is_syncing(self) -> bool:
        return self._active_syncs > 0

    def wake(self) -> None:
        """Ask the loop to run now instead of waiting out its interval."""
        self._wake.set()

    def _spawn(self, coroutine: Awaitable[Any]) -> asyncio.Task[Any] | None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            close = getattr(coroutine, "close", None)
            if close is not None:
                close()
            return None
        async def as_owner() -> Any:
            with use_user(self.user_id):
                return await coroutine

        task = loop.create_task(as_owner())
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("background Drive task failed (%s)", type(task.exception()).__name__)

    async def drain(self) -> None:
        """Wait for background work started by ``trigger_sync``/``kick_moves`` (used by tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _load_connection(self) -> DriveConnection | None:
        async with self._session() as db:
            return await drive_state.get_connection(db)

    async def _client_for(self, connection: DriveConnection) -> DriveClient:
        if self._client is not None and self._client_ref == connection.credential_ref:
            return self._client
        await self.drop_client()
        try:
            reference = CredentialReference.parse(connection.credential_ref)
        except ValueError:
            raise DriveAuthError(
                "The stored Drive credential reference is invalid", reason="credentials_invalid"
            ) from None
        if self._client_factory is not None:
            client = self._client_factory(reference)
        else:
            client = DriveClient(
                make_token_provider(reference, store=self._store, transport=self._oauth_transport)
            )
        self._client, self._client_ref = client, connection.credential_ref
        return client

    async def drop_client(self) -> None:
        client, self._client, self._client_ref = self._client, None, None
        if client is not None:
            await client.aclose()

    async def get_client(self) -> DriveClient:
        """The shared client, for workers that talk to Drive outside a sync run.

        It goes through the same stored login (and token refresh) as every other call, so no
        second OAuth path exists. Raises ``NotConnected`` or ``ReconnectRequired`` when there
        is no usable login, and ``DriveAuthError`` when the stored reference is unusable.
        """
        return await self._client_for(await self._ready_connection())

    def add_sync_listener(self, listener: Callable[[], Any]) -> None:
        """Call ``listener`` (sync or async) in the background after each successful sync."""
        if listener not in self._sync_listeners:
            self._sync_listeners.append(listener)

    def remove_sync_listener(self, listener: Callable[[], Any]) -> None:
        if listener in self._sync_listeners:
            self._sync_listeners.remove(listener)

    async def _notify_sync_listeners(self) -> None:
        for listener in list(self._sync_listeners):
            try:
                result = listener()
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception:  # a listener must never disturb the sync loop
                logger.warning("a sync listener failed")

    # ------------------------------------------------------------------ connection lifecycle

    async def handle_authorized(self, account: AuthorizedAccount) -> None:
        """Persist a freshly authorized account (the OAuth manager's ``on_authorized``).

        Secrets go to the credential vault; the database keeps only the opaque reference and
        the e-mail. Clears the reconnect flag and the changes cursor, so the next sync run
        does a full import with the new login.
        """
        credentials = DriveCredentials.from_authorized_account(account)
        reference = await store_drive_credentials(credentials, store=self._store)
        previous: str | None = None
        try:
            async with self._state_lock:
                async with self._session() as db:
                    connection = await drive_state.get_connection(db)
                    now = self._clock()
                    scopes = sorted(account.scopes)
                    if connection is None:
                        db.add(
                            DriveConnection(
                                id=singleton_id(),
                                account_email=account.email,
                                credential_ref=str(reference),
                                scopes=scopes,
                                connected_at=now,
                                needs_reconnect=False,
                            )
                        )
                    else:
                        previous = connection.credential_ref
                        connection.account_email = account.email
                        connection.credential_ref = str(reference)
                        connection.scopes = scopes
                        connection.connected_at = now
                        connection.needs_reconnect = False
                    await drive_state.reset_cursor(db)
                    (await drive_state.get_sync_state(db)).last_error = None
                    await db.commit()
        except Exception:
            await self._forget_credential(str(reference))
            raise
        if previous and previous != str(reference):
            await self._forget_credential(previous)
        await self.drop_client()
        self.wake()

    async def disconnect(self) -> bool:
        """Revoke the login (best effort), forget the credentials and stop syncing.

        Posts, copy, settings and slots are kept; posts keep their ``drive_file_id``. Moves
        that never ran are cancelled, because they belong to the account that is going away.
        Returns whether a connection existed.
        """
        refresh_token: str | None = None
        async with self._state_lock:
            async with self._session() as db:
                connection = await drive_state.get_connection(db)
                if connection is None:
                    return False
                reference = connection.credential_ref
                try:
                    credentials = await load_drive_credentials(
                        CredentialReference.parse(reference), store=self._store
                    )
                    refresh_token = credentials.refresh_token
                except Exception:
                    refresh_token = None
                now = self._clock()
                for job in await drive_queue.pending_jobs(db):
                    drive_queue.cancel_job(job, "disconnected", now)
                await db.execute(
                    update(ContentPost)
                    .where(ContentPost.sync_state == "moving")
                    .values(sync_state="ok")
                )
                await db.delete(connection)
                state = await drive_state.get_sync_state(db)
                state.changes_page_token = None
                state.last_error = None
                await db.commit()
        await self._forget_credential(reference)
        if refresh_token:
            await revoke_token(refresh_token, transport=self._oauth_transport)
        self.stop_loop()  # an account without a connection has nothing to poll
        await self.drop_client()
        return True

    async def _forget_credential(self, reference: str) -> None:
        try:
            await delete_drive_credentials(CredentialReference.parse(reference), store=self._store)
        except Exception:  # the vault being unavailable must not block a disconnect
            logger.info("could not remove a Drive credential from the vault")

    async def flag_needs_reconnect(self) -> None:
        """Google rejected our login. Pause syncing and keep every local row."""
        async with self._session() as db:
            connection = await drive_state.get_connection(db)
            if connection is not None:
                connection.needs_reconnect = True
            state = await drive_state.get_sync_state(db)
            state.last_error = "drive_auth_failed"
            state.updated_at = self._clock()
            await db.commit()
        logger.warning("Drive login was rejected; reconnect required")

    async def _record_error(self, code: str) -> None:
        async with self._session() as db:
            state = await drive_state.get_sync_state(db)
            state.last_error = code
            state.updated_at = self._clock()
            await db.commit()

    # ------------------------------------------------------------------ readiness and status

    async def check_ready(self, db: AsyncSession) -> None:
        """Raise the 409 the sync-now endpoint answers when a run cannot start."""
        connection = await drive_state.get_connection(db)
        if connection is None:
            raise NotConnected()
        if connection.needs_reconnect:
            raise ReconnectRequired()
        settings = await service.get_settings(db)
        if folder_map(settings["folders"]) is None:
            raise NotConfigured()

    async def status(self, db: AsyncSession) -> dict[str, Any]:
        connection = await drive_state.get_connection(db)
        settings = await service.get_settings(db)
        sync_state = await db.get(DriveSyncState, singleton_id())
        configured = folder_map(settings["folders"]) is not None
        last_error = sync_state.last_error if sync_state else None
        if connection is None:
            state = "disconnected"
        elif connection.needs_reconnect:
            state = "needs_reconnect"
        elif not configured:
            state = "not_configured"
        elif self.is_syncing:
            state = "syncing"
        elif last_error:
            state = "error"
        else:
            state = "idle"
        last_import = None
        if sync_state and sync_state.last_import_count and sync_state.last_import_at:
            last_import = {
                "count": int(sync_state.last_import_count),
                "at": service.iso(sync_state.last_import_at),
            }
        return {
            "state": state,
            "last_sync_at": service.iso(sync_state.last_sync_at) if sync_state and connection else None,
            "last_error": last_error if connection else None,
            "pending_moves": await drive_moves.count_pending(db),
            "failed_moves": await drive_moves.count_failed_posts(db),
            "last_import": last_import,
        }

    # ------------------------------------------------------------------ sync

    async def run_sync(self) -> SyncOutcome:
        """Run one sync pass now, queueing behind any run already in progress."""
        self._active_syncs += 1
        try:
            return await self._run_sync()
        finally:
            self._active_syncs -= 1

    def trigger_sync(self) -> bool:
        """Start a background run (the "sync now" button). Returns False when one is already
        waiting to start, so repeated clicks coalesce."""
        if self._sync_task is not None and not self._sync_task.done():
            return False
        self._active_syncs += 1  # visible as "syncing" before the task is first scheduled
        task = self._spawn(self._run_sync())
        if task is None:
            self._active_syncs -= 1
            return False
        task.add_done_callback(self._sync_finished)
        self._sync_task = task
        return True

    def _sync_finished(self, _task: asyncio.Task[Any]) -> None:
        self._active_syncs -= 1

    async def _run_sync(self) -> SyncOutcome:
        async with self._sync_lock:
            connection = await self._load_connection()
            if connection is None:
                return SyncOutcome("disconnected")
            if connection.needs_reconnect:
                return SyncOutcome("needs_reconnect")
            try:
                client = await self._client_for(connection)
                async with self._state_lock:
                    async with self._session() as db:
                        report = await drive_sync.run_sync(db, client, now=self._clock())
            except asyncio.CancelledError:
                raise
            except drive_sync.NotConfigured:
                return SyncOutcome("not_configured")
            except Exception as error:
                return await self._failed(error)
            await self._cache_thumbnails(client, report.thumbnails)
            if self._sync_listeners:
                # Fire and forget: the lock is released before the listeners do any work.
                self._spawn(self._notify_sync_listeners())
            if report.created or report.marked_posted or report.marked_unposted:
                logger.info(
                    "Drive sync (%s): %d new, %d posted, %d unposted",
                    report.mode,
                    report.created,
                    report.marked_posted,
                    report.marked_unposted,
                )
            return SyncOutcome("ok", report)

    async def _failed(self, error: BaseException) -> SyncOutcome:
        if isinstance(error, DriveAuthError):
            await self.flag_needs_reconnect()
            return SyncOutcome("needs_reconnect", error="drive_auth_failed")
        code = error_code(error)
        if code == "sync_failed":
            logger.exception("Drive sync failed unexpectedly")
        else:
            logger.warning("Drive sync failed (%s)", code)
        try:
            await self._record_error(code)
        except Exception:
            logger.warning("could not record the Drive sync error")
        return SyncOutcome("error", error=code)

    # ------------------------------------------------------------------ thumbnails

    async def _cache_thumbnails(
        self, client: DriveClient, jobs: list[thumbnails.ThumbnailJob]
    ) -> None:
        unique = list({job.post_id: job for job in jobs}.values())
        if not unique:
            return
        try:
            result = await thumbnails.download_many(client, self.cache_dir, unique)
        except Exception:  # a picture must never fail a sync
            logger.warning("thumbnail caching failed")
            return
        if result.cached:
            await self._mark_thumbnails(result.cached)
        if result.auth_failed:
            await self.flag_needs_reconnect()

    async def _mark_thumbnails(self, post_ids: set[str]) -> None:
        async with self._session() as db:
            await db.execute(
                update(ContentPost)
                .where(ContentPost.id.in_(post_ids))
                .values(thumb_cached_at=self._clock())
            )
            await db.commit()

    async def read_thumbnail(self, post_id: str) -> bytes | None:
        return await asyncio.to_thread(thumbnails.read_cached, self.cache_dir, post_id)

    async def forget_thumbnail(self, post_id: str) -> None:
        await asyncio.to_thread(thumbnails.remove_cached, self.cache_dir, post_id)

    async def refetch_thumbnail(self, post_id: str) -> bytes | None:
        """Fetch a missing thumbnail once (cache wiped, or never fetched) and return its bytes.

        Returns ``None`` when it cannot be had; repeated attempts for the same post are
        suppressed for a short while so a broken thumbnail does not hit Drive on every view.
        """
        now = self._clock()
        missed = self._thumb_misses.get(post_id)
        if missed is not None and now - missed < THUMBNAIL_MISS_TTL:
            return None
        async with self._thumb_lock:
            cached = await self.read_thumbnail(post_id)
            if cached is not None:
                return cached
            data = await self._refetch(post_id)
            if data is None:
                self._thumb_misses[post_id] = self._clock()
            else:
                self._thumb_misses.pop(post_id, None)
            return data

    async def _refetch(self, post_id: str) -> bytes | None:
        async with self._session() as db:
            connection = await drive_state.get_connection(db)
            post = await db.get(ContentPost, post_id)
            file_id = post.drive_file_id if post is not None else None
        if connection is None or connection.needs_reconnect or not file_id:
            return None
        try:
            client = await self._client_for(connection)
            remote = await client.get_file(file_id)
            if not remote.thumbnail_link:
                return None
            stored = await thumbnails.download_thumbnail(
                client, self.cache_dir, thumbnails.ThumbnailJob(post_id, remote.thumbnail_link)
            )
        except DriveAuthError:
            await self.flag_needs_reconnect()
            return None
        except (DriveError, CredentialStoreError):
            return None
        if not stored:
            return None
        await self._mark_thumbnails({post_id})
        return await self.read_thumbnail(post_id)

    # ------------------------------------------------------------------ moves

    async def run_moves(self) -> drive_moves.MoveReport | None:
        """Run every move job that is due. Never raises (failures are recorded on the jobs)."""
        async with self._state_lock:
            try:
                connection = await self._load_connection()
                if connection is None or connection.needs_reconnect:
                    return None
                client = await self._client_for(connection)
                return await drive_moves.run_pending_moves(
                    self._session, client, clock=self._clock
                )
            except asyncio.CancelledError:
                raise
            except DriveAuthError:
                await self.flag_needs_reconnect()
            except Exception as error:
                logger.warning("Drive move run failed (%s)", error_code(error))
            return None

    def kick_moves(self) -> None:
        """Run the move worker right after a request queued a job, without blocking it."""
        self._moves_requested = True
        if self._kick_task is not None and not self._kick_task.done():
            return
        self._kick_task = self._spawn(self._drain_moves())

    async def _drain_moves(self) -> None:
        while self._moves_requested:
            self._moves_requested = False
            await self.run_moves()

    async def _seconds_until_move_due(self) -> float | None:
        try:
            async with self._session() as db:
                due = await drive_moves.next_due_at(db)
        except Exception:
            return None
        if due is None:
            return None
        return max(0.0, (due - self._clock()).total_seconds())

    # ------------------------------------------------------------------ loop

    async def run_cycle(self) -> SyncOutcome:
        """One loop pass: pending moves first (a user action should not wait), then the sync."""
        await self.run_moves()
        return await self.run_sync()

    async def _poll_interval(self) -> int:
        try:
            async with self._session() as db:
                return int((await service.get_settings(db))["poll_interval_seconds"])
        except Exception:
            return DEFAULT_POLL_INTERVAL_SECONDS

    async def run_forever(self) -> None:
        failures = 0
        while True:
            interval = await self._poll_interval()
            try:
                outcome = await self.run_cycle()
                failures = failures + 1 if outcome.status == "error" else 0
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Drive loop pass failed")
                failures += 1
            delay = next_delay(interval, failures)
            due = await self._seconds_until_move_due()
            if due is not None:
                delay = min(delay, max(due, 1.0))
            await self._sleep(delay)

    async def _wait_or_wake(self, seconds: float) -> None:
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _run_as_owner(self) -> None:
        with use_user(self.user_id):
            await self.run_forever()

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.get_running_loop().create_task(self._run_as_owner())

    def stop_loop(self) -> None:
        """Cancel only the polling loop (never the task that is calling this)."""
        task, self._loop_task = self._loop_task, None
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()

    async def stop(self) -> None:
        """Cancel the loop and any background work, then release the Drive client."""
        tasks = [task for task in (self._loop_task, *self._tasks) if task is not None]
        self._loop_task = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.drop_client()

    # ------------------------------------------------------------------ folder browser

    async def _ready_connection(self) -> DriveConnection:
        connection = await self._load_connection()
        if connection is None:
            raise NotConnected()
        if connection.needs_reconnect:
            raise ReconnectRequired()
        return connection

    @asynccontextmanager
    async def _folder_errors(self, *, not_a_folder: service.OrganizerError) -> AsyncIterator[None]:
        """Turn what the Drive client raises into the errors the folder routes answer with."""
        try:
            yield
        except ValueError:
            raise service.Invalid("invalid_folder") from None
        except DriveAuthError:
            await self.flag_needs_reconnect()
            raise ReconnectRequired() from None
        except DriveNotFoundError:
            raise FolderNotFound() from None
        except DriveNotAFolderError:
            raise not_a_folder from None
        except DriveTransientError:
            raise DriveUnavailable() from None
        except CredentialStoreError:
            raise DriveUnavailable() from None
        except DriveError:
            raise DriveRejected() from None

    @staticmethod
    def _folder_item(folder: DriveFile) -> dict[str, Any]:
        """``can_move``: ``True``/``False`` as Drive reports it, ``None`` when it did not say."""
        return {"id": folder.id, "name": folder.name, "can_move": folder.can_move_children}

    async def browse_folders(self, parent: str, page_token: str | None) -> dict[str, Any]:
        """One page of sub-folders of ``parent`` ("root" is My Drive) for the folder picker."""
        connection = await self._ready_connection()
        async with self._folder_errors(not_a_folder=FolderNotFound()):
            client = await self._client_for(connection)
            page = await client.list_folders(parent, page_token)
            folder = await self._listed_parent(client, parent) if parent != "root" else None
        return {
            "parent": folder,
            "items": [self._folder_item(item) for item in page.files],
            "next_page_token": page.next_page_token,
        }

    async def _listed_parent(self, client: DriveClient, parent: str) -> dict[str, Any]:
        """The folder being listed. A missing, trashed or non-folder parent is a 404, and a dead
        login is surfaced, but any other failure here must not fail a listing that already
        succeeded: the parent is then returned without its name and permission (``can_move``
        ``None``)."""
        try:
            remote = await client.get_folder(parent)
        except (DriveNotFoundError, DriveNotAFolderError):
            raise FolderNotFound() from None
        except DriveAuthError:
            raise
        except (DriveError, CredentialStoreError):
            return {"id": parent, "name": "", "can_move": None}
        if remote.trashed:
            raise FolderNotFound()
        return self._folder_item(remote)

    async def browse_shared_folders(self, page_token: str | None) -> dict[str, Any]:
        """One page of the folders other accounts shared with the connected one ("Shared with
        me"), the entry point for folders that are not under My Drive."""
        connection = await self._ready_connection()
        async with self._folder_errors(not_a_folder=FolderNotFound()):
            client = await self._client_for(connection)
            page = await client.list_shared_folders(page_token)
        return {
            "parent": None,
            "items": [self._folder_item(item) for item in page.files],
            "next_page_token": page.next_page_token,
        }

    async def resolve_folder(self, reference: str) -> dict[str, Any]:
        """Open the folder a pasted link or id points to, as the connected account.

        The text is only parsed (never fetched); the id it yields is then requested from the
        Drive API. Drive answers 404 both for a folder that does not exist and for one this
        account cannot see, and so does this method (``folder_not_found``).
        """
        connection = await self._ready_connection()
        folder_id = drive_links.parse_drive_folder_reference(reference)
        if folder_id is None:
            raise InvalidFolderReference()
        async with self._folder_errors(not_a_folder=NotAFolder()):
            client = await self._client_for(connection)
            folder = await client.get_folder(folder_id)
        if folder.trashed:
            raise FolderNotFound()
        return self._folder_item(folder)


# --------------------------------------------------------------------------- process-wide runtime


class DriveRuntime:
    """The engines of every account in this process, and the Drive OAuth manager.

    One process owns the Drive loops (run a single API worker, as SQLite requires anyway).
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        *,
        loops: bool | None = None,
        **engine_options: Any,
    ) -> None:
        self._session_factory = session_factory
        self._loops = is_loop_enabled() if loops is None else loops
        self._engine_options = engine_options
        self._engines: dict[str, DriveSyncEngine] = {}
        self._oauth_manager: GoogleOAuthManager | None = None
        self._connected_listeners: list[Callable[[str], None]] = []
        self._work_gate: asyncio.Lock | None = None

    def _factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            from trymypost_ai.infrastructure.db.session import AsyncSessionLocal

            self._session_factory = AsyncSessionLocal
        return self._session_factory

    def engine_for(self, user_id: str) -> DriveSyncEngine:
        engine = self._engines.get(user_id)
        if engine is None:
            engine = self._engines[user_id] = DriveSyncEngine(
                user_id, self._factory(), **self._engine_options
            )
        return engine

    @property
    def oauth_manager(self) -> GoogleOAuthManager:
        if self._oauth_manager is None:
            self._oauth_manager = create_drive_oauth_manager(
                self._authorized, transport=self._engine_options.get("oauth_transport")
            )
        return self._oauth_manager

    @property
    def loops_enabled(self) -> bool:
        return self._loops

    @property
    def work_gate(self) -> asyncio.Lock:
        """The one gate every heavy worker (AI captions, YouTube uploads) of every account takes turns at:
        a video is downloaded and processed one at a time on the whole server."""
        if self._work_gate is None:
            self._work_gate = asyncio.Lock()
        return self._work_gate

    def add_connected_listener(self, listener: Callable[[str], None]) -> None:
        """Call ``listener(user_id)`` after an account has connected Drive (other workers need Drive)."""
        if listener not in self._connected_listeners:
            self._connected_listeners.append(listener)

    def remove_connected_listener(self, listener: Callable[[str], None]) -> None:
        if listener in self._connected_listeners:
            self._connected_listeners.remove(listener)

    async def _authorized(self, user_id: str, account: AuthorizedAccount) -> None:
        """Called by the OAuth callback (which has no session): persist as the account that asked."""
        with use_user(user_id):
            engine = self.engine_for(user_id)
            await engine.handle_authorized(account)
            if self._loops:
                engine.start()
        for listener in list(self._connected_listeners):
            try:
                listener(user_id)
            except Exception:  # a listener must never fail the connection that was just made
                logger.warning("a Drive connection listener failed")

    async def connected_owners(self) -> list[str]:
        """The accounts that have a Drive connection Google has not rejected."""
        with use_user(None):  # system context: look across accounts, then act per account
            async with self._factory()() as db:
                rows = await db.execute(
                    select(DriveConnection.user_id).where(DriveConnection.needs_reconnect.is_(False))
                )
                return [user_id for (user_id,) in rows.all() if user_id]

    async def start_loops(self) -> int:
        """Start the polling loop of every account that already has a usable connection."""
        if not self._loops:
            return 0
        owners = await self.connected_owners()
        for user_id in owners:
            self.engine_for(user_id).start()
        return len(owners)

    async def shutdown(self) -> None:
        manager, engines = self._oauth_manager, list(self._engines.values())
        self._oauth_manager, self._engines = None, {}
        try:
            if manager is not None:
                await manager.close()
        finally:
            await asyncio.gather(*(engine.stop() for engine in engines), return_exceptions=True)


_runtime: DriveRuntime | None = None


def get_drive_runtime() -> DriveRuntime:
    global _runtime
    if _runtime is None:
        _runtime = DriveRuntime()
    return _runtime


def get_drive_engine() -> DriveSyncEngine:
    """The signed-in account's engine (also a FastAPI dependency; needs an authenticated request)."""
    return get_drive_runtime().engine_for(require_current_user_id())


def get_drive_oauth_manager() -> GoogleOAuthManager:
    """The process-wide Drive OAuth manager, created on first use."""
    return get_drive_runtime().oauth_manager


async def shutdown_drive_runtime() -> None:
    """Stop every loop and forget the OAuth transactions; safe to call when nothing was started."""
    global _runtime
    runtime, _runtime = _runtime, None
    if runtime is not None:
        await runtime.shutdown()


def is_loop_enabled(environ: dict[str, str] | None = None) -> bool:
    """Whether the lifespan should start the background loops.

    On by default; ``TRYMYPOST_DRIVE_SYNC=0`` turns them off (tests, one-off scripts).
    """
    values = environ if environ is not None else os.environ
    return values.get("TRYMYPOST_DRIVE_SYNC") != "0"
