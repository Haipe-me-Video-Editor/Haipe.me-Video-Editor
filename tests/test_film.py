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
def test_a_preview_of_text_that_cannot_fit_says_so(tmp_path):
    film = {"scenes": [{"type": "title", "text": "Donaudampfschifffahrtsgesellschaftskapitaenswitwenrente" * 2}]}
    with pytest.raises(RuntimeError, match="cannot be laid out"):
        F.stills(film, DEFAULT, (1080, 1920), F.timing(film), tmp_path)
