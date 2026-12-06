"""Gemini captions for the organizer's short videos.

Same mechanics as `video_analysis.analyze_video` (Files API upload, wait while the provider
processes the file, JSON answer constrained by a response schema, remote file always deleted)
but with the packaged `organizer_captions` prompt and a caption schema. Provider failures are
reduced to stable `ProviderFailure` codes: no provider text is ever kept, logged or raised.
"""
import asyncio
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from trymypost_ai.infrastructure.provider_errors import ProviderFailure, classify_provider_error

PROCESSING_TIMEOUT_SECONDS = 240
POLL_SECONDS = 2
DELETE_TIMEOUT_SECONDS = 15

TITLE_MAX_CHARS = 100
HASHTAG_MAX_CHARS = 100
HASHTAG_CAPS = {"instagram_reels": 4, "tiktok": 4, "youtube_shorts": 3}


class PlatformCaption(BaseModel):
    caption: str
    hashtags: list[str]


class ShortsDescription(BaseModel):
    description: str
    hashtags: list[str]


class CaptionResult(BaseModel):
    # The Gemini `response_schema`; mirrors the JSON contract in organizer_captions.yaml.
    # (No docstring on purpose: pydantic would send it to the provider as the schema description.)
    title: str
    instagram_reels: PlatformCaption
    tiktok: PlatformCaption
    youtube_shorts: ShortsDescription


@dataclass(frozen=True)
class CaptionText:
    description: str
    hashtags: list[str]


@dataclass(frozen=True)
class NormalizedCaptions:
    title: str | None
    channels: dict[str, CaptionText]  # keys: instagram_reels, tiktok, youtube_shorts


_WHITESPACE = re.compile(r"\s+")
_TITLE_TRAILING = " ,;:-–—/"


def _clean_title(raw: str) -> str | None:
    title = _WHITESPACE.sub(" ", raw).strip()
    if len(title) > TITLE_MAX_CHARS:
        head = title[:TITLE_MAX_CHARS]
        if title[TITLE_MAX_CHARS] == " ":
            title = head
        elif " " in head:
            title = head.rsplit(" ", 1)[0]
        else:
            title = head
        title = title.rstrip(_TITLE_TRAILING)
    return title or None


def _clean_hashtags(raw: list[str], cap: int) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        body = _WHITESPACE.sub("", str(item)).replace("#", "")
        if not body:
            continue
        tag = "#" + body
        if len(tag) > HASHTAG_MAX_CHARS:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(tag)
        if len(cleaned) == cap:
            break
    return cleaned


def _clean_text(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()


def normalize_result(result: CaptionResult) -> NormalizedCaptions:
    """Pure clean-up of the provider's answer; the text of captions is kept as written."""
    texts = {
        "instagram_reels": (result.instagram_reels.caption, result.instagram_reels.hashtags),
        "tiktok": (result.tiktok.caption, result.tiktok.hashtags),
        "youtube_shorts": (result.youtube_shorts.description, result.youtube_shorts.hashtags),
    }
    channels: dict[str, CaptionText] = {}
    for platform, (text, hashtags) in texts.items():
        description = _clean_text(text)
        if description:
            channels[platform] = CaptionText(description, _clean_hashtags(hashtags, HASHTAG_CAPS[platform]))
    return NormalizedCaptions(_clean_title(result.title), channels)


def _generation_config(temperature: float | None) -> types.GenerateContentConfig:
    options: dict = {}
    if temperature is not None and math.isfinite(temperature):
        options["temperature"] = min(1.0, max(0.0, float(temperature)))
    return types.GenerateContentConfig(
        response_mime_type="application/json", response_schema=CaptionResult, **options,
    )


def _parse(text: str | None) -> CaptionResult:
    # Never classify or re-raise validation errors: they quote the provider's text.
    if not text:
        raise ProviderFailure("provider_rejected")
    try:
        return CaptionResult.model_validate_json(text)
    except (ValidationError, ValueError):
        raise ProviderFailure("provider_rejected") from None


def _failure_code(error: BaseException) -> str:
    code = classify_provider_error(error)
    if code != "operation_failed":
        return code
    # google-genai's APIError carries the HTTP status as an int `code`, which the shared
    # classifier does not read (a 503 would otherwise look like an unknown failure).
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status = getattr(current, "code", None)
        if isinstance(status, int) and not isinstance(status, bool):
            if status in (408, 425) or status >= 500:
                return "provider_unavailable"
            if status == 429:
                return "provider_rate_limited"
            if 400 <= status < 500:
                return "provider_rejected"
        current = current.__cause__ or current.__context__
    return "operation_failed"


async def _delete_remote(client, uploaded, manifest: Path) -> None:
    try:
        await asyncio.wait_for(asyncio.shield(client.files.delete(name=uploaded.name)), DELETE_TIMEOUT_SECONDS)
        manifest.unlink(missing_ok=True)
    except (Exception, asyncio.CancelledError) as error:
        # Keep only the remote reference (never credentials) so a later sweep can retry.
        if getattr(error, "code", None) == 404:
            manifest.unlink(missing_ok=True)


async def _run(path: Path, api_key: str, model: str, prompt: str, temperature: float | None,
               manifest: Path, credential_ref: str | None) -> tuple[NormalizedCaptions, dict]:
    async with genai.Client(api_key=api_key).aio as client:
        uploaded = None
        try:
            uploaded = await client.files.upload(file=str(path), config=types.UploadFileConfig(mime_type="video/mp4"))
            if credential_ref:
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps({"name": uploaded.name, "credential_ref": credential_ref}), encoding="utf-8")
            async with asyncio.timeout(PROCESSING_TIMEOUT_SECONDS):
                while uploaded.state and uploaded.state.name == "PROCESSING":
                    await asyncio.sleep(POLL_SECONDS)
                    uploaded = await client.files.get(name=uploaded.name)
            if not uploaded.state or uploaded.state.name != "ACTIVE":
                raise ProviderFailure("provider_rejected")
            response = await client.models.generate_content(
                model=model, contents=[uploaded, prompt], config=_generation_config(temperature),
            )
            captions = normalize_result(_parse(response.text))
            usage = response.usage_metadata
            return captions, {"stage": "video_captions", "model": model,
                              "input_tokens": getattr(usage, "prompt_token_count", None),
                              "output_tokens": getattr(usage, "candidates_token_count", None),
                              "total_tokens": getattr(usage, "total_token_count", None), "cost_usd": None}
        finally:
            if uploaded and uploaded.name:
                await _delete_remote(client, uploaded, manifest)


async def generate_captions(path: Path, *, api_key: str, model: str, prompt: str, temperature: float | None,
                            manifest: Path, credential_ref: str | None) -> tuple[NormalizedCaptions, dict]:
    """Upload `path`, ask Gemini for per-platform captions and return them normalized plus usage.

    Raises `ProviderFailure` (codes only). `manifest` records the remote file until it has been
    deleted: keep it outside any temporary folder that is removed afterwards, because a failed
    delete is retried from it. Without `credential_ref` no manifest is written.
    """
    try:
        return await _run(path, api_key, model, prompt, temperature, manifest, credential_ref)
    except ProviderFailure:
        raise
    except Exception as error:
        raise ProviderFailure(_failure_code(error)) from None

