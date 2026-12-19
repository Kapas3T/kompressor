# Developing Kompressor

## Layout

| Path | What it is |
|---|---|
| `kompressor.py` | The window: state, the input-folder watcher, worker threads, conversion runs, preview. Also `main()` and `__version__`. |
| `engine.py` | Everything audio, no GUI: probing, analysis, deciding what stays, levelling, encoding, preview playback. |
| `hardware.py` | The look: brushed aluminium, knobs, fader, keys, displays, the file rack and the waveform scope, drawn with Pillow. |
| `tests/` | `test_engine.py` (the engine, with real FFmpeg runs) and `test_app.py` (drives the real window with mouse and key events). |
| `assets/` | The icon (`kompressor.png`, `kompressor-256.png`, `kompressor.ico`) and the bundled Ubuntu Sans font. |
| `tools/make_icon.py` | Draws the icon. |
| `packaging/` | The Windows build: `build.ps1`, the PyInstaller recipe `kompressor.spec`, the Inno Setup script `kompressor.iss`, and `THIRD-PARTY.txt`. |
| `.github/workflows/windows-installer.yml` | Builds the installer on GitHub. |

### How it fits together

FFmpeg does all decoding and encoding; numpy decides what stays. `engine.analyse()` reads a file once, through FFmpeg,
into peak levels every 10 ms (for the waveform and blank detection) and EBU R128 loudness every 100 ms (for normalising).
`engine.keep_segments()` turns that analysis and the settings into the list of `(from, to)` spans to keep. That one function
feeds the waveform colours, the size estimate, the preview and the conversion, so they always agree.

Converting streams only the kept samples into a second FFmpeg that levels and encodes them. It writes to a hidden
`.name.mp3.part` file and renames it at the end, so a half-written MP3 never shows.

The window never waits. Work runs in thread pools (reading the selected file, reading the rest in the background, writing),
and the threads hand results back by putting functions in `App.inbox`. The Tk loop runs those every 33 ms in `App._tick()`,
which also looks at the input folder once a second.

### Linux and Windows

The same code runs on both. The differences are all in a few places:

- **Preview playback**: `pacat` (PulseAudio) on Linux and `ffplay` on Windows. Both read raw samples on stdin and print how much
  has been heard, which is the preview's clock (`engine._speaker()`).
- **FFmpeg**: `engine.tool()` takes the copy in an `ffmpeg/` folder next to the code, where the Windows build puts it, and
  falls back to the `PATH`. On Windows every tool starts with `CREATE_NO_WINDOW`, so no console window flashes.
- **Font**: Ubuntu Sans ships in `assets/fonts`. Pillow loads it from there. On Windows, `hardware.load_ui_font()` also lends
  it to Tk for the life of the process.
- **Folders**: run from source, `input/` and `output/` sit next to `kompressor.py`. The installed app uses
  `Documents\Kompressor\Input` and `Output` (`kompressor.folders()`).

## Running it and testing it

```sh
sudo apt install ffmpeg pulseaudio-utils python3-tk python3-numpy python3-pil python3-pil.imagetk xvfb
python3 kompressor.py
python3 -m unittest discover tests                # opens windows on your screen
xvfb-run -a python3 -m unittest discover tests    # the same, on a virtual display
```

The tests make their own audio with FFmpeg, and the preview tests play it at about −80 dB, far too quiet to hear.
Set `KOMPRESSOR_NO_AUDIO=1` to skip the tests that need a sound card.

## Building the Windows installer

On Windows, with 64-bit Python 3.10 or newer:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Python "py -3.14"   # to pick the Python
```

This writes `dist\KompressorSetup-<version>.exe`, where the version comes from `__version__` in `kompressor.py`. The script:

1. makes a virtual environment in `packaging\build\venv` and installs `requirements.txt` and PyInstaller into it;
2. downloads the newest release of the [BtbN FFmpeg build](https://github.com/BtbN/FFmpeg-Builds) (LGPL, shared DLLs),
   which has ffmpeg, ffprobe, ffplay and the LAME MP3 encoder, and checks that the encoder is really there;
3. runs PyInstaller, which makes the program folder `packaging\build\dist\Kompressor` (`Kompressor.exe` and `_internal\`);
4. runs Inno Setup's `ISCC` on `packaging\kompressor.iss`. If Inno Setup is not installed, a portable copy is fetched into
   `packaging\build\innosetup` first.

Everything downloaded stays in `packaging\build\` and is reused next time. Delete that folder to start from scratch.

From WSL, copy the project to a Windows folder first, since PyInstaller does not cope well with `\\wsl$` paths.

The installer installs for the current user only (`%LOCALAPPDATA%\Programs\Kompressor`), with no administrator prompt.
It adds Start-menu shortcuts to the app and to its two folders, and creates those folders. Uninstalling leaves them alone.

The installer is not code-signed, so Windows SmartScreen warns on first run. Signing needs a code-signing certificate.
Once you have one, sign `Kompressor.exe` and the setup with `signtool`, or through Inno Setup's `SignTool` directive.

### On GitHub

`.github/workflows/windows-installer.yml` runs the same script on a Windows machine, then runs the engine tests against
the bundled FFmpeg. Start it from the *Actions* tab to get the installer as a downloadable artifact. To publish a release:

```sh
# set __version__ in kompressor.py to 1.1.0, commit, then:
git tag v1.1.0
git push origin v1.1.0
```

The workflow then attaches `KompressorSetup-1.1.0.exe` to a GitHub release for that tag.

## The icon

`tools/make_icon.py` draws the icon from scratch: a screw press over a slab, between a loud waveform (behind, teal to yellow)
and the same waveform squeezed flat (below, amber to red). The colours are the app's own: teal for what stays, amber for
what goes, red for what is cut. The press is ray-marched in numpy from signed distance fields, and the rest is painted with Pillow.

```sh
python3 tools/make_icon.py        # assets/kompressor.png, kompressor-256.png, kompressor.ico (about 1.5 minutes)
python3 tools/make_icon.py 384    # a quick preview in assets/kompressor-preview.png
```

To change it: `FOV` and `LIFT` frame the press, `press()` holds its shapes, `shade()` its materials and `environment()` its
reflections. `icon()` places the two waveform strips.

## Third-party software

The Windows build bundles FFmpeg (LGPL) and the Ubuntu Sans font (Ubuntu Font Licence), next to Python, NumPy, Pillow
and Tcl/Tk. `packaging/THIRD-PARTY.txt` lists them, and ships inside the program folder with their licence texts.
