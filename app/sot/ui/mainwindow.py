"""Main window: menus, Media input with queue and player, Transcript / Raw output tabs,
status line and statistics bar. Recognition runs in the worker process (sot.worker)."""
import datetime
import html
import logging
import math
import os
import time
from collections import Counter

from PySide6.QtCore import QMimeData, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QDesktopServices, QFont, QFontDatabase, QIcon, QKeySequence, QShortcut,
                           QTextCursor)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSlider, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QTabWidget, QToolButton, QVBoxLayout, QWidget, QStyle,
                               QSizePolicy)

from .. import APP_NAME, APP_TITLE, SESSION_EXT, VERSION, audioproc, exporters, media, paths, postproc, session, stats, system
from .. import channels as chmod
from .. import speakers as spk
from .. import spelling, themes, voicelib
from .. import summary as summ
from .. import transcript_check as tc
from ..modelmgr import LANG_NAMES, human_size, ram_gb
from ..summaryworker import SummaryWorker
from ..settings import DEFAULTS
from .dialogs import (AboutDialog, ExportDialog, FindReplaceDialog, FirstRunDialog, LicenceDialog, ReportDialog,
                      ShortcutsDialog, file_properties_text, parse_time)
from .options import HOTWORD_LIMIT, LANGS, OptionsDialog, run_with_progress
from . import contrast, fieldguard, theming
from .player import Player
from .speakerui import (DEFAULT_NAME, ConsentDialog, IdentifyDialog, SpeakersPanel, VoiceLibraryDialog,
                        detail_text, split_default)
from .summaryview import SummaryView, to_html
from .transcript import TranscriptEdit

SUMMARY_TAB = 5  # Options > AI Summary
SPEAKERS_TAB = 6  # Options > Speakers (2.4.0)

log = logging.getLogger("window")
MEDIA_FILTER = "Audio and video (*.wav *.mp3 *.m4a *.aac *.flac *.ogg *.opus *.wma *.mp4 *.mkv *.mov *.avi *.webm);;All files (*)"
SPEEDS = [(0.5, "0.5\u00d7"), (0.75, "0.75\u00d7"), (1.0, "1\u00d7"), (1.25, "1.25\u00d7"), (1.5, "1.5\u00d7")]
NOISE = [("off", "Off"), ("light", "Light"), ("strong", "Strong")]
MEDIA_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma", ".mp4", ".mkv", ".mov", ".avi", ".webm"}


class MainWindow(QMainWindow):
    def __init__(self, settings, manager, worker, icon_path):
        super().__init__()
        contrast.keep_placeholder_readable(QApplication.instance())  # secondary text at 4.5:1 or more
        fieldguard.install(QApplication.instance())  # 2.4.2: a field takes the mouse wheel only after a click
        self.settings = settings
        self.manager = manager
        self.worker = worker
        self.icon_path = icon_path
        self.setWindowIcon(QIcon(icon_path))
        self.setAcceptDrops(True)
        # state
        self.info = None          # probe() of the open file
        self.track = 0
        self.segments = []        # cleaned segments of the last job (with "orig")
        self.raw_lines = []
        self.cleanup_log = []
        self.stats = {}
        self.job = None           # running job description
        self.job_t0 = 0.0
        self.job_segments = []
        self.queue = []           # [{"path", "info", "status", "error"}]
        self.queue_totals = None
        self.session_path = None
        self.media_sha = None
        self.stop_all = False
        self.find_dlg = None
        self.last_find = None
        self.tray = None
        self.job_meta = {}
        self.shown_blocks = []
        self.resume = None        # while a resumed job runs: the text and statistics from before
        self.autosave_paths = {}  # files the last auto-save wrote, overwritten when a stopped job is resumed
        self._last_hl = None
        self._journal_t = 0.0
        self.summary = None       # {"text", "model", "language", "created", "stats", ...} of the AI summary on screen
        self.sjob = None          # the AI summary being written
        self.summary_modified = False
        self.speakers = {}        # speaker id -> {"name", "person", "level", "score", "centroid", ...} (2.4.0)
        self.speaker_run = {}     # how the speakers on screen were found (models, channels, date)
        self.spjob = None         # speaker identification running in the worker
        self.coverage = None      # 2.3.2: the transcript check of the text on screen (transcript_check.check)
        self.levels = {}          # 2.3.2: loudness every 100 ms, {"mix" or "0", "1" (channel): array}
        self.sworker = SummaryWorker(settings.data_folder())
        self._build_ui()
        self._build_menus()
        for n in range(1, 10):  # Alt+1..Alt+9: the paragraph at the cursor gets the n-th speaker of the panel
            sc = QShortcut(QKeySequence(f"Alt+{n}"), self)
            sc.activated.connect(lambda n=n: self.set_speaker_by_number(n))
        # Windows cannot replace a loaded model's files
        self.manager.before_update = lambda: (self.worker.unload(), self.sworker.unload())
        self.player = Player()
        self.player.speed = float(settings.get("general.playback_speed"))
        self.player.denoise = settings.get("advanced.noise_reduction") if settings.get("advanced.noise_in_player") else "off"
        self.player.state_changed.connect(self._player_state)
        self.player.error.connect(lambda m: self.status_msg(m))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.apply_settings()
        self.refresh_models()
        self.update_title()
        self.update_actions()
        geo = settings.get("general.geometry")
        if geo:
            from PySide6.QtCore import QByteArray
            self.restoreGeometry(QByteArray.fromHex(geo.encode()))
        else:
            self.resize(1100, 760)

    # ================================================================== UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(10, 8, 10, 6)
        # ---- Media input
        box = QGroupBox("Media input")
        bv = QVBoxLayout(box)
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open…")
        self.open_btn.setToolTip("Open a recording (Ctrl+O). You can also drop files on the window.")
        self.open_btn.clicked.connect(self.open_media)
        row.addWidget(self.open_btn)
        self.info_label = QLabel("No file open. Drop a recording here.")
        self.info_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.info_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)  # the button keeps its full text
        self.info_label.setMinimumWidth(120)
        row.addWidget(self.info_label, 1)
        self.track_combo = QComboBox()
        self.track_combo.setVisible(False)
        self.track_combo.currentIndexChanged.connect(self._track_changed)
        row.addWidget(self.track_combo)
        self.go_btn = QPushButton("Transcribe")
        self.go_btn.setMinimumHeight(34)
        f = self.go_btn.font()
        f.setBold(True)
        self.go_btn.setFont(f)
        self.go_btn.clicked.connect(self.transcribe_or_stop)
        row.addWidget(self.go_btn)
        bv.addLayout(row)
        # queue
        self.queue_box = QWidget()
        qh = QHBoxLayout(self.queue_box)
        qh.setContentsMargins(0, 0, 0, 0)
        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(["#", "Name", "Length", "Status"])
        self.queue_table.verticalHeader().hide()
        self.queue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.queue_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.queue_table.setMaximumHeight(130)
        self.queue_table.cellDoubleClicked.connect(self._queue_open)
        qh.addWidget(self.queue_table, 1)
        qb = QVBoxLayout()
        for text, slot in (("Remove", self.queue_remove), ("Move up", lambda: self.queue_move(-1)),
                           ("Move down", lambda: self.queue_move(1))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            qb.addWidget(b)
        qb.addStretch(1)
        qh.addLayout(qb)
        self.queue_box.setVisible(False)
        bv.addWidget(self.queue_box)
        # player
        prow = QHBoxLayout()
        st = self.style()
        self.play_btn = QToolButton()
        self.play_btn.setIcon(st.standardIcon(QStyle.SP_MediaPlay))
        self.play_btn.setToolTip("Play / Pause (F9, or Space outside the text)")
        self.play_btn.clicked.connect(self.play_pause)
        self.back_btn = QToolButton()
        self.back_btn.setIcon(st.standardIcon(QStyle.SP_MediaSeekBackward))
        self.back_btn.setToolTip("Skip back 5 s (Ctrl+Left)")
        self.back_btn.clicked.connect(lambda: self.skip(-5))
        self.fwd_btn = QToolButton()
        self.fwd_btn.setIcon(st.standardIcon(QStyle.SP_MediaSeekForward))
        self.fwd_btn.setToolTip("Skip forward 5 s (Ctrl+Right)")
        self.fwd_btn.clicked.connect(lambda: self.skip(5))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderReleased.connect(self._slider_seek)
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self._dragging = False
        self.pos_label = QLabel("00:00:00 / 00:00:00")
        self.speed_combo = QComboBox()
        for sp, label in SPEEDS:
            self.speed_combo.addItem(label, sp)
        self.speed_combo.setToolTip("Playback speed (the pitch stays natural). 0.75\u00d7 helps when checking fast speech.")
        self.speed_combo.currentIndexChanged.connect(lambda _: self.set_playback_speed(self.speed_combo.currentData()))
        self.follow_btn = QToolButton()
        self.follow_btn.setText("Follow")
        self.follow_btn.setCheckable(True)
        self.follow_btn.setToolTip("Follow playback: the transcript scrolls with the audio and the sentence being "
                                   "played is highlighted. F6 replays the sentence, F7/F8 go to unsure (amber) lines.")
        self.follow_btn.toggled.connect(lambda on: self._set_quick("general.follow_playback", on))
        for w in (self.back_btn, self.play_btn, self.fwd_btn):
            prow.addWidget(w)
        prow.addWidget(self.slider, 1)
        prow.addWidget(self.pos_label)
        prow.addWidget(self.speed_combo)
        prow.addWidget(self.follow_btn)
        bv.addLayout(prow)
        v.addWidget(box)
        # ---- tabs
        self.tabs = QTabWidget()
        self.editor = TranscriptEdit()
        self.editor.time_clicked.connect(self.play_from)
        self.editor.textChanged.connect(self._edited)
        self.editor.gap_action.connect(self._gap_action)
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setLineWrapMode(QPlainTextEdit.NoWrap)
        mono = QFont("Consolas") if os.name == "nt" else QFontDatabase.systemFont(QFontDatabase.FixedFont)
        mono.setStyleHint(QFont.Monospace)
        self.raw.setFont(mono)
        self.tabs.addTab(self.editor, "Transcript")
        self.tabs.addTab(self.raw, "Raw output")
        self.summary_view = SummaryView()  # shown as a third tab when Options > AI Summary is on
        self.summary_view.time_clicked.connect(self.play_from)
        self.summary_view.run_requested.connect(lambda: self.start_summary())
        self.summary_view.stop_requested.connect(self.stop_summary)
        self.summary_view.copy_requested.connect(self.copy_summary)
        self.summary_view.save_requested.connect(self.save_summary_as)
        self.summary_view.options_requested.connect(lambda: self.options(SUMMARY_TAB))
        self.summary_view.edited.connect(self._summary_edited)
        self.summary_view.b_edit.toggled.connect(self._summary_edit_toggled)
        self.tabs.currentChanged.connect(self._tab_changed)
        from PySide6.QtWidgets import QSplitter
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.tabs)
        self.spk_panel = SpeakersPanel()
        self.spk_panel.rename.connect(self.rename_speaker)
        self.spk_panel.play.connect(self.play_speaker)
        self.spk_panel.merge_requested.connect(self.merge_speakers)
        self.spk_panel.save_requested.connect(self.save_voices)
        self.spk_panel.identify_requested.connect(self.identify_speakers)
        self.split.addWidget(self.spk_panel)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 1)
        self.spk_panel.setVisible(False)
        self.editor.speaker_clicked.connect(self._speaker_menu)
        self.editor.context_hook = self._speaker_context
        v.addWidget(self.split, 1)
        # ---- status line
        srow = QHBoxLayout()
        self.stage_label = QLabel("Ready")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setMaximumHeight(12)
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)
        srow.addWidget(self.stage_label, 1)
        srow.addWidget(self.progress)
        v.addLayout(srow)
        # ---- statistics bar
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        v.addWidget(line)
        self.stats_label = QLabel(" ")
        self.stats_label.setContextMenuPolicy(Qt.CustomContextMenu)
        self.stats_label.customContextMenuRequested.connect(self._stats_menu)
        self.stats_label.setStyleSheet("color: palette(placeholder-text);")
        v.addWidget(self.stats_label)

    def _act(self, menu, text, slot=None, shortcut=None, checkable=False, tip=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if checkable:
            a.setCheckable(True)
            if slot:
                a.toggled.connect(slot)
        elif slot:
            a.triggered.connect(slot)
        if tip:
            a.setStatusTip(tip)
        menu.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        # File
        m = mb.addMenu("&File")
        self.a_open = self._act(m, "&Open Media…", self.open_media, "Ctrl+O")
        self.recent_menu = m.addMenu("Open &Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self._act(m, "Open &Transcript…", self.open_session)
        self._act(m, "Open Output &Folder", self.open_output_folder, "Ctrl+Shift+O")
        m.addSeparator()
        self.a_save = self._act(m, "&Save Transcript", self.save_session, "Ctrl+S")
        self.a_save_as = self._act(m, "Save Transcript &As…", self.save_session_as, "Ctrl+Shift+S")
        self.a_export = self._act(m, "&Export…", self.export_dialog, "Ctrl+E")
        self.a_copy_tr = self._act(m, "&Copy Transcript", self.copy_transcript, "Ctrl+Shift+C")
        m.addSeparator()
        self.a_props = self._act(m, "File &Properties…", self.file_properties, "Alt+Return")
        self.a_close = self._act(m, "C&lose", self.close_file, "Ctrl+W")
        self._act(m, "E&xit", self.close, "Ctrl+Q")
        # Edit
        m = mb.addMenu("&Edit")
        self.a_undo = self._act(m, "&Undo", lambda: self.editor.undo(), "Ctrl+Z")
        self.a_redo = self._act(m, "&Redo", lambda: self.editor.redo(), "Ctrl+Y")
        m.addSeparator()
        self.a_cut = self._act(m, "Cu&t", lambda: self._active().cut(), "Ctrl+X")
        self.a_copy = self._act(m, "&Copy", lambda: self._active().copy(), "Ctrl+C")
        self.a_paste = self._act(m, "&Paste", lambda: self._active().paste(), "Ctrl+V")
        self.a_selall = self._act(m, "Select &All", lambda: self._active().selectAll(), "Ctrl+A")
        m.addSeparator()
        self._act(m, "&Find…", lambda: self.find_dialog(False), "Ctrl+F")
        self._act(m, "Find &Next", self.find_next, "F3")
        self._act(m, "R&eplace…", lambda: self.find_dialog(True), "Ctrl+H")
        m.addSeparator()
        self.a_add_vocab = self._act(m, "Add Selection to &Vocabulary…", self.add_selection_to_vocab)
        self._act(m, "Add &Names from Documents…", self.names_from_documents)
        self.a_apply_vocab = self._act(m, "Apply Vocabulary &Replacements", self.apply_vocab)
        self.a_spelling = self._act(m, "Change English &Spelling…", self.change_spelling)
        self._act(m, "&Go to Time…", self.go_to_time, "Ctrl+G")
        m.addSeparator()
        self.a_rename_spk = self._act(m, "Re&name Speaker…", lambda: self.rename_speaker_dialog())
        self.a_change_spk = self._act(m, "C&hange Speaker of Paragraph…", lambda: self.change_paragraph_speaker())
        self.a_merge_spk = self._act(m, "&Merge Speakers…", lambda: self.merge_speakers())
        self.a_use_gap = self._act(m, "Use Suggested Te&xt", lambda: self.use_gap_text(), "Ctrl+Shift+U",
                                   tip="On a Not transcribed line: use the text another model heard there")
        self.a_dismiss_gap = self._act(m, "&Dismiss Suggestion", lambda: self.dismiss_gap_text(), "Ctrl+Shift+D",
                                       tip="On a Not transcribed line: keep the line without the other model's text")
        for a in (self.a_cut, self.a_copy, self.a_paste, self.a_selall, self.a_undo, self.a_redo):
            a.setShortcutContext(Qt.WidgetWithChildrenShortcut)  # let the text widgets handle their own keys
        # Transcribe
        m = mb.addMenu("&Transcribe")
        self.a_go = self._act(m, "&Transcribe / Resume", self.transcribe, "F5")
        self.a_restart = self._act(m, "Start &Again from the Beginning", self.start_again)
        self.a_stop = self._act(m, "&Stop", self.stop, "Esc")
        m.addSeparator()
        self.a_sum_go = self._act(m, "Write AI &Summary", lambda: self.start_summary(), "Ctrl+M")
        self.a_sum_stop = self._act(m, "Stop AI Su&mmary", self.stop_summary)
        self.a_spk_go = self._act(m, "&Identify Speakers…", lambda: self.identify_speakers(), "Ctrl+D")
        self.a_spk_stop = self._act(m, "Stop Speaker Identi&fication", self.stop_speakers)
        self.a_spk_clear = self._act(m, "&Clear Speaker Labels", self.clear_speaker_labels)
        m.addSeparator()
        self.a_play = self._act(m, "&Play / Pause", self.play_pause, "F9")
        self.a_replay = self._act(m, "&Replay Sentence", self.replay_sentence, "F6")
        self.a_prev_unsure = self._act(m, "Previous &Unsure Line or Gap", lambda: self.unsure_line(-1), "F7")
        self.a_next_unsure = self._act(m, "&Next Unsure Line or Gap", lambda: self.unsure_line(1), "F8")
        self._act(m, "Skip &Back 5 s\tCtrl+Left", lambda: self.skip(-5))
        self._act(m, "Skip &Forward 5 s\tCtrl+Right", lambda: self.skip(5))
        self.pspeed_menu = m.addMenu("Playback Spee&d")
        self.pspeed_group = QActionGroup(self)
        for v, label in SPEEDS:
            a = QAction(label, self, checkable=True)
            a.setData(v)
            a.triggered.connect(lambda _=False, x=v: self.set_playback_speed(x))
            self.pspeed_group.addAction(a)
            self.pspeed_menu.addAction(a)
        self.a_follow = self._act(m, "Follow Pla&yback", lambda on: self._set_quick("general.follow_playback", on),
                                  checkable=True)
        for key, slot in (("Space", self.play_pause), ("Ctrl+Left", lambda: self.skip(-5)),
                          ("Ctrl+Right", lambda: self.skip(5))):
            QShortcut(QKeySequence(key), self, slot)  # editable text claims these keys first (ShortcutOverride)
        m.addSeparator()
        self.lang_menu = m.addMenu("&Language")
        self.lang_group = QActionGroup(self)
        for key, name in LANGS:
            a = QAction(name, self, checkable=True)
            a.setData(key)
            a.triggered.connect(lambda _=False, k=key: self._set_quick("transcription.language", k))
            self.lang_group.addAction(a)
            self.lang_menu.addAction(a)
        self.model_menu = m.addMenu("&Model")
        self.model_menu.aboutToShow.connect(self._fill_model_menu)
        self.speed_menu = m.addMenu("&Speed")
        self.speed_group = QActionGroup(self)
        for key, name in (("fast", "Fast (beam 1)"), ("accurate", "Accurate (beam 5)")):
            a = QAction(name, self, checkable=True)
            a.setData(key)
            a.triggered.connect(lambda _=False, k=key: self._set_quick("transcription.speed", k))
            self.speed_group.addAction(a)
            self.speed_menu.addAction(a)
        self.noise_menu = m.addMenu("&Noise Reduction")
        self.noise_group = QActionGroup(self)
        for key, label in NOISE:
            a = QAction(label, self, checkable=True)
            a.setData(key)
            a.triggered.connect(lambda _=False, k=key: self._set_quick("advanced.noise_reduction", k))
            self.noise_group.addAction(a)
            self.noise_menu.addAction(a)
        self.noise_menu.addSeparator()
        self.a_noise_play = QAction("Hear It in the Player", self, checkable=True)
        self.a_noise_play.toggled.connect(lambda on: self._set_quick("advanced.noise_in_player", on))
        self.noise_menu.addAction(self.a_noise_play)
        self.vocab_menu = m.addMenu("&Vocabulary Set")
        self.vocab_menu.aboutToShow.connect(self._fill_vocab_menu)
        m.addSeparator()
        self._act(m, "&Add Files to Queue…", self.add_to_queue)
        # Options
        m = mb.addMenu("&Options")
        for i, name in enumerate(["General", "Transcription", "Vocabulary", "Output", "Advanced", "AI Summary",
                                  "Speakers"]):
            label = {"AI Summary": "AI S&ummary…", "Speakers": "S&peakers…"}.get(name, f"&{name}…")
            self._act(m, label, lambda _=False, t=i: self.options(t))
        self._act(m, "&Voice Library…", self.voice_library)
        m.addSeparator()
        self.a_use_summary = self._act(m, "Use AI Su&mmary", lambda on: self._set_quick("summary.enabled", on),
                                       checkable=True)
        self.a_offline = self._act(m, "Offline &Mode", self._toggle_offline, checkable=True)
        self.a_autosave = self._act(m, "Auto-save &Transcript", self._toggle_autosave, checkable=True)
        self.a_awake = self._act(m, "&Keep PC Awake During Jobs",
                                 lambda on: self._set_quick("general.keep_awake", on), checkable=True)
        self.a_top = self._act(m, "Always on &Top", self._toggle_top, checkable=True)
        self.a_spk_panel = self._act(m, "Show Speakers Pa&nel", lambda on: self._set_quick("speakers.show_panel", on),
                                     checkable=True)
        m.addSeparator()
        self._act(m, "All &Settings…", lambda: self.options(self.settings.get("general.last_options_tab")), "Ctrl+,")
        # Help
        m = mb.addMenu("&Help")
        self._act(m, "&Help Contents", self.help_contents, "F1")
        self._act(m, "&Keyboard Shortcuts", lambda: ShortcutsDialog(self).exec(), "Ctrl+/")
        self._act(m, "Open &Log Folder", lambda: system.open_folder(os.path.join(self.settings.data_folder(), "logs")))
        self._act(m, "Check for &Updates", self.check_updates)
        m.addSeparator()
        self._act(m, "L&icence…", self.licence_info)   # &L is Open Log Folder
        self._act(m, "&About", self.about)

    def licence_info(self):
        """Help > Licence (2.4.1); modeless, so the program folder can be opened beside it."""
        dlg = LicenceDialog(self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        self._licence_dlg = dlg
        dlg.open()

    def about(self):
        AboutDialog(self, self.icon_path).exec()   # reads the licence again each time, on this computer only

    def _active(self):
        w = self.tabs.currentWidget()
        if w is self.summary_view:
            return self.summary_view.editor if self.summary_view.b_edit.isChecked() else self.summary_view.browser
        return self.editor if self.tabs.currentIndex() == 0 else self.raw

    def _tab_changed(self, _i):
        if self.tabs.currentWidget() is self.summary_view:
            self.tabs.setTabText(self.tabs.indexOf(self.summary_view), "AI summary")
        self.update_actions()

    def _sync_summary_tab(self):
        """The AI summary tab is there only while Options > AI Summary > Use AI summary is on."""
        on = bool(self.settings.get("summary.enabled"))
        i = self.tabs.indexOf(self.summary_view)
        if on and i < 0:
            self.tabs.addTab(self.summary_view, "AI summary")
            if self.summary:
                self._show_summary()
            elif self.sjob is None:
                self.summary_view.set_state("waiting" if self.job else "empty")
        elif not on and i >= 0:
            if self.sjob:
                self.stop_summary()
            self.tabs.removeTab(i)

    # ================================================================== settings in the window
    def apply_settings(self):
        s = self.settings
        f = self.editor.font()
        f.setPointSize(int(s.get("general.font_size")))
        self.editor.setFont(f)
        for a in self.lang_group.actions():
            a.setChecked(a.data() == s.get("transcription.language"))
        for a in self.speed_group.actions():
            a.setChecked(a.data() == s.get("transcription.speed"))
        for a in self.noise_group.actions():
            a.setChecked(a.data() == s.get("advanced.noise_reduction"))
        sp = float(s.get("general.playback_speed"))
        for a in self.pspeed_group.actions():
            a.setChecked(abs(a.data() - sp) < 1e-3)
        self.speed_combo.blockSignals(True)
        self.speed_combo.setCurrentIndex(max(0, self.speed_combo.findData(sp)))
        self.speed_combo.blockSignals(False)
        for w, on in ((self.a_follow, s.get("general.follow_playback")), (self.follow_btn, s.get("general.follow_playback")),
                      (self.a_noise_play, s.get("advanced.noise_in_player"))):
            w.blockSignals(True)
            w.setChecked(bool(on))
            w.blockSignals(False)
        if hasattr(self, "player"):
            self.player.set_options(speed=sp, denoise=s.get("advanced.noise_reduction")
                                    if s.get("advanced.noise_in_player") else "off")
        self.summary_view.set_font_size(int(s.get("general.font_size")))
        self._sync_summary_tab()
        for a, on in ((self.a_use_summary, s.get("summary.enabled")),
                      (self.a_offline, s.get("advanced.offline")), (self.a_autosave, s.get("output.autosave") != "off"),
                      (self.a_awake, s.get("general.keep_awake")), (self.a_top, s.get("general.always_on_top")),
                      (self.a_spk_panel, s.get("speakers.show_panel"))):
            a.blockSignals(True)
            a.setChecked(bool(on))
            a.blockSignals(False)
        top = bool(s.get("general.always_on_top"))
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) != top:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, top)
            self.show()
        if themes.normal(s.get("general.theme")) != themes.current() or not getattr(self, "_theme_set", False):
            apply_theme(s.get("general.theme"))
            self._theme_set = True
            self.editor.recolour()  # tints, links and markers in the new theme's colours
        self.editor.label_style = s.get("speakers.label_style")
        if self.speakers:
            self.editor.refresh_labels()
        self.refresh_speaker_panel()
        self.update_go_label()

    def _set_quick(self, key, value):
        self.settings.set(key, value)
        self._save_settings()
        self.apply_settings()
        self.update_actions()

    def _save_settings(self):
        try:
            self.settings.save()
        except OSError as ex:
            self.status_msg(f"Settings could not be saved: {ex}")

    def _toggle_offline(self, on):
        self._set_quick("advanced.offline", on)
        paths_note = "Offline Mode is on: no network call is possible." if on else \
            "Offline Mode is off: the network is used only when you start a model download."
        self.status_msg(paths_note)

    def _toggle_autosave(self, on):
        self._set_quick("output.autosave", "session+exports" if on else "off")

    def _toggle_top(self, on):
        self._set_quick("general.always_on_top", on)

    def options(self, tab=0, focus_model=None, vocab_heard=None):
        dlg = OptionsDialog(self, self.settings, self.manager, tab, focus_model, vocab_heard)
        dlg.applied.connect(self._options_applied)
        dlg.show_first_run.connect(lambda: QTimer.singleShot(0, self.first_run))
        dlg.exec()
        self.refresh_models()
        self.apply_settings()
        self.update_actions()

    def _options_applied(self):
        new_data = self.settings.data_folder()
        if new_data != getattr(self.worker, "data_folder", new_data):
            paths.setup_logging(new_data)
        self.apply_settings()
        self.refresh_models()

    def refresh_models(self):
        self.manager.scan()
        if self.manager.installed() and not self.settings.get("advanced.offline_auto_done"):
            # Network: "On once a model is installed"
            self.settings.set("advanced.offline", True)
            self.settings.set("advanced.offline_auto_done", True)
            self._save_settings()
            self.apply_settings()
            self.status_msg("A model is installed, so Offline Mode is now on. Turn it off in the Options menu to "
                            "download more models.")
        self.update_go_label()

    def _fill_model_menu(self):
        self.model_menu.clear()
        g = QActionGroup(self.model_menu)
        cur = self.settings.get("transcription.model")
        items = [("auto", "Automatic")] + [(m.key, m.name) for m in sorted(self.manager.installed(), key=lambda m: m.name)]
        if cur != "auto" and not any(k == cur for k, _ in items):
            cur = "auto"
        for key, name in items:
            a = QAction(name, self.model_menu, checkable=True)
            a.setChecked(key == cur)
            a.triggered.connect(lambda _=False, k=key: self._set_quick("transcription.model", k))
            g.addAction(a)
            self.model_menu.addAction(a)
        if len(items) == 1:
            self.model_menu.addSeparator()
            self.model_menu.addAction("Install models…", lambda: self.options(1))

    def _fill_vocab_menu(self):
        self.vocab_menu.clear()
        g = QActionGroup(self.vocab_menu)
        for name in self.settings.get("vocabulary.sets"):
            a = QAction(name, self.vocab_menu, checkable=True)
            a.setChecked(name == self.settings.get("vocabulary.active"))
            a.triggered.connect(lambda _=False, n=name: self._set_quick("vocabulary.active", n))
            g.addAction(a)
            self.vocab_menu.addAction(a)
        self.vocab_menu.addSeparator()
        self.vocab_menu.addAction("Edit Vocabulary…", lambda: self.options(2))

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = [p for p in self.settings.get("general.recent")]
        for p in rec:
            a = self.recent_menu.addAction(os.path.basename(p), lambda _=False, x=p: self.open_path(x))
            a.setStatusTip(p)
            a.setToolTip(p)
            a.setEnabled(os.path.exists(p))
        if not rec:
            self.recent_menu.addAction("(empty)").setEnabled(False)
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("Clear List", lambda: self._set_quick("general.recent", []))

    # ================================================================== model choice
    def model_dict(self, m):
        return {"key": m.key, "kind": m.kind, "folder": m.folder, "name": m.name, "short": m.short,
                "languages": list(m.languages)}

    def plan(self):
        """Returns (model ModelInfo or None, language, lid ModelInfo or None, error text)."""
        s = self.settings
        lang = s.get("transcription.language")
        key = s.get("transcription.model")
        if key != "auto":
            m = self.manager.find(key)
            if not m or not m.installed:
                return None, lang, None, ("not_installed", key)
            if lang != "auto" and lang not in m.languages:
                return None, lang, None, ("language", f"{m.name} cannot transcribe {LANG_NAMES[lang]}.")
            lid = self.manager.lid_model() if lang == "auto" else None
            return m, lang, lid, None
        if not self.manager.installed():
            return None, lang, None, ("none", None)
        if lang != "auto":
            c = self.manager.candidates(lang)
            if not c:
                return None, lang, None, ("language", f"No installed model can transcribe {LANG_NAMES[lang]}. "
                                          "Open Options > Transcription to download one.")
            return c[0], lang, None, None
        lid = self.manager.lid_model()
        inst = self.manager.installed()
        return (inst[0] if len(inst) == 1 else None), lang, lid, None

    def update_go_label(self):
        if self.job:
            self.go_btn.setText("Stop")
            return
        rp = self.resume_point()
        if rp is not None:
            jm = self.job_meta or {}
            mname = (jm.get("model") or {}).get("name") or "the same model"
            lname = LANG_NAMES.get(jm.get("language"), jm.get("language") or "")
            self.go_btn.setText(f"Resume from {media.fmt_clock(rp)} \u2013 {mname}" + (f" \u00b7 {lname}" if lname else ""))
            self.go_btn.setToolTip("Carry on from where the job stopped and keep the text done so far (F5). "
                                   "Transcribe > Start Again from the Beginning starts over.")
            return
        m, lang, lid, err = self.plan()
        lname = LANG_NAMES.get(lang, lang)
        if self.settings.get("transcription.model") == "auto":
            pick = m.name if m else ("by language" if self.manager.installed() else "no model installed")
            label = f"Automatic ({pick})"
        else:
            mm = self.manager.find(self.settings.get("transcription.model"))
            label = mm.name if mm else self.settings.get("transcription.model")
        self.go_btn.setText(f"Transcribe – {label} · {lname}")
        self.go_btn.setToolTip("Start (F5). The model and language that will be used are shown on the button.")

    # ================================================================== files
    def open_media(self):
        start = os.path.dirname(self.info["path"]) if self.info else ""
        files, _ = QFileDialog.getOpenFileNames(self, "Open Media", start, MEDIA_FILTER)
        if files:
            self.open_paths(files)

    def open_paths(self, files):
        files = [f for f in files if os.path.isfile(f)]
        if not files:
            return
        from .. import modellist
        lists = [f for f in files if modellist.is_list_file(f)]
        if lists:  # a model list file someone sent: offer to use it
            if QMessageBox.question(self, "Model list", f"{os.path.basename(lists[0])} is a model list. Use it for the "
                                    "speech and AI summary models in Options?") == QMessageBox.Yes:
                from .options import import_model_list
                if import_model_list(self, self.manager, lists[0]):
                    self.refresh_models()
            files = [f for f in files if f not in lists]
            if not files:
                return
        sessions = [f for f in files if f.lower().endswith(SESSION_EXT)]
        if sessions:
            self.open_session(sessions[0])
            return
        if len(files) == 1 and not self.queue and not self.job:
            self.open_path(files[0])
        else:
            self.enqueue(files)

    def open_path(self, path, keep_text=False):
        if self.spjob:
            self.status_msg("Speakers are being identified. Wait for it, or stop it (Esc), then open the file.")
            return False
        if self.job:
            self.status_msg("Wait for the job to finish, or add the file to the queue.")
            self.enqueue([path])
            return False
        if not keep_text and not self.confirm_unsaved():
            return False
        if not self.confirm_stop_summary():
            return False
        try:
            info = media.probe(path)
        except Exception as ex:
            QMessageBox.warning(self, "Open Media", f"{os.path.basename(path)} cannot be opened:\n{ex}")
            return False
        if not info["audio"]:
            QMessageBox.warning(self, "Open Media", f"{os.path.basename(path)} has no audio track.")
            return False
        self.info = info
        self.media_sha = None
        self.track_combo.blockSignals(True)
        self.track_combo.clear()
        for i, a in enumerate(info["audio"]):
            self.track_combo.addItem(f"Track {i + 1}: {a['codec']} {a['channels']}" + (f" ({a['lang']})" if a["lang"] else ""))
        self.track_combo.setVisible(len(info["audio"]) > 1)
        self.track_combo.blockSignals(False)
        self.track = 0
        self.info_label.setText(f"<b>{html.escape(os.path.basename(path))}</b> · {html.escape(media.info_line(info))}")
        self.info_label.setToolTip(path)
        self.player.load(path, 0, info["duration"])
        if not keep_text:
            self.clear_results()
            self.session_path = None
        self.settings.add_recent(path)
        self._save_settings()
        self.update_title()
        self.update_actions()
        self._update_pos()
        return True

    def _track_changed(self, i):
        self.track = max(0, i)
        if self.info:
            self.player.load(self.info["path"], self.track, self.info["duration"])

    def clear_results(self):
        self.editor.set_blocks([])
        self.shown_blocks = []
        self.resume = None
        self.autosave_paths = {}
        self.job_meta = {}
        self.raw.clear()
        self.segments = []
        self.raw_lines = []
        self.cleanup_log = []
        self.stats = {}
        self.stats_label.setText(" ")
        self.stats_label.setToolTip("")
        self.editor.document().setModified(False)
        self.summary = None
        self.summary_modified = False
        self.coverage = None
        self.levels = {}
        self.summary_view.clear()
        self.speakers, self.speaker_run = {}, {}
        self.editor.speaker_names, self.editor.speaker_order = {}, []
        self.refresh_speaker_panel()
        if self.settings.get("summary.enabled") and self.settings.get("summary.auto"):
            self.summary_view.set_state("empty", "The summary is written when the transcript is complete.")

    def close_file(self):
        if self.job or self.spjob:
            self.status_msg("Stop the job first.")
            return
        if not self.confirm_unsaved() or not self.confirm_stop_summary():
            return
        self.player.stop()
        self.info = None
        self.player.load(None)
        self.clear_results()
        self.session_path = None
        self.info_label.setText("No file open. Drop a recording here.")
        self.track_combo.setVisible(False)
        self.update_title()
        self.update_actions()
        self._update_pos()

    def confirm_unsaved(self):
        if not (self.editor.document().isModified() or self.summary_modified) or \
                not self.settings.get("general.ask_unsaved"):
            return True
        what = "transcript" if self.editor.document().isModified() else "AI summary"
        r = QMessageBox.question(self, APP_NAME, f"The {what} has unsaved edits. Save them?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            return self.save_session()
        return True

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.open_paths(files)

    def open_output_folder(self):
        system.open_folder(self.output_dir() or self.settings.output_folder())

    def file_properties(self):
        if self.info:
            ReportDialog(self, "File Properties", file_properties_text(self.info)).exec()

    # ================================================================== queue
    def add_to_queue(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add Files to Queue", "", MEDIA_FILTER)
        if files:
            self.enqueue(files)

    def enqueue(self, files):
        if not self.queue and self.info and not self.job and not self.segments:
            self.queue.append({"path": self.info["path"], "info": self.info, "status": "Waiting", "error": ""})
        for f in files:
            if any(os.path.normcase(q["path"]) == os.path.normcase(f) and q["status"] == "Waiting" for q in self.queue):
                continue
            try:
                info = media.probe(f)
            except Exception as ex:
                self.queue.append({"path": f, "info": None, "status": "Failed", "error": str(ex)})
                continue
            self.queue.append({"path": f, "info": info, "status": "Waiting", "error": ""})
        if not self.info and self.queue and self.queue[0]["info"]:
            self.open_path(self.queue[0]["path"], keep_text=True)
        self.refresh_queue()

    def refresh_queue(self):
        self.queue_box.setVisible(len(self.queue) >= 2)
        self.queue_table.setRowCount(len(self.queue))
        for r, q in enumerate(self.queue):
            dur = media.fmt_clock(q["info"]["duration"]) if q["info"] else "-"
            vals = [str(r + 1), os.path.basename(q["path"]), dur, q["status"]]
            for c, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if c == 3 and q["error"]:
                    it.setToolTip(q["error"])
                if c == 1:
                    it.setToolTip(q["path"])
                self.queue_table.setItem(r, c, it)
        self.queue_table.resizeColumnToContents(0)

    def queue_remove(self):
        rows = sorted({i.row() for i in self.queue_table.selectedIndexes()}, reverse=True)
        for r in rows:
            if self.queue[r]["status"].startswith("Transcribing"):
                continue
            del self.queue[r]
        self.refresh_queue()

    def queue_move(self, d):
        r = self.queue_table.currentRow()
        t = r + d
        if r < 0 or t < 0 or t >= len(self.queue):
            return
        self.queue[r], self.queue[t] = self.queue[t], self.queue[r]
        self.refresh_queue()
        self.queue_table.selectRow(t)

    def _queue_open(self, row, _col):
        q = self.queue[row]
        if self.job or not q["info"]:
            return
        self.open_path(q["path"])

    # ================================================================== transcription
    def transcribe_or_stop(self):
        self.stop() if self.job else self.transcribe()

    def transcribe(self):
        if self.spjob:
            self.status_msg("Speakers are being identified. Wait for it, or stop it (Esc).")
            return
        if self.job or not self.confirm_stop_summary():
            return
        waiting = [q for q in self.queue if q["status"] == "Waiting"]
        if waiting:
            self.stop_all = False
            self.queue_totals = {"files": len(waiting), "done": 0, "failed": 0, "audio_s": 0.0, "wall_s": 0.0}
            self._next_in_queue()
            return
        if not self.info:
            self.open_media()
            return
        rp = self.resume_point()
        if rp is not None:
            self._start(self.info, resume_at=rp)
            return
        self._start(self.info)

    def resume_point(self):
        """Where a stopped, failed or crashed job can carry on: the end of its last piece of text."""
        if self.job or not self.info or not self.segments:
            return None
        jm = self.job_meta or {}
        if not (self.stats.get("cancelled") or jm.get("partial")):
            return None
        t = max(float(sg.get("end", 0)) for sg in self.segments)
        dur = self.info.get("duration") or 0
        if t < 1 or (dur and t >= dur - 1):
            return None
        return t

    def start_again(self):
        if self.job or not self.info or not self.confirm_stop_summary():
            return
        if self.editor.toPlainText().strip() and QMessageBox.question(
                self, "Start again", "Transcribe the whole file again from the beginning?\n\nThe text on screen is "
                "replaced; files already saved are kept.") != QMessageBox.Yes:
            return
        self.stats = {}
        self.job_meta = {}
        self._start(self.info)

    def _next_in_queue(self):
        for q in self.queue:
            if q["status"] == "Waiting":
                if not self.open_path(q["path"], keep_text=True):
                    q["status"], q["error"] = "Failed", "cannot be opened"
                    continue
                self.clear_results()
                self.session_path = None
                q["status"] = "Transcribing"
                self.refresh_queue()
                if not self._start(self.info, q):
                    q["status"] = "Waiting"
                    self.refresh_queue()
                return
        if self.queue_totals:
            self.stats_label.setText(stats.queue_line(self.queue_totals))
            self.stats_label.setToolTip("")
            self.queue_totals = None

    def _start(self, info, qitem=None, resume_at=None):
        if resume_at is not None:
            return self._start_resume(info, resume_at)
        m, lang, lid, err = self.plan()
        if err:
            kind, detail = err
            if kind == "not_installed":
                if QMessageBox.question(self, "Transcribe", "The chosen model is not installed. Open Options > "
                                        "Transcription on that model's row?") == QMessageBox.Yes:
                    self.options(1, focus_model=detail)
            elif kind == "none":
                self.first_run()
            else:
                QMessageBox.warning(self, "Transcribe", detail)
            return False
        cands = {}
        for code, _ in LANGS[1:]:
            cands[code] = [self.model_dict(x) for x in self.manager.candidates(code)]
        self.raw_lines, self.cleanup_log, self.segments, self.shown_blocks = [], [], [], []
        self.session_path, self.autosave_paths, self.resume = None, {}, None
        self.levels, self.coverage = {}, None
        # a new transcript starts with no speakers (2.4.1: the old names and the Speakers panel stayed after
        # Start Again, and would have named the new channel speakers)
        self.speakers, self.speaker_run = {}, {}
        self.editor.speaker_names, self.editor.speaker_order = {}, []
        self.refresh_speaker_panel()
        hot, words, scope = self._hotwords()
        job = {"path": info["path"], "track": self.track, "duration": info["duration"], "language": lang,
               "channels_n": self._channel_count(info),
               "model": self.model_dict(m) if (m and self.settings.get("transcription.model") != "auto") or
               (m and lang != "auto") else None,
               "lid": self.model_dict(lid) if lid and lang == "auto" else None,
               "candidates": cands, "settings": dict(self.settings.values), "hotwords": hot,
               "hotwords_scope": scope,
               "background": bool(self.settings.get("general.background_priority")),
               "keep_loaded": bool(self.settings.get("advanced.keep_loaded"))}
        if len(words) > HOTWORD_LIMIT:
            self.raw_lines.append(f"Hotwords cut to about {HOTWORD_LIMIT} words; not used: "
                                  + " ".join(words[HOTWORD_LIMIT:]))
        self.editor.set_blocks([])
        return self._launch(info, job, qitem, lang, lang)

    def _hotwords(self):
        sets = self.settings.get("vocabulary.sets") or {}
        vs = sets.get(self.settings.get("vocabulary.active")) or {}
        words = " ".join(vs.get("hotwords", [])).split()
        hot = []
        n = 0
        for h in vs.get("hotwords", []):  # cut to the prompt limit, most important first
            n += len(h.split())
            if n > HOTWORD_LIMIT:
                break
            hot.append(h)
        return hot, words, vs.get("scope", "all")

    def _start_resume(self, info, resume_at):
        """Carry on a stopped, failed or crashed job: same model and language, from the end of the text so far."""
        jm = self.job_meta or {}
        model = dict(jm.get("model") or {})
        lang = jm.get("language") or self.settings.get("transcription.language")
        usable = model.get("kind") and model.get("folder") and os.path.isdir(model["folder"])
        if not usable:
            m, plang, lid, err = self.plan()
            code = lang if lang in dict(LANGS) and lang != "auto" else (plang if plang != "auto" else "en")
            cands = self.manager.candidates(code)
            alt = m or (cands[0] if cands else None)
            if err or alt is None:
                QMessageBox.warning(self, "Resume", "The model used so far is not available and no other installed "
                                    "model fits. Install one in Options > Transcription, or start again.")
                return False
            if QMessageBox.question(self, "Resume", f"The model used so far ({model.get('name', 'unknown')}) is not "
                                    f"available. Carry on with {alt.name}?") != QMessageBox.Yes:
                return False
            model = self.model_dict(alt)
            lang = code if lang == "auto" else lang
        if lang == "auto":
            lang = "en"
        hot, _, scope = self._hotwords()
        job = {"path": info["path"], "track": self.track, "duration": info["duration"], "language": lang,
               "channels_n": self._channel_count(info),
               # the channels of the first run (a transcript from before 2.3.2: as it was, no split)
               "channels": jm.get("channels") or {"mode": "normal", "notes": [], "warn": ""},
               "model": model, "lid": None, "candidates": {}, "settings": dict(self.settings.values),
               "hotwords": hot, "hotwords_scope": scope, "start_at": resume_at,
               "background": bool(self.settings.get("general.background_priority")),
               "keep_loaded": bool(self.settings.get("advanced.keep_loaded"))}
        modified = self.editor.document().isModified()
        self.resume = {"segments": [dict(x) for x in self.segments], "shown": [dict(b) for b in self.shown_blocks],
                       "edited": self.editor.blocks() if modified else None, "stats": dict(self.stats),
                       "cleanup": list(self.cleanup_log), "at": resume_at}
        chosen = "auto" if self.stats.get("language_detected") else lang
        log.info("resuming %s at %.1f s with %s", os.path.basename(info["path"]), resume_at, model.get("name"))
        return self._launch(info, job, None, lang, chosen)

    def _channel_count(self, info):
        try:
            return chmod.channel_count(info["audio"][self.track]["channels"])
        except (KeyError, IndexError, TypeError):
            return 0

    def _launch(self, info, job, qitem, lang, chosen_lang):
        self.job = {"info": info, "qitem": qitem, "language": lang, "model": job.get("model"), "done_s":
                    float(job.get("start_at") or 0), "chosen_lang": chosen_lang, "stage": "Starting", "live": {},
                    "phase": "transcribe", "channels": job.get("channels")}
        self.job_segments = []
        self.job_t0 = time.perf_counter()
        self.editor.setReadOnly(True)
        self.raw.setPlainText("\n".join(self.raw_lines))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        if self.settings.get("general.keep_awake"):
            system.keep_awake(True)
        self.worker.submit(job)
        if self.settings.get("summary.enabled") and not self.summary:
            self.summary_view.set_state("waiting")
        log.info("job started: %s (%.0f s), language %s", os.path.basename(info["path"]), info["duration"], lang)
        self._journal()
        self.update_go_label()
        self.update_actions()
        self.stage("Starting")
        return True

    def stop(self):
        if self.spjob:
            self.stop_speakers()
            return
        if not self.job:
            return
        self.stop_all = True
        self.worker.cancel()
        self.stage("Stopping the gap check…" if self.job.get("phase") == "gaps" else "Stopping…")

    # ---------------------------------------------------------------- worker events
    def _tick(self):
        if self.sjob:
            for ev in self.sworker.poll():
                self._summary_event(ev)
                if not self.sjob:
                    break
            if self.sjob:
                self.summary_view.flush(running=True)
                if not self.sworker.alive():
                    self._summary_failed("The summary process ended unexpectedly (often: not enough memory for the "
                                         "model). Choose a smaller model or context size in Options > AI Summary.")
        if self.spjob:
            for ev in self.worker.poll():
                self._speaker_event(ev)
                if not self.spjob:
                    break
            if self.spjob and not self.worker.alive():
                self._speakers_failed("The speaker identification process ended unexpectedly (often: not enough "
                                      "memory). The transcript is unchanged.")
        if self.job:
            for ev in self.worker.poll():
                self._event(ev)
            if self.job and not self.worker.alive():
                if self.job.get("phase") == "gaps":
                    self._gaps_done(None, "the recognition process ended unexpectedly")
                else:
                    self._failed("The recognition process ended unexpectedly. The text done so far is kept; see the "
                                 "log.")
            if self.job:
                self._live_stats()
        self._update_pos()

    def _event(self, ev):
        kind = ev[0]
        j = self.job
        if j.get("phase") == "gaps":
            return self._gap_event(ev)
        if kind == "stage":
            j["stage"] = ev[1]
            self.stage(ev[1])
        elif kind == "progress":
            j["done_s"], total = ev[1], ev[2] or 1
            if len(ev) > 3:
                j["live"] = ev[3]
            frac = min(1.0, j["done_s"] / total)
            self.progress.setValue(int(frac * 1000))
            el = time.perf_counter() - self.job_t0
            left = ""
            if frac > 0.03 and j["stage"] == "Transcribing":
                rest = el / frac * (1 - frac)
                left = f" · about {max(1, round(rest / 60))} min left" if rest >= 60 else f" · about {int(rest)} s left"
            self.stage_label.setText(f"Transcribing {media.fmt_clock(j['done_s'])} / {media.fmt_clock(total)} "
                                     f"({frac:.0%}){left}")
            if j["qitem"]:
                j["qitem"]["status"] = f"Transcribing {frac:.0%}"
                self._queue_status(j["qitem"])
            self.update_title()
        elif kind == "model":
            j["model"] = ev[1]["model"]
            j["language"] = ev[1]["language"]
            self._journal()
        elif kind == "channels":  # 2.3.2: which channels the worker decodes (each a speaker, duplicates)
            plan = ev[1] or {}
            j["channels"] = plan
            for line in plan.get("notes") or []:
                self.raw_lines.append(line)
                self.raw.appendPlainText(line)
            if plan.get("warn"):
                j["channels_warn"] = plan["warn"]
            if plan.get("mode") == "split":
                self._channel_speakers(plan)
        elif kind == "levels":  # 2.3.2: loudness of a block, for the transcript check
            key, t0, data = ev[1], ev[2], ev[3]
            self.levels[key] = tc.place(self.levels.get(key), t0, tc.unpack(data))
        elif kind == "segment":
            seg = ev[1]
            self.job_segments.append(seg)
            self.raw_lines.append(seg.get("raw", ""))
            self.raw.appendPlainText(seg.get("raw", ""))
            live = dict(seg)
            script = postproc.script_for(seg.get("lang") or j["language"], self.settings)
            if script:
                live["text"] = postproc.convert_script(seg["text"], script)
            if (seg.get("lang") or j["language"]) == "en":
                variant, _ = postproc.english_spelling(self.settings)
                if variant:
                    live["text"], _ = postproc.respell(
                        live["text"], variant, postproc.vocabulary_terms(self.settings, j["language"]))
            self.editor.append_block(live)   # a channel speaker's line shows its label (2.4.1)
            self.editor.document().setModified(False)  # live text is not an edit
            if len(self.job_segments) % 10 == 0 or time.perf_counter() - self._journal_t > 3:
                self._journal()
        elif kind == "raw":
            self.raw_lines.append(ev[1])
            self.raw.appendPlainText(ev[1])
        elif kind == "done":
            self._finish(ev[1])
        elif kind == "error":
            self._failed(ev[1])

    def _journal(self):
        """The text so far, saved while the job runs, so a crash can be resumed."""
        j = self.job
        self._journal_t = time.perf_counter()
        prev = self.resume["segments"] if self.resume else []
        system.journal_write(self.settings, {
            "path": j["info"]["path"], "track": self.track, "duration": j["info"]["duration"],
            "language": j["language"], "model": j["model"], "segments": prev + self.job_segments,
            "language_detected": j["chosen_lang"] == "auto", "channels": j.get("channels"),
            "speakers": self._speakers_for_session(),   # names of channel speakers (2.4.1), never voiceprints
            "levels": {k: tc.to_text(v) for k, v in self.levels.items() if v is not None},
            "started": datetime.datetime.now().isoformat(timespec="seconds")})

    def _live_stats(self):
        j = self.job
        st = {"wall_s": time.perf_counter() - self.job_t0, "audio_s": j["done_s"],
              "recog_s": time.perf_counter() - self.job_t0, "model_name": (j["model"] or {}).get("name", "")}
        st.update(j.get("live") or {})
        self.stats_label.setText(stats.line(st))

    def stage(self, text):
        self.stage_label.setText(text)

    def _queue_status(self, q):
        try:
            r = self.queue.index(q)
        except ValueError:
            return
        it = self.queue_table.item(r, 3)
        if it:
            it.setText(q["status"])
            it.setToolTip(q.get("error", ""))

    def _end_job_ui(self):
        self.editor.setReadOnly(False)
        self.progress.setVisible(False)
        system.keep_awake(False)
        self.job = None
        self.update_title()
        self.update_go_label()
        self.update_actions()

    def _finish(self, wst):
        j = self.job
        t_clean = time.perf_counter()
        info = j["info"]
        model = wst.get("model") or j["model"] or {}
        lang = wst.get("language") or j["language"]
        segs, dropped = postproc.filter_segments(self.job_segments, self.settings)
        spelled = Counter()
        segs, reps = postproc.clean_segments(segs, self.settings, lang, spelled)
        rs = self.resume
        if rs and rs["segments"] and segs and \
                rs["segments"][-1].get("spk") == segs[0].get("spk"):  # same speaker on both sides
            t = postproc.trim_overlap(rs["segments"][-1]["text"], segs[0]["text"])
            if t != segs[0]["text"]:
                cut = segs[0]["text"][:len(segs[0]["text"]) - len(t)].strip()
                self._overlap_note = f"Resume: '{cut}' was heard twice where the text joins; removed once"
                segs[0] = dict(segs[0], text=t)
            segs = [x for x in segs if x["text"].strip()]
        self.segments = (rs["segments"] if rs else []) + segs
        self.cleanup_log = (rs["cleanup"] + [f"--- Resumed at {media.fmt_clock(rs['at'])} ---"]) if rs else []
        if getattr(self, "_overlap_note", None):
            self.cleanup_log.append(self._overlap_note)
            self._overlap_note = None
        self.cleanup_log += [f"Filtered [{media.fmt_clock(s['start'])}] \"{s['text']}\" - {why}" for s, why in dropped]
        self.cleanup_log += [f"Replaced '{h}' → '{c}' ×{n}" for h, c, n in reps]
        if lang == "en" or spelled:
            what = postproc.spelling_description(self.settings)
            self.cleanup_log.append(f"English spelling: {what}" + (
                f" - changed {sum(spelled.values())} word{'s' if sum(spelled.values()) != 1 else ''}: "
                f"{spelling.summary_line(spelled)}" if spelled else ""))
        script = postproc.script_for(lang, self.settings)
        if script or any(postproc.has_cjk(s["text"]) for s in segs[:50]):
            names = {"hk": "Traditional (Hong Kong)", "tw": "Traditional (Taiwan)", "cn": "Simplified"}
            sc = script or (self.settings.get("transcription.script_yue") if lang == "yue" else
                            self.settings.get("transcription.script_zh"))
            self.cleanup_log.append(f"Chinese script: {names.get(sc, sc)}")
        if self.settings.get("output.remove_fillers"):
            self.cleanup_log.append("Filler words removed: " + ", ".join(self.settings.get("output.filler_list")))
        cancelled = wst.get("cancelled")
        audio_s = wst.get("stopped_at", info["duration"]) if cancelled else info["duration"]
        prev = rs["stats"] if rs else {}
        base_wall = float(prev.get("wall_s") or 0)
        self.stats = dict(wst)
        self.stats.pop("channels", None)
        self.stats.update({"wall_s": base_wall + time.perf_counter() - self.job_t0, "audio_s": audio_s,
                           "duration": info["duration"], "model_name": model.get("name", ""),
                           "language_detected": j["chosen_lang"] == "auto", "clean_s": time.perf_counter() - t_clean})
        if rs:  # totals over every run of this file
            for k in ("read_s", "lid_s", "load_s", "recog_s", "speech_s", "speech_tokens", "text_tokens",
                      "out_tokens", "clean_s", "gap_stretches", "gap_checked_s", "gap_silent_s", "gap_kept",
                      "gap_dropped", "gap_found_s"):
                self.stats[k] = (prev.get(k) or 0) + (self.stats.get(k) or 0)
            for k in ("language_prob", "gain_db"):
                if not self.stats.get(k) and prev.get(k):
                    self.stats[k] = prev[k]
            self.stats["resumed"] = int(prev.get("resumed") or 0) + 1
        plan = wst.get("channels") or j.get("channels") or {"mode": "normal"}
        if plan.get("mode") == "split":
            names = self.speaker_names()
            self.stats["channels_note"] = "Each channel a speaker: " + ", ".join(
                f"{names.get((plan.get('ids') or {}).get(k), v)} = channel {int(k) + 1}"
                for k, v in sorted((plan.get("labels") or {}).items()))
        old_ids = {g["id"] for g in (self.coverage or {}).get("gaps") or []}
        self._transcript_check(audio_s, plan)
        low_note = self._speech_check(audio_s, cancelled)
        self._show_merged(segs, new_gap_ids={g["id"] for g in (self.coverage or {}).get("gaps") or []} - old_ids)
        if cancelled:
            self.status_msg(f"Stopped at {media.fmt_clock(audio_s)}. The text done so far is kept.")
        self.job_meta = {"model": model, "language": lang, "partial": bool(cancelled), "channels": plan}
        j["fin"] = {"info": info, "q": j["qitem"], "cancelled": cancelled, "audio_s": audio_s, "low_note": low_note,
                    "n": len(segs), "prev": prev, "base_wall": base_wall}
        if self._start_gap_check():
            return  # another model listens to the gaps first; _complete() follows
        self._complete()

    def _complete(self):
        """The end of a job: save, statistics, Raw output, then the AI summary or the next file in the queue."""
        j = self.job
        fin = j["fin"]
        info, q, cancelled, audio_s, low_note = fin["info"], fin["q"], fin["cancelled"], fin["audio_s"], fin["low_note"]
        prev, base_wall = fin["prev"], fin["base_wall"]
        # save
        t_save = time.perf_counter()
        saved = self.autosave()
        self.stats["save_s"] = time.perf_counter() - t_save + float(prev.get("save_s") or 0)
        self.stats["wall_s"] = base_wall + time.perf_counter() - self.job_t0
        self.resume = None
        self.update_stats_bar()
        self.update_raw()
        if saved and self.session_path:  # session again with final statistics
            self._write_session(self.session_path)
        system.journal_clear(self.settings)
        log.info("job done: %s, %d segments, %s", os.path.basename(info["path"]), fin["n"], stats.line(self.stats))
        self._end_job_ui()
        gaps = self._open_gaps()
        gap_part = f" \u00b7 {gaps} gap{'s' if gaps != 1 else ''}" if gaps else ""
        if q:
            q["status"] = f"Stopped at {media.fmt_clock(audio_s)}" if cancelled else \
                "Done" + gap_part + (" \u00b7 little speech found" if low_note else "")
            q["error"] = low_note or ""
            self._queue_status(q)
            if self.queue_totals:
                self.queue_totals["done"] += 1
                self.queue_totals["audio_s"] += audio_s
                self.queue_totals["wall_s"] += self.stats["wall_s"]
        self.notify(f"{os.path.basename(info['path'])}: " + ("stopped" if cancelled else "transcript ready")
                    + (f" ({gaps} gap{'s' if gaps != 1 else ''} to listen to)" if gaps and not cancelled else ""))
        self.stage(("Stopped at " + media.fmt_clock(audio_s)) if cancelled else
                   ("Done" + (f" \u00b7 {gaps} gap{'s' if gaps != 1 else ''} marked Not transcribed (F8 goes to "
                              "them)" if gaps else "") + (f" · saved to {self.output_dir()}" if saved else "")))
        if j.get("channels_warn") and not cancelled:
            self.status_msg(j["channels_warn"])
        if low_note:
            self.status_msg("Little of the recording was recognised as speech; Raw output lists the stretches "
                            "without text.")
            if not q:  # after this handler returns, so an automatic summary is not held up by the box
                QTimer.singleShot(0, lambda: QMessageBox.warning(self, "Transcribe", low_note))
        if cancelled and self.settings.get("summary.enabled"):
            self.summary_view.set_state("empty", "The transcript is not complete, so no summary was written. "
                                                 "Resume it (F5) first.")
        if not cancelled and self.settings.get("speakers.auto") and not (q and self.stop_all) \
                and self.speaker_models()[0]:
            if self.identify_speakers(auto=True, qitem=q, low_note=low_note):
                if q:
                    q["status"] = "Done · identifying speakers"
                    self._queue_status(q)
                return  # the summary and the queue carry on when the speakers are identified
        self._after_transcript(q, low_note, cancelled)

    def _after_transcript(self, q, low_note, cancelled=False):
        """After a transcript (and its speakers, 2.4.0): the automatic summary, then the next file of the queue."""
        if not cancelled and self.settings.get("summary.enabled") and self.settings.get("summary.auto") \
                and not (q and self.stop_all):
            if self.start_summary(auto=True, qitem=q):
                if q:
                    gaps = self._open_gaps()
                    gap_part = f" \u00b7 {gaps} gap{'s' if gaps != 1 else ''}" if gaps else ""
                    q["status"] = "Done" + gap_part + (" · little speech found" if low_note else "") + \
                        " · writing summary"
                    self._queue_status(q)
                return  # the queue carries on when the summary is written
        if q and not self.stop_all:
            QTimer.singleShot(200, self._next_in_queue)
        elif q and self.queue_totals:
            self.stats_label.setText(stats.queue_line(self.queue_totals))

    # ---------------------------------------------------------------- transcript check (2.3.2)
    def _transcript_check(self, audio_s, plan):
        """Compare the loudness of the recording with the times of the text; record the gaps (transcript_check)."""
        for k in ("cov_pct", "cov_gaps", "cov_missing_s", "cov_speech_s"):
            self.stats.pop(k, None)
        if not self.settings.get("advanced.coverage_check"):
            self.coverage = None
            self.cleanup_log.append("Transcript check: off (Options > Advanced > Transcript check)")
            return
        if not self.levels:
            if self.coverage is None:
                self.cleanup_log.append("Transcript check: no loudness levels for this recording, so it was not "
                                        "checked")
            return
        limit = int(math.ceil(float(audio_s) / tc.FRAME_S))
        dur = (self.info or {}).get("duration") or 0
        levels = {k: tc.trim_to(v, dur)[:limit] for k, v in self.levels.items() if v is not None}
        ids = plan.get("ids") or {}
        names = self.speaker_names()
        labels = {k: names.get(ids.get(k), v) for k, v in (plan.get("labels") or {}).items()}
        self.coverage = tc.check(levels, self.segments, labels, float(self.settings.get("advanced.coverage_min_s")),
                                 previous=self.coverage, ids=ids)
        if self.coverage["checked"]:
            self.stats.update(cov_pct=self.coverage["accounted"], cov_gaps=self._open_gaps(),
                              cov_missing_s=self.coverage["missing_s"], cov_speech_s=self.coverage["speech_s"])
        self.cleanup_log += tc.raw_lines(self.coverage, media.fmt_clock)

    def _open_gaps(self):
        return len([g for g in (self.coverage or {}).get("gaps") or [] if g.get("state") not in ("used", "typed",
                                                                                                  "removed")])

    def _gap_record(self, gid):
        for g in (self.coverage or {}).get("gaps") or []:
            if int(g["id"]) == int(gid):
                return g
        return None

    def _retry_model(self, used, lang):
        """The model that listens to the gaps: the next installed model in the Automatic order for the language,
        else the same model a second time. -> (ModelInfo, second_try) or (None, False)."""
        code = lang if lang in dict(LANGS) and lang != "auto" else "en"
        cands = self.manager.candidates(code)
        for m in cands:
            if m.key != used.get("key"):
                return m, False
        m = self.manager.find(used.get("key")) if used.get("key") else None
        if m is not None and m.installed:
            return m, True
        return (cands[0], True) if cands else (None, False)

    def _start_gap_check(self):
        """Options > Advanced > Transcript check > Try another model on gaps. True if it started."""
        j = self.job
        if j["fin"]["cancelled"] or not self.coverage or not self.settings.get("advanced.coverage_retry"):
            return False
        todo = tc.open_for_retry(self.coverage)
        if not todo or not self.info:
            return False
        used = (self.job_meta or {}).get("model") or {}
        lang = (self.job_meta or {}).get("language") or "en"
        m, second = self._retry_model(used, lang)
        if m is None:
            return False
        model = self.model_dict(m)
        label = m.name + (" (second try)" if second else "")
        dur = self.info.get("duration") or 0
        gaps = []
        for g in todo:
            a, b = tc.retry_window(g, dur)
            gaps.append({"id": g["id"], "ch": g.get("ch"), "a": a, "b": b})
        hot, _, scope = self._hotwords()
        job = {"type": "gaps", "path": self.info["path"], "track": self.track, "duration": dur, "language": lang,
               "model": model, "settings": dict(self.settings.values), "hotwords": hot, "hotwords_scope": scope,
               "gaps": gaps, "channels": (self.job_meta or {}).get("channels"),
               "unload_first": (not second) and ram_gb()[0] < 12,
               "background": bool(self.settings.get("general.background_priority")),
               "keep_loaded": bool(self.settings.get("advanced.keep_loaded"))}
        j.update(phase="gaps", gap_model=model, gap_label=label, gap_total=len(gaps), gap_found=0, gap_none=0,
                 gap_t0=time.perf_counter())
        log.info("checking %d gap(s) with %s", len(gaps), model.get("name"))
        self.worker.submit(job)
        self.progress.setValue(0)
        self.stage(f"Checking {len(gaps)} gap{'s' if len(gaps) != 1 else ''} with {label}")
        q = j["fin"]["q"]
        if q:
            q["status"] = "Checking gaps"
            self._queue_status(q)
        return True

    def _gap_event(self, ev):
        kind = ev[0]
        j = self.job
        if kind == "stage":
            self.stage(ev[1])
        elif kind == "progress":
            self.progress.setValue(int(min(1.0, ev[1] / max(1, ev[2])) * 1000))
        elif kind == "suggest":
            self._gap_suggestion(ev[1], ev[2])
        elif kind == "raw":
            self.raw_lines.append(ev[1])
        elif kind == "done":
            self._gaps_done(ev[1])
        elif kind == "error":
            self._gaps_done(None, ev[1])
        _ = j

    def _neighbour_text(self, rec):
        """The text just before and just after a gap (same speaker when each channel is a speaker)."""
        before = after = ""
        for sg in self.segments:
            if sg.get("ch") != rec.get("ch"):
                continue
            if sg["end"] <= rec["start"] + 0.5:
                before = sg["text"]
            elif sg["start"] >= rec["end"] - 0.5 and not after:
                after = sg["text"]
        return before, after

    def _gap_suggestion(self, gid, payload):
        """What the other model heard in one gap: offered on the gap line (never put in the text on its own)."""
        j = self.job
        rec = self._gap_record(gid)
        if rec is None:
            return
        label = j["gap_label"]
        name = j["gap_model"].get("name", "")
        clock = media.fmt_clock(rec["start"])
        for n in payload.get("notes") or []:
            self.cleanup_log.append(f"Gap [{clock}] {label}: not offered \"{n.get('text', '')}\" - {n.get('why', '')}")
        segs = list(payload.get("segments") or [])
        lang = (self.job_meta or {}).get("language")
        if segs:
            segs, dropped = postproc.filter_segments(segs, self.settings)
            for sg, why in dropped:
                self.cleanup_log.append(f"Gap [{clock}] {label}: not offered \"{sg['text']}\" - {why}")
            segs, _ = postproc.clean_segments(segs, self.settings, lang)
        text = ""
        for sg in segs:
            text = postproc.join_text(text, sg["text"].strip())
        before, after = self._neighbour_text(rec)
        text = tc.trim_tail_overlap(postproc.trim_overlap(before, text), after).strip()
        if text and tc.covers_gap(segs, rec):
            rec["retry"] = {"model": name, "label": label, "text": text,
                            "start": round(float(segs[0]["start"]), 2), "end": round(float(segs[-1]["end"]), 2)}
            j["gap_found"] += 1
            self.cleanup_log.append(f"Gap [{clock}] {label} heard: \"{text}\"")
        else:
            rec["retry"] = {"model": name, "label": label, "none": True}
            j["gap_none"] += 1
            self.cleanup_log.append(f"Gap [{clock}] {label} heard no words it is sure of")
        was = self.editor.document().isModified()
        if self.editor.update_gap(rec):
            self.editor.document().clearUndoRedoStacks()  # the program's own change while the job runs
        self.editor.document().setModified(was)

    def _gaps_done(self, st, error=None):
        j = self.job
        if not j or j.get("phase") != "gaps":
            return
        j["phase"] = "done"
        label = j.get("gap_label", "")
        if error:
            self.cleanup_log.append(f"Gap check with {label} stopped: {error}")
            log.warning("gap check failed: %s", error)
        else:
            n, total = int(st.get("checked") or 0), int(st.get("total") or j.get("gap_total") or 0)
            self.cleanup_log.append(f"Gaps checked with {label}: {n} of {total}; words offered for {j['gap_found']}, "
                                    f"none for {j['gap_none']}" + (" (stopped)" if st.get("cancelled") else ""))
            self.stats["recheck_s"] = float(st.get("recheck_s") or 0) + float(st.get("load_s") or 0)
        self.stats["recheck_model"] = label
        self._complete()

    def _gap_action(self, kind, gid):
        """The 'Use this text' and 'Dismiss' links on a gap line."""
        if kind == "use":
            self.use_gap_text(gid)
        else:
            self.dismiss_gap_text(gid)

    def _gap_for_action(self, gid):
        if self.job:
            self.status_msg("Wait for the job to finish.")
            return None
        if gid is None:
            g = self.editor.gap_at_cursor()
            if not g:
                self.status_msg("Put the cursor on a Not transcribed line first (F7 / F8 go to them).")
                return None
            gid = g["id"]
        rec = self._gap_record(gid)
        if rec is None or not (rec.get("retry") or {}).get("text"):
            self.status_msg("No other model's text on this line. Listen to the gap and type what you hear in place "
                            "of the line.")
            return None
        return rec

    def use_gap_text(self, gid=None):
        """Edit > Use Suggested Text: the text another model heard replaces the gap line (Ctrl+Z undoes it)."""
        rec = self._gap_for_action(gid)
        if rec is None:
            return
        retry = rec["retry"]
        if self.editor.use_gap(rec["id"], retry["text"], retry.get("model", "")):
            rec["state"], rec["used_text"] = "used", retry["text"]
            self.editor.document().setModified(True)
            self.cleanup_log.append(f"Gap [{media.fmt_clock(rec['start'])}]: used the text {retry.get('label')} heard")
            self.update_title()
            self.status_msg(f"Used the text {retry.get('label')} heard at {media.fmt_clock(rec['start'])}. "
                            "Ctrl+Z undoes it.")

    def dismiss_gap_text(self, gid=None):
        """Edit > Dismiss Suggestion: keep the gap line without the other model's text."""
        rec = self._gap_for_action(gid)
        if rec is None:
            return
        if self.editor.dismiss_gap(rec["id"]):
            rec["state"] = "dismissed"
            self.editor.document().setModified(True)
            self.update_title()
            self.status_msg(f"Suggestion dismissed at {media.fmt_clock(rec['start'])}; the gap line stays.")

    def _sync_gap_states(self):
        """The state of each gap as the transcript on screen shows it (the user can undo, type or delete)."""
        if not self.coverage:
            return
        seen = {}
        for b in self.editor.blocks():
            if b.get("flag") == "gap" and b.get("gap"):
                seen[int(b["gap"]["id"])] = b["gap"].get("state", "open")
            elif b.get("gap_used") is not None:
                seen[int(b["gap_used"])] = "used"
            elif b.get("gap_typed") is not None:
                seen[int(b["gap_typed"])] = "typed"
        for g in self.coverage.get("gaps") or []:
            st = seen.get(int(g["id"]))
            if st:
                g["state"] = st
            elif not self.job:
                g["state"] = "removed" if g.get("state") != "used" else "used"

    def _check_public(self):
        """The transcript check for the JSON export."""
        cov = self.coverage
        if not cov or not cov.get("checked"):
            return {"checked": False}
        gaps = []
        for g in cov["gaps"]:
            row = {"start": g["start"], "end": g["end"], "seconds": g["seconds"], "speech_level_share": g["ratio"],
                   "state": g.get("state", "open")}
            name = self.speaker_names().get(g.get("spk")) or g.get("speaker")
            if name:
                row["speaker"] = name
            r = g.get("retry") or {}
            if r.get("text"):
                row["other_model"], row["other_model_heard"] = r.get("label"), r["text"]
            elif r.get("none"):
                row["other_model"], row["other_model_heard"] = r.get("label"), None
            gaps.append(row)
        return {"checked": True, "speech_energy_accounted_for": round(cov["accounted"], 4),
                "speech_level_s": cov["speech_s"], "without_text_s": cov["missing_s"],
                "checked_from": cov.get("from"), "checked_to": cov.get("to"), "shortest_gap_s": cov.get("min_gap_s"),
                "note": "Loudness compared with the times of the text: a gap is a place to listen, not proof that "
                        "speech was missed.", "gaps": gaps}

    def _gap_blocks(self, since=None, skip=()):
        """Blocks for the gaps of the transcript check: a "Not transcribed" line, or the text the user took for it."""
        out = []
        for g in (self.coverage or {}).get("gaps") or []:
            if g["id"] in skip or (since is not None and g["start"] < since - 1.0) or g.get("state") == "removed":
                continue
            if g.get("state") == "used" and g.get("used_text"):
                b = {"start": g["start"], "end": g["end"], "text": g["used_text"], "flag": "",
                     "source": (g.get("retry") or {}).get("model", "")}
                if g.get("spk"):  # a channel speaker's gap: the paragraph gets the speaker's label
                    b["spk"] = g["spk"]
                out.append(b)
            elif g.get("state") != "typed":
                out.append({"start": g["start"], "end": g["end"], "text": tc.note_text(g), "flag": "gap",
                            "gap": dict(g)})
        return out

    def _speech_check(self, audio_s, cancelled):
        """Issue #1: list long stretches without text in Raw output, and warn when little of the recording was
        recognised as speech (speech may have been missed). Returns the warning text, or None."""
        st = self.stats
        if st.get("vad_off"):
            self.cleanup_log.append("Voice detection was off: Whisper read the whole recording, silence included")
        if st.get("gap_stretches"):
            n, kept, dropped = int(st["gap_stretches"]), int(st.get("gap_kept", 0)), int(st.get("gap_dropped", 0))
            self.cleanup_log.append(
                f"Checked {n} stretch{'es' if n != 1 else ''} without detected speech "
                f"({media.fmt_clock(st.get('gap_checked_s', 0))}): {media.fmt_clock(st.get('gap_silent_s', 0))} silent; "
                f"text kept from {kept} piece{'s' if kept != 1 else ''} ({media.fmt_clock(st.get('gap_found_s', 0))}), "
                f"not kept from {dropped}")
        for n in (st.get("gap_notes") or [])[:20]:
            self.cleanup_log.append(f"Not kept [{media.fmt_clock(n['start'])}] \"{n['text']}\" - {n['why']}")
        for a, b in audioproc.silent_stretches(self.segments, audio_s)[:10]:
            self.cleanup_log.append(f"No text from {media.fmt_clock(a)} to {media.fmt_clock(b)} "
                                    f"({(b - a) / 60:.0f} min)")
        frac = audioproc.low_speech(self.stats.get("speech_s"), audio_s)
        if frac is None or cancelled:
            return None
        sp = float(self.stats.get("speech_s") or 0)
        note = (f"Only {frac:.0%} of this recording ({media.fmt_clock(sp)} of {media.fmt_clock(audio_s)}) was "
                "recognised as speech, so parts where people talk may be missing from the transcript.\n\n"
                "Raw output lists the stretches without text. If people talk there, go to Options > Advanced > "
                "Voice detection: lower Speech threshold (for example to 0.35) and keep 'Check stretches without "
                "speech' ticked, or with a Whisper model tick 'Voice detection off'. Turn Noise reduction off too, "
                "then use Transcribe > Start Again from the Beginning.")
        self.cleanup_log.append(f"Warning: only {frac:.0%} of the recording was recognised as speech")
        log.warning("little speech found: %.0f%% of %.0f s", frac * 100, audio_s)
        return note

    def _failed(self, message):
        j = self.job
        log.error("job failed: %s", message)
        rs = self.resume
        new, _ = postproc.clean_segments(self.job_segments, self.settings, j.get("language"))
        if self.job_segments or rs:
            self.segments = (rs["segments"] if rs else []) + new
            self._show_merged(new)
        if self.segments:  # Resume can carry on from the end of this text
            self.job_meta = {"model": j.get("model") or {}, "language": j.get("language"), "partial": True,
                             "channels": j.get("channels")}
            self.stats = dict(rs["stats"]) if rs else {}
            self.stats.update({"cancelled": True, "language_detected": j["chosen_lang"] == "auto"})
        self.resume = None
        self.raw.appendPlainText(f"\nERROR: {message}")
        q = j["qitem"]
        self._end_job_ui()
        self.stage("Failed: " + message)
        if q:
            q["status"], q["error"] = "Failed", message
            self._queue_status(q)
            if self.queue_totals:
                self.queue_totals["failed"] += 1
            if not self.stop_all:  # the queue goes on
                QTimer.singleShot(200, self._next_in_queue)
                return
        QMessageBox.warning(self, "Transcribe", f"The transcription stopped:\n\n{message}\n\nThe text done so far is kept.")

    # ---------------------------------------------------------------- results
    def blocks_from_segments(self, segs=None, offset=0):
        segs = self.segments if segs is None else segs
        if self.settings.get("output.times") == "segment":
            blocks = postproc.segment_blocks(segs)
            for i, b in enumerate(blocks):
                b["segs"] = [offset + i]
            return blocks
        breaks = [g["start"] for g in (self.coverage or {}).get("gaps") or []]  # a gap line goes between paragraphs
        paras = postproc.paragraphs(segs, float(self.settings.get("output.para_pause")),
                                    int(self.settings.get("output.para_chars")), breaks)
        for p in paras:
            p["segs"] = [offset + i for i in p["segs"]]
        return paras

    @staticmethod
    def _merge_by_time(blocks, extra):
        if not extra:
            return blocks
        return sorted(blocks + extra, key=lambda b: (float(b["start"]), b.get("flag") == "gap"))

    def attach_subs(self, blocks):
        """Give edited or reloaded blocks the sentence times of the paragraphs they came from (proofreading)."""
        by_start = {round(p["start"], 3): p for p in self.shown_blocks or []}
        out = []
        for b in blocks:
            b = dict(b)
            p = by_start.get(round(b["start"], 3))
            if p and p.get("subs"):
                b["subs"] = p["subs"]
                b["orig_text"] = p["text"]  # sentence positions only hold while the text is unchanged
            out.append(b)
        return out

    def show_blocks(self, blocks=None):
        if blocks is None:
            blocks = self.blocks_from_segments()
            self.shown_blocks = [dict(b) for b in blocks]
            blocks = self._merge_by_time(blocks, self._gap_blocks())
        else:
            blocks = self.attach_subs(blocks)
        self.editor.set_blocks(blocks)

    def _show_merged(self, new_segs, new_gap_ids=()):
        """After a resumed job: keep the edits made to the earlier text, add the new paragraphs after it."""
        rs = self.resume
        if rs and rs.get("edited") is not None:
            n0 = len(rs["segments"])
            new_blocks = self.blocks_from_segments(new_segs, offset=n0)
            self.shown_blocks = rs["shown"] + [dict(b) for b in new_blocks]
            old = {int(b["gap"]["id"]) for b in rs["edited"] if b.get("flag") == "gap" and b.get("gap")}
            gaps = [b for b in self._gap_blocks(since=rs["at"]) if b.get("gap", {}).get("id") in set(new_gap_ids) - old]
            self.editor.set_blocks(self.attach_subs(rs["edited"]) + self._merge_by_time(new_blocks, gaps))
            self.editor.document().setModified(True)
        else:
            self.show_blocks()
            self.editor.document().setModified(False)

    SEGMENT_FORMATS = ("srt", "vtt", "json", "csv")

    def segment_blocks(self, edited):
        """Subtitles, JSON and CSV are per segment: an unedited paragraph is expanded back into its
        segments; an edited one is kept whole so the edit is never lost."""
        by_start = {round(p["start"], 3): p for p in getattr(self, "shown_blocks", []) or []}
        out = []
        for b in edited:
            p = by_start.get(round(b["start"], 3))
            segs = p.get("segs") if p else None
            if p and segs and len(segs) > 1 and b["text"] == p["text"] and max(segs) < len(self.segments):
                for i in segs:
                    sg = self.segments[i]
                    out.append({"start": sg["start"], "end": sg["end"], "text": sg["text"],
                                "lang": sg.get("lang", ""), "flag": sg.get("flag", ""), "spk": b.get("spk"),
                                "spk_unsure": b.get("spk_unsure")})
            else:
                out.append(b)
        return out

    def update_stats_bar(self):
        if not self.stats:
            return
        self.stats_label.setText(stats.line(self.stats))
        self.stats_label.setToolTip(stats.time_tooltip(self.stats) + "\n\n" + stats.audio_tooltip(self.stats))

    def update_raw(self):
        st = self.stats
        s = self.settings
        head = [f"{APP_NAME} {VERSION} · {datetime.datetime.now():%Y-%m-%d %H:%M}",
                f"File: {self.info['path'] if self.info else ''}",
                f"Statistics: {stats.line(st)}", stats.time_tooltip(st), stats.audio_tooltip(st),
                f"Settings: language {s.get('transcription.language')}, model {s.get('transcription.model')}, "
                f"speed {s.get('transcription.speed')}, beam {s.get('advanced.beam') or 'follow speed'}, "
                f"VAD threshold {s.get('advanced.vad_threshold')}, min silence {s.get('advanced.vad_min_silence_ms')} ms, "
                f"padding {s.get('advanced.vad_pad_ms')} ms, "
                f"check stretches without speech {'≥ %s s' % s.get('advanced.gap_min_s') if s.get('advanced.gap_check') else 'off'}, "
                f"voice detection off (Whisper) {s.get('advanced.vad_off')}, normalise {s.get('advanced.normalise')} "
                f"({s.get('advanced.target_dbfs')} dBFS, max +{s.get('advanced.max_gain_db')} dB), "
                f"noise reduction {s.get('advanced.noise_reduction')}, "
                f"channels {s.get('advanced.stereo')} (duplicates checked {s.get('advanced.dedupe_channels')}), "
                f"transcript check {'≥ %s s' % s.get('advanced.coverage_min_s') if s.get('advanced.coverage_check') else 'off'}"
                f"{', another model on gaps' if s.get('advanced.coverage_check') and s.get('advanced.coverage_retry') else ''}, "
                f"compute {s.get('advanced.compute_type')}, vocabulary set '{s.get('vocabulary.active')}'",
                "=" * 78]
        tail = ["", "=" * 78, "Clean-up:"] + (self.cleanup_log or ["(nothing changed)"])
        if self.summary and self.summary.get("stats"):
            sm = self.summary
            tail += ["", "=" * 78, f"AI summary: {summ.stats_line(sm['stats'], (sm.get('model') or {}).get('name', ''))}",
                     f"Summary settings: language {sm.get('language')}, length {sm.get('length')}, context "
                     f"{sm['stats'].get('context')} tokens, temperature {sm.get('temperature')}"]
        self.raw.setPlainText("\n".join(head + self.raw_lines + tail))

    def _stats_menu(self, pos):
        m = QMenu(self)
        a = m.addAction("Copy statistics")
        a.setEnabled(bool(self.stats))
        if m.exec(self.stats_label.mapToGlobal(pos)) == a:
            QApplication.clipboard().setText(stats.full_text(self.stats))

    def _edited(self):
        self.update_title()

    # ================================================================== saving and export
    def meta(self):
        info = self.info or {}
        jm = getattr(self, "job_meta", {}) or {}
        model = jm.get("model") or {}
        lang = jm.get("language", "")
        path = info.get("path", "")
        return {"stem": os.path.splitext(os.path.basename(path))[0] or "transcript", "file": os.path.basename(path),
                "media_path": path, "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                "duration": info.get("duration", 0), "language": lang, "language_name": LANG_NAMES.get(lang, lang),
                "model": model.get("name", ""), "model_short": model.get("short", "model"),
                "stats_line": stats.line(self.stats) if self.stats else "", "stats": self.stats_public(),
                "version": VERSION, "speakers": self.speaker_names(),
                "check_line": tc.summary_line(self.coverage), "check": self._check_public()}

    def stats_public(self):
        return {k: (v if not isinstance(v, dict) else v.get("name")) for k, v in (self.stats or {}).items()}

    def output_dir(self, ask=False):
        s = self.settings
        if s.get("general.save_next_to_media") or s.get("output.save_to") == "media":
            if self.info:
                return os.path.dirname(self.info["path"])
        if s.get("output.save_to") == "ask" and ask:
            d = QFileDialog.getExistingDirectory(self, "Save transcripts to", s.output_folder())
            return d or None
        return s.output_folder()

    def autosave(self):
        mode = self.settings.get("output.autosave")
        if mode == "off" or not self.segments:
            return False
        same = bool(self.resume and self.session_path and os.path.isdir(os.path.dirname(self.session_path)))
        folder = os.path.dirname(self.session_path) if same else self.output_dir(ask=True)
        if not folder:
            return False
        try:
            os.makedirs(folder, exist_ok=True)
            base = exporters.base_name(self.meta(), self.settings.get("output.pattern"))
            sp = self.session_path if same else os.path.join(folder, base + SESSION_EXT)
            if not same and os.path.exists(sp) and self.settings.get("output.if_exists") != "overwrite":
                sp = exporters.unique(sp, "number")
            self.session_path = sp
            if mode == "session+exports":
                written = self.export(self.settings.get("output.formats"), folder, self.settings.get("output.pattern"),
                                      replace=self.autosave_paths if same else None)
                self.autosave_paths = {f: p for f, p in written}
            self._write_session(sp)
            self.editor.document().setModified(False)
            self.update_title()
            return True
        except Exception as ex:
            log.exception("auto-save failed")
            self.status_msg(f"Auto-save failed: {ex}")
            QMessageBox.warning(self, "Auto-save", f"The transcript could not be saved to {folder}:\n{ex}")
            return False

    def export(self, formats, folder, pattern, replace=None):
        """Writes the formats; returns [(format, path)]. replace: {format: path} to overwrite without asking."""
        blocks = self.editor.blocks()  # the edited transcript
        if not blocks:
            return []
        self._sync_gap_states()
        meta = self.meta()
        base = exporters.base_name(meta, pattern)
        seg_blocks = None
        written = []
        policy = self.settings.get("output.if_exists")
        os.makedirs(folder, exist_ok=True)
        for fmt in formats:
            p = exporters.target_path(folder, base, fmt)
            if replace and replace.get(fmt):
                p = replace[fmt]
            elif os.path.exists(p):
                if policy == "ask":
                    r = QMessageBox.question(self, "Export", f"{os.path.basename(p)} exists. Overwrite it?\n\n"
                                             "No = save with a number added.",
                                             QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                    if r == QMessageBox.Cancel:
                        continue
                    if r == QMessageBox.No:
                        p = exporters.unique(p, "number")
                elif policy == "number":
                    p = exporters.unique(p, "number")
            if fmt in self.SEGMENT_FORMATS:
                if seg_blocks is None:
                    seg_blocks = self.segment_blocks(blocks)
                exporters.write(fmt, p, seg_blocks, meta, self.settings)
            else:
                exporters.write(fmt, p, blocks, meta, self.settings)
            written.append((fmt, p))
        log.info("exported %d file(s) to %s", len(written), folder)
        return written

    def export_dialog(self):
        if not self.editor.blocks():
            return
        dlg = ExportDialog(self, self.settings, self.output_dir() or self.settings.output_folder())
        if dlg.exec():
            fmts, folder, pattern = dlg.result_values()
            try:
                written = self.export(fmts, folder, pattern or self.settings.get("output.pattern"))
            except Exception as ex:
                QMessageBox.warning(self, "Export", str(ex))
                return
            self.status_msg(f"Exported {len(written)} file(s) to {folder}")

    def _session_data(self):
        info = self.info or {}
        if self.media_sha is None and info.get("path") and os.path.isfile(info["path"]):
            self.media_sha = media.sha256_file(info["path"])
        jm = getattr(self, "job_meta", {}) or {}
        self._sync_gap_states()
        return {"media_path": info.get("path"), "media_sha256": self.media_sha, "track": self.track,
                "duration": info.get("duration"), "language": jm.get("language"), "model": jm.get("model"),
                "channels": jm.get("channels"),  # 2.3.2
                "coverage": self.coverage,
                "levels": {k: tc.to_text(v) for k, v in (self.levels or {}).items() if v is not None},
                "segments": self.segments, "blocks": self.editor.blocks(), "raw": self.raw_lines,
                "paragraphs": getattr(self, "shown_blocks", []),
                "cleanup": self.cleanup_log, "stats": self.stats_public(), "exports": self.autosave_paths,
                "partial": bool((self.job_meta or {}).get("partial")),
                "settings": {k: v for k, v in self.settings.values.items()
                             if k.startswith(("transcription.", "advanced.", "output.", "vocabulary.active"))
                             and k != "transcription.location_cache"},
                "edited": self.editor.document().isModified(),
                "summary": self._summary_for_session(),
                "speakers": self._speakers_for_session(), "speaker_run": self.speaker_run}

    def _write_session(self, path):
        session.save(path, self._session_data())
        self.summary_modified = False

    def save_session(self):
        if not self.editor.blocks():
            return True
        if not self.session_path:
            return self.save_session_as()
        try:
            self._write_session(self.session_path)
        except OSError as ex:
            QMessageBox.warning(self, "Save Transcript", str(ex))
            return False
        self.editor.document().setModified(False)
        self.update_title()
        self.status_msg(f"Saved {self.session_path}")
        return True

    def save_session_as(self):
        if not self.editor.blocks():
            return True
        base = exporters.base_name(self.meta(), self.settings.get("output.pattern"))
        start = os.path.join(self.output_dir() or self.settings.output_folder(), base + SESSION_EXT)
        p, _ = QFileDialog.getSaveFileName(self, "Save Transcript As", start, f"Transcript session (*{SESSION_EXT})")
        if not p:
            return False
        if not p.endswith(SESSION_EXT):
            p += SESSION_EXT
        self.session_path = p
        return self.save_session()

    def open_session(self, path=None):
        if not self.confirm_stop_summary():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open Transcript", self.settings.output_folder(),
                                                  f"Transcript session (*{SESSION_EXT})")
            if not path:
                return
        if self.job or not self.confirm_unsaved():
            return
        try:
            data = session.load(path)
        except Exception as ex:
            QMessageBox.warning(self, "Open Transcript", str(ex))
            return
        mp = data.get("media_path") or ""
        if not os.path.isfile(mp):  # find the media again and check it
            QMessageBox.information(self, "Open Transcript", f"The recording was not found at\n{mp}\n\nPlease locate it.")
            mp, _ = QFileDialog.getOpenFileName(self, "Locate the recording", os.path.dirname(path), MEDIA_FILTER)
            if mp and data.get("media_sha256") and media.sha256_file(mp) != data["media_sha256"]:
                if QMessageBox.question(self, "Open Transcript", "This file is not the same recording (SHA-256 "
                                        "differs). Use it anyway?") != QMessageBox.Yes:
                    mp = ""
        if mp and os.path.isfile(mp):
            self.open_path(mp, keep_text=True)
            self.track_combo.setCurrentIndex(int(data.get("track") or 0))
            self.media_sha = data.get("media_sha256")
        self.segments = data.get("segments") or []
        self.raw_lines = data.get("raw") or []
        self.cleanup_log = data.get("cleanup") or []
        self.stats = data.get("stats") or {}
        self.job_meta = {"model": data.get("model") or {"name": self.stats.get("model", ""), "short": "model"},
                         "language": data.get("language"),
                         "partial": bool(data.get("partial") or self.stats.get("cancelled")),
                         "channels": tc.clean_plan(data.get("channels"))}
        self.coverage = tc.clean_loaded(data.get("coverage"))  # checked field by field (2.3.2)
        self.levels = tc.clean_levels(data.get("levels"))
        self.autosave_paths = data.get("exports") or {}
        self.resume = None
        self.shown_blocks = data.get("paragraphs") or []
        self._speakers_from_session(data)
        if data.get("blocks"):
            self.show_blocks(tc.clean_blocks(data["blocks"], self.coverage))
        else:
            self.show_blocks()
        self.editor.document().setModified(False)
        self.summary = data.get("summary") or None
        self.summary_modified = False
        self._show_summary()
        self.update_stats_bar()
        self.update_raw()
        self.session_path = path
        self.update_title()
        self.update_actions()
        self.update_go_label()
        if self.resume_point() is not None:
            self.status_msg(f"This transcript stopped at {media.fmt_clock(self.resume_point())}. Press Resume to "
                            "carry on from there.")

    # ================================================================== speaker identification (version 2.4.0)
    def speaker_models(self):
        """(segmentation model, voice model) installed and chosen, or None for a missing one."""
        self.manager.scan_spk()
        return (self.manager.spk_choice("segmentation"),
                self.manager.spk_choice("speaker-embedding", self.settings.get("speakers.voice_model")))

    def speaker_names(self):
        return {sid: sp["name"] for sid, sp in self.speakers.items()}

    def _channel_speakers(self, plan):
        """Each channel a speaker (2.4.1): the worker labels each channel's lines with a speaker id (S1, S2 ...);
        here they get the names Speaker 1, Speaker 2 ... (the left channel takes the left-channel name, "Me" by
        default, when the recorder's tag says the microphone is on the left). Names given earlier (a resumed
        job, a reopened session) are kept. The Speakers panel then renames and merges them as for 2.4.0's
        identified speakers; there are no voiceprints, so nothing can be saved to the voice library."""
        from .speakerui import channel_tag
        use = plan.get("use") or []
        ids = plan.get("ids") or {}
        labels = plan.get("labels") or {}
        me_left = bool(channel_tag(self.info)) and len(use) == 2 and use[0] == 0
        for k, c in enumerate(use):
            sid = ids.get(str(c)) or f"S{k + 1}"
            if sid in self.speakers:
                continue
            name = (self.settings.get("speakers.left_name") or "Me") if me_left and c == 0 else \
                labels.get(str(c)) or f"Speaker {k + 1}"
            self.speakers[sid] = {"name": name, "centroid": None, "person": None, "level": "", "score": 0,
                                  "searched": False, "channel": c}
        if not self.speaker_run:
            self.speaker_run = {"date": datetime.datetime.now().isoformat(timespec="seconds"), "channels": True,
                                "two_channels": False, "count": len(use)}
        self.editor.speaker_names = self.speaker_names()
        self.editor.speaker_order = list(self.speakers)
        self.refresh_speaker_panel()

    def _library(self):
        path = voicelib.path_for(self.settings.data_folder())
        lib, problems = voicelib.load(path)
        return lib, problems, path

    def _speakers_for_session(self):
        """Names and how they were found; never voiceprints (a session file can be shared)."""
        return {sid: dict({k: sp.get(k) for k in ("name", "person", "level", "score") if sp.get(k)},
                          **({"channel": sp["channel"]} if isinstance(sp.get("channel"), int) else {}))
                for sid, sp in self.speakers.items()}

    def _speakers_from_session(self, data):
        self.speakers = {}
        for sid, sp in (data.get("speakers") or {}).items():
            if isinstance(sp, dict) and isinstance(sp.get("name"), str) and isinstance(sid, str):
                self.speakers[sid] = {"name": sp["name"][:voicelib.MAX_NAME], "person": sp.get("person"),
                                      "level": sp.get("level", ""), "score": sp.get("score", 0), "centroid": None}
                ch = sp.get("channel")
                if isinstance(ch, int) and not isinstance(ch, bool) and 0 <= ch <= 7:  # a channel speaker (2.4.1)
                    self.speakers[sid]["channel"] = ch
        self.speaker_run = data.get("speaker_run") if isinstance(data.get("speaker_run"), dict) else {}
        self.editor.speaker_names = self.speaker_names()
        self.editor.speaker_order = list(self.speakers)
        self.refresh_speaker_panel()

    def refresh_speaker_panel(self):
        if not hasattr(self, "spk_panel"):
            return
        show = bool(self.speakers) and bool(self.settings.get("speakers.show_panel"))
        self.spk_panel.setVisible(show)
        if not show:
            return
        st = spk.talk_stats(self.editor.blocks())
        lib, _, _ = self._library()
        model = (self.speaker_run or {}).get("voice_model_id")
        lib_names = sorted({p["name"] for p in lib["people"] if not model or p["model"] == model}, key=str.casefold)
        min_s = float(self.settings.get("speakers.min_save_s"))
        rows = []
        for i, (sid, sp) in enumerate(self.speakers.items()):
            shape, light, dark = spk.marker(self.editor.speaker_order.index(sid)
                                            if sid in self.editor.speaker_order else i)
            t = st.get(sid, {"seconds": 0.0, "turns": 0, "share": 0.0})
            if isinstance(sp.get("channel"), int):
                why = "This speaker comes from a channel of the recording, so there is no voiceprint to save."
            elif not sp.get("centroid"):
                why = "Voices can be saved right after Identify Speakers (voiceprints are not kept in transcripts)."
            elif t["seconds"] < min_s:
                why = f"{sp['name']} spoke {t['seconds']:.0f} s; {min_s:.0f} s are needed to save a voice " \
                      "(Options > Speakers)."
            elif DEFAULT_NAME.match(sp["name"]):
                why = "Type the person's name first."
            else:
                why = ""
            rows.append({"id": sid, "name": sp["name"], "shape": shape, "light": light, "dark": dark,
                         "detail": detail_text(dict(sp, id=sid)), "seconds": t["seconds"], "share": t["share"],
                         "turns": t["turns"], "can_save": not why, "why_not": why, "remember": sp.get("remember")})
        dark_ = self.editor.palette().color(self.editor.backgroundRole()).lightness() < 128
        self.spk_panel.set_rows(rows, lib_names, min_s, dark_,
                                from_channels=any(isinstance(sp.get("channel"), int) for sp in self.speakers.values()))

    def identify_speakers(self, auto=False, qitem=None, low_note=None):
        """Transcribe > Identify Speakers: find who spoke when in the worker process. True if it started."""
        if self.job or self.spjob or not self.info or not self.segments:
            return False
        if self.sjob:
            self.status_msg("Wait for the AI summary to finish, then identify the speakers.")
            return False
        seg, emb = self.speaker_models()
        if not (seg and emb):
            if not auto and QMessageBox.question(
                    self, "Identify Speakers", "Speaker identification needs two small models (about 30 MB), "
                    "downloaded once. Open Options > Speakers to download them?") == QMessageBox.Yes:
                self.options(SPEAKERS_TAB)
            return False
        lib, problems, _ = self._library()
        people = voicelib.for_model(lib, emb.key)
        if auto:
            opts = {"count": int(self.settings.get("speakers.count")),
                    "split": split_default(self.settings, self.info, self.track),
                    "left_name": self.settings.get("speakers.left_name") or "Me",
                    "use_library": bool(self.settings.get("speakers.use_library")) and bool(people)}
        else:
            if self.speakers and QMessageBox.question(
                    self, "Identify Speakers", "Identify the speakers again? The names and speaker changes on screen "
                    "are replaced; the text is kept.") != QMessageBox.Yes:
                return False
            dlg = IdentifyDialog(self, self.settings, self.info, self.track, people, seg.name, emb.name)
            if not dlg.exec():
                return False
            opts = dlg.values()
        job = {"type": "speakers", "path": self.info["path"], "track": self.track,
               "duration": self.info["duration"], "seg_model": self.manager.spk_file(seg),
               "emb_model": self.manager.spk_file(emb), "threads": int(self.settings.get("speakers.threads")),
               "num_speakers": opts["count"], "threshold": float(self.settings.get("speakers.threshold")),
               "split": opts["split"], "items": [[float(sg["start"]), float(sg["end"])] for sg in self.segments],
               "background": bool(self.settings.get("general.background_priority"))}
        self.spjob = {"opts": opts, "qitem": qitem, "low_note": low_note, "auto": auto, "t0": time.perf_counter(),
                      "seg": seg, "emb": emb, "result": None, "problems": problems}
        self.editor.setReadOnly(True)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        if self.settings.get("general.keep_awake"):
            system.keep_awake(True)
        self.worker.submit(job)
        log.info("speaker identification started (%s, %s)", "two channels" if opts["split"] else "mixed",
                 f"{opts['count']} speakers" if opts["count"] else "automatic count")
        self.stage("Identifying speakers…")
        self.update_title()
        self.update_actions()
        return True

    def _speaker_event(self, ev):
        kind = ev[0]
        if kind == "stage":
            self.stage(ev[1])
        elif kind == "progress":
            total = ev[2] or 1
            frac = min(1.0, ev[1] / total)
            self.progress.setValue(int(frac * 1000))
            self.stage_label.setText(f"Identifying speakers ({frac:.0%})")
        elif kind == "speakers":
            self.spjob["result"] = ev[1]
        elif kind == "done":
            self._speakers_done()
        elif kind == "error":
            self._speakers_failed(ev[1])

    def _speaker_end(self):
        j = self.spjob
        self.spjob = None
        self.editor.setReadOnly(False)
        self.progress.setVisible(False)
        system.keep_awake(False)
        self.update_title()
        self.update_actions()
        return j

    def _speakers_done(self):
        j = self._speaker_end()
        res = j.get("result") or {}
        if res.get("cancelled") or not res.get("turns") and not res.get("speakers"):
            self.stage("No speakers were found." if not res.get("cancelled") else "Speaker identification stopped.")
            if j["auto"]:
                self._after_transcript(j["qitem"], j["low_note"])
            return
        self._apply_speakers(res, j)
        if j["auto"]:
            self._after_transcript(j["qitem"], j["low_note"])

    def _speakers_failed(self, message):
        j = self._speaker_end()
        log.error("speaker identification failed: %s", message)
        self.worker.kill()
        self.stage("Speaker identification failed: " + message)
        if j and j["auto"]:
            self._after_transcript(j["qitem"], j["low_note"])
        else:
            QMessageBox.warning(self, "Identify Speakers", f"Speaker identification stopped:\n\n{message}\n\n"
                                "The transcript is unchanged.")

    def stop_speakers(self):
        """Stop at once: the speaker step cannot be interrupted inside the library, so the worker process ends."""
        if not self.spjob:
            return
        self.worker.kill()
        j = self._speaker_end()
        self.stage("Speaker identification stopped. The transcript is unchanged.")
        if j["auto"] and not self.stop_all:
            self._after_transcript(j["qitem"], j["low_note"])

    def _apply_speakers(self, res, j):
        opts = j["opts"]
        items = self.segments
        if res.get("split"):
            diffs = res.get("diffs") or []
            diffs = diffs + [None] * (len(items) - len(diffs))
            pairs = spk.assign_split(items, res["turns"], diffs)
        else:
            pairs = spk.assign(items, res["turns"])
        segs = []
        for sg, (sid, unsure) in zip(items, pairs):
            sg = {k: v for k, v in sg.items() if k not in ("spk", "spk_unsure")}
            if sid:
                sg["spk"], sg["spk_unsure"] = sid, bool(unsure)
            segs.append(sg)
        remap, n = {}, 0  # speakers numbered in order of appearance
        for sid in spk.order_of_appearance(segs):
            if sid == spk.ME:
                remap[sid] = sid
            else:
                n += 1
                remap[sid] = f"S{n}"
        segs = [dict(sg, spk=remap[sg["spk"]]) if sg.get("spk") else sg for sg in segs]
        self.segments = segs
        for g in (self.coverage or {}).get("gaps") or []:  # 2.4.1: ids of channel speakers no longer apply
            g.pop("spk", None)
        names = spk.default_names(list(remap.values()), opts.get("left_name"))
        found = res.get("speakers") or {}
        self.speakers = {}
        for old, sid in remap.items():
            f = found.get(old) or {}
            self.speakers[sid] = {"name": names[sid], "centroid": f.get("centroid") or None, "person": None,
                                  "level": "", "score": 0, "searched": bool(opts.get("use_library"))}
        emb = j["emb"]
        matched = {}
        lib, _, path = self._library()
        people = voicelib.for_model(lib, emb.key)
        for sp_ in self.speakers.values():  # an empty library was checked too: nobody in it
            sp_["searched"] = bool(opts.get("use_library")) or not people
        if opts.get("use_library"):
            matched = spk.match({k: v["centroid"] for k, v in self.speakers.items() if k != spk.ME and v["centroid"]},
                                people, self.settings.get("speakers.strictness"))
            for sid, m in matched.items():
                self.speakers[sid].update(name=m["name"], person=m["person"], level=m["level"], score=m["score"])
            if matched:
                voicelib.touch_matched(lib, [m["person"] for m in matched.values()])
                try:
                    voicelib.save(lib, path)
                except OSError:
                    pass
        self.speaker_run = {"date": datetime.datetime.now().isoformat(timespec="seconds"),
                            "segmentation_model": j["seg"].name, "voice_model": emb.name, "voice_model_id": emb.key,
                            "two_channels": bool(res.get("split")), "count": opts.get("count", 0),
                            "seconds": (res.get("stats") or {}).get("speaker_s")}
        self.editor.speaker_names = self.speaker_names()
        self.editor.speaker_order = list(self.speakers)
        edited = self.editor.document().isModified()
        if edited:  # keep the user's edits: each paragraph takes the speaker who said most of it
            blocks = self.editor.blocks()
            for b in blocks:
                sid, unsure = spk.majority(b, segs)
                b.pop("spk", None)
                b.pop("spk_unsure", None)
                if sid:
                    b["spk"], b["spk_unsure"] = sid, unsure
            pos = self.editor.verticalScrollBar().value()
            self.editor.set_blocks(self.attach_subs(blocks))
            self.editor.verticalScrollBar().setValue(pos)
            self.editor.document().setModified(True)
        else:
            self.show_blocks()
            self.editor.document().setModified(True)
        st = (res.get("stats") or {})
        unsure = sum(1 for sg in segs if sg.get("spk_unsure"))
        line = (f"Speakers: {len(self.speakers)} found"
                + (" (two channels: left = me, right = others)" if res.get("split") else "")
                + (f", {len(matched)} named from the voice library" if opts.get("use_library") else "")
                + f", {unsure} segment{'s' if unsure != 1 else ''} unsure (?); "
                f"{self.speaker_run['segmentation_model']} + {emb.name}; {st.get('speaker_s', 0)} s"
                + (f" in {st.get('blocks')} blocks" if (st.get("blocks") or 1) > 1 else ""))
        self.cleanup_log = [x for x in self.cleanup_log if not x.startswith("Speakers: ")] + [line]
        for p in (j.get("problems") or [])[:3]:
            self.cleanup_log.append(f"Voice library: {p}")
        self.update_raw()
        self.refresh_speaker_panel()
        log.info("speakers identified: %d found, %d matched, %s s", len(self.speakers), len(matched),
                 st.get("speaker_s"))
        self._resave()
        self.stage(f"Speakers identified: {len(self.speakers)} found"
                   + (f", {len(matched)} named from your voice library" if matched else "")
                   + ". Type names in the Speakers panel.")
        self.update_title()
        self.update_actions()

    def _resave(self):
        """After a speaker change: write the auto-saved transcript and its exports again, in the same files."""
        if self.settings.get("output.autosave") == "off" or not self.session_path or \
                not os.path.isdir(os.path.dirname(self.session_path)):
            return False
        try:
            folder = os.path.dirname(self.session_path)
            fmts = [f for f in self.settings.get("output.formats") if f in (self.autosave_paths or {})]
            if fmts and self.settings.get("output.autosave") == "session+exports":
                self.export(fmts, folder, self.settings.get("output.pattern"), replace=self.autosave_paths)
            self._write_session(self.session_path)
            self.editor.document().setModified(False)
            self.update_title()
            return True
        except Exception as ex:
            log.exception("saving after speaker identification failed")
            self.status_msg(f"The transcript could not be saved again: {ex}")
            return False

    def clear_speaker_labels(self):
        if not self.speakers or QMessageBox.question(self, "Clear Speaker Labels", "Remove every speaker label and "
                                                     "name from this transcript? The text is kept.") != QMessageBox.Yes:
            return
        self.segments = [{k: v for k, v in sg.items() if k not in ("spk", "spk_unsure")} for sg in self.segments]
        blocks = [{k: v for k, v in b.items() if k not in ("spk", "spk_unsure")} for b in self.editor.blocks()]
        self.speakers, self.speaker_run = {}, {}
        for g in (self.coverage or {}).get("gaps") or []:
            g.pop("spk", None)
        self.editor.speaker_names, self.editor.speaker_order = {}, []
        self.editor.set_blocks(self.attach_subs(blocks))
        self.editor.document().setModified(True)
        self.cleanup_log = [x for x in self.cleanup_log if not x.startswith("Speakers: ")]
        self.update_raw()
        self.refresh_speaker_panel()
        self.update_title()
        self.update_actions()

    def _relabel(self):
        self.editor.speaker_names = self.speaker_names()
        self.editor.refresh_labels()
        if tc.rename(self.coverage, self.speaker_names()):  # 2.4.1: gap lines of channel speakers name them
            for g in self.coverage["gaps"]:
                if g.get("spk"):
                    self.editor.update_gap(g)
        self.editor.document().setModified(True)
        self.refresh_speaker_panel()
        self.update_title()

    def rename_speaker(self, sid, name):
        name = " ".join((name or "").split())[:voicelib.MAX_NAME]
        sp = self.speakers.get(sid)
        if not sp or not name or name == sp["name"]:
            return
        other = next((k for k, v in self.speakers.items() if k != sid and v["name"].casefold() == name.casefold()),
                     None)
        if other:
            if QMessageBox.question(self, "Rename speaker", f"{name} is already a speaker. Join {sp['name']} into "
                                    f"{name}? Their paragraphs get the name {name}.") == QMessageBox.Yes:
                self._merge(other, sid)
            else:
                self.refresh_speaker_panel()
            return
        lib, _, _ = self._library()
        model = (self.speaker_run or {}).get("voice_model_id") or ""
        person = voicelib.find_name(lib, name, model) if model else None
        sp.update(name=name, person=person["id"] if person else None, level="", score=0)
        self._relabel()
        self.status_msg(f"Renamed to {name} everywhere in this transcript.")

    def rename_speaker_dialog(self, sid=None):
        if not self.speakers:
            return
        if sid is None:
            d = self.editor.textCursor().block().userData()
            sid = getattr(d, "spk", None)
            if sid not in self.speakers:
                names = [v["name"] for v in self.speakers.values()]
                pick, ok = QInputDialog.getItem(self, "Rename speaker", "Speaker:", names, 0, False)
                if not ok:
                    return
                sid = list(self.speakers)[names.index(pick)]
        name, ok = QInputDialog.getText(self, "Rename speaker", "Name:", text=self.speakers[sid]["name"])
        if ok:
            self.rename_speaker(sid, name)

    def _new_speaker(self):
        name, ok = QInputDialog.getText(self, "New speaker", "Name:")
        name = " ".join(name.split())[:voicelib.MAX_NAME] if ok else ""
        if not name:
            return None
        for k, v in self.speakers.items():
            if v["name"].casefold() == name.casefold():
                return k
        n = 1 + max([int(k[1:]) for k in self.speakers if k[1:].isdigit()] or [0])
        sid = f"S{n}"
        self.speakers[sid] = {"name": name, "centroid": None, "person": None, "level": "", "score": 0}
        self.editor.speaker_names = self.speaker_names()
        if sid not in self.editor.speaker_order:
            self.editor.speaker_order.append(sid)
        return sid

    def _set_block_speaker(self, block, sid):
        from .transcript import BlockData
        d = block.userData()
        if not isinstance(d, BlockData) or (d.gap and d.flag == "gap"):  # a "Not transcribed" line has no label
            return
        self.editor.set_block_speaker(block, sid, False)
        for p in self.shown_blocks or []:  # the segments behind the paragraph follow it
            if abs(float(p["start"]) - float(d.start)) < 1e-3:
                for i in p.get("segs") or []:
                    if i < len(self.segments):
                        if sid:
                            self.segments[i]["spk"], self.segments[i]["spk_unsure"] = sid, False
                        else:
                            self.segments[i].pop("spk", None)
                            self.segments[i].pop("spk_unsure", None)
                p["spk"] = sid
        self.editor.document().setModified(True)
        self.refresh_speaker_panel()
        self.update_title()

    def _speaker_items(self, menu, block):
        from .transcript import BlockData
        d = block.userData()
        if not isinstance(d, BlockData):
            return
        sub = menu.addMenu("Change speaker")
        for i, (sid, sp) in enumerate(self.speakers.items()):
            a = sub.addAction(sp["name"] + (f"\tAlt+{i + 1}" if i < 9 else ""),
                              lambda _=False, s=sid, b=block: self._set_block_speaker(b, s))
            a.setCheckable(True)
            a.setChecked(d.spk == sid)
        sub.addSeparator()
        sub.addAction("New speaker…", lambda b=block: (lambda s: s and self._set_block_speaker(b, s))(
            self._new_speaker()))
        if d.spk:
            sub.addAction("No speaker", lambda b=block: self._set_block_speaker(b, None))
            menu.addAction(f"Rename {self.speakers.get(d.spk, {}).get('name', 'speaker')}…",
                           lambda s=d.spk: self.rename_speaker_dialog(s))
        sub.setEnabled(not self.job and not self.spjob)

    def _speaker_menu(self, block, pos):
        m = QMenu(self)
        self._speaker_items(m, block)
        m.exec(pos)

    def _speaker_context(self, menu, block):
        if self.speakers:
            menu.addSeparator()
            self._speaker_items(menu, block)

    def change_paragraph_speaker(self):
        block = self.editor.textCursor().block()
        r = self.editor.cursorRect()
        self._speaker_menu(block, self.editor.viewport().mapToGlobal(r.bottomLeft()))

    def set_speaker_by_number(self, n):
        if not self.speakers or self.job or self.spjob or n > len(self.speakers):
            return
        sid = list(self.speakers)[n - 1]
        self._set_block_speaker(self.editor.textCursor().block(), sid)
        self.status_msg(f"Paragraph given to {self.speakers[sid]['name']}.")

    def _merge(self, keep, drop):
        self.segments = spk.merge(self.segments, keep, drop)
        for p in self.shown_blocks or []:
            if p.get("spk") == drop:
                p["spk"] = keep
        for b in self.editor.blocks_with_speaker(drop):
            b.userData().spk = keep
        for g in (self.coverage or {}).get("gaps") or []:  # 2.4.1: a gap of the dropped channel speaker
            if g.get("spk") == drop:
                g["spk"] = keep
        gone = self.speakers.pop(drop, {})
        k = self.speakers[keep]
        if not k.get("centroid") and gone.get("centroid"):
            k["centroid"] = gone["centroid"]
        self._relabel()
        self.status_msg(f"{gone.get('name', 'The speaker')} joined into {k['name']}.")

    def merge_speakers(self):
        if len(self.speakers) < 2:
            return
        names = [v["name"] for v in self.speakers.values()]
        drop, ok = QInputDialog.getItem(self, "Merge speakers", "Speaker to join into another:", names, len(names) - 1,
                                        False)
        if not ok:
            return
        rest = [x for x in names if x != drop]
        keep, ok = QInputDialog.getItem(self, "Merge speakers", f"Join {drop} into:", rest, 0, False)
        if not ok:
            return
        ids = list(self.speakers)
        self._merge(ids[names.index(keep)], ids[names.index(drop)])

    def play_speaker(self, sid):
        items = self.segments if any(sg.get("spk") == sid for sg in self.segments) else self.editor.blocks()
        span = spk.sample_span(items, sid)
        if not span or not self.info:
            return
        a, b = span
        self.player.play(a)
        ms = int(max(0.5, (b - a) / max(float(self.settings.get("general.playback_speed")), 0.1)) * 1000)
        QTimer.singleShot(ms, lambda: self.player.pause() if self.player.playing else None)

    def save_voices(self):
        ticked = self.spk_panel.ticked()
        if not ticked:
            QMessageBox.information(self, "Save voices", "Tick Remember next to the voices to keep, then press Save "
                                    "voices. A voice can be saved right after Identify Speakers, once the person has a "
                                    "name and spoke long enough.")
            return
        lib, problems, path = self._library()
        model = (self.speaker_run or {}).get("voice_model_id")
        st = spk.talk_stats(self.editor.blocks())
        saved = []
        for sid in ticked:
            sp = self.speakers.get(sid)
            if not sp or not sp.get("centroid") or not model:
                continue
            existing = voicelib.find(lib, sp.get("person")) if sp.get("person") else None
            existing = existing or voicelib.find_name(lib, sp["name"], model)
            dlg = ConsentDialog(self, sp["name"], existing)
            if not dlg.exec() or not dlg.agree.isChecked():
                continue
            p = voicelib.add_voice(lib, sp["name"], sp["centroid"], st.get(sid, {}).get("seconds", 0.0) or 1.0,
                                   model, consent_date=voicelib.today(), note=dlg.note.text(),
                                   pid=existing["id"] if existing else None)
            sp["person"] = p["id"]
            sp["remember"] = False
            saved.append(sp["name"])
        if saved:
            try:
                voicelib.save(lib, path)
            except OSError as ex:
                QMessageBox.warning(self, "Save voices", f"The voice library could not be saved: {ex}")
                return
            log.info("voice library: %d voice(s) saved", len(saved))  # never names in the log
            self.status_msg("Saved to your voice library: " + ", ".join(saved) + ".")
        self.refresh_speaker_panel()

    def voice_library(self):
        _, _, path = self._library()
        dlg = VoiceLibraryDialog(self, path, {e["id"]: e["name"] for e in self.manager.spk_catalog})
        dlg.exec()
        self.refresh_speaker_panel()


    # ================================================================== AI summary (version 2.3.0)
    def _summary_options(self, model):
        s = self.settings
        jm = self.job_meta or {}
        lang = jm.get("language") or s.get("transcription.language")
        code = summ.output_language(s.get("summary.language"), lang, s.get("transcription.script_yue"),
                                    s.get("transcription.script_zh"))
        length = s.get("summary.length") if s.get("summary.length") in summ.LENGTHS else "standard"
        info = self.info or {}
        return {"family": (model.entry or {}).get("family", "qwen3"), "lang": code, "length": length,
                "spelling": postproc.english_spelling(s)[0] if code == "en" else None,
                "sections": [x for x in s.get("summary.sections") if x in summ.SECTIONS] or list(summ.SECTIONS),
                "times": bool(s.get("summary.times")), "instructions": s.get("summary.instructions") or "",
                "temperature": float(s.get("summary.temperature")),
                "max_tokens": int(s.get("summary.max_tokens") or 0),  # 0: sized by the length of the recording
                "topics": bool(s.get("summary.topics")),
                "duration_s": float(info.get("duration") or 0),
                "file": os.path.basename(info.get("path", "")) or "the recording",
                "speakers": bool(self.speakers) and bool(s.get("speakers.in_exports")),
                "duration_text": media.fmt_clock(info.get("duration") or 0),
                "transcript_lang_name": LANG_NAMES.get(lang, "") if lang != "auto" else ""}

    def _summary_input(self):
        """The edited transcript for the model, with times every ~30 s: unedited paragraphs go back to their
        segments (finer times to point to); an edited paragraph stays whole so the correction is used."""
        out = []
        names = self.speaker_names() if self.settings.get("speakers.in_exports") else {}
        for b in self.segment_blocks(self.editor.blocks()):
            t = (b.get("text") or "").strip()
            if not t or exporters.is_gap(b):  # a "Not transcribed" line is not something anyone said
                continue
            who = names.get(b.get("spk"), "")
            if out and float(b["start"]) - out[-1]["start"] < 30 and len(out[-1]["text"]) + len(t) < 400 \
                    and out[-1].get("speaker", "") == who:  # never two speakers in one line (2.4.0)
                sep = "" if postproc.has_cjk(out[-1]["text"][-1:]) and postproc.has_cjk(t[:1]) else " "
                out[-1]["text"] += sep + t
            else:
                out.append({"start": float(b["start"]), "text": t, **({"speaker": who} if who else {})})
        return out

    def summary_context(self, model):
        n = int(self.settings.get("summary.context") or 0)
        if n <= 0:
            n = 16384 if ram_gb()[0] >= 12 else 8192
        cap = int((model.entry or {}).get("context_max") or n)
        return max(2048, min(n, cap))

    def start_summary(self, auto=False, qitem=None):
        """Write the AI summary of the transcript on screen, in the summary process. True if it started."""
        from .. import llm
        if self.sjob or self.job or self.spjob:
            return False
        if not self.settings.get("summary.enabled"):
            if not auto:
                QMessageBox.information(self, "AI summary", "The AI summary is off. Turn it on in Options > AI Summary "
                                        "(or Options > Use AI Summary).")
            return False
        blocks = self._summary_input()
        if not blocks:
            return False
        if (self.job_meta or {}).get("partial") or self.resume_point() is not None:
            msg = ("The transcript is not complete, so it cannot be summarised yet. Resume the transcription (F5) "
                   "first.")
            self.summary_view.set_state("empty", msg)
            if not auto:
                QMessageBox.information(self, "AI summary", msg)
            return False
        ok, why = llm.available()
        if not ok:
            self.summary_view.set_state("failed", why)
            if not auto:
                QMessageBox.warning(self, "AI summary", why + "\n\nUnzip the program again to restore them.")
            return False
        self.manager.scan_llm()
        model = self.manager.llm_choice(self.settings.get("summary.model"))
        if model is None:
            self.summary_view.set_state("no_model")
            if not auto and QMessageBox.question(self, "AI summary", "No summary model is installed (or the chosen "
                                                 "one is not). Open Options > AI Summary to download one?") \
                    == QMessageBox.Yes:
                self.options(SUMMARY_TAB)
            return False
        path = self.manager.llm_file(model)
        if not path:
            self.summary_view.set_state("failed", f"The file of {model.name} was not found in {model.folder}.")
            return False
        if self.summary and self.summary.get("text") and not auto and (self.summary_modified or
                                                                        self.summary.get("edited")):
            if QMessageBox.question(self, "AI summary", "Write the summary again? Your edits to the current summary "
                                    "are replaced.") != QMessageBox.Yes:
                return False
        opts = self._summary_options(model)
        ctx = self.summary_context(model)
        threads = int(self.settings.get("summary.threads")) or int(self.settings.get("transcription.threads")) or 0
        total_gb = ram_gb()[0]
        if total_gb < 12:
            self.worker.unload()  # free the speech model's memory for the language model
        job = {"model_path": path, "model_name": model.name, "context": ctx, "threads": threads, "blocks": blocks,
               "options": opts, "keep_loaded": bool(self.settings.get("summary.keep_loaded")),
               "background": bool(self.settings.get("summary.background") or
                                  self.settings.get("general.background_priority")),
               "gpu": bool(system.IS_MAC and self.settings.get("summary.gpu"))}
        script = summ.script_for_output(opts["lang"], self.settings.get("transcription.script_yue"),
                                        self.settings.get("transcription.script_zh"))
        self.sjob = {"t0": time.perf_counter(), "model": {"id": model.key, "name": model.name}, "opts": opts,
                     "qitem": qitem, "path": (self.info or {}).get("path"), "stage": "Starting", "frac": 0.0,
                     "script": script, "context": ctx, "discard": False}
        if self.tabs.indexOf(self.summary_view) >= 0 and self.tabs.currentWidget() is not self.summary_view:
            self.tabs.setTabText(self.tabs.indexOf(self.summary_view), "AI summary \u2022")
        self.summary_view.set_text("", running=True)
        self.summary_view.set_state("running", f"Starting {model.name}…",
                                    footer=f"{model.name} · context {ctx:,} tokens · on this computer")
        self.summary_view.set_progress(0)
        if self.settings.get("general.keep_awake"):
            system.keep_awake(True)
        self.sworker.submit(job)
        log.info("summary started: %s with %s (context %d)", os.path.basename(opts["file"]), model.name, ctx)
        if not self.job:
            self.stage(f"AI summary: starting {model.name}…")
        self.update_actions()
        return True

    def stop_summary(self):
        if self.sjob:
            self.sworker.cancel()
            self.summary_view.set_busy_label("Stopping…")

    def confirm_stop_summary(self):
        """Before opening another file or starting again: an AI summary being written is stopped (after asking)."""
        if not self.sjob:
            return True
        if QMessageBox.question(self, "AI summary", "An AI summary is being written for this transcript. Stop it?") \
                != QMessageBox.Yes:
            return False
        self.sjob["discard"] = True
        self.sworker.cancel()
        self._summary_end()
        self.summary_view.clear()
        return True

    def _summary_event(self, ev):
        kind = ev[0]
        sj = self.sjob
        if kind == "stage":
            sj["stage"] = ev[1]
            self.summary_view.set_busy_label(f"{ev[1]}…")
            if not self.job:
                self.stage(f"AI summary: {ev[1]}…")
        elif kind == "progress":
            sj["frac"] = ev[1]
            self.summary_view.set_progress(ev[1])
            if not self.job:
                self.progress.setVisible(True)
                self.progress.setValue(int(ev[1] * 1000))
        elif kind == "text":
            self.summary_view.append_text(ev[1])
        elif kind == "model":
            sj["context"] = ev[1].get("context", sj["context"])
            if system.IS_MAC and self.settings.get("summary.gpu") and ev[1].get("device_note"):
                self.cleanup_log.append(f"AI summary on the processor: {ev[1]['device_note']}")
        elif kind == "done":
            self._summary_done(ev[1], ev[2])
        elif kind == "cancelled":
            self._summary_cancelled()
        elif kind == "error":
            self._summary_failed(ev[1])

    def _summary_end(self):
        sj = self.sjob
        self.sjob = None
        if not self.job:
            self.progress.setVisible(False)
            system.keep_awake(False)
        self.update_actions()
        return sj

    def _queue_after_summary(self, sj):
        q = sj.get("qitem") if sj else None
        if not q:
            return
        q["status"] = "Done · little speech found" if q.get("error") else "Done"
        self._queue_status(q)
        if not self.stop_all:
            QTimer.singleShot(200, self._next_in_queue)
        elif self.queue_totals:
            self.stats_label.setText(stats.queue_line(self.queue_totals))

    def _summary_done(self, text, st):
        sj = self._summary_end()
        if sj["discard"]:
            return
        text = summ.clean_output(text)
        if sj["script"]:
            text = postproc.convert_script(text, sj["script"])
        o = sj["opts"]
        if o.get("spelling"):  # the model may not follow the spelling it was asked for
            text, ch = postproc.respell(text, o["spelling"], postproc.vocabulary_terms(
                self.settings, (self.job_meta or {}).get("language")))
            if ch:
                self.cleanup_log.append(f"AI summary, English spelling {spelling.NAMES[o['spelling']]}: changed "
                                        f"{sum(ch.values())}: {spelling.summary_line(ch)}")
        self.summary = {"text": text, "model": sj["model"], "language": o["lang"], "length": o["length"],
                        "sections": o["sections"], "times": o["times"], "temperature": o["temperature"],
                        "created": datetime.datetime.now().isoformat(timespec="seconds"), "stats": st,
                        "edited": False, "file": (self.summary or {}).get("file")}
        self.summary_modified = False
        self._show_summary()
        log.info("summary done: %s", summ.stats_line(st, sj["model"]["name"]))
        saved = self._autosave_summary()
        self.update_raw()
        self.notify(f"{os.path.basename(sj['path'] or '')}: AI summary ready")
        if not self.job:
            self.stage("AI summary written" + (f" · saved to {os.path.dirname(saved)}" if saved else "")
                       + " · see the AI summary tab")
        if st.get("truncated"):
            self.status_msg("The summary reached its length limit and may be cut short. Options > AI Summary > "
                            "Longest summary raises it.")
        self._queue_after_summary(sj)
        self.update_title()

    def _summary_cancelled(self):
        sj = self._summary_end()
        if sj["discard"]:
            return
        partial = self.summary_view.text().strip()
        if partial:
            self.summary = {"text": partial, "model": sj["model"], "language": sj["opts"]["lang"],
                            "length": sj["opts"]["length"], "created": datetime.datetime.now().isoformat(timespec="seconds"),
                            "stats": {}, "edited": False, "partial": True}
        self.summary_view.set_text(partial)
        self.summary_view.set_state("stopped" if partial else "empty", "Stopped." + (
            " The text written so far is shown; Write again starts over." if partial else ""))
        if not self.job:
            self.stage("AI summary stopped")
        self._queue_after_summary(sj)

    def _summary_failed(self, message):
        sj = self._summary_end()
        if sj and sj["discard"]:
            return
        log.error("summary failed: %s", message)
        self.summary_view.set_text(self.summary_view.text())
        self.summary_view.set_state("failed", f"The summary could not be written: {message}")
        if not self.job:
            self.stage(f"AI summary failed: {message}")
        q = sj.get("qitem") if sj else None
        if not q:
            QMessageBox.warning(self, "AI summary", f"The summary could not be written:\n\n{message}\n\n"
                                "The transcript is not affected.")
        self._queue_after_summary(sj)

    def _show_summary(self):
        sm = self.summary
        if not sm or not sm.get("text"):
            self.summary_view.clear()
            return
        self.summary_view.set_text(sm["text"])
        name = (sm.get("model") or {}).get("name", "")
        foot = summ.stats_line(sm.get("stats") or {}, name) or name
        when = (sm.get("created") or "").replace("T", " ")[:16]
        self.summary_view.set_state("stopped" if sm.get("partial") else "done",
                                    f"Written by {name} on this computer" + (f" · {when}" if when else "")
                                    + (" · edited" if sm.get("edited") else ""),
                                    footer=(foot + " · " if foot else "") + "Check the summary against the transcript: "
                                    "small language models can get details wrong. Click a time to hear that part.")

    def _summary_for_session(self):
        if not self.summary:
            return None
        sm = dict(self.summary)
        if self.summary_view.b_edit.isChecked() or self.summary_modified:
            sm["text"] = self.summary_view.text()
        return sm

    def _summary_edited(self):
        if self.summary is not None:
            self.summary_modified = True
            self.summary["edited"] = True
            self.update_title()

    def _summary_edit_toggled(self, on):
        if not on and self.summary is not None:
            self.summary["text"] = self.summary_view.text()
            if self.summary_modified:
                self._show_summary()
        self.update_actions()

    def _summary_meta(self):
        meta = self.meta()
        sm = self.summary or {}
        meta["summary_model"] = (sm.get("model") or {}).get("name", "a language model")
        meta["summary_date"] = (sm.get("created") or "").replace("T", " ")[:16]
        return meta

    def _autosave_summary(self):
        """With auto-save on, the summary is saved as {name}_summary.md next to the transcript (and in its session)."""
        if not self.summary or self.settings.get("output.autosave") == "off" or not self.segments:
            return None
        folder = os.path.dirname(self.session_path) if self.session_path else self.output_dir()
        if not folder:
            return None
        path = None
        try:
            if self.settings.get("summary.save_file"):
                old = self.summary.get("file")
                base = exporters.base_name(self.meta(), self.settings.get("output.pattern")) + exporters.SUMMARY_SUFFIX
                path = old if old and os.path.dirname(old) == folder and os.path.basename(old).startswith(base) \
                    else os.path.join(folder, base + ".md")
                if path != old and os.path.exists(path) and self.settings.get("output.if_exists") != "overwrite":
                    path = exporters.unique(path, "number")
                os.makedirs(folder, exist_ok=True)
                exporters.write_summary("md", path, self.summary["text"], self._summary_meta(), self.settings)
                self.summary["file"] = path
            if self.session_path and os.path.isfile(self.session_path):
                self._write_session(self.session_path)
        except Exception as ex:
            log.exception("summary save failed")
            self.status_msg(f"The summary could not be saved: {ex}")
            return None
        return path or self.session_path

    def copy_summary(self):
        text = self.summary_view.text()
        if not text.strip():
            return
        md = QMimeData()
        md.setText(summ.to_plain(text))
        md.setHtml(to_html(text))
        QApplication.clipboard().setMimeData(md)
        self.status_msg("AI summary copied to the clipboard.")

    def save_summary_as(self):
        text = self.summary_view.text()
        if not text.strip():
            return
        base = exporters.base_name(self.meta(), self.settings.get("output.pattern")) + exporters.SUMMARY_SUFFIX
        start = os.path.join(self.output_dir() or self.settings.output_folder(), base + ".md")
        p, flt = QFileDialog.getSaveFileName(self, "Save AI Summary As", start,
                                             "Markdown (*.md);;Plain text (*.txt);;Word (*.docx)")
        if not p:
            return
        ext = os.path.splitext(p)[1].lower().lstrip(".")
        if ext not in exporters.SUMMARY_FORMATS:
            ext = "txt" if "txt" in flt else "docx" if "docx" in flt else "md"
            p += "." + ext
        try:
            if self.summary is not None:
                self.summary["text"] = text
            exporters.write_summary(ext, p, text, self._summary_meta(), self.settings)
        except Exception as ex:
            QMessageBox.warning(self, "Save AI Summary", str(ex))
            return
        self.status_msg(f"Saved {p}")

    def copy_transcript(self):
        """Plain text with times and HTML."""
        blocks = self.editor.blocks()
        if not blocks:
            return
        style = self.settings.get("output.time_format")
        meta = {"speakers": self.speaker_names() if self.settings.get("speakers.in_exports") else {}}
        lines = [tc.file_note(b["gap"]) if exporters.is_gap(b) else  # 2.4.1: with the speaker's name, as exports
                 exporters.speaker_label(b, meta, self.settings) + b["text"] for b in blocks]
        text = "\r\n\r\n".join(f"[{exporters.fmt_time(b['start'], style)}] {t}" for b, t in zip(blocks, lines))
        htm = "".join(f"<p><b>[{exporters.fmt_time(b['start'], style)}]</b> {html.escape(t)}</p>"
                      for b, t in zip(blocks, lines))
        md = QMimeData()
        md.setText(text)
        md.setHtml(htm)
        QApplication.clipboard().setMimeData(md)
        self.status_msg("Transcript copied to the clipboard.")

    # ================================================================== edit menu
    def find_dialog(self, replace):
        self.tabs.setCurrentIndex(0)
        if self.find_dlg:
            self.find_dlg.close()
        self.find_dlg = FindReplaceDialog(self, self.editor, replace)
        self.find_dlg.show()

    def find_next(self):
        if self.find_dlg and self.find_dlg.find_edit.text():
            self.find_dlg.find_next()
        else:
            self.find_dialog(False)

    def add_selection_to_vocab(self):
        sel = self.editor.textCursor().selectedText().strip()
        if not sel:
            QMessageBox.information(self, "Vocabulary", "Select the misheard words in the transcript first.")
            return
        self.options(2, vocab_heard=sel)

    def apply_vocab(self):
        blocks = self.editor.blocks()
        if not blocks:
            return
        _, reps = self.settings.vocabulary((getattr(self, "job_meta", {}) or {}).get("language"))
        total = {}
        for b in blocks:
            if exporters.is_gap(b):
                continue
            script = postproc.script_for(b.get("lang") or (self.job_meta or {}).get("language"), self.settings)
            b["text"], lg = postproc.apply_replacements(b["text"], reps, script)
            for h, c, n in lg:
                total[(h, c)] = total.get((h, c), 0) + n
        for seg in self.segments:  # keep the per-segment formats in step
            script = postproc.script_for(seg.get("lang") or (self.job_meta or {}).get("language"), self.settings)
            seg["text"], _ = postproc.apply_replacements(seg["text"], reps, script)
        for p in getattr(self, "shown_blocks", []) or []:
            script = postproc.script_for(p.get("lang") or (self.job_meta or {}).get("language"), self.settings)
            p["text"], _ = postproc.apply_replacements(p["text"], reps, script)
        cur = self.editor.verticalScrollBar().value()
        self.show_blocks(blocks)
        self.editor.document().setModified(True)
        self.editor.verticalScrollBar().setValue(cur)
        lines = [f"Replaced '{h}' → '{c}' ×{n}" for (h, c), n in total.items()]
        self.cleanup_log += lines
        self.update_title()
        self.status_msg("; ".join(lines) if lines else "No replacement matched.")

    def _is_english(self, item):
        lang = item.get("lang") or (self.job_meta or {}).get("language")
        return lang == "en" or (lang in (None, "", "auto") and not postproc.has_cjk(item.get("text") or ""))

    def change_spelling(self, variant=None):
        """Edit > Change English Spelling: the English text of the open transcript in another spelling (the AI
        summary too, if there is one). The setting in Options is not changed."""
        blocks = self.editor.blocks()
        if not blocks:
            return
        if variant is None:
            current, _ = postproc.english_spelling(self.settings)
            items = [f"{name} ({spelling.EXAMPLES[v]})" for v, name in spelling.VARIANTS]
            keys = [v for v, _ in spelling.VARIANTS]
            item, ok = QInputDialog.getItem(
                self, "Change English Spelling", "Spell the English words of this transcript in:", items,
                keys.index(current) if current in keys else 1, False)
            if not ok:
                return
            variant = keys[items.index(item)]
        if postproc.spelling_words(variant) is None:
            QMessageBox.warning(self, "Change English Spelling", "The spelling table of the program cannot be read, "
                                "so the text was not changed. Reinstalling the program restores it.")
            return
        lang = (self.job_meta or {}).get("language")
        protect = postproc.vocabulary_terms(self.settings, lang)
        total = Counter()
        english = [b for b in blocks if self._is_english(b) and not exporters.is_gap(b)]
        for b in english:
            b["text"], ch = postproc.respell(b["text"], variant, protect)
            total.update(ch)
        for seg in self.segments:  # keep the per-segment formats in step
            if self._is_english(seg):
                seg["text"], _ = postproc.respell(seg["text"], variant, protect)
        for p in getattr(self, "shown_blocks", []) or []:
            if self._is_english(p):
                p["text"], _ = postproc.respell(p["text"], variant, protect)
        name = spelling.NAMES[variant]
        sm = 0
        if self.summary and self.summary_view.b_edit.isChecked():
            self.summary["text"] = self.summary_view.text()  # keep edits being made
        if self.summary and self.summary.get("text") and self.summary.get("language") == "en":
            self.summary["text"], ch = postproc.respell(self.summary["text"], variant, protect)
            sm = sum(ch.values())
            if sm:
                self.summary["edited"] = True
                self.summary_modified = True
                self._show_summary()
        if not english:
            self.status_msg("This transcript has no English text, so nothing was changed.")
            return
        if total:
            cur = self.editor.verticalScrollBar().value()
            self.show_blocks(blocks)
            self.editor.document().setModified(True)
            self.editor.verticalScrollBar().setValue(cur)
        n = sum(total.values())
        line = (f"English spelling changed to {name} (Edit menu): {n} word{'s' if n != 1 else ''}"
                + (f": {spelling.summary_line(total)}" if total else "") + (f"; {sm} in the AI summary" if sm else ""))
        self.cleanup_log.append(line)
        self.update_raw()
        self.update_title()
        self.status_msg(line if (total or sm) else f"The English text already follows {name} spelling.")

    def go_to_time(self):
        text, ok = QInputDialog.getText(self, "Go to Time", "Time (hh:mm:ss or mm:ss):")
        if not ok:
            return
        t = parse_time(text)
        if t is None:
            return
        self.editor.go_to_time(t)
        self.player.seek(t)
        self._update_pos()

    # ================================================================== player
    def play_pause(self):
        if not self.info:
            return
        self.player.toggle()

    def play_from(self, t):
        if self.info:
            self.player.play(t)

    def skip(self, d):
        if self.info:
            self.player.skip(d)
            self._update_pos()

    def set_playback_speed(self, v):
        v = float(v)
        self.settings.set("general.playback_speed", v)
        self._save_settings()
        self.player.set_options(speed=v)
        self.speed_combo.blockSignals(True)
        self.speed_combo.setCurrentIndex(max(0, self.speed_combo.findData(v)))
        self.speed_combo.blockSignals(False)
        for a in self.pspeed_group.actions():
            a.setChecked(abs(a.data() - v) < 1e-3)

    def replay_sentence(self):
        """F6: play the current sentence again (pressed early in a sentence, the one before)."""
        if not self.info:
            return
        sents = self.editor.sentences()
        if not sents:
            self.player.play(max(0.0, self.player.position() - 3))
            return
        if self.player.playing:
            t = self.player.position()
            cur = self.editor.sentence_at_time(t, sents)
            if cur is not None and t - cur["start"] < 0.8:
                i = next(k for k, x in enumerate(sents) if x is cur)
                cur = sents[i - 1] if i > 0 else cur
        else:
            cur = self.editor.sentence_at_cursor() or self.editor.sentence_at_time(self.player.position(), sents)
        if cur is not None:
            self.player.play(cur["start"])
            self._update_pos()

    def unsure_line(self, step):
        """F7 / F8: previous / next line Whisper was unsure about (amber) or "Not transcribed" line (blue, 2.3.2);
        selects it and plays it."""
        sents = self.editor.sentences()
        flagged = [x for x in sents if x["flag"] in ("check", "gap")]
        if not flagged:
            self.status_msg("No unsure lines or gaps. Only Whisper marks lines it was unsure about (amber); the "
                            "transcript check marks stretches without text (Not transcribed).")
            return
        if self.player.playing:
            here = self.editor.sentence_at_time(self.player.position(), sents)
        else:
            here = self.editor.sentence_at_cursor()
        ref = here["start"] if here else -1.0
        if step > 0:
            target = next((x for x in flagged if x["start"] > ref + 0.05), None)
        else:
            target = next((x for x in reversed(flagged) if x["start"] < ref - 0.05), None)
        if target is None:
            self.status_msg("No more unsure lines or gaps " + ("after" if step > 0 else "before") + " this point.")
            return
        self.tabs.setCurrentIndex(0)
        self.editor.select_sentence(target)
        self.editor.setFocus()
        k = next(i for i, x in enumerate(flagged) if x is target) + 1
        if target["flag"] == "gap":
            self.status_msg(f"Gap {k} of {len(flagged)} at {media.fmt_clock(target['start'])} - listen, then type what "
                            "you hear in place of the line, or Ctrl+Shift+U uses another model's text. F8 goes to the "
                            "next.")
        else:
            self.status_msg(f"Unsure line {k} of {len(flagged)} at {media.fmt_clock(target['start'])} - correct it, "
                            "F6 plays it again, F8 goes to the next.")
        if self.info:
            self.player.play(target["start"])

    def names_from_documents(self):
        """Edit > Add Names from Documents: names from an agenda, attendee list or e-mail become hotwords."""
        from ..names import FILE_FILTER
        from .namesdlg import NamesDialog
        files, _ = QFileDialog.getOpenFileNames(self, "Documents with names", "", FILE_FILTER)
        if not files:
            return
        sets = self.settings.get("vocabulary.sets") or {"Default": {"scope": "all", "hotwords": [], "replacements": []}}
        dlg = NamesDialog(self, sets, self.settings.get("vocabulary.active"), files)
        if not dlg.exec():
            return
        self.settings.set("vocabulary.sets", dlg.apply_to(sets))
        if dlg.make_active.isChecked():
            self.settings.set("vocabulary.active", dlg.result_set)
        self._save_settings()
        self.status_msg(f"Added {len(dlg.result_names)} names to the vocabulary set '{dlg.result_set}'"
                        + (", which is now used for transcription." if dlg.make_active.isChecked() else "."))

    def _slider_seek(self):
        self._dragging = False
        if self.info and self.info["duration"]:
            self.player.seek(self.slider.value() / 1000 * self.info["duration"])

    def _player_state(self, playing):
        self.play_btn.setIcon(self.style().standardIcon(QStyle.SP_MediaPause if playing else QStyle.SP_MediaPlay))

    def _update_pos(self):
        dur = self.info["duration"] if self.info else 0
        pos = self.player.position() if self.info else 0
        self.pos_label.setText(f"{media.fmt_clock(pos)} / {media.fmt_clock(dur)}")
        if not self._dragging and dur:
            self.slider.blockSignals(True)
            self.slider.setValue(int(pos / dur * 1000))
            self.slider.blockSignals(False)
        for w in (self.play_btn, self.back_btn, self.fwd_btn, self.slider):
            w.setEnabled(bool(self.info))
        # proofreading: highlight the sentence being played and keep it in view
        if self.settings.get("general.follow_playback") and self.info:
            if self.player.playing or (self._last_hl is not None and abs(pos - self._last_hl) > 0.05):
                self.editor.highlight_time(pos, follow=self.player.playing)
                self._last_hl = pos
        elif self._last_hl is not None:
            self.editor.clear_highlight()
            self._last_hl = None

    # ================================================================== window state
    def update_title(self):
        name = os.path.basename(self.info["path"]) if self.info else ""
        mod = "*" if self.editor.document().isModified() or self.summary_modified else ""
        pct = ""
        if self.job and self.job["info"]["duration"]:
            pct = f" [{min(100, int(self.job['done_s'] / self.job['info']['duration'] * 100))}%]"
        self.setWindowTitle((f"{name}{mod} - " if name else "") + APP_TITLE + pct)

    def update_actions(self):
        running = bool(self.job)
        has_text = bool(self.editor.toPlainText().strip())
        self.a_stop.setEnabled(running)
        self.a_go.setEnabled(not running)
        for a in (self.a_export, self.a_copy_tr, self.a_save, self.a_save_as, self.a_apply_vocab, self.a_spelling):
            a.setEnabled(has_text and not running)
        self.a_props.setEnabled(bool(self.info))
        self.a_restart.setEnabled(bool(self.info) and not running)
        for a in (self.a_replay, self.a_prev_unsure, self.a_next_unsure):
            a.setEnabled(has_text)
        for a in (self.a_use_gap, self.a_dismiss_gap):
            a.setEnabled(has_text and not running and bool((self.coverage or {}).get("gaps")))
        self.a_close.setEnabled(bool(self.info) and not running)
        raw = self.tabs.currentIndex() == 1 or (self.tabs.currentWidget() is self.summary_view and
                                                not self.summary_view.b_edit.isChecked())
        for a in (self.a_cut, self.a_paste, self.a_undo, self.a_redo):
            a.setEnabled(not raw and not running)
        on = bool(self.settings.get("summary.enabled"))
        self.a_sum_go.setEnabled(on and has_text and not running and not self.sjob)
        self.a_sum_stop.setEnabled(bool(self.sjob))
        sp = bool(self.spjob)
        self.a_spk_go.setEnabled(bool(self.segments) and bool(self.info) and not running and not sp)
        self.a_spk_stop.setEnabled(sp)
        for a in (self.a_spk_clear, self.a_rename_spk, self.a_merge_spk):
            a.setEnabled(bool(self.speakers) and not running and not sp)
        self.a_change_spk.setEnabled(has_text and not running and not sp)
        mkey = self.settings.get("transcription.model")
        m = self.manager.find(mkey) if mkey != "auto" else None
        self.speed_menu.setEnabled(m is None or m.kind == "whisper")
        self.go_btn.setEnabled(True)

    def status_msg(self, text):
        self.stage_label.setText(text)
        log.info("status: %s", text)

    def notify(self, text):
        """A Windows notification when the window is minimised."""
        if not self.settings.get("general.notify") or not (self.isMinimized() or not self.isActiveWindow()):
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            QApplication.alert(self)
            return
        if self.tray is None:
            self.tray = QSystemTrayIcon(self.windowIcon(), self)
            self.tray.activated.connect(lambda *_: (self.showNormal(), self.activateWindow()))
        self.tray.show()
        self.tray.showMessage(APP_TITLE, text, self.windowIcon(), 8000)
        QApplication.alert(self)

    def first_run(self):
        rec = self.manager.recommended()
        size = sum(self.manager.by_id[c]["size"] for c in rec)
        names = " + ".join(self.manager.by_id[c]["name"] for c in rec)
        extra = [c for c in self.manager.recommended_cantonese_mandarin() if c not in rec]
        extra_text = ""
        if extra:
            extra_text = (f"I also transcribe Cantonese or Mandarin: add "
                          f"{' + '.join(self.manager.by_id[c]['name'] for c in extra)} "
                          f"({human_size(sum(self.manager.by_id[c]['size'] for c in extra))})")
        dlg = FirstRunDialog(self, human_size(size), names, extra_text)
        dlg.exec()
        self.settings.set("general.first_run_done", True)
        self._save_settings()
        if dlg.choice == "download":
            if self.settings.get("advanced.offline"):
                self._set_quick("advanced.offline", False)
            opt = OptionsDialog(self, self.settings, self.manager, 1)
            opt.applied.connect(self._options_applied)
            cm = dlg.wants_cantonese_mandarin()
            QTimer.singleShot(100, lambda: opt.trans.download_recommended(cm))
            opt.exec()
            self.refresh_models()
            self.update_actions()
        elif dlg.choice == "folder":
            d = QFileDialog.getExistingDirectory(self, "Folder where you keep models (for example the version 2.0 "
                                                       "program folder)")
            if d:
                self.add_location_with_notes(d)

    def add_location_with_notes(self, d):
        """Version 2.0 folders: local_whisper* are used; FunASR folders are skipped with a note."""
        try:
            found = self.manager.add_location(d)
        except Exception as ex:
            QMessageBox.warning(self, "Add models", str(ex))
            return
        self._save_settings()
        self.refresh_models()
        names = []
        try:
            names = [n.lower() for n in os.listdir(d)]
        except OSError:
            pass
        note = ""
        if "local_stt" in names or "local_vad" in names:
            note = ("\n\nThe FunASR folders (local_stt, local_vad) were skipped: this version runs SenseVoiceSmall "
                    "through sherpa-onnx, which needs the int8 ONNX download (240 MB) in Options > Transcription.")
        msg = (f"Found {len(found)} model folder(s) in {d}." if found else
               f"No model was found in {d} or its subfolders.") + note
        QMessageBox.information(self, "Add models", msg)
        self.update_go_label()

    def check_updates(self):
        QMessageBox.information(self, "Check for Updates",
                                f"You are running {APP_NAME} {VERSION}. This build has no update server configured; "
                                "new versions are installed by replacing the program folder.")

    def help_contents(self):
        p = os.path.join(paths.APP_DIR, "docs", "HELP.html")
        if os.path.isfile(p):
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            QMessageBox.information(self, "Help", "HELP.html is missing from the app\\docs folder.")

    def offer_journal(self):
        """A job journal left behind by a crash or power cut: resume it, or show its text."""
        j = system.journal_read(self.settings)
        if not j or not j.get("segments") or not os.path.isfile(j.get("path", "")):
            system.journal_clear(self.settings)
            return
        last = max(float(sg.get("end", 0)) for sg in j["segments"])
        box = QMessageBox(self)
        box.setWindowTitle(APP_TITLE)
        box.setIcon(QMessageBox.Question)
        box.setText(f"The last job on {os.path.basename(j['path'])} did not finish. Its text up to "
                    f"{media.fmt_clock(last)} was saved.")
        b_resume = box.addButton("Resume transcribing", QMessageBox.AcceptRole)
        b_show = box.addButton("Show the text only", QMessageBox.ActionRole)
        box.addButton("Discard", QMessageBox.RejectRole)
        box.exec()
        choice = box.clickedButton()
        if choice in (b_resume, b_show) and self.open_path(j["path"]):
            if int(j.get("track") or 0) < self.track_combo.count():
                self.track_combo.setCurrentIndex(int(j.get("track") or 0))
            self.segments, _ = postproc.clean_segments(j["segments"], self.settings, j.get("language"))
            self.job_meta = {"model": j.get("model") or {}, "language": j.get("language"), "partial": True,
                             "channels": tc.clean_plan(j.get("channels"))}
            self._speakers_from_session({"speakers": j.get("speakers")})   # channel speakers' names (2.4.1)
            self.levels = tc.clean_levels(j.get("levels"))
            self.stats = {"cancelled": True, "stopped_at": last, "language_detected": bool(j.get("language_detected")),
                          "duration": j.get("duration") or (self.info or {}).get("duration", 0)}
            self.raw_lines = [sg.get("raw", "") for sg in j["segments"]]
            self.show_blocks()
            self.editor.document().setModified(True)
            self.update_raw()
            self.update_actions()
            self.update_title()
            self.update_go_label()
            system.journal_clear(self.settings)
            if choice is b_resume and self.resume_point() is not None:
                QTimer.singleShot(0, lambda: self._start(self.info, resume_at=self.resume_point()))
            return
        system.journal_clear(self.settings)

    def closeEvent(self, e):
        if self.sjob and not self.job:
            if QMessageBox.question(self, APP_NAME, "An AI summary is being written. Stop it and close?") \
                    != QMessageBox.Yes:
                e.ignore()
                return
            self.sworker.cancel()
        if self.spjob:
            self.stop_speakers()
        if self.job:
            if QMessageBox.question(self, APP_NAME, "Stop the transcription and close?") != QMessageBox.Yes:
                e.ignore()
                return
            self.worker.cancel()
        elif not self.confirm_unsaved():
            e.ignore()
            return
        self.player.stop()
        for cid in list(self.manager.downloads):
            self.manager.pause_download(cid)
        self.settings.set("general.geometry", bytes(self.saveGeometry().toHex()).decode())
        self._save_settings()
        system.keep_awake(False)
        if self.tray:
            self.tray.hide()
        self.worker.stop()
        self.sworker.stop()
        e.accept()


def apply_theme(theme):
    """Follow Windows, Light, Dark, or a low-glare theme (2.4.2): see sot.ui.theming."""
    theming.apply(theme, QApplication.instance())
