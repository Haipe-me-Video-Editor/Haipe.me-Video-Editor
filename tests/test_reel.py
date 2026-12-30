from pathlib import Path

from editor import reel


def test_check_subs_flags_long_lines_overlaps_and_short_cues():
    subs = [[0.0, 1.0, "Hello all!"], [0.9, 2.0, "x" * 30], [2.0, 2.2, "a\\Nb\\Nc"]]
    errs = "\n".join(reel.check_subs(subs, limit=21))
    assert "overlaps" in errs and "30 chars" in errs and "shorter than 0.5" in errs and "more than 2 lines" in errs
    assert reel.check_subs([[0.0, 1.0, "Hello all!"], [1.0, 2.5, "Today we look at\\Nthe new results"]]) == []


def test_ass_keeps_line_breaks_closes_small_gaps_and_sits_low():
    ass = reel.to_ass([[0.2, 1.3, "Hello all!"], [1.5, 3.4, "Today we look at\\Nthe new results"]])
    events = [l for l in ass.splitlines() if l.startswith("Dialogue")]
    assert events[0].startswith("Dialogue: 0,0:00:00.20,0:00:01.50,CapL")  # 0.2 s gap closed
    assert "look at\\Nthe new" in events[1]
    assert ",422,-1" in next(l for l in ass.splitlines() if l.startswith("Style: CapL"))  # captions low (0.22)


def test_a_voice_restore_killed_without_a_word_is_not_waited_on(tmp_path):
    # The kernel's out-of-memory killer ends the background restore without a traceback, so the log never says
    # VOICE_DONE or Error: deliver waited on it forever. The process id it leaves behind tells the two apart.
    import os
    import subprocess
    import sys
    (tmp_path / "voice.log").write_text(" 50%|#####     | 1/2 [02:42<02:42, 162.23s/it]\n")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    (tmp_path / "voice.pid").write_text(str(gone.pid))
    assert not reel.voice_restoring(tmp_path)
    (tmp_path / "voice.pid").write_text(str(os.getpid()))  # a live process: still restoring
    assert reel.voice_restoring(tmp_path)
    (tmp_path / "voice.log").write_text("VOICE_DONE\n")
    assert not reel.voice_restoring(tmp_path)


def test_proof_moments_cover_every_caption_and_screen_in_order():
    subs = [[0.0, 2.0, "a"], [2.0, 3.0, "b"]]
    cards = [{"at": 1.0, "end": 2.0}]
    assert reel.proof_moments(subs, cards) == [(1.0, "1.0s"), (1.5, "1.5s screen"), (2.5, "2.5s")]


def test_the_language_spoken_is_detected_in_the_public_edition(monkeypatch):
    from editor import config, transcribe
    monkeypatch.setattr(transcribe, "detect_language", lambda wav, model=None: "en")
    monkeypatch.setattr(config, "EDITION", "public")
    assert transcribe.resolve_language(None, "a.wav") == "en"  # it was always transcribed as Arabic
    assert transcribe.resolve_language("ar", "a.wav") == "ar"
    monkeypatch.setattr(config, "EDITION", "internal")
    assert transcribe.resolve_language(None, "a.wav") == "ar"


def test_both_rows_of_an_arabic_subtitle_are_marked_right_to_left():
    ass = reel.to_ass([[0.0, 2.0, "مرحبا بكم\\NYouTube يساعدك اليوم"]])
    assert "\u200fمرحبا بكم\\N\u200fYouTube" in ass


def test_a_dead_restore_nobody_collected_is_not_waited_for(tmp_path):
    import subprocess
    import sys
    import time
    (tmp_path / "voice.log").write_text("starting")
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    time.sleep(0.5)  # ended, not waited for: a zombie on Linux
    (tmp_path / "voice.pid").write_text(str(p.pid))
    if Path(f"/proc/{p.pid}/stat").exists():
        assert reel.voice_restoring(tmp_path) is False
    p.wait()
