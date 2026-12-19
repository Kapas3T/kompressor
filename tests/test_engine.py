"""Engine tests. Run from the project root:  python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import engine
from engine import Analysis, Settings

NO_AUDIO = os.environ.get("KOMPRESSOR_NO_AUDIO")  # set on build machines without a sound card


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, check=True).stdout
    return json.loads(out)


def measured_loudness(path):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                          "ebur128=dualmono=true:peak=sample:framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    summary = err[err.rindex("Summary:"):]
    value = lambda key: float(summary.split(key)[1].split()[0])
    return value("I:"), value("Peak:")


def fake(levels_db):
    """An Analysis from [(seconds, peak level in dBFS), ...]."""
    peaks = np.concatenate([np.full(round(s * 100), 10 ** (db / 20), np.float32) for s, db in levels_db])
    return Analysis(peaks=peaks, loudness=np.full(len(peaks) // 10, -23.0, np.float32), duration=len(peaks) / 100)


class KeepSegments(unittest.TestCase):
    # 2 s quiet, 3 s talk, 4 s quiet, 1 s talk, 2 s quiet
    talk = [(2, -70), (3, -10), (4, -70), (1, -10), (2, -70)]

    def keep(self, levels=None, **kw):
        settings = Settings(**{"threshold": -40, "margin_in": 0, "margin_out": 0, **kw})
        return [tuple(round(float(x), 3) for x in seg) for seg in engine.keep_segments(fake(levels or self.talk), settings)]

    def test_blanks_are_removed_at_the_ends_and_in_the_middle(self):
        self.assertEqual(self.keep(), [(2, 5), (9, 10)])

    def test_margins_keep_quiet_before_and_after_each_sound(self):
        self.assertEqual(self.keep(margin_in=0.5, margin_out=1), [(1.5, 6), (8.5, 11)])

    def test_gap_shorter_than_the_margins_is_left_alone(self):
        self.assertEqual(self.keep(margin_in=2, margin_out=2), [(0, 12)])

    def test_tiny_gap_is_not_worth_a_cut(self):
        self.assertEqual(self.keep([(1, -10), (0.05, -70), (1, -10)]), [(0, 2.05)])

    def test_threshold_decides_what_counts_as_blank(self):
        levels = [(1, -10), (1, -50), (1, -10)]
        self.assertEqual(self.keep(levels, threshold=-40), [(0, 1), (2, 3)])
        self.assertEqual(self.keep(levels, threshold=-60), [(0, 3)])

    def test_start_and_end_trim(self):
        self.assertEqual(self.keep(start=3.255, end=2.5), [(3.255, 5), (9, 9.5)])

    def test_margins_never_reach_into_the_trimmed_part(self):
        self.assertEqual(self.keep(start=2, end=2, margin_in=1, margin_out=1), [(2, 6), (8, 10)])

    def test_a_lone_tick_is_blank_but_a_short_word_is_not(self):
        self.assertEqual(self.keep([(2, -70), (0.02, -10), (2, -70)]), [])
        self.assertEqual(self.keep([(2, -70), (0.08, -10), (2, -70)]), [(2, 2.08)])

    def test_a_tick_next_to_speech_stays(self):
        self.assertEqual(self.keep([(1, -70), (0.02, -10), (0.06, -70), (1, -10), (1, -70)]), [(1, 2.08)])

    def test_nothing_left(self):
        self.assertEqual(self.keep([(3, -70)]), [])
        self.assertEqual(self.keep(start=7, end=5), [])
        self.assertEqual(self.keep(start=20), [])


class SuggestedThreshold(unittest.TestCase):
    def test_sits_between_room_noise_and_speech(self):
        for speech, noise in [(-8, -60), (-12, -45), (-28, -70)]:
            t = engine.suggest_threshold(fake([(30, noise), (70, speech)]))
            self.assertGreater(t, noise + 3, (speech, noise))
            self.assertLess(t, speech - 15, (speech, noise))

    def test_digital_silence_does_not_break_it(self):
        t = engine.suggest_threshold(Analysis(np.zeros(500, np.float32), np.full(50, -120, np.float32), 5.0))
        self.assertTrue(-60 <= t <= -30)


class Sizes(unittest.TestCase):
    def test_estimate_is_bitrate_times_kept_time(self):
        self.assertAlmostEqual(engine.estimate_size([(0, 10), (20, 30)], 96), 20 * 96 * 125, delta=2000)

    def test_heaviness_runs_from_light_to_heavy_and_counts_channels(self):
        stereo = [engine.heaviness(k, 2) for k in engine.BITRATES]
        self.assertEqual(stereo, sorted(stereo))
        self.assertEqual((stereo[0], stereo[-1]), (0, 1))
        self.assertLess(engine.heaviness(64, 1), engine.heaviness(64, 2))


class OutputNames(unittest.TestCase):
    def test_clean_name(self):
        for typed, expected in [("talk", "talk"), ("talk.mp3", "talk"), ("  a/b:c  ", "abc"), ("Réunion 12.04", "Réunion 12.04"),
                                ("", ""), ("..", ""), (" .mp3", "")]:
            self.assertEqual(engine.clean_name(typed), expected, typed)

    def test_batch_pattern(self):
        stems = ["intro", "main"]
        for pattern, expected in [("*", ["intro", "main"]), ("*-clean", ["intro-clean", "main-clean"]),
                                  ("Talk #", ["Talk 1", "Talk 2"]), ("Talk ###", ["Talk 001", "Talk 002"]),
                                  ("# *", ["1 intro", "2 main"]), ("", ["intro", "main"]),
                                  ("Talk", ["Talk 1", "Talk 2"]), ("Talk.mp3", ["Talk 1", "Talk 2"]),
                                  ("*/../x", ["intro..x", "main..x"])]:
            self.assertEqual(engine.batch_names(pattern, stems), expected, pattern)

    def test_batch_numbers_are_padded_so_they_sort(self):
        names = engine.batch_names("Talk #", ["x"] * 12)
        self.assertEqual((names[0], names[11]), ("Talk 01", "Talk 12"))

    def test_hash_in_the_original_name_is_not_a_number(self):
        self.assertEqual(engine.batch_names("*", ["take #3"]), ["take #3"])

    def test_names_never_collide(self):
        self.assertEqual(engine.unique_names(["a", "A", "b", "a"]), ["a", "A-2", "b", "a-3"])
        self.assertEqual(len(set(engine.unique_names(["a", "a", "a-2"]))), 3)


class Player(unittest.TestCase):
    def test_source_time_skips_removed_parts(self):
        keep = [(2, 5), (9, 10)]
        self.assertEqual(engine.source_time(keep, 1), 3)
        self.assertEqual(engine.source_time(keep, 3.5), 9.5)
        self.assertEqual(engine.source_time(keep, 99), 10)

    def test_from_here_starts_at_the_next_kept_part(self):
        keep = [(2, 5), (9, 10)]
        self.assertEqual(engine.keep_from(keep, 3), [(3, 5), (9, 10)])
        self.assertEqual(engine.keep_from(keep, 6), [(9, 10)])
        self.assertEqual(engine.keep_from(keep, 11), [])


class WithFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.dir = Path(cls.tmp.name)
        # 1 s silence, 2 s tone, 1.5 s silence, 1 s tone, 0.5 s silence
        cls.tone = d / "tone.wav"
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='0.25*sin(2*PI*440*t)*(between(t,1,3)+between(t,4.5,5.5))':s=44100:d=6",
               "-ac", 2, cls.tone)
        # Real (synthetic) speech, quiet, with pauses
        cls.speech = d / "speech.flac"
        say = lambda text: f"flite=text='{text}':voice=slt,volume=0.08,apad=pad_dur=1.5"
        ffmpeg("-f", "lavfi", "-i", say("Good morning everyone and welcome to this recording about tape machines."),
               "-f", "lavfi", "-i", say("After a short pause the speaker continues with the second sentence."),
               "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1", "-metadata", "title=My talk", cls.speech)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def load(self, path):
        source = engine.probe(path)
        return source, engine.analyse(source)

    def convert(self, path, **kw):
        source, analysis = self.load(path)
        settings = Settings(**{"threshold": -40, **kw})
        dest = self.dir / "out.mp3"
        engine.convert(source, analysis, settings, dest)
        return source, analysis, settings, dest

    def test_probe(self):
        s = engine.probe(self.tone)
        self.assertEqual((s.format, s.channels, s.rate, s.size), ("WAV", 2, 44100, self.tone.stat().st_size))
        self.assertAlmostEqual(s.duration, 6, places=2)

    def test_probe_rejects_what_is_not_audio(self):
        text = self.dir / "notes.txt"
        text.write_text("not audio")
        broken = self.dir / "broken.mp3"
        broken.write_bytes(b"\0" * 5000)
        for p in (text, broken):
            with self.assertRaises(engine.AudioError):
                engine.probe(p)

    def test_analysis_sees_where_the_sound_is(self):
        _, a = self.load(self.tone)
        self.assertAlmostEqual(a.duration, 6, places=2)
        keep = engine.keep_segments(a, Settings(threshold=-40, margin_in=0, margin_out=0))
        np.testing.assert_allclose(keep, [(1, 3), (4.5, 5.5)], atol=0.011)

    def test_analysis_hears_sound_that_cancels_out_in_mono(self):
        p = self.dir / "antiphase.wav"
        ffmpeg("-f", "lavfi", "-i", "aevalsrc='0.25*sin(2*PI*440*t)|-0.25*sin(2*PI*440*t)':d=1", p)
        self.assertGreater(self.load(p)[1].peaks[50], 0.2)

    def test_every_common_format_goes_in_and_comes_out_as_mp3(self):
        for ext in "mp3 m4a aac ogg opus flac wma aiff webm mka mp4".split():
            with self.subTest(ext):
                p = self.dir / f"in.{ext}"
                ffmpeg("-i", self.tone, *(["-c:a", "libopus"] if ext == "webm" else []), p)
                *_, dest = self.convert(p, margin_in=0, margin_out=0)
                info = ffprobe(dest)
                self.assertEqual(info["streams"][0]["codec_name"], "mp3")
                self.assertAlmostEqual(float(info["format"]["duration"]), 3, delta=0.15)

    def test_odd_sample_rates_and_channel_counts(self):
        for rate, channels in [(8000, 1), (11025, 1), (96000, 2), (192000, 1), (48000, 6)]:
            for kbps in (320, 32):
                with self.subTest(rate=rate, channels=channels, kbps=kbps):
                    p = self.dir / "odd.wav"
                    ffmpeg("-i", self.tone, "-ar", rate, "-ac", channels, p)
                    *_, dest = self.convert(p, kbps=kbps)
                    stream = ffprobe(dest)["streams"][0]
                    self.assertEqual(int(stream["bit_rate"]), kbps * 1000)
                    self.assertEqual(stream["channels"], min(channels, 2))

    def test_real_size_matches_the_estimate(self):
        for kbps in (32, 96, 320):
            _, a, s, dest = self.convert(self.tone, kbps=kbps)
            estimate = engine.estimate_size(engine.keep_segments(a, s), kbps)
            self.assertAlmostEqual(dest.stat().st_size / estimate, 1, delta=0.06)

    def test_trim_is_applied_to_the_output(self):
        *_, dest = self.convert(self.tone, margin_in=0, margin_out=0, start=2, end=1)
        self.assertAlmostEqual(float(ffprobe(dest)["format"]["duration"]), 1.5, delta=0.1)

    def test_default_threshold_ignores_room_noise_around_speech(self):
        for noise in (0.002, 0.004, 0.008):
            for seed in (1, 2, 3):
                with self.subTest(noise=noise, seed=seed):
                    p = self.dir / "room.wav"
                    ffmpeg("-i", self.speech, "-f", "lavfi", "-i", f"anoisesrc=c=pink:a={noise}:r=16000:seed={seed}",
                           "-filter_complex", "[0:a]volume=3,adelay=4000,apad=pad_dur=4[v];[v][1:a]amix=2:duration=first:normalize=0", p)
                    _, a = self.load(p)
                    keep = engine.keep_segments(a, Settings(threshold=engine.suggest_threshold(a)))
                    self.assertGreater(keep[0][0], 3.5)
                    self.assertLess(keep[-1][1], a.duration - 4.5)
                    self.assertGreater(engine.kept_duration(keep), 6)

    def test_normalising_brings_quiet_speech_to_podcast_loudness(self):
        source, a = self.load(self.speech)
        settings = Settings(threshold=engine.suggest_threshold(a))
        dest = self.dir / "loud.mp3"
        engine.convert(source, a, settings, dest)
        loudness, peak = measured_loudness(dest)
        self.assertAlmostEqual(loudness, engine.TARGET_LUFS, delta=1)
        self.assertLess(peak, 0)

    def test_bangs_in_a_quiet_recording_are_held_below_full_scale(self):
        p = self.dir / "bangs.wav"
        ffmpeg("-stream_loop", 5, "-i", self.speech, "-f", "lavfi", "-i", "anoisesrc=c=pink:a=1:r=48000:seed=5",
               "-filter_complex", "[0:a]aresample=48000,volume=0.4[v];[1:a]volume='lt(mod(t,4),0.04)':eval=frame[b];"
                                  "[v][b]amix=2:duration=first:normalize=0", "-ac", 2, p)
        for kbps in (320, 96, 48):
            with self.subTest(kbps=kbps):
                *_, dest = self.convert(p, threshold=-55, kbps=kbps)
                self.assertLess(measured_loudness(dest)[1], -1)

    def test_normalising_turns_loud_audio_down(self):
        p = self.dir / "hot.wav"
        ffmpeg("-i", self.tone, "-af", "volume=11dB", p)
        *_, dest = self.convert(p, margin_in=0, margin_out=0)
        self.assertAlmostEqual(measured_loudness(dest)[0], engine.TARGET_LUFS, delta=1)

    def test_without_normalising_the_level_is_untouched(self):
        *_, dest = self.convert(self.tone, margin_in=0, margin_out=0, normalize=False)
        self.assertAlmostEqual(measured_loudness(dest)[1], measured_loudness(self.tone)[1], delta=0.7)

    def test_clip_too_short_to_measure_loudness_still_converts(self):
        p = self.dir / "blip.wav"
        ffmpeg("-i", self.tone, "-ss", 1, "-t", 0.2, p)
        *_, dest = self.convert(p)
        self.assertLess(measured_loudness(dest)[1], 0)

    def test_title_survives(self):
        *_, dest = self.convert(self.speech, threshold=-60)
        self.assertEqual(ffprobe(dest)["format"]["tags"]["title"], "My talk")

    def test_all_blank_is_refused_and_leaves_no_file(self):
        source, a = self.load(self.tone)
        dest = self.dir / "never.mp3"
        with self.assertRaises(engine.AudioError):
            engine.convert(source, a, Settings(threshold=-5), dest)
        self.assertFalse(dest.exists())

    def test_cancel_keeps_the_previous_output_and_cleans_up(self):
        source, a = self.load(self.tone)
        folder = self.dir / "cancel"
        folder.mkdir()
        dest = folder / "x.mp3"
        dest.write_bytes(b"old")
        stop = threading.Event()
        stop.set()
        with self.assertRaises(engine.Cancelled):
            engine.convert(source, a, Settings(threshold=-40), dest, cancel=stop)
        self.assertEqual([p.name for p in folder.iterdir()], ["x.mp3"])
        self.assertEqual(dest.read_bytes(), b"old")

    def test_progress_reaches_the_end(self):
        source, a = self.load(self.tone)
        seen = []
        engine.convert(source, a, Settings(threshold=-40), self.dir / "p.mp3", progress=seen.append)
        self.assertEqual(seen, sorted(seen))
        self.assertAlmostEqual(seen[-1], 1, places=3)

    def test_odd_file_names(self):
        for name in ["-dash.wav", "100% sure: a 'test'.wav", "réunion été.wav"]:
            with self.subTest(name):
                p = self.dir / name
                p.write_bytes(self.tone.read_bytes())
                self.convert(p)

    def test_cuts_do_not_click(self):
        # Cutting mid-tone would jump by up to 0.25; the fade must bring each edge to about zero.
        source, a = self.load(self.tone)
        pcm = np.concatenate(list(engine.kept_pcm(source.path, [(1.5, 2.0), (2.6, 2.9)], 44100, 2)))
        self.assertEqual(len(pcm), round(0.8 * 44100))
        seam = 22050
        self.assertLess(np.abs(pcm[[0, seam - 1, seam, -1]]).max(), 0.01)

    def test_seeking_gives_the_same_audio_as_reading_through(self):
        whole = np.concatenate(list(engine.kept_pcm(self.tone, [(2, 2.5), (4.6, 5)], 44100, 2)))
        seeked = np.concatenate(list(engine.kept_pcm(self.tone, [(2, 2.5), (4.6, 5)], 44100, 2, seek=True)))
        np.testing.assert_allclose(whole, seeked, atol=1e-4)

    def test_raw_aac_duration_is_not_trusted(self):
        # ffmpeg guesses it from the bitrate of the first moments; real recordings were 44 s off.
        p = self.dir / "phone.aac"
        ffmpeg("-i", self.tone, p)
        source, a = self.load(p)
        self.assertIsNone(source.duration)
        self.assertAlmostEqual(a.duration, 6, delta=0.1)

    def test_duration_is_found_when_the_header_has_none(self):
        # Browser recordings (MediaRecorder webm) carry no duration.
        p = self.dir / "live.webm"
        with open(p, "wb") as f:
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.tone), "-c:a", "libopus", "-f", "webm", "-live", "1", "pipe:1"],
                           stdout=f, check=True)
        source, a = self.load(p)
        self.assertIsNone(source.duration)
        self.assertAlmostEqual(a.duration, 6, delta=0.05)

    def whisper(self):
        """A 6 s file with sound at 1-3 s and 4.5-5.5 s, far too quiet to hear while testing."""
        p = self.dir / "whisper.flac"
        if not p.exists():
            ffmpeg("-i", self.tone, "-af", "volume=-68dB", "-sample_fmt", "s32", p)
        return (*self.load(p), Settings(threshold=-90, margin_in=0, margin_out=0, normalize=False))

    def wait_for(self, condition, seconds=6):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.02)
        return False

    @unittest.skipIf(NO_AUDIO, "no sound card")
    def test_preview_moves_through_the_kept_parts_only_then_ends(self):
        preview = engine.Preview(*self.whisper(), at=2.5)
        seen = []
        self.assertTrue(self.wait_for(lambda: seen.append(preview.position()) or seen[-1] is None, 12))
        self.assertIsNone(preview.error)
        seen = seen[:-1]
        self.assertEqual(seen[0], 2.5)
        self.assertGreater(seen[-1], 5.2)
        self.assertEqual([t for t in seen if 3.01 < t < 4.49], [])

    @unittest.skipIf(NO_AUDIO, "no sound card")
    def test_preview_stops_at_once(self):
        preview = engine.Preview(*self.whisper(), at=1)
        self.assertTrue(self.wait_for(lambda: preview.position() > 1.2))
        preview.stop()
        self.assertIsNone(preview.position())
        self.assertIsNone(preview.error)

    def test_preview_after_the_last_sound_has_nothing_to_play(self):
        self.assertIsNone(engine.Preview(*self.whisper(), at=5.9).position())

    @unittest.skipIf(engine.WINDOWS, "PulseAudio only")
    def test_preview_reports_a_missing_sound_server(self):
        old = os.environ.get("PULSE_SERVER")
        os.environ["PULSE_SERVER"] = "unix:/nonexistent"
        try:
            preview = engine.Preview(*self.whisper(), at=1)
            self.assertTrue(self.wait_for(lambda: preview.position() is None))
            self.assertTrue(self.wait_for(lambda: preview.error))
        finally:
            os.environ.pop("PULSE_SERVER") if old is None else os.environ.update(PULSE_SERVER=old)


if __name__ == "__main__":
    unittest.main()
