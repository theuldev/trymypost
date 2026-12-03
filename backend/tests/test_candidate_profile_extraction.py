import json

import pytest
from langchain_core.runnables import RunnableLambda

from trymypost_ai.application.services.candidate_profile_extraction_service import extract_candidate_profile


@pytest.mark.asyncio
async def test_long_resume_merges_experience_from_multiple_sections():
    calls = []

    async def respond(prompt):
        calls.append(str(prompt))
        index = len(calls)
        return json.dumps({"experiences": [{"role": f"Role {index}", "company": "Acme", "description": "Built APIs", "technologies": ["Python"]}]})

    llm = RunnableLambda(respond)
    resume = ("Experience at Acme with Python APIs. " * 600).strip()
    extracted = await extract_candidate_profile(resume, llm)
    assert len(calls) >= 2
    assert len(extracted.experiences) == len(calls)
