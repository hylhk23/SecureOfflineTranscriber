"""AI summary of long meetings (2.4.2): the number of points grows with the recording, long recordings are read in
parts of about 15 minutes with structured notes, the program keeps every decision, action item and open question,
"Discussion by topic", and the check that every stretch of the meeting has a point."""
import os
import re
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

from sot import summary as S  # noqa: E402
from sot.media import fmt_clock  # noqa: E402


class PartModel:
    """Stands in for llm.Model. Part prompts get structured notes built from the part's own times; the final prompt
    gets a summary paragraph and key points at the times it is told to use."""

    def __init__(self, n_ctx=16384, final_times=None, flat=False, lang="en", wordy=False):
        self.n_ctx = n_ctx
        self.prompts = []
        self.final_times = final_times
        self.flat = flat
        self.lang = lang
        self.wordy = wordy

    def count(self, text):
        return len(text) // 4

    def generate(self, prompt, max_tokens=0, on_prompt=None, on_text=None, **kw):
        self.prompts.append((prompt, max_tokens))
        if on_prompt:
            on_prompt(1, 1)
        h = S.HEADINGS[self.lang]
        if "This is part" in prompt:
            i = int(re.search(r"This is part (\d+) of", prompt).group(1))
            times = [x for x in re.findall(r"\[(\d\d:\d\d:\d\d)\]", prompt.split("---")[0])]
            t0, t1 = times[0], times[len(times) // 2]
            if self.flat:
                out = (f"- Topic {i} about the plan [{t0}]\n- Another remark {i} [{t1}]\n"
                       f"## Decisions\n- Decision {i}: ship batch {i} [{t1}]\n- Keep the March date [{t0}]\n"
                       f"## Action items\n- Ben: call supplier {i} [{t1}]\n## Open questions\nNone mentioned.")
            else:
                out = (f"## {h['part_topics']}\n- Topic {i} [{t0}]\n  - Point {i}a was raised [{t0}]\n"
                       f"  - Point {i}b followed [{t1}]\n"
                       + "".join(f"  - A long point about the plan and its many details, number {k} [{t1}]\n"
                                 for k in range(12 if self.wordy else 0))
                       + 
                       f"## {h['decisions']}\n- Decision {i}: ship batch {i} [{t1}]\n"
                       f"- Keep the March date [{t0}]\n"
                       f"## {h['actions']}\n- Ben: call supplier {i} by Friday [{t1}]\n"
                       f"## {h['questions']}\n{h['none']}")
        elif "Below are notes on the topics" in prompt:
            times = self.final_times or re.findall(r"\[(\d\d:\d\d:\d\d)\]", prompt)
            pts = "\n".join(f"- Key point {k} [{t}]" for k, t in enumerate(times, 1))
            out = f"## {h['overview']}\nThe meeting covered the plan.\n## {h['key_points']}\n{pts}"
            out += f"\n## {h['decisions']}\n- A decision the model added [00:00:10]"  # the program's lists win
        elif "Shorten them" in prompt:
            out = "- Condensed topic [00:05:00]"
        else:  # one pass
            out = (f"## {h['overview']}\nShort call.\n## {h['key_points']}\n- Point [00:00:20]\n"
                   f"## {h['decisions']}\n- Book the stand [00:01:40]\n- Print 500 copies [00:02:10]\n"
                   f"## {h['actions']}\n- Ann: send the slides [00:03:00]")
        if on_text:
            on_text(out)
        return out, {"prompt_tokens": self.count(prompt), "output_tokens": 50, "prompt_s": 0.1, "gen_s": 0.2,
                     "stopped": False}


def blocks(minutes, step=30):
    return [{"start": float(t), "text": f"We talked about item {t // 60} of the plan and the budget."}
            for t in range(0, int(minutes * 60), step)]


def opts(**kw):
    o = {"family": "qwen3", "lang": "en", "length": "standard", "sections": list(S.SECTIONS), "times": True,
         "instructions": "", "temperature": 0.3, "max_tokens": 0, "file": "board.mp3", "duration_text": "02:00:00",
         "transcript_lang_name": "English", "topics": True}
    o.update(kw)
    return o


def run(model, bl, **kw):
    events = []
    text, st = S.run(model, bl, opts(**kw), lambda *e: events.append(e), threading.Event())
    return text, st, events


# ------------------------------------------------------------------ sizes
def test_points_grow_with_the_recording():
    assert [S.point_count("standard", m) for m in (5, 30, 60, 120, 300)] == [8, 8, 10, 20, 30]
    assert [S.point_count("brief", m) for m in (10, 120, 300)] == [5, 6, 10]
    assert [S.point_count("detailed", m) for m in (10, 120, 240)] == [15, 40, 60]


def test_longest_summary_raises_the_points_and_never_lowers_them():
    assert S.point_count("standard", 10, 4096) == (4096 - 250) // 120 == 32
    assert S.point_count("standard", 120, 512) == 20           # a small limit does not lower the points
    assert S.point_count("detailed", 10, 8192) == S.MOST_POINTS


def test_note_size_follows_the_part_length():
    assert S.note_size(15 * 60) == (4, 150 + 4 * 130)      # one topic per 4 minutes, up to three points each
    assert S.note_size(60) == (2, 410)                      # at least two topics
    assert S.note_size(3 * 3600)[1] == S.NOTE_TOKENS_MAX


# ------------------------------------------------------------------ what a part looks like to the model
def test_a_part_is_given_as_paragraphs_of_a_minute_without_acknowledgements():
    """Regression (real model, 29 Nov 2026): given one line per remark, Qwen3-1.7B copied the lines ("Marketing:
    {gap} [00:00:06]", "User Interface: Mm-hmm.") as notes, ran out of room after 2 of 15 minutes and the summary
    copied them again. The part now reads as paragraphs of about a minute, without lines that only acknowledge."""
    lines = ["[00:00:00] Ann: Good morning, let's start with the launch plan.", "[00:00:04] Ben: Mm-hmm .",
             "[00:00:09] Ben: {vocalsound} The parts arrive two weeks late.", "[00:00:20] Ann: Okay , right .",
             "[00:01:05] Ann: So the first shipment moves to March.", "[00:01:30] 嗯", "[00:01:40] 好啊",
             "[00:01:50] Ben: Yes."]
    assert S.part_lines(lines) == [
        "[00:00:00] Ann: Good morning, let's start with the launch plan. Ben: The parts arrive two weeks late.",
        "[00:01:05] Ann: So the first shipment moves to March. Ben: Yes."]         # "Yes." answers: kept
    long = [f"[00:00:{s:02d}] Ann: " + "word " * 60 for s in range(0, 50, 5)]
    assert all(len(p) <= S.PARA_CHARS + 40 for p in S.part_lines(long))         # long paragraphs are cut
    assert S.part_lines(["[00:00:01] Mm-hmm .", "[00:00:02] Okay ."]) == []
    assert S.part_lines(["[00:00:01] No speaker here, just words."]) == ["[00:00:01] No speaker here, just words."]


def test_notes_drop_empty_section_words_the_example_and_copied_acknowledgements():
    notes = ("## Topics\n- Delivery dates [00:12:40]\n  - The first shipment moves to the end of March [00:13:30]\n"
             "- Battery life [00:20:00]\n  - Marketing: Okay . [00:20:05]\n  - Kinetic charging lasts years [00:21:00]\n"
             "## Decisions\n- No decision mentioned [00:00:00]\n- No decision on the colour yet [00:22:00]\n"
             "## Action items\n- None mentioned. [00:00:00]\n- There were no tasks given\n"
             "## Open questions\n- Aucune question\n- 沒有提及。\n- How long does the battery last? [00:23:00]")
    p = S.parse_notes(notes, "en")
    assert [tp["title"] for tp in p["topics"]] == ["Battery life [00:20:00]"]
    assert p["topics"][0]["points"] == [("Kinetic charging lasts years [00:21:00]", 1260)]
    assert p["decisions"] == [("No decision on the colour yet [00:22:00]", 1320)]   # a real point is kept
    assert p["actions"] == [] and p["questions"] == [("How long does the battery last? [00:23:00]", 1380)]


def test_detail_under_a_decision_joins_it_and_a_copied_who_is_dropped():
    notes = ("## Decisions\n- Kinetic charging [01:48:23]\n  - The manager confirms kinetic charging [01:48:30]\n"
             "- Rubber buttons [01:53:24]\n## Action items\n- Who: Ben, to call the supplier [01:56:45]")
    p = S.parse_notes(notes, "en")
    assert p["decisions"] == [("Kinetic charging — The manager confirms kinetic charging [01:48:30]", 6510),
                              ("Rubber buttons [01:53:24]", 6804)]
    assert p["actions"] == [("Ben, to call the supplier [01:56:45]", 7005)]


# ------------------------------------------------------------------ parts
def test_long_recording_is_cut_into_15_minute_parts_between_lines():
    lines = S.transcript_lines(blocks(120))
    parts = S.split_by_time(lines, [10] * len(lines), 10_000)
    assert len(parts) == 8 and sum(len(p) for p in parts) == len(lines)
    starts = [S.line_time(p[0]) for p in parts]
    assert starts == [i * 900 for i in range(8)]
    small = S.split_by_time(lines, [10] * len(lines), 100)  # a part that does not fit is cut by size too
    assert len(small) > 8 and all(sum(10 for _ in p) <= 100 for p in small)


def test_part_notes_are_read_by_heading_in_any_language():
    zh = S.HEADINGS["zh-hant"]
    notes = (f"## {zh['part_topics']}\n- 交貨日期 [00:12:40]\n  - 零件會遲兩星期 [00:13:05]\n- 預算 [00:14:00]\n"
             f"## {zh['decisions']}\n- 保留三月 [00:13:30]\n## {zh['actions']}\n{zh['none']}\n"
             f"## {zh['questions']}\n- 運費？ [00:14:20]")
    p = S.parse_notes(notes, "zh-hant")
    assert [t["title"] for t in p["topics"]] == ["交貨日期 [00:12:40]", "預算 [00:14:00]"]
    assert p["topics"][0]["points"] == [("零件會遲兩星期 [00:13:05]", 785)] and p["topics"][0]["t"] == 760
    assert p["decisions"] == [("保留三月 [00:13:30]", 810)] and p["actions"] == []
    assert p["questions"] == [("運費？ [00:14:20]", 860)]
    en = S.parse_notes("## Notes for part 2\n- **Budget** [00:20:00]\n## Key points\n- Plan [00:21:00]", "en")
    assert [t["title"] for t in en["topics"]] == ["Budget [00:20:00]", "Plan [00:21:00]"]


def test_repeats_are_merged_and_different_items_kept():
    items = [("Keep the March date [00:00:30]", 30), ("Ben: call the supplier [00:16:00]", 960),
             ("Keep the March date [00:15:10]", 910),                     # the same words later
             ("Ben: call the supplier today [00:16:40]", 1000),          # close in time, most words shared
             ("Ben: call the supplier today [01:30:00]", 5400),          # similar words, far apart: kept
             ("Ann: book the hall [00:40:00]", 2400)]
    kept = S.merge_items(items)
    assert [x for x, _ in kept] == ["Keep the March date [00:00:30]", "Ben: call the supplier [00:16:00]",
                                    "Ann: book the hall [00:40:00]", "Ben: call the supplier today [01:30:00]"]


# ------------------------------------------------------------------ whole runs
def test_two_hour_meeting_keeps_every_decision_and_task_and_adds_topics():
    m = PartModel()
    text, st, events = run(m, blocks(120))
    assert st["parts"] == 8 and st["points"] == 20
    part_prompts = [p for p, _ in m.prompts if "This is part" in p]
    assert len(part_prompts) == 8 and "## Topics" in part_prompts[0] and "## Action items" in part_prompts[0]
    for i in range(1, 9):                                                # nothing found in a part is dropped
        assert f"Decision {i}: ship batch {i}" in text and f"Ben: call supplier {i} by Friday" in text
        assert f"### Topic {i} [" in text and f"Point {i}b followed" in text
    assert text.count("Keep the March date") == 1                       # the same decision in every part, once
    assert "A decision the model added" not in text                     # the lists come from the notes
    final = [(p, n) for p, n in m.prompts if "Below are notes on the topics" in p]
    assert len(final) == 1 and "about 20 bullet points" in final[0][0] and "## Decisions" not in final[0][0]
    assert final[0][1] == S.output_tokens("standard", 120, 20, lists=False)
    order = [text.index(f"## {h}") for h in ("Summary", "Key points", "Decisions", "Action items", "Open questions",
                                              "Discussion by topic")]
    assert order == sorted(order) and "## Open questions\nNone mentioned." in text
    assert st["decisions"] == 9 and st["actions"] == 8
    assert st["coverage"] == {"gap_min": 10, "holes": [], "filled": 0}
    stages = [e[1] for e in events if e[0] == "stage"]
    assert "Reading part 3 of 8 (00:30:00–00:44:30)" in stages and stages[-1] == "Writing the summary"
    line = S.stats_line(dict(st, seconds=700), "Gemma 4 E4B")
    assert "read in 8 parts · 9 decisions, 8 action items · points at least every 10 minutes" in line


def test_a_stretch_without_points_is_named_and_filled_from_the_notes():
    m = PartModel(final_times=["00:00:30", "00:05:00"])                  # key points only at the start
    text, st, _ = run(m, blocks(120), topics=False, sections=["overview", "key_points"])
    assert "## Discussion by topic" in text and "(from the notes)" in text
    assert st["coverage"]["filled"] > 0 and st["coverage"]["holes"] == []
    m2 = PartModel(final_times=["00:00:30", "00:05:00"])
    text2, st2, _ = run(m2, blocks(120), topics=False, sections=["overview", "key_points"], length="brief")
    assert "(from the notes)" not in text2 and st2["coverage"]["holes"]   # Brief: named only
    assert S.coverage_text(20, st2["coverage"]["holes"]).startswith("no point between 00:05:00–")


def test_flat_notes_still_give_topics_decisions_and_tasks():
    m = PartModel(flat=True)
    text, st, _ = run(m, blocks(60))
    assert st["parts"] == 4 and "- Topic 2 about the plan [00:15:00]" in text
    # topics without points: bullets under one heading with their stretch of time, not a heading each
    assert text.count("\n### ") == 1 and "### [00:00:00] – [00:51:00]" in text
    assert "Decision 4: ship batch 4" in text and "Ben: call supplier 1" in text


def test_final_pass_gets_topics_only_and_key_points_do_not_repeat_the_lists():
    """Regression (real model, 29 Nov 2026): given the decisions and tasks with the topics, Qwen3-1.7B copied all of
    them into the key points (63 instead of 21), and the summary ran out of room."""

    class Copier(PartModel):
        def generate(self, prompt, max_tokens=0, **kw):
            if "Below are notes on the topics" in prompt:
                self.prompts.append((prompt, max_tokens))
                out = ("## Summary\nThe plan.\n## Key points\n- Key point about topic 1 [00:00:00]\n"
                       "- Decision 3: ship batch 3 [00:22:30]\n- Ben: call supplier 2 by Friday [00:22:30]\n")
                return out, {"prompt_tokens": 1, "output_tokens": 9, "prompt_s": 0, "gen_s": 0, "stopped": False}
            return super().generate(prompt, max_tokens, **kw)

    m = Copier()
    text, st, _ = run(m, blocks(60))
    final = [p for p, _ in m.prompts if "Below are notes on the topics" in p][0]
    assert "Decision 1: ship batch 1" not in final and "Ben: call supplier" not in final
    kp = text.split("## Key points")[1].split("## ")[0]
    assert "Key point about topic 1" in kp and "Decision 3" not in kp and "supplier 2" not in kp
    assert "- Decision 3: ship batch 3 [00:36:00]" in text.split("## Decisions")[1]   # still in its own list


def test_many_key_points_cut_off_are_not_reported_as_a_cut_summary():
    """Regression (real model, 29 Nov 2026): Qwen3-1.7B wrote 50 key points for 21 asked and was cut off in the
    middle of a line; the cut line was shown and the program said the summary was cut short."""

    class Long(PartModel):
        def generate(self, prompt, max_tokens=0, **kw):
            if "Below are notes on the topics" in prompt:
                pts = "\n".join(f"- Point number {k} about the plan [00:{k:02d}:00]" for k in range(40))
                out = f"## Summary\nThe plan.\n## Key points\n{pts}\n- Financial conc"
                return out, {"prompt_tokens": 1, "output_tokens": max_tokens, "prompt_s": 0, "gen_s": 0,
                             "stopped": True}
            return super().generate(prompt, max_tokens, **kw)

    text, st, _ = run(Long(), blocks(120))
    assert "Financial conc" not in text and "Point number 39" in text and not st["truncated"]

    class Short(Long):
        def generate(self, prompt, max_tokens=0, **kw):
            if "Below are notes on the topics" in prompt:
                return ("## Summary\nThe plan.\n## Key points\n- One [00:01:00]\n- Two",
                        {"prompt_tokens": 1, "output_tokens": max_tokens, "prompt_s": 0, "gen_s": 0, "stopped": True})
            return super().generate(prompt, max_tokens, **kw)

    text, st, _ = run(Short(), blocks(120))
    assert "- Two" not in text and st["truncated"]          # fewer points than asked: still said


def test_prompt_wording_copied_into_a_task_is_removed():
    p = S.parse_notes("## Action items\n- Design one product (by when, if a date is given) [00:34:27]", "en")
    assert p["actions"] == [("Design one product [00:34:27]", 2067)]
    assert S.clean_output("## Action items\n- Ann: send it (by when, if a date is given) [00:01:00]") == \
        "## Action items\n- Ann: send it [00:01:00]"


def test_topics_with_and_without_points_in_one_list():
    tps = [{"title": "Budget", "t": 60, "points": [("Ten thousand [00:01:10]", 70)]},
           {"title": "Colours", "t": 300, "points": []},
           {"title": "Battery", "t": 600, "points": [("Kinetic [00:10:05]", 605)]},
           {"title": "Logo", "t": 900, "points": []}, {"title": "Shape", "t": 960, "points": []}]
    md = S.topics_markdown(tps, "en")
    assert md.split("\n\n") == ["### Budget [00:01:00]\n- Ten thousand [00:01:10]", "### Colours [00:05:00]",
                                 "### Battery [00:10:00]\n- Kinetic [00:10:05]",
                                 "### [00:15:00] – [00:16:00]\n- Logo [00:15:00]\n- Shape [00:16:00]"]


def test_short_call_is_one_pass_with_points_by_length():
    m = PartModel()
    text, st, _ = run(m, blocks(10), duration_text="00:10:00", duration_s=600)
    assert st["parts"] == 1 and len(m.prompts) == 1
    p, n = m.prompts[0]
    assert "about 8 bullet points" in p and "every decision made" in p and "Discussion by topic" not in p
    assert n == S.output_tokens("standard", 10, 8, lists=True)
    assert st["decisions"] == 2 and st["actions"] == 1 and "Discussion by topic" not in text


def test_times_off_leaves_no_times_but_still_checks_coverage():
    text, st, _ = run(PartModel(), blocks(45), times=False)
    assert not re.search(r"\[\d\d:\d\d:\d\d\]", text) and "coverage" in st


def test_chinese_summary_uses_chinese_headings_for_the_program_sections():
    m = PartModel(lang="zh-hant")
    text, st, _ = run(m, blocks(40), lang="zh-hant")
    zh = S.HEADINGS["zh-hant"]
    assert f"## {zh['decisions']}" in text and f"## {zh['topics']}" in text and f"## {zh['questions']}\n{zh['none']}" in text


def test_notes_that_do_not_fit_are_condensed_topics_only():
    m = PartModel(n_ctx=3000, wordy=True)
    text, st, events = run(m, blocks(120))
    assert any("Shorten them" in p for p, _ in m.prompts)
    assert ("stage", "Combining the notes") in events
    for i in range(1, 9):                                                # decisions never go through condensing
        assert f"Decision {i}: ship batch {i}" in text


def test_longest_summary_asks_for_more_points():
    m = PartModel()
    run(m, blocks(120), max_tokens=4096)
    final = [(p, n) for p, n in m.prompts if "Below are notes on the topics" in p][0]
    assert "about 32 bullet points" in final[0] and final[1] == 4096


def test_holes_only_count_stretches_with_speech():
    times = [0, 60, 120] + list(range(3600, 3700, 30))                 # silence from 2 to 60 minutes
    assert S.holes("[00:00:10] [01:00:30]", times, 600) == []
    assert S.holes("[00:00:10]", times, 600) == [(10, 3690)]          # speech at the end has no point
    assert S.holes("[00:00:10] [00:30:00]", list(range(0, 1800, 30)), 600) == [(10, 1770)]
    assert fmt_clock(3690) == "01:01:30"
