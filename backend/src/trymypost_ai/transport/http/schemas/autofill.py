from typing import Literal

from pydantic import BaseModel, Field


class FormQuestion(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=2, max_length=1000)
    type: Literal["text", "textarea", "email", "tel", "number", "url", "date", "select", "radio", "checkbox"]
    options: list[str] = Field(default_factory=list, max_length=500)


class AutofillSuggestionRequest(BaseModel):
    page_url: str = Field(max_length=2000)
    job_title: str = Field(default="", max_length=300)
    job_description: str = Field(default="", max_length=8000)
    questions: list[FormQuestion] = Field(min_length=1, max_length=5)


class FormSuggestion(BaseModel):
    id: str
    answer: str | list[str] | None = None
    supported: bool = False
    sources: list[str] = Field(default_factory=list)


class AutofillSuggestionResponse(BaseModel):
    answers: list[FormSuggestion]
