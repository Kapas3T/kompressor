<p align="center"><img src="assets/kompressor-256.png" width="160" alt="Kompressor icon: a screw press squeezing a waveform"></p>

# Kompressor

Kompressor turns long voice recordings (lectures, meetings, interviews, voice memos) into small,
clean MP3s. Drop recordings in a folder and it will:

- **cut the blanks**: silences longer than a tenth of a second go, with a little air kept around every sound;
- **trim** the start and the end, to the tenth of a second;
- **level the loudness** to −16 LUFS, the usual level for spoken word, with peaks held under −3 dBFS;
- **encode to MP3** at the bitrate you pick, and tell you the size before it writes anything.

What you hear in the preview is exactly what gets written: both use the same cutting and levelling code.

![The Kompressor window](docs/window.png)

## Install on Windows

1. Download `KompressorSetup-<version>.exe` from the [Releases page](https://github.com/Kapas3T/kompressor/releases).
2. Run it. It installs for your account only, so it does not ask for administrator rights.
3. Put recordings in **Documents\Kompressor\Input**. The converted MP3s land in **Documents\Kompressor\Output**.
   The Start menu has shortcuts to both folders.

Everything Kompressor needs (FFmpeg included) comes with the installer. Uninstalling it leaves both folders and your files alone.
Windows may warn that the installer is from an unknown publisher, because it is not code-signed: choose *More info*, then *Run anyway*.

## Run from source (Linux)

```sh
sudo apt install ffmpeg pulseaudio-utils python3-tk python3-numpy python3-pil python3-pil.imagetk
python3 kompressor.py
```

From source, the folders are `input/` and `output/` next to `kompressor.py`. Both are created on the first run.

## Documentation

- [User guide](docs/user-guide.md): every control, and what happens to your files.
- [Development](docs/development.md): how the code is laid out, running the tests, building the Windows installer and redrawing the icon.
