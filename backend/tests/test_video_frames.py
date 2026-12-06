"""Contact sheet of a short video: pure geometry/size helpers plus real FFmpeg-generated clips."""
import asyncio
import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from trymypost_ai.infrastructure import video
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations import video_frames as vf


def _has_ffmpeg() -> bool:
    try:
        video.executable("ffmpeg")
        video.executable("ffprobe")
        return True
    except ValueError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg/ffprobe not installed")


def _encode(path: Path, source: str) -> Path:
    command = [video.executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", source,
               "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(command, check=True, capture_output=True)
    return path


def gradient_clip(path: Path, width: int, height: int, seconds: int = 9) -> Path:
    """Colour depends only on the time: red grows and blue shrinks, so a frame reveals its moment."""
    return _encode(path, f"nullsrc=s={width}x{height}:r=5:d={seconds},format=rgb24,"
                         f"geq=r='255*T/{seconds}':g='0':b='255*(1-T/{seconds})'")


def noisy_clip(path: Path) -> Path:
    # 5 fps x 2 s: its last frame starts at 1.8 s, before the 94% mark (1.89 s) of the last slice.
    return _encode(path, "testsrc2=s=640x360:r=5:d=2,noise=alls=80:allf=t+u")


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    if not _has_ffmpeg():
        pytest.skip("FFmpeg/ffprobe not installed")
    root = tmp_path_factory.mktemp("frame-clips")
    return {
        "landscape": gradient_clip(root / "landscape.mp4", 160, 90),
        "portrait": gradient_clip(root / "portrait.mp4", 90, 160),
        "noisy": noisy_clip(root / "noisy.mp4"),
    }


def decode(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def cell_pixels(sheet: Image.Image, columns: int = 3, rows: int = 3) -> list[tuple[int, int, int]]:
    """Centre pixel of every grid cell, row by row (the gradient is uniform inside a frame)."""
    width, height = sheet.size
    return [sheet.getpixel((int((column + 0.5) * width / columns), int((row + 0.5) * height / rows)))
            for row in range(rows) for column in range(columns)]


# ---------------------------------------------------------------- pure helpers

def test_timestamps_are_the_midpoints_of_equal_slices():
    assert vf.frame_timestamps(9, 9) == [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5]
    assert vf.frame_timestamps(18, 3) == [3.0, 9.0, 15.0]
    assert vf.frame_timestamps(10, 1) == [5.0]
    with pytest.raises(ValueError):
        vf.frame_timestamps(10, 0)


@pytest.mark.parametrize("frame", [(1080, 1920), (1920, 1080), (480, 480), (270, 480), (480, 270), (3000, 400)])
def test_grid_cells_keep_the_aspect_ratio_and_fit_the_edge(frame):
    width, height = frame
    plan = vf.plan_grid(width, height, 3, 3, 1280)
    assert abs(plan.cell_width / plan.cell_height - width / height) < 0.02 * (width / height) + 0.02
    assert plan.width <= 1280 and plan.height <= 1280
    assert plan.cell_width <= width and plan.cell_height <= height
    # as large as it can be: one of the two sheet sides is (almost) full
    assert max(plan.width, plan.height) > 1280 - 3 * 4 - 8


def test_vertical_video_gives_a_tall_sheet_and_horizontal_a_wide_one():
    tall = vf.plan_grid(1080, 1920, 3, 3, 1280)
    wide = vf.plan_grid(1920, 1080, 3, 3, 1280)
    assert tall.cell_height > tall.cell_width and tall.height > tall.width
    assert wide.cell_width > wide.cell_height and wide.width > wide.height
    assert (tall.cell_width, tall.cell_height) == (wide.cell_height, wide.cell_width)


def test_grid_never_upscales_a_small_frame():
    plan = vf.plan_grid(40, 30, 3, 3, 1280)
    assert (plan.cell_width, plan.cell_height) == (40, 30)


def test_grid_rejects_impossible_input():
    with pytest.raises(ValueError):
        vf.plan_grid(0, 100, 3, 3, 1280)
    with pytest.raises(ValueError):
        vf.plan_grid(100, 100, 3, 3, 10)


def test_cells_are_laid_out_left_to_right_then_top_to_bottom():
    plan = vf.GridPlan(columns=3, rows=3, cell_width=10, cell_height=20, gutter=4)
    assert plan.origin(0) == (4, 4)
    assert plan.origin(1) == (18, 4)
    assert plan.origin(2) == (32, 4)
    assert plan.origin(3) == (4, 28)
    assert plan.origin(8) == (32, 52)
    assert (plan.width, plan.height) == (46, 76)


def test_fit_in_cell_keeps_the_ratio_and_never_exceeds_the_cell():
    assert vf.fit_in_cell(200, 100, 100, 100) == (100, 50)
    assert vf.fit_in_cell(100, 200, 100, 100) == (50, 100)
    assert vf.fit_in_cell(100, 100, 100, 100) == (100, 100)
    for size in ((270, 480), (4000, 3), (3, 4000)):
        width, height = vf.fit_in_cell(*size, 100, 100)
        assert 1 <= width <= 100 and 1 <= height <= 100


def test_budget_loop_returns_the_first_rendering_within_the_budget():
    calls = []

    def render(edge, quality):
        calls.append((edge, quality))
        return b"x" * {1280: 500, 1024: 300, 640: 90}[edge]

    steps = ((1280, 80), (1024, 70), (640, 45))
    assert vf.fit_to_budget(render, steps, 300) == b"x" * 300
    assert calls == [(1280, 80), (1024, 70)]  # best quality first, stops at the first that fits
    calls.clear()
    assert vf.fit_to_budget(render, steps, 10_000) == b"x" * 500 and calls == [(1280, 80)]


def test_budget_loop_returns_the_smallest_when_nothing_fits():
    sizes = {80: 500, 70: 300, 45: 400}
    steps = ((1280, 80), (1024, 70), (640, 45))
    assert vf.fit_to_budget(lambda edge, quality: b"x" * sizes[quality], steps, 10) == b"x" * 300
    with pytest.raises(ValueError):
        vf.fit_to_budget(lambda edge, quality: b"", (), 10)


def test_quality_steps_shrink_towards_a_sane_floor():
    edges = [edge for edge, _ in vf.QUALITY_STEPS]
    qualities = [quality for _, quality in vf.QUALITY_STEPS]
    assert edges == sorted(edges, reverse=True) and qualities == sorted(qualities, reverse=True)
    assert vf.QUALITY_STEPS[0][0] >= 1024 and vf.QUALITY_STEPS[-1][0] >= 384 and vf.QUALITY_STEPS[-1][1] >= 30


def test_composition_places_frames_in_reading_order_without_stretching():
    frames = [Image.new("RGB", (90, 160), (index * 25, 0, 0)) for index in range(9)]
    sheet = vf.compose_sheet(frames, 3, 3, 1280)
    assert sheet.size == (3 * 90 + 4 * 4, 3 * 160 + 4 * 4)
    plan = vf.plan_grid(90, 160, 3, 3, 1280)
    for index in range(9):
        left, top = plan.origin(index)
        assert sheet.getpixel((left + 45, top + 80)) == (index * 25, 0, 0)


def test_a_frame_with_another_ratio_is_letterboxed_not_stretched():
    first = Image.new("RGB", (100, 100), (200, 0, 0))
    wide = Image.new("RGB", (200, 100), (0, 200, 0))
    sheet = vf.compose_sheet([first, wide], 2, 1, 1280)
    plan = vf.plan_grid(100, 100, 2, 1, 1280)
    left, top = plan.origin(1)
    assert sheet.getpixel((left + 50, top + 50)) == (0, 200, 0)  # the centre has the picture
    assert sheet.getpixel((left + 50, top + 2)) == vf.BACKGROUND  # but the cell's top strip stays empty
    assert sheet.getpixel((left + 50, top + 97)) == vf.BACKGROUND


def test_composition_rejects_a_wrong_number_of_frames():
    frames = [Image.new("RGB", (10, 10)) for _ in range(5)]
    with pytest.raises(ValueError):
        vf.compose_sheet(frames, 2, 2, 1280)
    with pytest.raises(ValueError):
        vf.compose_sheet([], 2, 2, 1280)


# ---------------------------------------------------------------- real clips

@needs_ffmpeg
async def test_sheet_of_a_real_clip_is_one_jpeg_in_chronological_order(clips, tmp_path):
    data = await vf.build_contact_sheet(clips["landscape"], tmp_path, duration_s=9.0)
    assert data[:3] == b"\xff\xd8\xff" and data[-2:] == b"\xff\xd9"
    assert len(data) <= 120_000
    pixels = cell_pixels(decode(data))
    reds = [pixel[0] for pixel in pixels]
    blues = [pixel[2] for pixel in pixels]
    assert reds == sorted(reds) and len(set(reds)) == 9, reds  # left->right, top->bottom = oldest->newest
    assert blues == sorted(blues, reverse=True) and len(set(blues)) == 9, blues
    # frame i sits at (i + 0.5) / 9 of the video
    for index, red in enumerate(reds):
        assert abs(red - 255 * (index + 0.5) / 9) < 24, (index, red)
    assert list(tmp_path.iterdir()) == []  # temporary frames are gone


@needs_ffmpeg
async def test_sheet_keeps_the_videos_aspect_ratio(clips, tmp_path):
    portrait = decode(await vf.build_contact_sheet(clips["portrait"], tmp_path, duration_s=9.0))
    landscape = decode(await vf.build_contact_sheet(clips["landscape"], tmp_path, duration_s=9.0))
    assert portrait.height > portrait.width
    assert landscape.width > landscape.height
    assert abs(portrait.width / portrait.height - 9 / 16) < 0.05  # not squared, not stretched
    assert abs(landscape.width / landscape.height - 16 / 9) < 0.15


@needs_ffmpeg
async def test_sheet_is_reduced_until_it_fits_the_size_cap(clips, tmp_path):
    uncapped = await vf.build_contact_sheet(clips["noisy"], tmp_path, duration_s=2.0, max_bytes=10**9)
    capped = await vf.build_contact_sheet(clips["noisy"], tmp_path, duration_s=2.0)
    assert len(uncapped) > 120_000  # the first (best) encoding is over the default cap...
    assert len(capped) <= 120_000   # ...and the loop brought it under
    assert max(decode(capped).size) < max(decode(uncapped).size)
    tight = await vf.build_contact_sheet(clips["noisy"], tmp_path, duration_s=2.0, max_bytes=40_000)
    assert len(tight) <= 40_000 and len(tight) < len(capped)


@needs_ffmpeg
async def test_sheet_never_goes_below_the_floor_and_still_returns_an_image(clips, tmp_path):
    data = await vf.build_contact_sheet(clips["noisy"], tmp_path, duration_s=2.0, max_bytes=1)
    image = decode(data)
    floor_edge = vf.QUALITY_STEPS[-1][0]
    assert max(image.size) <= floor_edge and max(image.size) >= floor_edge - 16
    assert len(data) > 1


@needs_ffmpeg
async def test_a_frame_past_the_last_decoded_frame_falls_back_to_the_end_of_the_video(clips, tmp_path):
    # The 9th frame is requested at 1.889 s but the clip's last frame starts at 1.8 s: FFmpeg exits 0
    # without writing anything, which must not turn a good video into `video_invalid`.
    data = await vf.build_contact_sheet(clips["noisy"], tmp_path, duration_s=2.0)
    assert decode(data).size[0] > 0
    assert list(tmp_path.iterdir()) == []


@needs_ffmpeg
async def test_custom_grid_size(clips, tmp_path):
    image = decode(await vf.build_contact_sheet(clips["landscape"], tmp_path, duration_s=9.0, columns=2, rows=2))
    reds = [pixel[0] for pixel in cell_pixels(image, 2, 2)]
    assert reds == sorted(reds) and len(set(reds)) == 4


@needs_ffmpeg
async def test_a_corrupt_file_is_video_invalid_and_leaves_nothing_behind(tmp_path):
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"this is not a video")
    work = tmp_path / "work"
    with pytest.raises(VideoRejected) as raised:
        await vf.build_contact_sheet(corrupt, work, duration_s=5.0)
    assert raised.value.code == "video_invalid"
    assert list(work.iterdir()) == []


@pytest.mark.parametrize("duration", [0, -3, float("nan"), float("inf"), None, "9"])
async def test_an_unusable_duration_is_video_invalid(tmp_path, duration):
    with pytest.raises(VideoRejected) as raised:
        await vf.build_contact_sheet(tmp_path / "x.mp4", tmp_path, duration_s=duration)
    assert raised.value.code == "video_invalid"


async def test_an_extraction_failure_midway_is_video_invalid_and_cleans_up(tmp_path, monkeypatch):
    calls = []

    async def fake_run_tool(name, *args, timeout):
        calls.append((name, timeout))
        output = Path(args[-1])
        if len(calls) == 4:
            raise ValueError("Vídeo inválido ou corrompido. SECRET-VIDEO-NAME")
        output.write_bytes(b"not-really-a-png")
        return b""

    monkeypatch.setattr(vf, "run_tool", fake_run_tool)
    monkeypatch.setattr(vf, "executable", lambda name: "ffmpeg")
    with pytest.raises(VideoRejected) as raised:
        await vf.build_contact_sheet(tmp_path / "x.mp4", tmp_path / "work", duration_s=9.0)
    assert raised.value.code == "video_invalid" and "SECRET" not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert len(calls) == 4  # stops at the first failure
    assert all(name == "ffmpeg" and timeout <= 60 for name, timeout in calls)  # short, per-frame timeout
    assert list((tmp_path / "work").iterdir()) == []


async def test_undecodable_frames_are_video_invalid(tmp_path, monkeypatch):
    async def garbage(name, *args, timeout):
        Path(args[-1]).write_bytes(b"not an image at all")
        return b""

    monkeypatch.setattr(vf, "run_tool", garbage)
    monkeypatch.setattr(vf, "executable", lambda name: "ffmpeg")
    with pytest.raises(VideoRejected) as raised:
        await vf.build_contact_sheet(tmp_path / "x.mp4", tmp_path / "work", duration_s=9.0)
    assert raised.value.code == "video_invalid"
    assert list((tmp_path / "work").iterdir()) == []


async def test_missing_ffmpeg_is_not_reported_as_a_bad_video(tmp_path, monkeypatch):
    def missing(name):
        raise ValueError("FFmpeg/ffprobe indisponível.")

    monkeypatch.setattr(vf, "executable", missing)
    with pytest.raises(ValueError) as raised:
        await vf.build_contact_sheet(tmp_path / "x.mp4", tmp_path, duration_s=9.0)
    assert not isinstance(raised.value, VideoRejected)


async def test_extraction_runs_frame_by_frame_not_in_parallel(tmp_path, monkeypatch):
    active = 0
    peak = 0
    seeks = []

    async def fake_run_tool(name, *args, timeout):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        seeks.append(args[args.index("-ss") + 1])
        Image.new("RGB", (64, 36), (10, 20, 30)).save(args[-1])
        active -= 1
        return b""

    monkeypatch.setattr(vf, "run_tool", fake_run_tool)
    monkeypatch.setattr(vf, "executable", lambda name: "ffmpeg")
    data = await vf.build_contact_sheet(tmp_path / "x.mp4", tmp_path, duration_s=9.0)
    assert peak == 1
    assert seeks == ["0.500", "1.500", "2.500", "3.500", "4.500", "5.500", "6.500", "7.500", "8.500"]
    assert decode(data).size[0] > 64
