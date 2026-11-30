# Secure Offline Transcriber

**Turn recordings into time-stamped transcripts and summaries on Windows or Mac. Nothing leaves your computer. Install nothing.**

<p>
  <a href="https://github.com/hylhk23/SecureOfflineTranscriber/releases/latest"><img src="https://img.shields.io/github/v/release/hylhk23/SecureOfflineTranscriber?style=flat-square&label=version" alt="Latest version"></a>
  <img src="https://img.shields.io/badge/Windows%2011-64--bit-0078D4?style=flat-square" alt="Windows 11, 64-bit">
  <img src="https://img.shields.io/badge/macOS%2014%2B-Apple%20silicon-555555?style=flat-square&logo=apple" alt="macOS 14 or later, Apple silicon">
  <a href="#licence-free-for-personal-use-licence-for-work"><img src="https://img.shields.io/badge/personal%20use-free-1a7f37?style=flat-square" alt="Free for personal use"></a>
  <a href="#licence-free-for-personal-use-licence-for-work"><img src="https://img.shields.io/badge/use%20at%20work-licence%20required-555555?style=flat-square" alt="Use at work: commercial licence required"></a>
  <a href="https://buymeacoffee.com/flyingturtle"><img src="https://img.shields.io/badge/Buy%20me%20a%20coffee-FFDD00?style=flat-square&logo=buy-me-a-coffee&logoColor=black" alt="Buy me a coffee"></a>
</p>

A speech-to-text program for **Windows and macOS** that turns recorded meetings, interviews and calls into time-stamped transcripts in **English, French, Cantonese and Mandarin**, using speech models that run on your own computer, and can write a short AI summary of each one, also on your computer. Portable: unzip and run, no installation and no admin rights.

**Download: [latest release](https://github.com/hylhk23/SecureOfflineTranscriber/releases/latest)** for Windows 11 or 10, 64-bit (version 2.4.2) · Mac: [version 2.3.1](https://github.com/hylhk23/SecureOfflineTranscriber/releases/tag/v2.3.1) for macOS 14 or later on Apple silicon (M1 or newer) · Free for personal use; use at work needs a commercial licence ([details](#licence-free-for-personal-use-licence-for-work))

**New in 2.4.2 (Windows)**: **AI summaries of long meetings that keep every point**. The number of key points grows with the recording (about 20 for a 2-hour meeting with *Standard*); recordings of 30 minutes or more are read in 15-minute parts, every decision, action item and open question from every part is kept, and a *Discussion by topic* section lists every topic in time order, like minutes. The footer says how well the points cover the meeting. Also: three **low-glare themes** (Warm paper, Soft green, Soft dark) for long proofreading sessions, fields that change with the mouse wheel **only after you click them**, one background-priority setting for every job, and a help page that explains every choice of every setting.

**New in 2.4.1 (Windows)**: **who said what**. *Transcribe > Identify Speakers* finds the speakers on your computer and starts each paragraph with their name; type a name once in the Speakers panel, and, with each person's agreement, a voice library names them in later recordings. For call recorders that keep each person on their own channel, *each channel is a speaker* gives the same labels with no speaker model, and channels that carry the same audio are transcribed once. A **transcript check** marks stretches where the recording is loud enough to be speech but the transcript has no text as *Not transcribed* lines you can listen to, and another installed model offers what it heard there. And **licence files**: free for personal use; use at work needs a commercial licence, a small `.key` file in the program folder. The Mac edition stays at 2.3.1 for now.

**New in 2.3.1**, the same version on Windows and Mac: an optional **AI summary** of each transcript (key points, decisions, action items, each with its time), **English spelling for your country** (American, British, Canadian, Australian or Hong Kong), and the voice detection fix that 2.2.1 brought to the Mac.

<p align="center">
  <img src="docs/images/main-window.png" alt="Secure Offline Transcriber transcribing a recording: progress bar, time-stamped text appearing line by line, Stop button and statistics bar" width="760">
</p>

## What it does

Open a recording (WAV, MP3, M4A, MP4, MKV and most other audio and video files), press **Transcribe**, and the text appears as it is recognised, each line with its time. Check it against the audio with follow-along playback, correct names once so they are right in every file, and export it as text for your minutes, a Word document or subtitles. The speech models run on your computer; once they are downloaded, no internet connection is needed.

| | |
| --- | --- |
| **Private** | Audio and transcripts never leave your computer. No account, no cloud service, no telemetry |
| **English and three more languages** | English, French, Cantonese (also mixed with English) and Mandarin; Chinese in Traditional (Hong Kong or Taiwan) or Simplified characters |
| **Fast proofreading** | The sentence being played is highlighted; jump to lines the model was unsure about, or where it may have skipped speech; replay a sentence; slow playback to 0.75× |
| **Nothing skipped without a mark** | Where the recording sounds like speech but the transcript has no text, a *Not transcribed* line marks the spot, and another model on your computer offers what it heard |
| **Resume long jobs** | Stop a long file, or survive a crash or power cut, and carry on where it stopped |
| **Names spelled right** | Takes the names from your agenda, attendee list or e-mail and gives them to Whisper as hotwords |
| **Ready for minutes and subtitles** | Text with times, plain text, Word, SRT and WebVTT subtitles, Markdown, JSON and CSV |
| **Who said what (optional)** | Speaker names at the start of each paragraph: found by a small speaker model on your computer, or taken from the channels of a call recording; names typed once, and a voice library (with consent) that names people in later recordings |
| **AI summary (optional)** | Summary, key points, decisions, action items and open questions, each point with its time, written by a small language model on your computer; long meetings keep every decision and task, with a topic-by-topic record |
| **Easy on the eyes** | Three low-glare themes (Warm paper, Soft green, Soft dark) with softer backgrounds and text, readable with red/green colour-vision deficiency |
| **Your country's spelling** | English in American, British, Canadian, Australian or Hong Kong spelling, chosen from your computer's country or region |
| **Windows and Mac** | Unzip and run: `run.bat` on Windows (version 2.4.2), `run.command` on a Mac with Apple silicon (version 2.3.1). No installer, no admin rights |

> **Free for personal use, with no ads, no account and no subscription.** If Secure Offline Transcriber saves you an afternoon of typing up a recording, consider buying me a coffee. It keeps the project going.
>
> <a href="https://buymeacoffee.com/flyingturtle"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy me a coffee" height="45"></a>

---

## Why it suits the office

> **Using it at work?** Use by or for a business or other organization needs a commercial licence, one per person. Buy it at [software.4u.hk](https://software.4u.hk) and you receive a licence file to put in the program folder. See [Licence](#licence-free-for-personal-use-licence-for-work).

### Confidential recordings stay on your computer
Board meetings, HR interviews, client calls: many recordings should not be uploaded to an online transcription service. Secure Offline Transcriber runs open speech models (OpenAI Whisper, SenseVoiceSmall, NVIDIA Parakeet, Moonshine) on your own processor:
- the only internet connection it makes is the download of a model, when you click **Download**; models come from Hugging Face at a fixed version and every file is checked against its SHA-256 fingerprint;
- **Offline Mode** switches on by itself once a model is installed, and blocks every network call;
- there is no account, analytics, crash reporting or update server. Logs hold file names and timings, never transcript text;
- speaker identification runs on your computer; a voiceprint (192 numbers, no audio) is saved to the voice library only when you tick that the person agreed, stays in the program's `data` folder and can be deleted at any time;
- a licence file is checked on your computer only; nothing is sent anywhere, and the log records the licence number, never your name or e-mail address;
- **Options > Advanced > Privacy check** lists every folder the program uses and confirms no network port is open.

### No installation, no admin rights
It is a portable application. Copy the folder to any location you can write to (your Documents, a D: drive, a USB stick) and double-click `run.bat` (on a Mac, `run.command`). Nothing is installed and **no administrator rights are needed**, so it works on a managed work PC where you cannot install software. Settings, logs and downloaded models stay inside the program folder. To remove it, delete the folder.

### Unlikely to trigger antivirus false alarms
Secure Offline Transcriber runs directly on the official, digitally signed Python interpreter from python.org, and its own code ships as plain, readable source files. It has no `.exe` program file of its own that an antivirus engine could flag:
- the package contains three programs: `python.exe` and `pythonw.exe`, the official Python 3.13 interpreter from python.org, **digitally signed by the Python Software Foundation**, and `ffmpeg.exe`, the unmodified FFmpeg build from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) that reads audio and video files (FFmpeg builds are not signed; its source and checksum are listed in `ffmpeg\SOURCE.txt`);
- everything else is plain Python source code (`.py`), which you can read, and standard library files (`.pyd`, `.dll`) from python.org and the Python Package Index, plus the AI summary engine in `llamacpp\`: the official llama.cpp libraries, unmodified (not signed), without llama.cpp's programs or its network component;
- `verify-files.bat` checks every file against the list of checksums shipped with the package.

Many other Python programs are instead packed into a single `.exe` with tools such as PyInstaller, and antivirus engines sometimes flag such packed programs by mistake. At work this can be disruptive: when the company's security software raises an alert, even a false one, the IT department may cut your computer off the network straight away until the alert has been checked. Secure Offline Transcriber uses no packer at all, so it is much less likely to cause such an alert.

On a Mac, the package contains two programs: `python3.13`, built by the [python-build-standalone](https://github.com/astral-sh/python-build-standalone) project, and `ffmpeg`, FFmpeg 9.0 for Apple silicon taken unmodified from the [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/) package. Like every library file in the package, they are signed ad hoc, as Apple silicon requires, but not notarized by Apple, so macOS asks once before running them (see [macOS](#macos-apple-silicon)). The AI summary engine in `llamacpp/` is llama.cpp's official macOS libraries, unmodified, with their own signatures; its network library is included because the other libraries link to it, and the program never gives it a server address. `verify-files.command` checks every file.

### English, French, Cantonese and Mandarin
Choose the language, or let the program detect it. **Automatic** picks a suitable installed model for each language, for example Whisper large-v3-turbo or Parakeet for English and French, and SenseVoiceSmall for Cantonese (including Cantonese mixed with English) and Mandarin; SenseVoiceSmall is an optional 240 MB download. Chinese text is written in Traditional (Hong Kong or Taiwan) or Simplified characters, as you prefer. How accurate a transcript is depends on the recording: clear audio from a nearby microphone gives the best results.

### Check a transcript in a fraction of the time
Checking a transcript against the recording is usually the slowest part of the work, so the player and the text work together:
- while the audio plays, the paragraph is tinted and the sentence being spoken is highlighted, and the text scrolls with it;
- **F6** plays the current sentence again, **F7** / **F8** jump to the lines Whisper was unsure about (tinted amber) and to *Not transcribed* lines (tinted blue), **F9** plays or pauses even while you type;
- **Ctrl**+click any word to hear its sentence; playback runs at 0.5× to 1.5× with natural pitch;
- correct the text in place; **Replace** fixes a misheard name in the whole transcript, and **Add Selection to Vocabulary** fixes it in future files too.

<p align="center">
  <img src="docs/images/proofreading.png" alt="Proofreading: the paragraph being played is tinted and the spoken sentence highlighted, playback at 0.75 times speed" width="760">
</p>

### Who said what
After transcribing, **Transcribe > Identify Speakers** (Ctrl+D) finds who spoke when, using two small speaker models on your computer (a one-time download of about 30 MB in **Options > Speakers**), and starts each paragraph with the speaker's name. Type a name once in the **Speakers** panel and it changes everywhere; click a name in the transcript, or press **Alt+1** to **Alt+9**, to give one paragraph to another speaker; **Merge** joins two speakers the program split. Names appear in every export and in the AI summary, which can then say who decided or will do what.
- **Voice library, with consent.** Tick *Remember* for a named colleague, click **Save voices…** and confirm that they agreed, and their voiceprint (192 numbers, no audio) is kept in the program's `data` folder, so the next recording with them gets their name automatically. **Options > Voice Library** lists, exports and deletes saved people.
- **Recordings with one person per channel.** Many call recorders put each side of a call on its own channel. Set **Options > Advanced > Audio > Channels** to *Each channel is a speaker*: each channel is transcribed on its own and labelled Speaker 1, Speaker 2, with no speaker model needed. Recordings from Voice Recorder Pro's *Separate channels* name the left channel "Me".
- **The same sound on both channels** is found before transcribing, so it is transcribed once instead of twice, and a channel that is an upside-down copy of the other no longer cancels to silence when the channels are averaged.

People talking over each other and very short replies can get the wrong name; the program marks the paragraphs it is unsure of with **(?)**.

<p align="center">
  <img src="docs/images/speakers.png" alt="A two-channel call transcribed with each channel a speaker: paragraphs start with Alice or Ben and their markers, the Speakers panel lists both with their share of the talk, and a blue Not transcribed line shows 8.1 seconds of speech without text, with the words another model heard there and the links Use this text and Dismiss" width="760">
</p>

### Nothing skipped without a mark
A speech model can now and then skip a sentence and carry on, and the text still reads well, so nothing shows that something is missing. After every transcription, the program compares the loudness of the recording with the times of the text. Where the recording is loud enough to be speech for 2.5 seconds or more but the transcript has no text, it adds a blue **Not transcribed** line at that time: click **listen**, then type what you hear. Another installed model (or the same one again) listens to each such stretch and offers what it heard: **Use this text** (Ctrl+Shift+U) puts it in, **Dismiss** (Ctrl+Shift+D) keeps the line without it; nothing is added on its own. The statistics bar shows how much of the speech-level sound the text accounts for, for example *Speech-energy accounted for 96%*. The check measures loudness, not words, so a door, laughter or music can be marked too: a *Not transcribed* line is a place to listen, not proof of a mistake. The measuring code comes from [nbtranscribe](https://github.com/ghthbl/nbtranscribe) (Apache License 2.0).

### Names from your meeting papers
Speech models misspell names they have never heard. Open the agenda, attendee list or e-mail for the meeting (Word, Excel, PDF with text, plain text or a saved e-mail) and the program lists the people, organisations and special terms in it. Untick anything that is not a name, and the rest go into a vocabulary set as **hotwords** for Whisper. Names are found with simple rules on your computer, not by an online service, so check the suggestions.

<p align="center">
  <img src="docs/images/names.png" alt="Names from documents: people and organisations found in an agenda, ticked to be added to a new vocabulary set" width="620">
</p>

### AI summary, written on your computer
Turn on **Options > AI Summary** and download one of six small language models (Qwen3, Qwen3.5 or Gemma 4, 1.8 to 5 GB). When a transcript is complete, the summary appears in an **AI summary** tab: a short summary, key points, decisions, action items and open questions, each point ending with the time it was discussed, so a click plays that part of the recording. The transcript never leaves your computer. Small models can get details wrong, so check the summary against the transcript; you can edit it and save it with the transcript. On a Mac with Apple silicon, the model runs on the graphics chip when it fits.

### English spelling for your country
Speech models write English mostly in American spelling. **Options > Transcription > English spelling** writes it the way your country does: American (color, organize), British (colour, organise), Canadian (colour, organize), Australian or Hong Kong. **Automatic** follows the country or region set on your computer. Only spelling changes; names and your vocabulary terms are kept, and words whose spelling depends on the meaning (practice or practise, cheque or check) change only where the sentence makes the meaning clear. **Edit > Change English Spelling** converts a transcript that is already open.

### Long recordings: resume and queue
Stop a long transcription when you need the PC and press **Resume** later: it carries on from where it stopped, with the same model and language, and keeps any corrections you made in the meantime. The text is also saved every few seconds while a job runs, so after a crash or power cut the program offers to resume. Several files can be queued and are saved one by one.

### Other useful features
- Model manager: download, pause and resume models; use models kept on another drive, a NAS or a USB stick; move models to a PC without internet as a model pack.
- New and updated models arrive as a small model-list file you import; installed models keep working.
- Vocabulary sets per event or client, with replacements that fix spellings for every model.
- Noise reduction for café or conference-floor recordings, with a preview in the player.
- Clickable times in the transcript, a statistics bar (speed, model, audio length), and settings you can export and share with colleagues.
- Full help with every menu item and setting explained: press **F1**.

> Transcribe conversations only with the participants' knowledge and in line with your organization's policies and local law. Check transcripts against the recording before relying on them.

---

## How it works

The program runs as three processes on your computer. The window you work in never does the heavy work: each transcription is handed to a separate worker process, and each AI summary to a summary process, so the window stays responsive, and if a model fails, the text already made is kept.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dark.png">
    <img src="docs/images/architecture-light.png" alt="How Secure Offline Transcriber works: the main process (main window, transcript editor with English spelling, player, names from documents, settings and journal, model manager for speech and summary models) sends a job to the worker process, which decodes the audio with ffmpeg, finds the speech with Silero voice detection and recognises it on the CPU with Whisper, SenseVoice, Parakeet or Moonshine, then sends the text back. When the transcript is complete, the summary process writes the summary with llama.cpp and a Qwen or Gemma model, on the CPU or a Mac's graphics chip. Settings, jobs, logs and models stay in the program folder, transcripts and summaries go to Documents/SOT Transcripts, and the only network connection is a model download from Hugging Face, made on click and blocked in Offline Mode." width="760">
  </picture>
</p>

**From recording to transcript**

1. **Open a recording.** `ffmpeg.exe` (`ffmpeg` on a Mac) reads the file's header to show its format, length and audio tracks.
2. **Transcribe.** The window sends the job to the worker: the file and audio track, the language, the model, your vocabulary and settings, and where to start (the beginning, or the point where a stopped job ended).
3. **Decode.** The worker has `ffmpeg.exe` convert the audio to 16 kHz mono, 30 minutes at a time, so even a three-hour recording does not fill the memory. Noise reduction, if switched on, is applied here. With *Each channel is a speaker*, the worker first compares three short excerpts of each channel to find channels that carry the same sound, then decodes each remaining channel on its own; the channels take turns in slices of about five minutes, so the text follows the conversation. The worker also measures the loudness of every tenth of a second for the transcript check.
4. **Find speech.** The volume is evened out, and Silero voice detection, listening in 30-second windows, cuts the audio into pieces of speech of up to 15 seconds. Silence never reaches the model, which is the main protection against invented text. As a safety net, stretches of 20 seconds or more where no speech was detected are still checked by the model, and only text it is sure of is kept. With a Whisper model, voice detection can also be turned off (**Options > Advanced > Voice detection**).
5. **Choose the model.** With the language on Auto-detect, a language check runs on the first 15 minutes. With the model on Automatic, the first installed model in that language's order is used: Whisper large-v3-turbo (then Parakeet) for English and French, SenseVoiceSmall for Cantonese and Mandarin. The model loads once and stays loaded for the next file.
6. **Recognise.** The model turns each piece into text on the CPU; Whisper also gets the names in your vocabulary set as hotwords. Each finished piece goes straight back to the window, so the text appears line by line with its time, while the progress bar and statistics update about once a second.
7. **Keep the work safe.** While the job runs, the text so far is saved to `data\jobs` every 10 pieces or 3 seconds. After Stop, a crash or a power cut, **Resume** carries on from the end of that text.
8. **Clean up and save.** When the job ends, the window removes known invented phrases and runaway repeats, converts Chinese to the characters you chose, applies your replacements, writes English in your country's spelling and builds paragraphs. The transcript and your chosen formats are saved to `Documents\SOT Transcripts`.
9. **Check.** The window compares the loudness with the times of the text and marks stretches of speech-level sound without text. If there are any, the worker loads another installed model and listens to each of them again; what it hears is offered, never added.
10. **Identify speakers (optional).** On request, or automatically if you choose, the worker runs the speaker models on the recording and returns who spoke when; the window gives each paragraph its speaker and looks up the voice library.
11. **Summarise (optional).** With the AI summary on, the window sends the finished transcript to the summary process, where llama.cpp runs the summary model on the CPU (on a Mac, on the graphics chip when the model fits). A long transcript is read in parts and their notes are combined. The summary appears in its tab and is saved next to the transcript as `{name}_summary.md`.

**Proofreading.** The player is part of the window: `ffmpeg.exe` streams the recording to your speakers through sounddevice, at 0.5× to 1.5× speed with natural pitch, and the transcript editor uses the playback time to highlight the sentence being spoken.

**Names from documents.** The agenda, attendee list or e-mail you open is read on your computer, and simple rules pick out the names. You check them before they go into a vocabulary set.

**The only network connection.** The model manager downloads speech and summary model files from Hugging Face when you click **Download**, at a fixed version, and checks every file against its SHA-256 fingerprint. No audio or text is ever sent. Once a model is installed, Offline Mode switches on and blocks even that; the Options tabs say so and offer to turn it off when you want to download.

---

## Install

You need Windows 11 or 10 (64-bit), or a Mac with Apple silicon (M1 or newer) on macOS 14 Sonoma or later. Each download is a zip file of 150 to 160 MB (about 450 MB once extracted). At the first start the program downloads the speech model you choose (internet needed once): the recommended model is Whisper small (486 MB), or Whisper large-v3-turbo (1.6 GB) on a PC with 12 GB of memory or more. For Cantonese or Mandarin, tick the box to add SenseVoiceSmall (240 MB).

### Windows: manual download

1. Open the **[latest release](https://github.com/hylhk23/SecureOfflineTranscriber/releases/latest)** and click **`SecureOfflineTranscriber-portable-win64.zip`** under *Assets*.
2. In File Explorer, right-click the downloaded zip, choose **Properties**, tick **Unblock** at the bottom (if shown) and click **OK**. This stops Windows from showing security warnings for files that came from the internet.
3. Right-click the zip and choose **Extract All...**, pick a folder you can write to (for example `C:\Users\<you>\Apps`) and click **Extract**. Inside it you get a folder named `SecureOfflineTranscriber`. (Windows may add a folder named after the zip around it; that is fine.)
4. Optional: double-click **`verify-files.bat`** in that folder. It checks that every file arrived complete (antivirus programs sometimes block a file while unzipping).
5. Double-click **`run.bat`**.
6. Optional: double-click **`create-shortcut.bat`** to add Secure Offline Transcriber to your Desktop and Start menu. Run it again if you move the folder.

### Windows: command line

Open **Command Prompt** or **PowerShell** and run these lines. They use `curl` and `tar`, which are built into Windows 10 and 11, and save the program to `C:\Users\<you>\SecureOfflineTranscriber`.

```bat
cd %USERPROFILE%
curl.exe -L -o SecureOfflineTranscriber-portable-win64.zip https://github.com/hylhk23/SecureOfflineTranscriber/releases/latest/download/SecureOfflineTranscriber-portable-win64.zip
tar -xf SecureOfflineTranscriber-portable-win64.zip
SecureOfflineTranscriber\run.bat
```

In PowerShell, replace the first line with `cd $env:USERPROFILE` and the last line with `.\SecureOfflineTranscriber\run.bat`.

To add the Desktop and Start-menu shortcuts from the command line: `SecureOfflineTranscriber\create-shortcut.bat`

**Check the download (optional).** Compare the SHA-256 value with the one listed on the release page:

```bat
certutil -hashfile SecureOfflineTranscriber-portable-win64.zip SHA256
```

### macOS (Apple silicon)

You need a Mac with Apple silicon (M1 or newer) and macOS 14 Sonoma or later. Intel Macs are not supported, because ONNX Runtime, one of the speech libraries, is no longer built for them.

**The Mac edition stays at version 2.3.1 for now.** It has the AI summary and English spelling, but not the newer Windows features (speakers, the transcript check, channels as speakers, licence files), and it keeps the licence it was released with. The lines below download it from the [v2.3.1 release](https://github.com/hylhk23/SecureOfflineTranscriber/releases/tag/v2.3.1). If something does not work, please report it under **Issues**.

Open **Terminal** (*Applications > Utilities*) and run these lines. Downloading and unzipping in Terminal avoids macOS's warning for programs from the internet:

```bash
cd ~
curl -L -o SecureOfflineTranscriber-portable-macos-arm64.zip https://github.com/hylhk23/SecureOfflineTranscriber/releases/download/v2.3.1/SecureOfflineTranscriber-portable-macos-arm64.zip
unzip -q SecureOfflineTranscriber-portable-macos-arm64.zip
SecureOfflineTranscriber/run.command
```

After that, double-click **`run.command`** in the `SecureOfflineTranscriber` folder to start the program; the Terminal window it opens can be closed once the program has started. `verify-files.command` checks every file.

If you downloaded the zip in a browser and unzipped it in Finder, macOS may say the program cannot be opened. `run.command` offers to fix this. If macOS will not open `run.command` either, run this once in Terminal, with the path of your folder:

```bash
xattr -dr com.apple.quarantine ~/Downloads/SecureOfflineTranscriber
```

It removes only the "downloaded from the internet" mark from that folder. On a Mac, press **Command** where the help says Ctrl, and **fn** with F5 to F9 on most keyboards.

**Check the download (optional):** `shasum -a 256 SecureOfflineTranscriber-portable-macos-arm64.zip`, and compare with the [v2.3.1 release page](https://github.com/hylhk23/SecureOfflineTranscriber/releases/tag/v2.3.1).

### First use

1. At the first start, choose **Download recommended set**. Tick **I also transcribe Cantonese or Mandarin** if you need those languages. Or choose **Add a model folder** if you already keep Whisper or SenseVoice models somewhere.
2. Open a recording with **Open...** or by dropping it on the window. The **Transcribe** button shows which model and language will be used.
3. Press **Transcribe** (F5). The transcript and your chosen formats (text with times and SRT subtitles, by default) are saved to `Documents\SOT Transcripts`.
4. Proofread with **F9** (play/pause), **F6** (replay the sentence) and **F8** (next unsure or *Not transcribed* line), then **File > Export** for Word or other formats.

Full help: press **F1** in the app, or open [`app/docs/HELP.html`](app/docs/HELP.html).

### Add your licence (use at work)
After you buy a commercial licence, you receive a licence file ending in `.key`. Copy it into the `SecureOfflineTranscriber` folder (the folder with `run.bat`), then open **Help > Licence** and choose **Check Again**, or restart the program. **Help > Licence** and **Help > About** then show your name. Use the file exactly as you received it: a changed file is not accepted.

### Update to a new version
Download and extract the new zip for your system. Before deleting the old folder, copy its **`data`** folder (settings and vocabulary) and **`models`** folder (downloaded models) into the new `SecureOfflineTranscriber` folder, replacing the empty ones, and copy your licence file (`.key`) if you have one. Transcripts in `Documents\SOT Transcripts` are not affected.

On a Mac, rename the old folder first, so the Terminal lines above unzip into a fresh folder: `mv ~/SecureOfflineTranscriber ~/SecureOfflineTranscriber-old`. Then copy `data` and `models` from `SecureOfflineTranscriber-old` into the new folder.

### Remove
Close the app. If you registered it under **Options > Advanced > File types**, click **Unregister** first. Run `create-shortcut.bat /remove` if you created shortcuts, then delete the `SecureOfflineTranscriber` folder. Keep a copy of your licence file (`.key`) if you have one. Your transcripts stay in `Documents\SOT Transcripts`. (Only if the program folder was read-only were settings kept in `%LOCALAPPDATA%\SecureOfflineTranscriber`; delete that too.)

On a Mac: quit the program and move the `SecureOfflineTranscriber` folder to the Bin. There is nothing to unregister. (If the folder was read-only, settings were kept in `~/Library/Application Support/SecureOfflineTranscriber`.)

---

## Troubleshooting

| Problem | What to do |
| --- | --- |
| "Windows protected your PC" or a security warning when running `run.bat` | This is Microsoft Defender SmartScreen, the Windows check on files downloaded from the internet. Unblock the zip (Windows: manual download, step 2) and extract it again. |
| "Some program files are missing" at start | The zip was not fully extracted, often because antivirus blocked a file. Delete the folder, extract again (7-Zip is the most reliable) and run `verify-files.bat`. **Windows Security > Protection history** shows any file it blocked. |
| `run.bat` does nothing, or asks for Python | Make sure the `python` folder is inside `SecureOfflineTranscriber`. Download the **portable** zip from Releases, not *Code > Download ZIP* (that is the source code only). `run-debug.bat` shows what goes wrong. |
| Model download fails at work | The network may block Hugging Face. Try **Options > Advanced > Proxy**, or download the models on another PC and use **Export model pack** / **Import model pack**. Offline Mode must be off to download. |
| Names come out wrong | Use a Whisper model and add the names as hotwords (**Edit > Add Names from Documents**), or add replacements in **Options > Vocabulary**. |
| Large parts of a recording have no text, or a warning says only a small share was recognised as speech | **Raw output** lists the stretches without text. Play them; if people talk there, go to **Options > Advanced > Voice detection**: lower **Speech threshold** (for example to 0.35) and keep **Check stretches without speech** ticked, or with a Whisper model tick **Voice detection off**. Turn Noise reduction off and choose **Transcribe > Start Again from the Beginning**. Version 2.2.0 could miss most of the speech on some long recordings; 2.2.1 (Mac) and 2.3.1 (Windows and Mac) fix this. |
| A *Not transcribed* line where nobody speaks | The check measures loudness, so a door, laughter or music can be marked. Click **Dismiss**, or delete the line. To report only longer stretches, raise **Options > Advanced > Transcript check > Shortest gap to report**, or untick the check. |
| Speaker names are wrong for some paragraphs | Click the name in the transcript, or press **Alt+1** to **Alt+9**, to give the paragraph to the right speaker; **Merge** joins two speakers that are one person. Paragraphs marked **(?)** are the ones to check first. |
| In a call recording every sentence appears twice, under both speakers | The recorder may leak one side into the other channel. Use **Average all channels** under **Options > Advanced > Audio > Channels**, then **Transcribe > Identify Speakers**. |
| **Help > Licence** says your licence file is not accepted | It says why. Use the `.key` file exactly as you received it, without editing it, and put it in the folder with `run.bat`. Then choose **Check Again**. |
| Transcription is slow | Use SenseVoiceSmall or Parakeet, keep Speed on **Fast**, and stop other heavy programs. You can **Stop** and **Resume** later. |
| AI summary: wrong decision, task or name | Click the point's time to hear it and correct the summary with **Edit**; add names under **Extra instructions** in Options > AI Summary, or try a 4B model. |
| An English word is spelt the wrong way for your country | Check **Options > Transcription > English spelling** (Automatic shows the country it found). Words whose spelling depends on the meaning stay as written when the sentence does not make the meaning clear; correct them by hand or add a replacement. |
| Your organization blocks programs in your user folders | Some IT policies only allow programs in approved locations. Ask your IT team. |
| Mac: "cannot be opened" or "Apple could not verify" | The folder still has the "downloaded from the internet" mark. Double-click `run.command` and accept its offer to remove the mark, or run the `xattr` line in [macOS](#macos-apple-silicon). |
| Mac: nothing happens, or an error about the processor | The Mac edition needs Apple silicon (M1 or newer) and macOS 14 or later; *Apple menu > About This Mac* shows both. `run-debug.command` shows what goes wrong. |

---

## For developers

The repository holds the Python source code. The portable zip on the Releases page adds the Python runtime, the libraries, `ffmpeg.exe` and the llama.cpp libraries for the AI summary.

```bat
git clone https://github.com/hylhk23/SecureOfflineTranscriber.git
cd SecureOfflineTranscriber
py -3.13 -m venv .venv
.venv\Scripts\pip install -r build\requirements.txt
rem put ffmpeg.exe in a folder named "ffmpeg" here, or on your PATH
.venv\Scripts\python app\OfflineTranscriber.py
```

Build the Windows zip with `build\build.bat` (on Windows or Linux); the Mac build, `python3 build/build_mac.py`, is paused while the Mac edition stays at 2.3.1. Run the tests with `python -m pytest tests`. Project layout, architecture, the build and the model list: [`docs/DEVELOPER.md`](docs/DEVELOPER.md).

---

## Support the project

Secure Offline Transcriber is built and maintained by one developer in spare time. It stays free for personal use: no ads, no account, no data collection. If it saves you time on your own notes, a coffee is a simple way to say thanks and helps pay for the time that goes into new features and fixes. If you use it at work, please buy a commercial licence at [software.4u.hk](https://software.4u.hk).

<p align="center">
  <a href="https://buymeacoffee.com/flyingturtle"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy me a coffee at buymeacoffee.com/flyingturtle" height="60"></a>
  <br>
  <a href="https://buymeacoffee.com/flyingturtle">buymeacoffee.com/flyingturtle</a>
</p>

**Other ways to help, at no cost:**
- Click **Star** at the top of this page, so other people can find the app.
- Share it with colleagues who transcribe meetings or interviews.
- Report a problem or suggest a feature under **Issues**.

## Licence: free for personal use, licence for work

Copyright © 2026 Neo Time Consulting.

- **Personal use is free.** Download, use and share the unmodified release package at no cost.
- **Use at work needs a commercial licence.** Use by or for a business or other organization, or for any commercial purpose, needs a commercial licence from Neo Time Consulting: buy it at [software.4u.hk](https://software.4u.hk). One licence covers one named person. You receive a licence file (`.key`) to put in the program folder; do not pass it on. A copy without a licence file shows *Unregistered copy – free for personal use* in Help > Licence and Help > About, and every feature works the same.
- These terms apply from 2.4.1 (Windows). Versions 2.3.1 and earlier, including the macOS edition 2.3.1, remain available under the licence they were released with.

Full terms: [LICENSE](LICENSE). Bundled third-party software and word data keep their own licences, and speech and summary models are downloaded under their owners' licences; see [THIRD-PARTY-LICENSES.txt](THIRD-PARTY-LICENSES.txt). Screenshots use a sample from the LibriSpeech corpus (CC BY 4.0).
