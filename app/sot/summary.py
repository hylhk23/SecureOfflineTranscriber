"""AI summary of a finished transcript (version 2.3.0; long meetings rebuilt in 2.4.2).

The summary is written by a small language model on this computer (sot.llm, llama.cpp), after the transcript is
complete. Nothing leaves the computer.

A short recording that fits in the model's context is summarised in one pass. A recording of 30 minutes or more (or
one that does not fit) is read in parts of about 15 minutes. A part is given to the model as paragraphs of about a
minute, without lines that only acknowledge ("Mm-hmm", "Okay"): a small model given one line per remark tends to
copy the lines instead of writing notes. Each part's notes are written under the same headings
(topics, decisions, action items, open questions), so decisions and tasks never compete with topics for places. The
program, not the model, then keeps every decision, action item and open question from all parts (repeats merged),
puts the topics together as "Discussion by topic", and asks the model only for the summary paragraph and the key
points. The number of key points grows with the length of the recording. Finally the times in the summary are
compared with the meeting: a long stretch with no point is named, and filled from the parts' notes where possible.

This module is pure: it takes the transcript lines, the options and a model object (count / generate / n_ctx) and
returns the Markdown text and statistics."""
import math
import re
import time

from . import media, spelling

# chat formats, read from each model's own chat template with "thinking" switched off (enable_thinking=false)
FAMILIES = {
    "qwen3": {"label": "Qwen3", "start": "<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
                                         "<|im_start|>assistant\n<think>\n\n</think>\n\n",
              "top_k": 20, "top_p": 0.8, "min_p": 0.0},
    "qwen3-instruct": {"label": "Qwen3 Instruct",
                       "start": "<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
                                "<|im_start|>assistant\n", "top_k": 20, "top_p": 0.8, "min_p": 0.0},
    "qwen3.5": {"label": "Qwen3.5", "start": "<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
                                             "<|im_start|>assistant\n<think>\n\n</think>\n\n",
                "top_k": 20, "top_p": 0.8, "min_p": 0.0},
    "gemma4": {"label": "Gemma 4", "start": "<|turn>system\n{system}<turn|>\n<|turn>user\n{user}<turn|>\n<|turn>model\n",
               "top_k": 64, "top_p": 0.95, "min_p": 0.0},  # <bos> is added by the tokenizer (add_bos_token)
}

OUTPUT_LANGS = {"en": "English", "fr": "French", "zh-hant": "Traditional Chinese", "zh-hans": "Simplified Chinese"}

HEADINGS = {
    "en": {"overview": "Summary", "key_points": "Key points", "decisions": "Decisions", "actions": "Action items",
           "questions": "Open questions", "topics": "Discussion by topic", "part_topics": "Topics",
           "none": "None mentioned.", "from_notes": "from the notes"},
    "fr": {"overview": "Résumé", "key_points": "Points clés", "decisions": "Décisions", "actions": "Actions à mener",
           "questions": "Questions ouvertes", "topics": "Discussion par sujet", "part_topics": "Sujets",
           "none": "Aucun(e) mentionné(e).", "from_notes": "d'après les notes"},
    "zh-hant": {"overview": "摘要", "key_points": "重點", "decisions": "決定", "actions": "待辦事項",
                "questions": "未解決的問題", "topics": "按議題討論", "part_topics": "議題", "none": "沒有提及。",
                "from_notes": "取自筆記"},
    "zh-hans": {"overview": "摘要", "key_points": "要点", "decisions": "决定", "actions": "待办事项",
                "questions": "未解决的问题", "topics": "按议题讨论", "part_topics": "议题", "none": "没有提及。",
                "from_notes": "取自笔记"},
}

SECTIONS = ("overview", "key_points", "decisions", "actions", "questions")
LISTS = ("decisions", "actions", "questions")  # kept by the program from every part (long meetings)
SECTION_HELP = {
    "overview": "{len_overview}",
    "key_points": "bullet points with the main topics, facts and figures ({len_bullets}){each}",
    "decisions": "bullet points with every decision made{each}; if nothing was decided, write only \"{none}\"",
    "actions": "bullet points as \"Who: what to do (by when, if a date is given)\", one for every task given{each}; "
               "if no task was given, write only \"{none}\"",
    "questions": "bullet points with every question or issue left open{each}; if there are none, write only \"{none}\"",
}
# Key points grow with the recording: one per `per_min` minutes, between `min` and `max`. `base` is the room for the
# summary paragraph, in tokens; every point gets POINT_TOKENS more.
LENGTHS = {
    "brief": {"overview": "two or three sentences", "per_min": 20, "min": 5, "max": 10, "base": 150},
    "standard": {"overview": "one paragraph of four to six sentences", "per_min": 6, "min": 8, "max": 30, "base": 250},
    "detailed": {"overview": "two paragraphs", "per_min": 3, "min": 15, "max": 60, "base": 450},
}
POINT_TOKENS = 60          # room for one bullet point
MOST_POINTS = 60           # Longest summary can raise the points up to this
LONG_MEETING_S = 30 * 60   # from this length, read in parts and add Discussion by topic
PART_S = 15 * 60           # length of a part
NOTE_TOKENS_MAX = 1200     # most a part's notes may take
COVER_GAP_MIN = {"brief": 20, "standard": 10, "detailed": 5}  # longest stretch of the meeting without a point
MERGE_S = 120              # repeats within this many seconds may be merged
MERGE_WORDS = 0.6          # ... when they share this share of their words

TIME_RE = re.compile(r"\[(\d{1,2}):(\d{2}):(\d{2})\]")
TEMPLATE_RESERVE = 700     # instructions and chat format, in tokens
PARA_S = 60                # a part's transcript is given as paragraphs of about this many seconds
PARA_CHARS = 700           # ... and at most this many characters
TOPIC_S = 240              # a part's notes ask for one topic per this many seconds (at least two)

# Marks of sounds that are not speech, as some recognisers and corpora write them, and words that on their own only
# acknowledge or fill ("Mm-hmm.", "Okay, right.", "嗯"). Lines made only of these carry nothing to summarise.
NONSPEECH_RE = re.compile(r"\{[a-z_ ]{2,24}\}|\[(?:music|laughter|laughs|applause|inaudible|noise|blank_audio)\]|"
                          r"\((?:laughs|laughing|laughter|coughs|music|inaudible|applause)\)", re.I)
FILLER_WORDS = {"mm", "mmm", "hmm", "mm-hmm", "mhm", "uh", "um", "uh-huh", "ah", "oh", "er", "erm", "okay", "ok", "kay",
                "right", "yeah", "yep", "yup", "alright", "sure", "fine", "cool", "great", "good", "sorry", "whoops",
                "oops", "so", "well", "thanks", "thank", "you", "and", "but", "euh", "bon", "bah", "voilà", "d'accord",
                "ouais", "merci", "hein"}
FILLER_CHARS = set("嗯啊哦喔噢呃唔好對对係系是吧呀啦嘛哈欸誒")
LINE_RE = re.compile(r"^\[(\d{1,2}):(\d{2}):(\d{2})\]\s*(?:([^:\]\[]{1,40}):\s)?(.*)$")


# ---------------------------------------------------------------------------------------------- languages
def output_language(choice, transcript_lang, script_yue="hk", script_zh="cn"):
    """Code of the summary's language: 'same' follows the transcript (Cantonese becomes written Chinese)."""
    if choice in OUTPUT_LANGS:
        return choice
    if transcript_lang == "fr":
        return "fr"
    if transcript_lang == "yue":
        return "zh-hans" if script_yue == "cn" else "zh-hant"
    if transcript_lang == "zh":
        return "zh-hant" if script_zh in ("hk", "tw") else "zh-hans"
    return "en"


def script_for_output(code, script_yue="hk", script_zh="cn"):
    """OpenCC target for a Chinese summary (keeps the summary in the same script as the transcript)."""
    if code == "zh-hans":
        return "cn"
    if code == "zh-hant":
        return script_yue if script_yue in ("hk", "tw") else "hk"
    return None


def backchannel(text):
    """True for words that only acknowledge or fill, such as "Mm-hmm.", "Okay, right." or "嗯" (or nothing at all)."""
    t = NONSPEECH_RE.sub(" ", text or "").lower()
    if re.search(r"[一-鿿]", t):
        han = [ch for ch in t if "一" <= ch <= "鿿"]
        return len(han) <= 4 and all(ch in FILLER_CHARS for ch in han)
    words = re.findall(r"[a-zà-ÿ'\-]+", t)
    return all(w.strip("'-") in FILLER_WORDS for w in words)


def part_lines(lines, window=PARA_S, most=PARA_CHARS):
    """A part's transcript lines as paragraphs of about a minute, each starting with its time; lines that only
    acknowledge are left out and non-speech marks removed. Speaker names stay in front of their words."""
    out, cur, t0 = [], [], None
    for line in lines:
        m = LINE_RE.match(line)
        if not m:
            continue
        if backchannel(m.group(5)):
            continue
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        body = re.sub(r"\s{2,}", " ", NONSPEECH_RE.sub(" ", m.group(5))).strip()
        if m.group(4):
            body = f"{m.group(4).strip()}: {body}"
        if cur and (t - t0 >= window or sum(len(c) + 1 for c in cur) + len(body) > most):
            out.append(f"[{media.fmt_clock(t0)}] " + " ".join(cur))
            cur = []
        if not cur:
            t0 = t
        cur.append(body)
    if cur:
        out.append(f"[{media.fmt_clock(t0)}] " + " ".join(cur))
    return out


def transcript_lines(blocks):
    """'[hh:mm:ss] text', or (2.4.0) '[hh:mm:ss] Name: text' when the block has a speaker's name."""
    out = []
    for b in blocks:
        t = (b.get("text") or "").strip()
        if t:
            who = f"{b['speaker']}: " if b.get("speaker") else ""
            out.append(f"[{media.fmt_clock(float(b.get('start') or 0))}] {who}{t}")
    return out


# ---------------------------------------------------------------------------------------------- sizes
def point_count(length, minutes, max_tokens=0):
    """How many key points to ask for: one per `per_min` minutes of recording, between the length's min and max.
    A Longest summary set by the user raises it (never lowers it), up to MOST_POINTS."""
    ln = LENGTHS.get(length, LENGTHS["standard"])
    n = min(ln["max"], max(ln["min"], math.ceil(max(0.0, minutes) / ln["per_min"])))
    if max_tokens:
        n = max(n, min(MOST_POINTS, (int(max_tokens) - ln["base"]) // (2 * POINT_TOKENS)))
    return n


def output_tokens(length, minutes, points, lists=True):
    """Automatic token limit: the paragraph, the points, and (in one pass) room for every decision and task."""
    ln = LENGTHS.get(length, LENGTHS["standard"])
    extra = min(1500, 300 + 10 * int(minutes)) if lists else 100
    return ln["base"] + POINT_TOKENS * points + extra


def note_size(seconds):
    """(topics, tokens) for the notes of a part of this length: one topic per 4 minutes (at least two), each with up
    to three points, and room for the decisions, action items and open questions."""
    topics = max(2, round(seconds / TOPIC_S))
    return topics, min(NOTE_TOKENS_MAX, 150 + 130 * topics)


# ---------------------------------------------------------------------------------------------- prompts
def system_prompt(lang_code, spelling_variant=None):
    name = OUTPUT_LANGS[lang_code]
    extra = " Use written Chinese, not colloquial Cantonese." if lang_code.startswith("zh") else ""
    if lang_code == "en" and spelling_variant in spelling.NAMES:
        extra = (f" Use {spelling.NAMES[spelling_variant]} English spelling (for example: "
                 f"{spelling.EXAMPLES[spelling_variant]}).")
    return ("You write meeting summaries from transcripts made by speech recognition on the user's computer. "
            "Use only what the transcript says. Never invent names, numbers, dates, decisions or tasks. "
            "The transcript can contain recognition errors: when a word is clearly misheard, use the most likely "
            "meaning; when you are unsure, keep the wording of the transcript. "
            f"Write in {name}.{extra}")


def _speakers_rule(opts, inline=False):
    if not opts.get("speakers"):
        return ""
    where = ("In the transcript, each speaker's words start with the speaker's name." if inline
             else "Transcript lines start with the speaker's name.")
    return (f"\n\n{where} Use these names to say who said, decided or will do "
            "something. A name such as \"Speaker 2\" means a person whose name is not known: keep it as it is and do "
            "not guess a real name.")


def _user_rule(opts):
    if (opts.get("instructions") or "").strip():
        return "\n\nFurther instructions from the user:\n" + opts["instructions"].strip()
    return ""


def section_instructions(opts, sections=None, points=None):
    h = HEADINGS[opts["lang"]]
    ln = LENGTHS.get(opts.get("length"), LENGTHS["standard"])
    if points is None:
        points = point_count(opts.get("length"), opts.get("minutes", 0), opts.get("max_tokens") or 0)
    lines = []
    chosen = sections if sections is not None else [s for s in SECTIONS if s in (opts.get("sections") or SECTIONS)]
    for sec in chosen:
        each = ", each ending with its time [hh:mm:ss]" if opts.get("times") else ""
        what = SECTION_HELP[sec].format(len_overview=ln["overview"], len_bullets=f"about {points} bullet points, "
                                        "spread over the whole meeting", none=h["none"], each=each)
        lines.append(f"## {h[sec]}\n({what})")
    text = ("Write the summary in Markdown with exactly these headings, in this order:\n\n" + "\n\n".join(lines))
    if opts.get("times"):
        text += ("\n\nEnd every bullet point with the time where it is discussed, copied from the transcript, "
                 "in the form [hh:mm:ss].")
    else:
        text += "\n\nDo not add times."
    text += _speakers_rule(opts) + _user_rule(opts)
    text += "\n\nWrite only the summary, with no introduction."
    return text


def build_prompt(family, system, user):
    f = FAMILIES[family]
    return f["start"].format(system=system, user=user)


def single_prompt(opts, lines):
    head = f"Transcript of {opts.get('file') or 'a meeting'} ({opts.get('duration_text', '')})"
    if opts.get("transcript_lang_name"):
        head += f", spoken in {opts['transcript_lang_name']}"
    user = head + ":\n\n" + "\n".join(lines) + "\n\n---\n" + section_instructions(opts)
    return build_prompt(opts["family"], system_prompt(opts["lang"], opts.get("spelling")), user)


def _span(lines):
    first = TIME_RE.search(lines[0]).group(0) if lines and TIME_RE.search(lines[0]) else ""
    last = TIME_RE.search(lines[-1]).group(0) if lines and TIME_RE.search(lines[-1]) else ""
    return first, last


# the example in the part prompt shows the form only; a bullet that repeats it is dropped from the notes
EXAMPLE_BULLETS = ("Delivery dates", "The supplier's parts will arrive two weeks late, Ben says",
                   "The first shipment moves to the end of March")


def part_prompt(opts, lines, i, n, topics=4):
    """Notes on one part, under the same headings as the summary, so the program can keep every decision and task.
    `lines` are the part's paragraphs (part_lines)."""
    h = HEADINGS[opts["lang"]]
    first, last = _span(lines)
    user = (f"This is part {i} of {n} of the transcript of {opts.get('file') or 'a meeting'} ({first} to {last}):\n\n"
            + "\n".join(lines) + "\n\n---\n"
            f"Write notes on this part in {OUTPUT_LANGS[opts['lang']]}.\n\n"
            f"1. Group the discussion into at most {topics} topics: subjects the speakers talked about for a while. "
            "Give each topic a short title in your own words (2 to 6 words). A title is never a speaker's name and "
            "never a line of the transcript.\n"
            "2. Under each topic, write up to three indented bullets that sum up in your own words what was said: "
            "facts, figures, proposals and views, and who said them. Do not quote the transcript. Leave out "
            "greetings, small talk and remarks about the room or the equipment.\n"
            "3. Under the other headings list only: decisions, what the meeting agreed or chose (not what was "
            "discussed); action items, tasks someone was given or offered to do, as \"Who: what to do (by when, if "
            "a date is given)\", with the person's name in place of Who; open questions, questions or issues left without an answer. Do not repeat the topic "
            "bullets there.\n\n"
            "Use exactly these four headings, in this order, and end every bullet with the time [hh:mm:ss] where it "
            f"is discussed. Under a heading with nothing to list, write only \"{h['none']}\"\n\n"
            f"## {h['part_topics']}\n## {h['decisions']}\n## {h['actions']}\n## {h['questions']}\n\n"
            "For example, a topic looks like this:\n"
            f"- {EXAMPLE_BULLETS[0]} [00:12:40]\n"
            f"  - {EXAMPLE_BULLETS[1]} [00:13:05]\n"
            f"  - {EXAMPLE_BULLETS[2]} [00:13:30]\n\n"
            "Write only the notes. Do not add anything that is not in this part."
            + _speakers_rule(opts, inline=True) + _user_rule(opts))
    return build_prompt(opts["family"], system_prompt(opts["lang"], opts.get("spelling")), user)


def final_prompt(opts, topic_text, lists_text, sections, points):
    """The summary paragraph and the key points, written from the topics of every part."""
    user = (f"Below are notes on the topics of one meeting ({opts.get('file') or 'a meeting'}, "
            f"{opts.get('duration_text', '')}), part by part in time order. Each note ends with the time it refers "
            "to.\n\n" + topic_text
            + (("\n\nDecisions, action items and open questions found in the meeting:\n" + lists_text)
               if lists_text else "")
            + "\n\n---\nWrite the summary of the whole meeting from these notes.\n"
            + section_instructions(opts, sections=sections, points=points))
    return build_prompt(opts["family"], system_prompt(opts["lang"], opts.get("spelling")), user)


def condense_prompt(opts, notes, bullets):
    """Topics that do not fit in one request are shortened in groups (decisions and tasks never are)."""
    h = HEADINGS[opts["lang"]]
    user = ("Below are notes on the topics of consecutive parts of one meeting. Each note ends with its time.\n\n"
            + "\n\n".join(notes) + "\n\n---\n"
            f"Shorten them in {OUTPUT_LANGS[opts['lang']]} to about {bullets} bullet points under the heading "
            f"\"## {h['part_topics']}\", keeping every topic and the time of each point [hh:mm:ss]. "
            "Write only the bullet points.")
    return build_prompt(opts["family"], system_prompt(opts["lang"], opts.get("spelling")), user)


# kept for the version 2.3.0 notes path (a transcript that does not fit, read in parts by size only)
def reduce_prompt(opts, notes):
    user = (f"Below are notes on consecutive parts of one meeting ({opts.get('file') or 'a meeting'}, "
            f"{opts.get('duration_text', '')}). Each note ends with the time it refers to.\n\n" + "\n\n".join(notes)
            + "\n\n---\nWrite the summary of the whole meeting from these notes.\n" + section_instructions(opts))
    return build_prompt(opts["family"], system_prompt(opts["lang"], opts.get("spelling")), user)


# ---------------------------------------------------------------------------------------------- splitting
def split_parts(lines, counts, budget):
    """Greedy split of transcript lines into parts that fit the token budget (a very long line is cut)."""
    parts, cur, size = [], [], 0
    for line, n in zip(lines, counts):
        if n > budget:  # one paragraph larger than a whole part: cut it by characters
            step = max(200, int(len(line) * budget / n * 0.9))
            pieces = [line[k:k + step] for k in range(0, len(line), step)]
            for p in pieces:
                if cur:
                    parts.append(cur)
                parts.append([p])
                cur, size = [], 0
            continue
        if size + n > budget and cur:
            parts.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += n
    if cur:
        parts.append(cur)
    return parts


def line_time(line):
    m = TIME_RE.search(line or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


def split_by_time(lines, counts, budget, part_s=PART_S):
    """Parts of about part_s seconds, cut between lines; a part that does not fit the budget is cut by size too."""
    groups, cur, start = [], [], None
    for line, n in zip(lines, counts):
        t = line_time(line)
        if cur and t is not None and start is not None and t - start >= part_s:
            groups.append(cur)
            cur, start = [], None
        if start is None:
            start = t
        cur.append((line, n))
    if cur:
        groups.append(cur)
    parts = []
    for g in groups:
        parts.extend(split_parts([x for x, _ in g], [n for _, n in g], budget))
    return parts


# ---------------------------------------------------------------------------------------------- notes
ANY_TIME_RE = re.compile(r"[\[(（【]\s*(\d{1,2}:\d{2}:\d{2})\s*[\])）】]")
NONE_LINES = {v["none"].strip(" .。") for v in HEADINGS.values()} | {"None", "None mentioned", "Aucun", "無", "无"}
# what models write instead of "None mentioned." ("No decisions were made", "Aucune décision", "沒有決定")
NONE_RE = re.compile(
    r"^(?:none|nothing|n/?a|"
    r"(?:there (?:were|was|are|is) )?no (?:decisions?|tasks?|action items?|actions?|(?:open )?questions?|issues?)"
    r"(?: (?:were|was))?(?: (?:mentioned|made|given|raised|recorded|noted|found|left open|discussed))?"
    r"(?: in this part)?|"
    r"aucun(?:e)?(?: \w+)?(?: \w+)?|"
    r"(?:沒有|没有|無|无)(?:提及|提到|決定|决定|待辦事項|待办事项|問題|问题|任務|任务)?)$", re.I)

TEMPLATE_RE = re.compile(r"\s*\((?:by when, if a date is given|by when)\)", re.I)  # copied from the prompt


def is_none(body):
    """A bullet that only says the section is empty."""
    b = TIME_RE.sub("", ANY_TIME_RE.sub("", body)).strip(" .。:：-*")
    return b in NONE_LINES or bool(NONE_RE.match(b))


def is_example(body):
    b = TIME_RE.sub("", body).strip(" .")
    return any(b.lower() == e.lower() for e in EXAMPLE_BULLETS)


def is_trivial(body):
    """A bullet that only copies an acknowledgement, such as "Marketing: Okay." [01:00:40]."""
    b = TIME_RE.sub("", body).strip()
    b = re.sub(r"^[^:：]{1,40}[:：]\s*", "", b) if re.match(r"^[^:：]{1,40}[:：]\s", b) else b
    return backchannel(b)
BULLET_RE = re.compile(r"^(\s*)(?:[-*•]|\d{1,2}[.)])\s+(.*\S)\s*$")


def _heading_key(title, lang):
    """Which section a heading names, in the summary language or in English."""
    t = re.sub(r"[#*:：\s]+", " ", title).strip().lower()
    for code in (lang, "en"):
        h = HEADINGS[code]
        for key in ("part_topics", "topics", "decisions", "actions", "questions", "overview", "key_points"):
            if t == h[key].strip(" .。").lower():
                return "topics" if key == "part_topics" else key
    for word, key in (("topic", "topics"), ("decision", "decisions"), ("action", "actions"), ("task", "actions"),
                      ("question", "questions"), ("key point", "key_points"), ("summary", "overview")):
        if word in t:
            return key
    return None


def parse_notes(text, lang):
    """A part's notes as {'topics': [{'title', 't', 'points': [(text, t)]}], 'decisions': [(text, t)], ...}."""
    out = {"topics": [], "decisions": [], "actions": [], "questions": []}
    section = "topics"
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            key = _heading_key(line.lstrip("# "), lang)
            if key in out:
                section = key
            elif key in ("overview", "key_points"):
                section = "topics"
            continue
        m = BULLET_RE.match(line)
        body = (m.group(2) if m else line.strip()).strip()
        body = re.sub(r"^\*\*(.+?)\*\*", r"\1", body).strip()
        if not body or is_none(body) or is_example(body) or is_trivial(body):
            continue
        t = line_time(body)
        if section == "topics":
            indented = bool(m and len(m.group(1).replace("\t", "    ")) >= 2)
            if indented and out["topics"]:
                out["topics"][-1]["points"].append((body, t))
            elif m or not out["topics"]:
                title = re.sub(r"\s*[:：]\s*$", "", body)
                out["topics"].append({"title": title, "t": t, "points": []})
            else:
                out["topics"][-1]["points"].append((body, t))
        else:
            body = re.sub(r"^(?:who|qui|誰|谁)\s*[:：]\s*", "", body, flags=re.I)  # the prompt's "Who:" copied
            body = TEMPLATE_RE.sub("", body)
            if m and len(m.group(1).replace("\t", "    ")) >= 2 and out[section]:
                # an indented bullet under a decision or task adds detail to it: one item, not two
                head, ht = out[section][-1]
                out[section][-1] = (f"{TIME_RE.sub('', head).strip().rstrip('.:')} — {body}",
                                    t if t is not None else ht)
                continue
            out[section].append((body, t))
    return out


def _words(text):
    t = TIME_RE.sub(" ", text.lower())
    if re.search(r"[一-鿿]", t):
        return set(ch for ch in t if "一" <= ch <= "鿿")
    return set(re.findall(r"[a-zà-ÿ0-9']+", t))


def same_item(a, b):
    """Two bullets say the same: the same words, or close in time and sharing most of their words."""
    wa, wb = _words(a[0]), _words(b[0])
    if not wa or not wb:
        return a[0].strip().lower() == b[0].strip().lower()
    if wa == wb:
        return True
    if a[1] is None or b[1] is None or abs(a[1] - b[1]) > MERGE_S:
        return False
    return len(wa & wb) / len(wa | wb) >= MERGE_WORDS


def merge_items(items):
    """Every item once, in time order (items without a time keep their place after the timed ones before them)."""
    keyed = sorted(enumerate(items), key=lambda x: (x[1][1] if x[1][1] is not None else float("inf"), x[0]))
    kept = []
    for _, it in keyed:
        if any(same_item(it, k) for k in kept):
            continue
        kept.append(it)
    return kept


# ---------------------------------------------------------------------------------------------- assembling
def _split_sections(text, lang):
    """The model's Markdown cut at its '## ' headings: {section key: body}; text before any heading is 'overview'."""
    out, key, buf = {}, "overview", []
    for line in (text or "").splitlines():
        if re.match(r"^#{1,3}\s", line):
            if buf:
                out.setdefault(key, "\n".join(buf).strip())
            key = _heading_key(line.lstrip("# "), lang) or key
            buf = []
            continue
        buf.append(line)
    if buf:
        out.setdefault(key, "\n".join(buf).strip())
    return {k: v for k, v in out.items() if v}


def topics_markdown(topics, lang, mark=False):
    """Topics as "### title [time]" with their points. Two or more topics in a row without points (flat notes) are
    bullets under a heading with their stretch of time, "### [00:15:00] – [00:27:30]"; as bullets after a topic with
    points they read like more points of that topic."""
    h = HEADINGS[lang]
    out = []

    def titled(tp):
        title = tp["title"]
        if tp.get("t") is not None and not TIME_RE.search(title):
            title += f" [{media.fmt_clock(tp['t'])}]"
        return title + (f" ({h['from_notes']})" if mark else "")

    i = 0
    while i < len(topics):
        j = i
        while j < len(topics) and not topics[j]["points"]:
            j += 1
        if j - i >= 2:
            ts = [tp["t"] for tp in topics[i:j] if tp.get("t") is not None]
            head = f"[{media.fmt_clock(min(ts))}] – [{media.fmt_clock(max(ts))}]" if ts else h["topics"]
            out += ["", f"### {head}"] + [f"- {titled(tp)}" for tp in topics[i:j]]
            i = j
            continue
        tp = topics[i]
        out += ["", f"### {titled(tp)}"] + [f"- {p}" for p, _ in tp["points"]]
        i += 1
    return "\n".join(out).strip()


def assemble(opts, model_text, lists, topics, sections, with_topics):
    """The final Markdown: the model's summary paragraph and key points, then the program's lists and topics."""
    h = HEADINGS[opts["lang"]]
    parts = _split_sections(clean_output(model_text), opts["lang"]) if model_text else {}
    out = []
    listed = [x for k in LISTS for x in (lists.get(k) or [])]
    for sec in sections:
        if sec in ("overview", "key_points"):
            body = parts.get(sec, "")
            if sec == "key_points" and body and listed:  # the lists below already hold these
                keep = []
                for line in body.splitlines():
                    m = BULLET_RE.match(line)
                    if m and any(same_item((m.group(2), line_time(m.group(2))), x) for x in listed):
                        continue
                    keep.append(line)
                body = "\n".join(keep).strip()
            if not body and sec == "overview" and not any(s in parts for s in ("overview", "key_points")):
                body = clean_output(model_text or "")
            out += [f"## {h[sec]}", body or h["none"], ""]
        else:
            items = lists.get(sec) or []
            out += [f"## {h[sec]}"] + ([f"- {x}" for x, _ in items] or [h["none"]]) + [""]
    if with_topics and topics:
        out += [f"## {h['topics']}", topics_markdown(topics, opts["lang"]), ""]
    return "\n".join(out).strip()


# ---------------------------------------------------------------------------------------------- coverage
def holes(summary_text, line_times, gap_s):
    """Stretches of the meeting without a point: [(from, to)] between two neighbouring times of the summary (or the
    meeting's start and end) that are more than gap_s apart and hold speech no point is near (within gap_s / 2).
    A long silence between two points is therefore not a hole."""
    if not line_times:
        return []
    ts = sorted(set(times_in(summary_text)))
    start, end = min(line_times), max(line_times)
    near = gap_s / 2

    def uncovered(t):
        return not any(abs(t - s) <= near for s in ts)

    marks = sorted(set([start] + [t for t in ts if start <= t <= end] + [end]))
    found = []
    for a, b in zip(marks, marks[1:]):
        if b - a > gap_s and any(a <= t <= b and uncovered(t) for t in line_times):
            found.append((a, b))
    return found


def coverage_text(gap_min, hole_list, filled=0):
    if not hole_list:
        return f"points at least every {gap_min} minutes"
    span = ", ".join(f"{media.fmt_clock(a)}–{media.fmt_clock(b)}" for a, b in hole_list[:3])
    more = f" and {len(hole_list) - 3} more" if len(hole_list) > 3 else ""
    return f"no point between {span}{more}"


# ---------------------------------------------------------------------------------------------- clean-up
def clean_output(text):
    """Model markers out; times in any bracket style become [hh:mm:ss]; repeated bullets and a stray
    'None mentioned' under a heading that has points are dropped."""
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    t = re.sub(r"<\|channel>.*?<channel\|>", "", t, flags=re.S)
    for tag in ("<|im_end|>", "<turn|>", "<|turn>", "<end_of_turn>", "<think>", "</think>"):
        t = t.replace(tag, "")
    t = t.strip()
    if t.startswith("```") and t.endswith("```"):
        t = re.sub(r"^```[a-z]*\s*", "", t).rstrip("`").strip()
    t = ANY_TIME_RE.sub(lambda m: "[" + _pad_time(m.group(1)) + "]", t)
    t = TEMPLATE_RE.sub("", t)
    out, seen, section = [], set(), []
    for line in t.splitlines() + ["## "]:
        if line.startswith("#"):
            has_points = any(x.lstrip().startswith(("-", "*", "•")) for x in section)
            for x in section:
                if has_points and x.strip(" -*•.。").strip() in NONE_LINES:
                    continue
                out.append(x)
            out.append(line)
            section, seen = [], set()
            continue
        key = re.sub(r"\s+", " ", line.strip(" -*•")).strip()
        if line.lstrip().startswith(("-", "*", "•")) and key:
            if key in seen:
                continue
            seen.add(key)
        section.append(line.rstrip())
    return "\n".join(out[:-1]).strip()


def _pad_time(t):
    h, m, s = t.split(":")
    return f"{int(h):02d}:{m}:{s}"


def strip_times(text):
    return re.sub(r"\s*\[\d{2}:\d{2}:\d{2}\]", "", text)


# ---------------------------------------------------------------------------------------------- run
def run(model, blocks, opts, emit, cancel):
    """Write the summary. emit(kind, *args): ("stage", text), ("progress", fraction), ("text", new_text),
    ("reset_text",). Returns (summary text, statistics)."""
    t0 = time.perf_counter()
    lines = transcript_lines(blocks)
    if not lines:
        raise ValueError("The transcript is empty.")
    fam = FAMILIES[opts["family"]]
    length = opts.get("length") if opts.get("length") in LENGTHS else "standard"
    line_times = [t for t in (line_time(x) for x in lines) if t is not None]
    seconds = max(float(opts.get("duration_s") or 0), float(max(line_times) if line_times else 0))
    minutes = seconds / 60
    opts = dict(opts, length=length, minutes=minutes)
    user_max = int(opts.get("max_tokens") or 0)
    points = point_count(length, minutes, user_max)
    sections = [s for s in SECTIONS if s in (opts.get("sections") or SECTIONS)]
    gen = {"temperature": float(opts.get("temperature", 0.3)), "top_k": fam["top_k"], "top_p": fam["top_p"],
           "min_p": fam["min_p"], "repeat_penalty": 1.05}
    stats = {"prompt_tokens": 0, "output_tokens": 0, "prompt_s": 0.0, "gen_s": 0.0, "parts": 1, "points": points}
    cap = max(256, model.n_ctx // 2)
    reserve = TEMPLATE_RESERVE + model.count(opts.get("instructions") or "")
    long_meeting = seconds >= LONG_MEETING_S
    st = {}
    max_out = min(cap, user_max or output_tokens(length, minutes, points, lists=True))
    full = None if long_meeting else single_prompt(opts, lines)
    if full is not None and model.count(full) <= model.n_ctx - max_out - 64:
        # ---------------------------------------------------------------- one pass
        emit("stage", "Reading the transcript")
        text, st = model.generate(full, max_tokens=max_out, on_prompt=lambda d, t: emit("progress", 0.85 * d / t),
                                  on_text=lambda s: emit("text", s), **gen)
        _add(stats, st)
        text = clean_output(text)
        parts_notes = None
        found_lists = _split_sections(text, opts["lang"])
        for k in ("decisions", "actions"):
            if k in sections:
                stats[k] = sum(1 for x in (found_lists.get(k) or "").splitlines() if BULLET_RE.match(x))
    else:
        # ---------------------------------------------------------------- parts with structured notes
        emit("stage", "Measuring the transcript")
        counts = [model.count(x) + 1 for x in lines]
        part_budget = max(512, model.n_ctx - NOTE_TOKENS_MAX - reserve - 64)
        parts = split_by_time(lines, counts, part_budget)
        n = len(parts)
        stats["parts"] = n
        parts_notes = []
        for i, part in enumerate(parts, 1):
            a, b = line_time(part[0]), line_time(part[-1])
            span = (f" ({media.fmt_clock(a)}–{media.fmt_clock(b)})" if a is not None and b is not None else "")
            emit("stage", f"Reading part {i} of {n}{span}")
            part_s = (b - a + 30) if a is not None and b is not None else PART_S
            n_topics, note_tokens = note_size(part_s)
            base = 0.85 * (i - 1) / n
            paras = part_lines(part)
            if not paras:  # nothing but acknowledgements
                parts_notes.append(parse_notes("", opts["lang"]))
                continue
            note, st = model.generate(part_prompt(opts, paras, i, n, n_topics), max_tokens=note_tokens,
                                      on_prompt=lambda d, t, b0=base: emit("progress", b0 + 0.8 * 0.85 / n * d / t),
                                      **gen)
            _add(stats, st)
            if st.get("stopped"):  # the last line was cut off
                note = note.rsplit("\n", 1)[0] if "\n" in note.strip() else note
            parsed = parse_notes(clean_output(note), opts["lang"])
            for tp in parsed["topics"]:
                if tp["t"] is None:
                    tp["t"] = a
            parts_notes.append(parsed)
        lists = {k: merge_items([x for p in parts_notes for x in p[k]]) for k in LISTS}
        topics = [tp for p in parts_notes for tp in p["topics"]]
        want = [s for s in sections if s in ("overview", "key_points")]
        text = ""
        if want:
            fin_out = min(cap, user_max or output_tokens(length, minutes, points, lists=False))
            topic_notes = [topics_markdown(p["topics"], opts["lang"]) for p in parts_notes if p["topics"]]
            budget_final = model.n_ctx - fin_out - 64
            # topics only: given the lists too, a small model copied every decision and task into the key points
            prompt = final_prompt(opts, "\n\n".join(topic_notes), "", want, points)
            while model.count(prompt) > budget_final and len(topic_notes) > 1:
                emit("stage", "Combining the notes")
                groups, cur, size = [], [], 0
                for nt in topic_notes:
                    c = model.count(nt)
                    if size + c > part_budget and cur:
                        groups.append(cur)
                        cur, size = [], 0
                    cur.append(nt)
                    size += c
                if cur:
                    groups.append(cur)
                if len(groups) == len(topic_notes):  # each note alone is too long: keep the first lines of each
                    topic_notes = ["\n".join(nt.splitlines()[:max(3, len(nt.splitlines()) // 2)]) for nt in topic_notes]
                else:
                    new = []
                    for g in groups:
                        t_, st = model.generate(condense_prompt(opts, g, max(6, points)), max_tokens=NOTE_TOKENS_MAX,
                                                **gen)
                        _add(stats, st)
                        new.append(clean_output(t_))
                    topic_notes = new
                prompt = final_prompt(opts, "\n\n".join(topic_notes), "", want, points)
            emit("stage", "Writing the summary")
            text, st = model.generate(prompt, max_tokens=fin_out,
                                      on_prompt=lambda d, t: emit("progress", 0.85 + 0.1 * d / t),
                                      on_text=lambda s: emit("text", s), **gen)
            _add(stats, st)
            if st.get("stopped") and "\n" in text.strip():
                # a small model may write far more key points than asked and run out of room: drop the cut-off
                # line, and say the summary was cut only if fewer key points than asked were written
                text = text.rstrip().rsplit("\n", 1)[0]
                got = sum(1 for x in (_split_sections(clean_output(text), opts["lang"]).get("key_points") or "")
                          .splitlines() if BULLET_RE.match(x))
                if "key_points" in want and got >= points:
                    st = dict(st, stopped=False)
        with_topics = bool(opts.get("topics", True)) and long_meeting
        text = assemble(opts, text, lists, topics, sections, with_topics)
        stats["decisions"], stats["actions"] = len(lists["decisions"]), len(lists["actions"])
    # ---------------------------------------------------------------- coverage of the meeting
    gap_min = COVER_GAP_MIN[length]
    found = holes(text, line_times, gap_min * 60)
    filled = 0
    if found and parts_notes and length in ("standard", "detailed"):
        fill = [tp for p in parts_notes for tp in p["topics"]
                if tp.get("t") is not None and any(a < tp["t"] < b for a, b in found)
                and tp["title"] not in text]
        if fill:
            h = HEADINGS[opts["lang"]]
            block = topics_markdown(fill, opts["lang"], mark=True)
            if f"## {h['topics']}" in text:
                text += "\n\n" + block
            else:
                text += f"\n\n## {h['topics']}\n" + block
            filled = len(fill)
            found = holes(text, line_times, gap_min * 60)
    stats["coverage"] = {"gap_min": gap_min, "holes": found, "filled": filled}
    if not opts.get("times"):
        text = strip_times(text)
    stats["seconds"] = time.perf_counter() - t0
    stats["truncated"] = bool(st.get("stopped"))
    emit("progress", 1.0)
    return text, stats


def _add(stats, st):
    for k in ("prompt_tokens", "output_tokens", "prompt_s", "gen_s"):
        stats[k] += st.get(k, 0)


def times_in(text):
    """Seconds of every [hh:mm:ss] in the summary (to make them clickable)."""
    return [int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in TIME_RE.findall(text)]


def stats_line(st, model_name=""):
    if not st:
        return ""
    sec = st.get("seconds", 0)
    gen = st.get("gen_s") or 0
    rate = f", {st['output_tokens'] / gen:.1f} tokens/s" if gen > 0 and st.get("output_tokens") else ""
    parts = f" · read in {st['parts']} parts" if st.get("parts", 1) > 1 else ""
    found = ""
    if "decisions" in st or "actions" in st:
        found = f" · {st.get('decisions', 0)} decisions, {st.get('actions', 0)} action items"
    cov = st.get("coverage") or {}
    covered = f" · {coverage_text(cov['gap_min'], cov.get('holes') or [])}" if cov.get("gap_min") else ""
    took = f"{int(sec // 60)} min {int(sec % 60)} s" if sec >= 60 else f"{sec:.0f} s"
    where = {"GPU": " · on the graphics chip", "CPU": " · on the processor"}.get(st.get("device"), "")
    return (f"{model_name} · {took}{parts}{found}{covered} · {st.get('prompt_tokens', 0):,} tokens read, "
            f"{st.get('output_tokens', 0):,} written{rate}{where}").strip(" ·")


def to_plain(md_text):
    """Markdown to plain text (headings without #, bullets as '- ', no ** markers)."""
    lines = []
    for line in (md_text or "").splitlines():
        s = re.sub(r"^#{1,6}\s*", "", line.rstrip())
        s = re.sub(r"^\s*[*•]\s+", "- ", s)
        lines.append(s.replace("**", ""))
    return "\n".join(lines).strip()
