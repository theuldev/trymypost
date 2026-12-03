import base64
import io
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont


def font_path():
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "business-assets" / "Inter.ttf"
    source = Path(__file__).resolve().parents[2] / "assets" / "Inter.ttf"
    for path in (bundled, source):
        if path.is_file():
            return str(path)
    raise ValueError("Fonte da capa indisponível. Reinstale o aplicativo.")


def compose_thumbnail(directory: Path, profile: dict, config: dict):
    profile = {**profile, **{key: config[key] for key in ("primary_color", "secondary_color", "logo") if config.get(key)}}
    if not config.get("show_logo", True):
        profile["logo"] = None
    source = directory / ("background.png" if config["mode"] == "ai" else f"frame-{config['frame_index']}.png")
    with Image.open(source) as opened:
        image = opened.convert("RGB")
    scale = max(1080 / image.width, 1920 / image.height) * config["zoom"]
    image = image.resize((max(1080, round(image.width * scale)), max(1920, round(image.height * scale))), Image.Resampling.LANCZOS)
    x = round((image.width - 1080) * config["crop_x"])
    y = round((image.height - 1920) * config["crop_y"])
    image = image.crop((x, y, x + 1080, y + 1920)).convert("RGBA")
    overlay = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(overlay)
    color = profile["secondary_color"]
    rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
    for row in range(1920):
        alpha = int(210 * max(0, (row / 1920 - 0.35) / 0.65))
        draw.line((0, row, 1080, row), fill=(*rgb, alpha))
    image = Image.alpha_composite(image, overlay)
    draw = ImageDraw.Draw(image)
    text = config["title"]
    text_x = round(1080 * config["text_x"])
    text_y = round(1920 * config["text_y"])
    width = 1080 - text_x - 64
    for size in range(88, 23, -2):
        font = ImageFont.truetype(font_path(), size)
        lines, line = [], ""
        for word in text.split():
            candidate = f"{line} {word}".strip()
            if draw.textlength(candidate, font=font) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
                line = ""
            # Split a single overlong word only when it cannot fit on its own.
            for char in word:
                if draw.textlength(line + char, font=font) > width:
                    lines.append(line)
                    line = ""
                line += char
        if line.strip():
            lines.append(line.rstrip())
        if len(lines) * (size + 16) <= 1920 - text_y - 80:
            break
    draw.rounded_rectangle((text_x, text_y - 34, text_x + 100, text_y - 20), radius=7, fill=profile["primary_color"])
    draw.multiline_text((text_x, text_y), "\n".join(lines), font=font, fill="white", spacing=16, stroke_width=1)
    if profile.get("logo"):
        data = base64.b64decode(profile["logo"].split(",", 1)[1])
        with Image.open(io.BytesIO(data)) as opened:
            logo = opened.convert("RGBA")
        logo.thumbnail((230, 180), Image.Resampling.LANCZOS)
        image.alpha_composite(logo, (round(1080 * config["logo_x"]), round(1920 * config["logo_y"])))
    temporary = directory / "thumbnail.tmp"
    image.convert("RGB").save(temporary, format="PNG")
    temporary.replace(directory / "thumbnail.png")
