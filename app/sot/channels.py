"""Channels (version 2.3.2): each channel a speaker, and duplicate channels. Pure: no window, files or network.

Call recorders and many interview set-ups put each person on their own channel. "Each channel is a speaker"
(Options > Advanced > Audio > Channels) transcribes every channel on its own and labels its text Speaker 1,
Speaker 2 ..., which gives speaker labels with no speaker-recognition model.

Many recorders also write one microphone to both channels. Transcribing both would do the work twice and print
every sentence twice, so before splitting the program compares a few seconds of each channel, taken from three
places in the recording. Two channels are the same audio when one is a scaled copy of the other: after taking away
the best-fitting copy (any level, either polarity), less than 1/10,000 of the energy (-40 dB) is left. A copy
upside down (inverted polarity) counts too; it sounds the same. With "Average all channels", an upside-down copy
would cancel the other out (the average is silence), so the program then uses one channel instead.

Two microphones in the same room both hear everyone: they are not copies (each hears the room differently), so
both are kept, but their loudness rises and falls together. When the 100-ms loudness of two kept channels
correlates at 0.8 or more, the program says that splitting may not separate the speakers.

Silence proves nothing: two channels that are both silent in every excerpt are kept.

The idea of checking for duplicate channels before a split, and the residual test (least-squares copy, either
polarity), follow nbtranscribe 3.0.1 (github.com/ghthbl/nbtranscribe, Apache-2.0), media/audio.py; this code is
written for this program.
"""
import math
import re

import numpy as np

SR = 16000
SILENT_DBFS = -60.0          # an excerpt quieter than this tells nothing about a channel
SAME_RESIDUAL_DB = -40.0     # less than this left after removing the best copy: the same audio
SAME_ROOM_CORR = 0.8         # 100-ms loudness correlation at or above this: both channels hear the same voices
EXCERPT_S = 10.0
EXCERPT_AT = (0.15, 0.5, 0.85)
MAX_CHANNELS = 8

_LAYOUTS = {"mono": 1, "stereo": 2, "2.1": 3, "3.0": 3, "3.0(back)": 3, "3.1": 4, "4.0": 4, "quad": 4,
            "quad(side)": 4, "4.1": 5, "5.0": 5, "5.0(side)": 5, "5.1": 6, "5.1(side)": 6, "6.0": 6,
            "6.0(front)": 6, "hexagonal": 6, "6.1": 7, "6.1(back)": 7, "6.1(front)": 7, "7.0": 7, "7.0(front)": 7,
            "7.1": 8, "7.1(wide)": 8, "7.1(wide-side)": 8, "octagonal": 8, "downmix": 2}


def channel_count(desc):
    """Channels of a track from ffmpeg's description ('mono', 'stereo', '5.1(side)', '4 channels'); 0 if unknown."""
    d = (desc or "").strip().lower()
    m = re.match(r"(\d+)\s+channels?", d)
    if m:
        return int(m.group(1))
    return _LAYOUTS.get(d, 0)


def excerpt_times(duration, seconds=EXCERPT_S):
    """Where the excerpts are taken: three of 10 s across the recording, or the whole of a short one."""
    duration = float(duration or 0)
    if duration <= 3 * seconds:
        return [(0.0, duration or seconds)]
    return [(max(0.0, min(duration - seconds, f * duration - seconds / 2)), seconds) for f in EXCERPT_AT]


def _db(x):
    return 20.0 * math.log10(math.sqrt(float(np.mean(np.square(x, dtype=np.float64)))) + 1e-12)


def _residual_db(ref, other):
    """dB of what is left of `other` after removing the best-scaled copy of `ref` (scale may be negative)."""
    e = float(np.dot(ref, ref))
    tot = float(np.dot(other, other))
    if e <= 0 or tot <= 0:
        return 0.0, 1.0
    alpha = float(np.dot(ref, other)) / e
    res = float(np.sum(np.square(other - alpha * ref)))
    return 10.0 * math.log10(max(res / tot, 1e-20)), alpha


def _envelope(x):
    f = SR // 10
    n = len(x) // f
    if n == 0:
        return np.zeros(0)
    fr = x[: n * f].reshape(n, f).astype(np.float64)
    return 20.0 * np.log10(np.sqrt(np.mean(fr ** 2, axis=1)) + 1e-9)


def compare(a, b):
    """Two channels (concatenated excerpts, same length) -> {"silent", "residual_db", "inverted", "same",
    "loudness_corr"}."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    la, lb = _db(a), _db(b)
    out = {"silent": la < SILENT_DBFS and lb < SILENT_DBFS, "residual_db": 0.0, "inverted": False, "same": False,
           "loudness_corr": 0.0, "level_a": la, "level_b": lb}
    if out["silent"] or la < SILENT_DBFS or lb < SILENT_DBFS:
        return out  # both silent: inconclusive; one silent: different channels
    r1, alpha = _residual_db(a, b)
    r2, _ = _residual_db(b, a)
    out["residual_db"] = max(r1, r2)  # both ways, so a channel with extra sound on it is never called a copy
    out["inverted"] = alpha < 0
    out["same"] = out["residual_db"] <= SAME_RESIDUAL_DB
    ea, eb = _envelope(a), _envelope(b)
    live = (ea > SILENT_DBFS) | (eb > SILENT_DBFS)
    if live.sum() >= 10 and np.std(ea[live]) > 0 and np.std(eb[live]) > 0:
        out["loudness_corr"] = float(np.corrcoef(ea[live], eb[live])[0, 1])
    return out


def analyse(excerpts):
    """excerpts: [array (frames, channels)] -> {(i, j): compare(...)} for every pair of channels."""
    if not excerpts:
        return {}
    n = min(e.shape[1] for e in excerpts if e.ndim == 2) if all(e.ndim == 2 for e in excerpts) else 0
    joined = np.concatenate([e[:, :n] for e in excerpts], axis=0) if n else np.zeros((0, 0))
    out = {}
    for i in range(n):
        for j in range(i + 1, n):
            out[(i, j)] = compare(joined[:, i], joined[:, j])
    return out


def plan(n, pairs, mode, dedupe=True):
    """What to decode. n: channels of the track; pairs: analyse(); mode: the Channels setting.

    Returns {"mode": "split", "use": [0, 1], "labels": {"0": "Speaker 1", ...}, "ids": {"0": "S1", ...}} (each kept
    channel on its own; ids are the speaker ids its segments carry, 2.4.1),
    {"mode": "one", "channel": 0} (one channel: the others are copies), {"mode": "mix", "use": [0, 2]} (average of
    the channels that are not copies) or {"mode": "normal"} (decode as the setting says); each with "notes" (lines
    for Raw output) and "warn" (a sentence for the status line, or "")."""
    notes, warn = [], ""
    n = min(int(n or 0), MAX_CHANNELS)
    if mode not in ("split", "average") or n < 2:
        if mode == "split":
            notes.append("Channels: this recording has one channel, so it cannot be split into speakers")
            warn = "This recording has one channel, so it was transcribed as one speaker."
        return {"mode": "normal", "notes": notes, "warn": warn}
    copy_of = {}
    if dedupe:
        for (i, j), r in sorted(pairs.items()):
            if r.get("same") and j not in copy_of and i not in copy_of:
                copy_of[j] = i
                left = "below -90 dB" if r["residual_db"] < -90 else f"{r['residual_db']:.0f} dB"
                notes.append(f"Channels {i + 1} and {j + 1} carry the same audio"
                             + (", one of them upside down" if r.get("inverted") else "")
                             + f" (what is left after removing the copy: {left})")
    keep = [c for c in range(n) if c not in copy_of]
    if mode == "average":
        inverted = [j for j, i in copy_of.items() if pairs.get((i, j), {}).get("inverted")]
        if not inverted:
            return {"mode": "normal", "notes": notes, "warn": warn}
        notes.append("Channels: averaging would cancel the upside-down copy, so "
                     + (f"channel {keep[0] + 1} alone was used" if len(keep) == 1 else
                        "only channels " + ", ".join(str(c + 1) for c in keep) + " were averaged"))
        return ({"mode": "one", "channel": keep[0], "notes": notes, "warn": warn} if len(keep) == 1 else
                {"mode": "mix", "use": keep, "notes": notes, "warn": warn})
    if len(keep) == 1:
        notes.append(f"Channels: every channel carries the same audio, so channel {keep[0] + 1} was transcribed "
                     "once, as one speaker")
        return {"mode": "one", "channel": keep[0], "notes": notes,
                "warn": "Both channels carry the same audio, so it was transcribed once, as one speaker."}
    labels = {str(c): f"Speaker {k + 1}" for k, c in enumerate(keep)}
    notes.append("Channels: each channel is a speaker - " +
                 ", ".join(f"{labels[str(c)]} = channel {c + 1}" + (" (left)" if c == 0 and n == 2 else
                                                                  " (right)" if c == 1 and n == 2 else "")
                           for c in keep))
    same_room = [(i, j, r["loudness_corr"]) for (i, j), r in sorted(pairs.items())
                 if i in keep and j in keep and r.get("loudness_corr", 0.0) >= SAME_ROOM_CORR]
    for i, j, c in same_room:
        notes.append(f"Channels {i + 1} and {j + 1} rise and fall together (loudness correlation {c:.2f}): both "
                     "microphones hear the same voices, so splitting may not separate the speakers")
    if same_room:
        warn = ("The channels hear the same voices, so splitting may not separate the speakers; Raw output has "
                "the details.")
    ids = {str(c): f"S{k + 1}" for k, c in enumerate(keep)}   # speaker ids (2.4.1), named by labels
    return {"mode": "split", "use": keep, "labels": labels, "ids": ids, "notes": notes, "warn": warn}


def pan_filter(channels):
    """ffmpeg pan filter for one channel or the average of several."""
    channels = list(channels)
    if len(channels) == 1:
        return f"pan=mono|c0=c{channels[0]}"
    w = 1.0 / len(channels)
    return "pan=mono|c0=" + "+".join(f"{w:.6g}*c{c}" for c in channels)


def slice_points(levels_db, start_s, end_s, target_s=300.0, frame_s=0.1):
    """Cut [start_s, end_s) into slices of about target_s at the quietest 100 ms in the last 40 % of each slice,
    so a word is not cut in two. levels_db: loudness of the whole block (sum of the channels), frames from
    start_s. Returns [(a, b)] in seconds."""
    out = []
    a = float(start_s)
    lv = np.asarray(levels_db, dtype=np.float64)
    while end_s - a > target_s * 1.2:
        lo = a + 0.6 * target_s
        hi = a + target_s
        i0, i1 = int((lo - start_s) / frame_s), int((hi - start_s) / frame_s)
        seg = lv[i0:i1]
        b = (lo + (int(np.nanargmin(seg)) + 0.5) * frame_s) if len(seg) and np.isfinite(seg).any() else hi
        out.append((float(a), float(b)))
        a = b
    out.append((float(a), float(end_s)))
    return out
