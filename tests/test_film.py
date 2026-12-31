"""Motion films: full-frame scenes that flow into each other (editor/graphics/film.py)."""
import json
import re
import subprocess

import numpy as np
import pytest

from editor import cli, editjson, ffmpeg
from editor.graphics import film as F

SCENES = [{"type": "title", "text": "Better coffee in 3 numbers", "hi": ["3 numbers"], "kicker": "Home brewing"},
          {"type": "number", "value": 92, "from": 20, "suffix": "°C", "label": "The ideal brew water"},
          {"type": "words", "text": "Too hot burns it", "hi": ["burns"]},
          {"type": "list", "title": "The method", "items": ["Grind fresh", "Pour slowly"]},
          {"type": "chart", "title": "Cups a day", "values": [1, 3, 2], "labels": ["Mon", "Tue", "Wed"]},
          {"type": "quote", "text": "Water comes first", "by": "A roaster"},
          {"type": "compare", "a": {"label": "Before", "text": "Flat"}, "b": {"label": "After", "text": "Bright"}},
          {"type": "end", "text": "Brew better", "sub": "Save this"}]
DEFAULT = {"name": "default"}


def _page(film, style=DEFAULT, size=(1080, 1920)):
    return F.film_html(film, F.look_for(film, style), size, F.timing(film), ["a.ttf"] * 4, {})


def test_a_good_film_passes_and_bad_scenes_are_named():
    assert F.validate({"scenes": SCENES}) == []
    bad = [{"type": "number", "value": "92%"}, {"type": "list", "items": []}, {"type": "spin"},
           {"type": "chart", "values": [1, -2], "labels": ["a", "b"]}, {"type": "chart", "values": [1, 2], "labels": ["a"]},
           {"type": "title", "text": "one two three four five six seven eight nine", "dur": 1.5},
           {"type": "image", "src": "nowhere.png"}, {"type": "title", "text": "x", "transition": "spin"}]
    errs = F.validate({"scenes": bad, "look": "beige"})
    assert all(any(f"scenes[{i}]" in e for e in errs) for i in range(len(bad))) and any("look" in e for e in errs)
    assert F.validate({}) and F.validate([])


def test_every_look_can_be_read_on_every_ground():
    for name, look in F.LOOKS.items():
        for ground, ink, accent in look["grounds"]:
            assert F.contrast(ink, ground) >= F.MIN_CONTRAST, (name, ground)
            assert F.contrast(F.on_colour(accent, ink, ground), accent) >= F.MIN_CONTRAST, (name, accent)
            assert F.contrast(accent, ground) >= 1.2, (name, ground)  # the travelling shape shows


def test_neighbouring_scenes_never_share_a_colour():
    for look in F.LOOKS:
        film = {"look": look, "scenes": SCENES}
        g = F.grounds(film, F.LOOKS[look])
        for i in range(1, len(g)):
            left = g[i - 1][2] if SCENES[i - 1]["type"] == "compare" else g[i - 1][0]
            assert g[i][0] != left


def test_a_brand_brings_its_colours_and_fonts():
    look = F.look_for({"scenes": SCENES}, {"name": "acme", "bg": "#101020", "ink": "#ffffff", "accent": "#ffcc00",
                                          "font": "Sora", "arabic_font": "Tajawal"})
    assert look["grounds"][0] == ("#101020", "#ffffff", "#ffcc00") and look["fonts"][:2] == ("Sora", "Tajawal")
    assert all(F.contrast(ink, g) >= F.MIN_CONTRAST for g, ink, _ in look["grounds"])


def test_scene_changes_land_on_beats_without_drifting():
    film = {"scenes": [{"type": "title", "text": "x", "dur": 3}] * 4}
    beats = [k * 0.52 for k in range(40)]
    times = F.timing(film, beats)
    ends = [round(a + d, 3) for a, d in times]
    assert all(min(abs(e - b) for b in beats) <= 1 / 30 for e in ends)
    assert all(abs(e - 3 * (k + 1)) <= F.SNAP + 1 / 30 for k, e in enumerate(ends))
    assert [a for a, _ in F.timing(film)] == [0, 3, 6, 9]


def test_arabic_runs_right_to_left_and_keeps_its_words_whole():
    page = _page({"look": "bold", "scenes": [{"type": "title", "text": "قهوة أفضل", "hi": ["أفضل"]}, SCENES[1]]})
    assert re.search(r'id="s0" dir="rtl"', page) and re.search(r'id="s1" dir="ltr"', page)
    assert "<b>قهوة</b>" in page and 'class="w hi"><b>أفضل</b>' in page


def test_text_is_escaped_and_nothing_loads_from_the_network():
    page = _page({"scenes": [{"type": "title", "text": "a <script>alert(1)</script> b"}]})
    assert "<script>alert" not in page and "http" not in page.replace("http://www.w3.org", "")


def test_bars_start_at_zero():
    html = F._chart({"values": [50, 100], "labels": ["a", "b"]})
    a, b = (float(x) for x in re.findall(r"height:([\d.]+)%", html))
    assert abs(b / a - 2) < 0.01


def test_every_change_of_scene_has_a_sound():
    film = {"scenes": SCENES}
    look = F.look_for(film, DEFAULT)
    data = F.film_data(film, look, F.timing(film))
    s = F.sounds(data, look)
    assert sum(x["kind"] == "whoosh" for x in s) == len(SCENES) - 1
    end = data[-1]["at"] + data[-1]["dur"]
    assert all(x["kind"] in editjson.SFX_KINDS and 0 <= x["at"] <= end for x in s)


def test_a_new_cut_of_the_film_keeps_the_rest_of_the_edit(tmp_path, monkeypatch):
    def fake(film, style, size, times, out, work, project=None):
        ffmpeg.run(["-f", "lavfi", "-i", f"color=red:s=108x192:r=30:d={times[-1][0] + times[-1][1]:.3f}", out])
        return out
    monkeypatch.setattr(F, "render_film", fake)
    (tmp_path / "film.json").write_text(json.dumps({"scenes": SCENES[:3]}))
    args = ["motion", str(tmp_path / "p"), "--scenes", str(tmp_path / "film.json")]
    cli.main(args)
    p = editjson.load(tmp_path / "p" / "edit.json")
    mine = len(p["sfx"])
    p["sfx"].append({"at": 0.5, "kind": "pop"})
    p["notes"].append("keep me")
    editjson.save(tmp_path / "p" / "edit.json", p)
    cli.main(args)
    q = editjson.load(tmp_path / "p" / "edit.json")
    assert len(q["sfx"]) == mine + 1 and "keep me" in q["notes"] and editjson.validate(q) == []


def test_chart_labels_that_cannot_stand_side_by_side_are_refused():
    ok = {"type": "chart", "values": list(range(1, 9)), "labels": [str(y) for y in range(2019, 2027)]}
    assert F.validate({"scenes": [ok]}) == []
    errs = F.validate({"scenes": [{**ok, "labels": ["Neighbourhood"] * 8}]})
    assert any("side by side" in e for e in errs)


def test_a_number_keeps_its_own_decimals():
    assert [F.decimals({"value": v}) for v in (4.7, 5, 5.0, 1250000, 99.25)] == [1, 0, 0, 0, 2]
    assert F.decimals({"value": 4.7, "decimals": 0}) == 0
    assert "4.7" in F._content({"type": "number", "value": 4.7, "suffix": "/5"}, {})


def test_a_count_down_leaves_room_for_the_longer_number():
    page = F._content({"type": "number", "value": 5, "from": 10000, "prefix": "$"}, {})
    assert 'class="cnt down"' in page and "10,000" in page
    assert "down" not in F._content({"type": "number", "value": 10000, "from": 5}, {})


def test_loose_fields_are_accepted_or_named_never_a_crash():
    one = {"type": "title", "text": "Good coffee", "hi": "coffee"}
    assert F.validate({"scenes": [one]}) == [] and 'class="w hi"><b>coffee' in _page({"look": "bold", "scenes": [one]})
    line = {"type": "chart", "kind": "line", "values": [1, 2, 3], "labels": ["a", "b", "c"], "highlight": None}
    assert F.validate({"scenes": [line]}) == [] and "path" in _page({"scenes": [line]})
    for bad in ({**one, "hi": 3}, {"type": "list", "title": 2025, "items": ["a"]}, {"type": "number", "value": 1, "decimals": 2.0}):
        assert F.validate({"scenes": [bad]}), bad


def test_labels_of_a_line_never_sit_on_each_other():
    s = {"kind": "line", "labels": ["a", "b", "c", "d"], "unit": " SAR", "highlight": 2}
    assert F._chart({**s, "values": [4000, 7000, 11500, 12100]}).count('class="tag"') == 2
    assert F._chart({**s, "values": [4000, 7000, 11500, 5000]}).count('class="tag"') == 3


def test_a_beat_never_squeezes_the_next_scene():
    film = {"scenes": [{"type": "title", "text": "x", "dur": d} for d in (2, 1.2, 2)]}
    assert all(d >= 1.19 for _, d in F.timing(film, [2.4]))


def _clip(path, dur=3, size="320x240", color="red"):
    ffmpeg.run(["-f", "lavfi", "-i", f"color={color}:s={size}:r=25:d={dur}", "-pix_fmt", "yuv420p", path])
    return str(path)


def test_footage_fills_the_frame_and_words_stand_on_their_own_colour(tmp_path):
    clip = _clip(tmp_path / "a.mp4", 6)
    film = {"scenes": [{"type": "title", "text": "Fresh bread", "bg": clip}, {"type": "list", "items": ["One"], "bg": clip},
                       {"type": "compare", "a": {"label": "Before", "text": "x", "src": clip}, "b": {"label": "After", "text": "y"}},
                       {"type": "image", "src": clip}, {"type": "shot", "bg": clip}]}
    assert F.validate(film) == []
    F._page(film, DEFAULT, (1080, 1920), F.timing(film), tmp_path / "p", None)
    page = (tmp_path / "p" / "index.html").read_text()
    assert page.count("<video ") == 5 and page.count('class="card"') == 1
    assert len(set(re.findall(r'data-track-index="(\d+)"', page))) == 5  # they overlap while one scene takes over
    assert re.search(r'style="[^"]+" class="half hb"', page) and re.search(r'style="[^"]+" class="half ha over"', page)
    for f in (tmp_path / "p").glob("clip-*.mp4"):
        info = ffmpeg.probe(f)
        assert abs(info["fps"] - 30) < .01 and info["space"] == "bt709"


def test_a_short_clip_runs_again_and_a_late_start_moves_back(tmp_path):
    clip = _clip(tmp_path / "a.mp4", 3)
    for k, (start, dur) in enumerate(((2.5, 2), (0, 5), (2.9, 9))):
        film = {"scenes": [{"type": "shot", "bg": clip, "in": start, "dur": dur}]}
        F._page(film, DEFAULT, (540, 960), F.timing(film), tmp_path / str(k), None)
        assert ffmpeg.probe(next((tmp_path / str(k)).glob("clip-*")))["duration"] >= dur, (start, dur)
    tiny = {"scenes": [{"type": "shot", "bg": _clip(tmp_path / "b.mp4", 1), "dur": 2}]}
    with pytest.raises(F.FilmError, match="longer clip"):
        F._page(tiny, DEFAULT, (540, 960), F.timing(tiny), tmp_path / "t", None)


def test_odd_clips_keep_their_shape(tmp_path):
    """Non-square pixels are squared; an odd-sized BT.601 or HDR clip and one with no stored length are read."""
    wide = tmp_path / "w.mp4"  # stored 720x576, shown 1024x576: a white field on black, 288 px wide and high as shown
    ffmpeg.run(["-f", "lavfi", "-i", "color=black:s=720x576:r=25:d=2,drawbox=x=259:y=144:w=202:h=288:color=white:t=fill,setsar=64/45", wide])
    out = F._clip(wide, {}, 1.5, (1024, 576), tmp_path, "x")
    px = np.frombuffer(ffmpeg.run_bytes(["-i", tmp_path / out, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]), np.uint8).reshape(576, 1024)
    assert abs((px[288] > 128).sum() - (px[:, 512] > 128).sum()) <= 6
    for k, tags in enumerate((["-colorspace", "smpte170m"], ["-colorspace", "bt2020nc", "-color_trc", "arib-std-b67", "-color_primaries", "bt2020"])):
        odd = tmp_path / f"o{k}.mkv"
        ffmpeg.run(["-f", "lavfi", "-i", "testsrc=s=641x363:r=25:d=2", "-c:v", "libx264", "-pix_fmt", "yuv444p", *tags, odd])
        assert (tmp_path / F._clip(odd, {}, 1.5, (540, 960), tmp_path, "x")).is_file()
    live = tmp_path / "live.webm"
    ffmpeg.run(["-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=3", "-c:v", "libvpx", "-live", "1", live])
    assert abs(F._length(live) - 3) < .2


def test_a_scene_shortens_to_a_clip_it_can_still_be_read_over(tmp_path):
    clip = _clip(tmp_path / "a.mp4", 3.6)
    film = F.fit_clips({"scenes": [{"type": "title", "text": "Fresh bread every day", "bg": clip},
                                   {"type": "title", "text": "x", "bg": clip, "dur": 3},
                                   {"type": "words", "text": "one two three four five six seven eight nine ten eleven", "bg": clip}]})
    assert film["scenes"][0]["dur"] < 2.5 and film["scenes"][1]["dur"] == 3 and "dur" not in film["scenes"][2]


def test_what_an_earlier_version_used_leaves_the_page(tmp_path):
    film = {"scenes": [{"type": "shot", "bg": _clip(tmp_path / "a.mp4"), "dur": 2}]}
    F._page(film, DEFAULT, (540, 960), F.timing(film), tmp_path / "p", None)
    film["scenes"][0]["in"] = 0.5
    F._page(film, DEFAULT, (540, 960), F.timing(film), tmp_path / "p", None)
    assert len(list((tmp_path / "p").glob("clip-*"))) == 1


def test_wrong_footage_is_named(tmp_path):
    (tmp_path / "a.heic").write_bytes(b"x")
    for s in ({"bg": str(tmp_path / "none.mp4")}, {"bg": str(tmp_path / "a.heic")}, {"bg": 3}, {}):
        assert F.validate({"scenes": [{"type": "shot", **s}]}), s
    ok = _clip(tmp_path / "a.mp4")
    for s in ({"in": -1}, {"focus": [2, 0]}, {"focus": .5}, {"pos": "left"}):
        assert F.validate({"scenes": [{"type": "shot", "bg": ok, **s}]}), s


@pytest.mark.slow
def test_a_film_renders_in_its_own_colours_and_never_stands_still(tmp_path):
    from editor import analyze, color
    from editor.style import load_style
    film = {"look": "clean", "scenes": [{**SCENES[0], "dur": 2.0}, {**SCENES[1], "dur": 2.0}]}
    out = F.render_film(film, load_style("default"), (540, 960), F.timing(film), tmp_path / "f.mp4", tmp_path)
    assert abs(ffmpeg.probe(out)["duration"] - 4) < 0.1
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "3.5", "-i", str(out), "-frames:v", "1", "-vf",
                          f"{color.RGB_IN},format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    px = np.median(np.frombuffer(raw, np.uint8).reshape(960, 540, 3)[600:640, 200:300].reshape(-1, 3), axis=0)
    assert np.abs(px - np.array(F._rgb(F.LOOKS["clean"]["grounds"][1][0]))).max() <= 2
    assert not analyze.frozen_ranges(out, 0.001, 0.5, 4.0)


@pytest.mark.slow
def test_footage_keeps_its_colour_and_its_timing(tmp_path):
    """A clip that changes colour every half second: the film shows each at its moment, within 2 levels of 255."""
    from editor import color
    parts = ["#C8553D", "#3D6B8C", "#8A9A5B", "#D9B08C", "#704C5E", "#4A4A48"]
    ffmpeg.run([*sum((["-f", "lavfi", "-i", f"color={c}:s=320x568:r=30:d=0.5"] for c in parts), []), "-filter_complex",
                "".join(f"[{i}:v]" for i in range(6)) + f"concat=n=6,{color.RGB_TO_FILE}", "-crf", "6", *color.TAGS, tmp_path / "c.mp4"])
    film = {"scenes": [{"type": "shot", "bg": str(tmp_path / "c.mp4"), "dur": 2.4}]}
    out = F.render_film(film, DEFAULT, (320, 568), F.timing(film), tmp_path / "f.mp4", tmp_path)
    raw = ffmpeg.run_bytes(["-i", out, "-vf", f"{color.RGB_IN},format=rgb24", "-f", "rawvideo", "-"])
    px = np.frombuffer(raw, np.uint8).reshape(-1, 568, 320, 3)[:, 100:200, 100:200].reshape(-1, 10000, 3).mean(1)
    for k in range(4):
        for frame in (k * 15 + 1, k * 15 + 13):
            assert np.abs(px[frame] - np.array(F._rgb(parts[k]))).max() <= 2, (k, frame, px[frame])


@pytest.mark.slow
def test_a_preview_of_text_that_cannot_fit_says_so(tmp_path):
    film = {"scenes": [{"type": "title", "text": "Donaudampfschifffahrtsgesellschaftskapitaenswitwenrente" * 2}]}
    with pytest.raises(RuntimeError, match="cannot be laid out"):
        F.stills(film, DEFAULT, (1080, 1920), F.timing(film), tmp_path)
