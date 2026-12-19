"""Drives the real window with mouse and key events.

Needs a display. To keep it off your screen:  xvfb-run -a python3 -m unittest discover tests
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kompressor import App


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.samples = Path(cls.tmp.name) / "samples"
        cls.samples.mkdir()
        # Sound at 1-3 s and 4.5-5.5 s of 6 s. Quiet enough (-83 dB) that previews are inaudible.
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='0.0001*sin(2*PI*440*t)*(between(t,1,3)+between(t,4.5,5.5))':s=48000:d=6",
               "-c:a", "pcm_f32le", cls.samples / "quiet.wav")
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='0.3*sin(2*PI*440*t)*(between(t,1,3)+between(t,4.5,5.5))':s=44100:d=6",
               "-ac", 2, cls.samples / "tone.wav")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self, **files):
        """start(talk="tone.wav", memo="tone.flac"): sample copied (and converted) under that name."""
        root = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.input, self.output = root / "input", root / "output"
        self.input.mkdir()
        for name, spec in files.items():
            self.add(name, spec)
        self.root = tk.Tk()
        self.app = App(self.root, self.input, self.output)
        self.addCleanup(self.app.close)
        self.wait(lambda: len(self.app.files) == len(files))
        if files:
            self.wait(lambda: self.app.scope.peaks is not None)
        return self.app

    def add(self, name, spec):
        sample, ext = spec.split(".")
        if ext == "wav":
            shutil.copy(self.samples / spec, self.input / f"{name}.wav")
        else:
            ffmpeg("-i", self.samples / f"{sample}.wav", self.input / f"{name}.{ext}")

    def wait(self, condition, seconds=15):
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "timed out")
            self.root.update()
            time.sleep(0.01)
        self.root.update()

    def settle(self, seconds=0.1):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)

    def click(self, widget, x=None, y=None):
        x = widget.winfo_width() // 2 if x is None else x
        y = widget.winfo_height() // 2 if y is None else y
        widget.event_generate("<Motion>", x=x, y=y)
        widget.event_generate("<ButtonPress-1>", x=x, y=y)
        widget.event_generate("<ButtonRelease-1>", x=x, y=y)
        self.settle()

    def wheel(self, widget, clicks, x=10, y=10):
        for _ in range(abs(clicks)):
            widget.event_generate("<Button-4>" if clicks > 0 else "<Button-5>", x=x, y=y)
        self.settle()

    def type(self, entry, text):
        entry.focus_force()
        self.root.update()
        entry.delete(0, "end")
        entry.insert(0, text)
        entry.event_generate("<Return>")
        self.settle()

    def outputs(self):
        return sorted(p.name for p in self.output.iterdir())

    def select(self, i):
        self.app.rack.see(i)
        self.settle()
        self.click(self.app.rack.canvas, 60, self.app.rack.row_center(i))
        self.wait(lambda: self.app.selected is self.app.files[i] and self.app.selected.analysis)

    # ---- the list

    def test_list_shows_every_file_with_its_details(self):
        app = self.start(talk="tone.wav", memo="tone.flac")
        memo, talk = app.files
        self.assertEqual([f.source.path.name for f in app.files], ["memo.flac", "talk.wav"])
        shown = app.rack.row_text(1)
        self.assertEqual(shown[:3], ["talk.wav", "0:06", "WAV"])
        self.assertEqual(shown[3], "1.1 MB")
        self.assertEqual(talk.name.get(), "talk")

    def test_numbers_sort_naturally(self):
        app = self.start(**{"t10": "tone.wav", "t2": "tone.wav"})
        self.assertEqual([f.stem for f in app.files], ["t2", "t10"])

    def test_dropped_file_appears_and_removed_file_goes(self):
        app = self.start(talk="tone.wav")
        self.wheel(app.dial, 1)
        self.type(app.files[0].entry, "keep me")
        kbps = app.settings.kbps
        self.add("new", "tone.wav")
        self.wait(lambda: len(app.files) == 2)
        self.assertEqual(app.files[1].name.get(), "keep me")
        self.assertEqual(app.settings.kbps, kbps)
        (self.input / "new.wav").unlink()
        self.wait(lambda: len(app.files) == 1)

    def test_empty_folder_then_first_file(self):
        app = self.start()
        self.assertIsNone(app.selected)
        for widget in (app.dial, app.trim_start, app.threshold):
            self.wheel(widget, 1)
        for widget in (app.scope, app.normalize, app.batch, app.convert_one, app.convert_all, app.play_button):
            self.click(widget)
        self.add("first", "tone.wav")
        self.wait(lambda: app.selected and app.selected.analysis)

    def test_unreadable_file_is_mentioned(self):
        app = self.start(talk="tone.wav")
        (self.input / "broken.mp3").write_bytes(b"\0" * 4000)
        self.wait(lambda: "broken.mp3" in app.message)
        self.assertEqual(len(app.files), 1)

    def test_windows_download_leftovers_are_ignored(self):
        app = self.start(talk="tone.wav")
        (self.input / "talk.wav:Zone.Identifier").write_text("[ZoneTransfer]")
        self.add("new", "tone.wav")
        self.wait(lambda: len(app.files) == 2)
        self.assertNotIn("Skipped", app.message)

    def test_duration_the_header_does_not_know_is_found_without_clicking(self):
        app = self.start(a="tone.wav", b="tone.aac")
        self.wait(lambda: app.rack.row_text(1)[1] == "0:06")
        self.assertIs(app.selected, app.files[0])

    # ---- settings per file

    def test_each_file_keeps_its_own_settings(self):
        app = self.start(a="tone.wav", b="tone.wav")
        before = app.settings.kbps
        self.wheel(app.dial, 2)
        self.wheel(app.trim_start, 3)
        self.click(app.normalize, 15)
        changed = app.settings
        self.assertLess(changed.kbps, before)
        self.assertAlmostEqual(changed.start, 0.3)
        self.assertFalse(changed.normalize)
        self.select(1)
        self.assertEqual((app.settings.kbps, app.settings.start, app.settings.normalize), (before, 0, True))
        self.assertEqual((app.dial.value, app.trim_start.value, app.normalize.value), (before, 0, True))
        self.select(0)
        self.assertEqual((app.dial.value, app.normalize.value), (changed.kbps, False))

    def test_threshold_and_margins_change_what_is_kept(self):
        app = self.start(a="tone.wav")
        full = app.kept_seconds()
        self.wheel(app.margin_out, 5)
        self.assertGreater(app.kept_seconds(), full)
        self.wheel(app.margin_in, -20)
        self.assertEqual(app.settings.margin_in, 0)
        self.wheel(app.threshold, 60)
        self.assertEqual(app.kept_seconds(), 0)

    def test_drag_turns_a_knob(self):
        app = self.start(a="tone.wav")
        k = app.trim_end
        k.event_generate("<ButtonPress-1>", x=30, y=30)
        k.event_generate("<B1-Motion>", x=30, y=-120)
        k.event_generate("<ButtonRelease-1>", x=30, y=-120)
        self.settle()
        self.assertGreater(app.settings.end, 0.5)
        self.assertEqual(app.settings.end, k.value)
        self.settle(0.6)
        self.click(k, 30, 30)
        self.click(k, 30, 30)
        self.assertEqual(app.settings.end, 0)

    def test_start_and_end_cannot_cross(self):
        app = self.start(a="tone.wav")
        self.wheel(app.trim_start, 40)
        self.wheel(app.trim_end, 40)
        self.assertAlmostEqual(app.settings.start + app.settings.end, 6, places=2)

    def test_hint_shows_sizes_in_and_out(self):
        app = self.start(a="tone.wav")
        self.assertRegex(app.hint_text()[0], r"^1\.1 MB → \d+ kB$")
        first = app.hint_text()
        self.wheel(app.dial, 2)
        self.assertNotEqual(app.hint_text(), first)

    # ---- output names

    def test_unsafe_and_repeated_names_are_fixed(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.type(app.files[0].entry, "My/Talk.mp3")
        self.assertEqual(app.files[0].name.get(), "MyTalk")
        self.type(app.files[1].entry, "mytalk")
        self.assertEqual(app.files[1].name.get(), "mytalk-2")
        self.type(app.files[1].entry, "  ")
        self.assertEqual(app.files[1].name.get(), "b")

    def test_same_stem_gets_different_output_names(self):
        app = self.start(talk="tone.wav")
        self.add("talk", "tone.flac")
        self.wait(lambda: len(app.files) == 2)
        self.assertEqual(len({f.name.get() for f in app.files}), 2)

    # ---- batch mode

    def test_batch_settings_reach_every_file_and_leave_their_own_alone(self):
        app = self.start(a="tone.wav", b="tone.wav")
        own = app.settings.kbps
        self.click(app.batch)
        self.wheel(app.dial, 3)
        shared = app.settings.kbps
        self.assertNotEqual(shared, own)
        self.select(1)
        self.assertEqual(app.settings.kbps, shared)
        self.click(app.batch)
        self.assertEqual(app.settings.kbps, own)

    def test_batch_starts_from_the_file_you_tuned(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.wheel(app.dial, 2)
        self.wheel(app.trim_end, 4)
        tuned = app.settings
        self.click(app.batch)
        self.assertEqual(app.settings, tuned)
        self.assertIsNot(app.settings, tuned)

    def test_batch_renames_everything_and_gives_names_back(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.type(app.files[0].entry, "mine")
        self.click(app.batch)
        self.type(app.pattern, "Talk # *")
        self.assertEqual([f.entry.get() for f in app.files], ["Talk 1 a", "Talk 2 b"])
        self.click(app.batch)
        self.assertEqual([f.entry.get() for f in app.files], ["mine", "b"])

    def test_batch_convert_uses_shared_settings_and_names(self):
        app = self.start(a="tone.wav", b="tone.flac")
        self.click(app.batch)
        self.type(app.pattern, "Talk #")
        while app.settings.kbps != 32:
            self.wheel(app.dial, 1)
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual(self.outputs(), ["Talk 1.mp3", "Talk 2.mp3"])
        sizes = [p.stat().st_size for p in self.output.iterdir()]
        self.assertLess(max(sizes), 20000)

    def test_batch_hint_adds_up_all_files(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.click(app.batch)
        self.wait(lambda: all(f.analysis for f in app.files))
        self.settle()
        self.assertRegex(app.hint_text()[0], r"^2\.1 MB → \d+ kB$")

    # ---- converting

    def test_convert_this_file_only(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.select(1)
        self.click(app.convert_one)
        self.wait(lambda: not app.converting)
        self.assertEqual(self.outputs(), ["b.mp3"])
        self.assertEqual(app.rack.row_text(1)[4], "Done")

    def test_convert_all_uses_each_files_settings(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.wheel(app.dial, 5)
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual(self.outputs(), ["a.mp3", "b.mp3"])
        a, b = ((self.output / n).stat().st_size for n in ("a.mp3", "b.mp3"))
        self.assertLess(a, b * 0.7)

    def test_name_being_typed_is_used(self):
        app = self.start(a="tone.wav")
        entry = app.files[0].entry
        entry.focus_force()
        self.root.update()
        entry.delete(0, "end")
        entry.insert(0, "half typed")
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual(self.outputs(), ["half typed.mp3"])

    def test_failure_is_explained_and_the_rest_still_converts(self):
        app = self.start(a="tone.wav", b="tone.wav")
        self.wheel(app.trim_start, 100)
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual(self.outputs(), ["b.mp3"])
        self.assertIn("a.wav", app.message)
        self.assertEqual(app.rack.row_text(0)[4], "Failed")

    def test_originals_are_untouched(self):
        app = self.start(a="tone.wav")
        before = (self.input / "a.wav").read_bytes()
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual((self.input / "a.wav").read_bytes(), before)

    def test_done_is_cleared_when_the_settings_change(self):
        app = self.start(a="tone.wav")
        self.click(app.convert_all)
        self.wait(lambda: not app.converting)
        self.assertEqual(app.rack.row_text(0)[4], "Done")
        self.wheel(app.dial, 1)
        self.assertEqual(app.rack.row_text(0)[4], "")

    # ---- waveform

    def scope_x(self, seconds):
        return round(self.app.scope.x_at(seconds))

    def test_hover_bar_follows_the_cursor_sideways_only(self):
        scope = self.start(a="tone.wav").scope
        seen = []
        for x, y in [(200, 20), (420, 90), (421, 5)]:
            scope.event_generate("<Motion>", x=x, y=y)
            self.settle(0.05)
            seen.append(scope.coords("hover"))
            self.assertEqual(scope.itemcget("hover", "state"), "normal")
        self.assertEqual([c[0] for c in seen], [200, 420, 421])
        self.assertTrue(all(c[0] == c[2] for c in seen))
        self.assertEqual(len({(c[1], c[3]) for c in seen}), 1)
        scope.event_generate("<Leave>")
        self.settle(0.05)
        self.assertEqual(scope.itemcget("hover", "state"), "hidden")

    def test_click_on_waveform_plays_from_there(self):
        app = self.start(a="quiet.wav")
        self.click(app.normalize, 15)  # keep it inaudible
        self.wheel(app.threshold, -60)
        app.settings.threshold = -90
        app.refresh()
        self.click(app.scope, self.scope_x(2.0), 60)
        self.assertAlmostEqual(app.preview.position(), 2.0, delta=0.3)
        self.wait(lambda: app.preview.position() > 2.3)
        self.click(app.scope, self.scope_x(4.8), 60)
        self.assertAlmostEqual(app.preview.position(), 4.8, delta=0.3)
        self.click(app.play_button)
        self.assertIsNone(app.preview)

    def test_wheel_zooms_around_the_cursor(self):
        scope = self.start(a="tone.wav").scope
        x = self.scope_x(4.5)
        self.wheel(scope, 5, x=x, y=40)
        a, b = scope.view
        self.assertLess(b - a, 3)
        self.assertAlmostEqual(scope.time_at(x), 4.5, delta=0.05)
        self.wheel(scope, -20, x=x, y=40)
        self.assertEqual(scope.view, (0, self.app.selected.analysis.duration))

    def test_hover_bar_survives_a_file_loading_under_a_resting_cursor(self):
        app = self.start(a="tone.wav")
        app.scope.event_generate("<Motion>", x=300, y=30)
        self.settle(0.05)
        app._show_wave()
        self.assertEqual(app.scope.itemcget("hover", "state"), "normal")

    # ---- window

    def test_resizing_keeps_everything_inside(self):
        app = self.start(a="tone.wav")
        smallest = "%dx%d" % self.root.minsize()
        for size in (smallest, "1900x1000"):
            self.root.geometry(size)
            self.settle(0.5)
            w, h = map(int, size.split("x"))
            self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), (w, h))
            for child in app.face.winfo_children():
                if child.winfo_ismapped():
                    self.assertLessEqual(child.winfo_x() + child.winfo_width(), w, child)
                    self.assertLessEqual(child.winfo_y() + child.winfo_height(), h, child)
            box = lambda c: (c.winfo_x(), c.winfo_y(), c.winfo_x() + c.winfo_width(), c.winfo_y() + c.winfo_height())
            shown = [c for c in app.face.winfo_children() if c.winfo_ismapped()]
            for i, one in enumerate(shown):
                for other in shown[i + 1:]:
                    a, b = box(one), box(other)
                    overlap = min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])
                    self.assertFalse(overlap, f"{size}: {type(one).__name__} {a} on {type(other).__name__} {b}")

    def test_long_list_scrolls_and_shows_a_scrollbar(self):
        app = self.start(**{f"t{i}": "tone.wav" for i in range(30)})
        thumb = lambda: app.rack.bar.bbox("all")
        before = thumb()
        self.assertTrue(before)
        self.wheel(app.rack.canvas, -10, 60, 60)
        self.assertGreater(thumb()[1], before[1])
        self.select(29)
        self.assertEqual(app.selected.stem, "t29")
        self.root.geometry("1400x%d" % self.root.minsize()[1])
        self.settle(0.5)
        self.assertLess(thumb()[3] - thumb()[1], before[3] - before[1])

    def test_scrollbar_appears_when_the_window_shrinks_below_the_list(self):
        app = self.start(**{f"t{i}": "tone.wav" for i in range(5)})
        self.assertIsNone(app.rack.bar.bbox("all"))
        self.root.geometry("%dx%d" % self.root.minsize())
        self.settle(0.5)
        self.assertTrue(app.rack.bar.bbox("all"))

    def test_closing_while_converting_leaves_no_partial_file(self):
        app = self.start()
        ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=1500:r=48000:a=0.2", "-ac", 2, self.input / "long.wav")
        self.wait(lambda: app.files and app.selected.analysis)
        self.click(app.convert_all)
        self.wait(lambda: list(self.output.iterdir()))
        app.close()
        self.assertEqual(self.outputs(), [])

    def test_closing_or_stopping_while_a_long_file_is_read_does_not_hang(self):
        app = self.start()
        ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=4000:r=48000:a=0.2", "-ac", 2, self.input / "a.wav")
        os.link(self.input / "a.wav", self.input / "b.wav")
        self.wait(lambda: len(app.files) == 2)
        self.click(app.convert_all)
        self.settle(0.3)
        self.assertIsNone(app.files[1].analysis)
        self.click(app.convert_all)  # now reads "Stop converting"
        self.wait(lambda: app.files[1].status == "", 1)
        began = time.monotonic()
        app.close()
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(self.outputs(), [])


if __name__ == "__main__":
    unittest.main()
