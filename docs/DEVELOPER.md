# Secure Offline Transcriber: developer notes

End-user download and installation: see the main [README](../README.md). User help: [`app/docs/HELP.html`](../app/docs/HELP.html), also opened with **F1** in the app.

## About the code

Secure Offline Transcriber is an offline speech-to-text program for Windows 10 and 11 (64-bit) and for macOS 14 or later on Apple silicon, written in Python with Qt (PySide6). It transcribes recorded audio and video files in English, French, Cantonese and Mandarin with Whisper (through faster-whisper / CTranslate2) and with SenseVoiceSmall, Parakeet and Moonshine (through sherpa-onnx / ONNX Runtime). FFmpeg (`ffmpeg.exe`) reads every audio and video format. From 2.3.0 an optional AI summary is written by a small language model through llama.cpp (called with ctypes), from 2.3.1 English transcripts can follow American, British, Canadian, Australian or Hong Kong spelling, and from 2.4.0 speakers can be identified after transcribing (sherpa-onnx speaker diarization) and named from a voice library kept on the computer.

---

## 1. Run it

**Portable package (nothing to install, no admin rights).** The `-portable-win64` zip contains its own Python 3.13, all libraries in the `python` folder, `ffmpeg\ffmpeg.exe` and the llama.cpp libraries in `llamacpp\`. Unzip it anywhere and double-click **`run.bat`** (`run-debug.bat` shows the log in a console; `smoke-test.bat` checks that every library loads).

**Source code (this repository).** Needs a full Python 3.13 (64-bit) from python.org.

```bat
py -3.13 -m venv .venv
.venv\Scripts\pip install -r build\requirements.txt
.venv\Scripts\python app\OfflineTranscriber.py
```

Put `ffmpeg.exe` in a folder named `ffmpeg` at the top of the repository, or anywhere on `PATH`. For the AI summary, put the llama.cpp b12000 libraries in a folder named `llamacpp` at the top of the repository (or name the folder in the environment variable `SOT_LLAMA_DIR`). Settings, logs and downloaded models are kept in `data\` and `models\` at the top of the repository (both are ignored by git). The program also runs on Linux for development and testing (`QT_QPA_PLATFORM=offscreen` for headless runs).

Command-line switches of `app\OfflineTranscriber.py`: `--debug` (log to the console), `--smoke-test` (load every library, open the window and the Options dialog, then exit with 0 or 1), and file paths to open.

## 2. Project layout

| Path | What it is |
| --- | --- |
| `app/OfflineTranscriber.py` | Entry point: start-up checks, single-instance lock (a named pipe, no network port), smoke test |
| `app/sot/settings.py` | All settings with defaults (`DEFAULTS`), atomic save, export and import |
| `app/sot/media.py` | `ffmpeg.exe` wrapper: probe, decode to 16 kHz float32, noise filters, PCM stream for the player |
| `app/sot/audioproc.py` | Volume normalisation and Silero voice detection (from faster-whisper) |
| `app/sot/engines.py` | Whisper and sherpa-onnx engines; model-type detection from the files in a folder |
| `app/sot/worker.py` | Recognition in a separate process (`multiprocessing`, spawn), 30-minute blocks, resume from a start time |
| `app/sot/postproc.py` | Invented-text filter, replacements, Chinese script conversion (OpenCC), English spelling, paragraphs |
| `app/sot/spelling.py`, `app/data/spelling.json` | English spelling by region: pure converter and its word tables (made by `build/tools/make-spelling-data.py` from the English Speller Database) |
| `app/sot/llm.py` | llama.cpp through ctypes: loading (CPU, or the Metal GPU on a Mac when the model fits), tokens, generation |
| `app/sot/transcript_check.py`, `app/sot/coverage.py` | Transcript check (2.4.1, first built as 2.3.2): loudness every 100 ms compared with the times of the text; gap records, wording, file-field checks. `coverage.py` is nbtranscribe's module (Apache-2.0), unchanged except its two imports; keep it that way so it can be compared with upstream |
| `app/sot/channels.py` | Each channel a speaker and duplicate channels (2.4.1, first built as 2.3.2; channel speakers carry 2.4.0's speaker ids): channel count, the residual and loudness-correlation tests, the plan of which channels to decode, slices |
| `app/sot/licence.py`, `app/sot/ed25519.py`, `app/sot/licensing.py` | Licence files (2.4.1, first built as 2.3.3): `licence.py` and `ed25519.py` are byte-identical to Voice Recorder Pro's `vrp/` copies and the private Licence Generator's `licgen/` copies (standard library only; a change goes into all three at once, and `tests/test_licence.py` pins their SHA-256). `licensing.py` points them at this program's name and folder; only the Help menu, the About box and the start-up log use it |
| `app/sot/summary.py`, `app/sot/summaryworker.py` | AI summary, pure (2.4.2 for long meetings): key points by the recording's length; recordings of 30 minutes or more read in 15-minute parts with notes under fixed headings (each part given to the model as paragraphs of about a minute, without lines that only acknowledge, so that a small model writes notes instead of copying lines); decisions, action items and open questions kept and merged by the program; Discussion by topic; the check that every stretch of the meeting has a point; output clean-up. The summary process sets its priority for every summary |
| `app/sot/themes.py`, `app/sot/ui/theming.py` | Themes (2.4.2): `themes.py` is pure, with the meaning colours (warnings, cautions, links, line tints, speaker markers, the clicked-field outline) for light and dark backgrounds and the three low-glare themes' palettes; `theming.py` applies a theme: the system's colour scheme, or Fusion with the theme's palette and a proxy style that draws control outlines at 3:1 or more. `tests/test_themes.py` checks every colour pair, also under deutan and protan simulation |
| `app/sot/ui/fieldguard.py` | Click to change a field (2.4.2; the same mechanism as Neo Time Consulting's other Windows programs): one application-wide event filter; a field takes the mouse wheel only after a click and then shows bold text and a 2-pixel outline; elsewhere the wheel scrolls the page. A multi-line text box is a field only inside a scrolling page, so the transcript scrolls as before. The keyboard is not affected |
| `app/sot/speakers.py` | Speaker identification (2.4.0), pure: segments to speakers by overlap, two-channel rule, block linking, voice library matching, names and talk time |
| `app/sot/diarize.py` | Speaker identification in the worker process: sherpa-onnx `OfflineSpeakerDiarization` (pyannote segmentation 3.0 + CAM++ voice model) and one averaged voiceprint per speaker |
| `app/sot/voicelib.py`, `app/sot/ui/speakerui.py` | The voice library file (`data/voices.json`, checked field by field, atomic writes); the Identify Speakers, Speakers panel, consent and Voice Library windows |
| `app/sot/exporters.py` | The eight export formats |
| `app/sot/ui/contrast.py` | Secondary text (statistics bar, AI summary footer, input hints) in a placeholder colour that keeps 4.5:1 contrast on the window and input backgrounds in light and dark themes, worked out again when the palette changes (2.4.1) |
| `app/sot/modellist.py`, `app/models.json` | The model list: what can be downloaded, the recommended set and the Automatic order |
| `app/sot/modelmgr.py` | Model manager: scanning, downloads with resume and SHA-256 checks, other locations, model packs |
| `app/sot/names.py` | Names from documents: reads docx, xlsx, pdf, eml, txt, csv, html and finds names with rules |
| `app/sot/system.py` | Environment and privacy checks, keep-awake, the priority of each job (below normal or normal, set for every job), "Open with" registration, country or region, job journal |
| `app/sot/ui/` | Main window, transcript editor (proofreading), player, Options dialog, names dialog, small dialogs |
| `app/docs/HELP.html` | User help (every menu item and setting) |
| `tests/` | Headless tests (no model needed): `test_core.py`, `test_spelling.py`, `test_mac.py`, `test_speakers.py` (2.4.0; its real-model tests run when `SOT_TEST_SPK` names a folder with the speaker models and the published sherpa-onnx samples), `test_check_channels.py` (transcript check and channels; `colourmath.py` holds the contrast, colour-vision and CIEDE2000 helpers), `test_licence.py` (licence files; set `VRP_SOURCE` or `LICGEN_SOURCE` to a checkout to compare the shared modules with it), `test_summary_long.py` (2.4.2: long meetings with a stand-in model), `test_themes.py` (2.4.2: every colour of every theme, drawn outlines, switching), `test_fieldguard.py` (2.4.2: click to change a field), `test_fixes_242.py` (2.4.2 regressions) |
| `build/` | Portable build kit and the model-list tool |

## 3. Tests

```bat
.venv\Scripts\pip install pytest openpyxl
.venv\Scripts\python -m pytest tests
```

The tests cover settings, exports, the invented-text filter, replacements, the model list, names from documents, voice detection, the AI summary, English spelling (with cases from Canadian, Australian and UK government style guides), the macOS summary engine and the help page: a test fails if a setting or a menu item is missing from `app/docs/HELP.html`. Some tests use the downloaded llama.cpp archives in `build/cache-llama` and are skipped without them.

## 4. Build the portable zip

`build\build.bat` (or `py -3 build\build.py`) needs any Python 3.10 or newer and internet. It runs on Windows or Linux, because everything it downloads is a Windows x64 file:

- the Python 3.13 embeddable package from python.org;
- the Windows x64 wheels for CPython 3.13 listed in `build\requirements-lock.txt` (binary wheels only; nothing is compiled);
- the FFmpeg 9.0.2 essentials build from gyan.dev (SHA-256 pinned); only `ffmpeg.exe` is kept;
- the llama.cpp b12000 Windows CPU build from github.com/ggml-org/llama.cpp (SHA-256 pinned); only the libraries the AI summary needs are kept, in `llamacpp\` (no program, no network library).

It then removes every `.exe` except `python.exe`, `pythonw.exe` and `ffmpeg.exe`, leaves out PyAV (faster-whisper's own decoder, not used here) and the Qt modules a Widgets program never loads, writes `THIRD-PARTY-LICENSES.txt` and `SHA256SUMS.txt`, and stops with an error if any other program is found.

| Option | Effect |
| --- | --- |
| `--update` | Take the newest allowed versions from `requirements.txt` and rewrite the lock file |
| `--keep-qt` | Keep every Qt module (if `smoke-test.bat` ever fails after trimming) |
| `--ffmpeg-zip FILE` | Use an FFmpeg zip you already have |
| `--no-zip` | Build the folder only |

**The macOS edition is frozen at 2.3.1** (owner's decision, 27 Nov 2026). `app/sot/__init__.py` holds `MAC_VERSION = "2.3.1"` and `MAC_FROZEN = True`, and `build_mac.py` stops while `MAC_FROZEN` is set (`--allow-frozen` is for tests only). To unfreeze: set `MAC_FROZEN = False`, bring `build/package-mac/README.txt` to the current version (a test checks it), add the nbtranscribe row of `build/package/THIRD-PARTY-HEADER.txt` to `build/package-mac/THIRD-PARTY-HEADER.txt`, have `write_third_party_mac` append `build.code_licences()`, and run the Mac checks on a real Mac (smoke test, a transcription, an AI summary).

**The macOS package.** `python3 build/build_mac.py` (runs on Linux, macOS or Windows) makes `dist/SecureOfflineTranscriber-portable-macos-arm64.zip` with the same app folder and the same pinned libraries as macOS arm64 or universal2 wheels:

- Python 3.13 from the python-build-standalone project (relocatable `install_only` build for `aarch64-apple-darwin`, SHA-256 pinned);
- `ffmpeg`: FFmpeg 9.0 for Apple silicon, the unmodified binary inside the imageio-ffmpeg 0.8.1 wheel, with FFmpeg's licence files;
- the llama.cpp b12000 macOS arm64 build (SHA-256 pinned): seven libraries with the release's links, unmodified, in `llamacpp/` (the program loads them in dependency order);
- launchers `run.command`, `run-debug.command`, `smoke-test.command`, `verify-files.command` and a Mac `README.txt` (from `build/package-mac`).

It keeps only the arm64 part of universal files (as `lipo -thin` does; each part keeps its own signature), removes Qt's developer files, tools and the SQL driver plugins, and then `build/macho_check.py` stops the build if a Mach-O file lacks arm64 code or a signature, links to a library outside the system and the package, or is a program other than `python3.13` and `ffmpeg`. The package needs macOS 14 or later (PySide6 6.12 and ONNX Runtime 1.29); Intel Macs are not supported because ONNX Runtime 1.29 has no x86_64 macOS build.

**Why no PyInstaller.** Programs packed into an `.exe` with PyInstaller share a prebuilt launcher that some antivirus engines flag. The portable package instead runs the official `pythonw.exe`, signed by the Python Software Foundation, on plain `.py` files.

## 5. The model list

Everything Options > Transcription offers for download is described by `app\models.json`. To publish new or updated models, edit it and run `build\tools\update-model-list.bat`: it fills in the Hugging Face commit, every file's size and SHA-256, sets a new `list_version` and checks the list exactly as the program does on import. Users import the file with **Options > Transcription > Import model list...**. Field reference and rules: [`build/MODEL-LIST.md`](../build/MODEL-LIST.md).

A list can only point at huggingface.co, at a fixed commit, with plain file names, and every downloaded file must match its SHA-256. A model of a new kind (other than Whisper, SenseVoiceSmall, Parakeet or Moonshine) needs a new program version. The same file lists the AI summary models (`summary_models`, one GGUF file each); a new chat format needs a new program version.

## 5a. The English spelling tables

`app/data/spelling.json` is made by `python build/tools/make-spelling-data.py <scowl.db> app/data/spelling.json`, where `scowl.db` is built by running `make` in a copy of the English Speller Database (github.com/en-wl/wordlist). The script's header explains which words become rules and which are left to the context rules in `app/sot/spelling.py`.

## 6. Privacy rules in the code

- No network access except model downloads started by the user (`modelmgr.py`); `HF_HUB_OFFLINE` is set before any model library loads. The AI summary runs in its own process on the computer; on Windows llama.cpp's network library is left out, and on a Mac it is present (llama.cpp's libraries link to it) but never given a server address.
- The country or region for Automatic English spelling is read from the operating system on the computer and never sent anywhere.
- Logs (`data\logs`, kept 7 days) hold file names and timings, never transcript text.
- Settings are written atomically; the job journal (`data\jobs`) holds the text of a running job for resume after a crash and is deleted when the job finishes.
