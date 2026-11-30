"""Themes (2.4.2): Follow Windows, Light, Dark and three low-glare themes. Every text colour reaches 4.5:1 on its
background and outlines of controls 3:1, with normal vision and under deutan and protan simulation (Machado 2009);
the amber and blue line tints stay CIEDE2000 24 or more apart, as in the system themes; switching a theme recolours
the open transcript and switching back restores the system's own look."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import colourmath as cm  # noqa: E402
from sot import themes  # noqa: E402

M = (None, cm.DEUTAN, cm.PROTAN)


def hexc(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def worst(fg, bg):
    return min(cm.contrast(cm.sim(fg, m), cm.sim(bg, m)) for m in M)


@pytest.mark.parametrize("tid", list(themes.LOW_GLARE))
def test_every_text_colour_of_a_low_glare_theme_reaches_4_5(tid):
    t = themes.LOW_GLARE[tid]
    p = {k: hexc(v) for k, v in t["palette"].items()}
    c = themes.colours(t["dark"], tid)
    base, win = p["Base"], p["Window"]
    pairs = {"text on input": (p["Text"], base), "text on window": (p["WindowText"], win),
             "text on buttons": (p["ButtonText"], p["Button"]), "text on alternate rows": (p["Text"], p["AlternateBase"]),
             "selected text": (p["HighlightedText"], p["Highlight"]), "tooltip": (p["ToolTipText"], p["ToolTipBase"]),
             "link": (p["Link"], base), "placeholder": (p["PlaceholderText"], base),
             "playing paragraph": (p["Text"], cm.over(tuple(p["Highlight"]) + (28,), base)),
             "playing sentence": (p["Text"], cm.over(tuple(p["Highlight"]) + (80,), base)),
             "unsure line": (p["Text"], cm.over(c["amber"], base)),
             "Not transcribed line": (p["Text"], cm.over(c["gap"], base)),
             "link on Not transcribed line": (hexc(c["link"]), cm.over(c["gap"], base)),
             "warning": (hexc(c["warn"]), win), "warning on input": (hexc(c["warn"]), base),
             "caution": (hexc(c["caution"]), base), "caution on window": (hexc(c["caution"]), win)}
    for i, m in enumerate(c["markers"]):
        pairs[f"speaker marker {i + 1}"] = (hexc(m), base)
    low = {k: round(worst(fg, bg), 2) for k, (fg, bg) in pairs.items() if worst(fg, bg) < 4.5}
    assert not low, low


@pytest.mark.parametrize("tid", list(themes.LOW_GLARE))
def test_outlines_and_tints_of_a_low_glare_theme(tid):
    t = themes.LOW_GLARE[tid]
    p = {k: hexc(v) for k, v in t["palette"].items()}
    c = themes.colours(t["dark"], tid)
    for bg in ("Window", "Base", "Button"):
        assert worst(hexc(t["outline"]), p[bg]) >= 3.0, bg
        assert worst(hexc(c["armed"]), p[bg]) >= 3.0, bg
    gap, amber = cm.over(c["gap"], p["Base"]), cm.over(c["amber"], p["Base"])
    assert min(cm.de2000(cm.lab(cm.sim(gap, m)), cm.lab(cm.sim(amber, m))) for m in M) >= 24


def test_shared_colours_are_used_unless_a_theme_needs_its_own():
    assert themes.colours(False, "light") == themes.LIGHT and themes.colours(True, "dark") == themes.DARK
    assert themes.colours(True, "system") == themes.DARK
    assert themes.colours(False, "green")["markers"] != themes.LIGHT["markers"]
    assert themes.colours(False, "softdark")["warn"] == themes.DARK["warn"]   # its background is dark
    assert themes.normal("purple") == "system" and themes.normal("paper") == "paper"
    assert [k for k, _ in themes.CHOICES] == ["system", "light", "dark", "paper", "green", "softdark"]


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _contrast(a, b):
    return cm.contrast([a.red(), a.green(), a.blue()], [b.red(), b.green(), b.blue()])


@pytest.mark.parametrize("tid", list(themes.LOW_GLARE))
def test_drawn_outlines_reach_3_to_1(tid):
    """What is drawn, not only the colour: the strongest pixel of each control's outline against the window."""
    app = _app()
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton,
                                   QSpinBox, QVBoxLayout, QWidget)
    from sot.ui import theming
    theming.apply(tid, app)
    try:
        page = QWidget()
        lay = QVBoxLayout(page)
        ws = [QCheckBox(), QRadioButton(), QLineEdit("abc"), QComboBox(), QSpinBox(), QPushButton("Apply"),
              QPlainTextEdit("notes")]                         # a multi-line text box's frame too
        for w in ws:
            lay.addWidget(w)
        page.resize(240, 300)
        page.show()
        app.processEvents()
        win = QColor(themes.LOW_GLARE[tid]["palette"]["Window"])
        for w in ws:
            img = w.grab().toImage()
            if isinstance(w, (QCheckBox, QRadioButton)):
                pts = [(x, y) for x in range(img.width()) for y in range(img.height())]
            else:
                pts = [(x, y) for x in range(img.width()) for y in (0, 1, img.height() - 2, img.height() - 1)]
            best = max(_contrast(img.pixelColor(x, y), win) for x, y in pts)
            assert best >= 3.0, (type(w).__name__, round(best, 2))
        # one outline only: the frameless text part inside a number box draws none of its own (a second, inner
        # outline was seen on the first build of the themes)
        inner = ws[4].findChild(QLineEdit).grab().toImage()
        base = QColor(themes.LOW_GLARE[tid]["palette"]["Base"])
        top = max(_contrast(inner.pixelColor(x, 0), base) for x in range(2, inner.width() - 2))
        assert top < 1.5, round(top, 2)
        page.close()
    finally:
        theming.apply("system", app)


def test_switching_themes_recolours_the_transcript_and_restores_the_system_look():
    app = _app()
    from PySide6.QtGui import QPalette
    from sot.ui import theming
    from sot.ui.transcript import TranscriptEdit
    theming.apply("system", app)
    native_style = app.style().name()
    native_base = app.palette().color(QPalette.Base).name()
    e = TranscriptEdit()
    e.speaker_names, e.speaker_order = {"S1": "Ann"}, []
    gap = {"id": 0, "start": 5.0, "end": 9.0, "seconds": 4.0, "ratio": 0.9, "ch": None, "speaker": "", "spk": None,
           "state": "open", "retry": None, "used_text": ""}
    from sot import transcript_check as tc
    e.set_blocks([{"start": 1.0, "end": 4.0, "text": "Unsure words.", "flag": "check", "spk": "S1"},
                  {"start": 5.0, "end": 9.0, "text": tc.note_text(gap), "flag": "gap", "gap": gap}])
    try:
        theming.apply("green", app)
        e.setPalette(app.palette())
        e.recolour()
        assert isinstance(app.style(), theming.OutlineStyle) and app.palette().color(QPalette.Base).name() == "#c7edcc"
        b0, b1 = e.document().firstBlock(), e.document().firstBlock().next()
        want_amber = themes.colours(False, "green")["amber"]
        assert b0.blockFormat().background().color().alpha() == want_amber[3]
        assert b1.blockFormat().background().color().alpha() == themes.colours(False, "green")["gap"][3]
        fmt = [f for f in _fragments(b1) if f.charFormat().anchorHref().startswith("t:")][-1]  # the "listen" link
        assert fmt.charFormat().foreground().color().name() == themes.colours(False, "green")["link"]
        shape, colour = e.marker_of("S1")
        assert colour == themes.colours(False, "green")["markers"][0]
    finally:
        theming.apply("system", app)
    assert app.style().name() == native_style and app.palette().color(QPalette.Base).name() == native_base
    assert themes.current() == "system"


def _fragments(block):
    out, it = [], block.begin()
    while not it.atEnd():
        out.append(it.fragment())
        it += 1
    return out


def test_options_offers_the_six_themes_and_stores_the_choice(tmp_path):
    _app()
    from sot import modellist
    from sot.modelmgr import ModelManager
    from sot.settings import Settings
    from sot.ui import options as O
    modellist.override_path = lambda: str(tmp_path / "models.json")
    s = Settings(path=str(tmp_path / "settings.json"))
    s.set("transcription.download_folder", str(tmp_path / "dl"))
    dlg = O.OptionsDialog(None, s, ModelManager(s), 0)
    items = [dlg.general.theme.itemText(i) for i in range(dlg.general.theme.count())]
    assert items == ["Follow Windows", "Light", "Dark", "Warm paper (low glare)", "Soft green (low glare)",
                     "Soft dark (low glare)"]
    dlg.general.theme.setCurrentIndex(dlg.general.theme.findData("paper"))
    dlg.general.collect(dlg.work)
    assert dlg.work.get("general.theme") == "paper"
    dlg.close()
