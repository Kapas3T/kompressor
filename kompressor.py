#!/usr/bin/env python3
"""Kompressor: turns every recording in the input folder into a clean MP3 in the output folder.

Cuts the blanks, trims both ends, levels the loudness. Run it with:  python3 kompressor.py
Needs ffmpeg, pacat (pulseaudio-utils), python3-tk, python3-numpy, python3-pil and python3-pil.imagetk.
The Windows build brings its own ffmpeg, ffprobe and ffplay.
"""
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import engine
import hardware as hw
from engine import AudioError, Settings

__version__ = "1.0.0"

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"


def folders():
    """(input, output). From source: next to this file. Installed: in the user's Documents."""
    if not getattr(sys, "frozen", False):
        return HERE / "input", HERE / "output"
    documents = Path.home() / "Documents"
    if os.name == "nt":
        import ctypes
        path = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, path) == 0:  # 5: CSIDL_PERSONAL
            documents = Path(path.value)
    return documents / "Kompressor" / "Input", documents / "Kompressor" / "Output"


def open_folder(path):
    if os.name == "nt":
        os.startfile(path)
    elif opener := shutil.which("xdg-open"):
        subprocess.Popen([opener, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def size_text(size):
    if size < 999_500:
        return f"{size / 1000:.0f} kB"
    if size < 999_500_000:
        return f"{size / 1e6:.1f} MB" if size < 99.95e6 else f"{size / 1e6:.0f} MB"
    return f"{size / 1e9:.2f} GB"


class AudioFile:
    """One file from the input folder, with its own settings and output name."""

    def __init__(self, source, rack):
        self.source, self.stem = source, engine.clean_name(source.path.stem) or "audio"
        self.display = os.fsencode(source.path.name).decode("utf-8", "replace")
        self.settings, self.auto_threshold = Settings(), True
        self.analysis, self.error, self.status = None, None, ""
        self.name = tk.StringVar(rack, self.stem)        # its own output name
        self.batch_name = tk.StringVar(rack, self.stem)  # the one from the batch pattern
        self.entry = hw.paper_entry(rack.canvas, textvariable=self.name)
        self._lock = threading.Lock()

    def ensure_analysed(self, cancel):
        """Called from worker threads; the second caller waits for the first."""
        with self._lock:
            if self.analysis is None:
                analysis = engine.analyse(self.source, cancel)
                if self.auto_threshold:
                    self.settings.threshold = engine.suggest_threshold(analysis)
                self.analysis = analysis
            return self.analysis

    def details(self):
        duration = self.analysis.duration if self.analysis else self.source.duration
        return {"duration": "…" if duration is None else hw.clock(duration), "format": self.source.format,
                "size": size_text(self.source.size), "status": self.status}


class App:
    MIN = 1170, 720

    def __init__(self, root, input_dir, output_dir):
        self.root, self.input, self.output = root, Path(input_dir), Path(output_dir)
        self.input.mkdir(parents=True, exist_ok=True)
        self.output.mkdir(parents=True, exist_ok=True)
        self.files, self.selected = [], None
        self.batch_settings, self.batch_touched, self._idle_settings = Settings(), False, Settings()
        self.keep, self.message = [], ""
        self.preview, self.cue = None, 0.0
        self.inbox = queue.Queue()  # functions sent by worker threads, run by the window
        self.readers = ThreadPoolExecutor(3)      # the file you are looking at
        self.background = ThreadPoolExecutor(4)
        self.writers = ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) // 2)))
        self.left, self.failures, self.converted, self.cancel = 0, [], 0, threading.Event()
        self.quit = threading.Event()
        self._loaded, self._last_seen, self._probing, self._next_scan = {}, None, False, 0.0
        self._refresh_job = self._resize_job = self._replay_job = None
        self._laid_out, self._closed = None, False

        root.title("Kompressor")
        height = min(880, root.winfo_screenheight() - 90)
        root.geometry(f"1200x{max(height, self.MIN[1])}")
        root.minsize(*self.MIN)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        root.update_idletasks()
        self._layout(*map(int, root.geometry().split("+")[0].split("x")))
        self.face.bind("<Configure>", self._resized)
        root.bind("<Button-1>", self._clicked_anywhere)
        root.bind("<space>", self._space)
        self.rack.canvas.bind("<ButtonPress-1>", lambda e: None if self.files else open_folder(self.input), add="+")
        self.screen.bind("<ButtonPress-1>", lambda e: open_folder(self.output))
        self._refresh_names()
        self.refresh()
        self._tick()

    # ------------------------------------------------------------ building the panel

    def _build(self):
        self.face = face = tk.Canvas(self.root, highlightthickness=0, bd=0, bg="#bcbebb")
        self.face.pack(fill="both", expand=True)
        self._plate_item = face.create_image(0, 0, anchor="nw")

        self.screen = hw.Display(face, 620, 32)
        self.screen.configure(cursor="hand2")  # a click opens the output folder
        self.rack = hw.Rack(face, self.select)
        self.batch = hw.Switch(face, "This file", "All files", self.set_batch)
        self.pattern_text = tk.StringVar(face, "*")
        self.pattern_paper = tk.Frame(face, bd=0)
        self.pattern = hw.paper_entry(self.pattern_paper, textvariable=self.pattern_text)
        self.pattern.place(x=10, y=2, relwidth=1, width=-20, relheight=1, height=-4)
        self.pattern_text.trace_add("write", lambda *a: self._refresh_names())

        self.dial = hw.Knob(face, 112, lambda v: self.change(kbps=v), choices=engine.BITRATES, default=96, cap=True)
        self.meter = hw.Meter(face, 176, 106)
        self.hint = hw.Display(face, 176, 54, size=15, lines=2, anchor="center")
        self.threshold = hw.Fader(face, 222, lambda v: self.change(threshold=float(v)), -70, -10, 1, -40.0, range(-70, 0, 10))
        self.threshold_readout = hw.Readout(face, 80, 3, "dB")
        self.margin_in = hw.Knob(face, 58, lambda v: self.change(margin_in=v), hi=2.0, step=0.05, default=0.1)
        self.margin_out = hw.Knob(face, 58, lambda v: self.change(margin_out=v), hi=2.0, step=0.05, default=0.2)
        self.margin_in_readout, self.margin_out_readout = hw.Readout(face, 66, 3, "s"), hw.Readout(face, 66, 3, "s")
        # taper: the first seconds get most of the knob's travel, even in an hour-long file
        self.trim_start = hw.Knob(face, 78, lambda v: self.change(start=v), step=0.1, taper=3, cap=True)
        self.trim_end = hw.Knob(face, 78, lambda v: self.change(end=v), step=0.1, taper=3, cap=True)
        self.start_readout, self.end_readout = hw.Readout(face, 100, 5, "s"), hw.Readout(face, 100, 5, "s")
        self.normalize = hw.TickBox(face, 160, "Normalise", lambda v: self.change(normalize=v))
        self.convert_one = hw.Key(face, 168, 46, "Convert this file", lambda: self.convert([self.selected]))
        self.convert_all = hw.Key(face, 168, 64, "Convert all", self._convert_all, hw.YELLOW, 18)

        self.scope = hw.Scope(face, self.play)
        self.play_button = hw.Key(face, 92, 34, "Play", self._play_or_stop)
        self.lengths = hw.Display(face, 210, 30, size=15, anchor="center")

    def _resized(self, e):
        if (e.width, e.height) != self._laid_out:
            if self._resize_job:
                self.root.after_cancel(self._resize_job)
            self._resize_job = self.root.after(60, lambda: self._layout(e.width, e.height))

    def _layout(self, w, h):
        self._resize_job, self._laid_out = None, (w, h)
        m, inner = 28, w - 56
        spare = max(0, h - 720)
        wave_h = 150 + int(spare * 0.35)
        wave_y = h - 58 - wave_h
        ctl_y = wave_y - 14 - 208
        strip_y = ctl_y - 54
        bay_y = 78
        bay_h = strip_y - 8 - bay_y

        p = hw.Plate(w, h)
        for cx, cy in [(14, 14), (w - 14, 14), (14, h - 14), (w - 14, h - 14)]:
            p.screw(cx, cy)
        p.text(m + 6, 16, "Kompressor", 24, 650)
        p.recess(w - m - 620, 14, 620, 32, 5)
        p.recess(m, bay_y, inner, bay_h, 4)

        # list headings sit exactly over the columns
        self.rack.w = inner - 14
        cols = self.rack.columns()
        p.text(m + cols["name"], 56, "Input file", 14, 600)
        for key, label in [("duration", "Duration"), ("format", "Format"), ("size", "Size")]:
            p.text(m + cols[key], 56, label, 14, 600, anchor="ra")
        p.text(m + cols["label"], 56, "Output name", 14, 600)

        # batch strip
        p.text(m, strip_y + 18, "Settings and names for", 15, 600, anchor="lm")
        batch_x = m + 164
        label_x = batch_x + self.batch.w + 112
        p.text(label_x - 12, strip_y + 18, "Name pattern", 15, 600, anchor="rm")
        p.recess(label_x, strip_y + 3, 256, 30, 3, 2)
        p.text(label_x + 270, strip_y + 18, "* is the original name, # is a number", 14, 450, anchor="lm")
        p.groove(m, ctl_y - 8, w - m, ctl_y - 8)

        # four control groups share the spare width
        widths = [372, 302, 212, 168]
        gap = (inner - sum(widths)) / 3
        xs, x = [], m
        for i, width in enumerate(widths):
            xs.append(round(x))
            x += width + gap
            if i < 3:
                p.groove(round(x - gap / 2), ctl_y + 4, round(x - gap / 2), ctl_y + 200)
        a, b, c, d = xs
        y = ctl_y
        p.text(a, y + 2, "Compression", 16, 650)
        dial_x, dial_y = a + 94, y + 116
        p.dial_scale(dial_x, dial_y, 62, 9, engine.BITRATES, 13)
        p.text(dial_x, dial_y + 78, "kbps", 13, anchor="mm")
        p.recess(a + 196, y + 30, 176, 106, 5)
        p.recess(a + 196, y + 148, 176, 54, 5)

        p.text(b, y + 2, "Blank detection", 16, 650)
        p.recess(b + 222, y + 44, 80, 32, 5)
        for kx, label in [(b, "In margin"), (b + 156, "Out margin")]:
            p.dial_scale(kx + 38, y + 152, 33, 5, ("0", "1", "2"), 12)
            p.text(kx + 80, y + 118, label, 14, 550)
            p.recess(kx + 80, y + 140, 66, 32, 5)

        p.text(c, y + 2, "Trim", 16, 650)
        for kx, label in [(c + 50, "Start"), (c + 162, "End")]:
            p.text(kx, y + 30, label, 14, 550, anchor="mm")
            p.dial_scale(kx, y + 94, 43, 11)
            p.recess(kx - 50, y + 164, 100, 32, 5)

        p.recess(m, wave_y, inner, wave_h, 6)
        bottom = h - 28
        x = m + 112
        for colour, label in [(hw.PHOSPHOR, "Kept"), (hw.AMBER, "Blank, removed"), (hw.RED, "Trimmed off")]:
            p.chip(x, bottom - 6, colour)
            p.text(x + 26, bottom, label, 14, 500, anchor="lm")
            x += 26 + hw.font(14, 500).getlength(label) + 24
            x = round(x)
        p.text(x + 10, bottom, "Scroll to zoom, Shift and scroll to move along", 14, 450, anchor="lm", alpha=190)
        p.recess(w - m - 210, bottom - 15, 210, 30, 5)

        plate = p.finish()
        self._plate = hw.ImageTk.PhotoImage(plate)
        self.face.itemconfigure(self._plate_item, image=self._plate)

        self.screen.mount(plate, w - m - 620, 14)
        self.rack.place(x=m, y=bay_y, width=inner, height=bay_h)
        self.rack.resize(inner, bay_h)
        self.batch.mount(plate, batch_x, strip_y + 2)
        self.pattern_paper.place(x=label_x, y=strip_y + 3, width=256, height=30)
        self.dial.mount(plate, dial_x - self.dial.w // 2, dial_y - self.dial.h // 2)
        self.meter.mount(plate, a + 196, y + 30)
        self.hint.mount(plate, a + 196, y + 148)
        self.threshold.mount(plate, b - 8, y + 26)
        self.threshold_readout.mount(plate, b + 222, y + 44)
        for kx, knob, readout in [(b, self.margin_in, self.margin_in_readout), (b + 156, self.margin_out, self.margin_out_readout)]:
            knob.mount(plate, kx, y + 152 - knob.h // 2)
            readout.mount(plate, kx + 80, y + 140)
        for kx, knob, readout in [(c + 50, self.trim_start, self.start_readout), (c + 162, self.trim_end, self.end_readout)]:
            knob.mount(plate, kx - knob.w // 2, y + 94 - knob.h // 2)
            readout.mount(plate, kx - 50, y + 164)
        self.normalize.mount(plate, d, y + 10)
        self.convert_one.mount(plate, d, y + 66)
        self.convert_all.mount(plate, d, y + 130)
        self.scope.mount(m, wave_y, inner, wave_h)
        self.play_button.mount(plate, m, bottom - 17)
        self.lengths.mount(plate, w - m - 210, bottom - 15)

    # ------------------------------------------------------------ state

    @property
    def settings(self):
        """Whatever the controls act on right now."""
        if self.batch.value:
            return self.batch_settings
        return self.selected.settings if self.selected else self._idle_settings

    def change(self, **values):
        for key, value in values.items():
            setattr(self.settings, key, value)
        if self.batch.value:
            self.batch_touched = True
        elif self.selected and "threshold" in values:
            self.selected.auto_threshold = False
        for f in self.files if self.batch.value else [self.selected]:
            if f and f.status in ("Done", "Failed") and not self.converting:
                f.status = ""
                self.rack.update_file(f)
        if self._refresh_job is None:
            self._refresh_job = self.root.after_idle(self.refresh)
        if self.preview:  # let the ear follow the knob
            if self._replay_job:
                self.root.after_cancel(self._replay_job)
            self._replay_job = self.root.after(250, self._replay)

    def refresh(self):
        """Bring every control, the waveform and the size hint in line with the settings."""
        if self._refresh_job:
            self.root.after_cancel(self._refresh_job)
            self._refresh_job = None
        s, f = self.settings, self.selected
        durations = [self._duration(x) for x in (self.files if self.batch.value else [f] if f else [])]
        longest = max(durations, default=0)
        self.trim_start.set_range(longest, longest - s.end)
        self.trim_end.set_range(longest, longest - s.start)
        for control, value in [(self.dial, s.kbps), (self.threshold, s.threshold), (self.margin_in, s.margin_in),
                               (self.margin_out, s.margin_out), (self.trim_start, s.start), (self.trim_end, s.end),
                               (self.normalize, s.normalize)]:
            control.set(value)
        self.threshold_readout.set(f"{s.threshold:.0f}")
        self.margin_in_readout.set(f"{s.margin_in:.2f}")
        self.margin_out_readout.set(f"{s.margin_out:.2f}")
        for readout, value in [(self.start_readout, s.start), (self.end_readout, s.end)]:
            readout.set(f"{value:.2f}" if value < 60 else hw.clock(value, 1) if value < 3600 else hw.clock(value))
        self.meter.set(engine.heaviness(s.kbps, f.source.channels if f else 2))

        if f and f.analysis:
            self.keep = engine.keep_segments(f.analysis, s)
            total = f.analysis.duration
            self.scope.note("")
            self.scope.update_cuts(self.keep, (min(s.start, total), max(total - s.end, 0)), s.threshold)
            self.lengths.set(f"{hw.clock(total)} → {hw.clock(self.kept_seconds())}" if self.keep else f"{hw.clock(total)} → nothing")
        else:
            self.keep = []
            self.lengths.set("")
            self.scope.note(f.error or f"Reading {f.display}…" if f else "The waveform of the selected file appears here")
        self.hint.set(*self.hint_text())

    @staticmethod
    def _duration(f):
        return f.analysis.duration if f.analysis else f.source.duration or 0

    def kept_seconds(self):
        return engine.kept_duration(self.keep)

    def hint_text(self):
        """('12.1 MB → 1.4 MB', '88 % smaller') for the selected file, or for all of them in batch mode."""
        files = self.files if self.batch.value else [self.selected] if self.selected else []
        readable = [f for f in files if not f.error]
        ready = [f for f in readable if f.analysis]
        if not readable:
            return ("No file", "")
        if len(ready) < len(readable):
            return ("Reading…", f"{len(ready)} of {len(readable)} files" if len(readable) > 1 else "")
        before = sum(f.source.size for f in ready)
        after = 0
        for f in ready:
            keep = engine.keep_segments(f.analysis, self.settings)
            after += engine.estimate_size(keep, self.settings.kbps) if keep else 0
        if not after:
            return (f"{size_text(before)} → nothing", "all blank or trimmed")
        change = round((after / before - 1) * 100)
        return (f"{size_text(before)} → {size_text(after)}", f"{abs(change)} % {'bigger' if change > 0 else 'smaller'}")

    def say(self, text):
        self.message = text
        self.screen.set(text)

    def select(self, f):
        if f is self.selected:
            return
        self.stop()
        self.selected, self.cue = f, 0.0
        self.rack.select(f)
        self._show_wave()
        self.refresh()
        if f and not f.analysis and not f.error:
            self.readers.submit(self._analyse, f)

    def _show_wave(self):
        a = self.selected.analysis if self.selected else None
        self.scope.load(a.peaks if a else None, a.duration if a else 0.0)
        self.scope.redraw()

    def _analyse(self, f):
        try:
            f.ensure_analysed(self.quit)
        except engine.Cancelled:
            return
        except AudioError as e:
            f.error = str(e)
        self.inbox.put(lambda: self._analysed(f))

    def _analysed(self, f):
        self.rack.update_file(f)
        if f is self.selected:
            if self.batch.value and not self.batch_touched:
                self.batch_settings = replace(f.settings)
            self._show_wave()
        if f is self.selected or self.batch.value:
            self.refresh()

    # ------------------------------------------------------------ batch mode and names

    def set_batch(self, on):
        """On: one set of settings and a name pattern for every file. Off: each file gets its own back."""
        self._commit_names()
        if on:
            if not self.batch_touched:  # start from the file that was just tuned
                self.batch_settings = replace(self.selected.settings if self.selected else self._idle_settings)
            for f in self.files:
                self._read_in_background(f)
        self._refresh_names()
        self.refresh()
        if self.preview:
            self._replay()

    def _read_in_background(self, f):
        if not f.analysis and not f.error:
            self.background.submit(self._analyse, f)

    def _refresh_names(self):
        on = self.batch.value
        self.pattern.configure(state="normal" if on else "disabled")
        self.pattern_paper.configure(bg=hw.hexa(hw.PAPER if on else hw.PAPER_OFF))
        for f, name in zip(self.files, engine.batch_names(self.pattern_text.get(), [f.stem for f in self.files])):
            f.batch_name.set(name)
            f.entry.configure(textvariable=f.batch_name if on else f.name, state="readonly" if on else "normal")

    def _commit_names(self):
        for f in self.files:
            self._commit_name(f)

    def _commit_name(self, f):
        """Make a typed name safe and different from every other one."""
        others = [x.name.get() for x in self.files if x is not f]
        f.name.set(engine.unique_names([*dict.fromkeys(others), engine.clean_name(f.name.get()) or f.stem])[-1])

    # ------------------------------------------------------------ input folder

    def _scan(self):
        """Pick up new, changed and removed files once the folder has stopped changing."""
        now = {}
        try:
            with os.scandir(self.input) as entries:
                for e in entries:
                    if not e.name.startswith(".") and not e.name.endswith(":Zone.Identifier") and e.is_file():
                        now[e.name] = e.stat().st_size, e.stat().st_mtime_ns
        except OSError:
            pass  # folder or file went away mid-look; the next scan sorts it out
        steady = self._last_seen is None or now == self._last_seen
        self._last_seen = now
        if steady and not self._probing and (now != self._loaded or not now and not self.message):
            self._probing = True
            fresh = [name for name, stamp in now.items() if self._loaded.get(name) != stamp]
            self.readers.submit(self._probe, now, fresh)

    def _probe(self, now, fresh):
        def look(name):
            try:
                return engine.probe(self.input / name)
            except (AudioError, OSError, ValueError):
                return None
        with ThreadPoolExecutor(8) as pool:
            found = dict(zip(fresh, pool.map(look, fresh)))
        self.inbox.put(lambda: self._folder_changed(now, found))

    def _folder_changed(self, now, found):
        self._probing, self._loaded = False, now
        old = {f.source.path.name: f for f in self.files}
        files = [f for name, f in old.items() if name in now and name not in found]
        for name, source in found.items():
            if source:
                f = AudioFile(source, self.rack)
                for sequence in ("<Return>", "<FocusOut>"):
                    f.entry.bind(sequence, lambda e, f=f: None if self.batch.value else self._commit_name(f))
                f.entry.bind("<Button-1>", lambda e, f=f: self.select(f), add="+")
                self.rack.bind_wheel(f.entry)
                if name in old:
                    f.name.set(old[name].name.get())
                    f.settings, f.auto_threshold = old[name].settings, old[name].auto_threshold
                files.append(f)
        files.sort(key=lambda f: [int(t) if t.isdecimal() else t for t in re.split(r"(\d+)", f.display.casefold())])
        self.files = files
        for name, source in found.items():
            for f in files:
                if source and f.source is source:
                    self._commit_name(f)
        self.rack.set_files(files, f"Put audio files in {self.input}\nThey show up here by themselves. Click to open the folder.")
        if self.selected not in files:
            same = self.selected and next((f for f in files if f.source.path == self.selected.source.path), None)
            self.select(same or (files[0] if files else None))
        self._refresh_names()
        for f in files:
            if self.batch.value or f.source.duration is None:
                self._read_in_background(f)
        self.refresh()
        skipped = [name for name, source in found.items() if not source]
        if skipped:
            self.say(f"Skipped, no readable audio: {', '.join(skipped)}")
        elif files:
            self.say(f"{len(files)} file{'s' * (len(files) > 1)} ready. Click one to set it up, or convert all.")
        else:
            self.say("The input folder is empty.")

    # ------------------------------------------------------------ converting

    @property
    def converting(self):
        return self.left > 0

    def _convert_all(self):
        if self.converting:
            self.cancel.set()
            self.say("Stopping…")
        else:
            self.convert(self.files)

    def convert(self, files):
        files = [f for f in files if f]
        if self.converting:
            return
        if not files:
            self.say("Nothing to convert: the input folder is empty.")
            return
        self._commit_names()
        self.cancel, self.failures, self.converted, self.left = threading.Event(), [], 0, len(files)
        for f in files:
            name = (f.batch_name if self.batch.value else f.name).get()
            # an unread file picks its own threshold first, so its settings are copied later
            settings = replace(self.settings) if self.batch.value else replace(f.settings) if f.analysis else None
            f.status = "Waiting"
            self.rack.update_file(f)
            self.writers.submit(self._convert_one, f, self.output / f"{name}.mp3", settings, self.cancel)
        self.convert_all.set("Stop converting")
        self.convert_one.set(enabled=False)
        self.say(f"Converting {len(files)} file{'s' * (len(files) > 1)}…")

    def _convert_one(self, f, dest, settings, cancel):
        shown = None

        def progress(fraction):
            nonlocal shown
            text = f"{int(fraction * 100)} %"
            if text != shown:
                shown = text
                self.inbox.put(lambda: self._status(f, text))

        try:
            if cancel.is_set():
                raise engine.Cancelled
            self.inbox.put(lambda: self._status(f, "Reading"))
            analysis = f.ensure_analysed(cancel)
            engine.convert(f.source, analysis, settings or replace(f.settings), dest, progress, cancel)
            status, why = "Done", None
        except engine.Cancelled:
            status, why = "", None
        except AudioError as e:
            status, why = "Failed", str(e)
        except OSError as e:
            status, why = "Failed", e.strerror or str(e)
        except Exception as e:  # a bug must not leave the run hanging
            status, why = "Failed", f"{type(e).__name__}: {e}"
        self.inbox.put(lambda: self._converted_one(f, status, why))

    def _status(self, f, text):
        f.status = text
        self.rack.update_file(f)

    def _converted_one(self, f, status, why):
        self._status(f, status)
        if f is self.selected and f.analysis and self.scope.peaks is None:
            self._analysed(f)
        self.converted += status == "Done"
        if why:
            self.failures.append(f"{f.display}: {why}")
        self.left -= 1
        if self.left:
            return
        self.convert_all.set("Convert all")
        self.convert_one.set(enabled=True)
        done = f"{self.converted} file{'s' * (self.converted != 1)} saved in {self.output.name}. Click here to open it."
        if self.cancel.is_set():
            self.say(f"Stopped. {done}")
        elif self.failures:
            more = f" (and {len(self.failures) - 1} more)" if len(self.failures) > 1 else ""
            self.say(f"{self.failures[0]}{more}")
        else:
            self.say(done)

    # ------------------------------------------------------------ listening

    def play(self, at):
        self.stop()
        if not (self.selected and self.selected.analysis):
            return
        self.cue = at
        preview = engine.Preview(self.selected.source, self.selected.analysis, replace(self.settings), at)
        if preview.position() is None:
            self.say(f"Nothing left to play after {hw.clock(at)}.")
            return
        self.preview = preview
        self.play_button.set("Stop")

    def stop(self):
        if self.preview:
            self.cue = self.preview.position() or 0.0
            self.preview.stop()
            self.preview = None
        self.scope.playhead(None)
        self.play_button.set("Play")

    def _play_or_stop(self):
        if self.preview:
            self.stop()
        else:
            self.play(self.cue)

    def _replay(self):
        self._replay_job = None
        at = self.preview and self.preview.position()
        if at is not None:
            self.play(at)

    def _follow_preview(self):
        if not self.preview:
            return
        at = self.preview.position()
        if at is not None:
            self.scope.playhead(at)
            return
        if self.preview.error:
            self.say(self.preview.error)
        self.stop()

    # ------------------------------------------------------------ the window

    def _clicked_anywhere(self, e):
        if not isinstance(e.widget, (tk.Entry, hw.Adjustable)):
            self.root.focus_set()  # so a half-typed name is taken over

    def _space(self, e):
        if not isinstance(e.widget, tk.Entry):
            self._play_or_stop()

    def _tick(self):
        while True:
            try:
                job = self.inbox.get_nowait()
            except queue.Empty:
                break
            job()
        self._follow_preview()
        if time.monotonic() >= self._next_scan:
            self._next_scan = time.monotonic() + 1
            self._scan()
        self._tick_job = self.root.after(33, self._tick)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.root.after_cancel(self._tick_job)
        self.stop()
        self.cancel.set()
        self.quit.set()
        self.writers.shutdown(wait=True, cancel_futures=True)  # lets them remove their partial files
        for pool in (self.readers, self.background):
            pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def main():
    missing = engine.missing_tools()
    if missing:
        if engine.WINDOWS:  # no console to print to
            messagebox.showerror("Kompressor", f"Missing: {', '.join(missing)}. Reinstall Kompressor.")
            sys.exit(1)
        sys.exit(f"Missing: {', '.join(missing)}. Install with:  sudo apt install ffmpeg pulseaudio-utils")
    hw.load_ui_font()
    root = tk.Tk()
    if engine.WINDOWS:
        root.iconbitmap(default=ASSETS / "kompressor.ico")
    else:
        root.iconphoto(True, tk.PhotoImage(file=ASSETS / "kompressor-256.png"))
    App(root, *folders())
    root.mainloop()


if __name__ == "__main__":
    main()
