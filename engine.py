"""Audio engine: find blanks, cut, trim, level and encode to MP3. No GUI code in here.

ffmpeg does the decoding and encoding; numpy decides what stays. Preview and conversion share
the same cutting and levelling code, so what you hear is what gets written.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

FRAME = 0.01            # analysis resolution in seconds
SCAN_RATE = 48000
BITRATES = [320, 256, 192, 160, 128, 96, 64, 48, 32]  # kbps, light to heavy
TARGET_LUFS = -16.0     # usual loudness for podcasts and spoken word
# dBFS. MP3 encoding overshoots this: on real talks with bangs and laughter, a ceiling of -2 still
# gave decoded peaks of +0.8, while -3 stayed at -0.6 or lower from 48 to 96 kbps.
PEAK_CEILING = -3.0
MAX_GAIN = 30.0         # dB, so a near-silent file is not turned into a wall of hiss
MIN_CUT = 0.1           # seconds, shorter gaps are left alone
MIN_SOUND = 0.03        # seconds, a lone tick shorter than this is noise, not speech
FADE = 0.003            # seconds, removes the click at each cut


class AudioError(Exception):
    """Something the user should read."""


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Source:
    path: Path
    duration: float | None  # None when only reading the file will tell
    format: str
    size: int
    channels: int
    rate: int


@dataclass
class Settings:
    kbps: int = 96
    threshold: float = -40.0  # dBFS
    margin_in: float = 0.1    # seconds of quiet kept before a sound
    margin_out: float = 0.2   # and after it
    normalize: bool = True
    start: float = 0.0        # seconds trimmed off the beginning
    end: float = 0.0          # and off the end


@dataclass
class Analysis:
    peaks: np.ndarray     # highest sample per FRAME, any channel, 0..1
    loudness: np.ndarray  # LUFS of the 400 ms ending at each 100 ms step
    duration: float


# ---------------------------------------------------------------- ffmpeg plumbing

WINDOWS = os.name == "nt"
# A windowed program on Windows would flash a console for every ffmpeg it starts
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
# What plays the preview: ffplay ships with the Windows build, Linux has PulseAudio
SPEAKER = "ffplay" if WINDOWS else "pacat"


@cache
def tool(name):
    """The copy shipped with the Windows build (in ffmpeg/ next to this module), else the one on PATH."""
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "ffmpeg" / f"{name}.exe"
    return str(bundled) if bundled.is_file() else shutil.which(name) or name


def missing_tools():
    return [name for name in ("ffmpeg", "ffprobe", SPEAKER) if not shutil.which(tool(name))]


def _last_line(log):
    log.seek(0)
    lines = [l for l in log.read().decode("utf-8", "replace").splitlines()
             if l.strip() and not l.startswith(("frame:", "lavfi."))]
    return lines[-1].strip() if lines else "ffmpeg gave no reason"


def _decode(path, rate, channels, seconds, log, seek=0.0, filters=()):
    """Yield float32 blocks of shape (n, channels), `seconds` long except the last."""
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "error", "-nostats"]
    if seek:
        cmd += ["-ss", f"{seek:.6f}"]
    cmd += ["-i", str(path), "-map", "0:a:0", "-ac", str(channels)]
    if filters:
        cmd += ["-af", ",".join(filters)]
    cmd += ["-ar", str(rate), "-f", "f32le", "pipe:1"]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, **QUIET)
    finished = False
    try:
        size = int(seconds * rate) * channels * 4
        while data := proc.stdout.read(size):
            data = data[:len(data) - len(data) % (channels * 4)]
            yield np.frombuffer(data, np.float32).reshape(-1, channels)
        finished = True
    finally:
        if not finished:
            proc.kill()
        proc.stdout.close()
        proc.wait()
    if proc.returncode:
        raise AudioError(f"Could not read the audio: {_last_line(log)}")


# ---------------------------------------------------------------- reading files

def probe(path):
    path = Path(path)
    out = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "a:0", "-show_entries",
                          "stream=sample_rate,channels,duration:format=duration,format_name", "-of", "json", str(path)],
                         stdin=subprocess.DEVNULL, capture_output=True, **QUIET)
    info = json.loads(out.stdout or b"{}")
    stream = (info.get("streams") or [{}])[0]
    rate, channels = int(stream.get("sample_rate", 0)), int(stream.get("channels", 0))
    if not rate or not channels:
        raise AudioError("No audio found in this file")
    fmt = info.get("format", {})
    duration = fmt.get("duration") or stream.get("duration")
    if fmt.get("format_name") == "aac":
        duration = None  # raw AAC has no length field, ffprobe only guesses
    return Source(path=path, duration=float(duration) if duration else None,
                  format=path.suffix[1:].upper() or fmt.get("format_name", "?").split(",")[0].upper(),
                  size=path.stat().st_size, channels=channels, rate=rate)


def analyse(source, cancel=None):
    """Read the whole file once: peak levels for the waveform and blanks, loudness for normalising."""
    channels = min(source.channels, 2)
    step = int(SCAN_RATE * FRAME)
    peaks, samples = [], 0
    with tempfile.TemporaryFile() as log:
        # dualmono: a mono file plays on both speakers, so measure it that way
        meter = (f"aresample={SCAN_RATE}", "ebur128=metadata=1:dualmono=true:framelog=quiet",
                 r"ametadata=print:key=lavfi.r128.M:file='pipe\:2'")
        for block in _decode(source.path, SCAN_RATE, channels, 10, log, filters=meter):
            if cancel and cancel.is_set():
                raise Cancelled
            samples += len(block)
            level = np.abs(block).max(axis=1)
            level = np.pad(level, (0, -len(level) % step))
            peaks.append(level.reshape(-1, step).max(axis=1))
        log.seek(0)
        loudness = re.findall(rb"^lavfi\.r128\.M=(\S+)", log.read(), re.M)
    if not samples:
        raise AudioError("The file holds no sound data")
    return Analysis(np.concatenate(peaks), np.array(loudness, np.float32), samples / SCAN_RATE)


def suggest_threshold(analysis):
    """A starting point for speech: well under the voice, just above the room noise if it is loud."""
    db = 20 * np.log10(np.maximum(analysis.peaks, 1e-6))
    noise, speech = np.percentile(db, [5, 95])
    return float(np.clip(round(max(speech - 30, min(noise + 10, speech - 20))), -60, -30))


# ---------------------------------------------------------------- deciding what stays

def keep_segments(analysis, settings):
    """[(from, to), ...] in seconds of the original file."""
    lo, hi = settings.start, analysis.duration - settings.end
    if hi <= lo:
        return []
    loud = analysis.peaks > 10 ** (settings.threshold / 20)
    loud[:int(lo / FRAME + 1e-6)] = False
    loud[int(np.ceil(hi / FRAME - 1e-6)):] = False
    edges = np.flatnonzero(np.diff(np.concatenate([[0], loud.astype(np.int8), [0]])))
    if not len(edges):
        return []
    starts = np.maximum(edges[::2] * FRAME - settings.margin_in, lo)
    ends = np.minimum(edges[1::2] * FRAME + settings.margin_out, hi)
    cut = starts[1:] - ends[:-1] >= MIN_CUT
    first, last = np.r_[True, cut], np.r_[cut, True]
    sound = np.r_[0, np.cumsum(edges[1::2] - edges[::2])] * FRAME
    real = np.diff(sound[np.r_[np.flatnonzero(first), len(starts)]]) >= MIN_SOUND - 1e-9
    return list(zip(starts[first][real].tolist(), ends[last][real].tolist()))


def kept_duration(keep):
    return sum(b - a for a, b in keep)


def estimate_size(keep, kbps):
    return kept_duration(keep) * kbps * 125 + 1000  # the last bit is tags and padding


def heaviness(kbps, channels):
    """0 = light, 1 = heavy. Mono needs half the bitrate of stereo for the same quality."""
    stereo_kbps = kbps * 2 / min(channels, 2)
    return float(np.clip(np.log2(BITRATES[0] / stereo_kbps) / np.log2(BITRATES[0] / BITRATES[-1]), 0, 1))


def clean_name(typed):
    """A safe file name without the .mp3, or '' if nothing usable is left."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", typed).strip()
    name = re.sub(r"\.mp3$", "", name, flags=re.I)
    return name.strip().rstrip(".")


def unique_names(names):
    """Add -2, -3... to repeats. Case is ignored because Windows folders ignore it."""
    taken, out = set(), []
    for name in names:
        candidate, n = name, 2
        while candidate.casefold() in taken:
            candidate, n = f"{name}-{n}", n + 1
        taken.add(candidate.casefold())
        out.append(candidate)
    return out


def batch_names(pattern, stems):
    """Name every file from one pattern: * is the original name, # a number (### pads to 001)."""
    pattern = re.sub(r"\.mp3$", "", pattern.strip(), flags=re.I) or "*"
    if "*" not in pattern and "#" not in pattern:
        pattern += " #"
    digits = len(str(len(stems)))
    names = []
    for i, stem in enumerate(stems, 1):
        numbered = re.sub("#+", lambda m: str(i).zfill(max(len(m[0]), digits)), pattern)
        names.append(clean_name(numbered.replace("*", stem)) or stem)
    return unique_names(names)


# ---------------------------------------------------------------- levelling

def gain_db(analysis, settings, keep):
    if not settings.normalize or not keep:
        return 0.0
    flat = np.array(keep).ravel()
    inside = lambda t: np.searchsorted(flat, t, side="right") % 2 == 1
    # Integrated loudness as in EBU R128, over the kept parts only
    blocks = analysis.loudness[inside(np.arange(len(analysis.loudness)) * 0.1 - 0.1)]
    power = 10 ** (blocks[blocks > -70].astype(float) / 10)
    if len(power):
        power = power[power > power.mean() / 10]
        gain = TARGET_LUFS - 10 * np.log10(power.mean())
    else:  # shorter than one loudness block: level by peak instead
        kept = analysis.peaks[inside((np.arange(len(analysis.peaks)) + 0.5) * FRAME)]
        gain = PEAK_CEILING - 20 * np.log10(max(kept.max(initial=0), 1e-6))
    return float(min(gain, MAX_GAIN))


def _level_filter(analysis, settings, keep):
    if not settings.normalize:
        return "anull"
    return (f"volume={gain_db(analysis, settings, keep):.2f}dB,"
            f"alimiter=limit={10 ** (PEAK_CEILING / 20):.4f}:attack=5:release=50:level=false:latency=true")


# ---------------------------------------------------------------- cutting and encoding

def kept_pcm(path, keep, rate, channels, seek=False):
    """Yield float32 blocks holding only the kept parts, each with a tiny fade at its edges."""
    offset = int(max(0, keep[0][0] - 0.2) * rate) if seek else 0
    spans = [(round(a * rate), round(b * rate)) for a, b in keep]
    fade = max(1, int(FADE * rate))
    pos, i = offset, 0
    with tempfile.TemporaryFile() as log:
        for block in _decode(path, rate, channels, 1, log, seek=offset / rate):
            end = pos + len(block)
            while i < len(spans) and spans[i][0] < end:
                a, b = spans[i]
                x, y = max(a, pos), min(b, end)
                if y > x:
                    part = block[x - pos:y - pos]
                    if x - a < fade or b - y < fade:
                        n = np.arange(x, y)
                        part = part * np.clip(np.minimum(n - a, b - 1 - n) / fade, 0, 1).astype(np.float32)[:, None]
                    yield part
                if b > end:
                    break
                i += 1
            pos = end
            if i == len(spans):
                return


def _output_rate(source, kbps):
    rate = 44100 if source.rate % 11025 == 0 else 48000
    # Very low bitrates sound better with less treble to spend bits on
    return rate // 2 if kbps / min(source.channels, 2) <= 32 else rate


def convert(source, analysis, settings, dest, progress=lambda fraction: None, cancel=None):
    """Write dest. It only appears (or is replaced) once the whole file encoded correctly."""
    keep = keep_segments(analysis, settings)
    if not keep:
        raise AudioError("Nothing left to convert: lower the threshold or trim less")
    dest = Path(dest)
    part = dest.with_name(f".{dest.name}.part")
    channels, rate = min(source.channels, 2), _output_rate(source, settings.kbps)
    total, done = kept_duration(keep) * rate, 0
    cmd = [tool("ffmpeg"), "-nostdin", "-v", "error", "-nostats", "-y",
           "-f", "f32le", "-ar", str(rate), "-ac", str(channels), "-i", "pipe:0", "-i", str(source.path),
           "-map", "0:a", "-map_metadata", "1", "-map_chapters", "-1",
           "-af", _level_filter(analysis, settings, keep),
           "-c:a", "libmp3lame", "-b:a", f"{settings.kbps}k", "-f", "mp3", str(part)]
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log, **QUIET)
        try:
            try:
                for block in kept_pcm(source.path, keep, rate, channels):
                    if cancel and cancel.is_set():
                        raise Cancelled
                    proc.stdin.write(block.tobytes())
                    done += len(block)
                    progress(min(done / total, 1.0))
                proc.stdin.close()
            except BrokenPipeError:
                pass  # ffmpeg quit early; its exit code and log say why
            if proc.wait():
                raise AudioError(f"Could not write the MP3: {_last_line(log)}")
            os.replace(part, dest)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            try:
                proc.stdin.close()
            except BrokenPipeError:
                pass
            part.unlink(missing_ok=True)


# ---------------------------------------------------------------- preview

def keep_from(keep, at):
    return [(max(a, at), b) for a, b in keep if b > at]


def source_time(keep, elapsed):
    """Where in the original file we are after `elapsed` seconds of listening to the kept parts."""
    for a, b in keep:
        if elapsed < b - a:
            return a + elapsed
        elapsed -= b - a
    return keep[-1][1]


def _speaker(rate, channels):
    """A player for raw float samples on stdin, and the pattern of the 'heard so far' lines it prints."""
    if WINDOWS:
        # -stats with -v error: only the status line, which starts with the audio clock
        return ([tool("ffplay"), "-v", "error", "-stats", "-nodisp", "-autoexit", "-f", "f32le", "-sample_rate", str(rate),
                 "-ch_layout", "stereo" if channels == 2 else "mono", "-i", "pipe:0"], r"\s*([\d.]+) M-A:")
    return (["pacat", "-v", "--playback", "--raw", "--format=float32le", f"--rate={rate}", f"--channels={channels}",
             "--latency-msec=80", "--client-name=Kompressor"], r"Time: ([\d.]+) sec")


class Preview:
    """Plays the kept parts from `at` (seconds in the original file): PulseAudio on Linux, ffplay on Windows."""

    def __init__(self, source, analysis, settings, at):
        keep = keep_segments(analysis, settings)
        self.error = None
        self._keep = keep_from(keep, at)
        self._clock = None  # (seconds heard, when that was true)
        self._stopped = not self._keep
        self._procs = []
        if self._stopped:
            return
        rate, channels = 48000, min(source.channels, 2)
        raw = ["-f", "f32le", "-ar", str(rate), "-ac", str(channels)]
        level = subprocess.Popen([tool("ffmpeg"), "-nostdin", "-v", "error", *raw, "-i", "pipe:0",
                                  "-af", _level_filter(analysis, settings, keep), *raw, "-flush_packets", "1", "pipe:1"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **QUIET)
        cmd, self._heard = _speaker(rate, channels)
        speaker = subprocess.Popen(cmd, stdin=level.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   env={**os.environ, "LC_ALL": "C"}, **QUIET)
        level.stdout.close()
        self._procs = [level, speaker]
        threading.Thread(target=self._feed, args=(source.path, rate, channels, level), daemon=True).start()
        threading.Thread(target=self._listen, args=(speaker,), daemon=True).start()

    def _feed(self, path, rate, channels, level):
        try:
            for block in kept_pcm(path, self._keep, rate, channels, seek=True):
                level.stdin.write(block.tobytes())
        except AudioError as e:
            self.error = str(e)
        except OSError:
            pass  # stopped while writing
        finally:
            try:
                level.stdin.close()
            except OSError:
                pass
            level.wait()

    def _listen(self, speaker):
        """The player reports how much has really been heard; that is the clock."""
        text = said = ""
        while data := os.read(speaker.stderr.fileno(), 4096):
            *lines, text = re.split(r"[\r\n]", text + data.decode("utf-8", "replace"))
            for line in lines:
                if m := re.match(self._heard, line):
                    self._clock = float(m[1]), time.monotonic()
                elif line.strip():
                    said = line.strip()
        speaker.stderr.close()
        if speaker.wait() and not self._stopped:
            self.error = f"No sound output: {said}"
        self._stopped = True

    def position(self):
        """Seconds in the original file, or None once playback is over."""
        if self._stopped:
            return None
        if not self._clock:
            return self._keep[0][0]
        heard, when = self._clock
        return source_time(self._keep, heard + min(time.monotonic() - when, 0.2))

    def stop(self):
        self._stopped = True
        for proc in self._procs:
            if proc.poll() is None:
                proc.kill()
