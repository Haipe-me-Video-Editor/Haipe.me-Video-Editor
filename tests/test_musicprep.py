"""A made track is unpacked, loses its silent ends, reaches the reels level, and leaves a quiet gap before the drop."""
import base64
import json

import numpy as np
import pytest

from editor import musicprep as mp
from editor.ffmpeg import read_pcm, run
from editor.musicsrc import credit_for


@pytest.fixture
def track(tmp_path):
    """1 s of silence, 6 s of noise, 2 s of silence."""
    p = tmp_path / "raw.wav"
    run(["-f", "lavfi", "-i", "anoisesrc=d=6:a=0.1:c=pink:r=48000:seed=1", "-af", "adelay=1000,apad=pad_dur=2", p])
    return p


def _rms(path, a, b):
    y = np.asarray(read_pcm(path, 16000), dtype=np.float64)
    return np.sqrt((y[int(a * 16000):int(b * 16000)] ** 2).mean())


def test_silent_ends_go_and_the_level_is_set(track, tmp_path):
    r = mp.prep(track, tmp_path / "out" / "beat.mp3", title="Gym beat")
    assert r["duration"] == pytest.approx(6, abs=0.2)
    assert r["lufs"] == pytest.approx(-14, abs=1.5)
    entry = json.loads((tmp_path / "out" / "credits.json").read_text())["beat.mp3"]
    assert entry["title"] == "Gym beat" and entry["license"] == "ai-made"
    assert credit_for(tmp_path / "out" / "beat.mp3") is None
    assert track.exists()


def test_intro_is_quiet_then_the_beat_drops(track, tmp_path):
    out = tmp_path / "beat.wav"
    r = mp.prep(track, out, intro=2, length=5)
    assert r["drop"] == 2 and r["duration"] == pytest.approx(5, abs=0.1)
    assert _rms(out, 2.1, 3.5) > 4 * _rms(out, 0.5, 1.9)


def test_audio_packed_in_a_text_answer(track, tmp_path):
    txt = tmp_path / "answer.txt"
    txt.write_text('{"thumbnail": "data:image/png;base64,AAAA", "audio": "data:audio/wav;base64,'
                   + base64.b64encode(track.read_bytes()).decode() + '"}')
    assert mp.prep(txt, tmp_path / "b.wav")["duration"] == pytest.approx(6, abs=0.2)


def test_what_it_refuses(track, tmp_path):
    (tmp_path / "no.txt").write_text("sorry, the limit is reached")
    silent = tmp_path / "silent.wav"
    run(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", 2, silent])
    out = tmp_path / "x.mp3"
    for src, dst, kw in ((tmp_path / "no.txt", out, {}), (silent, out, {}), (track, track, {}),
                         (track, tmp_path / "x.ogg", {}), (track, out, {"intro": 7}), (track, out, {"intro": -1}),
                         (track, out, {"intro": 3, "length": 2})):
        with pytest.raises(SystemExit):
            mp.prep(src, dst, **kw)
