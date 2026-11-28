"""Version 2.4.1: licence files (free for personal use; a signed .key file for use at work).
The licence module is shared byte for byte with Voice Recorder Pro 1.0.4 and the Licence Generator.
Headless, no model needed. Run: python -m pytest tests"""
import ast
import hashlib
import json
import logging
import os
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from sot import APP_NAME, WEBSITE, ed25519, licence, licensing  # noqa: E402

# SHA-256 of vrp/licence.py and vrp/ed25519.py in Voice Recorder Pro 1.0.4 (GitHub commit e479a28), which are also
# the Licence Generator's licgen/ copies. A change to either module must be made in all three programs at once.
SHARED = {"licence.py": "8521852d8accd627c1b833c82c0b9a908b56dbbcf67627d8aaf2229dac12a747",
          "ed25519.py": "57c053ef52de6dabe1162648d96edb1be96ac778dba7aa737cc897dc3e4985fc"}
SEED = bytes(range(32))                      # a test key, never the publisher's


@pytest.fixture
def test_key(monkeypatch):
    pub = ed25519.public_key(SEED)
    monkeypatch.setitem(licence.PUBLIC_KEYS, "TEST-1", pub)   # the program's key list plus the test key
    return pub


def make(folder, product=APP_NAME, name="Chan Tai Man", email="tm.chan@example.com", lid="SOT-20261127-001",
         fname=None):
    data = licence.make(SEED, "TEST-1", {"product": product, "type": "Commercial", "id": lid, "name": name,
                                         "email": email, "issued": "2026-11-27"})
    p = Path(folder) / (fname or f"{product.replace(' ', '')}-{lid}.key")
    p.write_bytes(data)
    return p


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------------ shared modules and the format
def test_shared_modules_are_byte_identical_to_voice_recorder_pro_and_the_generator():
    for name, digest in SHARED.items():
        assert hashlib.sha256(open(os.path.join(ROOT, "app", "sot", name), "rb").read()).hexdigest() == digest, name
    for env, sub in (("VRP_SOURCE", "vrp"), ("LICGEN_SOURCE", "licgen")):   # optional: compare with a checkout
        if os.environ.get(env):
            for name in SHARED:
                other = Path(os.environ[env]) / sub / name
                assert other.read_bytes() == Path(ROOT, "app", "sot", name).read_bytes(), (env, name)


def test_ed25519_rfc8032_test_vector_1():
    """RFC 8032 section 7.1, TEST 1 (empty message)."""
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701c"
                        "f9b46bd25bf5f0595bbe24655141438e7a100b")
    assert ed25519.public_key(sk) == pk and ed25519.sign(sk, b"") == sig
    assert ed25519.verify(pk, b"", sig) and not ed25519.verify(pk, b"x", sig)


def test_product_and_key_list():
    assert licensing.PRODUCT == "Secure Offline Transcriber"
    assert set(licence.PUBLIC_KEYS) == {"NTC-2026-1"}          # the publisher's key, as in Voice Recorder Pro 1.0.4
    assert licensing.folder() == os.path.dirname(os.path.join(ROOT, "app"))   # the folder with run.bat


def test_no_network_and_no_feature_depends_on_the_licence():
    """The licence is checked on the PC only (no network module), and only the Help menu, the About box and the
    start-up log read it: nothing is locked or slowed without a licence."""
    for name in ("licence.py", "ed25519.py", "licensing.py"):
        tree = ast.parse(open(os.path.join(ROOT, "app", "sot", name), encoding="utf-8").read())
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not mods & {"socket", "urllib", "http", "requests", "ssl", "PySide6"}, (name, mods)
    users = []
    for dirpath, _, files in os.walk(os.path.join(ROOT, "app")):
        for f in files:
            if f.endswith(".py") and f not in ("licence.py", "licensing.py", "ed25519.py"):
                tree = ast.parse(open(os.path.join(dirpath, f), encoding="utf-8").read())
                names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
                names |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
                if any(x.split(".")[-1] in ("licensing", "licence", "ed25519") for x in names):
                    users.append(os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/"))
    assert sorted(users) == ["app/OfflineTranscriber.py", "app/sot/ui/dialogs.py"]     # log; Licence and About


# ------------------------------------------------------------------ the program folder
def test_unregistered_without_a_licence_file(tmp_path):
    st = licensing.status(tmp_path)
    assert not st.registered and st.problems == [] and st.summary() == "Unregistered copy – free for personal use"


def test_a_licence_for_this_program_is_accepted(tmp_path, test_key):
    make(tmp_path, name="陳大文", email="chan@example.hk")
    st = licensing.status(tmp_path)
    assert st.registered and st.licence.name == "陳大文" and st.licence.id == "SOT-20261127-001"
    assert st.licence.product == APP_NAME and st.problems == []


def test_files_not_accepted_are_listed_with_the_reason(tmp_path, test_key):
    make(tmp_path, product="Voice Recorder Pro", lid="VRP-20261127-001", fname="a-vrp.key")
    changed = make(tmp_path, lid="SOT-20261127-002", fname="b-changed.key")
    obj = json.loads(changed.read_text(encoding="utf-8"))
    obj["licence"]["name"] = "Someone Else"
    changed.write_text(json.dumps(obj), encoding="utf-8")
    (tmp_path / "c-binary.key").write_bytes(bytes(range(256)) * 4)
    (tmp_path / "d-empty.key").write_bytes(b"")
    (tmp_path / "e-big.key").write_bytes(b" " * (licence.MAX_FILE_BYTES + 1))
    unknown = make(tmp_path, lid="SOT-20261127-003", fname="f-unknown-key.key")
    unknown.write_text(unknown.read_text(encoding="utf-8").replace('"TEST-1"', '"NTC-2099-9"'), encoding="utf-8")
    (tmp_path / "g-folder.key").mkdir()                          # not a file: ignored
    st = licensing.status(tmp_path)
    assert not st.registered
    why = dict(p.split(": ", 1) for p in st.problems)
    assert why["a-vrp.key"] == "it is a licence for Voice Recorder Pro, not Secure Offline Transcriber"
    assert why["b-changed.key"].startswith("the signature does not match")
    assert "not a licence file" in why["c-binary.key"] and "not a licence file" in why["d-empty.key"]
    assert why["e-big.key"] == "the file is too large to be a licence"
    assert why["f-unknown-key.key"] == "it is signed with a key this version does not know"
    assert len(st.problems) == 6
    good = make(tmp_path, lid="SOT-20261127-004", fname="z-good.key")
    st = licensing.status(tmp_path)
    assert st.registered and st.licence.file == str(good) and len(st.problems) == 6


def test_a_licence_signed_with_a_key_the_program_does_not_hold_is_refused(tmp_path):
    make(tmp_path)                                               # TEST-1 is not in the shipped key list
    st = licensing.status(tmp_path)
    assert not st.registered and "does not know" in st.problems[0]


def test_a_missing_folder_never_raises(tmp_path):
    st = licensing.status(tmp_path / "nowhere")
    assert not st.registered and st.problems == []


def test_log_holds_the_number_only(tmp_path, test_key, caplog):
    make(tmp_path)
    make(tmp_path, product="Voice Recorder Pro", lid="VRP-20261127-009", fname="Chan-private.key")
    log = logging.getLogger("main")
    with caplog.at_level(logging.INFO, logger="main"):
        licensing.log_status(log, licensing.status(tmp_path))
    text = caplog.text
    assert "licence: registered, Commercial SOT-20261127-001" in text
    assert "licence file not accepted: it is a licence for Voice Recorder Pro" in text
    for private in ("Chan Tai Man", "tm.chan@example.com", "Chan-private", ".key"):
        assert private not in text
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="main"):
        licensing.log_status(log, licensing.status(tmp_path / "empty"))
    assert "licence: unregistered (free for personal use)" in caplog.text


# ------------------------------------------------------------------ what the windows draw
def test_licence_dialog_unregistered_then_check_again(tmp_path, test_key):
    _app()
    from sot.ui.dialogs import LicenceDialog
    d = LicenceDialog(None, folder=str(tmp_path))
    assert "Unregistered copy – free for personal use" in d.state.text()
    assert f"href='{WEBSITE}'" in d.details.text() and ".key" in d.details.text()
    assert d.open_btn.text() == "&Open Program Folder" and d.check_btn.text() == "&Check Again"
    make(tmp_path, name="Ann <b>Lee</b>")                         # copied in while the window is open
    d.check_btn.click()
    assert d.state.text() == "<h3 style='margin:0'>Licensed to Ann &lt;b&gt;Lee&lt;/b&gt;</h3>"
    for part in ("tm.chan@example.com", "Commercial licence", "SOT-20261127-001", "2026-11-27",
                 "SecureOfflineTranscriber-SOT-20261127-001.key"):
        assert part in d.details.text()
    d.close()


def test_about_box_shows_the_licence_line_under_the_donation_link(tmp_path, test_key):
    _app()
    from PySide6.QtWidgets import QLabel
    from sot.ui.dialogs import AboutDialog
    a = AboutDialog(None, None, licence_status=licensing.status(tmp_path))
    labels = [w.text() for w in a.findChildren(QLabel)]
    i_don = next(i for i, t in enumerate(labels) if "donation" in t)
    assert labels[i_don + 1].startswith("<b>Unregistered copy – free for personal use.</b> Use at work needs a "
                                        "commercial licence: see Help &gt; Licence.")
    make(tmp_path, name="<i>Ann</i>")
    a2 = AboutDialog(None, None, licence_status=licensing.status(tmp_path))
    assert a2.licence.text() == ("<b>Licensed to &lt;i&gt;Ann&lt;/i&gt;</b> (tm.chan@example.com)<br>Commercial "
                                 "licence SOT-20261127-001, issued 2026-11-27")
    a.close()
    a2.close()


def test_help_menu_has_licence_before_about(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from test_check_channels import _window
    win, _ = _window(tmp_path)
    help_menu = next(a.menu() for a in win.menuBar().actions() if a.text() == "&Help")
    texts = [a.text() for a in help_menu.actions() if not a.isSeparator()]
    assert texts[-2:] == ["L&icence…", "&About"]
    opened = []
    from sot.ui import dialogs
    monkeypatch.setattr(dialogs.LicenceDialog, "open", lambda self: opened.append(self.folder))
    next(a for a in help_menu.actions() if a.text() == "L&icence…").trigger()
    assert opened == [licensing.folder()]
    win.close()


def test_about_box_shows_every_line(tmp_path):
    """Regression (2.4.1): the end of the credits paragraph ("... Licence texts are in THIRD-PARTY-LICENSES.txt.
    Not affiliated ...") was cut off, because Qt does not pass the height of word-wrapped labels in a nested layout
    up to the dialog. The tests only read the labels' text, never their drawn height."""
    app = _app()
    from sot.ui.dialogs import AboutDialog
    a = AboutDialog(None, os.path.join(ROOT, "app", "app.ico"), licence_status=licensing.status(tmp_path))
    a.show()
    app.processEvents()
    for label in (a.body, a.licence, a.fine):
        assert label.height() >= label.heightForWidth(label.width()), label.text()[:40]
    assert "Not affiliated" in a.body.text()
    a.close()


def test_no_fixed_grey_text():
    """Regression (2.4.1): the About box's fine print and the empty AI-summary page used the colour "gray", which is
    3.5:1 to 4.1:1 on the light and dark backgrounds (rule: 4.5:1). Text now keeps the theme's colour."""
    import re
    for dirpath, _, files in os.walk(os.path.join(ROOT, "app", "sot")):
        for f in files:
            if f.endswith(".py"):
                text = open(os.path.join(dirpath, f), encoding="utf-8").read()
                assert not re.search(r"color\s*:\s*(gray|grey)\b", text), f


# ------------------------------------------------------------------ secondary text contrast (2.4.1)
def _drawn_contrast(widget):
    """Contrast of the darkest (light theme) or lightest (dark theme) pixel against the most common one, i.e. the
    text a widget draws against its background."""
    from collections import Counter
    img = widget.grab().toImage()
    px = Counter(img.pixelColor(x, y).name() for x in range(img.width()) for y in range(img.height()))
    from PySide6.QtGui import QColor
    from sot.ui.contrast import contrast, luminance
    bg = QColor(px.most_common(1)[0][0])
    cols = [QColor(c) for c in px]
    ink = min(cols, key=luminance) if luminance(bg) > 0.18 else max(cols, key=luminance)
    return contrast(ink, bg), ink.name(), bg.name()


def test_placeholder_colour_is_readable_in_light_and_dark():
    """Regression (2.4.1): the statistics bar, the AI summary's footer and the empty transcript's hint used Qt's
    placeholder colour, the text colour at half strength: #777777 on the light window, 3.9:1, below 4.5:1. The 2.4.1 grey-text test looked only for the word "gray" in style sheets, and the contrast
    tests measured fixed colours, not colours the palette derives."""
    _app()
    from PySide6.QtGui import QColor, QPalette
    from sot.ui.contrast import contrast, readable_placeholder
    for text, base, window in (("#000000", "#ffffff", "#f0f0f0"), ("#000000", "#ffffff", "#efefef"),
                               ("#ffffff", "#1e1e1e", "#2d2d2d"), ("#ffffff", "#2d2d2d", "#1e1e1e"),
                               ("#ffffff", "#353535", "#2d2d2d")):
        pal = QPalette()
        for role, c in ((QPalette.Text, text), (QPalette.Base, base), (QPalette.Window, window)):
            pal.setColor(role, QColor(c))
        half = QColor(*[round((QColor(text).getRgb()[i] + QColor(base).getRgb()[i]) / 2) for i in range(3)])
        if text == "#000000":   # Qt's half strength fails on the light backgrounds (the defect)
            assert min(contrast(half, QColor(base)), contrast(half, QColor(window))) < 4.5
        c = readable_placeholder(pal)
        assert contrast(c, QColor(base)) >= 4.5 and contrast(c, QColor(window)) >= 4.5, (text, base, window)
        assert c != QColor(text)   # still lighter than body text, so it reads as secondary


def test_statistics_bar_and_empty_transcript_draw_readable_text(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from test_check_channels import _window
    app = _app()
    win, _ = _window(tmp_path)
    win.resize(1100, 700)
    win.show()
    win.stats_label.setText("Time 00:00:03 · Audio 00:00:50 · Speed 15.5× real time · Whisper base on CPU")
    for _ in range(5):
        app.processEvents()
    ratio, ink, bg = _drawn_contrast(win.stats_label)
    assert ratio >= 4.5, (ink, bg, ratio)
    assert not win.editor.toPlainText() and win.editor.placeholderText()
    ratio, ink, bg = _drawn_contrast(win.editor.viewport())
    assert ratio >= 4.5, (ink, bg, ratio)
    win.close()


def test_placeholder_follows_a_palette_change():
    """A switch to a dark palette (as when Windows changes to dark mode) gets a new placeholder colour; the other
    colours keep following the theme because only the placeholder role is set."""
    app = _app()
    from PySide6.QtGui import QColor, QPalette
    from sot.ui import contrast as C
    C.keep_placeholder_readable(app)
    before = QPalette(app.palette())
    assert before.resolveMask() and not before.isBrushSet(QPalette.Active, QPalette.Window)
    dark = QPalette(app.palette())
    for role, c in ((QPalette.Text, "#ffffff"), (QPalette.Base, "#1e1e1e"), (QPalette.Window, "#2d2d2d")):
        dark.setColor(role, QColor(c))
    try:
        app.setPalette(dark)
        app.processEvents()
        ph = app.palette().color(QPalette.PlaceholderText)
        assert C.contrast(ph, QColor("#1e1e1e")) >= 4.5 and C.contrast(ph, QColor("#2d2d2d")) >= 4.5, ph.name()
    finally:
        app.setPalette(before)
        app.processEvents()
    ph = app.palette().color(QPalette.PlaceholderText)
    assert C.contrast(ph, app.palette().color(QPalette.Base)) >= 4.5
