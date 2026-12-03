from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints, SecretStr, field_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Platform = Literal["instagram", "tiktok", "linkedin", "youtube_shorts"]


class CompanyProfileInput(BaseModel):
    name: Annotated[Text, Field(max_length=200)]
    presentation: Text
    products_services: Text
    audience: Text
    tone: Text
    differentiators: str = Field(default="", max_length=8000)
    default_cta: Text
    website: str = Field(default="", max_length=500)
    primary_color: Color = "#2563eb"
    secondary_color: Color = "#0f172a"
    logo: str | None = Field(default=None, max_length=3_000_000)

    @field_validator("logo")
    @classmethod
    def validate_logo(cls, value):
        if value:
            import base64
            import io
            from PIL import Image
            try:
                prefix, encoded = value.split(",", 1)
                if prefix not in ("data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64"):
                    raise ValueError()
                with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
                    if image.width * image.height > 16_000_000:
                        raise ValueError()
                    image.verify()
            except Exception:
                raise ValueError("Logo inválido. Use PNG, JPEG ou WebP de até 2 MB.") from None
        return value


class VideoAnalysis(BaseModel):
    summary: str = Field(default="", max_length=12000)
    speech: str = Field(default="", max_length=30000)
    key_messages: list[str] = Field(default_factory=list, max_length=30)
    visual_demonstrations: list[str] = Field(default_factory=list, max_length=30)
    on_screen_text: list[str] = Field(default_factory=list, max_length=50)
    thumbnail_moments: list[Annotated[float, Field(ge=0, le=180, allow_inf_nan=False)]] = Field(default_factory=list, max_length=3)
    needs_more_context: bool = False
    missing_information: str = Field(default="", max_length=4000)


class PlatformCopy(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=12000)


class CopyRequest(BaseModel):
    platform: Platform | None = None


class Briefing(BaseModel):
    objective: str = Field(default="", max_length=4000)
    cta: str = Field(default="", max_length=2000)
    complement: str = Field(default="", max_length=8000)


class ThumbnailConfig(BaseModel):
    mode: Literal["frame", "ai"] = "frame"
    frame_index: int = Field(default=0, ge=0, le=2)
    title: str = Field(default="", max_length=100)
    text_x: float = Field(default=0.08, ge=0.04, le=0.4)
    text_y: float = Field(default=0.68, ge=0.05, le=0.85)
    logo_x: float = Field(default=0.08, ge=0, le=0.75)
    logo_y: float = Field(default=0.08, ge=0, le=0.9)
    crop_x: float = Field(default=0.5, ge=0, le=1)
    crop_y: float = Field(default=0.5, ge=0, le=1)
    zoom: float = Field(default=1, ge=1, le=3)
    primary_color: Color | None = None
    secondary_color: Color | None = None
    logo: str | None = Field(default=None, max_length=3_000_000)
    show_logo: bool = True

    @field_validator("logo")
    @classmethod
    def validate_logo(cls, value):
        return CompanyProfileInput.validate_logo(value)


class FrameRequest(BaseModel):
    seconds: float = Field(ge=0, le=180, allow_inf_nan=False)


class VideoSettingsInput(BaseModel):
    model: str = Field(default="gemini-flash-latest", min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9.\-_/]+$")
    api_key: SecretStr | None = None
