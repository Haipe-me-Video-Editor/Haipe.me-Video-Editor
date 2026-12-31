"""Ready-made films from a handful of details (editor/graphics/recipes.py)."""
import json

import pytest

from editor import cli, ffmpeg
from editor.graphics import film as F
from editor.graphics import recipes as R

FULL = {
    "offer": {"offer": "Weekend breakfast", "business": "Corner Cafe", "price": 9, "old_price": 12, "currency": "$",
              "includes": ["Eggs", "Coffee", "Juice"], "until": "Sunday", "action": "Book a table", "contact": "example.org"},
    "hours": {"hours": ["Sun to Thu: 8:00 to 22:00", "Friday: 14:00 to 23:00"], "business": "Corner Cafe", "note": "Closed on holidays"},
    "review": {"quote": "Best coffee in town", "by": "A regular", "rating": 4.8, "reviews": 1200, "more": ["So friendly"]},
    "event": {"event": "Open day", "date": "Saturday 14 March", "time": "17:00", "place": "Main hall", "highlights": ["Music", "Food"]},
    "property": {"title": "Sunny flat", "price": 250000, "currency": "USD", "area": 120, "bedrooms": 1, "bathrooms": 2,
                 "features": ["Sea view", "Parking"], "place": "Riverside"},
    "launch": {"product": "Cold brew", "what": "Slow made overnight", "points": ["Less bitter"], "price": 4.5, "currency": "$", "from": "Monday"},
    "tips": {"title": "Better coffee", "tips": ["Grind fresh", "Weigh it", "Pour slowly", "Warm the cup", "Drink it hot"]},
    "hiring": {"role": "Barista", "place": "Old town", "offers": ["Training"], "needs": ["A smile"], "until": "1 May", "contact": "example.org"},
}


def test_every_recipe_makes_a_film_that_passes_from_little_or_much():
    assert set(FULL) == set(R.RECIPES)
    for name, d in FULL.items():
        for details in (d, {k: d[k] for k in (*R.RECIPES[name][2], *(["price"] if name == "offer" else []))}):
            film = R.build(name, details)
            assert F.validate(film) == [], (name, F.validate(film))
            assert film["look"] in F.LOOKS


def test_a_recipe_says_nothing_it_was_not_told():
    for name, d in FULL.items():
        labels = " ".join(en for en, _ in R.WORDS.values())
        known = {'m²', "$12.00"} | set((" ".join(F._strings(d)) + " " + labels + " ".join(str(v) for v in d.values()) + " $12 250,000 1,200 120 /5 % 2").split())
        said = " ".join(F._strings(R.build(name, d)["scenes"])).split()
        assert [w for w in said if w not in known] == [], name


def test_missing_and_mistyped_details_are_named():
    for name, d, word in (("offer", {}, "offer"), ("offer", {"offer": "x"}, "percent"), ("event", {"event": "x"}, "date"),
                          ("offer", {"offer": "x", "percent": "20%"}, "percent"), ("tips", {"title": "x", "tips": "one"}, "tips"),
                          ("offer", {"offer": "x", "price": 9, "old_price": 5}, "old_price"), ("hours", {"hours": ["x"], "hour": 1}, "'hour'"),
                          ("party", {}, "recipe")):
        assert word in " ".join(R.check(name, d)), (name, d)


def test_arabic_details_get_arabic_labels():
    film = R.build("offer", {"offer": "فطور نهاية الأسبوع", "percent": 25, "includes": ["قهوة"], "until": "الأحد", "contact": "example.org"})
    said = " ".join(F._strings(film["scenes"]))
    assert "خصم" in said and "حتى الأحد" in said and "off" not in said


def test_long_lists_are_split_and_never_leave_one_line_alone():
    for n in range(2, 13):
        sizes = [len(p["items"]) for p in R._pages("x", [str(k) for k in range(n)])]
        assert sum(sizes) == n and max(sizes) <= 4 and min(sizes) >= 2, (n, sizes)


def test_numbering_goes_on_over_the_pages_and_prices_have_their_cents():
    pages = R._pages("x", list("abcdefghi"))
    assert [p.get("start", 1) for p in pages] == [1, 5, 8]
    s = R.build("offer", {"offer": "x", "price": 9.5, "old_price": 12, "currency": "$"})["scenes"][1]
    assert s["decimals"] == 2 and s["label"] == "instead of $12"
    assert R.build("offer", {"offer": "x", "price": 9})["scenes"][1]["decimals"] == 0


def test_no_detail_is_dropped_in_silence():
    end = R.build("review", {"quote": "x", "by": "y", "business": "Corner Cafe", "action": "Visit", "contact": "example.org"})["scenes"][-1]
    assert "Corner Cafe" in end["sub"] and "example.org" in end["sub"]
    assert R.check("review", {"quote": "x", "by": "y", "reviews": 9}) and R.check("tips", {"title": "x", "tips": ["y"], "logo": "l.png"})


def test_a_name_in_the_other_script_does_not_switch_the_labels():
    s = R.build("offer", {"offer": "Weekend breakfast", "business": "مقهى الزاوية", "percent": 20})["scenes"]
    assert s[1]["label"] == "off"


def test_every_clip_is_shown_once_and_in_order():
    for n in range(0, 12):
        clips = [f"{k}.mp4" for k in range(n)]
        s = R.build("hours", {**FULL["hours"], "clips": clips, "contact": "example.org"})["scenes"]
        assert sorted(x["bg"] for x in s if x.get("bg")) == sorted(clips)
        if n > 4:
            assert s[-1]["type"] == "end"
    s = R.build("hours", {**FULL["hours"], "clips": [{"src": "a.mp4", "in": 3}]})["scenes"]
    assert s[0]["bg"] == "a.mp4" and s[0]["in"] == 3


def test_the_command_writes_a_film_beside_the_details(tmp_path, capsys):
    ffmpeg.run(["-f", "lavfi", "-i", "color=red:s=64x64:r=30:d=1", tmp_path / "a.mp4"])
    (tmp_path / "d.json").write_text(json.dumps({**FULL["offer"], "clips": ["a.mp4"]}))
    cli.main(["recipe", "offer", str(tmp_path / "d.json")])
    assert json.loads((tmp_path / "film.json").read_text())["scenes"][0]["bg"] == "a.mp4"
    (tmp_path / "d.json").write_text(json.dumps({**FULL["offer"], "clips": ["gone.mp4"]}))
    with pytest.raises(SystemExit, match="gone.mp4"):
        cli.main(["recipe", "offer", str(tmp_path / "d.json")])
    cli.main(["recipe"])
    assert "hiring" in capsys.readouterr().out
