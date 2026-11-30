"""Recognition runs in a separate worker process so the window never freezes.

The worker stays alive between files so the loaded model is kept.
Main -> worker: ("job", dict) / ("quit",).   Cancel: a shared Event.
  A job dict with "type": "gaps" (2.3.2) asks another model to listen to the gaps the transcript check found.
Worker -> main: ("stage", text), ("progress", done_s, total_s), ("model", info), ("segment", seg),
                ("raw", line), ("block_gain", db), ("done", stats), ("error", message),
                2.3.2: ("channels", plan), ("levels", key, start_s, packed levels), ("suggest", gap id, result).
A job with "type": "speakers" (version 2.4.0) identifies speakers instead (sot.diarize) and ends with
("speakers", result) before ("done", stats)."""
import logging
import multiprocessing as mp
import os
import queue
import time
import traceback

BLOCK_S = 1800.0  # long files are decoded and transcribed in 30-minute blocks
SLICE_S = 300.0   # each channel a speaker: the channels take turns every ~5 minutes, so text arrives in time order
LANGS = ("en", "fr", "yue", "zh")


def worker_main(cmd_q, evt_q, cancel, data_folder):
    from . import paths
    paths.setup_logging(data_folder)
    paths.offline_env()
    log = logging.getLogger("worker")
    engines = {}

    def emit(*msg):
        evt_q.put(msg)

    while True:
        msg = cmd_q.get()
        if msg[0] == "quit":
            break
        if msg[0] == "unload":
            engines.clear()
            continue
        if msg[0] != "job":
            continue
        job = msg[1]
        cancel.clear()
        try:
            if job.get("type") == "speakers":
                from . import diarize
                _priority(job)  # 2.4.2: speaker identification follows the background-priority setting too
                engines.clear()  # free the speech model's memory first
                result = diarize.run(job, emit, cancel)
                emit("speakers", result)
                emit("done", {"speakers": True, "cancelled": bool(result.get("cancelled"))})
                continue
            stats = run_gaps(job, engines, emit, cancel) if job.get("type") == "gaps" else \
                run_job(job, engines, emit, cancel)
            emit("done", stats)
        except Exception as ex:
            log.error("job failed: %s", traceback.format_exc())
            emit("error", f"{type(ex).__name__}: {ex}")
        if not job.get("keep_loaded", True):
            engines.clear()


def _engine(engines, model, threads, compute, language="auto"):
    from .engines import make_engine
    key = (model["kind"], model["folder"], threads, compute)
    if key in engines:
        return engines[key], 0.0
    if len(engines) >= 2:  # keep at most the detector and one recogniser
        engines.clear()
    t0 = time.perf_counter()
    eng = make_engine(model["kind"])
    if model["kind"] == "whisper":
        eng.load(model["folder"], threads, compute)
    else:
        eng.load(model["folder"], threads, language=language)
    engines[key] = eng
    return eng, time.perf_counter() - t0


def _priority(job):
    """Below normal for a background job, normal otherwise, set again for every job (2.4.2: a later job without
    background priority used to stay at the lower priority until the program restarted)."""
    from . import system
    system.set_job_priority(bool(job.get("background")))


def channel_plan(job, s, emit):
    """Which channels to decode (2.3.2): each channel a speaker, and duplicate channels (sot.channels)."""
    from . import channels as chmod, media
    mode = s.get("advanced.stereo")
    n = int(job.get("channels_n") or 0)
    dedupe = bool(s.get("advanced.dedupe_channels"))
    if n < 2 or mode not in ("split", "average") or (mode == "average" and not dedupe):
        return chmod.plan(n, {}, mode, False)
    emit("stage", "Comparing channels")
    try:
        excerpts = [media.decode_channels(job["path"], job["track"], n, a, d)
                    for a, d in chmod.excerpt_times(job["duration"])]
        pairs = chmod.analyse(excerpts)
    except Exception as ex:  # the comparison is a help, never a reason to stop
        logging.getLogger("worker").warning("channel comparison failed: %s", ex)
        pairs = {}
    return chmod.plan(n, pairs, mode, dedupe)


def run_job(job, engines, emit, cancel):
    from . import audioproc, media, transcript_check as tc
    from .settings import Settings
    s = Settings(values=job["settings"])
    _priority(job)
    threads = int(s.get("transcription.threads")) or (os.cpu_count() or 4)
    compute = s.get("advanced.compute_type")
    total = float(job["duration"]) or 0.0
    start_at = max(0.0, float(job.get("start_at") or 0.0))  # resume: carry on from here
    stats = {"read_s": 0.0, "lid_s": 0.0, "load_s": 0.0, "recog_s": 0.0, "speech_s": 0.0,
             "speech_tokens": 0, "text_tokens": 0, "out_tokens": 0, "gain_db": 0.0, "threads": threads}
    plan = job.get("channels")  # a resumed job keeps the channels of its first run
    if not plan:
        plan = channel_plan(job, s, emit)
        emit("channels", plan)
    split = plan.get("mode") == "split"
    if split:
        sources = [(str(c), [c]) for c in plan["use"]]
    elif plan.get("mode") == "one":
        sources = [("mix", [plan["channel"]])]
    elif plan.get("mode") == "mix":
        sources = [("mix", list(plan["use"]))]
    else:
        sources = [("mix", None)]
    labels = plan.get("labels") or {}
    check = bool(s.get("advanced.coverage_check"))
    if split and not s.get("advanced.word_timestamps"):
        # Each channel is silent while the other person talks. Whisper can join the words after such a silence to
        # the line before it, which puts a later turn before the other person's reply; with word times the line is
        # split at the silence (engines.split_at_silences).
        s.set("advanced.word_timestamps", True)
        emit("raw", "Word timestamps on for this job (each channel a speaker): a sentence after a long silence "
                    "starts its own line")

    def read_block(start):
        """{source key: audio} of one block; the loudness of each goes to the window for the transcript check."""
        emit("stage", "Reading audio")
        out = {}
        for key, sel in sources:
            t0 = time.perf_counter()
            a = media.decode(job["path"], job["track"], start, BLOCK_S if total - start > BLOCK_S else None,
                             s.get("advanced.stereo"), s.get("advanced.noise_reduction"), channels=sel)
            stats["read_s"] += time.perf_counter() - t0
            if s.get("advanced.normalise"):
                a, g = audioproc.boost_quiet_audio(a, float(s.get("advanced.target_dbfs")),
                                                   float(s.get("advanced.max_gain_db")))
                stats["gain_db"] = max(stats["gain_db"], g)
            if check:
                emit("levels", key, start, tc.pack(tc.levels_of(a)))
            out[key] = a
        return out

    if start_at:
        stats["resumed_from"] = start_at
        emit("raw", f"--- Resumed at {media.fmt_clock(start_at)} ---")
    if s.get("advanced.noise_reduction") not in (None, "off"):
        emit("raw", f"Noise reduction: {s.get('advanced.noise_reduction')} "
                    f"({', '.join(media.noise_filters(s.get('advanced.noise_reduction')))})")
    audios = read_block(start_at)
    if cancel.is_set():
        stats.update({"cancelled": True, "stopped_at": start_at, "model": job.get("model")})
        return stats
    language = job["language"]
    model = job.get("model")
    if language == "auto":
        lid = job.get("lid")
        if lid:
            emit("stage", "Detecting language")
            t0 = time.perf_counter()
            eng, load_s = _engine(engines, lid, threads, compute)
            first = max(audios.values(), key=lambda a: float(audioproc.frame_db(a[: 900 * 16000]).mean()))
            lang, prob = eng.detect_language(first[: 900 * 16000], s)
            stats["lid_s"] = time.perf_counter() - t0
            stats["load_s"] += load_s
            language = lang or "en"
            stats["language_prob"] = prob
            emit("raw", f"Language check with {lid['name']}: {language} ({prob:.0%})")
        else:
            language = "en"
    stats["language"] = language
    if not model:
        cands = job["candidates"].get(language if language in LANGS else "en") or []
        if not cands:
            cands = [m for ms in job["candidates"].values() for m in ms]
        if not cands:
            raise RuntimeError("No installed model can transcribe this language. Open Options > Transcription.")
        model = cands[0]
    lang_for_model = language if language in LANGS else None
    if lang_for_model and model.get("languages") and lang_for_model not in model["languages"]:
        lang_for_model = None  # the chosen model cannot take this language: let it detect on its own
    emit("model", {"model": model, "language": language})
    emit("stage", "Loading model")
    eng, load_s = _engine(engines, model, threads, compute, lang_for_model or "auto")
    stats["load_s"] += load_s
    eng.reset_stats()
    scope = job.get("hotwords_scope", "all")
    hotwords = job.get("hotwords", []) if model["kind"] == "whisper" and scope in ("all", language) else []
    last = [0.0]
    latest = [start_at]

    def progress(t):
        latest[0] = max(latest[0], t)
        now = time.perf_counter()
        if now - last[0] > 0.4:
            last[0] = now
            emit("progress", latest[0], total, {k: eng.stats.get(k, 0) for k in ("speech_tokens", "text_tokens", "out_tokens")})

    start = start_at
    while True:
        emit("stage", "Transcribing")
        if not split:
            for seg in eng.transcribe(audios["mix"], start, lang_for_model, s, hotwords, cancel, progress):
                emit("segment", seg)
            if cancel.is_set():
                stats["stopped_at"] = latest[0]
                break
        else:
            stopped = _split_block(eng, audios, start, plan, labels, lang_for_model, s, hotwords, cancel,
                                   progress, emit)
            if stopped is not None:
                stats["stopped_at"] = stopped
                break
        start += BLOCK_S
        if start >= total:
            break
        del audios
        audios = read_block(start)
    for k in ("speech_tokens", "text_tokens", "out_tokens", "recog_s", "speech_s"):
        stats[k] += eng.stats.get(k, 0)
    if split:  # several channels: speech found on each, counted once
        stats["speech_s"] = min(stats["speech_s"], max(0.0, total - start_at))
    for k in ("gap_stretches", "gap_checked_s", "gap_silent_s", "gap_kept", "gap_dropped", "gap_found_s"):
        if eng.stats.get(k):
            stats[k] = stats.get(k, 0) + eng.stats[k]
    if eng.stats.get("gap_notes"):
        stats["gap_notes"] = eng.stats["gap_notes"]
    if eng.stats.get("vad_off"):
        stats["vad_off"] = True
    if "language_prob" not in stats and eng.stats.get("language_prob"):
        stats["language_prob"] = eng.stats["language_prob"]
    emit("progress", total if not cancel.is_set() else stats.get("stopped_at", 0), total,
         {k: stats[k] for k in ("speech_tokens", "text_tokens", "out_tokens")})
    stats["model"] = model
    stats["channels"] = plan
    stats["cancelled"] = cancel.is_set()
    return stats


def _split_block(eng, audios, start, plan, labels, lang, s, hotwords, cancel, progress, emit):
    """Each channel a speaker: one 30-minute block, cut into ~5-minute slices at a quiet moment. Every channel of a
    slice is transcribed, then the slice's text is sent in time order. Returns None, or the time to resume from
    when stopped (the start of the slice that was not finished; its text is dropped and done again on Resume)."""
    import numpy as np
    from . import channels as chmod, transcript_check as tc
    keys = [str(c) for c in plan["use"]]
    n = max(len(audios[k]) for k in keys)
    lv = [tc.levels_of(audios[k]) for k in keys]
    m = max(len(x) for x in lv)
    power = sum(np.pad(10 ** (x / 10.0), (0, m - len(x))) for x in lv)
    loud = 10 * np.log10(power + 1e-12)
    for a, b in chmod.slice_points(loud, start, start + n / 16000.0, SLICE_S):
        i0, i1 = int(round((a - start) * 16000)), int(round((b - start) * 16000))
        pieces = []
        for k, key in enumerate(keys):
            def prog(t, k=k, a=a, b=b):
                progress(a + ((min(max(t, a), b) - a) + k * (b - a)) / len(keys))
            for seg in eng.transcribe(audios[key][i0:i1], a, lang, s, hotwords, cancel, prog):
                seg["ch"] = int(key)
                seg["spk"] = (plan.get("ids") or {}).get(key, f"S{k + 1}")   # 2.4.1: a speaker id, as 2.4.0 uses
                pieces.append(seg)
            if cancel.is_set():
                return a
        for seg in sorted(pieces, key=lambda x: (x["start"], x["ch"])):
            emit("segment", seg)
    return None


def run_gaps(job, engines, emit, cancel):
    """Transcript check (2.3.2): another model (or the same one, a second time) listens to each gap the check found,
    with 1 s on each side; ("suggest", gap id, {"segments", "notes"}) for each gap."""
    from . import audioproc, media
    from .settings import Settings
    s = Settings(values=job["settings"])
    _priority(job)
    threads = int(s.get("transcription.threads")) or (os.cpu_count() or 4)
    compute = s.get("advanced.compute_type")
    if job.get("unload_first"):
        engines.clear()  # under 12 GB of memory: not two speech models at once
    model = job["model"]
    language = job.get("language")
    lang = language if language in LANGS else None
    if lang and model.get("languages") and lang not in model["languages"]:
        lang = None
    emit("stage", f"Loading {model.get('name', 'the model')}")
    eng, load_s = _engine(engines, model, threads, compute, lang or "auto")
    scope = job.get("hotwords_scope", "all")
    hotwords = job.get("hotwords", []) if model["kind"] == "whisper" and scope in ("all", language) else []
    plan = job.get("channels") or {"mode": "normal"}
    gaps = job.get("gaps") or []
    done = 0
    t0 = time.perf_counter()
    for i, g in enumerate(gaps):
        if cancel.is_set():
            break
        emit("stage", f"Checking gap {i + 1} of {len(gaps)} with {model.get('name', 'the model')}")
        if g.get("ch") is not None:
            sel = [int(g["ch"])]
        elif plan.get("mode") == "one":
            sel = [plan["channel"]]
        elif plan.get("mode") == "mix":
            sel = list(plan["use"])
        else:
            sel = None
        a, b = float(g["a"]), float(g["b"])
        try:
            clip = media.decode(job["path"], job["track"], a, b - a, s.get("advanced.stereo"),
                                s.get("advanced.noise_reduction"), channels=sel)
            if s.get("advanced.normalise"):
                clip, _ = audioproc.boost_quiet_audio(clip, float(s.get("advanced.target_dbfs")),
                                                      float(s.get("advanced.max_gain_db")))
            segs, notes = eng.recheck(clip, a, lang, s, hotwords) if len(clip) >= 1600 else ([], [])
        except Exception as ex:
            logging.getLogger("worker").warning("gap re-check failed at %.1f s: %s", a, type(ex).__name__)
            segs, notes = [], [{"start": a, "text": "", "why": f"could not be checked ({type(ex).__name__})"}]
        emit("suggest", g["id"], {"segments": segs, "notes": notes})
        done += 1
        emit("progress", done, len(gaps))
    return {"type": "gaps", "checked": done, "total": len(gaps), "model": model, "load_s": load_s,
            "recheck_s": time.perf_counter() - t0, "cancelled": cancel.is_set()}


class Worker:
    """Main-process handle on the worker process."""

    def __init__(self, data_folder):
        self.data_folder = data_folder
        self.ctx = mp.get_context("spawn")
        self.proc = None
        self.cmd_q = self.evt_q = self.cancel_ev = None

    def ensure(self):
        if self.proc and self.proc.is_alive():
            return
        self.cmd_q = self.ctx.Queue()
        self.evt_q = self.ctx.Queue()
        self.cancel_ev = self.ctx.Event()
        self.proc = self.ctx.Process(target=worker_main, name="sot-worker",
                                     args=(self.cmd_q, self.evt_q, self.cancel_ev, self.data_folder), daemon=True)
        self.proc.start()

    def submit(self, job):
        self.ensure()
        self.cancel_ev.clear()
        self.cmd_q.put(("job", job))

    def cancel(self):
        if self.cancel_ev:
            self.cancel_ev.set()

    def unload(self):
        if self.proc and self.proc.is_alive():
            self.cmd_q.put(("unload",))

    def poll(self, limit=200):
        out = []
        if not self.evt_q:
            return out
        for _ in range(limit):
            try:
                out.append(self.evt_q.get_nowait())
            except queue.Empty:
                break
        return out

    def kill(self):
        """End the worker at once (Stop during speaker identification); the next job starts a new one."""
        if self.proc and self.proc.is_alive():
            self.proc.terminate()
            self.proc.join(3)
        self.proc = None

    def alive(self):
        return bool(self.proc and self.proc.is_alive())

    def stop(self):
        if self.proc and self.proc.is_alive():
            try:
                self.cmd_q.put(("quit",))
                self.proc.join(2)
            except Exception:
                pass
            if self.proc.is_alive():
                self.proc.terminate()
