# MeetingScribe

MeetingScribe is a silent, fully offline Windows meeting recorder. It turns a mixed
Hindi / Gujarati / English call into a clean English transcript and a ready-to-paste
AI summary prompt.

## What it does

1. Records your **microphone** (`[Me]`) and **everything your computer plays**
   (`[Other]`, from WASAPI loopback) at the same time. No bots join the call and nothing
   shows up in Zoom, Meet or Teams.
2. When you click **Stop & Generate**, it translates both recordings to English with
   [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (`task="translate"`,
   CPU, INT8). This runs entirely on your PC and needs no internet.
3. It saves `transcript.txt` and `prompt.txt` to
   `Desktop\Meeting_Notes\YYYY-MM-DD_HH-MM-SS\`, copies the prompt to the clipboard
   and opens it in Notepad. Paste it into ChatGPT, Claude or Gemini to get a summary.

```mermaid
flowchart LR
    mic["Microphone"] --> rec["Two-channel WASAPI capture<br/>one shared timeline"]
    loop["Computer audio<br/>WASAPI loopback"] --> rec
    rec --> whisper["faster-whisper on the CPU<br/>INT8, translate to English"]
    whisper --> merge["Merge by time,<br/>drop echo duplicates"]
    merge --> out["transcript.txt<br/>prompt.txt"]
    models[("Models from one pinned commit")] -->|"SHA-256 checked by the installer"| whisper
```

## Models (downloaded once during setup, chosen in the app)

| Model | Size | Use when |
|-------|------|----------|
| Small (default) | ~250 MB | Any laptop with 4 GB+ RAM. Fast, good accuracy. |
| Medium | ~780 MB | Heavy accents. Needs 8 GB+ RAM and is slower. |
| Large-v3 | ~1.6 GB | Best accuracy. Needs a strong CPU and 16 GB+ RAM. Very slow on ordinary laptops. |

The models are the INT8 CTranslate2 conversions from
[`mukowaty/faster-whisper-int8`](https://huggingface.co/mukowaty/faster-whisper-int8),
pinned to one commit in `scripts/download_models.py`.

`MeetingScribe_Setup.exe` is small (the app only). During installation it downloads all three
models (~2.6 GB) from that pinned commit and checks each file's SHA-256. The download page shows
overall progress, speed, elapsed time and time left. Internet is needed only during setup: the
app itself never goes online. If a download fails or is cancelled, setup stops before installing
anything (exit code 7 in silent mode). Re-installing skips models that are already present and
verified. Uninstalling removes the models too.

## Project layout

```
MeetingScribe.py            entry point (PyInstaller script)
meeting_scribe/
  audio.py                  dual-channel WASAPI capture (PyAudioWPatch)
  transcriber.py            faster-whisper wrapper, merge + echo removal
  prompt.py                 executive-assistant prompt builder
  output.py                 session folders, clipboard, Notepad
  models.py                 model catalog + hardware warnings
  paths.py                  dev/frozen path resolution, Desktop lookup
  crash.py                  global exception hooks -> crash.log + popup
  gui.py                    tkinter UI
  selftest.py               headless self-test used by CI
packaging/
  MeetingScribe.spec        PyInstaller --onedir --noconsole spec
  MeetingScribe.iss         Inno Setup per-user installer that downloads the models
scripts/download_models.py  fetches + verifies the INT8 models (dev use)
scripts/gen_model_manifest.py  writes the installer's download list (URLs, sizes, SHA-256)
.github/workflows/build-windows.yml
```

## Building

Builds only run on GitHub Actions (`windows-latest`):

```
gh workflow run build-windows.yml
gh run watch
gh run download <run-id> -n MeetingScribe_Setup -D release/
```

## Running from source on Windows (development)

```
py -3.11 -m pip install -r requirements.txt
py -3.11 scripts\download_models.py --dest models
py -3.11 MeetingScribe.py
```

The unit tests for the pure logic also run on Linux and macOS: `python -m pytest`.

## License

[MIT](LICENSE)
