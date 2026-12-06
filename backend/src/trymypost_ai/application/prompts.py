from importlib.resources import files
from typing import Any, Dict

import yaml


PROMPT_FILES = {
    "topic_suggest": "topic_suggestor.yaml",
    "topic_research": "topic_researcher.yaml",
    "post_generation": "post_generator.yaml",
    "post_from_description": "post_from_description.yaml",
    "hashtag_suggestion": "hashtag_suggestor.yaml",
    "review": "post_reviewer.yaml",
    "hook_generation": "hook_generator.yaml",
    "visual_suggestion": "visual_suggestor.yaml",
    "code_generator": "code_generator.yaml",
    "email_analyzer": "email_analyzer.yaml",
    "email_tavily_researcher": "email_tavily_researcher.yaml",
    "email_generator": "email_generator.yaml",
    "job_extraction": "job_extraction.yaml",
    "job_matching": "job_matching.yaml",
    "job_synthesis": "job_synthesis.yaml",
    "job_market_researcher": "job_market_researcher.yaml",
    "candidate_extractor": "candidate_extractor.yaml",
    "candidate_profile_extractor": "candidate_profile_extractor.yaml",
    "autofill_suggestions": "autofill_suggestions.yaml",
    "resume_improvements": "resume_improvements.yaml",
    "resume_analysis": "resume_analysis.yaml",
    "job_application_extraction": "job_application_extraction.yaml",
    "job_compatibility": "job_compatibility.yaml",
    "job_question_answerer": "job_question_answerer.yaml",
    "job_salary": "job_salary.yaml",
    "organizer_captions": "organizer_captions.yaml",
}

PROMPT_TEMPLATES: Dict[str, Dict[str, Any]] = {}


def load_prompts() -> None:
    global PROMPT_TEMPLATES
    loaded: Dict[str, Dict[str, Any]] = {}
    for key, filename in PROMPT_FILES.items():
        resource = files('trymypost_ai.prompts').joinpath(filename)
        prompt = yaml.safe_load(resource.read_text(encoding='utf-8'))
        if not isinstance(prompt, dict) or not prompt:
            raise ValueError(f'Prompt resource is empty or invalid: {filename}')
        loaded[key] = prompt
    PROMPT_TEMPLATES = loaded


def get_prompt(key: str) -> Dict[str, Any]:
    if not PROMPT_TEMPLATES:
        load_prompts()
    return PROMPT_TEMPLATES.get(key, {})


STYLE_MAP = {
    "Technical": "technical, direct, focused on architecture, performance and best practices",
    "Humor/Technology": "light, ironic, dev memes, relatable daily situations",
    "Minimalist": "short, direct, one central idea, clean formatting",
    "Trends/News": "journalistic, 'what's new', practical impact, urgency",
}

STRUCTURE_INSTRUCTIONS = {
    "Listicle (5 tips, 3 mistakes...)": "Structure as numbered list with 5-7 items. Each item: strong title + 1-2 sentences of practical explanation. Use emojis as bullets.",
    "Storytelling (Personal story)": "Start with narrative hook (moment of tension/discovery). Develop journey with beginning/middle/end. End with applicable lesson.",
    "Before/After (Transformation)": "Initial scenario (pain/problem) → Action/Discovery → Measurable result. Use visual contrast with 'Before' and 'After'.",
    "Open Question (Engagement)": "Present short context + provocative question at the end. Leave room for comments. Don't give the answer.",
    "Strong Opinion (Controversial)": "Polarizing statement in first line. Argue with 3 technical points. Anticipate counter-arguments. Invite disagreement.",
    "Mini Tutorial (Step by step)": "Clear objective → Prerequisites → Numbered steps (3-5) → Expected result → Next steps.",
}
