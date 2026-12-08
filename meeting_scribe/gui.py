"""tkinter UI. All slow work (opening devices, loading models, transcribing) runs in worker
threads; workers talk to the UI only through ``self.post`` so Tk is touched from one thread."""

from __future__ import annotations

import json
import logging
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from . import APP_NAME, __version__, crash
from .audio import Recorder, RecorderError
from .models import DEFAULT_MODEL, MODEL_OPTIONS, is_installed
from .output import copy_to_clipboard, open_folder, open_in_notepad, session_dir_for
from .paths import models_dir, notes_root, resource_dir, settings_path
from .pipeline import SessionResult, generate_session_outputs
from .transcriber import ModelNotFoundError, Transcriber, format_timestamp

log = logging.getLogger(__name__)

IDLE, STARTING, RECORDING, PROCESSING = "idle", "starting", "recording", "processing"
WARN_COLOUR = "#b45309"
DANGER_COLOUR = "#b91c1c"
OK_COLOUR = "#15803d"
REC_COLOUR = "#dc2626"


def _load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(data: dict) -> None:
    try:
        settings_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("Could not save settings: %s", exc)


class MeetingScribeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.models_root = models_dir()
        self.transcriber = Transcriber(self.models_root)
        self.state = IDLE
        self.recorder: Recorder | None = None
        self.session_dir: Path | None = None
        self.started_at: datetime | None = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._dead_warned: set[str] = set()

        settings = _load_settings()
        initial_model = settings.get("model", DEFAULT_MODEL)
        if initial_model not in {m.key for m in MODEL_OPTIONS} or not is_installed(self.models_root, initial_model):
            initial_model = DEFAULT_MODEL
        self.model_var = tk.StringVar(value=initial_model)
        self.delete_audio_var = tk.BooleanVar(value=bool(settings.get("delete_audio", True)))

        root.report_callback_exception = self._tk_exception
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build_ui()
        self._refresh_controls()
        self._check_models()
        root.after(100, self._pump)

    # ------------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        root = self.root
        root.title(f"{APP_NAME} - Meeting Recorder")
        root.resizable(False, False)
        icon = resource_dir() / "assets" / "icon.ico"
        if sys.platform == "win32" and icon.is_file():
            try:
                root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

        base_font = ("Segoe UI", 10) if sys.platform == "win32" else ("TkDefaultFont", 10)
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("TLabel", font=base_font)
        style.configure("TRadiobutton", font=(base_font[0], 10, "bold"))
        style.configure("TCheckbutton", font=base_font)
        style.configure("Big.TButton", font=(base_font[0], 12, "bold"), padding=(14, 10))
        style.configure("Title.TLabel", font=(base_font[0], 16, "bold"))
        style.configure("Timer.TLabel", font=(base_font[0], 34, "bold"))
        style.configure("Hint.TLabel", font=(base_font[0], 9), foreground="#4b5563")

        outer = ttk.Frame(root, padding=18)
        outer.grid(sticky="nsew")

        ttk.Label(outer, text=APP_NAME, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            outer,
            text="Records your call silently, translates it to English on this PC (no internet), "
            "and prepares an AI summary prompt for you.",
            style="Hint.TLabel",
            wraplength=480,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(0, 12))

        # --- model selector -----------------------------------------------------------
        model_box = ttk.LabelFrame(outer, text=" 1. Choose accuracy ", padding=(12, 8))
        model_box.grid(row=2, column=0, sticky="ew")
        self.model_buttons: dict[str, ttk.Radiobutton] = {}
        colours = {"small": OK_COLOUR, "medium": WARN_COLOUR, "large-v3": DANGER_COLOUR}
        for i, option in enumerate(MODEL_OPTIONS):
            installed = is_installed(self.models_root, option.key)
            text = option.label + ("" if installed else "  (not installed)")
            rb = ttk.Radiobutton(model_box, text=text, value=option.key, variable=self.model_var,
                                 command=self._save_current_settings)
            rb.grid(row=i * 2, column=0, sticky="w", pady=(6 if i else 0, 0))
            if not installed:
                rb.state(["disabled"])
            self.model_buttons[option.key] = rb
            tk.Label(
                model_box,
                text=option.warning,
                fg=colours[option.key],
                font=(base_font[0], 9),
                wraplength=440,
                justify="left",
                anchor="w",
            ).grid(row=i * 2 + 1, column=0, sticky="w", padx=(24, 0))

        # --- recording controls -------------------------------------------------------
        rec_box = ttk.LabelFrame(outer, text=" 2. Record your meeting ", padding=(12, 8))
        rec_box.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        rec_box.columnconfigure(0, weight=1)
        rec_box.columnconfigure(1, weight=1)

        self.timer_label = ttk.Label(rec_box, text="00:00", style="Timer.TLabel", anchor="center")
        self.timer_label.grid(row=0, column=0, columnspan=2, pady=(0, 6))

        self.start_btn = ttk.Button(rec_box, text="●  Start Recording", style="Big.TButton", command=self.on_start)
        self.start_btn.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        self.stop_btn = ttk.Button(rec_box, text="■  Stop & Generate", style="Big.TButton", command=self.on_stop)
        self.stop_btn.grid(row=1, column=1, sticky="ew", padx=(6, 0))

        self.delete_check = ttk.Checkbutton(
            rec_box,
            text="Delete raw audio (.wav) after generating transcript",
            variable=self.delete_audio_var,
            command=self._save_current_settings,
        )
        self.delete_check.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))

        # --- status -------------------------------------------------------------------
        status_box = ttk.Frame(outer)
        status_box.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        status_box.columnconfigure(0, weight=1)
        self.status_label = tk.Label(
            status_box,
            text="Ready. Click “Start Recording” when your meeting begins.",
            font=(base_font[0], 10),
            wraplength=480,
            justify="left",
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(status_box, mode="determinate", maximum=100)
        self.progress.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        footer = ttk.Frame(outer)
        footer.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Button(footer, text="Open Meeting Notes folder", command=self._open_notes).grid(row=0, column=1, sticky="e")
        ttk.Label(footer, text=f"v{__version__}", style="Hint.TLabel").grid(row=0, column=0, sticky="w")

    # ------------------------------------------------------------------ thread plumbing
    def post(self, fn, *args) -> None:
        """Run ``fn(*args)`` on the Tk thread (safe to call from any thread)."""
        self._ui_queue.put((fn, args))

    def _pump(self) -> None:
        try:
            while True:
                fn, args = self._ui_queue.get_nowait()
                try:
                    fn(*args)
                except Exception:  # noqa: BLE001
                    crash.report_exception(*sys.exc_info(), where="UI update")
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _tk_exception(self, exc_type, exc, tb) -> None:
        crash.report_exception(exc_type, exc, tb, where="UI")

    # ------------------------------------------------------------------ helpers
    def _set_status(self, text: str, colour: str = "black") -> None:
        self.status_label.configure(text=text, fg=colour)

    def _set_progress(self, fraction: float) -> None:
        self.progress.configure(value=max(0.0, min(1.0, fraction)) * 100)

    def _set_state(self, state: str) -> None:
        self.state = state
        self._refresh_controls()

    def _refresh_controls(self) -> None:
        idle = self.state == IDLE
        self.start_btn.state(["!disabled"] if idle else ["disabled"])
        self.stop_btn.state(["!disabled"] if self.state == RECORDING else ["disabled"])
        for key, rb in self.model_buttons.items():
            usable = idle and is_installed(self.models_root, key)
            rb.state(["!disabled"] if usable else ["disabled"])
        self.delete_check.state(["!disabled"] if self.state in (IDLE, RECORDING) else ["disabled"])
        self.timer_label.configure(foreground=REC_COLOUR if self.state == RECORDING else "")

    def _save_current_settings(self) -> None:
        _save_settings({"model": self.model_var.get(), "delete_audio": bool(self.delete_audio_var.get())})

    def _check_models(self) -> None:
        if not any(is_installed(self.models_root, m.key) for m in MODEL_OPTIONS):
            self._set_status(
                f"No speech models were found in {self.models_root}. Please reinstall MeetingScribe.",
                DANGER_COLOUR,
            )
            self.start_btn.state(["disabled"])

    def _open_notes(self) -> None:
        try:
            open_folder(notes_root())
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not open the folder:\n{exc}", parent=self.root)

    # ------------------------------------------------------------------ start
    def on_start(self) -> None:
        if self.state != IDLE:
            return
        key = self.model_var.get()
        if not is_installed(self.models_root, key):
            messagebox.showerror(APP_NAME, f"The {key} model is not installed. Please reinstall.", parent=self.root)
            return
        self._save_current_settings()
        self.started_at = datetime.now()
        self.session_dir = session_dir_for(self.started_at)
        self._dead_warned.clear()
        self._set_progress(0)
        self._set_state(STARTING)
        self._set_status("Starting the recording...")
        threading.Thread(target=self._start_worker, args=(self.session_dir, key), name="start-recording",
                         daemon=True).start()

    def _start_worker(self, session_dir: Path, key: str) -> None:
        recorder = Recorder(session_dir)
        try:
            recorder.start()
        except RecorderError as exc:
            self.post(self._start_failed, str(exc))
            return
        self.post(self._start_ok, recorder)
        # Warm up the model while the meeting runs so "Stop & Generate" is quicker.
        try:
            self.transcriber.load(key)
        except Exception as exc:  # noqa: BLE001 - reported again (properly) when processing
            log.warning("Model preload failed: %s", exc)

    def _start_failed(self, message: str) -> None:
        self._set_state(IDLE)
        self._set_status("Could not start recording.", DANGER_COLOUR)
        try:
            if self.session_dir and self.session_dir.is_dir() and not any(self.session_dir.iterdir()):
                self.session_dir.rmdir()
        except OSError:
            pass
        messagebox.showerror(APP_NAME, message, parent=self.root)

    def _start_ok(self, recorder: Recorder) -> None:
        self.recorder = recorder
        self._set_state(RECORDING)
        status = "● Recording... You can minimise this window. Click “Stop & Generate” when the meeting ends."
        if recorder.warnings:
            self._set_status(status + "\n⚠ " + "\n⚠ ".join(recorder.warnings), WARN_COLOUR)
        else:
            self._set_status(status, REC_COLOUR)
        self._tick()

    def _tick(self) -> None:
        if self.state != RECORDING or self.recorder is None:
            return
        self.timer_label.configure(text=format_timestamp(self.recorder.elapsed()))
        dead = [c for c in self.recorder.dead_channels() if c not in self._dead_warned]
        if dead:
            self._dead_warned.update(dead)
            names = ", ".join("microphone" if c == "mic" else "computer sound" for c in dead)
            self._set_status(
                f"⚠ The {names} stopped recording (device unplugged?). The rest is still being "
                "recorded - click “Stop & Generate” to keep what was captured.",
                WARN_COLOUR,
            )
        self.root.after(250, self._tick)

    # ------------------------------------------------------------------ stop + generate
    def on_stop(self) -> None:
        if self.state != RECORDING or self.recorder is None:
            return
        recorder, self.recorder = self.recorder, None
        self._set_state(PROCESSING)
        self._set_status("Finishing the recording...")
        args = (recorder, self.model_var.get(), bool(self.delete_audio_var.get()), self.session_dir, self.started_at)
        threading.Thread(target=self._process_worker, args=args, name="generate", daemon=True).start()

    def _process_worker(self, recorder: Recorder, key: str, delete_audio: bool, session_dir: Path,
                        started_at: datetime) -> None:
        try:
            channel_results = recorder.stop()
            warnings = [r.error for r in channel_results.values() if r.error]
            result = generate_session_outputs(
                self.transcriber,
                key,
                session_dir,
                started_at,
                delete_audio,
                status=lambda m: self.post(self._set_status, m),
                progress=lambda p: self.post(self._set_progress, p),
            )
            result.warnings[:0] = warnings
            self.post(self._done, result)
        except ModelNotFoundError as exc:
            self.post(self._failed, str(exc))
        except Exception:  # noqa: BLE001
            crash.report_exception(*sys.exc_info(), where="generate transcript")
            self.post(self._failed, None)

    def _failed(self, message: str | None) -> None:
        self._set_state(IDLE)
        self._set_progress(0)
        self.timer_label.configure(text="00:00")
        self._set_status(
            f"The transcript could not be created. Your audio was kept in:\n{self.session_dir}",
            DANGER_COLOUR,
        )
        if message:
            messagebox.showerror(APP_NAME, message, parent=self.root)

    def _done(self, result: SessionResult) -> None:
        copied = copy_to_clipboard(result.prompt_text, self.root)
        open_in_notepad(result.prompt_path)
        self._set_state(IDLE)
        self.timer_label.configure(text="00:00")
        lines = [
            "✔ Done! " + ("The AI prompt is copied to your clipboard - paste it (Ctrl+V) into "
                               "ChatGPT, Claude or Gemini." if copied else "The AI prompt is open in Notepad."),
            f"Saved in: {result.session_dir}",
        ]
        lines += [f"⚠ {w}" for w in result.warnings]
        self._set_status("\n".join(lines), OK_COLOUR if not result.warnings else WARN_COLOUR)

    # ------------------------------------------------------------------ close
    def on_close(self) -> None:
        if self.state == RECORDING:
            if not messagebox.askyesno(
                APP_NAME,
                "A recording is in progress.\n\nQuit without creating a transcript? "
                f"The audio recorded so far will be kept in:\n{self.session_dir}",
                parent=self.root,
            ):
                return
            if self.recorder is not None:
                try:
                    self.recorder.stop()
                except Exception:  # noqa: BLE001
                    log.exception("Stopping recorder on exit failed")
        elif self.state in (PROCESSING, STARTING):
            if not messagebox.askyesno(
                APP_NAME,
                "MeetingScribe is still working.\n\nQuit anyway? The transcript will not be created "
                "(the audio will be kept).",
                parent=self.root,
            ):
                return
        self._save_current_settings()
        self.root.destroy()


def run() -> None:
    root = tk.Tk()
    MeetingScribeApp(root)
    root.mainloop()

