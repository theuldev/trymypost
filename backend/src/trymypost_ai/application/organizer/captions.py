"""AI captions for the organizer's short videos: the request side and the worker.

A short Drive video is fetched to a temporary folder, checked with ffprobe, sent to the
configured AI provider, and the answer (a title plus a caption and hashtags per platform) is
written into the post's channel fields the AI may write: the blank ones, and the ones it wrote
itself earlier and the person has not edited since (``ai_fields``). Nothing the person typed is
ever replaced. Google gets the whole video (Files API); any other supported provider gets one
image with a few frames and the speech transcript made on this computer.

Rules, in the order they matter:

* **One video at a time, server wide.** The machine is small: every account's worker takes turns
  at one shared gate (``CaptionRuntime``), there is no re-encoding, and the download goes to disk
  in chunks. Each account has its own worker, queue, Drive login and AI key; the work folders and
  the Gemini upload records are per post, so nothing is shared between accounts except the gate
  and the speech model.
* **No database write while a network call is in flight.** Each step is its own short
  transaction (claim, validate, write the result); the Drive download, the probe and the
  provider call run with no session open, so a slow network never holds SQLite's write lock.
* **Claim, then work.** A post is taken with one optimistic ``UPDATE ... WHERE ai_status IS
  NULL OR queued``; a second worker (or a double click) finds nothing to take. At startup,
  posts left ``generating`` by a crash go back to ``queued``.
* **Automatic only when asked.** Posts that were never processed are picked up only while
  ``ai_auto_generate`` is on; a post the person queued with the button always runs.
* **The temporary folder is always removed**, whatever happened, and so are leftovers of a
  crashed run. The record of a Gemini upload (Google only; needed to retry a failed remote
  delete) is kept elsewhere, in the business ``_cleanup`` folder that the business startup
  sweep reads.
* Errors are short codes (``caption_errors``). Transient ones retry with backoff, definitive
  ones fail the post at once, and a dead Drive login pauses the work without failing it.

Everything a worker does runs as its owner: its loop and tasks run inside ``use_user(owner)`` and
``_session`` refuses to open a database session in any other context. Nothing is started by
importing this module; the loops are started by the application lifespan next to the Drive
loops (and when an account connects Drive) and cancelled on shutdown.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import math
import re
import shutil
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer import caption_errors as errors
from trymypost_ai.application.organizer import rules, service
from trymypost_ai.application.organizer.caption_errors import Failure
from trymypost_ai.application.organizer.drive_engine import (
    DriveRuntime,
    DriveSyncEngine,
    NotConnected,
    ReconnectRequired,
    get_drive_runtime,
    is_loop_enabled,
)
from trymypost_ai.infrastructure.config import APP_CACHE_DIR
from trymypost_ai.infrastructure.credentials import CredentialStoreError
from trymypost_ai.infrastructure.db.models.organizer import ContentPost
from trymypost_ai.infrastructure.db.repositories.app_settings_repository import (
    AppSettingsRepository,
)
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, require_current_user_id, use_user
from trymypost_ai.infrastructure.provider_errors import ProviderFailure
from trymypost_ai.integrations.drive import DriveAuthError, DriveClient

logger = logging.getLogger(__name__)

VIDEO_NAME = "video.mp4"
STARTUP_DELAY_SECONDS = 5.0
IDLE_POLL_SECONDS = 60.0
MAX_PER_CYCLE = 25

FetchVideo = Callable[[DriveClient, str, Path, int, "int | None"], Awaitable[int]]
Probe = Callable[[Path], Any]
Generate = Callable[..., Awaitable[Any]]
LoadSettings = Callable[[AsyncSession], Awaitable[Any]]
Sleep = Callable[[float], Awaitable[None]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- provider settings


@dataclass(frozen=True)
class ProviderConfig:
    """What the provider call needs. The key lives only in memory, never in a repr or a log.

    ``provider`` is the upper-case name from the settings (one of
    ``caption_errors.SUPPORTED_PROVIDERS``); ``language`` is the speech language for the
    transcription of the non-Google providers (``None``: let the model detect it).
    """

    api_key: str = field(repr=False)
    model: str
    temperature: float
    credential_ref: str | None
    provider: str
    language: str | None = None


_SPEECH_LANGUAGES = frozenset({"pt", "en"})
_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def speech_language(value: object) -> str | None:
    """The speech-recognition language for an app language tag: ``pt-BR`` -> ``pt``,
    ``en-US`` -> ``en``, anything else ``None`` (detected from the audio)."""
    primary = str(value or "").strip().lower().replace("_", "-").split("-")[0]
    return primary if primary in _SPEECH_LANGUAGES else None


async def _default_load_settings(db: AsyncSession) -> Any:
    return await AppSettingsRepository.get_for_use(db)


async def load_provider(
    db: AsyncSession, load_settings: LoadSettings | None = None
) -> ProviderConfig | None:
    """The provider, key and model from the app settings, or ``None`` when AI is not usable.

    A cheap local check (database and credential store, no network): the provider must be one
    the captions support (``SUPPORTED_PROVIDERS``) and a key and a model must be stored.
    """
    try:
        settings = await (load_settings or _default_load_settings)(db)
    except CredentialStoreError:
        return None
    if settings is None:
        return None
    provider = str(getattr(settings, "provider", "") or "").strip().upper()
    if provider not in errors.SUPPORTED_PROVIDERS:
        return None
    api_key = str(getattr(settings, "api_key", "") or "").strip()
    model = str(getattr(settings, "model_name", "") or "").strip()
    if not api_key or not model:
        return None
    try:
        temperature = float(getattr(settings, "temperature", 0.7))
    except (TypeError, ValueError):
        temperature = 0.7
    return ProviderConfig(
        api_key=api_key,
        model=model,
        temperature=max(0.0, min(1.0, temperature)),
        credential_ref=getattr(settings, "api_key_credential_ref", None) or None,
        provider=provider,
        language=speech_language(getattr(settings, "language", None)),
    )


async def configured_provider(
    db: AsyncSession, load_settings: LoadSettings | None = None
) -> str | None:
    """The upper-case name of the provider AI captions would use, ``None`` when not usable.

    Same cheap local check as ``load_provider`` (that is what ``PostOut.ai.provider`` shows,
    so the UI can word its privacy notice). It never fails the request it decorates: a broken
    lookup reads as "not usable".
    """
    try:
        config = await load_provider(db, load_settings)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.info("could not read the AI provider (%s)", type(error).__name__)
        return None
    return config.provider if config is not None else None


# --------------------------------------------------------------------------- request side (routes)


async def request_generation(
    db: AsyncSession, post_id: str, *, load_settings: LoadSettings | None = None
) -> tuple[dict[str, Any], bool]:
    """Queue a post for caption generation (the "Gerar com IA" button).

    Works whether or not the automatic mode is on, and again after an earlier generation:
    fields the AI wrote and the person has not edited are regenerated, fields the person
    typed are left alone. Returns ``(post, accepted)``; ``accepted`` is ``False`` when the
    post was already queued or generating (a double click changes nothing). Raises
    ``NotFound``, ``Invalid`` (the post cannot take captions: not a short, already posted, no
    file, too long, too large, or nothing left to fill) or ``Conflict("ai_not_configured")``;
    the caller maps them to HTTP codes.
    """
    post = await db.get(ContentPost, post_id)
    if post is None:
        raise service.NotFound("post_not_found")
    if post.ai_status in (errors.AI_QUEUED, errors.AI_GENERATING):
        return service.serialize_post(post), False
    reason = service.post_ineligible_reason(post)
    if reason is not None:
        raise service.Invalid(reason)
    if await load_provider(db, load_settings) is None:
        raise service.Conflict(errors.NOT_CONFIGURED)

    result = await db.execute(
        update(ContentPost)
        .where(
            ContentPost.id == post_id,
            or_(
                ContentPost.ai_status.is_(None),
                ContentPost.ai_status.in_((errors.AI_DONE, errors.AI_FAILED)),
            ),
        )
        .values(ai_status=errors.AI_QUEUED, ai_error=None, ai_attempts=0, ai_next_attempt_at=None)
        .execution_options(synchronize_session=False)
    )
    accepted = result.rowcount == 1
    await db.commit()
    await db.refresh(post)
    return service.serialize_post(post), accepted


# --------------------------------------------------------------------------- candidate rules


def has_blank_field(post: ContentPost) -> bool:
    """Whether at least one channel field the AI could fill is empty."""
    for channel in post.channels:
        if rules.requires_title(channel.platform) and not (channel.title or "").strip():
            return True
        if not (channel.description or "").strip():
            return True
        if not any(tag and tag.strip() for tag in channel.hashtags or []):
            return True
    return False


# --------------------------------------------------------------------------- default hooks


async def _default_fetch_video(
    client: DriveClient,
    file_id: str,
    destination: Path,
    max_bytes: int,
    expected_size: int | None,
) -> int:
    return await client.stream_video_to_file(
        file_id, destination, max_bytes=max_bytes, expected_size=expected_size
    )


def _default_probe(path: Path) -> Any:
    from trymypost_ai.infrastructure.video import probe_for_analysis

    return probe_for_analysis(path)


def _probe_facts(probe: Any) -> tuple[float | None, bool | None]:
    """``(duration_s, has_audio)`` from a ``probe_for_analysis`` answer; ``None`` for what the
    probe did not say (the frames pipeline then probes the file itself)."""
    if not isinstance(probe, Mapping):
        return None, None
    duration = probe.get("duration")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        duration = None
    elif not math.isfinite(duration) or duration <= 0:
        duration = None
    has_audio = probe.get("has_audio")
    return (
        float(duration) if duration is not None else None,
        has_audio if isinstance(has_audio, bool) else None,
    )


async def _default_generate(
    path: Path,
    *,
    provider: str,
    language: str | None = None,
    probe: Any = None,
    model_dir: Path | None = None,
    **options: Any,
) -> Any:
    """Route one video to the right captioner.

    Google reads the whole video (Files API, with the upload manifest). Every other supported
    provider cannot take a video: it gets one contact sheet of frames plus the speech
    transcript, made here (``integrations.frame_captions``). ``provider`` has no default on
    purpose: a call that forgot it must fail, not pick where the video goes.
    """
    if provider == errors.GOOGLE:
        from trymypost_ai.integrations.video_captions import generate_captions

        return await generate_captions(path, **options)
    if provider not in errors.SUPPORTED_PROVIDERS:
        raise ProviderFailure("provider_missing_credentials")
    from trymypost_ai.integrations.frame_captions import generate_captions_from_frames

    duration_s, has_audio = _probe_facts(probe)
    return await generate_captions_from_frames(
        path,
        provider=provider,
        api_key=options["api_key"],
        model=options["model"],
        prompt=options["prompt"],
        temperature=options["temperature"],
        language=language,
        workdir=path.parent,
        duration_s=duration_s,
        has_audio=has_audio,
        model_dir=model_dir,
    )


def _default_manifest_dir() -> Path:
    """Where Gemini upload records live: the business module's ``_cleanup`` folder.

    Its startup sweep (``cleanup_remote_files``) already retries every ``_cleanup/*.json``
    with the vault key the record names, so a delete that failed here is retried there. The
    folder is outside the per-post temporary folder on purpose: that one is removed in
    ``finally``, which would remove the retry record with it.
    """
    from trymypost_ai.application.business.service import business_root

    return business_root() / "_cleanup"


# --------------------------------------------------------------------------- the engine


@dataclass
class CaptionReport:
    done: int = 0
    retried: int = 0
    failed: int = 0
    skipped: int = 0
    paused: bool = False

    @property
    def processed(self) -> int:
        return self.done + self.retried + self.failed + self.skipped

    def add(self, outcome: str) -> None:
        if outcome == "done":
            self.done += 1
        elif outcome == "retry":
            self.retried += 1
        elif outcome == "failed":
            self.failed += 1
        elif outcome == "skipped":
            self.skipped += 1


@dataclass(frozen=True)
class _Job:
    post_id: str
    file_id: str
    size_bytes: int | None
    attempts: int
    provider: ProviderConfig


class CaptionEngine:
    """Serial worker that turns queued posts and new short videos into captions.

    ``fetch_video``, ``probe`` and ``generate`` are the three steps that touch the network or
    the disk; they are injectable so tests need neither a provider nor ffmpeg. ``generate``
    is called as ``generate(path, **options)`` with the key, model, prompt, temperature,
    manifest, credential reference, provider, language, the probe's answer and the speech
    model folder; the default dispatches on ``provider`` (see ``_default_generate``).
    ``load_settings`` returns the app settings (default: ``AppSettingsRepository.get_for_use``).
    """

    def __init__(
        self,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        drive: DriveSyncEngine,
        *,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Sleep | None = None,
        fetch_video: FetchVideo | None = None,
        probe: Probe | None = None,
        generate: Generate | None = None,
        load_settings: LoadSettings | None = None,
        manifest_dir: Path | None = None,
        model_dir: Path | None = None,
        gate: asyncio.Lock | None = None,
    ) -> None:
        if not _USER_ID.fullmatch(user_id):
            raise ValueError("invalid user id")
        if drive.user_id != user_id:
            raise ValueError("a caption worker needs its own account's Drive engine")
        self.user_id = user_id
        self._session_factory = session_factory
        self._drive = drive
        self._model_dir = model_dir
        self._gate = gate
        self._clock = clock
        self._sleep = sleep or self._wait_or_wake
        self._fetch_video = fetch_video or _default_fetch_video
        self._probe = probe or _default_probe
        self._generate = generate or _default_generate
        self._load_settings = load_settings
        self._manifest_dir = manifest_dir
        self._wake = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._loop_task: asyncio.Task[Any] | None = None
        self.drive.add_sync_listener(self.wake)

    # ------------------------------------------------------------------ plumbing

    @property
    def drive(self) -> DriveSyncEngine:
        return self._drive

    def _session(self) -> AsyncSession:
        """A database session, only inside the owner's context (fails closed)."""
        if get_current_user_id() != self.user_id:
            raise RuntimeError("Caption worker used outside its owner's context")
        return self._session_factory()

    @property
    def load_settings(self) -> LoadSettings | None:
        """The app-settings hook (``None`` means the stored settings), for the routes."""
        return self._load_settings

    @property
    def work_root(self) -> Path:
        """``<cache>/organizer/ai``: one folder per post, only while that post is being worked on."""
        return self.drive.cache_dir / "organizer" / "ai"

    @property
    def speech_model_dir(self) -> Path:
        """``<cache>/whisper``: where the speech model is downloaded once and kept. Shared by every
        account (it holds no user data), and outside ``work_root`` on purpose: the per-post folders
        (and the startup sweep of leftovers) must never take the model with them."""
        return self._model_dir if self._model_dir is not None else APP_CACHE_DIR / "whisper"

    def manifest_path(self, post_id: str) -> Path:
        """Record of the Gemini upload of one post (kept until the remote file is deleted).
        Only the Google path writes one."""
        directory = self._manifest_dir if self._manifest_dir is not None else _default_manifest_dir()
        return directory / f"remote-captions-{self.work_dir(post_id).name}.json"

    def work_dir(self, post_id: str) -> Path:
        """The temporary folder of one post. ``ValueError`` unless ``post_id`` is a UUID."""
        try:
            canonical = str(uuid.UUID(post_id))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("work folders are named after post UUIDs") from None
        if canonical != post_id:
            raise ValueError("work folders are named after canonical post UUIDs")
        return self.work_root / canonical

    def wake(self) -> None:
        """Ask the loop to look for work now instead of waiting out its interval."""
        self._wake.set()

    async def _wait_or_wake(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    # ------------------------------------------------------------------ startup recovery

    async def recover(self) -> int:
        """Run once at startup: posts left ``generating`` by a crash go back to ``queued`` and
        the temporary folders of that crash are removed. (Gemini uploads whose deletion was
        interrupted are retried by the business startup sweep, from their manifests.)
        Returns how many posts were put back."""
        async with self._session() as db:
            result = await db.execute(
                update(ContentPost)
                .where(ContentPost.ai_status == errors.AI_GENERATING)
                .values(ai_status=errors.AI_QUEUED, ai_next_attempt_at=None)
                .execution_options(synchronize_session=False)
            )
            await db.commit()
        recovered = int(result.rowcount or 0)
        await asyncio.to_thread(self._remove_stale_work_dirs)
        if recovered:
            logger.info("%d interrupted caption generation(s) queued again", recovered)
        return recovered

    def _remove_stale_work_dirs(self) -> None:
        root = self.work_root
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            shutil.rmtree(entry, ignore_errors=True)

    # ------------------------------------------------------------------ one cycle

    async def run_cycle(self) -> CaptionReport:
        """Process what is due, one video after another, until nothing is left (or Drive is
        unreachable). Never overlaps itself."""
        report = CaptionReport()
        async with self._run_lock:
            for _ in range(MAX_PER_CYCLE):
                if self._gate is None:
                    outcome = await self._process_next()
                else:
                    async with self._gate:  # one video at a time across all accounts, taking turns
                        outcome = await self._process_next()
                if outcome == "idle":
                    break
                if outcome == "paused":
                    report.paused = True
                    break
                report.add(outcome)
        return report

    async def _process_next(self) -> str:
        """Take the next due post and run it. One of idle, paused, lost, done, retry,
        failed, skipped."""
        async with self._session() as db:
            post_id = await self._pick(db)
        if post_id is None:
            return "idle"
        try:
            client = await self.drive.get_client()
        except (NotConnected, ReconnectRequired, CredentialStoreError):
            return "paused"  # leave it queued: it is not the video's fault
        except DriveAuthError:
            await self.drive.flag_needs_reconnect()
            return "paused"
        claimed = await self._claim(post_id)
        if isinstance(claimed, str):
            return claimed
        return await self._run(client, claimed)

    async def _pick(self, db: AsyncSession) -> str | None:
        """The next post to work on (read only). Queued posts first, oldest first; then, only
        with the automatic mode on, never-processed short videos with something to fill."""
        now = self._clock()
        queued = (
            await db.execute(
                select(ContentPost.id, ContentPost.ai_next_attempt_at)
                .where(ContentPost.ai_status == errors.AI_QUEUED)
                .order_by(ContentPost.created_at, ContentPost.id)
            )
        ).all()
        for post_id, due in queued:
            if due is None or service.utc(due) <= now:
                return post_id

        if not (await service.get_settings(db))["ai_auto_generate"]:
            return None
        if await load_provider(db, self._load_settings) is None:
            return None
        rows = await db.scalars(
            select(ContentPost)
            .where(
                ContentPost.ai_status.is_(None),
                ContentPost.format == "short",
                ContentPost.drive_file_id.is_not(None),
                ContentPost.sync_state == "ok",
                ContentPost.status.in_(service.EDITABLE_STATUSES),
                ContentPost.duration_ms.is_not(None),
                ContentPost.duration_ms <= errors.MAX_DURATION_MS,
                ContentPost.size_bytes.is_not(None),
                ContentPost.size_bytes <= errors.MAX_SIZE_BYTES,
            )
            .order_by(ContentPost.created_at, ContentPost.id)
        )
        for post in rows.all():
            if has_blank_field(post):
                return post.id
        return None

    async def _claim(self, post_id: str) -> _Job | str:
        """Take the post (``generating``) and check it is still worth working on.

        Returns the job, or the outcome when there is nothing to run: ``lost`` (someone else
        took it), ``skipped`` (it no longer takes captions) or ``failed`` (it can never work).
        """
        async with self._session() as db:
            now = self._clock()
            taken = await db.execute(
                update(ContentPost)
                .where(
                    ContentPost.id == post_id,
                    or_(
                        ContentPost.ai_status.is_(None),
                        and_(
                            ContentPost.ai_status == errors.AI_QUEUED,
                            or_(
                                ContentPost.ai_next_attempt_at.is_(None),
                                ContentPost.ai_next_attempt_at <= now,
                            ),
                        ),
                    ),
                )
                .values(ai_status=errors.AI_GENERATING, ai_error=None)
                .execution_options(synchronize_session=False)
            )
            if taken.rowcount != 1:
                await db.rollback()
                return "lost"
            post = await db.get(ContentPost, post_id, populate_existing=True)
            if post is None:  # deleted between the update and the read
                await db.rollback()
                return "lost"

            reason = service.post_ineligible_reason(post)
            if reason in (errors.NOT_A_SHORT, errors.ALREADY_POSTED, errors.NOTHING_TO_FILL):
                # Nothing to say (and no point in asking the provider): drop the request.
                post.ai_status, post.ai_error = None, None
                await db.commit()
                return "skipped"
            code = {
                errors.NO_FILE: errors.FILE_MISSING,
                errors.TOO_LONG: errors.VIDEO_TOO_LONG,
                errors.TOO_LARGE: errors.VIDEO_TOO_LARGE,
            }.get(reason or "")
            provider = None
            if code is None:
                provider = await load_provider(db, self._load_settings)
                if provider is None:
                    code = errors.NOT_CONFIGURED
            if code is not None or provider is None or not post.drive_file_id:
                post.ai_status = errors.AI_FAILED
                post.ai_error = code or errors.OPERATION_FAILED
                post.ai_next_attempt_at = None
                await db.commit()
                logger.info("caption generation not started (%s)", post.ai_error)
                return "failed"
            job = _Job(
                post_id=post.id,
                file_id=post.drive_file_id,
                size_bytes=post.size_bytes,
                attempts=int(post.ai_attempts or 0),
                provider=provider,
            )
            await db.commit()
            return job

    # ------------------------------------------------------------------ the work (no database)

    async def _run(self, client: DriveClient, job: _Job) -> str:
        """Fetch, probe and caption one video, then record the result. The download folder
        is removed whatever happens."""
        captions: Any = None
        failure: Failure | None = None
        workdir: Path | None = None
        try:
            workdir = self.work_dir(job.post_id)
            manifest = self.manifest_path(job.post_id)
            prompt = self._prompt()
            await asyncio.to_thread(self._prepare, workdir)
            video = workdir / VIDEO_NAME
            await self._fetch_video(
                client, job.file_id, video, errors.MAX_SIZE_BYTES, job.size_bytes
            )
            probe = await self._probe_video(video)
            captions, _usage = await self._generate(
                video,
                api_key=job.provider.api_key,
                model=job.provider.model,
                prompt=prompt,
                temperature=job.provider.temperature,
                manifest=manifest,
                credential_ref=job.provider.credential_ref,
                provider=job.provider.provider,
                language=job.provider.language,
                probe=probe,
                model_dir=self.speech_model_dir,
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failure = errors.classify_failure(error)
            logger.info(
                "caption generation step failed (%s, %s)", failure.code, type(error).__name__
            )
        finally:
            # Synchronous on purpose: this must also run when the task is being cancelled.
            if workdir is not None:
                shutil.rmtree(workdir, ignore_errors=True)

        try:
            if failure is None:
                return await self._finish_success(job, captions)
            return await self._finish_failure(job, failure)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # The post stays "generating"; the next start puts it back in the queue.
            logger.warning("could not record a caption result (%s)", type(error).__name__)
            return "failed"

    @staticmethod
    def _prompt() -> str:
        from trymypost_ai.application.prompts import get_prompt

        prompt = get_prompt("organizer_captions").get("system")
        if not isinstance(prompt, str) or not prompt.strip():
            raise RuntimeError("the caption prompt is missing")
        return prompt

    @staticmethod
    def _prepare(workdir: Path) -> None:
        shutil.rmtree(workdir, ignore_errors=True)  # never start from someone's leftovers
        workdir.mkdir(parents=True, exist_ok=True)

    async def _probe_video(self, video: Path) -> Any:
        if inspect.iscoroutinefunction(self._probe):
            return await self._probe(video)
        outcome = await asyncio.to_thread(self._probe, video)
        return await outcome if inspect.isawaitable(outcome) else outcome

    # ------------------------------------------------------------------ recording the result

    async def _finish_success(self, job: _Job, captions: Any) -> str:
        channels = {
            platform: (text.description, list(text.hashtags))
            for platform, text in captions.channels.items()
        }
        async with self._session() as db:
            written = await service.fill_ai_channel_fields(
                db, job.post_id, captions.title, channels
            )
        return "done" if written is not None else "skipped"

    async def _finish_failure(self, job: _Job, failure: Failure) -> str:
        outcome = "failed"
        async with self._session() as db:
            now = self._clock()
            post = await db.get(ContentPost, job.post_id, populate_existing=True)
            if post is None or post.ai_status != errors.AI_GENERATING:
                return "skipped"
            if failure.pause:
                post.ai_status, post.ai_error, post.ai_next_attempt_at = errors.AI_QUEUED, None, None
                outcome = "paused"
            elif failure.transient:
                attempts = job.attempts + 1
                post.ai_attempts = attempts
                post.ai_error = failure.code
                if attempts >= errors.MAX_ATTEMPTS:
                    post.ai_status, post.ai_next_attempt_at = errors.AI_FAILED, None
                else:
                    wait = max(
                        errors.backoff_seconds(attempts),
                        min(failure.retry_after or 0.0, errors.RETRY_AFTER_CAP_SECONDS),
                    )
                    post.ai_status = errors.AI_QUEUED
                    post.ai_next_attempt_at = now + timedelta(seconds=wait)
                    outcome = "retry"
            else:
                post.ai_status, post.ai_error, post.ai_next_attempt_at = (
                    errors.AI_FAILED,
                    failure.code,
                    None,
                )
            await db.commit()
        if failure.pause:
            await self.drive.flag_needs_reconnect()
        return outcome

    # ------------------------------------------------------------------ loop

    async def _seconds_until_due(self) -> float | None:
        """Seconds until the earliest queued retry; ``None`` when none is waiting."""
        try:
            async with self._session() as db:
                rows = await db.scalars(
                    select(ContentPost.ai_next_attempt_at).where(
                        ContentPost.ai_status == errors.AI_QUEUED,
                        ContentPost.ai_next_attempt_at.is_not(None),
                    )
                )
                dues = [service.utc(value) for value in rows.all()]
        except Exception:
            return None
        if not dues:
            return None
        return max(0.0, (min(dues) - self._clock()).total_seconds())

    async def run_forever(self) -> None:
        # Let the app finish starting (and the first Drive sync, which wakes us) before the
        # first look at the queue.
        await self._sleep(STARTUP_DELAY_SECONDS)
        try:
            await self.recover()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("caption recovery failed (%s)", type(error).__name__)
        while True:
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("caption cycle failed (%s)", type(error).__name__)
            delay = IDLE_POLL_SECONDS
            due = await self._seconds_until_due()
            if due is not None:
                delay = min(delay, max(due, 1.0))
            await self._sleep(delay)

    async def _run_as_owner(self) -> None:
        with use_user(self.user_id):
            await self.run_forever()

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.get_running_loop().create_task(self._run_as_owner())

    async def stop(self) -> None:
        """Cancel the loop (an unfinished video goes back to the queue at the next start)."""
        task, self._loop_task = self._loop_task, None
        self.drive.remove_sync_listener(self.wake)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


# --------------------------------------------------------------------------- process-wide runtime


class CaptionRuntime:
    """The caption workers of every account in this process, taking turns at one shared gate.

    A worker exists for each account that has a Drive connection (it reads the videos from there). The
    loops start with the application and when an account connects Drive; ``TRYMYPOST_DRIVE_SYNC=0``
    switches them off together with the Drive loops.
    """

    def __init__(
        self,
        drive_runtime: DriveRuntime | None = None,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        loops: bool | None = None,
        **engine_options: Any,
    ) -> None:
        self._drive_runtime = drive_runtime
        self._session_factory = session_factory
        self._loops = is_loop_enabled() if loops is None else loops
        self._engine_options = engine_options
        self._engines: dict[str, CaptionEngine] = {}
        self._gate: asyncio.Lock | None = None
        self._hooked = False

    @property
    def drive_runtime(self) -> DriveRuntime:
        if self._drive_runtime is None:
            self._drive_runtime = get_drive_runtime()
        return self._drive_runtime

    def _factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            from trymypost_ai.infrastructure.db.session import AsyncSessionLocal

            self._session_factory = AsyncSessionLocal
        return self._session_factory

    def engine_for(self, user_id: str) -> CaptionEngine:
        engine = self._engines.get(user_id)
        if engine is None:
            if self._gate is None:
                self._gate = asyncio.Lock()
            engine = self._engines[user_id] = CaptionEngine(
                user_id,
                self._factory(),
                self.drive_runtime.engine_for(user_id),
                gate=self._gate,
                **self._engine_options,
            )
        return engine

    def _on_drive_connected(self, user_id: str) -> None:
        if self._loops:
            self.engine_for(user_id).start()

    async def start_loops(self) -> int:
        """Start the worker of every account that already has a usable Drive connection."""
        if not self._hooked:  # an account that connects Drive later gets its worker too
            self.drive_runtime.add_connected_listener(self._on_drive_connected)
            self._hooked = True
        if not self._loops:
            return 0
        owners = await self.drive_runtime.connected_owners()
        for user_id in owners:
            self.engine_for(user_id).start()
        return len(owners)

    async def shutdown(self) -> None:
        engines, self._engines = list(self._engines.values()), {}
        if self._hooked:
            self.drive_runtime.remove_connected_listener(self._on_drive_connected)
            self._hooked = False
        await asyncio.gather(*(engine.stop() for engine in engines), return_exceptions=True)


_runtime: CaptionRuntime | None = None


def get_caption_runtime() -> CaptionRuntime:
    global _runtime
    if _runtime is None:
        _runtime = CaptionRuntime()
    return _runtime


def get_caption_engine() -> CaptionEngine:
    """The signed-in account's worker (also a FastAPI dependency; needs an authenticated request)."""
    return get_caption_runtime().engine_for(require_current_user_id())


async def shutdown_caption_runtime() -> None:
    """Stop every worker; safe to call when nothing was started."""
    global _runtime
    runtime, _runtime = _runtime, None
    if runtime is not None:
        await runtime.shutdown()
