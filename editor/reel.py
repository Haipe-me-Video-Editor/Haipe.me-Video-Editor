"""The talking-head reel recipe: a clip delivered as recorded, made to look and sound its best.

No cuts. Subtitles translated by meaning (English from Arabic speech, or the other way round), the `natural` retouch, the studio voice, a
1080x1920 HQ master for Gofile and a capped preview for chat. Two commands:

1. `reel-prep <clip> <work> [--language ar|en|auto]`: Whisper large-v3 word timings (and a second engine's text as a check when this
   copy has one), written to
   `<work>/words.md`, while the studio voice restore runs in the background into `<work>/voice_final.wav`.
2. Claude writes `<work>/subs.json`: `[[start, end, "line one\\Nline two"], ...]` in source seconds, one idea per
   cue, at most 2 lines of `max_line_chars()` characters, timed to the words.
3. `reel-deliver <clip> <work> <out_dir> [--style NAME] [--screens screens.json]`: captions → retouch (+ app screens,
   `screencards`) + burn → mux the voice → HQ master and preview.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import captions, transcribe
from .config import PACKAGE_DIR
from .style import load_style

SIZE = (1080, 1920)


def _style(style) -> dict:
    return style if isinstance(style, dict) else load_style(style or "default")


def max_line_chars(style=None) -> int:
    return captions.max_chars_for(_style(style), SIZE)


def prep(src, work, language: str | None = None) -> Path:
    """Transcripts for the translation, then the studio voice started in a background process (log: voice.log).
    One heavy model at a time: Whisper, the second ASR and the restore together ran a 15 GB cloud box out of memory
    and the kernel killed one of them. The restore is the slowest, and it runs while the subtitles are written."""
    import gc
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    wav = work / "audio16k.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", str(wav)], check=True)
    from faster_whisper import WhisperModel
    model = WhisperModel("large-v3", device="cpu", compute_type="int8")
    language = transcribe.resolve_language(language, wav, model)
    segs, _ = model.transcribe(str(wav), language=language, vad_filter=True, condition_on_previous_text=False,
                               word_timestamps=True, beam_size=5)
    lines = [f"# Whisper large-v3 ({language}; word@start-end, source seconds)", ""]
    for s in segs:
        lines.append(" ".join(f"{w.word.strip()}@{w.start:.2f}-{w.end:.2f}" for w in s.words))
    del model, segs
    gc.collect()
    if language == "ar":
        lines += transcribe.arabic_check_lines(wav, work)
    lines += ["", f"Max characters per subtitle line: {max_line_chars()}"]
    md = work / "words.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    voice_log = open(work / "voice.log", "w")
    restore = subprocess.Popen([sys.executable, "-c", "import sys; from editor import voice; "
                                "voice.studio_restore(sys.argv[1], sys.argv[2], sys.argv[3]); print('VOICE_DONE')",
                                str(src), str(work / "voice_final.wav"), str(work / "voice")],
                               cwd=str(PACKAGE_DIR.parent), stdout=voice_log, stderr=subprocess.STDOUT)
    (work / "voice.pid").write_text(str(restore.pid))
    return md


def check_subs(subs: list, limit: int | None = None, style=None) -> list:
    """Problems with subs.json: overlaps, too-short cues, lines too long or more than two lines."""
    limit = limit or max_line_chars(style)
    errs = []
    for i, (s, e, text) in enumerate(subs):
        if e - s < 0.5:
            errs.append(f"cue {i} at {s:.2f}s is shorter than 0.5 s")
        if i and s < subs[i - 1][1] - 0.01:
            errs.append(f"cue {i} at {s:.2f}s overlaps the previous one")
        parts = text.split("\\N")
        if len(parts) > 2:
            errs.append(f"cue {i} at {s:.2f}s has more than 2 lines")
        errs += [f"cue {i} line {part!r} is {len(part)} chars (max {limit})" for part in parts if len(part) > limit]
    return errs


def to_ass(subs: list, gap_fill: float = 0.35, style=None) -> str:
    """ASS in the given style (a name, a path or a dict; default the built-in default). Gaps shorter than gap_fill are closed so captions don't flicker."""
    subs = [list(x) for x in subs]
    for i in range(len(subs) - 1):
        if subs[i + 1][0] - subs[i][1] < gap_fill:
            subs[i][1] = subs[i + 1][0]
    lines = [{"start": s, "end": e, "hook": False, "words": [{"w": "ع"}], "tr": t.replace("\\N", captions.ROW)}
             for s, e, t in subs]
    return captions.to_ass(lines, _style(style), SIZE, mode="en").replace(captions.ROW, "\\N")


def voice_restoring(work) -> bool:
    """Whether prep's background studio voice is still running. Its log says VOICE_DONE or shows the error when it
    ends on its own; a process the kernel killed for memory (Whisper, the second ASR and the restore together can
    exceed a cloud box) says neither, so the process id prep saved decides."""
    work = Path(work)
    log = work / "voice.log"
    if not log.exists() or any(k in log.read_text() for k in ("VOICE_DONE", "Error", "Traceback")):
        return False
    pid = work / "voice.pid"
    if not pid.exists():  # a work folder from before prep saved the id: the log alone decides
        return True
    try:
        n = int(pid.read_text())
        os.kill(n, 0)
        stat = Path(f"/proc/{n}/stat")  # ended but never collected (a container with no init) still answers the signal
        if stat.exists() and stat.read_text().rpartition(")")[2].split()[0] == "Z":
            return False
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:  # alive, owned by someone else
        pass
    return True


def deliver(src, work, out_dir, style=None, screens=None) -> dict:
    from . import voice
    from .fonts import ensure_font
    from .retouch import retouch_video
    work, out_dir = Path(work), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    style = _style(style)
    subs = json.loads((work / "subs.json").read_text(encoding="utf-8"))
    errs = check_subs(subs, style=style)
    if errs:
        raise SystemExit("subs.json:\n  " + "\n  ".join(errs))
    ass = work / "en.ass"
    ass.write_text(to_ass(subs, style=style), encoding="utf-8")
    fonts_dir = str(ensure_font(style["font"]).parent)
    cards = then = None
    if screens:  # checked before the long render; drawn on each retouched frame, under the captions, in one pass
        from . import screencards
        spec = screencards.load(screens)
        cards = spec["cards"]
        then = screencards.Compositor(spec, style, str(ensure_font("Sora Light"))).frame
    retouched = retouch_video(src, work / "retouched.mp4", "natural", ass=str(ass), fonts_dir=fonts_dir, then=then)
    wav, log = work / "voice_final.wav", work / "voice.log"
    while voice_restoring(work):
        time.sleep(5)
    if not (log.exists() and "VOICE_DONE" in log.read_text()):
        voice.studio_restore(src, wav, work / "voice")
    stem = Path(src).stem
    master = voice.mux(retouched, wav, out_dir / f"{stem}-HQ.mp4")
    preview = out_dir / f"{stem}-preview.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(master), "-c:v", "libx264", "-preset", "medium",
                    "-crf", "21", "-maxrate", "3000k", "-bufsize", "6000k", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(preview)], check=True)
    proof = proof_sheet(master, subs, cards or [], out_dir / f"{stem}-proof.jpg")
    return {"master": master, "preview": preview, "proof": proof}


def proof_moments(subs: list, cards: list) -> list:
    """(seconds, label) to look at before sending: the middle of every caption and every app screen, in order."""
    marks = [((s + e) / 2, f"{(s + e) / 2:.1f}s") for s, e, _ in subs]
    marks += [((c["at"] + c["end"]) / 2, f"{(c['at'] + c['end']) / 2:.1f}s screen") for c in cards]
    return sorted(marks)


def proof_sheet(video, subs: list, cards: list, out, width: int = 216, per_row: int = 8) -> Path:
    """One image with a frame from the middle of every caption and app screen, each labelled with its time: the
    whole video checked in one look (captions readable and clear of the cards, the right screen at the right
    words, the face). Frames are picked in one decode."""
    from PIL import Image, ImageDraw

    from . import ffmpeg
    info = ffmpeg.probe(video)
    fps = info["fps"] or 30
    last = max(0, int(info["duration"] * fps) - 1)
    at = {}  # frame -> labels: two moments on one frame share it, and none falls past the end
    for t, label in proof_moments(subs, cards):
        at.setdefault(min(round(t * fps), last), []).append(label)
    picks = sorted(at)
    marks = [(n / fps, " / ".join(at[n])) for n in picks]
    expr = "+".join(f"eq(n,{n})" for n in picks)  # inside select='...' the commas need no escape
    h = round(width * 16 / 9)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"select='{expr}',scale={width}:{h}",
                          "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frames = [raw[i:i + width * h * 3] for i in range(0, len(raw), width * h * 3)]
    rows = (len(frames) + per_row - 1) // per_row
    sheet = Image.new("RGB", (per_row * width, rows * (h + 26)), (20, 20, 22))
    d = ImageDraw.Draw(sheet)
    for k, (buf, (_, label)) in enumerate(zip(frames, marks)):
        x, y = (k % per_row) * width, (k // per_row) * (h + 26)
        sheet.paste(Image.frombytes("RGB", (width, h), buf), (x, y + 26))
        d.text((x + 6, y + 6), label, fill=(235, 235, 235))
    sheet.save(out, quality=88)
    return Path(out)
