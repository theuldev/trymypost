from trymypost_ai.domain.resume_evaluation import evaluate_job_coverage, evaluate_resume


RESUME = """Ana Example
ana@example.com
Summary
Backend engineer building APIs.
Experience
Engineer | Example Ltd | Jan/2020 - present
- Built Python APIs for internal systems and documented deployments.
Education
Computer Science, Example University, 2016 - 2020
Skills
Python, SQL
"""


def test_score_is_versioned_deterministic_and_evidence_is_grounded():
    first = evaluate_resume(RESUME)
    assert first == evaluate_resume(RESUME)
    assert first.rubric_version
    assert first.score is not None
    assert len(first.criteria) == 6
    assert [criterion.possible for criterion in first.criteria] == [25, 20, 20, 15, 10, 10]
    assert first.score == sum(criterion.earned for criterion in first.criteria)
    for criterion in first.criteria:
        for evidence in criterion.evidence:
            assert RESUME[evidence.start:evidence.end] == evidence.text


def test_unreadable_text_never_receives_numeric_score():
    for text in ("", "� � �", "a b c"):
        result = evaluate_resume(text)
        assert result.score is None
        assert result.warnings


def test_locale_dates_are_consistent_and_keywords_alone_do_not_prove_skills():
    pt = RESUME.replace("Jan/2020 - present", "jan/2020 – atual")
    en = RESUME.replace("Jan/2020 - present", "Jan/2020 – present")
    assert evaluate_resume(pt).criteria[-1].earned == evaluate_resume(en).criteria[-1].earned
    repeated = RESUME.replace("Built Python APIs for internal systems and documented deployments.", "Worked on internal systems.") + "\nPython Python Python Python"
    assert evaluate_resume(repeated).criteria[4].earned < evaluate_resume(RESUME).criteria[4].earned


def test_job_coverage_is_separate_and_only_explicit_requirements_count():
    job = "Required: Python. Nice to have: Kubernetes. Our team may also use Rust."
    coverage = evaluate_job_coverage(RESUME, job)
    assert coverage.score is not None
    assert any(item.status == "matched" for item in coverage.requirements)
    assert any(item.status == "missing_evidence" for item in coverage.requirements)
    rust = next(item for item in coverage.requirements if "Rust" in item.text)
    assert rust.status == "ambiguous"
    assert rust.kind == "unclear"
    assert evaluate_resume(RESUME).score == evaluate_resume(RESUME).score
    for item in coverage.requirements:
        assert job[item.job_evidence.start:item.job_evidence.end] == item.job_evidence.text


def test_reversed_experience_period_lowers_consistency_but_ongoing_roles_do_not():
    reversed_dates = RESUME.replace("Jan/2020 - present", "2024 - 2020")
    assert evaluate_resume(reversed_dates).criteria[-1].earned < evaluate_resume(RESUME).criteria[-1].earned


def test_distinct_explicit_requirements_are_counted_individually():
    coverage = evaluate_job_coverage(RESUME, "Required: Python and SQL. Preferred: Kubernetes.")
    assert [item.text for item in coverage.requirements] == ["Python", "SQL", "Kubernetes"]
    assert coverage.score == 80


def test_optional_summary_does_not_lower_structure_score():
    without_summary = RESUME.replace("Summary\nBackend engineer building APIs.\n", "")
    assert evaluate_resume(without_summary).criteria[1].earned == 20


def test_prose_mentions_are_not_mistaken_for_section_headings():
    prose = "Ana Example\nana@example.com\nMy experience includes skills and education in software delivery. I built internal systems in 2020."
    assert evaluate_resume(prose).criteria[1].earned == 5


def test_repeated_line_clarity_discount_cites_the_repeated_source():
    repeated = RESUME + "Built Python APIs for internal systems.\nBuilt Python APIs for internal systems.\n"
    clarity = evaluate_resume(repeated).criteria[3]
    assert clarity.earned < clarity.possible
    assert any(item.text == "Built Python APIs for internal systems." for item in clarity.evidence)
    assert all(repeated[item.start:item.end] == item.text for item in clarity.evidence)
