"""Motion films: a video with no speaker, made of full-frame scenes that flow into each other.

A film is one composition, not cards laid on a colour: every scene fills the frame, its background keeps moving, the
next scene pushes, opens or wipes over the last one, and one accent shape travels through all of them (the line under
a title becomes the baseline of a chart, then the edge of a list). `film.json`:

    {"look": "clean", "scenes": [
      {"type": "title",   "text": "...", "kicker": "...", "sub": "..."},
      {"type": "words",   "text": "a sentence that lands word by word", "hi": ["word"]},
      {"type": "number",  "value": 92, "suffix": "°C", "label": "...", "from": 0, "decimals": 0},
      {"type": "list",    "title": "...", "items": ["...", "..."]},
      {"type": "chart",   "title": "...", "values": [..], "labels": [..], "kind": "bar|line", "unit": "%", "highlight": 2},
      {"type": "quote",   "text": "...", "by": "..."},
      {"type": "compare", "a": {"label": "Before", "text": "..."}, "b": {"label": "After", "text": "..."}},
      {"type": "image",   "src": "raw/screen.png", "text": "..."},
      {"type": "shot",    "bg": "raw/kitchen.mp4", "text": "..."},
      {"type": "end",     "text": "...", "sub": "...", "logo": "raw/logo.png"}]}

Real footage: any scene but `compare` takes `bg`, a clip or photo that fills the frame behind it; `compare` takes a
`src` in a and b; `image` takes a clip as well as a picture. `in` is the second a clip starts at and `focus` [x, y]
(0-1) the point kept when it is cropped. The footage is never tinted or darkened: the words stand on solid bars and
cards in the look's own colours, so they read on any picture and the picture keeps its colour.

Every scene may set `dur` (default: long enough to read), `transition` (how it arrives) and `ground` (which of the
look's colour sets it stands on). Arabic scenes run right to left by themselves; Arabic words are never split.
"""
import hashlib
import html
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

from .. import color, ffmpeg, fonts, safezone
from ..broll import IMAGE_EXTS, MEDIA_EXTS
from ..captions import is_arabic
from ..config import GSAP_JS, ROOT_DIR, ffprobe_bin
from .spring import SPRING_TAG

TYPES = ("title", "words", "number", "list", "chart", "quote", "compare", "image", "shot", "end")
TRANSITIONS = ("push", "slide", "iris", "wipe", "zoom", "cut")
TR = 0.7           # seconds a transition takes
ZOOM = 0.05        # the slow push on every scene (film.js)
SHORTEST = 1.5     # seconds of footage a scene needs at least
DISSOLVE = 0.4     # a clip that runs again melts into its start
SNAP = 0.45        # a scene change moves at most this far to land on a beat
MIN_CONTRAST = 4.5  # words on their ground (WCAG AA)

# ground, ink, accent; scenes take the grounds in turn, so each change of scene is a change of colour
LOOKS = {
    "clean": {"grounds": [("#F3F1EA", "#15171C", "#2F5BFF"), ("#2F5BFF", "#FFFFFF", "#FFD84D"),
                          ("#15171C", "#F3F1EA", "#FF6B4A")],
              "fonts": ("Montserrat", "Tajawal ExtraBold", "Montserrat Medium", "Tajawal Medium"),
              "transitions": ("push", "iris", "slide"), "deco": "discs", "spring": "gentle", "radius": 6,
              "sfx": ("whoosh", "tick", "thump")},
    "bold": {"grounds": [("#FF4B1F", "#1A0A04", "#FFF1DC"), ("#1A0A04", "#FFF1DC", "#FF4B1F"),
                         ("#FFB703", "#1A0A04", "#FF4B1F")],
             "fonts": ("Anton", "Cairo Black Narrow", "Montserrat SemiBold", "Tajawal"), "upper": True,
             "transitions": ("wipe", "push", "slide"), "deco": "type", "spring": "snappy", "radius": 0,
             "sfx": ("whoosh", "tick", "hit")},
    "elegant": {"grounds": [("#1E2B25", "#F1E9DA", "#D0A968"), ("#F1E9DA", "#1E2B25", "#9A5B36"),
                            ("#5A2A27", "#F1E9DA", "#E3B98A")],
                "fonts": ("Instrument Serif", "Amiri", "Sora Light", "Tajawal Medium"),
                "transitions": ("zoom", "push", "iris"), "deco": "arcs", "spring": "gentle", "radius": 0,
                "sfx": ("swell", "shimmer", "triad")},
    "playful": {"grounds": [("#FFD23F", "#2B1B4D", "#FF4F87"), ("#FF8FB3", "#2B1B4D", "#FFF6E5"),
                            ("#66DCC6", "#2B1B4D", "#FF4F87"), ("#2B1B4D", "#FFF6E5", "#FFD23F")],
                "fonts": ("Lalezar", "Lalezar", "Montserrat SemiBold", "Almarai"),
                "transitions": ("iris", "wipe", "slide"), "deco": "shapes", "spring": "bouncy", "radius": 40,
                "sfx": ("whoosh", "plip", "tada")},
    "finance": {"grounds": [("#0B1726", "#E9F1F7", "#35D0A5"), ("#E9F1F7", "#0B1726", "#0A7D5F"),
                            ("#123047", "#E9F1F7", "#FFC857")],
                "fonts": ("Sora", "IBM Plex Sans Arabic", "Sora Light", "Tajawal Medium"),
                "transitions": ("slide", "push", "zoom"), "deco": "grid", "spring": "gentle", "radius": 2,
                "sfx": ("whoosh", "tick", "thump")},
}
STILL_HOLD = {"title": 1.4, "number": 1.8, "chart": 2.6, "end": 1.8, "image": 1.6, "shot": 1.6}  # on top of the reading time


# ---- colour -------------------------------------------------------------------------------------------------------
def _rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int((h if len(h) == 6 else "".join(x * 2 for x in h))[i:i + 2], 16) for i in (0, 2, 4))


def mix(a: str, b: str, t: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def contrast(a: str, b: str) -> float:
    def lum(h):
        v = [c / 255 for c in _rgb(h)]
        v = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + .05) / (y + .05)


def on_colour(ground: str, *prefer) -> str:
    """The first of `prefer` that reads on this ground, else black or white, whichever reads better."""
    return next((c for c in prefer if contrast(c, ground) >= MIN_CONTRAST),
                max(("#000000", "#ffffff"), key=lambda c: contrast(c, ground)))


def look_for(film: dict, style: dict) -> dict:
    """The film's look, in the brand's colours and fonts when the style is a brand's (anything but the default)."""
    look = dict(LOOKS[film.get("look", "clean")])
    if style.get("name", "default") == "default":
        return look
    bg, ink, acc = style.get("bg", "#101114"), style.get("ink", "#ffffff"), style.get("accent", "#ff7a1a")
    on_acc = on_colour(acc, ink, bg)
    # the travelling shape has to show on the accent ground too
    look["grounds"] = [(bg, ink, acc), (acc, on_acc, on_acc), (mix(bg, ink, .1), ink, acc)]
    if style.get("font") and style.get("arabic_font"):
        look["fonts"] = (style["font"], style["arabic_font"], style["font"], style["arabic_font"])
        look["upper"] = False
    return look


# ---- the film as data ---------------------------------------------------------------------------------------------
def _strings(x) -> list:
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for k, v in x.items() if k not in ("type", "src", "bg", "logo", "transition", "kind", "pos") for s in _strings(v)]
    return [s for v in x for s in _strings(v)] if isinstance(x, list) else []


def words_in(scene: dict) -> int:
    return len(" ".join(_strings({k: v for k, v in scene.items() if k != "hi"})).split())


def read_time(scene: dict) -> float:
    """How long a scene needs: about three words a second, plus time to look at what it draws."""
    items = len(scene.get("items", ())) * .35
    return round(min(9.0, max(2.4, TR + words_in(scene) / 3.3 + STILL_HOLD.get(scene["type"], .9) + items)), 2)


OPTIONAL_TEXT = ("text", "title", "label", "kicker", "sub", "by", "prefix", "suffix", "unit", "src", "bg", "logo")


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e15


def decimals(s: dict) -> int:
    """Digits after the point: as asked, else as many as the value itself has (4.7 must not read as 5)."""
    if s.get("decimals") is not None:
        return s["decimals"]
    return max(len(f"{s.get(k) or 0:.4f}".rstrip("0").split(".")[1]) for k in ("value", "from"))


def _hi(s: dict) -> list:
    """The marked words of a scene: one string or a list of them."""
    h = s.get("hi") or []
    return [h] if isinstance(h, str) else h


def validate(film, project=None) -> list:
    errs = []
    if not isinstance(film, dict) or not isinstance(film.get("scenes"), list) or not film["scenes"]:
        return ["the film needs 'scenes', a non-empty list"]
    if film.get("look", "clean") not in LOOKS:
        errs.append(f"look must be one of {tuple(LOOKS)}")
    need = {"title": ("text",), "words": ("text",), "quote": ("text",), "end": ("text",), "image": ("src",), "shot": ("bg",)}
    for i, s in enumerate(film["scenes"]):
        w = f"scenes[{i}]"
        if not isinstance(s, dict) or s.get("type") not in TYPES:
            errs.append(f"{w}: type must be one of {TYPES}")
            continue
        t = s["type"]
        errs += [f"{w}: {t} needs '{f}'" for f in need.get(t, ()) if not (isinstance(s.get(f), str) and s[f].strip())]
        if s.get("transition") is not None and s["transition"] not in TRANSITIONS:
            errs.append(f"{w}: transition must be one of {TRANSITIONS}")
        if s.get("pos") is not None and s["pos"] not in ("top", "center", "bottom"):
            errs.append(f"{w}: pos (where the words stand on footage) must be top, center or bottom")
        if s.get("ground") is not None and not (isinstance(s["ground"], int) and s["ground"] >= 0):
            errs.append(f"{w}: ground must be 0, 1, 2 ... (one of the look's colour sets)")
        if t == "number" and not _num(s.get("value")):
            errs.append(f"{w}: number needs a numeric 'value' (put units in prefix / suffix)")
        if t == "number" and not (_num(s.get("from", 0)) and (
                s.get("decimals") is None or type(s["decimals"]) is int and 0 <= s["decimals"] <= 4)):
            errs.append(f"{w}: 'from' must be a number and 'decimals' 0-4")
        errs += [f"{w}: '{f}' must be text" for f in OPTIONAL_TEXT if not isinstance(s.get(f) or "", str)]
        if not (isinstance(_hi(s), list) and all(isinstance(x, str) for x in _hi(s))):
            errs.append(f"{w}: 'hi' is a list of words from the text")
        if t == "list" and not (isinstance(s.get("items"), list) and 1 <= len(s["items"]) <= 6
                                and all(isinstance(x, str) and x.strip() for x in s["items"])):
            errs.append(f"{w}: list needs 1 to 6 'items', each a short line")
        if t == "list" and not (type(s.get("start", 1)) is int and 0 <= s.get("start", 1) < 100):
            errs.append(f"{w}: 'start' is the number of the first item")
        if t == "chart":
            v, lab = s.get("values"), s.get("labels")
            if not (isinstance(v, list) and 2 <= len(v) <= 8 and all(_num(x) for x in v)):
                errs.append(f"{w}: chart needs 2 to 8 numeric 'values'")
            elif s.get("kind", "bar") == "bar" and (min(v) < 0 or max(v) <= 0):
                errs.append(f"{w}: bars start at zero, so they need positive values (use kind 'line')")
            if not (isinstance(lab, list) and isinstance(v, list) and len(lab) == len(v)
                    and all(isinstance(x, str) for x in lab)):
                errs.append(f"{w}: chart needs one label per value")
            elif label_size(lab) < 22:
                errs.append(f"{w}: the labels do not fit side by side; shorten them or show fewer values")
            if s.get("kind", "bar") not in ("bar", "line"):
                errs.append(f"{w}: chart kind must be 'bar' or 'line'")
            if s.get("highlight") is not None and not (isinstance(s["highlight"], int) and isinstance(v, list)
                                                       and 0 <= s["highlight"] < len(v)):
                errs.append(f"{w}: highlight is the index of a value")
        if t == "compare" and not all(isinstance(s.get(k), dict) and all(
                isinstance(s[k].get(f), str) and s[k][f].strip() for f in ("label", "text")) for k in "ab"):
            errs.append(f"{w}: compare needs a and b, each {{'label', 'text'}}")
        if t == "compare" and s.get("bg"):
            errs.append(f"{w}: compare takes its pictures as 'src' in a and in b, not 'bg'")
        errs += [f"{w}: {e}" for m in _media(s) for e in _media_errors(m[1], project)]
        if isinstance(s.get("logo"), str) and not _file(s["logo"], project).is_file():
            errs.append(f"{w}: no file {s['logo']}")
        if s.get("dur") is not None and not (_num(s["dur"]) and 1.2 <= s["dur"] <= 20):
            errs.append(f"{w}: dur must be 1.2 to 20 seconds")
        elif s.get("dur") and words_in(s) / (s["dur"] - .4) > 5:
            errs.append(f"{w}: {words_in(s)} words cannot be read in {s['dur']} s; cut words or give it more time")
    return errs


def _media(s: dict) -> list:
    """The pictures and clips a scene shows: (slot, {src, in, focus}); slot is bg, pic, a or b."""
    own = {k: s.get(k) for k in ("in", "focus")}
    if s.get("type") == "compare":
        return [(k, s[k]) for k in "ab" if isinstance(s.get(k), dict) and s[k].get("src")]
    return ([("bg", {"src": s["bg"], **own})] if s.get("bg") else []) + (
        [("pic", {"src": s["src"], **({} if s.get("bg") else own)})] if s.get("type") == "image" and s.get("src") else [])


def _media_errors(m: dict, project) -> list:
    if not isinstance(m["src"], str):
        return ["a picture or clip is given as a file name"]
    f, errs = _file(m["src"], project), []
    if f.suffix.lower() not in MEDIA_EXTS:
        errs.append(f"{m['src']} is not a picture or clip this can show ({', '.join(sorted(MEDIA_EXTS))})")
    elif not f.is_file():
        errs.append(f"no file {m['src']}")
    if m.get("in") is not None and not (_num(m["in"]) and m["in"] >= 0):
        errs.append("'in' is the second the clip starts at")
    p = m.get("focus")
    if p is not None and not (isinstance(p, list) and len(p) == 2 and all(_num(x) and 0 <= x <= 1 for x in p)):
        errs.append("'focus' is [x, y], each 0 to 1")
    return errs


def label_size(labels: list) -> float:
    """The largest type (px at 1080) at which a chart's labels stand side by side; they may break between words."""
    n = len(labels)
    word = max((len(w) for x in labels for w in x.split()), default=1)
    return 780 * (1 - .04 * (n - 1)) / n / (word * .64)


def _file(p: str, project) -> Path:
    p = Path(p)
    return p if p.is_absolute() else next((b / p for b in (Path(project) if project else ROOT_DIR, ROOT_DIR)
                                           if (b / p).exists()), Path(project or ".") / p)


def _length(src: Path) -> float:
    """Seconds of picture in a clip. A browser's recording often states none: then its last frame tells."""
    d = ffmpeg.probe(src)["duration"]
    if d:
        return d
    p = subprocess.run([ffprobe_bin(), "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                        str(src)], capture_output=True, text=True, check=False)
    return max((float(x.strip(",")) for x in p.stdout.split() if x.strip(",") not in ("", "N/A")), default=0.0)


def fit_clips(film: dict, project=None) -> dict:
    """The film with a scene cut to its clip when the clip is a little shorter than the scene would be; never so short
    that its words cannot be read (there the clip runs again, see `_clip`)."""
    scenes = []
    for s in film["scenes"]:
        clips = [_file(m["src"], project) for _, m in _media(s) if Path(m["src"]).suffix.lower() not in IMAGE_EXTS]
        if clips and not s.get("dur"):
            room = min(_length(c) for c in clips) - TR - SNAP - .1
            if room < read_time(s) and room >= max(1.6, words_in(s) / 4 + .4):
                s = {**s, "dur": round(room, 2)}
        scenes.append(s)
    return {**film, "scenes": scenes}


def timing(film: dict, beats: list = ()) -> list:
    """Start and length of every scene. With beats, each change of scene moves to the nearest one (at most SNAP s, never
    leaving a scene under 1.2 s); the total keeps its length within the same margin."""
    out, t, plan = [], 0.0, 0.0
    durs = [s.get("dur") or read_time(s) for s in film["scenes"]]
    for dur, after in zip(durs, [*durs[1:], 99]):
        plan += dur
        ok = [b for b in beats if abs(b - plan) <= SNAP and b - t >= 1.2 and plan + after - b >= 1.2]
        end = min(ok, key=lambda b: abs(b - plan), default=max(plan, t + 1.2))
        end = round(end * 30) / 30  # on a frame
        out.append((round(t, 4), round(end - t, 4)))
        t = end
    return out


# ---- the page -----------------------------------------------------------------------------------------------------
def _e(s) -> str:
    return html.escape(str(s))


def _split(text: str, hi=()) -> str:
    """Words that rise out of their own line. A whole word at a time, so Arabic letters keep their joins."""
    marks = {re.sub(r"\W", "", h).lower() for x in hi or () for h in str(x).split()}
    return " ".join(f'<span class="w{" hi" if re.sub(chr(92) + "W", "", w).lower() in marks else ""}"><b>{_e(w)}</b></span>'
                    for w in text.split())


def _deco(kind: str, scene: dict, i: int, size: tuple) -> str:
    """The moving background: big, quiet shapes in the ground's own tone. data-go: px/s across, px/s down, deg/s, and
    the scale it grows to."""
    W, H = size
    u, flip = min(W, H) / 1080, i % 2
    def circle(x, y, r, cls, go):
        return (f'<div class="dc {cls}" data-go="{go}" style="left:{x * W - r * u:.0f}px;top:{y * H - r * u:.0f}px;'
                f'width:{2 * r * u:.0f}px;height:{2 * r * u:.0f}px"></div>')
    if kind == "discs":
        return (circle(.95 if flip else .02, .1, 430, "fill rnd", "26,18,0,1.08")
                + circle(.1 if flip else .92, .9, 330, "line rnd", "-34,-14,0,1.15")
                + circle(.2 if flip else .8, .84, 170, "fill2 rnd", "20,-30,0,1"))
    if kind == "arcs":
        rings = "".join(f'<circle cx="500" cy="500" r="{r}" pathLength="100" stroke-dasharray="{a} {100 - a}"/>'
                        for r, a in ((490, 62), (430, 80), (370, 45), (310, 90), (250, 58)))
        r = 900 * u
        return (f'<svg class="dc arcs" data-go="0,0,5,1.05" viewBox="0 0 1000 1000" style="width:{2 * r:.0f}px;height:{2 * r:.0f}px;'
                f'left:{(.95 if flip else .05) * W - r:.0f}px;top:{(.12 if i % 3 else .88) * H - r:.0f}px">{rings}</svg>')
    if kind == "type":  # the scene's own word, huge, running past in rows
        said = _hi(scene) or [scene.get("text") or scene.get("title") or scene.get("label") or ""]
        longest = max(re.findall(r"[^\W\d]+", " ".join(said)) or re.findall(r"\w+", " ".join(_strings(scene))) or ["—"], key=len)
        row = " ".join([_e(longest)] * 9)
        return "".join(f'<div class="dc ghost" data-go="{(-1) ** (k + i) * 70},0,0,1" style="top:{y * 100:.0f}%">{row}</div>'
                       for k, y in enumerate((-.02, .2, .42, .64, .86)))
    if kind == "shapes":
        star = '<path d="M50 2l12 30 32-6-20 26 20 26-32-6-12 30-12-30-32 6 20-26L6 26l32 6z"/>'
        wave = '<path d="M4 50q12-34 23 0t23 0 23 0 23 0" fill="none" stroke="currentColor" stroke-width="13" stroke-linecap="round"/>'
        def svg(p, x, y, r, go, cls="fill2"):
            return (f'<svg class="dc sh {cls}" data-go="{go}" viewBox="0 0 100 100" style="left:{x * W - r * u:.0f}px;'
                    f'top:{y * H - r * u:.0f}px;width:{2 * r * u:.0f}px">{p}</svg>')
        a, b = (.9, .08) if flip else (.1, .92)
        return (circle(a, .06, 300, "fill rnd", "14,22,0,1.1") + svg(star, b, .13, 120, "10,16,24,1")
                + svg(wave, a, .84, 170, "26,-10,-9,1") + circle(b, .93, 250, "fill rnd", "-22,-12,0,1.12"))
    if kind == "grid":
        pts = [(k * 90, 500 + (((k * 37 + i * 23) % 17) - 8) * 16 - k * 11) for k in range(26)]
        line = "M" + "L".join(f"{x} {y}" for x, y in pts)
        return ('<div class="dc grid" data-go="-22,-22,0,1"></div>'
                f'<svg class="dc spark" data-go="-70,0,0,1" viewBox="0 0 2250 1000" preserveAspectRatio="none"><path d="{line}"/></svg>')
    return ""


def _chart(s: dict) -> str:
    v, labels, unit = s["values"], s["labels"], _e(s.get("unit", ""))
    hot = s.get("highlight")
    if hot is None:
        hot = len(v) - 1 if s.get("kind") == "line" else max(range(len(v)), key=lambda k: v[k])
    def val(x):
        return f'<bdi dir="ltr">{x:,}{unit}</bdi>'
    if s.get("kind", "bar") == "bar":
        top = max(v)
        return '<div class="bars">' + "".join(
            f'<div class="col{" hot" if k == hot else ""}"><div class="val">{val(x)}</div>'
            f'<div class="bar" style="height:{max(x / top * 78, .6):.1f}%"></div></div>' for k, x in enumerate(v)) + "</div>"
    lo, hi = min(v), max(v)
    span = (hi - lo) or 1
    rtl = is_arabic(" ".join(_strings(s)))
    n = len(v)
    def pos(k):
        x = (k + .5) / n * 1000
        return (1000 - x if rtl else x), 880 - (v[k] - lo) / span * 640
    path = "M" + "L".join("%.0f %.0f" % pos(k) for k in range(n))
    area = f"{path}L{pos(n - 1)[0]:.0f} 1000L{pos(0)[0]:.0f} 1000Z"
    # an end's label gives way to the highlighted one when the two would touch
    shown = {hot} | {k for k in (0, n - 1) if abs(k - hot) / n > .13 * max(len(f"{v[k]:,}{unit}"), 3) / 5
                     or abs(pos(k)[1] - pos(hot)[1]) > 170}
    tags = "".join(f'<div class="tag" style="left:{pos(k)[0] / 10:.1f}%;top:{pos(k)[1] / 10:.1f}%">'
                   f'<div class="val{" hot" if k == hot else ""}">{val(v[k])}</div></div>' for k in sorted(shown))
    return (f'<div class="lines"><svg viewBox="0 0 1000 1000" preserveAspectRatio="none"><path class="area" d="{area}"/>'
            f'<path class="path" d="{path}"/></svg>{tags}</div>')


SLOT = '<i class="slot"></i>'


def _shown(files: dict, slot: str) -> str:
    """The tag of a picture or clip: files[slot] is {file, focus, start, dur, track} (start and dur for a clip)."""
    m = files[slot]
    if "start" in m:
        return (f'<video id="v{m["track"]}" class="clip" src="{m["file"]}" muted playsinline data-start="{m["start"]}" '
                f'data-duration="{m["dur"]}" data-track-index="{m["track"]}"></video>')
    x, y = m["focus"]
    return f'<img src="{m["file"]}" style="object-position:{x * 100:.0f}% {y * 100:.0f}%">'


def _content(s: dict, files: dict) -> str:
    t, g = s["type"], lambda k: s.get(k) or ""
    def up(cls, text):
        return f'<div class="up {cls}">{_e(text)}</div>' if text else ""
    if t == "title":
        return (up("kick", g("kicker")) + f'<h1 class="d" data-fit="210,60,.36">{_split(s["text"], _hi(s))}</h1>'
                + SLOT + up("sub", g("sub")))
    if t == "shot":
        return (f'<h1 class="d" data-fit="150,52,.3">{_split(s["text"], _hi(s))}</h1>' if g("text") else "") + SLOT
    if t == "words":
        return f'<h1 class="d" data-fit="180,52,.5">{_split(s["text"], _hi(s))}</h1>' + SLOT
    if t == "number":
        # holds the width, so counting digits never move the unit; a longer start decides the size, then flows in line
        ghost, start = (f"{s.get(k) or 0:,.{decimals(s)}f}" for k in ("value", "from"))
        down, ghost = (" down", start) if len(start) > len(ghost) else ("", ghost)
        return (up("kick", g("kicker")) + f'<div class="big d" dir="ltr" data-fit="420,90,.3"><span class="nw">{_e(g("prefix"))}<span class="cnt{down}">'
                f'<span class="num"></span><span class="hold">{ghost}</span></span><small>{_e(g("suffix"))}</small></span></div>' + SLOT
                + (f'<div class="lab2" data-fit="84,40,.16">{_split(g("label"))}</div>' if g("label") else ""))
    if t == "list":
        rows = "".join(f'<div class="row"><em class="d">{k}</em><span>{_e(x)}</span></div>' for k, x in enumerate(s["items"], s.get("start", 1)))
        head = f'<h2 class="d" data-fit="120,48,.17">{_split(s["title"])}</h2>' if g("title") else ""
        return head + f'<div class="rows">{SLOT}<div class="in" data-fit="80,34,{.5 if head else .7},46">{rows}</div></div>'
    if t == "chart":
        head = f'<h2 class="d" data-fit="104,44,.15">{_split(s["title"])}</h2>' if g("title") else ""
        labels = "".join(f'<span>{_e(x)}</span>' for x in s["labels"])
        small = min(38, label_size(s["labels"]))
        return head + f'<div class="plot">{_chart(s)}{SLOT}<div class="axis up" style="font-size:calc({small:.0f}*var(--u))">{labels}</div></div>'
    if t == "quote":
        return SLOT + f'<h1 class="d q" data-fit="128,46,.48">{_split(s["text"], _hi(s))}</h1>' + up("sub", g("by"))
    if t == "compare":
        return "".join(f'<div class="half h{k}{" over" if k in files else ""}">'
                       + (f'<div class="foot">{_shown(files, k)}</div>' if k in files else "") + f'<div class="lab">{_e(s[k]["label"])}</div>'
                       f'<div class="txt d" data-fit="150,44,.2">{_e(s[k]["text"])}</div></div>' for k in "ab") + SLOT
    if t == "image":
        return (f'<div class="pic">{_shown(files, "pic")}</div>' + SLOT
                + (f'<h2 class="d" data-fit="96,42,.17">{_split(s["text"], _hi(s))}</h2>' if g("text") else ""))
    logo = f'<img class="logo" src="{files[s["logo"]]}">' if g("logo") else ""
    return logo + f'<h1 class="d" data-fit="190,56,.34">{_split(s["text"], _hi(s))}</h1>' + SLOT + up("sub", g("sub"))


CSS = """
*{box-sizing:border-box}body{margin:0;background:#000}
#root{position:relative;width:100%;height:100%;overflow:hidden;font-family:Fb,Fba,sans-serif}
.stage,.sc,.pn,.cam{position:absolute;inset:0}
.sc{overflow:hidden;background:var(--g);color:var(--i);will-change:transform}
.pn{visibility:hidden;z-index:2}
#thread{position:absolute;left:0;top:0;z-index:3}
.safe{position:absolute;display:flex;flex-direction:column;justify-content:center;align-items:stretch}
.d{font-family:Fd,Fda,sans-serif;font-weight:400;margin:0;line-height:VLINE;text-wrap:balance;letter-spacing:VTRACK}
[dir=rtl] .d{line-height:1.28;letter-spacing:0}
.upper .d{text-transform:uppercase}
.w{display:inline-block;overflow:hidden;vertical-align:bottom;white-space:nowrap;padding:.08em .05em .14em;margin:-.08em -.05em -.14em}
[dir=rtl] .w{padding:.2em .1em .32em;margin:-.2em -.1em -.32em}
.w b{display:inline-block;font-weight:inherit}.w.hi b{color:var(--a)}
.block .w.hi b{background:var(--i);color:var(--g);padding:0 .12em}[dir=rtl].block .w.hi b{line-height:1.12}
.slot{display:block;flex:none;visibility:hidden}
.kick{font-size:calc(50*var(--u));margin-bottom:calc(30*var(--u));opacity:.99}
.sub{font-size:calc(58*var(--u));line-height:1.35;text-wrap:balance}
.title .slot,.words .slot,.shot .slot,.end .slot{width:calc(230*var(--u));height:calc(18*var(--u));margin:calc(48*var(--u)) 0}
.number .slot{width:100%;height:calc(14*var(--u));margin:calc(30*var(--u)) 0 calc(44*var(--u))}
.big{white-space:nowrap}.nw{display:inline-block}.big small{font-size:.42em;margin-inline-start:.08em}
[dir=rtl] .big{text-align:right;line-height:1}
.cnt{position:relative;display:inline-block;font-variant-numeric:tabular-nums}.hold{visibility:hidden}.num{position:absolute;right:0;top:0}
.cnt.flow .hold{display:none}.cnt.flow .num{position:static}
.lab2{line-height:1.25;text-wrap:balance}
.list h2,.chart h2{margin-bottom:calc(64*var(--u))}
.rows{position:relative;padding-inline-start:calc(56*var(--u))}
.rows .slot{position:absolute;inset-inline-start:0;top:0;bottom:0;width:calc(14*var(--u));height:auto}
.row{display:flex;align-items:baseline;gap:.5em;padding:.34em 0;line-height:1.2}.row em{font-style:normal;color:var(--n);min-width:.75em}
.plot{height:calc(var(--ph)*1px);display:flex;flex-direction:column}
.bars{flex:1;display:flex;gap:4%;align-items:flex-end;min-height:0}
.col{flex:1;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center}
.bar{width:100%;background:var(--m);transform-origin:bottom}.hot .bar{background:var(--a)}
.val{font:400 calc(46*var(--u))/1.3 Fd,Fda;padding-bottom:calc(10*var(--u));white-space:nowrap}
.chart .slot{width:100%;height:calc(10*var(--u))}
.axis{display:flex;gap:4%;padding-top:calc(18*var(--u));font-size:calc(38*var(--u))}.axis span{flex:1;min-width:0;text-align:center;overflow-wrap:break-word}
.lines~.axis{gap:0}.lines{flex:1;position:relative;min-height:0}.lines svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.path{fill:none;stroke:var(--a);stroke-width:calc(14*var(--u));stroke-linejoin:round;stroke-linecap:round;vector-effect:non-scaling-stroke}
.area{fill:var(--a);opacity:.18}.tag{position:absolute;transform:translate(-50%,-125%)}.tag .hot{font-size:calc(70*var(--u))}
.quote .slot{width:calc(96*var(--u));height:calc(96*var(--u));margin-bottom:calc(52*var(--u))}.quote .sub{margin-top:calc(44*var(--u))}
.half{position:absolute;display:flex;flex-direction:column;justify-content:center}
.ha{background:var(--h)}.hb{background:var(--b);color:var(--o)}
.lab{font-size:calc(54*var(--u));margin-bottom:calc(18*var(--u))}
.pic{overflow:hidden;border-radius:calc(var(--r)*1px);height:calc(var(--ph)*1px)}.pic img{width:100%;height:100%;object-fit:cover;display:block}
.image .slot{width:calc(230*var(--u));height:calc(14*var(--u));margin:calc(44*var(--u)) 0 calc(30*var(--u))}
.logo{height:calc(240*var(--u));align-self:flex-start;object-fit:contain;margin-bottom:calc(50*var(--u))}
.foot{position:absolute;inset:0;overflow:hidden}.foot img,.foot video,.pic video{width:100%;height:100%;object-fit:cover;display:block}
.sc.over .safe{justify-content:flex-end}.sc.over.top .safe{justify-content:flex-start}.sc.over.center .safe{justify-content:center}
.sc.over .bare .w{background:var(--g);padding:.1em .17em .16em;margin:0 -.145em -1px}.sc.over .bare h1{padding-inline:.145em}
[dir=rtl].over .bare .w{padding:.14em .2em .4em;margin:0 -.16em -1px}[dir=rtl].over .bare h1{line-height:1.16;padding-inline:.16em}
.over .bare .up{align-self:flex-start;background:var(--g);padding:.3em .55em;margin:0;max-width:100%}
.over .bare .slot{margin:0!important}.over .bare .logo{background:var(--g);padding:calc(30*var(--u));margin-bottom:0}
.card{background:var(--g);padding:calc(64*var(--u)) calc(56*var(--u));display:flex;flex-direction:column}.wide .card{width:54%;align-self:flex-start}
.half.over{justify-content:flex-end!important}.half.over .lab,.half.over .txt{position:relative;align-self:flex-start;max-width:100%;background:inherit;margin:0}
.half.over .lab{padding:.35em .6em .15em}.half.over .txt{padding:.12em .24em .22em}
.dc{position:absolute}.rnd{border-radius:50%}.fill{background:var(--t)}.fill2{background:var(--m);color:var(--m)}
.sh{background:none!important;fill:var(--m)}.line{border:calc(3*var(--u)) solid var(--m)}
.arcs{fill:none;stroke:var(--m);stroke-width:2}
.ghost{left:-60%;white-space:nowrap;font:400 calc(var(--gh)*1px)/1 Fd,Fda;color:var(--t);text-transform:uppercase}
.grid{inset:-20%;background-image:linear-gradient(var(--t) 2px,transparent 2px),linear-gradient(90deg,var(--t) 2px,transparent 2px);background-size:calc(120*var(--u)) calc(120*var(--u))}
.spark{left:-30%;width:260%;top:52%;height:46%;fill:none;stroke:var(--m);stroke-width:5}
"""


def _area(size: tuple) -> tuple:
    """Where words may sit: x0, y0, x1, y1 in px. The apps' own buttons cover the edges of a 9:16 video only."""
    W, H = size
    x0, y0, x1, y1 = (.07, safezone.Y0, safezone.X1, safezone.Y1) if W / H < .6 else (.07, .08, .93, .92)
    def at(v, full):  # still inside once the slow zoom has reached its end
        return round((.5 + (v - .5) / (1 + ZOOM)) * full)
    return at(x0, W), at(y0, H), at(x1, W), at(y1, H)


def grounds(film: dict, look: dict) -> list:
    """The colour set of every scene: the look's in turn, skipping one that would repeat the colour just left (the
    second field of a comparison stands on the accent)."""
    out, k, left = [], 0, None
    for s in film["scenes"]:
        if s.get("ground") is not None:
            k = s["ground"] % len(look["grounds"])
        elif look["grounds"][k][0] == left:
            k = (k + 1) % len(look["grounds"])
        g = look["grounds"][k]
        out.append(g)
        left = g[2] if s["type"] == "compare" else g[0]
        k = (k + 1) % len(look["grounds"])
    return out


def film_data(film: dict, look: dict, times: list) -> list:
    """What the timeline script needs to know about each scene."""
    out = []
    for i, (s, (at, dur), (g, ink, acc)) in enumerate(zip(film["scenes"], times, grounds(film, look))):
        kind = "none" if i == 0 else s.get("transition") or look["transitions"][(i - 1) % len(look["transitions"])]
        d = {"type": s["type"], "at": at, "dur": dur, "transition": kind, "tr": 0.0 if kind == "cut" or not i else TR,
             "rtl": is_arabic(" ".join(_strings(s))), "ground": g, "ink": ink, "accent": acc if s["type"] != "compare" else ink, "spring": look["spring"],
             "radius": look["radius"] if s["type"] != "chart" else 0}
        first = (d["tr"] or .1) * .6
        def beats(n, share):  # n arrivals spread over the first `share` of the scene
            return [round(first + k * min(.9, (dur * share - first) / max(n, 1)), 3) for k in range(n)]
        if s["type"] == "number":
            d |= {"value": s["value"], "from": s.get("from", 0), "decimals": decimals(s),
                  "count": round(min(1.4, dur * .45), 2)}
        elif s["type"] == "list":
            d["times"] = [round(x + .25, 3) for x in beats(len(s["items"]), .62)]
        elif s["type"] == "words":
            n = len(s["text"].split())
            d["times"] = [round(first + k * min(.3, (dur * .65 - first) / n), 3) for k in range(n)]
        elif s["type"] == "compare":
            d["times"] = [round(first, 3), round(max(first + .3, dur * .4), 3)]
        out.append(d)
    return out


def film_html(film: dict, look: dict, size: tuple, times: list, font_files: list, files: dict) -> str:
    W, H = size
    u = min(W, H) / 1080
    data = film_data(film, look, times)
    dur = round(times[-1][0] + times[-1][1], 4)
    x0, y0, x1, y1 = _area(size)
    body = []
    for i, (s, d, (g, ink, acc)) in enumerate(zip(film["scenes"], data, grounds(film, look))):
        # small numerals and labels in the accent only where it can be read
        num = acc if contrast(acc, g) >= 3 else ink
        block = num == ink  # a marked word that cannot take the accent stands on a block of ink instead
        v = {"g": g, "i": ink, "a": acc if s["type"] in ("chart",) or contrast(acc, g) >= 3 else ink, "n": num,
             "t": mix(g, ink, .05), "m": mix(g, ink, .17), "h": mix(g, ink, .1), "u": f"{u:.4f}px",
             "b": acc, "o": on_colour(acc, ink, g),
             "ph": round((y1 - y0) * (.62 if s["type"] == "chart" else .6)), "r": look["radius"] * u * 3, "gh": round(H * .2)}
        own = files.get(i, {})
        over = "bg" in own
        if over and s["type"] == "chart":
            v["ph"] = round((y1 - y0) * .42)
        css = ";".join(f"--{k}:{x}" for k, x in v.items())
        bare = s["type"] in ("title", "words", "shot", "end")  # words on their own bars; anything else on a card
        inner, style = _content(s, {**files, **own}), f"left:{x0}px;top:{y0}px;width:{x1 - x0}px;height:{y1 - y0}px"
        if s["type"] == "compare":  # two fields that fill the frame, with their words inside the safe area
            tall = H > W
            cut = (y0 + y1) / 2 if tall else W / 2
            halves = ((f"left:0;top:0;width:{W}px;height:{cut:.0f}px;padding:{y0}px {W - x1}px {40 * u:.0f}px {x0}px",
                       f"left:0;top:{cut:.0f}px;width:{W}px;height:{H - cut:.0f}px;padding:{40 * u:.0f}px {W - x1}px {H - y1}px {x0}px")
                      if tall else
                      (f"inset-inline-start:0;top:0;width:{cut:.0f}px;height:{H}px;padding:{y0}px {70 * u:.0f}px",
                       f"inset-inline-start:{cut:.0f}px;top:0;width:{cut:.0f}px;height:{H}px;padding:{y0}px {70 * u:.0f}px"))
            for k, h in zip("ab", halves):
                inner = inner.replace(f'class="half h{k}', f'style="{h}" class="half h{k}')
            line = 12 * u
            inner = inner.replace('class="slot"', 'class="slot" style="position:absolute;' + (
                f'left:0;top:{cut - line / 2:.0f}px;width:{W}px;height:{line:.0f}px"' if tall else
                f'left:{cut - line / 2:.0f}px;top:0;width:{line:.0f}px;height:{H}px"'))
            style = "inset:0;display:block"
        if over:
            inner = f'<div class="card">{inner}</div>' if not bare else inner
        deco = f'<div class="foot">{_shown(own, "bg")}</div>' if over else "" if s["type"] == "compare" else _deco(look["deco"], s, i, size)
        body.append(f'<div class="sc {s["type"]}{" upper" if look.get("upper") else ""}{" block" if block else ""}{f" over {s.get('pos', 'bottom')}" if over else ""}" id="s{i}" dir="{"rtl" if d["rtl"] else "ltr"}" '
                    f'style="{css}">{deco}<div class="cam"><div class="safe{" bare" if bare else ""}" style="{style}">{inner}</div></div></div>')
        if d["transition"] == "wipe":
            body += [f'<div class="pn pn{i}" style="background:{c}"></div>' for c in (acc, ink)]
    faces = "".join(f'@font-face{{font-family:{n};src:url("{f}")}}' for n, f in zip(("Fd", "Fda", "Fb", "Fba"), font_files))
    css = CSS.replace("VLINE", "1.02").replace("VTRACK", "0" if look.get("upper") else "-.015em")
    js = (Path(__file__).parent / "film.js").read_text(encoding="utf-8")
    info = json.dumps({"size": size, "zoom": ZOOM, "dur": dur, "scenes": data}, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="UTF-8"><script src="gsap.min.js"></script>{SPRING_TAG}
<style>{faces}{css}</style></head><body>
<div id="root" data-composition-id="g" data-start="0" data-width="{W}" data-height="{H}" data-duration="{dur}">
<div class="stage{" wide" if W > H * 1.2 else ""}">{"".join(body)}<div id="thread"></div></div></div>
<script>const FILM = {info};
{js}
Promise.all([...["Fd", "Fda", "Fb", "Fba"].map(f => document.fonts.load("40px " + f, f.length > 2 ? "\\u0639" : "a")),
             ...[...document.images].map(m => m.decode())]).then(() => {{
  const tl = gsap.timeline({{paused: true}});
  buildFilm(tl);
  tl.set({{}}, {{}}, FILM.dur);
  window.__timelines["g"] = tl;
}}).catch(e => {{  // said on the picture itself, in a colour stills() looks for
  document.body.innerHTML = '<div style="position:fixed;inset:0;background:{FAILED};color:#000;padding:8%;font:60px sans-serif"></div>';
  document.body.firstChild.textContent = e.message;
  throw e;
}});
</script></body></html>
"""


def sounds(data: list, look: dict) -> list:
    """Sound for what moves: one per change of scene, a light one per arrival, one on the last scene."""
    move, tick, land = look["sfx"]
    out = []
    for i, d in enumerate(data):
        if d["tr"] and i < len(data):
            out.append({"at": round(d["at"] + d["tr"] / 2, 3), "kind": move, "gain": .8})
        if d["type"] in ("list", "compare"):
            out += [{"at": round(d["at"] + x + .1, 3), "kind": tick, "gain": .6} for x in d["times"]]
        if d["type"] == "number":
            out.append({"at": round(d["at"] + d["tr"] * .55 + d["count"] * .8, 3), "kind": tick, "gain": .8})
    if len(data) > 1:
        out.append({"at": round(data[-1]["at"] + data[-1]["tr"], 3), "kind": land, "gain": .8})
    return out


class FilmError(RuntimeError):
    """Something in the film itself has to change; the message says what."""


def _box(s: dict, slot: str, size: tuple) -> tuple:
    """The size in px a picture or clip is shown at, even numbers."""
    (W, H), (x0, y0, x1, y1) = size, _area(size)
    w, h = {"bg": (W, H), "pic": (x1 - x0, (y1 - y0) * .6)}.get(slot) or ((W, H * .6) if H > W else (W / 2, H))
    if slot in "ab" and H > W:  # the two fields meet in the middle of the safe area, not of the frame
        cut = (y0 + y1) / 2
        h = cut if slot == "a" else H - cut
    return tuple(int(-(-x // 2) * 2) for x in (w, h))


def _clip(src: Path, m: dict, need: float, box: tuple, comp: Path, where: str) -> str:
    """The part of a clip a scene shows, cropped to its place at 30 fps, colour untouched (HDR and BT.601 clips are
    converted to the file's own standard). One shorter than its scene runs again, dissolving into its own start. Named
    by what it is made from, so it is cut once."""
    info = ffmpeg.probe(src)
    if not info["width"]:
        raise FilmError(f"{where}: {src.name} has no picture")
    long = _length(src)
    if long < SHORTEST:
        raise FilmError(f"{where}: {src.name} is only {long:.1f} s long; use a longer clip, or a photo")
    start = min(m.get("in") or 0.0, long - need - .15 if long > need + .15 else long - SHORTEST)
    run = min(need + .1, long - start - .04)  # what is shown before it has to begin again
    (w, h), (fx, fy) = box, m.get("focus") or (.5, .5)
    st = src.stat()
    key = hashlib.sha1(repr((str(src.resolve()), st.st_mtime_ns, st.st_size, round(start, 3), round(need, 3), box, fx, fy)).encode())
    out = comp / f"clip-{key.hexdigest()[:14]}.mp4"
    if not out.exists():
        # square pixels and even sides first: the colour conversion refuses odd ones
        vf = ["scale=trunc(iw*max(sar\\,1/8)/2)*2:trunc(ih/2)*2:flags=lanczos,setsar=1", color.to_rec709(info), f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos",
              f"crop={w}:{h}:(iw-ow)*{fx}:(ih-oh)*{fy}", "setsar=1", "fps=30", "format=yuv420p"]
        part = out.with_suffix(".part.mp4")
        enc = ["-c:v", "libx264", "-preset", "fast", "-crf", "10", "-g", "15", *color.TAGS]
        try:
            ffmpeg.run(["-ss", f"{start:.3f}", "-i", src, "-t", f"{run:.3f}", "-an", "-vf", ",".join(x for x in vf if x), *enc, part])
            if run < need:
                once = out.with_suffix(".once.mp4")
                part.replace(once)
                step = ffmpeg.probe(once)["duration"] - DISSOLVE
                n = math.ceil((need + .1 - DISSOLVE) / step)
                chain = "".join(f"[{'0:v' if k == 1 else f'x{k - 1}'}][{k}:v]xfade=duration={DISSOLVE}:offset={step * k:.3f}[x{k}];"
                                for k in range(1, n))
                ffmpeg.run([*(["-i", once] * n), "-filter_complex", chain + f"[x{n - 1}]null", "-t", f"{need + .1:.3f}", "-an", *enc, part])
                once.unlink()
        except ffmpeg.FFmpegError as e:
            raise FilmError(f"{where}: {src.name} could not be read: {str(e)[-300:]}") from e
        part.replace(out)
    return out.name


def _place_media(film: dict, look: dict, size: tuple, times: list, comp: Path, project) -> dict:
    """Copy every scene's pictures and clips beside the page: {scene index: {slot: what `_shown` needs}}."""
    data, total, out, track = film_data(film, look, times), round(times[-1][0] + times[-1][1], 4), {}, 1
    for i, s in enumerate(film["scenes"]):
        after = data[i + 1] if i + 1 < len(data) else None
        life = round((min(after["at"] + after["tr"] + .05, total) if after else total) - data[i]["at"], 3)
        for slot, m in _media(s):
            src = _file(m["src"], project)
            got = {"focus": m.get("focus") or (.5, .5)}
            if src.suffix.lower() in IMAGE_EXTS:
                got["file"] = f"still{i}{slot}{src.suffix.lower()}"
                shutil.copy2(src, comp / got["file"])
            else:
                got |= {"file": _clip(src, m, life, _box(s, slot, size), comp, f"scenes[{i}]"), "start": data[i]["at"],
                        "dur": life, "track": track}
                track += 1
            out.setdefault(i, {})[slot] = got
    return out


def _page(film: dict, style: dict, size: tuple, times: list, comp: Path, project) -> Path:
    look = look_for(film, style)
    comp.mkdir(parents=True, exist_ok=True)
    faces = [fonts.ensure_font(f) for f in look["fonts"]]
    for f in {*faces, GSAP_JS}:
        shutil.copy2(f, comp / Path(f).name)
    files = _place_media(film, look, size, times, comp, project)
    for p in {s["logo"]: 0 for s in film["scenes"] if s.get("logo")}:
        src = _file(p, project)
        files[p] = f"img{len(files)}{src.suffix.lower()}"
        shutil.copy2(src, comp / files[p])
    keep = {Path(f).name for f in (*faces, GSAP_JS)} | {"index.html"} | {
        f if isinstance(f, str) else x["file"] for f in files.values() for x in ([0] if isinstance(f, str) else f.values())}
    for f in comp.iterdir():  # what an earlier version of the film used
        if f.is_file() and f.name not in keep:
            f.unlink()
    (comp / "index.html").write_text(film_html(film, look, size, times, [f.name for f in faces], files), encoding="utf-8")
    return comp


FAILED = "#ff00ff"


def _check_page(shot: Path) -> None:
    """A page that could not be laid out (text that does not fit, an image that does not open) is not a preview."""
    px = ffmpeg.run_bytes(["-i", shot, "-frames:v", "1", "-vf", "crop=4:4:4:4,format=rgb24", "-f", "rawvideo", "-"])
    if tuple(px[:3]) == _rgb(FAILED):
        raise FilmError(f"the film cannot be laid out; the reason is written on {shot}")


def stills(film: dict, style: dict, size: tuple, times: list, out: Path, project=None) -> list:
    """Two frames of every scene (settled, and mid-way into the next) without rendering the film."""
    from .render import _hf
    comp = _page(film, style, size, times, Path(out), project)
    shots = [round(t, 3) for i, (a, d) in enumerate(times) for t in ((a + d * .85,) if i == len(times) - 1 else (a + d * .85, a + d + TR * .45))]
    _hf(["snapshot", ".", "--at", ",".join(map(str, shots))], comp)
    _check_page(sorted((comp / "snapshots").glob("frame-00-*.png"))[0])
    return sorted((comp / "snapshots").glob("contact-sheet*.jpg"))


def render_film(film: dict, style: dict, size: tuple, times: list, out, work, project=None) -> Path:
    """The film as an H.264 clip without sound; an unchanged film is not rendered twice."""
    from .render import _hf
    comp = _page(film, style, size, times, Path(work) / "film.hf", project)
    h = hashlib.sha1()
    for f in sorted(p for p in comp.iterdir() if p.is_file()):
        h.update(f.read_bytes())
    cached = Path(work) / f"film-{h.hexdigest()[:16]}.mp4"
    if not cached.exists():
        raw = Path(work) / "film.part.mp4"
        _hf(["lint", "."], comp)
        # MP4, not the transparent MOV the cards need: a film fills its frame, and this is 2.5 times as fast
        _hf(["render", ".", "--format", "mp4", "--crf", "8", "--video-frame-format", "png", "-o", str(raw.resolve())], comp)
        want = times[-1][0] + times[-1][1]
        got = ffmpeg.probe(raw)["duration"]
        if abs(got - want) > .1:
            raise RuntimeError(f"the film came out {got:.2f} s long instead of {want:.2f} s")
        raw.replace(cached)
    shutil.copy2(cached, out)
    return Path(out)
