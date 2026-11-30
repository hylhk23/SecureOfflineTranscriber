"""Export formats. All text is UTF-8 (CSV with BOM) and CRLF line endings."""
import csv
import datetime
import io
import json
import math
import os
import re

from .postproc import has_cjk
from .transcript_check import file_note

FORMATS = {
    "txt_times": ("Text with times", ".txt"),
    "txt_plain": ("Plain text", "_plain.txt"),
    "srt": ("Subtitles (SRT)", ".srt"),
    "vtt": ("WebVTT", ".vtt"),
    "docx": ("Word", ".docx"),
    "md": ("Markdown", ".md"),
    "json": ("JSON", ".json"),
    "csv": ("CSV", ".csv"),
}


def format_ext(ext):
    """The extension shown next to a format's name: ".txt" for both ".txt" and "_plain.txt" (2.4.2: os.path.splitext
    gives "" for a name that starts with a dot, so the ticks used to read "Text with times ()")."""
    return "." + ext.rsplit(".", 1)[-1] if "." in ext else ext


def fmt_time(t, style="hh:mm:ss"):
    t = max(0.0, float(t))
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    if style == "mm:ss":
        return f"{h * 60 + m:02d}:{int(s):02d}"
    if style == "hh:mm:ss.mmm":
        return f"{h:02d}:{m:02d}:{s:06.3f}"
    return f"{h:02d}:{m:02d}:{int(s):02d}"


def srt_time(t, sep=","):
    t = max(0.0, float(t))
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def safe_name(s):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", s).strip(" .") or "transcript"


def base_name(meta, pattern):
    now = datetime.datetime.now()
    name = pattern
    for k, v in {"{name}": meta.get("stem", "transcript"), "{date}": now.strftime("%Y-%m-%d"),
                 "{time}": now.strftime("%H%M"), "{model}": meta.get("model_short", "model"),
                 "{lang}": meta.get("language", "")}.items():
        name = name.replace(k, v)
    return safe_name(name)


def unique(path, policy):
    """'number' adds (2), (3)...; 'overwrite' keeps path; 'ask' is handled by the window."""
    if policy == "overwrite" or not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    if root.endswith("_plain") and ext == ".txt":
        pass
    n = 2
    while os.path.exists(f"{root} ({n}){ext}"):
        n += 1
    return f"{root} ({n}){ext}"


def target_path(folder, base, fmt):
    return os.path.join(folder, base + FORMATS[fmt][1])


def _write_text(path, text, encoding):
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    with open(path, "w", encoding=encoding, newline="") as f:
        f.write(text)


def header_lines(meta, with_stats):
    lines = [f"File: {meta.get('file', '')}", f"Date: {meta.get('date', '')}",
             f"Length: {fmt_time(meta.get('duration', 0))}", f"Language: {meta.get('language_name', '')}",
             f"Model: {meta.get('model', '')}"]
    if meta.get("check_line"):  # 2.3.2: the transcript check
        lines.append(f"Transcript check: {meta['check_line']}")
    if with_stats and meta.get("stats_line"):
        lines.append(f"Statistics: {meta['stats_line']}")
    return lines


def is_gap(b):
    """A "Not transcribed" line of the transcript check (2.3.2)."""
    return b.get("flag") == "gap" and bool(b.get("gap"))


def _gap_line(b, style, times):
    note = file_note(b["gap"])
    return f"[{fmt_time(b['start'], style)}] {note}" if times != "none" else note


# ------------------------------------------------------------------ cues for subtitles
def split_sentences(text):
    parts = re.split(r"(?<=[.!?。！？;；,，])\s*", text)
    return [p for p in parts if p.strip()]


def wrap_lines(text, width):
    if has_cjk(text) and " " not in text:
        return [text[i:i + width] for i in range(0, len(text), width)]
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


def build_cues(blocks, chars=42, lines=2, max_dur=7.0, min_dur=1.0):
    """Split each block at punctuation into cues of at most `lines` x `chars` and `max_dur`
    seconds; times shared out by character count."""
    cues = []
    limit = chars * lines
    for b in blocks:
        text = b["text"].strip()
        if not text:
            continue
        dur = max(0.01, b["end"] - b["start"])
        pieces, cur = [], ""
        for sent in split_sentences(text) or [text]:
            joiner = "" if has_cjk(sent) else " "
            if cur and len(cur) + len(sent) + 1 > limit:
                pieces.append(cur)
                cur = sent
            else:
                cur = (cur + joiner + sent).strip() if cur else sent
            while len(cur) > limit:
                cut = cur.rfind(" ", 0, limit) if not has_cjk(cur) else limit
                cut = cut if cut > 0 else limit
                pieces.append(cur[:cut].strip())
                cur = cur[cut:].strip()
        if cur:
            pieces.append(cur)
        # also respect max duration: split pieces further if the block is long
        total = sum(len(p) for p in pieces) or 1
        t = b["start"]
        for p in pieces:
            pdur = dur * len(p) / total
            n = max(1, math.ceil(pdur / max_dur - 1e-6))
            sub = [p] if n == 1 else _split_even(p, n)
            for sp in sub:
                sd = pdur * len(sp) / max(1, len(p))
                end = min(b["end"], t + max(sd, min_dur))
                cues.append({"start": t, "end": max(end, t + 0.3), "lines": wrap_lines(sp, chars)[:lines + 1],
                             "spk": b.get("spk")})
                t += sd
    for i in range(len(cues) - 1):  # no overlaps
        if cues[i]["end"] > cues[i + 1]["start"]:
            cues[i]["end"] = max(cues[i]["start"] + 0.2, cues[i + 1]["start"] - 0.05)
    return cues


def _split_even(text, n):
    if has_cjk(text) and " " not in text:
        k = max(1, len(text) // n)
        return [text[i:i + k] for i in range(0, len(text), k)]
    words = text.split()
    k = max(1, len(words) // n)
    return [" ".join(words[i:i + k]) for i in range(0, len(words), k)]


# ------------------------------------------------------------------ writers
def speaker_name(b, meta, settings):
    """The speaker's name for a block (2.4.0), or "" when there is none or names are off in exports."""
    if not b.get("spk") or not settings.get("speakers.in_exports"):
        return ""
    return (meta.get("speakers") or {}).get(b["spk"], "")


def speaker_label(b, meta, settings):
    name = speaker_name(b, meta, settings)
    if not name:
        return ""
    return f"[{name}] " if settings.get("speakers.label_style") == "brackets" else f"{name}: "


def write(fmt, path, blocks, meta, settings):
    enc = settings.get("output.encoding")
    style = settings.get("output.time_format")
    times = settings.get("output.times")
    lab = lambda b: speaker_label(b, meta, settings)
    if fmt == "txt_times":
        out = header_lines(meta, settings.get("output.stats_header")) + [""]
        for b in blocks:
            if is_gap(b):
                out.append(_gap_line(b, style, times))
            else:
                out.append(f"[{fmt_time(b['start'], style)}] {lab(b)}{b['text']}" if times != "none"
                           else lab(b) + b["text"])
            out.append("")
        _write_text(path, "\n".join(out), enc)
    elif fmt == "txt_plain":
        _write_text(path, "\n\n".join(file_note(b["gap"], fmt_time(b["start"])) if is_gap(b) else lab(b) + b["text"]
                                       for b in blocks) + "\n", enc)
    elif fmt in ("srt", "vtt"):
        cues = build_cues([b for b in blocks if not is_gap(b)], int(settings.get("output.sub_chars")),
                          int(settings.get("output.sub_lines")),
                          float(settings.get("output.sub_max")), float(settings.get("output.sub_min")))
        out = ["WEBVTT", ""] if fmt == "vtt" else []
        for i, c in enumerate(cues, 1):
            sep = "." if fmt == "vtt" else ","
            if fmt == "srt":
                out.append(str(i))
            out.append(f"{srt_time(c['start'], sep)} --> {srt_time(c['end'], sep)}")
            name = speaker_name(c, meta, settings)
            lines_ = list(c["lines"])
            if name and lines_:  # WebVTT has its own voice tag; SRT gets "Name: " on the cue's first line
                lines_[0] = (f"<v {name}>" if fmt == "vtt" else speaker_label(c, meta, settings)) + lines_[0]
            out.extend(lines_)
            out.append("")
        _write_text(path, "\n".join(out), "utf-8")
    elif fmt == "md":
        out = [f"# Transcript: {meta.get('file', '')}", ""]
        out += [f"- {line}" for line in header_lines(meta, settings.get("output.stats_header"))[1:]] + [""]
        for b in blocks:
            if is_gap(b):
                note = file_note(b["gap"])
                out.append(f"**[{fmt_time(b['start'], style)}]** *{note}*" if times != "none" else f"*{note}*")
            else:
                name = speaker_name(b, meta, settings)
                who = f"**{lab(b).strip()}** " if name else ""
                out.append(f"**[{fmt_time(b['start'], style)}]** {who}{b['text']}" if times != "none"
                           else who + b["text"])
            out.append("")
        _write_text(path, "\n".join(out), "utf-8")
    elif fmt == "json":
        segs = []
        for b in blocks:
            if is_gap(b):
                continue
            row = {"start": round(b["start"], 3), "end": round(b["end"], 3), "text": b["text"],
                   "language": b.get("lang", meta.get("language")), "check": b.get("flag") == "check"}
            name = speaker_name(b, meta, settings)
            if name:
                row["speaker"] = name
            if b.get("source"):
                row["source"] = b["source"]  # 2.3.2: text another model heard in a gap, used by the user
            segs.append(row)
        data = {"app": "Secure Offline Transcriber", "version": meta.get("version"), "file": meta.get("file"),
                "media_path": meta.get("media_path"), "duration": meta.get("duration"),
                "language": meta.get("language"), "model": meta.get("model"), "statistics": meta.get("stats", {}),
                "transcript_check": meta.get("check") or {"checked": False},
                "segments": segs}
        if any(speaker_name(b, meta, settings) for b in blocks):  # names only; never voiceprints
            data["speakers"] = [{"id": k, "name": v} for k, v in (meta.get("speakers") or {}).items()
                                if any(b.get("spk") == k for b in blocks)]
        with open(path, "w", encoding="utf-8", newline="\r\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    elif fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        named = any(speaker_name(b, meta, settings) for b in blocks)
        w.writerow(["index", "start", "end", "duration", "text"] + (["speaker"] if named else []))
        for i, b in enumerate([b for b in blocks if not is_gap(b)], 1):
            w.writerow([i, fmt_time(b["start"], "hh:mm:ss.mmm"), fmt_time(b["end"], "hh:mm:ss.mmm"),
                        f"{b['end'] - b['start']:.2f}", b["text"]] + ([speaker_name(b, meta, settings)] if named else []))
        with open(path, "w", encoding="utf-8-sig", newline="") as f:  # BOM so Excel shows Chinese
            f.write(buf.getvalue())
    elif fmt == "docx":
        write_docx(path, blocks, meta, settings)
    else:
        raise ValueError(fmt)
    return path


def write_docx(path, blocks, meta, settings):
    from docx import Document
    from docx.shared import Inches, Pt
    doc = Document()
    sec = doc.sections[0]
    if settings.get("output.page_size") == "A4":
        sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
    else:
        sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    doc.add_heading(f"Transcript: {meta.get('file', '')}", level=1)
    rows = [("File", meta.get("file", "")), ("Date", meta.get("date", "")),
            ("Length", fmt_time(meta.get("duration", 0))), ("Language", meta.get("language_name", "")),
            ("Model", meta.get("model", ""))]
    if meta.get("check_line"):
        rows.append(("Transcript check", meta["check_line"]))
    if settings.get("output.stats_header") and meta.get("stats_line"):
        rows.append(("Statistics", meta["stats_line"]))
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in rows:
        c = t.add_row().cells
        c[0].text, c[1].text = k, str(v)
    doc.add_paragraph()
    style = settings.get("output.time_format")
    for b in blocks:
        p = doc.add_paragraph()
        if settings.get("output.times") != "none":
            r = p.add_run(f"[{fmt_time(b['start'], style)}] ")
            r.bold = True
        if is_gap(b):
            p.add_run(file_note(b["gap"])).italic = True
        else:
            who = speaker_label(b, meta, settings)
            if who:
                p.add_run(who).bold = True
            p.add_run(b["text"])
        p.paragraph_format.space_after = Pt(6)
    doc.save(path)


# ---------------------------------------------------------------- AI summary (2.3.0)
SUMMARY_FORMATS = {"md": ("Markdown", ".md"), "txt": ("Plain text", ".txt"), "docx": ("Word", ".docx")}
SUMMARY_SUFFIX = "_summary"


def summary_note(meta):
    """The line that says where the summary came from (kept with the summary in every format)."""
    return (f"AI summary of {meta.get('file', 'the recording')}, written on this computer by "
            f"{meta.get('summary_model', 'a language model')} on {meta.get('summary_date', meta.get('date', ''))}. "
            "Check it against the transcript: language models can be wrong.")


def write_summary(fmt, path, md_text, meta, settings):
    """Markdown as it is; plain text without Markdown marks; Word with headings and bullet points."""
    enc = settings.get("output.encoding") if fmt != "docx" else None
    if fmt == "md":
        _write_text(path, f"{md_text.strip()}\n\n---\n*{summary_note(meta)}*\n", enc)
    elif fmt == "txt":
        from .summary import to_plain
        _write_text(path, f"{to_plain(md_text)}\n\n{summary_note(meta)}\n", enc)
    elif fmt == "docx":
        write_summary_docx(path, md_text, meta, settings)
    else:
        raise ValueError(fmt)


def write_summary_docx(path, md_text, meta, settings):
    from docx import Document
    from docx.shared import Inches, Pt
    doc = Document()
    sec = doc.sections[0]
    if settings.get("output.page_size") == "A4":
        sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
    else:
        sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    doc.add_heading(f"Summary: {meta.get('file', '')}", level=1)

    def runs(p, text):
        for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            if part:
                p.add_run(part).bold = bool(i % 2)

    para = []

    def flush():
        if para:
            runs(doc.add_paragraph(), " ".join(para))
            para.clear()
    for line in md_text.splitlines():
        s = line.strip()
        m = re.match(r"^(#{1,6})\s*(.*)$", s)
        b = re.match(r"^([-*•]|\d+[.)])\s+(.*)$", s)
        if m:
            flush()
            doc.add_heading(m.group(2).replace("**", ""), level=min(3, len(m.group(1))))
        elif b:
            flush()
            runs(doc.add_paragraph(style="List Bullet"), b.group(2))
        elif not s:
            flush()
        else:
            para.append(s)
    flush()
    note = doc.add_paragraph()
    r = note.add_run(summary_note(meta))
    r.italic = True
    r.font.size = Pt(8)
    doc.save(path)
