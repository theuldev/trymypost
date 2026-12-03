from collections.abc import Mapping

from trymypost_ai.application.prompts import PROMPT_FILES, get_prompt, load_prompts


def test_load_prompts_loads_all_registered_yaml_resources() -> None:
    load_prompts()
    loaded_prompts = {
        key: get_prompt(key)
        for key in PROMPT_FILES
    }

    assert len(PROMPT_FILES) == 25
    assert 'resume_analysis' in loaded_prompts
    assert set(loaded_prompts) == set(PROMPT_FILES)
    assert all(
        isinstance(prompt, Mapping) and prompt
        for prompt in loaded_prompts.values()
    )
