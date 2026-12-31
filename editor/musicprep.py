"""Get a newly made track ready for a video: unpack it, cut the silence off its ends, set its length and loudness, and
(optionally) put a quiet, muffled intro in front so a line or a shout can land before the beat drops.

    python -m editor music-prep <file> <out.mp3|out.wav> [--intro 3.3] [--length 30] [--title "..."]

`file` is an audio file, or the saved text answer of a music app that packs its audio inside the text (a data:audio
link). The result is recorded in the folder's credits.json as made with AI, with no credit line needed.
"""
import base64
import binascii
import re
import tempfile
from pathlib import Path

import numpy as np

from .ffmpeg import probe, read_pcm, run
from .music import AUDIO_EXTS
from .stock import _write_credits

LUFS, PEAK = -14.0, 0.84  # what the reels apps play at; the limiter's ceiling (about -1.5 dB)
SR, HOP = 16000, 800  # 50 ms steps
QUIET = 0.01  # this far under the track's own loud level (-40 dB) counts as silence
INTRO_DB, INTRO_HZ = -15, 220
DATA = re.compile(r"data:audio/[\w.+-]+;base64,([A-Za-z0-9+/]+=*)")


def unpack(src, work) -> Path:
    """The audio file itself, or the longest audio clip packed inside a saved text answer."""
    src = Path(src)
    if src.suffix.lower() in AUDIO_EXTS:
        return src
    found = max(DATA.findall(src.read_text(encoding="utf-8", errors="replace")), key=len, default=None)
    if not found:
        raise SystemExit(f"{src} is not an audio file and has no audio packed inside it")
    out = Path(work) / "unpacked.audio"
    try:
        out.write_bytes(base64.b64decode(found, validate=True))
    except binascii.Error as e:
        raise SystemExit(f"{src}: the audio inside it is cut short, save the whole answer") from e
    return out


def sound_span(y, sr: int = SR) -> tuple:
    """(start, end) in seconds of the music, without the silence before and after it."""
    y = np.asarray(y, dtype=np.float32)
    y = y / 32768 if np.abs(y).max(initial=0) > 1.5 else y
    n = len(y) // HOP
    rms = np.sqrt((y[: n * HOP].reshape(n, HOP) ** 2).mean(axis=1)) if n else np.zeros(0)
    loud = np.percentile(rms, 90) if n else 0
    if loud < 1e-4:
        raise SystemExit("the track is silent: make it again")
    on = np.flatnonzero(rms > loud * QUIET)
    return on[0] * HOP / sr, (on[-1] + 1) * HOP / sr


def loudness(path) -> float:
    """Integrated loudness in LUFS."""
    log = run(["-i", path, "-af", "ebur128", "-f", "null", "-"])
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])


def prep(src, out, intro: float = 0, length: float | None = None, title: str | None = None) -> dict:
    """Write the finished track to `out`. `length` is the whole track, the intro included."""
    out = Path(out)
    if out.suffix.lower() not in (".mp3", ".wav"):
        raise SystemExit("the output must be .mp3 or .wav")
    if out.resolve() == Path(src).resolve():
        raise SystemExit("write to a new file: the original is kept")
    if intro < 0:
        raise SystemExit("--intro cannot be negative")
    if length is not None and length <= intro:
        raise SystemExit("--length must be longer than --intro")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        audio = unpack(src, tmp)
        start, end = sound_span(read_pcm(audio, SR))
        body = end - start
        if intro > body:
            raise SystemExit(f"--intro {intro:g} is longer than the music ({body:.1f}s)")
        want = length - intro if length else body
        if want > body + 0.05:
            print(f"note: the music is only {body:.1f}s, so the track is shorter than asked")
        body = min(want, body)
        cut = Path(tmp) / "cut.wav"
        run(["-ss", f"{start:.3f}", "-t", f"{body:.3f}", "-i", audio, "-ar", 48000, "-ac", 2, cut])
        fade = min(0.8, body / 4)
        full = f"volume={LUFS - loudness(cut):.2f}dB"
        tail = f"afade=t=out:st={body - fade:.3f}:d={fade:.3f}"
        limit = f"alimiter=limit={PEAK}:level=false"
        if intro:
            graph = (f"[0]{full},asplit[a][b];[a]atrim=0:{intro},asetpts=N/SR/TB,lowpass=f={INTRO_HZ},"
                     f"volume={INTRO_DB}dB,afade=t=in:d=0.3[i];[b]{tail}[m];[i][m]concat=n=2:v=0:a=1,{limit}[o]")
        else:
            graph = f"[0]{full},{tail},{limit}[o]"
        codec = ["-c:a", "libmp3lame", "-b:a", "320k"] if out.suffix.lower() == ".mp3" else ["-c:a", "pcm_s16le"]
        run(["-i", cut, "-filter_complex", graph, "-map", "[o]", "-ar", 48000, *codec, out])
    _write_credits(out.parent, out.name, {"source": "ai", "title": title or out.stem, "author": "made with AI",
                                          "license": "ai-made", "attribution_required": False})
    return {"file": str(out), "duration": round(probe(out)["duration"], 2), "lufs": round(loudness(out), 1),
            "drop": round(float(intro), 2)}


def cmd(a) -> None:
    r = prep(a.src, a.out, a.intro, a.length, a.title)
    drop = f", the beat drops at {r['drop']:g}s" if r["drop"] else ""
    print(f"{r['file']}: {r['duration']:.1f}s, {r['lufs']} LUFS{drop}")
