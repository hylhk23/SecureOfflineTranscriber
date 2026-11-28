"""Readable secondary text.

Qt draws placeholder text (the statistics bar, the AI summary's footer, the empty transcript's hint and the hints in
input boxes) in the theme's placeholder colour, which is the text colour at half strength: about 3.9:1 on a light
window, below the 4.5:1 the program keeps for all text. keep_placeholder_readable() gives
the application a placeholder colour that reaches 4.6:1 on both the window and the input background, and works it
out again whenever the palette changes (for example when the system switches between light and dark)."""
from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor, QPalette

TARGET = 4.6  # a little above 4.5:1, so rounding in a style never takes it below


def _lin(v):
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def luminance(c):
    return 0.2126 * _lin(c.red()) + 0.7152 * _lin(c.green()) + 0.0722 * _lin(c.blue())


def contrast(a, b):
    """WCAG 2 contrast ratio of two opaque colours."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def readable_placeholder(pal):
    """The lightest mix of the text colour and the input background that reaches TARGET on both the window and the
    input background; the text colour itself if no mix does."""
    text, base, window = pal.color(QPalette.Text), pal.color(QPalette.Base), pal.color(QPalette.Window)
    for pct in range(50, 101):
        t = pct / 100
        c = QColor(round(text.red() * t + base.red() * (1 - t)), round(text.green() * t + base.green() * (1 - t)),
                   round(text.blue() * t + base.blue() * (1 - t)))
        if contrast(c, base) >= TARGET and contrast(c, window) >= TARGET:
            return c
    return QColor(text.red(), text.green(), text.blue())


def apply(app):
    """Set the application's placeholder colour if it differs from the readable one. The copy keeps which roles were
    set on purpose; only the placeholder role is added, so every other colour keeps following the system theme."""
    c = readable_placeholder(app.palette())
    if app.palette().color(QPalette.Active, QPalette.PlaceholderText) == c:
        return False
    p = QPalette(app.palette())
    p.setColor(QPalette.Active, QPalette.PlaceholderText, c)
    p.setColor(QPalette.Inactive, QPalette.PlaceholderText, c)
    app.setPalette(p)
    return True


class _Keeper(QObject):
    def eventFilter(self, obj, ev):
        if obj is self.parent() and ev.type() == QEvent.ApplicationPaletteChange:
            apply(obj)  # setting the same colour again changes nothing, so this cannot loop
        return False


def keep_placeholder_readable(app):
    """Apply now and after every palette change; safe to call more than once."""
    apply(app)
    if app.findChild(QObject, "sot_placeholder_keeper") is None:
        keeper = _Keeper(app)
        keeper.setObjectName("sot_placeholder_keeper")
        app.installEventFilter(keeper)
