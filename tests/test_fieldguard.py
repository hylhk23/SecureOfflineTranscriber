"""Click a field before the mouse wheel can change it (2.4.2; the tests of the same mechanism in Neo Time Consulting's
other Windows programs, plus this program's own windows).

Regression for a reported problem: scrolling the options with the wheel changed whatever drop-down list or number
box happened to pass under the pointer. Each test checks what the window does (values, scroll position, the drawn
outline), not only the guard's state.
"""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer                     # noqa: E402
from PySide6.QtGui import QColor, QWheelEvent                                         # noqa: E402
from PySide6.QtTest import QTest                                                     # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QScrollArea,  # noqa: E402
                               QSlider, QSpinBox, QVBoxLayout, QWidget)

from sot.ui import fieldguard                                                        # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    fieldguard.install(a)
    yield a


def spin_loop(ms=30):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wheel(widget, dy=-120):
    """One wheel notch down (dy < 0) over the middle of widget, delivered as Qt delivers it (through the filters)."""
    c = widget.rect().center()
    ev = QWheelEvent(QPointF(c), QPointF(widget.mapToGlobal(c)), QPoint(0, 0), QPoint(0, dy), Qt.NoButton,
                     Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)
    spin_loop(10)


class Page:
    """A scrolling page with one field of each kind, like an options screen."""

    def __init__(self):
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        self.label = QLabel("A label, not a field")
        self.spin = QSpinBox()
        self.spin.setRange(0, 100)
        self.spin.setValue(50)
        self.combo = QComboBox()
        self.combo.addItems(["one", "two", "three", "four", "five"])
        self.combo.setCurrentIndex(2)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.text = QPlainTextEdit("\n".join(f"line {i}" for i in range(200)))
        self.line = QLineEdit("one line")
        self.log = QPlainTextEdit("\n".join(f"log {i}" for i in range(200)))
        self.log.setReadOnly(True)
        self.off = QSpinBox()
        self.off.setValue(5)
        self.off.setEnabled(False)
        for w in (self.label, self.spin, self.combo, self.slider, self.text, self.line, self.log, self.off):
            lay.addWidget(w)
        lay.addSpacing(3000)
        self.area.setWidget(inner)
        self.area.resize(360, 420)
        self.area.show()
        spin_loop()

    @property
    def page_y(self) -> int:
        return self.area.verticalScrollBar().value()

    def top(self):
        self.area.verticalScrollBar().setValue(0)
        spin_loop(10)

    def values(self):
        return (self.spin.value(), self.combo.currentIndex(), self.slider.value(),
                self.text.verticalScrollBar().value())

    def close(self):
        self.area.close()
        self.area.deleteLater()
        spin_loop()


@pytest.fixture
def page(app):
    g = fieldguard.guard()
    g.disarm()
    p = Page()
    yield p
    g.disarm()
    p.close()


def is_bold(w) -> bool:
    return w.font().bold()


def test_wheel_over_fields_not_clicked_scrolls_the_page_and_changes_nothing(page):
    before = page.values()
    for field in (page.spin, page.combo, page.slider, page.text, page.spin.lineEdit(), page.text.viewport()):
        page.top()
        wheel(field)
        assert page.values() == before, field
        assert page.page_y > 0, f"page did not scroll over {field}"


def test_click_arms_the_field_and_then_the_wheel_changes_it(page):
    g = fieldguard.guard()
    page.top()
    QTest.mouseClick(page.spin, Qt.LeftButton)
    assert g.armed() is page.spin and page.spin.property(fieldguard.ARMED) is True
    assert is_bold(page.spin) and page.spin.findChild(QWidget, "ntcArmedOutline") is not None
    wheel(page.spin)
    assert page.spin.value() == 49 and page.page_y == 0
    wheel(page.combo)                                     # another field, not clicked: still scrolls the page
    assert page.combo.currentIndex() == 2 and page.page_y > 0


def test_click_in_the_text_part_of_a_number_box_arms_the_number_box(page):
    QTest.mouseClick(page.spin.lineEdit(), Qt.LeftButton)
    assert fieldguard.guard().armed() is page.spin


@pytest.mark.parametrize("name", ["combo", "slider", "text"])
def test_each_kind_of_field_takes_the_wheel_only_after_a_click(page, name):
    field = getattr(page, name)
    QTest.mouseClick(field.viewport() if name == "text" else field, Qt.LeftButton)
    if name == "combo":
        field.hidePopup()
        spin_loop()
    assert fieldguard.guard().armed() is field
    before = page.values()
    page.top()
    wheel(field.viewport() if name == "text" else field)
    assert page.values() != before and page.page_y == 0


def test_click_elsewhere_removes_the_highlight_and_the_focus(page):
    g = fieldguard.guard()
    QTest.mouseClick(page.spin, Qt.LeftButton)
    assert page.spin.hasFocus() or page.spin.lineEdit().hasFocus()
    QTest.mouseClick(page.label, Qt.LeftButton)
    spin_loop()
    assert g.armed() is None and page.spin.property(fieldguard.ARMED) is False
    assert not is_bold(page.spin) and page.spin.findChild(QWidget, "ntcArmedOutline") is None
    assert not page.spin.hasFocus() and not page.spin.lineEdit().hasFocus()
    page.top()
    wheel(page.spin)
    assert page.spin.value() == 50 and page.page_y > 0


def test_clicking_another_field_moves_the_highlight(page):
    g = fieldguard.guard()
    QTest.mouseClick(page.spin, Qt.LeftButton)
    QTest.mouseClick(page.slider, Qt.LeftButton)
    assert g.armed() is page.slider and is_bold(page.slider) and not is_bold(page.spin)
    assert page.spin.findChild(QWidget, "ntcArmedOutline") is None


def test_a_one_line_text_box_is_highlighted_and_scrolls_the_page_when_not_clicked(page):
    QTest.mouseClick(page.line, Qt.LeftButton)
    assert fieldguard.guard().armed() is page.line and is_bold(page.line)
    QTest.mouseClick(page.label, Qt.LeftButton)
    page.top()
    wheel(page.line)
    assert page.page_y > 0 and page.line.text() == "one line"


def test_read_only_text_and_disabled_fields_are_not_fields(page):
    assert fieldguard.field_of(page.log.viewport()) is None and fieldguard.field_of(page.off) is None
    QTest.mouseClick(page.log.viewport(), Qt.LeftButton)
    assert fieldguard.guard().armed() is None
    page.top()
    wheel(page.log.viewport())                            # the Log scrolls itself, as before
    assert page.log.verticalScrollBar().value() > 0 and page.page_y == 0


def test_tab_away_disarms_but_the_keyboard_still_works(page):
    g = fieldguard.guard()
    QTest.mouseClick(page.spin, Qt.LeftButton)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
    spin_loop()
    assert g.armed() is None
    page.spin.setFocus()                                  # a key press is deliberate: arrows change a focused field
    QTest.keyClick(page.spin, Qt.Key_Up)
    assert page.spin.value() == 51 and g.armed() is None


def test_hiding_or_deleting_the_armed_field_disarms_it(page):
    g = fieldguard.guard()
    QTest.mouseClick(page.spin, Qt.LeftButton)
    page.spin.hide()
    assert g.armed() is None
    page.spin.show()
    QTest.mouseClick(page.combo, Qt.LeftButton)
    page.combo.hidePopup()
    page.combo.deleteLater()
    spin_loop()
    assert g.armed() is None


def test_clicks_inside_the_open_list_keep_the_drop_down_armed(page):
    g = fieldguard.guard()
    QTest.mouseClick(page.combo, Qt.LeftButton)
    spin_loop()
    view = page.combo.view()
    assert fieldguard._in_popup(view.viewport()) or not view.isVisible()
    if view.isVisible():
        QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))
        assert g.armed() is page.combo
        assert not view.font().bold()                     # the list itself keeps normal text
    page.combo.hidePopup()


def test_the_outline_is_drawn_in_the_armed_colour_inside_the_field(page):
    QTest.mouseClick(page.spin, Qt.LeftButton)
    spin_loop(60)
    img = page.spin.grab().toImage()
    want = QColor(fieldguard.armed_colour(page.spin))
    edge = [img.pixelColor(img.width() // 2, y) for y in (0, 1, 2)]
    assert any(abs(c.red() - want.red()) + abs(c.green() - want.green()) + abs(c.blue() - want.blue()) < 60
               for c in edge), [c.name() for c in edge]


# ------------------------------------------------------------------ this program's windows
def test_a_whole_page_of_text_is_not_a_field(app):
    """The Transcript tab and the summary being edited are pages of text: the wheel scrolls them with no click, and
    clicking them never makes their text bold."""
    from sot.ui.transcript import TranscriptEdit
    e = TranscriptEdit()
    e.setPlainText("\n".join(f"[00:00:{i:02d}] line {i}" for i in range(60)) * 4)
    e.resize(300, 200)
    e.show()
    spin_loop()
    assert fieldguard.field_of(e.viewport()) is None and not e.isReadOnly()
    QTest.mouseClick(e.viewport(), Qt.LeftButton)
    assert fieldguard.guard().armed() is None and not is_bold(e)
    e.verticalScrollBar().setValue(0)
    wheel(e.viewport())
    assert e.verticalScrollBar().value() > 0
    e.close()


def test_options_dialog_fields_take_the_wheel_only_after_a_click(app, tmp_path):
    from sot import modellist
    from sot.modelmgr import ModelManager
    from sot.settings import Settings
    from sot.ui import options as O
    modellist.override_path = lambda: str(tmp_path / "models.json")
    s = Settings(path=str(tmp_path / "settings.json"))
    s.set("transcription.download_folder", str(tmp_path / "dl"))
    s.set("summary.enabled", True)                            # Extra instructions is greyed out while it is off
    dlg = O.OptionsDialog(None, s, ModelManager(s), 4)          # Advanced: a long page of drop-downs and numbers
    dlg.resize(900, 420)
    dlg.show()
    spin_loop(80)
    try:
        adv = dlg.advanced
        combo = adv.inputs["advanced.stereo"][1]
        area = next(a for a in dlg.findChildren(QScrollArea) if a.isAncestorOf(combo))
        area.verticalScrollBar().setValue(0)
        before = combo.currentIndex()
        wheel(combo)
        assert combo.currentIndex() == before and area.verticalScrollBar().value() > 0
        QTest.mouseClick(combo, Qt.LeftButton)
        combo.hidePopup()
        spin_loop()
        assert fieldguard.guard().armed() is combo and is_bold(combo)
        wheel(combo)
        assert combo.currentIndex() != before
        instr = dlg.summary.instructions                        # a text box inside a page is a field
        assert fieldguard.field_of(instr.viewport()) is instr
    finally:
        fieldguard.guard().disarm()
        dlg.close()
        dlg.deleteLater()
        spin_loop()


def test_armed_outline_colours_in_every_theme():
    """3:1 or more against the window and the input background in every theme, and CIEDE2000 40 or more from the
    error colour, under deutan simulation first, then protan."""
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import colourmath as cm
    from sot import themes
    hexc = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]  # noqa: E731
    cases = [(False, None, ["#ffffff", "#f0f0f0"]), (True, None, ["#1e1e1e", "#2d2d2d", "#353535"])]
    for tid, t in themes.LOW_GLARE.items():
        cases.append((t["dark"], tid, [t["palette"]["Window"], t["palette"]["Base"]]))
    for dark, tid, backgrounds in cases:
        c = themes.colours(dark, tid)
        armed, warn = hexc(c["armed"]), hexc(c["warn"])
        for m in (cm.DEUTAN, cm.PROTAN, None):
            for bg in backgrounds:
                assert cm.contrast(cm.sim(armed, m), cm.sim(hexc(bg), m)) >= 3.0, (tid, bg)
            assert cm.de2000(cm.lab(cm.sim(armed, m)), cm.lab(cm.sim(warn, m))) >= 40, (tid, m)


def test_armed_state_is_not_shown_by_colour_alone(page):
    """Bold text and a 2-pixel outline carry the armed state; the colour is an extra cue."""
    QTest.mouseClick(page.combo, Qt.LeftButton)
    page.combo.hidePopup()
    spin_loop(60)
    assert is_bold(page.combo)
    outline = page.combo.findChild(QWidget, "ntcArmedOutline")
    assert outline is not None and outline.geometry() == page.combo.rect()
    img = page.combo.grab().toImage()
    want = QColor(fieldguard.armed_colour(page.combo))
    near = lambda c: abs(c.red() - want.red()) + abs(c.green() - want.green()) + abs(c.blue() - want.blue()) < 60  # noqa: E731
    x = img.width() // 2
    assert sum(near(img.pixelColor(x, y)) for y in range(0, 4)) >= 2        # two pixels thick at the top edge
