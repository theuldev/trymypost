"""Explicit AI extraction of editable candidate-profile suggestions from one resume."""

import json
import re
from typing import Any

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.transport.http.schemas.candidate_profile import CandidateProfileExtractionResponse

MAX_RESUME_EXTRACTION_CHARS = 60_000
EXTRACTION_CHUNK_CHARS = 12_000


def _parse_json(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        raise ValueError("candidate_profile_extraction_invalid")
    text = value.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("candidate_profile_extraction_invalid") from None
        try:
            parsed = json.loads(text[start : end + 1])
        except (ValueError, TypeError):
            raise ValueError("candidate_profile_extraction_invalid") from None
    if not isinstance(parsed, dict):
        raise ValueError("candidate_profile_extraction_invalid")
    return parsed


def _normalize_empty_values(value: Any) -> Any:
    if isinstance(value, str):
        cleaned = value.strip()
        return None if cleaned.casefold() in {"", "null", "none", "n/a"} else cleaned
    if isinstance(value, dict):
        return {key: _normalize_empty_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_empty_values(item) for item in value]
    return value


async def extract_candidate_profile(resume_content: str, llm) -> CandidateProfileExtractionResponse:
    content = (resume_content or "").strip()
    if not content:
        raise ValueError("resume_content_empty")
    if len(content) > MAX_RESUME_EXTRACTION_CHARS:
        raise ValueError("resume_content_too_long")

    prompt_data = get_prompt("candidate_profile_extractor")
    if not prompt_data:
        raise ValueError("candidate_profile_extraction_unavailable")
    prompt = PromptTemplate(
        template=prompt_data.get("template", ""),
        input_variables=prompt_data.get("input_variables", ["resume_content"]),
    )
    merged: dict = {}
    for start in range(0, len(content), EXTRACTION_CHUNK_CHARS - 300):
        chunk = content[start:start + EXTRACTION_CHUNK_CHARS]
        raw = await (prompt | llm | StrOutputParser()).ainvoke({"resume_content": chunk})
        parsed = _parse_json(raw)
        try:
            extracted = CandidateProfileExtractionResponse.model_validate(
                _normalize_empty_values(parsed)
            ).model_dump()
        except Exception:
            # Do not include the model response or resume text in errors or logs.
            raise ValueError("candidate_profile_extraction_invalid") from None
        for group, data in extracted.items():
            if isinstance(data, list):
                existing = merged.setdefault(group, [])
                for item in data:
                    if item not in existing:
                        existing.append(item)
            elif isinstance(data, dict):
                existing = merged.setdefault(group, {})
                for field, value in data.items():
                    if isinstance(value, dict):
                        nested = existing.setdefault(field, {})
                        for key, item in value.items():
                            if nested.get(key) is None and item is not None:
                                nested[key] = item
                    elif existing.get(field) is None and value is not None:
                        existing[field] = value
    return CandidateProfileExtractionResponse.model_validate(merged)
