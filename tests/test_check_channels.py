"""Version 2.4.1 (first built as 2.3.2): the transcript check ("Not transcribed" lines, another model on gaps) and each channel a speaker
with duplicate channels. Headless, no model needed. Run: python -m pytest tests"""
import json
import os
import sys
import threading

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from sot import channels as chmod  # noqa: E402
from sot import coverage, engines, exporters, media, postproc  # noqa: E402
from sot import transcript_check as tc  # noqa: E402
from sot.settings import DEFAULTS, Settings  # noqa: E402

SR = 16000


def speechy(seconds, level_db=-20.0, seed=0):
    """Speech-like sound: noise shaped by a 4-Hz syllable envelope (loud enough to count as speech)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    env = 0.55 + 0.45 * np.sin(2 * np.pi * 4 * t) ** 2
    x = rng.standard_normal(n) * env
    return (x / np.sqrt(np.mean(x ** 2)) * 10 ** (level_db / 20)).astype(np.float32)


def room(seconds, level_db=-60.0, seed=1):
    return (np.random.default_rng(seed).standard_normal(int(seconds * SR)) * 10 ** (level_db / 20)).astype(np.float32)


def recording(parts):
    """[(seconds, "speech" | "quiet")] -> audio and the (start, end) of each speech part."""
    out, spans, t = [], [], 0.0
    for i, (sec, kind) in enumerate(parts):
        out.append(speechy(sec, seed=i) + room(sec, seed=100 + i) if kind == "speech" else room(sec, seed=100 + i))
        if kind == "speech":
            spans.append((t, t + sec))
        t += sec
    return np.concatenate(out), spans


class W:
    def __init__(self, start, end, text="w"):
        self.start, self.end, self.text = start, end, text


# ================================================================== transcript check
def test_levels_pack_round_trip_and_unknown_frames():
    lv = np.array([-3.2, -60.0, np.nan, -127.4, -200.0, 0.0], np.float32)
    back = tc.unpack(tc.pack(lv))
    assert np.allclose(back[[0, 1, 3, 5]], [-3.0, -60.0, -127.0, 0.0], atol=0.26)
    assert np.isnan(back[2]) and back[4] == -127.0               # below the range: the quietest step
    assert np.array_equal(np.isnan(tc.from_text(tc.to_text(lv))), np.isnan(back))
    grown = tc.place(None, 1.0, [-10.0, -11.0])                  # starts at 1.0 s: frames 0-9 not measured
    assert len(grown) == 12 and np.isnan(grown[:10]).all() and grown[10] == -10.0
    again = tc.place(grown, 0.0, np.full(5, -20.0))
    assert len(again) == 12 and again[4] == -20.0 and np.isnan(again[5]) and np.isnan(grown[0])
    assert len(tc.trim_to(np.zeros(30), 2.0)) == 20


def test_levels_check_finds_the_same_gaps_as_nbtranscribe():
    """The check runs nbtranscribe's rules on 100-ms levels kept while decoding (not on the audio): on the same
    recording it must report the same gaps as coverage.find_gaps does from the audio, also after packing."""
    audio, speech = recording([(3, "quiet"), (8, "speech"), (1.5, "quiet"), (6, "speech"), (2, "quiet"),
                               (7, "speech"), (3, "quiet")])
    words = [W(s, e) for s, e in (speech[0], speech[2])]       # the middle sentence has no text: a skip
    ref, ref_speech = coverage.find_gaps(audio, words)
    report, info = tc.audit(tc.levels_of(audio), words)
    assert [(g.start, g.end) for g in report.gaps] == [(g.start, g.end) for g in ref]
    assert report.speech_seconds == pytest.approx(ref_speech)
    assert len(ref) == 1 and abs(ref[0].start - speech[1][0]) < 0.5 and abs(ref[0].end - speech[1][1]) < 0.5
    packed, _ = tc.audit(tc.unpack(tc.pack(tc.levels_of(audio))), words)
    assert [(round(g.start, 1), round(g.end, 1)) for g in packed.gaps] == [(round(g.start, 1), round(g.end, 1)) for g in ref]
    assert 0.5 < report.accounted_fraction < 0.8 and info["threshold"] < -20


def test_unknown_levels_short_gaps_and_quiet_stretches_are_not_reported():
    audio, speech = recording([(6, "speech"), (2, "speech"), (4, "quiet"), (6, "speech")])
    lv = tc.levels_of(audio)
    words = [W(*speech[0]), W(*speech[2])]                       # 2 s without text: shorter than 2.5 s
    report, _ = tc.audit(lv, words)
    assert report.gaps == []
    report, _ = tc.audit(lv, words, min_gap_s=1.5)
    assert len(report.gaps) == 1
    lv2 = lv.copy()
    lv2[: int(9 / tc.FRAME_S)] = np.nan                          # a resumed 2.3.1 transcript: the start not measured
    report, info = tc.audit(lv2, [W(*speech[2])], min_gap_s=1.5)
    assert report.gaps == [] and info["known_from"] == pytest.approx(9.0)
    report, info = tc.audit(np.full(50, np.nan), [])
    assert report.gaps == [] and info["threshold"] is None


def test_check_by_channel_with_speaker_labels_and_kept_numbers():
    a, sa = recording([(6, "speech"), (8, "quiet"), (5, "speech"), (5, "quiet")])
    b, sb = recording([(7, "quiet"), (6, "speech"), (11, "quiet")])
    segs = [{"start": sa[0][0], "end": sa[0][1], "text": "x", "ch": 0},       # channel 1: second turn skipped
            {"start": sb[0][0], "end": sb[0][1], "text": "y", "ch": 1}]
    levels = {"0": tc.levels_of(a), "1": tc.levels_of(b)}
    cov = tc.check(levels, segs, {"0": "Alice", "1": "Bob"})
    assert cov["checked"] and len(cov["gaps"]) == 1
    g = cov["gaps"][0]
    assert g["ch"] == 0 and g["speaker"] == "Alice" and abs(g["start"] - sa[1][0]) < 0.6 and g["state"] == "open"
    assert 0.6 < cov["accounted"] < 0.85 and set(cov["threshold"]) == {"0", "1"}
    g.update(state="used", used_text="hello", retry={"model": "M", "label": "M", "text": "hello"})
    cov2 = tc.check(levels, segs, {"0": "Alice", "1": "Bob"}, previous=cov)  # run again (after a resume)
    assert cov2["gaps"][0]["id"] == g["id"] and cov2["gaps"][0]["state"] == "used"
    assert cov2["gaps"][0]["retry"]["text"] == "hello" and cov2["next_id"] == cov["next_id"]
    segs.append({"start": sb[0][1] + 0.1, "end": sb[0][1] + 0.2, "text": "z", "ch": 1})
    cov3 = tc.check({"0": levels["0"]}, segs, {}, previous=cov2)  # channel 2 not measured this time
    assert [x["id"] for x in cov3["gaps"]] == [g["id"]]


def test_gap_line_wording_and_summary_line():
    rec = {"id": 1, "start": 12.0, "end": 17.0, "seconds": 5.0, "speaker": "", "state": "open", "retry": None}
    assert tc.note_text(rec) == "Not transcribed: 5.0 s of speech – listen"
    assert tc.note_text(dict(rec, speaker="Speaker 2")) == "Not transcribed: 5.0 s of speech (Speaker 2) – listen"
    none = dict(rec, retry={"model": "P", "label": "P", "none": True})
    assert tc.note_text(none).endswith("no model produced words here, listen") and tc.suggestion_text(none) == ""
    heard = dict(rec, retry={"model": "P", "label": "Parakeet", "text": "we agreed"})
    assert tc.suggestion_text(heard) == "Parakeet heard: “we agreed”"
    assert tc.suggestion_text(dict(heard, state="dismissed")) == "" and tc.suggestion_text(dict(heard, state="used")) == ""
    assert tc.file_note(rec) == "[Not transcribed: 5.0 s of speech – check the recording]"
    assert tc.file_note(rec, "00:00:12") == "[Not transcribed: 5.0 s of speech at 00:00:12 – check the recording]"
    cov = {"checked": True, "accounted": 0.961, "gaps": [dict(rec), dict(rec, state="used"), dict(rec, state="typed")]}
    assert tc.summary_line(cov) == ("speech-energy accounted for 96.1% · 1 gap marked Not transcribed · 1 gap "
                                    "filled with another model's text · 1 gap filled by hand")
    assert tc.summary_line({"checked": True, "accounted": 1.0, "gaps": []}).endswith("· no gaps")
    assert tc.summary_line(None) == "" and tc.summary_line({"checked": False}) == ""
    lines = tc.raw_lines(dict(cov, missing_s=5.0, speech_s=128.0, threshold={"mix": -41.2}, **{"from": 0.0}),
                         media.fmt_clock)
    assert "96.1%" in lines[0] and "-41.2 dBFS" in lines[0] and lines[1].startswith("Not transcribed [00:00:12")


def test_text_another_model_heard_is_trimmed_and_must_cover_the_gap():
    assert tc.trim_tail_overlap("we agreed to move the launch", "the launch is in March") == "we agreed to move"
    assert tc.trim_tail_overlap("我們同意了下個月", "下個月再談") == "我們同意了"
    assert tc.trim_tail_overlap("nothing shared", "at all") == "nothing shared"
    assert postproc.trim_overlap("glad to welcome his gospel.", "His gospel. It is obvious") == "It is obvious"
    rec = {"start": 10.0, "end": 16.0}
    assert tc.covers_gap([{"start": 9.0, "end": 17.0}], rec)
    assert not tc.covers_gap([{"start": 9.0, "end": 11.0}], rec)    # words only in the extra second
    assert not tc.covers_gap([], rec)
    assert tc.retry_window({"start": 0.4, "end": 5.0}, 5.5) == (0.0, 5.5)


@pytest.mark.parametrize("bad", [None, [], {"gaps": "x"}, {"gaps": [{"id": "1", "start": 1, "end": 2}]}])
def test_loaded_check_fields_are_checked(bad):
    out = tc.clean_loaded(bad)
    assert out is None or out["gaps"] == []


def test_loaded_check_keeps_good_fields_only():
    cov = tc.clean_loaded({"checked": True, "accounted": 7, "speech_s": -1, "threshold": {"mix": -40, "x": -3, "1": 9},
                           "gaps": [{"id": 3, "start": 5, "end": 9, "ch": 99, "speaker": "S" * 100, "state": "hack",
                                     "retry": {"label": "M", "text": 42}},
                                    {"id": 4, "start": 9, "end": 5}, "junk",
                                    {"id": 5, "start": 20, "end": 25, "state": "used", "used_text": "hi",
                                     "retry": {"model": "M", "label": "M", "text": "hi", "start": "x"}}]})
    assert [g["id"] for g in cov["gaps"]] == [3, 5] and cov["next_id"] == 6
    g = cov["gaps"][0]
    assert g["ch"] is None and g["speaker"] == "" and g["state"] == "open" and g["retry"] is None
    assert cov["accounted"] == 1.0 and cov["speech_s"] == 0.0 and cov["threshold"] == {"mix": -40.0}
    assert cov["gaps"][1]["retry"] == {"model": "M", "label": "M", "text": "hi"}
    good = tc.to_text(np.array([-20.0, np.nan]))
    assert set(tc.clean_levels({"mix": good, "9": good, "x": good, "0": "!!", "1": 5})) == {"mix"}
    assert tc.clean_plan({"mode": "split", "use": [0, 1], "labels": {"0": "A"}})["labels"] == {"0": "A", "1": "Speaker 2"}
    assert tc.clean_plan({"mode": "split", "use": [0]}) is None and tc.clean_plan({"mode": "evil"}) is None
    assert tc.clean_plan({"mode": "one", "channel": 1})["channel"] == 1
    blocks = tc.clean_blocks([{"start": 1, "end": 2, "text": "a"}, {"flag": "gap", "start": 5, "end": 9, "gap": {"id": 3}},
                              {"flag": "gap", "start": 5, "end": 9, "text": "", "gap": {"id": 3, "start": 5, "end": 9,
                                                                                         "state": "dismissed"}}], cov)
    assert len(blocks) == 2 and blocks[1]["gap"]["state"] == "dismissed" and blocks[1]["text"].startswith("Not transcribed")


# ================================================================== channels
def test_channel_count_from_ffmpeg_descriptions():
    assert [chmod.channel_count(d) for d in ("mono", "stereo", "5.1(side)", "4 channels", "quad", "", "weird")] == \
        [1, 2, 6, 4, 4, 0, 0]


def _two(a, b):
    return [np.stack([a, b], 1)]


def test_compare_channels():
    x = speechy(12) + room(12)
    other = speechy(12, seed=9) + room(12, seed=8)
    same = chmod.analyse(_two(x, x))[(0, 1)]
    assert same["same"] and not same["inverted"]
    assert chmod.analyse(_two(x, 0.3 * x))[(0, 1)]["same"]             # any level
    inv = chmod.analyse(_two(x, -x))[(0, 1)]
    assert inv["same"] and inv["inverted"]                              # upside down
    diff = chmod.analyse(_two(x, other))[(0, 1)]
    assert not diff["same"] and diff["residual_db"] > -3
    noisy = chmod.analyse(_two(x, x + room(12, level_db=-35, seed=5)))[(0, 1)]
    assert not noisy["same"]                                            # extra sound on one channel: not a copy
    silent = chmod.analyse(_two(room(12, -80), room(12, -80, seed=2)))[(0, 1)]
    assert silent["silent"] and not silent["same"]                      # silence proves nothing
    d = int(0.012 * SR)
    near = np.concatenate([np.zeros(d, np.float32), x[:-d]]) * 0.6 + room(12, -45, seed=3)
    rm = chmod.analyse(_two(x, near))[(0, 1)]
    assert not rm["same"] and rm["loudness_corr"] >= chmod.SAME_ROOM_CORR  # two microphones in one room


def test_channel_plans():
    x = speechy(12) + room(12)
    y = speechy(12, seed=7) + room(12, seed=6)
    pairs = chmod.analyse([np.stack([x, x], 1)])
    p = chmod.plan(2, pairs, "split")
    assert p["mode"] == "one" and p["channel"] == 0 and "same audio" in p["warn"]
    assert chmod.plan(2, pairs, "split", dedupe=False)["mode"] == "split"
    assert chmod.plan(2, pairs, "average")["mode"] == "normal"          # identical copies average to themselves
    inv = chmod.analyse([np.stack([x, -x], 1)])
    assert chmod.plan(2, inv, "average") == {"mode": "one", "channel": 0, "notes": pytest.approx(
        chmod.plan(2, inv, "average")["notes"]), "warn": ""}
    assert chmod.plan(2, inv, "average", dedupe=False)["mode"] == "normal"
    three = chmod.analyse([np.stack([x, y, -x], 1)])
    assert chmod.plan(3, three, "average") == dict(chmod.plan(3, three, "average"), mode="mix", use=[0, 1])
    sp = chmod.plan(3, three, "split")
    assert sp["mode"] == "split" and sp["use"] == [0, 1] and sp["labels"] == {"0": "Speaker 1", "1": "Speaker 2"}
    h = len(x) // 2                                                     # a call: one talks, then the other
    call = np.stack([np.concatenate([x[:h], room(12)[h:]]), np.concatenate([room(12, seed=4)[:h], y[h:]])], 1)
    two = chmod.plan(2, chmod.analyse([call]), "split")
    assert two["use"] == [0, 1] and two["warn"] == "" and "(left)" in two["notes"][0]
    mono = chmod.plan(1, {}, "split")
    assert mono["mode"] == "normal" and "one channel" in mono["warn"]
    assert chmod.plan(2, pairs, "left")["mode"] == "normal"


def test_decode_commands_pick_channels(monkeypatch):
    calls = []

    class P:
        returncode, stdout, stderr = 0, np.zeros(8, np.float32).tobytes(), b""
    monkeypatch.setattr(media, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(media.subprocess, "run", lambda cmd, **k: calls.append(cmd) or P())
    media.decode("a.wav", 0, 0, None, "split", "light", channels=[1])
    af = calls[-1][calls[-1].index("-af") + 1]
    assert af.startswith("pan=mono|c0=c1,highpass")
    media.decode("a.wav", 0, 0, None, "average", "off", channels=[0, 2])
    assert calls[-1][calls[-1].index("-af") + 1] == "pan=mono|c0=0.5*c0+0.5*c2"
    media.decode("a.wav", 0, 0, None, "split", "off")                   # mono file: no pan, ffmpeg mixes down
    assert "-af" not in calls[-1]
    arr = media.decode_channels("a.wav", 1, 2, 30.0, 10.0)
    assert arr.shape == (4, 2) and calls[-1][calls[-1].index("-ac") + 1] == "2" and "0:a:1" in calls[-1]


def test_slices_cut_at_a_quiet_moment_and_excerpts():
    lv = np.full(9000, -20.0)                                           # 900 s of speech ...
    lv[2500] = -70.0                                                    # ... with one quiet frame at 250 s
    cuts = chmod.slice_points(lv, 0.0, 900.0, 300.0)
    assert cuts[0] == (0.0, pytest.approx(250.05)) and cuts[-1][1] == 900.0
    assert all(isinstance(a, float) for c in cuts for a in c)
    assert all(b - a <= 360 for a, b in cuts) and all(c[1] == d[0] for c, d in zip(cuts, cuts[1:]))
    assert chmod.slice_points(lv[:600], 100.0, 160.0) == [(100.0, 160.0)]
    assert chmod.excerpt_times(20) == [(0.0, 20.0)] and len(chmod.excerpt_times(600)) == 3


# ================================================================== engines
class _Word:
    def __init__(self, start, end, word):
        self.start, self.end, self.word = start, end, word


def test_whisper_line_across_a_long_silence_is_split_with_word_times():
    words = [_Word(0.0, 0.5, " It"), _Word(0.5, 1.0, " was"), _Word(1.0, 1.4, " late"),
             _Word(9.0, 9.5, " Then"), _Word(9.5, 10.0, " we"), _Word(10.0, 10.5, " left.")]
    parts = engines.split_at_silences(words, [[100.0, 102.0], [108.5, 110.5]], 100.0)
    assert [p[0] for p in parts] == ["It was late", "Then we left."]
    assert parts[1][1][0] == [109.0, 109.5]
    assert engines.split_at_silences(words, [[100.0, 110.5]], 100.0) is None
    assert engines.split_at_silences(None, [[100.0, 102.0], [108.5, 110.5]], 100.0) is None


class _Res:
    def __init__(self, text="hello there", ts=(0.0, 0.4), toks=("hello", " there"), durs=(), event="<|Speech|>"):
        self.text, self.timestamps, self.tokens, self.durations = text, list(ts), list(toks), list(durs)
        self.lang, self.emotion, self.event = "<|en|>", "", event


def test_token_times_from_other_models():
    assert engines.token_spans(_Res(), 10.0, 2.0) == [[10.0, 10.4], [10.4, 10.7]]
    assert engines.token_spans(_Res(durs=(0.2, 0.3)), 10.0, 2.0) == [[10.0, 10.2], [10.4, 10.7]]
    assert engines.token_spans(_Res(ts=(0.0,)), 0.0, 2.0) == []          # times do not match the tokens


class _Seg:
    def __init__(self, start, end, text, nsp=0.05, lp=-0.3):
        self.start, self.end, self.text, self.no_speech_prob, self.avg_logprob = start, end, text, nsp, lp
        self.compression_ratio, self.temperature, self.tokens, self.seek = 1.2, 0.0, [1, 2], 0


class _Info:
    language, language_probability, duration_after_vad = "en", 0.99, 5.0


class _FakeWhisper:
    def __init__(self, segs):
        self.segs, self.calls = segs, []
        self.model = type("M", (), {"is_multilingual": True})()
        self.hf_tokenizer = type("T", (), {"token_to_id": staticmethod(lambda t: 1)})()

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        return iter(self.segs), _Info()


def test_whisper_listens_to_a_gap_and_keeps_only_sure_text():
    eng = engines.WhisperEngine()
    eng.model = _FakeWhisper([_Seg(0.0, 3.0, "We agreed to move the launch."), _Seg(3.0, 9.0, "Thank", nsp=0.9),
                              _Seg(3.0, 30.0, "uh uh uh", lp=-2.0)])
    segs, notes = eng.recheck(np.zeros(7 * SR, np.float32), 40.0, "en", Settings(values={}), ["Novalite"])
    assert [s["text"] for s in segs] == ["We agreed to move the launch."] and segs[0]["start"] == 40.0
    assert len(notes) == 2 and "no_speech" in notes[0]["why"]
    kw = eng.model.calls[0]
    assert kw["vad_filter"] is False and kw["condition_on_previous_text"] is False and kw["hotwords"] == "Novalite"


def test_other_models_listen_to_a_gap():
    eng = engines.SherpaEngine("parakeet")
    eng._build = lambda lang: None
    eng._decode = lambda clip: _Res("we agreed to move the launch", ts=(0.5, 1.0, 1.4, 1.9, 2.2, 2.6),
                                     toks=("we", " agreed", " to", " move", " the", " launch"))
    segs, notes = eng.recheck(np.zeros(5 * SR, np.float32), 20.0, "en", Settings(values={}), [])
    assert segs[0]["start"] == 20.5 and segs[0]["words"][0] == [20.5, 21.0] and notes == []
    eng._decode = lambda clip: _Res("Yeah.", ts=(), toks=())
    assert eng.recheck(np.zeros(5 * SR, np.float32), 20.0, "en", Settings(values={}), [])[0] == []


# ================================================================== worker
class _Eng:
    """A recogniser that 'hears' a fixed line per channel piece."""
    kind = "whisper"

    def __init__(self):
        self.stats = {}

    def reset_stats(self):
        self.stats = {"speech_tokens": 0, "text_tokens": 0, "out_tokens": 0, "recog_s": 0.0}

    def transcribe(self, audio, offset, lang, s, hot, cancel, progress):
        ch = int(round(float(np.max(np.abs(audio))) * 10)) if len(audio) else 0
        end = offset + len(audio) / SR
        for k in range(0, 13):                                          # a line a minute, at 5 s (ch1) or 35 s (ch2)
            t = k * 60 + (5 if ch == 1 else 35)
            if not (offset <= t and t + 5 <= end):
                continue
            progress(t)
            yield {"start": t, "end": t + 5, "text": f"ch{ch} line {k}", "lang": "en", "flag": "", "raw": ""}
            if cancel.is_set():
                return


def _job(**over):
    s = dict(DEFAULTS)
    s.update({"advanced.stereo": "split", "advanced.normalise": False})
    job = {"path": "call.wav", "track": 0, "duration": 720.0, "language": "en", "lid": None, "candidates": {},
           "model": {"kind": "whisper", "folder": "x", "name": "Fake", "languages": ["en"]}, "settings": s,
           "hotwords": [], "channels_n": 2}
    job.update(over)
    return job


def test_split_job_sends_text_in_time_order_with_speakers_and_levels(monkeypatch):
    from sot import worker
    monkeypatch.setattr(media, "decode", lambda path, tr, start, dur, st, nr, channels=None: np.full(
        int(min(dur or 1e9, 720.0 - start) * SR), 0.1 * (channels[0] + 1), np.float32))
    monkeypatch.setattr(media, "decode_channels", lambda path, tr, n, a, d: np.stack(
        [speechy(d, seed=1), speechy(d, seed=2)], 1))
    monkeypatch.setattr(worker, "_engine", lambda engines_, m, t, c, lang="auto": (_Eng(), 0.0))
    out = []
    stats = worker.run_job(_job(), {}, lambda *m: out.append(m), threading.Event())
    plan = next(m[1] for m in out if m[0] == "channels")
    assert plan["mode"] == "split" and plan["labels"] == {"0": "Speaker 1", "1": "Speaker 2"}
    segs = [m[1] for m in out if m[0] == "segment"]
    assert [s["start"] for s in segs] == sorted(s["start"] for s in segs) and len(segs) == 24
    assert {(s["ch"], s["spk"]) for s in segs} == {(0, "S1"), (1, "S2")} and plan["ids"] == {"0": "S1", "1": "S2"}
    assert not any("speaker" in s for s in segs)               # 2.4.1: ids, named by the window
    assert {m[1] for m in out if m[0] == "levels"} == {"0", "1"}
    assert any(m[0] == "raw" and "Word timestamps on" in m[1] for m in out)
    assert stats["channels"]["mode"] == "split" and not stats["cancelled"]


def test_split_job_stopped_mid_slice_resumes_from_that_slice(monkeypatch):
    from sot import worker
    monkeypatch.setattr(media, "decode", lambda path, tr, start, dur, st, nr, channels=None: np.full(
        int(min(dur or 1e9, 720.0 - start) * SR), 0.1 * (channels[0] + 1), np.float32))
    monkeypatch.setattr(worker, "_engine", lambda engines_, m, t, c, lang="auto": (_Eng(), 0.0))
    cancel = threading.Event()
    out = []

    def emit(*m):
        out.append(m)
        if m[0] == "segment" and m[1]["start"] > 300:                  # stop during the second slice
            cancel.set()
    plan = {"mode": "split", "use": [0, 1], "labels": {"0": "A", "1": "B"}, "notes": [], "warn": ""}
    stats = worker.run_job(_job(channels=plan), {}, emit, cancel)
    segs = [m[1] for m in out if m[0] == "segment"]
    # slices: 0-180.05, 180.05-360.1, 360.1-540.15, 540.15-720. Stop is pressed while the second slice's text is sent;
    # that slice is complete, so the job stops in the third: its text is dropped and Resume starts at 360.1 s.
    assert stats["cancelled"] and stats["stopped_at"] == pytest.approx(360.1, abs=0.01)
    assert all(s["end"] <= stats["stopped_at"] for s in segs) and len(segs) == 12
    assert not any(m[0] == "channels" for m in out)                 # a resumed plan is not worked out again


def test_gap_job_listens_to_each_gap_on_its_channel(monkeypatch):
    from sot import worker
    calls = []
    monkeypatch.setattr(media, "decode", lambda path, tr, start, dur, st, nr, channels=None: calls.append(
        (round(start, 1), round(dur, 1), channels)) or np.ones(int(dur * SR), np.float32) * 0.1)

    class E(_Eng):
        def recheck(self, clip, offset, lang, s, hot):
            return [{"start": offset + 1, "end": offset + 4, "text": "heard", "lang": "en", "flag": "", "raw": ""}], []
    monkeypatch.setattr(worker, "_engine", lambda engines_, m, t, c, lang="auto": (E(), 0.5))
    engs = {"x": 1}
    out = []
    job = _job(type="gaps", unload_first=True, gaps=[{"id": 3, "ch": 1, "a": 11.0, "b": 18.0},
                                                     {"id": 7, "ch": None, "a": 40.0, "b": 46.0}],
               channels={"mode": "one", "channel": 0})
    st = worker.run_gaps(job, engs, lambda *m: out.append(m), threading.Event())
    assert engs == {} and calls == [(11.0, 7.0, [1]), (40.0, 6.0, [0])]
    assert [m[1] for m in out if m[0] == "suggest"] == [3, 7] and st["checked"] == 2 and st["total"] == 2


# ================================================================== paragraphs and exports
def test_paragraphs_break_at_a_new_speaker_and_at_gaps():
    """2.4.1: channel speakers use 2.4.0's speaker ids; the name is drawn as a label, never typed into the text."""
    segs = [{"start": 0, "end": 2, "text": "Hello.", "spk": "S1"},
            {"start": 2.3, "end": 3, "text": "Hi.", "spk": "S2"},
            {"start": 3.2, "end": 4, "text": "How are you?", "spk": "S2"}]
    paras = postproc.paragraphs(segs)
    assert [p["text"] for p in paras] == ["Hello.", "Hi. How are you?"] and [p["spk"] for p in paras] == ["S1", "S2"]
    assert paras[1]["subs"][1]["c0"] == len("Hi. ")
    plain = [{"start": 0, "end": 2, "text": "a"}, {"start": 3, "end": 4, "text": "b"}]
    assert len(postproc.paragraphs(plain, pause=5)) == 1 and len(postproc.paragraphs(plain, pause=5, breaks=[2.4])) == 2
    sb = postproc.segment_blocks(segs[:1])
    assert sb[0]["text"] == "Hello." and sb[0]["subs"][0]["c0"] == 0


GAP = {"id": 0, "start": 12.0, "end": 17.0, "seconds": 5.0, "ratio": 0.9, "ch": 1, "speaker": "Speaker 2", "spk": "S2",
       "state": "open", "retry": {"model": "P", "label": "P", "text": "not used"}, "used_text": ""}
BLOCKS = [{"start": 1.0, "end": 9.0, "text": "First.", "spk": "S1"},
          {"start": 12.0, "end": 17.0, "text": tc.note_text(GAP), "flag": "gap", "gap": GAP},
          {"start": 20.0, "end": 24.0, "text": "Took the text.", "spk": "S2", "source": "Parakeet"}]


@pytest.mark.parametrize("fmt", list(exporters.FORMATS))
def test_exports_mark_gaps_or_leave_them_out(tmp_path, fmt):
    p = str(tmp_path / f"t{exporters.FORMATS[fmt][1]}")
    meta = {"file": "call.wav", "duration": 30, "language": "en", "check_line": "speech-energy accounted for 88.0%",
            "check": {"checked": True, "gaps": [{"start": 12.0}]}, "speakers": {"S1": "Speaker 1", "S2": "Speaker 2"}}
    exporters.write(fmt, p, BLOCKS, meta, Settings(values={}))
    if fmt == "docx":
        from docx import Document
        text = "\n".join(par.text for par in Document(p).paragraphs) + "\n".join(
            c.text for t in Document(p).tables for r in t.rows for c in r.cells)
    else:
        text = open(p, encoding="utf-8-sig").read()
    note = "[Not transcribed: 5.0 s of speech (Speaker 2) – check the recording]"
    if fmt in ("txt_times", "md", "docx"):
        assert note in text and "88.0%" in text and "not used" not in text
    elif fmt == "txt_plain":
        assert "[Not transcribed: 5.0 s of speech (Speaker 2) at 00:00:12" in text
    elif fmt == "json":
        d = json.loads(text)
        assert len(d["segments"]) == 2 and d["transcript_check"]["checked"]
        assert d["segments"][1]["source"] == "Parakeet" and d["segments"][0]["speaker"] == "Speaker 1"
        assert d["speakers"] == [{"id": "S1", "name": "Speaker 1"}, {"id": "S2", "name": "Speaker 2"}]
    else:
        assert "Not transcribed" not in text and "Took the text" in text
    if fmt in ("txt_times", "txt_plain", "md", "docx", "srt", "csv"):
        assert "Speaker 2" in text.replace("**", "") and "Speaker 1" in text   # 2.4.0's names in every format


# ================================================================== the window
def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_gap_line_in_the_editor_use_dismiss_undo_and_typing():
    _app()
    from sot.ui.transcript import TranscriptEdit
    e = TranscriptEdit()
    g = dict(GAP, speaker="", ch=None, spk=None, retry={"model": "Parakeet", "label": "Parakeet", "text": "we agreed"})
    e.set_blocks([{"start": 1.0, "end": 9.0, "text": "First."}, {"start": 12.0, "end": 17.0, "text": "", "flag": "gap",
                                                              "gap": g}, {"start": 20.0, "end": 24.0, "text": "Last."}])
    blk = e.document().findBlockByNumber(1)
    hrefs = []
    it = blk.begin()
    while not it.atEnd():
        f = it.fragment()
        if f.charFormat().isAnchor():
            hrefs.append(f.charFormat().anchorHref())
        it += 1
    assert hrefs == ["t:12.000", "t:12.000", "use:0", "dismiss:0"]
    b = e.blocks()[1]
    assert b["flag"] == "gap" and b["gap"]["state"] == "open" and b["text"] == "Not transcribed: 5.0 s of speech – listen"
    assert [s["flag"] for s in e.sentences()] == ["", "gap", ""]
    e.dismiss_gap(0)
    assert e.blocks()[1]["gap"]["state"] == "dismissed" and "we agreed" not in e.toPlainText()
    e.undo()
    assert e.blocks()[1]["gap"]["state"] == "open" and "we agreed" in e.toPlainText()
    e.use_gap(0, "we agreed", "Parakeet")
    assert e.blocks()[1] == {"start": 12.0, "end": 17.0, "lang": "", "text": "we agreed", "flag": "", "source": "Parakeet",
                             "gap_used": 0}
    e.undo()
    assert e.blocks()[1]["flag"] == "gap"
    assert e.update_gap(dict(g, retry={"model": "M", "label": "M", "none": True}))  # unchanged line: redrawn
    assert "no model produced words" in e.toPlainText()
    from PySide6.QtGui import QTextCursor
    c = QTextCursor(e.document().findBlockByNumber(1))
    c.movePosition(QTextCursor.EndOfBlock)
    c.insertText(" Then we left.")                               # the user types what they heard
    b = e.blocks()[1]
    assert b["flag"] == "" and b["text"] == "Then we left." and b["gap_typed"] == 0
    assert not e.update_gap(dict(g))                             # the user's line is not redrawn


def _window(tmp_path, **over):
    _app()
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from sot.modelmgr import ModelManager
    from sot.ui import mainwindow as MW
    from sot.worker import Worker
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))  # the recording is not there: no media
    s = Settings(path=str(tmp_path / "settings.json"))
    for k, v in dict({"transcription.download_folder": str(tmp_path / "models"), "general.first_run_done": True,
                      "output.autosave": "off", "general.notify": False}, **over).items():
        s.set(k, v)
    mgr = ModelManager(s)
    mgr.scan()
    win = MW.MainWindow(s, mgr, Worker(str(tmp_path / "data")), os.path.join(ROOT, "app", "app.ico"))
    sent = []
    win.worker.submit = lambda job: sent.append(job)
    win.worker.alive = lambda: True
    win.player.play = lambda t=None: None
    return win, sent


def _run(win, events, duration=40.0, plan=None):
    info = {"path": "/x/call.wav", "duration": duration, "audio": [{"channels": "stereo"}], "size": 1}
    win.info = info
    job = {"model": {"key": "whisper-small", "name": "Whisper small", "kind": "whisper", "folder": "x"},
           "channels": plan}
    win._launch(info, job, None, "en", "en")
    for ev in events:
        win._event(ev)


def test_window_marks_a_skipped_sentence_and_offers_another_models_text(tmp_path):
    from sot.modelmgr import ModelInfo  # noqa: F401  (the window asks the manager; stubbed below)
    win, sent = _window(tmp_path)
    audio, speech = recording([(2, "quiet"), (8, "speech"), (1.5, "quiet"), (6, "speech"), (2, "quiet"),
                               (8, "speech"), (12.5, "quiet")])
    lv = tc.levels_of(audio)
    other = type("M", (), {"key": "parakeet", "name": "Parakeet", "kind": "parakeet", "folder": "p", "short": "p",
                           "languages": ["en"]})()
    win._retry_model = lambda used, lang: (other, False)
    segs = [("segment", {"start": s, "end": e, "text": t, "lang": "en", "flag": "", "raw": ""})
            for (s, e), t in ((speech[0], "First sentence."), (speech[2], "Third sentence."))]
    _run(win, [("channels", {"mode": "normal", "notes": [], "warn": ""}), ("levels", "mix", 0.0, tc.pack(lv))] + segs +
         [("done", {"model": {"key": "whisper-small", "name": "Whisper small"}, "language": "en", "cancelled": False,
                    "speech_s": 22.0})])
    assert win.job and win.job["phase"] == "gaps" and sent[-1]["type"] == "gaps"
    gap_job = sent[-1]
    assert gap_job["model"]["key"] == "parakeet" and len(gap_job["gaps"]) == 1
    g = gap_job["gaps"][0]
    assert abs(g["a"] - (speech[1][0] - 1)) < 0.7 and abs(g["b"] - (speech[1][1] + 1)) < 0.7
    assert "Not transcribed: " in win.editor.toPlainText() and win.editor.isReadOnly()
    win._event(("suggest", g["id"], {"segments": [{"start": g["a"] + 1, "end": g["b"] - 1, "text": "Second sentence.",
                                                   "lang": "en", "flag": "", "raw": ""}], "notes": []}))
    assert "Parakeet heard: “Second sentence.”" in win.editor.toPlainText()
    win._event(("done", {"type": "gaps", "checked": 1, "total": 1, "load_s": 1.0, "recheck_s": 2.0}))
    assert win.job is None and not win.editor.isReadOnly() and not win.editor.document().isModified()
    assert "Speech-energy accounted for" in win.stats_label.text() and "1 gap marked Not transcribed" in win.stage_label.text()
    raw = win.raw.toPlainText()
    assert "Transcript check: speech-energy accounted for" in raw and "Parakeet heard: \"Second sentence.\"" in raw
    from PySide6.QtGui import QTextCursor
    win.editor.moveCursor(QTextCursor.Start)
    win.unsure_line(1)                                            # F8
    assert win.editor.gap_at_cursor() and "Gap 1 of 1" in win.stage_label.text()
    win.a_use_gap.trigger()                                       # Edit > Use Suggested Text (Ctrl+Shift+U)
    assert [b["text"] for b in win.editor.blocks()] == ["First sentence.", "Second sentence.", "Third sentence."]
    assert win.editor.document().isModified() and win.coverage["gaps"][0]["state"] == "used"
    assert win._summary_input()[0]["text"].startswith("First sentence.")
    written = dict(win.export(["json", "txt_times"], str(tmp_path / "out"), "{name}"))
    d = json.load(open(written["json"], encoding="utf-8"))
    assert d["transcript_check"]["gaps"][0]["state"] == "used" and d["segments"][1]["source"] == "Parakeet"
    assert "1 gap filled with another model's text" in open(written["txt_times"], encoding="utf-8").read()
    win.session_path = str(tmp_path / "t.sot.json")
    assert win.save_session()
    win2, _ = _window(tmp_path / "b")
    win2.open_path = lambda *a, **k: True
    win2.info = win.info
    win2.open_session(win.session_path)
    assert [b["text"] for b in win2.editor.blocks()] == [b["text"] for b in win.editor.blocks()]
    assert win2.coverage["gaps"][0]["state"] == "used" and len(win2.levels["mix"]) == len(lv)


def test_a_used_gap_of_a_channel_speaker_gets_its_label():
    _app()
    from sot.ui.transcript import TranscriptEdit
    e = TranscriptEdit()
    e.speaker_names, e.speaker_order = {"S2": "Bob"}, ["S2"]
    g = dict(GAP, retry={"model": "Parakeet", "label": "Parakeet", "text": "we agreed"})
    e.set_blocks([{"start": 12.0, "end": 17.0, "text": "", "flag": "gap", "gap": g}])
    assert "(Speaker 2)" in e.toPlainText()
    e.use_gap(0, "we agreed", "Parakeet")
    assert "Bob:" in e.toPlainText()
    b = e.blocks()[0]
    assert b["text"] == "we agreed" and b["spk"] == "S2" and b["source"] == "Parakeet"


def test_window_with_each_channel_a_speaker_rename_and_no_other_model(tmp_path):
    """2.4.1: the channel speakers become 2.4.0 speakers (S1, S2) with labels drawn in the transcript, names in the
    Speakers panel's list, renaming and merging as for identified speakers, and their gap lines follow a rename."""
    win, sent = _window(tmp_path, **{"advanced.stereo": "split"})
    a, sa = recording([(6, "speech"), (10, "quiet")])
    b, sb = recording([(7, "quiet"), (6, "speech"), (3, "quiet")])
    win._retry_model = lambda used, lang: (None, False)
    plan = {"mode": "split", "use": [0, 1], "labels": {"0": "Speaker 1", "1": "Speaker 2"},
            "ids": {"0": "S1", "1": "S2"}, "notes": ["n"], "warn": ""}
    _run(win, [("channels", plan), ("levels", "0", 0.0, tc.pack(tc.levels_of(a))),
               ("levels", "1", 0.0, tc.pack(tc.levels_of(b))),
               ("segment", {"start": sa[0][0], "end": sa[0][1], "text": "Hello.", "ch": 0, "spk": "S1",
                            "lang": "en", "flag": "", "raw": ""}),
               ("segment", {"start": sb[0][0], "end": sb[0][1], "text": "Hi there.", "ch": 1, "spk": "S2",
                            "lang": "en", "flag": "", "raw": ""}),
               ("done", {"model": {"key": "w"}, "language": "en", "cancelled": False, "speech_s": 12.0,
                         "channels": plan})], duration=16.0, plan=None)
    assert win.job is None and not [j for j in sent if j.get("type") == "gaps"]  # no gaps: no second phase
    blocks = win.editor.blocks()
    assert [(b["text"], b.get("spk")) for b in blocks] == [("Hello.", "S1"), ("Hi there.", "S2")]
    shown = [win.editor.document().findBlockByNumber(i).text() for i in range(2)]
    assert "Speaker 1:" in shown[0] and "Speaker 2:" in shown[1]          # the labels the user sees
    assert win.speaker_names() == {"S1": "Speaker 1", "S2": "Speaker 2"} and win.speaker_run.get("channels")
    assert win.job_meta["channels"]["mode"] == "split" and win.a_rename_spk.isEnabled()
    win.rename_speaker("S1", "Alice")
    assert "Alice:" in win.editor.document().findBlockByNumber(0).text()
    assert [b["text"] for b in win.editor.blocks()] == ["Hello.", "Hi there."]    # the text never holds the name
    assert win.stats["channels_note"].startswith("Each channel a speaker")
    seg_rows = win.segment_blocks(win.editor.blocks())
    assert seg_rows[0]["text"] == "Hello." and seg_rows[0]["spk"] == "S1"
    # a gap of channel 2 follows renames and merges
    win.coverage = {"checked": True, "accounted": 0.9, "speech_s": 12.0, "missing_s": 1.0,
                    "gaps": [dict(GAP, id=5, spk="S2", speaker="Speaker 2", retry=None)]}
    win.rename_speaker("S2", "Bob")
    assert win.coverage["gaps"][0]["speaker"] == "Bob" and win._check_public()["gaps"][0]["speaker"] == "Bob"
    saved = win._speakers_for_session()
    assert saved == {"S1": {"name": "Alice", "channel": 0}, "S2": {"name": "Bob", "channel": 1}}
    from sot.ui.speakerui import detail_text
    assert detail_text(dict(win.speakers["S2"], id="S2")) == "Channel 2 of the recording"
    win.settings.set("speakers.show_panel", True)
    win.refresh_speaker_panel()
    assert win.spk_panel.identify_btn.text() == "Identify by voice…"
    win._merge("S1", "S2")
    assert win.coverage["gaps"][0]["spk"] == "S1" and set(win.speakers) == {"S1"}
    win._speakers_from_session({"speakers": dict(saved, S3={"name": "X", "channel": True})})
    assert win.speakers["S2"]["channel"] == 1 and "channel" not in win.speakers["S3"]


def test_channel_speakers_take_the_left_name_with_the_recorders_tag(tmp_path):
    """With Voice Recorder Pro's channel tag (left = microphone), the left channel is named as in Options >
    Speakers ("Me"); a fresh start forgets the speakers of the transcript before (2.4.1 fix)."""
    win, sent = _window(tmp_path, **{"advanced.stereo": "split", "speakers.left_name": "Roger"})
    win.info = {"path": "/x/call.mp3", "duration": 20.0, "audio": [{"channels": "stereo"}],
                "tags": {"VRP_CHANNELS": "L=microphone R=computer audio"}}
    win._channel_speakers({"mode": "split", "use": [0, 1], "ids": {"0": "S1", "1": "S2"},
                           "labels": {"0": "Speaker 1", "1": "Speaker 2"}})
    assert win.speaker_names() == {"S1": "Roger", "S2": "Speaker 2"}
    # a fresh start (Transcribe, Start Again, the next file in the queue) forgets the speakers before it
    win.plan = lambda: (None, "en", None, None)          # Automatic: no fixed model
    win.manager.candidates = lambda code: []
    launched = []
    win._launch = lambda *a, **k: launched.append(a) or True
    win._start(win.info)
    assert launched and win.speakers == {} and win.editor.speaker_names == {}


def test_options_transcript_check_and_channel_controls(tmp_path, monkeypatch):
    _app()
    from sot.modelmgr import ModelManager
    from sot.ui import options as O
    s = Settings(path=str(tmp_path / "settings.json"))
    s.set("transcription.download_folder", str(tmp_path / "dl"))
    mgr = ModelManager(s)
    mgr.scan()
    dlg = O.OptionsDialog(None, s, mgr, 4)
    adv = next(t for t in dlg.findChildren(O.AdvancedTab))
    combo = adv.inputs["advanced.stereo"][1]
    assert [combo.itemData(i) for i in range(combo.count())] == ["average", "left", "right", "split"]
    assert adv.inputs["advanced.coverage_retry"][1].isEnabled()
    adv.inputs["advanced.coverage_check"][1].setChecked(False)
    assert not adv.inputs["advanced.coverage_retry"][1].isEnabled() and not adv.inputs["advanced.coverage_min_s"][1].isEnabled()
    assert adv.labels["advanced.coverage_check"].font().bold()   # differs from the default: shown in bold
    combo.setCurrentIndex(3)
    adv.collect(s)
    assert s.get("advanced.stereo") == "split" and s.get("advanced.coverage_check") is False


def test_gap_line_colours_readable_and_apart_from_unsure_lines():
    """All text on the blue gap line has at least 4.5:1 in light and dark themes, also under protan and deutan
    simulation (Machado 2009). The tints of gap lines and unsure (amber) lines differ by CIEDE2000 >= 24 under the
    simulations; that is below the 40 asked for colour pairs that carry meaning, so the gap line also says what it
    is in bold words ("Not transcribed:") and never relies on its colour."""
    from sot.ui.transcript import AMBER, GAP_TINT, LINK_DARK, LINK_LIGHT
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import colourmath as cm
    hexc = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]
    for bg, text, link in (((255, 255, 255), (0, 0, 0), hexc(LINK_LIGHT)), ((240, 240, 240), (0, 0, 0), hexc(LINK_LIGHT)),
                           ((30, 30, 30), (220, 220, 220), hexc(LINK_DARK)), ((45, 45, 45), (220, 220, 220), hexc(LINK_DARK))):
        gap, amber = cm.over(GAP_TINT, bg), cm.over(AMBER, bg)
        for m in (None, cm.PROTAN, cm.DEUTAN):
            g = cm.sim(gap, m)
            assert cm.contrast(cm.sim(text, m), g) >= 4.5 and cm.contrast(cm.sim(link, m), g) >= 4.5, (bg, m)
            assert cm.de2000(cm.lab(g), cm.lab(cm.sim(amber, m))) >= 24, (bg, m)
