"""Regression tests for the defects fixed in 2.4.2, and the one background-priority setting.

1. The format ticks in Options > Output and File > Export read "Text with times ()": os.path.splitext(".txt") gives
   an empty extension for a name that starts with a dot. The tests read the setting keys and the files written,
   never the text drawn on the ticks.
2. After a job at background priority, every later job stayed at the lower priority until the program restarted:
   the worker and summary processes only ever lowered their priority. The tests checked the flag sent with the job,
   not the process.
3. In a queue with the automatic AI summary, the status line raised NameError ("gap_part"), a name of the calling
   function, when the summary started; found by pyflakes. No test ran a queue with the automatic summary.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from sot.settings import DEFAULTS, GROUPS, Settings  # noqa: E402


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------------ 1. format ticks
def test_format_ticks_show_their_extension_in_options_and_export(tmp_path):
    _app()
    from PySide6.QtWidgets import QCheckBox
    from sot import modellist
    from sot.exporters import FORMATS, format_ext
    from sot.modelmgr import ModelManager
    from sot.ui import options as O
    from sot.ui.dialogs import ExportDialog
    assert [format_ext(e) for _, e in FORMATS.values()] == [".txt", ".txt", ".srt", ".vtt", ".docx", ".md", ".json",
                                                           ".csv"]
    modellist.override_path = lambda: str(tmp_path / "models.json")
    s = Settings(path=str(tmp_path / "settings.json"))
    s.set("transcription.download_folder", str(tmp_path / "dl"))
    dlg = O.OptionsDialog(None, s, ModelManager(s), 3)
    want = [f"{label} ({format_ext(ext)})" for label, ext in FORMATS.values()]
    assert [cb.text() for cb in dlg.output.formats.values()] == want
    exp = ExportDialog(None, s, str(tmp_path))
    texts = [cb.text() for cb in exp.findChildren(QCheckBox) if cb.text().endswith(")") and "(" in cb.text()]
    assert all(t in texts for t in want) and not any(t.endswith("()") for t in texts)
    dlg.close()
    exp.close()


# ------------------------------------------------------------------ 2. one background-priority setting, set per job
class _Kernel:
    def __init__(self):
        self.calls = []

    def GetCurrentProcess(self):
        return 1

    def SetPriorityClass(self, handle, cls):
        self.calls.append(cls)
        return 1


def test_priority_goes_back_to_normal_for_the_next_job_on_windows(monkeypatch):
    import ctypes
    from sot import system, worker
    k = _Kernel()
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"kernel32": k})(), raising=False)
    monkeypatch.setattr(system.os, "name", "nt")
    worker._priority({"background": True})
    worker._priority({})                                   # a normal job after a background one
    worker._priority({"background": True})
    assert k.calls == [system.BELOW_NORMAL_PRIORITY_CLASS, system.NORMAL_PRIORITY_CLASS,
                       system.BELOW_NORMAL_PRIORITY_CLASS]


def test_priority_is_lowered_once_on_a_mac_and_says_it_cannot_go_back(monkeypatch):
    from sot import system
    calls = []
    monkeypatch.setattr(system.os, "nice", lambda n: calls.append(n) or 10)
    monkeypatch.setitem(system._PRIORITY, "below", False)
    assert system.set_job_priority(True) is True and system.set_job_priority(True) is True
    assert calls == [10]                                    # not lowered again and again
    assert system.set_job_priority(False) is False          # cannot be raised without extra rights


def test_the_summary_process_sets_its_priority_for_every_summary():
    src = open(os.path.join(ROOT, "app", "sot", "summaryworker.py"), encoding="utf-8").read()
    assert "set_job_priority(bool(job.get(\"background\")))" in src and "_lower_priority" not in src
    wsrc = open(os.path.join(ROOT, "app", "sot", "worker.py"), encoding="utf-8").read()
    speakers = wsrc[wsrc.index('if job.get("type") == "speakers":'):wsrc.index("emit(\"speakers\", result)")]
    assert "_priority(job)" in speakers                     # speaker identification follows the setting too


def test_one_priority_setting_and_the_old_one_is_carried_over(tmp_path):
    assert "advanced.priority" not in DEFAULTS and "advanced.priority" not in GROUPS["Performance"]
    s = Settings(path=str(tmp_path / "s.json"))
    s.apply_dict({"advanced.priority": "below"})           # a 2.4.1 settings file
    assert s.get("general.background_priority") is True
    s2 = Settings(path=str(tmp_path / "s2.json"))
    s2.apply_dict({"advanced.priority": "normal"})
    assert s2.get("general.background_priority") is False


# ------------------------------------------------------------------ 3. queue with the automatic summary
def test_queue_status_while_the_automatic_summary_is_written(tmp_path):
    _app()
    from PySide6.QtWidgets import QMessageBox
    from sot.modelmgr import ModelManager
    from sot.ui import mainwindow as MW
    from sot.worker import Worker
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
    s = Settings(path=str(tmp_path / "settings.json"))
    for k, v in {"transcription.download_folder": str(tmp_path / "models"), "general.first_run_done": True,
                 "output.autosave": "off", "general.notify": False, "summary.enabled": True, "summary.auto": True}.items():
        s.set(k, v)
    win = MW.MainWindow(s, ModelManager(s), Worker(str(tmp_path / "data")), os.path.join(ROOT, "app", "app.ico"))
    win.start_summary = lambda auto=False, qitem=None: True
    win._open_gaps = lambda: 2
    q = {"path": "/x/a.wav", "status": "Done"}
    win._queue_status = lambda item: None
    win._after_transcript(q, None)
    assert q["status"] == "Done · 2 gaps · writing summary"
    win.close()
