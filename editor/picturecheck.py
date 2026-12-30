"""Two checks on the finished picture that `review` runs on every render.

- colour_shift: the footage keeps its camera colour (house rule). Talking-head frames of the final, away from B-roll,
  graphics, effects and transitions, are compared with the source at the same crop. Differences from motion, retouch
  and resampling average out; a grade, a tint or a colour-space slip does not.
- outside_safe_zone: every drawn card sits where TikTok, Reels and Shorts leave the picture clear (safezone.py),
  measured on the pixels the render composited (listed in work/graphics.json), not on the planned slot.
"""
import json
from pathlib import Path

import numpy as np

from . import color, ffmpeg, layout, render, safezone
from .config import FPS
from .editjson import seg_len

MAX_SHIFT = 2.0  # mean levels (0-255) a colour channel may move
SAMPLES = 8
SMALL = 270  # px wide: both checks measure at a quarter of 1080
FULL_FRAME = ("endcard", "card", "leak", "outro", "wave", "mark")  # scenes that fill the frame by design
# plan entries drawn over the picture, and how far each reaches past its window (seconds)
OVER = {"broll": 0.1, "graphics": 0.1, "fx": 0.1, "desks": 0.1, "person": 0.1, "overlays": 0.1, "looks": 0.4,
        "transitions": 0.6}


def _busy(plan: dict) -> list:
    return [(x["at"] - pad, x["at"] + x.get("dur", 0) + pad) for key, pad in OVER.items() for x in plan.get(key) or []]


def clear_moments(plan: dict, n: int = SAMPLES) -> list:
    """Up to n (timeline second, segment, seconds into it) spread over the edit where only footage and captions show."""
    busy, out, t0 = _busy(plan), [], 0.0
    for s in plan["segments"]:
        d = seg_len(s)
        for into in np.arange(0.25, d - 0.2, 0.5):
            t = t0 + into
            if not any(a <= t <= b for a, b in busy):
                out.append((round(float(t), 3), s, float(into)))
        t0 += d
    return [out[i] for i in sorted({round(k) for k in np.linspace(0, len(out) - 1, min(n, len(out)))})] if out else []


def _rgb(args: list, vf: str, cwd, w: int, h: int, graph: bool = False):
    raw = ffmpeg.run_bytes([*args, *(["-filter_complex", vf, "-map", "[o]"] if graph else ["-vf", vf]),
                            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], cwd=cwd)
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(np.float32) if len(raw) == w * h * 3 else None


def colour_shift(project, plan: dict, style: dict, size: tuple, final=None) -> dict:
    """{"frames", "worst" (levels), "shift" [r, g, b], "at"}: the largest per-channel mean difference found."""
    project = Path(project).resolve()
    final = final or project / "out" / "final.mp4"
    w, h = SMALL, round(SMALL * size[1] / size[0] / 2) * 2
    small = f"scale={w}:{h}:flags=area,{color.RGB_IN},format=rgb24"
    top = int(h * layout.caption_band(style, size, (plan.get("captions") or {}).get("mode", "source"))[0]) \
        if (plan.get("captions") or {}).get("enabled") else h
    found = {"frames": 0, "worst": 0.0, "shift": [0.0, 0.0, 0.0], "at": None}
    probes = {}
    for t, s, into in clear_moments(plan):
        speed, z = s.get("speed", 1.0), s.get("zoom", 1.0)
        if s.get("push"):  # the zoom the push has reached by now, eased as the render eases it
            p = min(into / s.get("push_dur", seg_len(s)), 1.0)
            z += (s["push"] - z) * (1 - (1 - p) ** 2)
        info = probes.setdefault(s["src"], ffmpeg.probe(project / s["src"]))
        src_t = s["in"] + into * speed
        still = {k: v for k, v in s.items() if k not in ("push", "push_dur")}
        still |= {"in": src_t, "out": src_t + 2 * speed / FPS, "zoom": z, "_to709": color.to_rec709(info)}
        graph = ";".join(render.segments_filter({"segments": [still]}, {s["src"]: 0}, size, seeked=True))
        ref = _rgb(["-ss", f"{src_t:.3f}", "-i", s["src"]], f"{graph};[base]scale=out_range=tv,{small}[o]", project, w, h,
                   graph=True)
        out = _rgb(["-ss", f"{t:.3f}", "-i", final], small, project, w, h)
        if ref is None or out is None:
            continue
        shift = (out[:top] - ref[:top]).reshape(-1, 3).mean(0)
        found["frames"] += 1
        if np.abs(shift).max() > found["worst"]:
            found.update(worst=round(float(np.abs(shift).max()), 2), shift=[round(float(x), 1) for x in shift], at=t)
    return found


def drawn_box(clip, dur: float, size: tuple):
    """(x0, y0, x1, y1) fractions of the pixels a graphic draws over the middle half of its run, where it rests (a
    slide in from the edge does not count); None when it draws nothing."""
    w, h = SMALL, round(SMALL * size[1] / size[0])
    raw = ffmpeg.run_bytes(["-ss", f"{dur * 0.25:.3f}", "-t", f"{dur * 0.5:.3f}", "-i", clip, "-vf",
                            f"fps=6,scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgba", "-"])
    if len(raw) < w * h * 4:
        return None
    alpha = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 4)[..., 3].max(0) > 40
    ys, xs = np.nonzero(alpha)
    return (xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h) if len(xs) else None


def outside_safe_zone(project, plan: dict, size: tuple) -> list | None:
    """A line per graphic whose drawn pixels leave the safe zone; None when the render's list of clips is missing or
    from another version of the plan."""
    work = Path(project) / "work"
    try:
        clips = json.loads((work / "graphics.json").read_text())
    except FileNotFoundError:
        return None
    if [c["spec"] for c in clips] != plan["graphics"]:
        return None
    out = []
    for i, c in enumerate(clips):
        g = c["spec"]
        if g["type"] in FULL_FRAME:
            continue
        box = drawn_box(work / c["file"], g["dur"], size)
        if box is None or (box[0] < 0.01 and box[1] < 0.01 and box[2] > 0.99 and box[3] > 0.99):  # fills the frame
            continue
        x0, y0, x1, y1 = box
        past = [f"{side} {v:.0%} (limit {lim:.0%})" for side, v, lim, bad in (
            ("left", x0, safezone.X0, x0 < safezone.X0 - 0.005), ("top", y0, safezone.Y0, y0 < safezone.Y0 - 0.005),
            ("right", x1, safezone.X1, x1 > safezone.X1 + 0.005), ("bottom", y1, safezone.Y1, y1 > safezone.Y1 + 0.005))
            if bad]
        if past:
            out.append(f"graphics[{i}] {g['type']} at {g['at']:.1f}s: " + ", ".join(past))
    return out
