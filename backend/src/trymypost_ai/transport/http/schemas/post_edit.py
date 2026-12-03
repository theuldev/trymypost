from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class PostEditBase(BaseModel):
    post_index: int = Field(ge=0)
    content: str
    original_content: Optional[str] = None


class PostEditCreate(PostEditBase):
    @field_validator("content")
    @classmethod
    def nonblank_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Content must not be blank")
        return value


class PostEditResponse(PostEditBase):
    id: str
    post_id: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
