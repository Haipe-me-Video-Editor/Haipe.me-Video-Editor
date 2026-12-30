import subprocess

import numpy as np
import pytest

from editor import clips, color, render, retouch
from editor.fx.core import Ctx


def test_hdr_is_detected_from_the_transfer():
    assert color.is_hdr({"transfer": "arib-std-b67"}) and color.is_hdr({"transfer": "smpte2084"})
    assert not color.is_hdr({"transfer": "bt709"}) and not color.is_hdr({})


def test_rgb_conversions_name_the_bt709_matrix():
    assert "matrixin=709" in color.RGB_IN and "matrix=709:range=limited" in color.RGB_OUT and "gbrap" in color.RGBA_OUT
    assert color.TAGS[color.TAGS.index("-colorspace") + 1] == "bt709"
    assert "tonemap=tonemap=mobius" in color.SDR_CHAIN and color.SDR_CHAIN.endswith("format=yuv420p")


# ---- the footage keeps its colour through every step that passes frames as raw RGB ---------------------------------

BARS = [(30, 130), (90, 130), (130, 130), (180, 130), (240, 130)]


def _bars(path, matrix="bt709", tag="bt709", full=False):
    """Saturated bars with sound: where a wrong YUV matrix shows most."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "smptehdbars=s=270x480:r=30:d=1", "-f", "lavfi",
                    "-i", "anullsrc=r=48000:cl=stereo", "-vf", f"scale=out_color_matrix={matrix}:out_range={'pc' if full else 'tv'},format="
                    f"{'yuvj420p' if full else 'yuv420p'}",
                    "-colorspace", tag, "-color_primaries", tag, "-color_trc", "bt709",
                    "-color_range", "pc" if full else "tv", "-shortest", "-c:v", "libx264",
                    "-crf", "8", "-c:a", "aac", str(path)], check=True)
    return path


def _patches(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.5", "-i", str(path), "-frames:v", "1", "-vf",
                          f"scale=270:480,{color.RGB_IN},format=rgb24", "-f", "rawvideo", "-"], capture_output=True,
                         check=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(480, 270, 3).astype(int)
    return np.array([img[y, x] for x, y in BARS])


def test_an_effect_window_keeps_the_footage_colour(tmp_path):
    src = _bars(tmp_path / "a.mp4")
    ctx = Ctx(src, tmp_path / "out.mp4", {"type": "x", "dur": 0.8}, {}, tmp_path / "w", (270, 480), 30)
    with ctx.writer() as w:
        for f in ctx.frames():
            w(f)
    assert np.abs(_patches(ctx.out) - _patches(src)).max() <= 3  # was 30: BT.601 numbers under a 709 label


def test_a_retouched_clip_keeps_the_footage_colour(tmp_path, monkeypatch):
    monkeypatch.setattr(retouch, "landmarker", lambda video: None)
    monkeypatch.setattr(retouch, "landmarks", lambda *a: None)
    src = _bars(tmp_path / "a.mp4")
    out = retouch.retouch_video(src, tmp_path / "out.mp4", size=(270, 480))
    assert np.abs(_patches(out) - _patches(src)).max() <= 3


@pytest.mark.parametrize("matrix,tag,full", [("bt601", "smpte170m", False), ("bt601", "bt470bg", True),
                                             ("bt709", "bt709", True)])
def test_bt601_and_full_range_clips_keep_their_look(tmp_path, monkeypatch, matrix, tag, full):
    monkeypatch.setattr(retouch, "landmarker", lambda video: None)
    monkeypatch.setattr(retouch, "landmarks", lambda *a: None)
    monkeypatch.setattr(clips, "face_center_x", lambda *a: None)

    def steps(name, *how):  # the clip through each path that takes a source file
        d = tmp_path / name
        (d / "work").mkdir(parents=True)
        src = _bars(d / "a.mp4", *how)
        base = render.build_base(d, {"segments": [{"src": "a.mp4", "in": 0, "out": 0.9}]}, (270, 480))
        return [_patches(p) for p in (base, clips.cut(src, 0, 0.9, d / "cut.mov"),
                                      retouch.retouch_video(src, d / "out.mp4", size=(270, 480)))]
    for got, want in zip(steps("phone", matrix, tag, full), steps("ordinary")):
        assert np.abs(got - want).max() <= 7  # full range read wrongly: 10-20; a wrong matrix: up to 30


def test_only_hdr_and_bt601_sources_are_converted():
    assert color.to_rec709({"space": "bt709"}) == "" == color.to_rec709({"space": None})
    assert "matrixin=470bg" in color.to_rec709({"space": "bt470bg"})
    assert color.to_rec709({"transfer": "arib-std-b67", "space": "bt2020nc"}) == color.SDR_CHAIN
