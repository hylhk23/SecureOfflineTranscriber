"""Transcript tab: editable, one block per paragraph/segment, clickable times, amber 'check' lines,
and proofreading: the sentence being played is highlighted and followed (version 2.1.2).
Version 2.4.0: a paragraph can start with its speaker (marker shape, name, "(?)" when unsure), drawn as a link
"s:<speaker id>" after the time link; both are left out when the text is read back, so editing never mixes them
into the transcript. Names come from the window (speaker_names); the label is redrawn, never typed over.

Version 2.4.1 (from 2.3.2): "Not transcribed" lines from the transcript check (sot.transcript_check), tinted blue,
each with a 'listen' link and, when another model heard words in the gap, its text with 'Use this text' and
'Dismiss' links. The user can also type what they hear into the line: it then becomes a normal paragraph. A gap
line never carries a speaker label; the gap of a channel speaker names the speaker in its words."""
import re
import time

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QPalette, QTextBlockFormat, QTextBlockUserData, QTextCharFormat,
                           QTextCursor, QTextFormat)
from PySide6.QtWidgets import QTextEdit

from .. import themes
from .. import transcript_check as tc
from ..exporters import fmt_time

PREFIX = re.compile(r"^\s*\[\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\]\s*")
# The shared light and dark values (sot.themes); a low-glare theme may use its own (2.4.2)
AMBER = themes.LIGHT["amber"]    # lines Whisper was unsure of
GAP_TINT = themes.LIGHT["gap"]   # 2.3.2: "Not transcribed" lines (blue: stays apart from amber with colour weakness)
LINK_LIGHT, LINK_DARK = themes.LIGHT["link"], themes.DARK["link"]  # links on the gap line (contrast checked in tests)
LS = "\u2028"                    # line break inside a paragraph (the suggestion under a gap line)
USE, DISMISS = "Use\u00a0this\u00a0text", "Dismiss"  # no line break inside the link


class BlockData(QTextBlockUserData):
    """Times of a block, plus where each sentence (segment) sits in its text while the text is unedited.
    2.4.0: spk, spk_unsure (the paragraph's speaker id and "(?)"). 2.4.1: gap (the transcript-check record of a
    "Not transcribed" line) and source (the model whose text the user took for a gap)."""

    def __init__(self, start, end, lang="", flag="", subs=None, text="", spk=None, spk_unsure=False, gap=None,
                 source=""):
        super().__init__()
        self.start, self.end, self.lang, self.flag = start, end, lang, flag
        self.subs = subs or []
        self.text = text
        self.spk, self.spk_unsure = spk, bool(spk_unsure)
        self.gap = gap
        self.source = source


def gap_bodies(gap):
    """The texts a gap line can show (without its time): (note only, note + suggestion or None)."""
    note = tc.note_text(gap)
    sugg = tc.suggestion_text(dict(gap, state="open"))
    return note, (note + LS + sugg + "  " + USE + "  " + DISMISS) if sugg else None


def used_body(gap):
    """The text a used suggestion puts in the transcript; its speaker (a channel speaker's gap) is drawn as the
    paragraph's label (2.4.1), not typed into the text."""
    return gap.get("used_text") or ""


class TranscriptEdit(QTextEdit):
    time_clicked = Signal(float)
    speaker_clicked = Signal(object, QPoint)   # (block, global position): the window shows the speaker menu
    context_hook = None                        # window function adding speaker items to the right-click menu
    gap_action = Signal(str, int)              # 2.3.2: ("use" | "dismiss", gap id)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setPlaceholderText("Open a recording (Ctrl+O) or drop it here. Everything stays on this PC.")
        self.setAcceptDrops(False)  # the window takes dropped files
        self.setMouseTracking(True)
        self.setUndoRedoEnabled(True)
        self._manual = 0.0      # last time the user scrolled or typed: following waits a moment
        self._hl = None         # (block number, sentence index) highlighted now
        self._cache = None      # sentences(), rebuilt after any change to the text
        self.speaker_names = {}  # speaker id -> name (2.4.0)
        self.speaker_order = []  # speaker ids in the order their markers were given
        self.label_style = "colon"
        self.verticalScrollBar().actionTriggered.connect(self._user_scrolled)
        self.document().contentsChanged.connect(self._invalidate)

    def _invalidate(self):
        self._cache = None

    def accent(self):
        return self.palette().color(QPalette.Link)

    # ------------------------------------------------------------------ content
    def _data(self, b):
        return BlockData(b["start"], b["end"], b.get("lang", ""), b.get("flag", ""), b.get("subs"),
                         b.get("orig_text", b["text"]), b.get("spk"), b.get("spk_unsure"), b.get("gap"),
                         b.get("source", ""))

    # ------------------------------------------------------------------ speaker labels (2.4.0)
    def _dark(self):
        return self.palette().color(QPalette.Base).lightness() < 128

    def marker_of(self, spk):
        from ..speakers import marker
        if spk not in self.speaker_order:
            self.speaker_order.append(spk)
        shape, light, dark = marker(self.speaker_order.index(spk))
        return shape, (dark if self._dark() else light)

    def _insert_speaker(self, cur, spk, unsure):
        if not spk:
            return
        name = self.speaker_names.get(spk) or spk
        shape, colour = self.marker_of(spk)
        href = f"s:{spk}"
        mf = QTextCharFormat()
        mf.setAnchor(True)
        mf.setAnchorHref(href)
        mf.setForeground(QColor(colour))
        mf.setToolTip("Speaker: click to rename or change (Edit > Rename Speaker, Alt+1 to Alt+9)")
        cur.insertText(shape + " ", mf)
        nf = QTextCharFormat(mf)
        nf.setForeground(self.palette().color(QPalette.Text))
        nf.setFontWeight(700)
        q = " (?)" if unsure else ""
        cur.insertText(f"[{name}]{q}" if self.label_style == "brackets" else f"{name}{q}:", nf)
        cur.insertText(" ", QTextCharFormat())

    def body_start(self, block):
        """Characters at the start of a block that are the time and speaker links (and the spaces after them)."""
        it = block.begin()
        pos = 0
        while not it.atEnd():
            frag = it.fragment()
            if not frag.isValid():
                break
            fmt = frag.charFormat()
            text = frag.text()
            if fmt.isAnchor() and fmt.anchorHref()[:2] in ("t:", "s:"):
                pos = frag.position() + frag.length() - block.position()
            elif not text.strip():
                pos = frag.position() + frag.length() - block.position()
            else:
                # a plain fragment that starts with spaces: skip them
                pos = frag.position() - block.position() + (len(text) - len(text.lstrip()))
                break
            it += 1
        if pos == 0:  # no links (pasted or typed text): fall back to the time pattern
            m = PREFIX.match(block.text())
            return m.end() if m else 0
        return pos

    def body_text(self, block):
        return block.text()[self.body_start(block):]

    def _speaker_range(self, block):
        """(start, end) document positions of a block's speaker label and the space after it; with no label, an
        empty range where one goes (after the time and its space). Neighbouring plain text can share a fragment
        with that space, so positions are counted in characters, not fragments."""
        base = block.position()
        text = block.text()
        time_end, a, e = 0, None, None
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            fmt = frag.charFormat()
            href = fmt.anchorHref() if fmt.isAnchor() else ""
            r0, r1 = frag.position() - base, frag.position() - base + frag.length()
            if href.startswith("t:"):
                time_end = r1
            elif href.startswith("s:"):
                a = r0 if a is None else a
                e = r1
            elif text[r0:r1].strip():
                break
            it += 1
        spaces = lambda i: len(text[i:]) - len(text[i:].lstrip(" "))
        if a is None:
            ins = time_end + spaces(time_end)
            return base + ins, base + ins
        return base + a, base + e + spaces(e)

    def set_block_speaker(self, block, spk, unsure=False):
        """Give one paragraph a speaker (or none) and redraw its label."""
        d = block.userData()
        if not isinstance(d, BlockData):
            return
        d.spk, d.spk_unsure = spk, bool(unsure)
        a, b = self._speaker_range(block)
        cur = QTextCursor(self.document())
        cur.setPosition(a)
        cur.setPosition(b, QTextCursor.KeepAnchor)
        cur.removeSelectedText()
        self._insert_speaker(cur, spk, unsure)
        self._cache = None

    def recolour(self):
        """After a theme change (2.4.2): the amber and blue line tints, the links and the speaker markers in the new
        theme's colours. Clears Undo, like refresh_labels."""
        modified = self.document().isModified()
        c = themes.colours(self._dark())
        self.document().setUndoRedoEnabled(False)
        cur = QTextCursor(self.document())
        block = self.document().begin()
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData) and d.flag in ("gap", "check"):
                bf = block.blockFormat()
                bf.setBackground(QColor(*c["gap" if d.flag == "gap" else "amber"]))
                cur.setPosition(block.position())
                cur.setBlockFormat(bf)
            it, first = block.begin(), True
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.charFormat().isAnchor() and not frag.charFormat().anchorHref().startswith("s:"):
                    f = QTextCharFormat()
                    f.setForeground(self.accent() if first else QColor(c["link"]))
                    cur.setPosition(frag.position())
                    cur.setPosition(frag.position() + frag.length(), QTextCursor.KeepAnchor)
                    cur.mergeCharFormat(f)
                first = False
                it += 1
            block = block.next()
        self.document().setUndoRedoEnabled(True)
        self.document().setModified(modified)
        self._cache = None
        if self.speaker_order:
            self.refresh_labels()

    def refresh_labels(self):
        """Redraw every speaker label (after a rename, merge or theme change). Clears Undo."""
        modified = self.document().isModified()
        self.document().setUndoRedoEnabled(False)
        block = self.document().begin()
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData):
                self.set_block_speaker(block, d.spk, d.spk_unsure)
            block = block.next()
        self.document().setUndoRedoEnabled(True)
        self.document().setModified(modified)
        self._cache = None

    def blocks_with_speaker(self, spk):
        out = []
        block = self.document().begin()
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData) and d.spk == spk:
                out.append(block)
            block = block.next()
        return out

    def _link(self, href, tip):
        f = QTextCharFormat()
        f.setAnchor(True)
        f.setAnchorHref(href)
        f.setForeground(QColor(themes.colour("link", self._dark())))
        f.setFontUnderline(True)
        f.setToolTip(tip)
        return f

    def _gap_format(self):
        bf = QTextBlockFormat()
        bf.setBottomMargin(6)
        bf.setBackground(QColor(*themes.colour("gap", self._dark())))
        return bf

    def _insert_gap_body(self, cur, gap, with_suggestion=True):
        """'Not transcribed: 5.0 s of speech – listen' (+ the text another model heard, with its two links)."""
        head, link = tc.note_parts(gap)
        bold = QTextCharFormat()
        bold.setFontWeight(QFont.Bold)
        label = "Not transcribed:"
        cur.insertText(label, bold)
        cur.insertText(head[len(label):], QTextCharFormat())
        cur.insertText(link, self._link(f"t:{float(gap['start']):.3f}", "Play the gap"))
        sugg = tc.suggestion_text(gap) if with_suggestion else ""
        if sugg:
            cur.insertText(LS + sugg + "  ", QTextCharFormat())
            cur.insertText(USE, self._link(f"use:{int(gap['id'])}", "Put this text in the transcript in place of the "
                                                                    "gap line (Edit > Use Suggested Text)"))
            cur.insertText("  ", QTextCharFormat())
            cur.insertText(DISMISS, self._link(f"dismiss:{int(gap['id'])}", "Keep the gap line without this text "
                                                                            "(Edit > Dismiss Suggestion)"))
        cur.setCharFormat(QTextCharFormat())

    def set_blocks(self, blocks, keep_modified=False):
        self.blockSignals(True)
        self.clear()
        self._cache = None
        self._hl = None
        self.setExtraSelections([])
        cur = self.textCursor()
        amber = QColor(*themes.colour("amber", self._dark()))
        for i, b in enumerate(blocks):
            if i:
                cur.insertBlock()
            if b.get("flag") == "gap" and b.get("gap"):
                cur.setBlockFormat(self._gap_format())
                self._insert_time(cur, b["start"])
                self._insert_gap_body(cur, b["gap"], b["gap"].get("state") != "dismissed")
                d = self._data(b)
                d.flag, d.subs = "gap", []
                d.text = cur.block().text()[self._prefix_len(cur.block()):]
                cur.block().setUserData(d)
                continue
            bf = QTextBlockFormat()
            bf.setBottomMargin(6)
            if b.get("flag") == "check":
                bf.setBackground(amber)
            cur.setBlockFormat(bf)
            self._insert_time(cur, b["start"])
            self._insert_speaker(cur, b.get("spk"), b.get("spk_unsure"))
            cur.insertText(b["text"], QTextCharFormat())
            cur.block().setUserData(self._data(b))
        self._cache = None
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        self.blockSignals(False)
        self.moveCursor(QTextCursor.Start)

    def _insert_time(self, cur, start):
        tf = QTextCharFormat()
        tf.setAnchor(True)
        tf.setAnchorHref(f"t:{start:.3f}")
        tf.setForeground(self.accent())
        tf.setToolTip("Play from here (Ctrl+click on any sentence plays it)")
        cur.insertText(f"[{fmt_time(start)}]", tf)
        cur.insertText(" ", QTextCharFormat())

    def append_block(self, b):
        """Live text while a job runs."""
        cur = QTextCursor(self.document())
        cur.movePosition(QTextCursor.End)
        if not self.document().isEmpty():
            cur.insertBlock()
        bf = QTextBlockFormat()
        bf.setBottomMargin(6)
        cur.setBlockFormat(bf)
        self._insert_time(cur, b["start"])
        self._insert_speaker(cur, b.get("spk"), b.get("spk_unsure"))   # each channel a speaker: live labels (2.4.1)
        cur.insertText(b["text"], QTextCharFormat())
        b = dict(b)
        b.setdefault("subs", [{"start": b["start"], "end": b["end"], "flag": b.get("flag", ""), "c0": 0,
                               "c1": len(b["text"])}])
        cur.block().setUserData(self._data(b))
        self._cache = None
        self.document().clearUndoRedoStacks()
        if time.monotonic() - self._manual > 4:
            self.ensureCursorVisible()

    def blocks(self):
        """The edited transcript. New lines a user typed join the block above.
        2.3.2: a "Not transcribed" line comes back as {"flag": "gap", "gap": record} while it shows what the program
        wrote (its state "dismissed" when the suggestion was dismissed); with the gap's text used, as a paragraph
        with "source" (the model); with words the user typed into it, as a paragraph of those words."""
        out = []
        block = self.document().begin()
        while block.isValid():
            data = block.userData()
            text = (self.body_text(block) if isinstance(data, BlockData) else PREFIX.sub("", block.text())).strip()
            if isinstance(data, BlockData) and data.gap:
                b = self._gap_block(data, text)
                if b:
                    out.append(b)
            elif isinstance(data, BlockData):
                b = {"start": data.start, "end": data.end, "text": text, "lang": data.lang, "flag": data.flag}
                if data.spk:
                    b["spk"] = data.spk
                    b["spk_unsure"] = data.spk_unsure
                if data.source:
                    b["source"] = data.source
                out.append(b)
            elif text and out:
                out[-1]["text"] = (out[-1]["text"] + " " + text).strip()
            block = block.next()
        return [b for b in out if b["text"]]

    def _gap_block(self, d, text):
        gap = dict(d.gap)
        note, full = gap_bodies(gap)
        base = {"start": d.start, "end": d.end, "lang": d.lang}
        if text == note.strip() or (full and text == full.strip()):
            gap["state"] = "dismissed" if (full and text == note.strip()) else "open"
            return dict(base, text=tc.note_text(gap), flag="gap", gap=gap)
        used = used_body(gap)
        if used and text == used.strip():
            b = dict(base, text=text, flag="", source=(gap.get("retry") or {}).get("model", ""),
                     gap_used=int(gap["id"]))
            if d.spk:  # the channel speaker of the gap, or one the user gave the paragraph (2.4.1)
                b["spk"], b["spk_unsure"] = d.spk, d.spk_unsure
            return b
        for piece in sorted([x for x in (full, note) if x], key=len, reverse=True):
            text = text.replace(piece.strip(), " ")
        sugg = tc.suggestion_text(dict(gap, state="open"))
        for piece in ([LS + sugg + "  " + USE + "  " + DISMISS, sugg, USE + "  " + DISMISS] if sugg else []):
            text = text.replace(piece, " ")
        text = re.sub(r"\s+", " ", text.replace(LS, " ")).strip()
        return dict(base, text=text, flag="", gap_typed=int(gap["id"])) if text else None

    # ------------------------------------------------------------------ gap lines (2.3.2)
    def _gap_block_by_id(self, gap_id):
        block = self.document().begin()
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData) and d.gap and int(d.gap.get("id", -1)) == int(gap_id):
                return block
            block = block.next()
        return None

    def gap_at_cursor(self):
        d = self.textCursor().block().userData()
        return dict(d.gap) if isinstance(d, BlockData) and d.gap else None

    def _replace_body(self, block, fill):
        """Replace the text after the block's time with fill(cursor) as one undoable edit."""
        cur = QTextCursor(block)
        cur.beginEditBlock()
        cur.setPosition(block.position() + self._prefix_len(block))
        cur.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        cur.removeSelectedText()
        cur.setCharFormat(QTextCharFormat())
        fill(cur)
        cur.endEditBlock()
        self._cache = None

    def update_gap(self, gap):
        """New information for a gap line (the text another model heard). The line is redrawn only while it still
        shows what the program wrote; returns True if it was redrawn."""
        block = self._gap_block_by_id(gap["id"])
        if block is None:
            return False
        d = block.userData()
        body = block.text()[self._prefix_len(block):].strip()
        note, full = gap_bodies(d.gap)
        if body not in {note.strip(), (full or note).strip()}:
            d.gap = dict(gap, state=d.gap.get("state", "open"))
            return False
        d.gap = dict(gap)
        self._replace_body(block, lambda c: self._insert_gap_body(c, d.gap, gap.get("state") != "dismissed"))
        d.text = block.text()[self._prefix_len(block):]
        return True

    def use_gap(self, gap_id, text, source):
        """Use this text: the gap line becomes a paragraph of the text another model heard (one undoable edit)."""
        block = self._gap_block_by_id(gap_id)
        if block is None:
            return False
        d = block.userData()
        d.gap = dict(d.gap, used_text=text, state="used")
        body = used_body(d.gap)
        cur = QTextCursor(block)
        cur.beginEditBlock()
        bf = QTextBlockFormat()
        bf.setBottomMargin(6)
        cur.setBlockFormat(bf)
        cur.setPosition(block.position() + self._prefix_len(block))
        cur.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        cur.removeSelectedText()
        d.spk, d.spk_unsure = d.gap.get("spk"), False   # a channel speaker's gap: the paragraph gets its label
        self._insert_speaker(cur, d.spk, False)
        cur.insertText(body, QTextCharFormat())
        cur.endEditBlock()
        d.source = source
        self._cache = None
        return True

    def dismiss_gap(self, gap_id):
        """Dismiss: keep the gap line without the text another model heard (one undoable edit)."""
        block = self._gap_block_by_id(gap_id)
        if block is None:
            return False
        d = block.userData()
        d.gap = dict(d.gap, state="dismissed")
        self._replace_body(block, lambda c: self._insert_gap_body(c, d.gap, False))
        return True

    # ------------------------------------------------------------------ sentences (proofreading)
    def _prefix_len(self, block):
        return self.body_start(block)

    def sentences(self):
        """Every sentence in order: start, end, flag, block, and its character range when the text is unedited."""
        if self._cache is not None:
            return self._cache
        out = []
        block = self.document().begin()
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData):
                pl = self._prefix_len(block)
                body = block.text()[pl:]
                valid = bool(d.subs) and body.strip() == (d.text or "").strip()
                subs = d.subs if valid else [{"start": d.start, "end": d.end, "flag": d.flag, "c0": 0,
                                              "c1": len(body)}]
                if not valid and d.subs:  # edited paragraph: keep the sentence times, highlight the paragraph
                    subs = [dict(s, c0=0, c1=len(body)) for s in d.subs]
                for i, s in enumerate(subs):
                    out.append({"start": s["start"], "end": s["end"], "flag": s.get("flag", ""), "block": block,
                                "c0": pl + s["c0"], "c1": pl + s["c1"], "exact": valid, "index": i})
            block = block.next()
        self._cache = out
        return out

    def sentence_at_time(self, t, sents=None):
        best = None
        for s in sents if sents is not None else self.sentences():
            if s["start"] <= t + 0.05:
                best = s
            else:
                break
        return best

    def sentence_at_cursor(self, cur=None):
        cur = cur or self.textCursor()
        block = cur.block()
        pos = cur.position() - block.position()
        best = None
        for s in self.sentences():
            if s["block"] == block:
                if best is None or (s["exact"] and s["c0"] <= pos):
                    best = s
            elif best is not None:
                break
        return best

    def select_sentence(self, s):
        cur = QTextCursor(s["block"])
        cur.setPosition(s["block"].position() + s["c0"])
        cur.setPosition(s["block"].position() + s["c1"], QTextCursor.KeepAnchor)
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def highlight_time(self, t, follow=True):
        """Highlight the paragraph and the sentence being played; scroll so it stays in view."""
        s = self.sentence_at_time(t)
        if s is None:
            self.clear_highlight()
            return
        key = (s["block"].blockNumber(), s["index"], s["exact"])
        if key == self._hl:
            return
        self._hl = key
        hi = self.palette().color(QPalette.Highlight)
        para = QTextEdit.ExtraSelection()
        pcur = QTextCursor(s["block"])  # the whole paragraph, every line full width
        pcur.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        para.cursor = pcur
        pc = QColor(hi)
        pc.setAlpha(28)
        para.format.setBackground(pc)
        para.format.setProperty(QTextFormat.FullWidthSelection, True)
        sels = [para]
        if s["exact"]:
            sent = QTextEdit.ExtraSelection()
            c = QTextCursor(s["block"])
            c.setPosition(s["block"].position() + s["c0"])
            c.setPosition(s["block"].position() + s["c1"], QTextCursor.KeepAnchor)
            sent.cursor = c
            sc = QColor(hi)
            sc.setAlpha(80)
            sent.format.setBackground(sc)
            sels.append(sent)
        self.setExtraSelections(sels)
        if follow:
            self._follow(s)

    def clear_highlight(self):
        if self._hl is not None:
            self._hl = None
            self.setExtraSelections([])

    def _follow(self, s):
        if time.monotonic() - self._manual < 4:  # the user is reading or typing elsewhere: do not jump
            return
        c = QTextCursor(s["block"])
        c.setPosition(s["block"].position() + s["c0"])
        r = self.cursorRect(c)
        h = self.viewport().height()
        if r.top() < h * 0.1 or r.bottom() > h * 0.85:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + r.top() - int(h * 0.3))

    def _user_scrolled(self, *_):
        self._manual = time.monotonic()

    # ------------------------------------------------------------------ old helpers
    def block_at_time(self, t):
        block = self.document().begin()
        best = None
        while block.isValid():
            d = block.userData()
            if isinstance(d, BlockData) and d.start <= t + 0.01:
                best = block
            block = block.next()
        return best

    def go_to_time(self, t):
        b = self.block_at_time(t)
        if b:
            cur = QTextCursor(b)
            self.setTextCursor(cur)
            self.ensureCursorVisible()

    # ------------------------------------------------------------------ mouse and keys
    def mouseReleaseEvent(self, e):
        href = self.anchorAt(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if e.button() != Qt.LeftButton or self.textCursor().hasSelection():
            return
        if href.startswith("t:"):
            self.time_clicked.emit(float(href[2:]))
        elif href.startswith("s:"):
            block = self.cursorForPosition(e.position().toPoint()).block()
            self.speaker_clicked.emit(block, e.globalPosition().toPoint())
        elif href.startswith(("use:", "dismiss:")):
            kind, _, gid = href.partition(":")
            self.gap_action.emit(kind, int(gid))
        elif e.modifiers() & Qt.ControlModifier:  # Ctrl+click: play the sentence under the mouse
            s = self.sentence_at_cursor(self.cursorForPosition(e.position().toPoint()))
            if s:
                self.time_clicked.emit(s["start"])

    def mouseMoveEvent(self, e):
        href = self.anchorAt(e.position().toPoint())
        self.viewport().setCursor(Qt.PointingHandCursor if href.startswith(("t:", "s:", "use:", "dismiss:"))
                                  else Qt.IBeamCursor)
        super().mouseMoveEvent(e)

    def contextMenuEvent(self, e):
        menu = self.createStandardContextMenu(e.pos())
        if self.context_hook:
            self.context_hook(menu, self.cursorForPosition(e.pos()).block())
        menu.exec(e.globalPos())

    def wheelEvent(self, e):
        self._manual = time.monotonic()
        super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.key() not in (Qt.Key_F5, Qt.Key_F6, Qt.Key_F7, Qt.Key_F8, Qt.Key_F9, Qt.Key_Escape):
            self._manual = time.monotonic()
        super().keyPressEvent(e)
