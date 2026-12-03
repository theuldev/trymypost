import json
from pathlib import Path

from trymypost_ai.domain.resume_evaluation import evaluate_job_coverage, evaluate_resume


def test_versioned_synthetic_corpus():
    path = Path(__file__).parent / "fixtures" / "resume_evaluation" / "cases.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    assert fixture["rubric_version"] == "1.0.0"
    for case in fixture["cases"]:
        result = evaluate_resume(case["resume"])
        assert result.score == case["score"], case["name"]
        assert (result.score is not None) == case["readable"], case["name"]
        assert {item.id: item.earned for item in result.criteria} == case["criteria"], case["name"]
        if case.get("evidence"):
            assert any(case["evidence"] in item.text for criterion in result.criteria for item in criterion.evidence), case["name"]
        if "job" in case:
            coverage = evaluate_job_coverage(case["resume"], case["job"])
            assert coverage.score == case["job_score"], case["name"]
