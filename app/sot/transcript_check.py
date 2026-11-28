"""Transcript check (version 2.3.2): where the recording is loud enough to be speech but the transcript has no text.

A speech model can skip a sentence and carry on: the text before and after still reads well, so nothing shows that
anything is missing. This module compares two things that should agree, the loudness of the recording (every
100 ms) and the times of the transcript's text, and reports stretches of speech-level audio of at least 2.5 s with
no text. They are shown in the transcript as "Not transcribed" lines, so the user can listen there.

The measuring is nbtranscribe's coverage module (sot/coverage.py, Apache-2.0, used unchanged). This module adds
what this program needs around it, and is pure (no window, files or network):
  - loudness kept as 100-ms levels, computed while each 30-minute block is decoded, so a 3-hour recording needs
    about 108,000 numbers instead of its audio; stored compactly (one byte per level) in the session file;
  - levels that are unknown for part of a recording (a job resumed from a version 2.3.1 session) are left out of
    the check, and the check says which part it covered;
  - one check per channel when each channel is a speaker;
  - gap records that keep their number, state and suggested text when the check runs again after a resume;
  - the wording of the gap lines on screen and in the exported files;
  - the text another model heard in a gap, trimmed where it repeats the words before or after the gap.

Loudness is not speech: a door, laughter or music can be flagged, and very quiet speech can be missed. A gap is a
place to listen, not proof that the model failed; the wording says "speech-energy accounted for" for that reason.
"""
import base64
import math
import re

import numpy as np

from . import coverage

FRAME_S = coverage.FRAME_SECONDS          # 0.1 s
MIN_GAP_S = coverage.MIN_GAP_SECONDS      # 2.5 s (Options > Advanced > Transcript check)
RETRY_MARGIN_S = 1.0                      # another model hears 1 s more on each side of a gap
UNKNOWN = 255                             # packed level: not measured
_ID = re.compile(r"^(S\d{1,3}|ME)$")      # a speaker id, as 2.4.0 uses them (2.4.1)

_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯豈-﫿]")


# ------------------------------------------------------------------ levels
def levels_of(audio):
    """dBFS of every 100-ms frame of 16-kHz audio (nbtranscribe's frame_levels)."""
    return coverage.frame_levels(np.asarray(audio, dtype=np.float32), coverage.SAMPLE_RATE, FRAME_S)


def pack(levels):
    """Levels -> bytes, one per frame: 0.5 dB steps from 0 to -127 dBFS; 255 = not measured."""
    lv = np.asarray(levels, dtype=np.float64)
    q = np.full(lv.shape, UNKNOWN, dtype=np.uint8)
    ok = np.isfinite(lv)
    q[ok] = np.clip(np.round(-lv[ok] * 2.0), 0, 254).astype(np.uint8)
    return q.tobytes()


def unpack(data):
    q = np.frombuffer(data, dtype=np.uint8)
    out = -q.astype(np.float32) / 2.0
    out[q == UNKNOWN] = np.nan
    return out


def to_text(levels):
    return base64.b64encode(pack(levels)).decode("ascii")


def from_text(text):
    try:
        return unpack(base64.b64decode(text.encode("ascii"), validate=True))
    except (ValueError, AttributeError, TypeError):
        return None


def place(levels, t0, values):
    """Write values (levels from time t0) into levels, growing it with 'not measured' frames as needed."""
    values = np.asarray(values, dtype=np.float32)
    i0 = int(round(float(t0) / FRAME_S))
    cur = np.asarray(levels if levels is not None else np.zeros(0), dtype=np.float32)
    need = i0 + len(values)
    if len(cur) < need:
        cur = np.concatenate([cur, np.full(need - len(cur), np.nan, dtype=np.float32)])
    else:
        cur = cur.copy()
    cur[i0:need] = values
    return cur


def trim_to(levels, duration):
    """Drop frames past the end of the recording (the last frame of a block can run over)."""
    n = int(math.ceil(float(duration) / FRAME_S)) if duration else len(levels)
    return levels[:n] if len(levels) > n else levels


# ------------------------------------------------------------------ spans of text
class Span:
    """A stretch of time the transcript has text for (coverage.covered_mask reads .start and .end)."""
    __slots__ = ("start", "end")

    def __init__(self, start, end):
        self.start, self.end = float(start), float(end)


def spans_of(segments, ch=None):
    """Text times of the segments of one channel (ch None: segments without a channel). A segment with word times
    (Whisper with word timestamps, or token times from the other models) gives one span per word, which is finer."""
    out = []
    for sg in segments:
        if sg.get("ch") != ch:
            continue
        words = sg.get("words") or sg.get("spans")  # spans: a line whose text runs on after a long silence
        if words:
            out += [Span(w[0], w[1]) for w in words if len(w) >= 2]
        else:
            out.append(Span(sg.get("start", 0.0), sg.get("end", 0.0)))
    return out


# ------------------------------------------------------------------ the check
def audit(levels, spans, min_gap_s=MIN_GAP_S):
    """One channel: (coverage.CoverageReport, info). Frames whose level is not known take no part: they are neither
    speech nor gap. info: threshold (dBFS), known_from / known_to (s), known_s."""
    lv = np.asarray(levels, dtype=np.float32)
    known = np.isfinite(lv)
    report = coverage.CoverageReport(variant="transcript", duration=len(lv) * FRAME_S)
    info = {"threshold": None, "known_from": None, "known_to": None, "known_s": 0.0}
    if not known.any():
        return report, info
    idx = np.flatnonzero(known)
    info.update(known_from=float(idx[0] * FRAME_S), known_to=float((idx[-1] + 1) * FRAME_S),
                known_s=float(known.sum() * FRAME_S))
    threshold = coverage.speech_threshold(lv[known])
    info["threshold"] = float(threshold)
    with np.errstate(invalid="ignore"):
        speech = known & (lv >= threshold)
    report.speech_seconds = float(speech.sum()) * FRAME_S
    covered = coverage.covered_mask(spans, len(lv), FRAME_S)
    missing = (~covered) & speech
    merged = coverage._merge(coverage._runs(missing), int(round(coverage.MERGE_SECONDS / FRAME_S)))
    for first, stop in merged:  # the same rules as coverage.find_gaps, on levels instead of audio
        seconds = (stop - first) * FRAME_S
        if seconds < float(min_gap_s):
            continue
        ratio = float(speech[first:stop].mean()) if stop > first else 0.0
        if ratio < coverage.MIN_SPEECH_RATIO:
            continue
        report.gaps.append(coverage.Gap(start=first * FRAME_S, end=stop * FRAME_S, speech_ratio=ratio))
    report.words = len(spans)
    return report, info


def check(levels_by_ch, segments, labels=None, min_gap_s=MIN_GAP_S, previous=None, ids=None):
    """The whole transcript check.

    levels_by_ch: {"mix": levels} for one channel, or {"0": levels, "1": levels} when each channel is a speaker.
    segments: the cleaned segments (a channel's segments carry "ch": 0, 1 ...).
    labels: {"0": "Speaker 1", ...}; ids: {"0": "S1", ...} (2.4.1: the speaker id of each channel, so a renamed
    speaker's name can be shown, see rename()). previous: the last result, whose gap records keep their number
    and state.
    Returns {"checked", "speech_s", "missing_s", "accounted", "from", "to", "known_s", "threshold": {ch: dB},
    "gaps": [record], "next_id"}; a record: {"id", "start", "end", "seconds", "ratio", "ch", "speaker", "state",
    "retry", "used_text"}."""
    labels, ids = labels or {}, ids or {}
    speech_s = missing_s = known_s = 0.0
    lo = hi = None
    thresholds = {}
    found = []
    for key, lv in sorted((levels_by_ch or {}).items()):
        if lv is None:
            continue
        ch = None if key == "mix" else int(key)
        report, info = audit(lv, spans_of(segments, ch), min_gap_s)
        if info["threshold"] is None:
            continue
        thresholds[key] = round(info["threshold"], 1)
        speech_s += report.speech_seconds
        missing_s += report.missing_seconds
        known_s = max(known_s, info["known_s"])
        lo = info["known_from"] if lo is None else min(lo, info["known_from"])
        hi = info["known_to"] if hi is None else max(hi, info["known_to"])
        for g in report.gaps:
            found.append({"start": round(g.start, 2), "end": round(g.end, 2), "seconds": round(g.seconds, 2),
                          "ratio": round(g.speech_ratio, 3), "ch": ch, "speaker": labels.get(key, ""),
                          **({"spk": ids[key]} if ids.get(key) else {})})
    found.sort(key=lambda r: (r["start"], r["ch"] if r["ch"] is not None else -1))
    gaps, next_id = _keep_numbers(found, previous)
    accounted = 1.0 - min(1.0, missing_s / speech_s) if speech_s > 0 else 1.0
    return {"checked": bool(thresholds), "speech_s": round(speech_s, 2), "missing_s": round(missing_s, 2),
            "accounted": accounted, "from": lo, "to": hi, "known_s": round(known_s, 2), "threshold": thresholds,
            "min_gap_s": float(min_gap_s), "gaps": gaps, "next_id": next_id}


def _overlap(a, b):
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def _keep_numbers(found, previous):
    """A gap found again (same channel, overlapping by at least half of the shorter one) keeps its number, its
    state and any text another model heard there; new gaps get new numbers."""
    old = list((previous or {}).get("gaps") or [])
    next_id = int((previous or {}).get("next_id") or 0)
    next_id = max([next_id] + [int(r.get("id", -1)) + 1 for r in old])
    used = set()
    out = []
    for r in found:
        best = None
        for o in old:
            if o.get("ch") != r["ch"] or id(o) in used:
                continue
            shorter = min(r["end"] - r["start"], float(o["end"]) - float(o["start"])) or 1e-9
            if _overlap(r, {"start": float(o["start"]), "end": float(o["end"])}) >= 0.5 * shorter:
                best = o
                break
        rec = dict(r, state="open", retry=None, used_text="")
        if best is not None:
            used.add(id(best))
            rec.update(id=int(best["id"]), state=best.get("state") or "open", retry=best.get("retry"),
                       used_text=best.get("used_text") or "")
        else:
            rec["id"] = next_id
            next_id += 1
        out.append(rec)
    return out, next_id


def rename(cov, names):
    """After speakers are renamed or merged (2.4.1): each gap record of a channel speaker shows the speaker's
    current name. names: {speaker id: name}. Returns True when a record changed."""
    changed = False
    for g in (cov or {}).get("gaps") or []:
        sid = g.get("spk")
        if sid and names.get(sid) and g.get("speaker") != names[sid]:
            g["speaker"] = names[sid]
            changed = True
    return changed


# ------------------------------------------------------------------ wording
def _secs(rec):
    return f"{float(rec.get('seconds') or (float(rec['end']) - float(rec['start']))):.1f} s"


def _who(rec):
    return f" ({rec['speaker']})" if rec.get("speaker") else ""


def note_parts(rec):
    """The gap line on screen as (text before the 'listen' link, link text): 'Not transcribed: 5.0 s of speech – '
    + 'listen'. When another model heard nothing either, the line says so."""
    head = f"Not transcribed: {_secs(rec)} of speech{_who(rec)} – "
    retry = rec.get("retry") or {}
    if retry.get("none"):
        return head + "no model produced words here, ", "listen"
    return head, "listen"


def note_text(rec):
    a, b = note_parts(rec)
    return a + b


def suggestion_text(rec):
    """'Parakeet-TDT-0.6B-v3 int8 heard: “…”' when another model heard words in the gap and the user has neither
    used nor dismissed them; else ''."""
    retry = rec.get("retry") or {}
    if not retry.get("text") or rec.get("state") in ("used", "dismissed"):
        return ""
    return f"{retry.get('label') or retry.get('model') or 'Another model'} heard: “{retry['text']}”"


def file_note(rec, with_time=None):
    """The gap line in exported text: '[Not transcribed: 5.0 s of speech (Speaker 2) – check the recording]'."""
    at = f" at {with_time}" if with_time else ""
    return f"[Not transcribed: {_secs(rec)} of speech{_who(rec)}{at} – check the recording]"


def _n(k, word):
    return f"{k} {word}{'s' if k != 1 else ''}"


def summary_line(cov):
    """For export headers: 'speech-energy accounted for 96.1% · 2 gaps marked Not transcribed · 1 gap filled with
    another model's text'. The percentage is what the models' text covered; gaps filled afterwards are named."""
    if not cov or not cov.get("checked"):
        return ""
    gaps = cov.get("gaps") or []
    marked = len([g for g in gaps if g.get("state") in ("open", "dismissed")])
    used = len([g for g in gaps if g.get("state") == "used"])
    typed = len([g for g in gaps if g.get("state") == "typed"])
    removed = len([g for g in gaps if g.get("state") == "removed"])
    parts = []
    if marked:
        parts.append(_n(marked, "gap") + " marked Not transcribed")
    if used:
        parts.append(_n(used, "gap") + " filled with another model's text")
    if typed:
        parts.append(_n(typed, "gap") + " filled by hand")
    if removed:
        parts.append(_n(removed, "gap line") + " removed by hand")
    return f"speech-energy accounted for {cov['accounted']:.1%}" + "".join(" · " + p for p in parts or ["no gaps"])


def raw_lines(cov, fmt_clock, limit=20):
    """Lines for Raw output: the result, the level used, and the gaps."""
    if not cov:
        return []
    if not cov.get("checked"):
        return ["Transcript check: no loudness levels for this recording, so it was not checked"]
    out = [f"Transcript check: speech-energy accounted for {cov['accounted']:.1%} "
           f"({cov['missing_s']:.1f} s in {len(cov['gaps'])} gap{'s' if len(cov['gaps']) != 1 else ''} without text, "
           f"of {cov['speech_s']:.1f} s of speech-level audio; level used "
           + ", ".join(f"{v:.1f} dBFS" + ("" if k == "mix" else f" (channel {int(k) + 1})")
                       for k, v in sorted(cov["threshold"].items())) + ")"]
    if cov.get("from") and cov["from"] > 1.0:
        out.append(f"Transcript check: covers {fmt_clock(cov['from'])} to the end only; the loudness of the earlier "
                   "part was not measured (transcribed with an earlier version)")
    for g in cov["gaps"][:limit]:
        out.append(f"Not transcribed [{fmt_clock(g['start'])} - {fmt_clock(g['end'])}] {_secs(g)}, "
                   f"{float(g.get('ratio', 1.0)):.0%} speech-level{_who(g)}" +
                   (" - text used" if g.get("state") == "used" else ""))
    if len(cov["gaps"]) > limit:
        out.append(f"... and {len(cov['gaps']) - limit} more")
    return out


# ------------------------------------------------------------------ text another model heard in a gap
def _norm(w):
    return re.sub(r"[^\w']", "", w.lower())


def trim_tail_overlap(new, nxt, max_words=4):
    """When a gap's text ends with the first words of the text after the gap (the extra second the model heard),
    drop them from the gap's text."""
    if not new or not nxt:
        return new
    if _CJK.search(new[-1:]) and _CJK.search(nxt[:1]):
        for n in range(min(6, len(new), len(nxt)), 0, -1):
            if new[-n:] == nxt[:n]:
                return new[:-n].rstrip("，、 ")
        return new
    nw = new.split()
    xw = [_norm(w) for w in nxt.split()]
    for n in range(min(max_words, len(nw), len(xw)), 0, -1):
        if [_norm(w) for w in nw[-n:]] == xw[:n] and all(xw[:n]):
            return " ".join(nw[:-n]).rstrip(",;:- ")
    return new


def retry_window(rec, duration):
    """(start, end) of the audio another model hears for a gap: the gap and 1 s on each side."""
    a = max(0.0, float(rec["start"]) - RETRY_MARGIN_S)
    b = float(rec["end"]) + RETRY_MARGIN_S
    if duration:
        b = min(float(duration), b)
    return a, b


def covers_gap(segs, rec, min_share=0.5):
    """The per-region rule: another model's text is offered only if its text times overlap at least half of the
    gap (text heard only in the extra second on each side belongs to the neighbouring lines)."""
    if not segs:
        return False
    span = max(1e-9, float(rec["end"]) - float(rec["start"]))
    got = 0.0
    for s in sorted(segs, key=lambda x: x["start"]):
        got += _overlap({"start": float(s["start"]), "end": float(s["end"])},
                        {"start": float(rec["start"]), "end": float(rec["end"])})
    return got >= min_share * span


def open_for_retry(cov):
    """Gaps another model has not yet listened to."""
    return [g for g in (cov or {}).get("gaps") or [] if not g.get("retry") and g.get("state") == "open"]


# ------------------------------------------------------------------ loading (session files, the job journal)
# Every field read from a file is checked on its own: a damaged or edited file loses only the fields that fail.
STATES = ("open", "dismissed", "used", "typed", "removed")
MAX_FRAMES = 36000 * 12  # 12 hours of levels per channel


def _num(v, lo=0.0, hi=1e7):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= float(v) <= hi


def _str(v, n=2000):
    return v if isinstance(v, str) and len(v) <= n else ""


def _clean_gap(g):
    if not isinstance(g, dict) or not _num(g.get("id"), 0, 1e6) or not _num(g.get("start")) or not _num(g.get("end")):
        return None
    if float(g["end"]) <= float(g["start"]):
        return None
    ch = g.get("ch")
    out = {"id": int(g["id"]), "start": float(g["start"]), "end": float(g["end"]),
           "seconds": float(g["seconds"]) if _num(g.get("seconds")) else float(g["end"]) - float(g["start"]),
           "ratio": float(g["ratio"]) if _num(g.get("ratio"), 0, 1) else 1.0,
           "ch": int(ch) if _num(ch, 0, 7) else None, "speaker": _str(g.get("speaker"), 60),
           "state": g.get("state") if g.get("state") in STATES else "open",
           "retry": None, "used_text": _str(g.get("used_text"))}
    if isinstance(g.get("spk"), str) and _ID.match(g["spk"]):
        out["spk"] = g["spk"]
    r = g.get("retry")
    if isinstance(r, dict):
        rr = {"model": _str(r.get("model"), 200), "label": _str(r.get("label"), 220)}
        if r.get("none") is True:
            rr["none"] = True
        elif _str(r.get("text")):
            rr["text"] = r["text"]
            for k in ("start", "end"):
                if _num(r.get(k)):
                    rr[k] = float(r[k])
        out["retry"] = rr if (rr.get("none") or rr.get("text")) else None
    return out


def clean_loaded(cov):
    """A transcript check read from a session file, or None."""
    if not isinstance(cov, dict) or not isinstance(cov.get("gaps"), list):
        return None
    gaps = [g for g in (_clean_gap(x) for x in cov["gaps"][:10000]) if g]
    thr = cov.get("threshold") if isinstance(cov.get("threshold"), dict) else {}
    out = {"checked": cov.get("checked") is True,
           "speech_s": float(cov["speech_s"]) if _num(cov.get("speech_s")) else 0.0,
           "missing_s": float(cov["missing_s"]) if _num(cov.get("missing_s")) else 0.0,
           "accounted": float(cov["accounted"]) if _num(cov.get("accounted"), 0, 1) else 1.0,
           "from": float(cov["from"]) if _num(cov.get("from")) else None,
           "to": float(cov["to"]) if _num(cov.get("to")) else None,
           "known_s": float(cov["known_s"]) if _num(cov.get("known_s")) else 0.0,
           "threshold": {str(k): float(v) for k, v in thr.items() if (k == "mix" or str(k).isdigit())
                         and _num(v, -200, 0)},
           "min_gap_s": float(cov["min_gap_s"]) if _num(cov.get("min_gap_s"), 0.5, 60) else MIN_GAP_S,
           "gaps": sorted(gaps, key=lambda g: g["start"]),
           "next_id": int(cov["next_id"]) if _num(cov.get("next_id"), 0, 1e6) else 0}
    out["next_id"] = max([out["next_id"]] + [g["id"] + 1 for g in gaps])
    return out


def clean_levels(d):
    """{"mix" or "0".."7": levels} read from a session file or the journal; anything that fails is left out."""
    out = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if not (k == "mix" or (isinstance(k, str) and k.isdigit() and int(k) < 8)) or not isinstance(v, str):
            continue
        if len(v) > MAX_FRAMES * 4 // 3 + 8:
            continue
        lv = from_text(v)
        if lv is not None and len(lv):
            out[k] = lv
    return out


def clean_plan(p):
    """The channel plan of a transcript (sot.channels.plan), read from a file, or None."""
    if not isinstance(p, dict) or p.get("mode") not in ("normal", "split", "one", "mix"):
        return None
    out = {"mode": p["mode"], "notes": [_str(x, 400) for x in (p.get("notes") or [])[:20] if isinstance(x, str)],
           "warn": _str(p.get("warn"), 400)}
    use = [int(c) for c in (p.get("use") or []) if _num(c, 0, 7)] if isinstance(p.get("use"), list) else []
    if p["mode"] in ("split", "mix"):
        if len(use) < 2:
            return None
        out["use"] = use
    if p["mode"] == "split":
        labels = p.get("labels") if isinstance(p.get("labels"), dict) else {}
        out["labels"] = {str(c): _str(labels.get(str(c)), 60) or f"Speaker {i + 1}" for i, c in enumerate(use)}
        ids = p.get("ids") if isinstance(p.get("ids"), dict) else {}
        out["ids"] = {str(c): ids[str(c)] if isinstance(ids.get(str(c)), str) and _ID.match(ids[str(c)])
                      else f"S{i + 1}" for i, c in enumerate(use)}
    if p["mode"] == "one":
        if not _num(p.get("channel"), 0, 7):
            return None
        out["channel"] = int(p["channel"])
    return out


def clean_blocks(blocks, cov):
    """Transcript blocks read from a session file: a gap line keeps its record only if it is valid (else it is
    left out: it holds no words anyone said)."""
    out = []
    known = {g["id"]: g for g in (cov or {}).get("gaps") or []}
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if b.get("flag") == "gap":
            g = _clean_gap(b.get("gap"))
            if g is None:
                continue
            if g["id"] in known:  # the record of the check is the reference; the block keeps its own state
                g = dict(known[g["id"]], state=g["state"])
            out.append(dict(b, gap=g, text=note_text(g)))
        else:
            out.append(b)
    return out
