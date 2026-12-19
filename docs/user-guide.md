# Kompressor user guide

Kompressor works on two folders. Every audio file you put in the **input folder** shows up in its list;
what you convert lands in the **output folder** as MP3. Your original recordings are never changed.

| Installed on Windows | Run from source |
|---|---|
| `Documents\Kompressor\Input` and `Documents\Kompressor\Output` | `input/` and `output/` next to `kompressor.py` |

Click the empty list to open the input folder, and click the message display at the top right to open the output folder.

![The Kompressor window](window.png)

## The file list

New files appear by themselves within a second or two, once they have finished copying. Removed files disappear.
Anything FFmpeg can read works: WAV, MP3, M4A/AAC, FLAC, Ogg, Opus, WMA, even a video's sound track.
Only the first audio track is used, and anything with more than two channels is mixed down to stereo.
A file with no readable audio is skipped, and the display says so.

The lamp in front of each file shows where it stands: dark when idle, yellow while it waits or converts
(the percentage is shown on the right), green once done, red if it failed. The display then explains why.

Click a file to select it: the controls and the waveform then show that file.

**Output name**: the paper label on the right is the name of the MP3, without `.mp3`. Type over it to change it.
Characters Windows does not allow in file names are dropped, and if two files would get the same name,
the second one gets `-2`, the third `-3`, and so on.

## This file, or all files

The **Settings and names for** switch decides what the controls act on:

- **This file**: each file keeps its own settings and its own output name. This is where you start.
- **All files**: one set of settings for every file. It starts as a copy of the file you were looking at.
  The output names then come from the **Name pattern**: `*` stands for the original name and `#` for a number.
  `Lecture #` gives *Lecture 1*, *Lecture 2*… and `###` pads the numbers to *001*, *002*… so they sort well.
  A pattern with neither `*` nor `#` gets a number added at the end.

Switching back to *This file* gives every file its own settings and name back.

## Compression

The **kbps** dial sets the MP3 bitrate, from 320 (light compression, big file) to 32 (heavy compression, small file).
96 kbps is a good default for speech. The meter next to it shows how hard that squeezes the selected file:
a mono recording needs half the bitrate of a stereo one for the same quality, so it reads lighter.
At 32 kbps per channel or less, Kompressor also halves the sample rate, which sounds cleaner than spending those few bits on treble.

Under the meter, the size estimate shows the file now and after conversion, for this file or for all of them.

## Blank detection

- **Threshold** (fader, −70 to −10 dB): anything quieter than this counts as blank and is cut.
  Each file starts with a threshold suggested from its own recording: under the voice, above the room noise.
  Moving the fader overrides the suggestion for that file. The dashed line on the waveform shows the threshold.
- **In margin** (0 to 2 s, default 0.10 s): quiet kept before every sound, so words do not start abruptly.
- **Out margin** (0 to 2 s, default 0.20 s): quiet kept after every sound.

Gaps shorter than a tenth of a second are left alone, and a lone click shorter than 30 ms counts as blank.
Every cut gets a 3 ms fade, so cuts do not click.

## Trim

The **Start** and **End** knobs cut that many seconds off the beginning and the end. Most of each knob's travel
covers the first seconds, so fine trims are easy even in an hour-long file.

## Normalise

On (the default), the kept parts are brought to −16 LUFS, the usual loudness for podcasts and spoken word, and a
limiter keeps peaks under −3 dBFS. Quiet recordings are never boosted more than +30 dB, so a near-silent file
does not turn into hiss. Off, the level is left as it is.

## Using the knobs and the fader

Drag them, or point at them and turn the mouse wheel. Arrow keys work too once one has been clicked.
Hold **Shift** for fine steps. **Double-click** to put one back to its default.

## Listening

The waveform shows the selected file: **teal** is kept, **amber** is blank and will be removed, **hatched red** is trimmed off.
Point at it to see the time. **Scroll** to zoom in and out, and **Shift + scroll** to move along.

Click anywhere on the waveform to listen from there, with the cuts and the levelling applied.
**Play** (or the **Space** bar) starts and stops. Turn a control while listening and playback restarts from the same spot,
so you hear the change at once. The display at the bottom right shows the length before and after the cuts.

## Converting

- **Convert this file** converts the selected file with its settings.
- **Convert all** converts every file in the list. While it runs, it becomes **Stop converting**.

Several files convert at once. An MP3 only appears once it is completely written: if you stop, nothing half-written
is left behind, and an earlier MP3 with the same name is kept. A finished conversion replaces an earlier MP3 with the
same name. Tags such as the title are carried over from the original.
