"""Applies a theme to the running program (2.4.2).

Follow Windows, Light and Dark keep the system's own style (on Windows 11 the native "windows11" style) and only set
the colour scheme, as before. A low-glare theme needs its own colours on every control, which the native Windows
style does not take from a palette, so the program switches to Qt's Fusion style with the theme's palette for it, and
back to the native style when Follow Windows, Light or Dark is chosen again.

Fusion draws the outlines of tick boxes, option buttons, text boxes, lists and buttons a little darker than the
window, which on these softer backgrounds stays below the 3:1 contrast the program keeps for parts of controls. The
proxy style below draws those outlines again in the theme's outline colour (tick boxes, option buttons, text
boxes, drop-down lists, number boxes, buttons, and the frames of multi-line text boxes, lists and tables)."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QApplication, QProxyStyle, QStyle, QStyleFactory

from .. import themes

ROLES = {"Window": QPalette.Window, "WindowText": QPalette.WindowText, "Base": QPalette.Base,
         "AlternateBase": QPalette.AlternateBase, "Text": QPalette.Text, "Button": QPalette.Button,
         "ButtonText": QPalette.ButtonText, "ToolTipBase": QPalette.ToolTipBase, "ToolTipText": QPalette.ToolTipText,
         "Highlight": QPalette.Highlight, "HighlightedText": QPalette.HighlightedText, "Link": QPalette.Link,
         "LinkVisited": QPalette.LinkVisited, "Light": QPalette.Light, "Midlight": QPalette.Midlight,
         "Mid": QPalette.Mid, "Dark": QPalette.Dark, "Shadow": QPalette.Shadow, "BrightText": QPalette.BrightText,
         "PlaceholderText": QPalette.PlaceholderText}

_native = {"style": None, "palette": None}


def palette_for(theme_id):
    """The QPalette of a low-glare theme (None for the system themes)."""
    t = themes.low_glare(theme_id)
    if t is None:
        return None
    pal = QPalette()
    for name, role in ROLES.items():
        if name in t["palette"]:
            c = QColor(t["palette"][name])
            pal.setColor(QPalette.Active, role, c)
            pal.setColor(QPalette.Inactive, role, c)
            pal.setColor(QPalette.Disabled, role, c)
    off = QColor(t["palette"]["Disabled"])
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, off)
    return pal


class OutlineStyle(QProxyStyle):
    """Fusion, with the outlines of controls drawn in the theme's outline colour (3:1 or more on its backgrounds)."""

    def __init__(self, outline):
        super().__init__(QStyleFactory.create("Fusion"))
        self.outline = QColor(outline)

    def _frame(self, painter, rect, radius=2.0, round_=False):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.outline, 1))
        painter.setBrush(Qt.NoBrush)
        r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
        if round_:
            painter.drawEllipse(r)
        else:
            painter.drawRoundedRect(r, radius, radius)
        painter.restore()

    def drawPrimitive(self, element, option, painter, widget=None):
        super().drawPrimitive(element, option, painter, widget)
        if element == QStyle.PE_IndicatorCheckBox or element == QStyle.PE_IndicatorItemViewItemCheck:
            self._frame(painter, option.rect, 1.5)
        elif element == QStyle.PE_IndicatorRadioButton:
            self._frame(painter, option.rect, round_=True)
        elif element in (QStyle.PE_PanelLineEdit, QStyle.PE_FrameLineEdit):
            if getattr(option, "lineWidth", 1) > 0:  # not the frameless text part of a number box or drop-down list
                self._frame(painter, option.rect)
        elif element == QStyle.PE_Frame and option.rect.width() > 8 and option.rect.height() > 8:
            self._frame(painter, option.rect, 0)  # text boxes, lists and tables (QFrame StyledPanel)
        elif element == QStyle.PE_PanelButtonCommand:
            self._frame(painter, option.rect)

    def drawComplexControl(self, control, option, painter, widget=None):
        super().drawComplexControl(control, option, painter, widget)
        if control in (QStyle.CC_ComboBox, QStyle.CC_SpinBox):
            self._frame(painter, option.rect)


def apply(theme_id, app=None):
    """Apply a theme: the system's colour scheme, or a low-glare palette with Fusion and its outlines."""
    app = app or QApplication.instance()
    theme_id = themes.normal(theme_id)
    if _native["style"] is None:
        _native["style"] = app.style().name()
        _native["palette"] = QPalette(app.palette())
    themes.set_current(theme_id)
    t = themes.low_glare(theme_id)
    hints = app.styleHints()
    if t is None:
        if app.style().name().lower() != (_native["style"] or "").lower() or isinstance(app.style(), OutlineStyle):
            app.setStyle(QStyleFactory.create(_native["style"]) or QStyleFactory.create("Fusion"))
            app.setPalette(_native["palette"])
        if hasattr(hints, "setColorScheme"):  # Qt 6.8+
            hints.setColorScheme({"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(
                theme_id, Qt.ColorScheme.Unknown))
        return
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Dark if t["dark"] else Qt.ColorScheme.Light)
    app.setStyle(OutlineStyle(t["outline"]))
    app.setPalette(palette_for(theme_id))
