"""Provider wording with strict source-grounded validation."""

import json
import re

from langchain_core.messages import HumanMessage, SystemMessage

from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.domain.resume_evaluation import Finding

MAX_PROVIDER_CHARS = 60_000
_CONNECTORS = {
    "a", "an", "the", "and", "or", "to", "for", "with", "in", "on", "of", "at", "by", "from",
    "um", "uma", "o", "os", "as", "e", "ou", "de", "do", "da", "dos", "das", "em", "com", "para",
}
_NEGATIONS = {"not", "never", "no", "without", "não", "nunca", "sem"}


def _valid_example(example: str, source: str) -> bool:
    if len(example) > 500 or not example.strip():
        return False
    source_tokens = [token.casefold() for token in re.findall(r"[\w#+.-]+", source)]
    example_tokens = [token.casefold() for token in re.findall(r"[\w#+.-]+", example)]
    if any(token in source_tokens and token not in example_tokens for token in _NEGATIONS):
        return False
    remaining = iter(source_tokens)
    return all(token in _CONNECTORS or any(candidate == token for candidate in remaining) for token in example_tokens)


async def generate_improvements(text: str, findings: tuple[Finding, ...], llm) -> list[dict]:
    if len(text) > MAX_PROVIDER_CHARS:
        raise ValueError("resume_content_too_long")
    prompt = get_prompt("resume_improvements")
    if not prompt:
        raise ValueError("resume_improvements_invalid")
    payload = [{"criterion": finding.criterion, "evidence": [item.text for item in finding.evidence]} for finding in findings]
    raw = await llm.ainvoke([
        SystemMessage(content=prompt["system"]),
        HumanMessage(content=json.dumps({"resume": text, "findings": payload}, ensure_ascii=False)),
    ])
    try:
        parsed = json.loads(raw.content if hasattr(raw, "content") else raw)
        items = parsed["suggestions"]
        if not isinstance(items, list) or len(items) != len(findings):
            raise ValueError
        by_criterion = {finding.criterion: finding for finding in findings}
        if len(by_criterion) != len(findings):
            raise ValueError
        result = []
        seen = set()
        for item in items:
            criterion = item["criterion"]
            example = item.get("example")
            if criterion not in by_criterion or criterion in seen:
                raise ValueError
            seen.add(criterion)
            finding = by_criterion[criterion]
            if example is not None and (
                not isinstance(example, str)
                or not any(_valid_example(example, evidence.text) for evidence in finding.evidence)
            ):
                raise ValueError
            result.append({
                "priority": finding.priority, "criterion": criterion,
                "problem": finding.problem, "action": finding.action,
                "evidence": [vars(value) for value in finding.evidence],
                "example": example,
            })
        return sorted(result, key=lambda item: -item["priority"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("resume_improvements_invalid") from None
