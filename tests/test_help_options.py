"""The help explains every setting (2.4.2): each Options field's choices, number range and default appear in its help
row, every row says what the setting does, the help names the current version, and names in the quick guide exist.
Until 2.4.1 the test only checked that a row existed for each setting key, so the help could drift from the dialog."""
import copy
import html
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HELP = open(os.path.join(ROOT, "app", "docs", "HELP.html"), encoding="utf-8").read()


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


ROWS = {}
for m in re.finditer(r'<tr id="set-([^"]+)">(.*?)</tr>', HELP, re.S):
    cells = re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)
    ROWS[m.group(1)] = {"label": text(cells[0]), "values": text(cells[1]), "effect": text(cells[2]),
                        "bold": [text(b) for b in re.findall(r"<strong>(.*?)</strong>", cells[1], re.S)]}


def _fields():
    """Every Options field with the setting key it writes (found by changing the field)."""
    from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QMessageBox, QSpinBox,
                                   QWidget)
    QApplication.instance() or QApplication([])
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    from sot import modellist
    from sot.modelmgr import ModelManager
    from sot.settings import Settings
    from sot.ui import options as O
    tmp = tempfile.mkdtemp()
    modellist.override_path = lambda: os.path.join(tmp, "models.json")
    s = Settings(path=os.path.join(tmp, "settings.json"))
    s.set("transcription.download_folder", os.path.join(tmp, "dl"))
    s.set("summary.enabled", True)
    dlg = O.OptionsDialog(None, s, ModelManager(s), 0)
    out = []
    for tab in (dlg.general, dlg.trans, dlg.vocab, dlg.output, dlg.advanced, dlg.summary, dlg.speakers):
        def stored():
            w = Settings(path=os.path.join(tmp, "x.json"), values=copy.deepcopy(s.values))
            tab.collect(w)
            return {k: json.dumps(v, sort_keys=True, default=str) for k, v in w.values.items()}
        base = stored()
        for w in tab.findChildren(QWidget):
            if isinstance(w, QComboBox) and w.count() > 1 and w.isEnabled():
                i = w.currentIndex()
                w.setCurrentIndex((i + 1) % w.count())
                after = stored()
                w.setCurrentIndex(i)
                kind, info = "list", [w.itemText(k) for k in range(w.count())]
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)) and w.isEnabled():
                v = w.value()
                w.setValue(w.maximum() if v != w.maximum() else w.minimum())
                after = stored()
                w.setValue(v)
                kind, info = "number", (w.minimum(), w.maximum(), w.specialValueText())
            elif isinstance(w, QCheckBox) and w.isEnabled():
                w.setChecked(not w.isChecked())
                after = stored()
                w.setChecked(not w.isChecked())
                kind, info = "tick", w.text()
            else:
                continue
            keys = [k for k in after if after[k] != base.get(k)]
            if len(keys) == 1:
                out.append((keys[0], kind, info))
    dlg.close()
    return out


FIELDS = _fields()


def _num(x):
    return float(str(x).replace("−", "-").replace(",", ""))


def test_every_choice_range_and_default_is_in_the_help():
    from sot.settings import DEFAULTS
    problems = []
    for key, kind, info in FIELDS:
        if key == "vocabulary.sets" and kind == "list":  # the set's language is stored inside the sets
            key = "vocabulary.scope"
        row = ROWS.get(key)
        if row is None:
            problems.append(f"{key}: no help row")
            continue
        values = row["values"].replace("−", "-").replace(",", "")
        if kind == "list" and key not in ("transcription.spelling_en", "transcription.per_language"):
            for item in info:
                core = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s*\(.*?\)\s*", " ", item)).strip()
                numbers = re.findall(r"\d+", core.replace(",", ""))
                if core.isdigit() and re.search(r"(\d+)\s*[–-]\s*(\d+)", values):  # "2–10" covers 2, 3 … 10
                    lo, hi = map(int, re.search(r"(\d+)\s*[–-]\s*(\d+)", values).groups())
                    if lo <= int(core) <= hi:
                        continue
                flat = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s*\(.*?\)\s*", " ", row["values"])).lower()
                if core.lower() not in flat and not (numbers and all(n in values for n in numbers)):
                    problems.append(f"{key}: choice {item!r} not in {row['values']!r}")
        if kind == "number":
            lo, hi, special = info
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", values)]
            want_lo = lo if not special else min(lo + 1, hi)
            if not any(abs(n - hi) < 1e-9 for n in nums) or not (special or any(abs(n - want_lo) < 1e-9 for n in nums)):
                problems.append(f"{key}: range {lo}–{hi} not in {row['values']!r}")
        d = DEFAULTS.get(key)
        if isinstance(d, bool) and row["bold"] and key != "advanced.offline":
            if not row["bold"][0].lower().startswith("on" if d else "off"):
                problems.append(f"{key}: default {d} but help says {row['bold'][0]!r}")
        elif isinstance(d, (int, float)) and not isinstance(d, bool) and row["bold"]:
            n = re.findall(r"-?\d+(?:\.\d+)?", row["bold"][0].replace("−", "-").replace(",", ""))
            if n and abs(float(n[0]) - float(d)) > 1e-9:
                problems.append(f"{key}: default {d} but help says {row['bold'][0]!r}")
    assert len(FIELDS) > 80 and not problems, problems


def test_every_row_says_what_the_setting_does():
    short = {k: r["effect"] for k, r in ROWS.items() if len(r["effect"].split()) < 6}
    assert not short, short


def test_help_names_the_current_version_and_no_old_title():
    from sot import VERSION
    assert f"<h1>Secure Offline Transcriber {VERSION}</h1>" in HELP
    assert not re.search(r"Secure Offline Transcriber \(\d+\.\d+\.\d+\)", HELP)  # a title-bar example goes stale


def test_quick_guide_and_rows_use_names_that_exist():
    guide = HELP[HELP.index('id="choose"'):HELP.index('id="menu-file"')]
    for old in ("Stereo to mono", "Process priority during a job:"):
        assert old not in guide, old
    assert 'id="set-advanced.priority"' not in HELP
    labels = {html.unescape(r["label"]).lower() for r in ROWS.values()}
    for name in re.findall(r"<em>([^<]+)</em>", guide):
        n = name.strip().lower()
        if n in ("cantonese", "accurate", "fast", "standard", "detailed", "dark") or ">" in n or "hear it" in n:
            continue
        if n.endswith("volume") or n.endswith("threshold") or n.endswith("timestamps") or "topic" in n:
            assert any(n in lab for lab in labels), name
