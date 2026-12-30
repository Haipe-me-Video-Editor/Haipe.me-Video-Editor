import json
import subprocess

import numpy as np

from editor import picturecheck
from editor.style import load_style

SIZE = (270, 480)


def _clip(path, vf="null", dur=2):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=270x480:r=30:d={dur}", "-vf",
                    f"{vf},scale=out_color_matrix=bt709,format=yuv420p", "-colorspace", "bt709", "-c:v", "libx264", "-crf",
                    "8", str(path)], check=True)


def _plan(**extra):
    return {"format": "9:16", "segments": [{"src": "raw.mp4", "in": 0.0, "out": 2.0}], "graphics": [],
            "captions": {"enabled": False}, **extra}


def test_a_faithful_render_passes_and_a_tint_is_caught(tmp_path):
    (tmp_path / "out").mkdir()
    _clip(tmp_path / "raw.mp4")
    _clip(tmp_path / "out" / "final.mp4")
    same = picturecheck.colour_shift(tmp_path, _plan(), load_style(), SIZE)
    assert same["frames"] and same["worst"] < 1
    _clip(tmp_path / "out" / "final.mp4", "format=gbrp,lutrgb=r=val*0.9")
    assert picturecheck.colour_shift(tmp_path, _plan(), load_style(), SIZE)["worst"] > picturecheck.MAX_SHIFT


def test_covered_moments_are_not_compared():
    plan = _plan(broll=[{"at": 0.0, "dur": 1.0}], looks=[{"type": "bars", "at": 1.5, "dur": 0.5}])
    assert picturecheck.clear_moments(plan) == []
    times = [t for t, _, _ in picturecheck.clear_moments(_plan(broll=[{"at": 0.0, "dur": 1.0}]))]
    assert times and min(times) > 1.1


def _graphic(path, x, y):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black@0:s=270x480:r=30:d=1,format=rgba",
                    "-vf", f"drawbox=x={x}:y={y}:w=60:h=40:color=red@1:t=fill:replace=1", "-c:v", "qtrle", str(path)],
                   check=True)


def test_a_card_under_the_apps_buttons_is_named(tmp_path):
    (tmp_path / "work").mkdir()
    g = {"type": "stat", "at": 1.0, "dur": 1.0}
    save = lambda: (tmp_path / "work" / "graphics.json").write_text(json.dumps([{"spec": g, "file": "g.mov"}]))  # noqa: E731
    assert picturecheck.outside_safe_zone(tmp_path, _plan(graphics=[g]), SIZE) is None  # no list from the render
    save()
    _graphic(tmp_path / "work" / "g.mov", 60, 200)
    assert picturecheck.outside_safe_zone(tmp_path, _plan(graphics=[g]), SIZE) == []
    _graphic(tmp_path / "work" / "g.mov", 205, 400)
    (line,) = picturecheck.outside_safe_zone(tmp_path, _plan(graphics=[g]), SIZE)
    assert "stat at 1.0s" in line and "right" in line and "bottom" in line
    assert picturecheck.outside_safe_zone(tmp_path, _plan(graphics=[{**g, "at": 2.0}]), SIZE) is None  # plan changed


def test_the_push_zoom_is_followed(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "work").mkdir()
    _clip(tmp_path / "raw.mp4")
    from editor import render
    plan = _plan(segments=[{"src": "raw.mp4", "in": 0.0, "out": 2.0, "push": 1.4}])
    render.build_base(tmp_path, plan, SIZE).rename(tmp_path / "out" / "final.mp4")
    assert np.isfinite(r := picturecheck.colour_shift(tmp_path, plan, load_style(), SIZE)["worst"]) and r < 1.5
