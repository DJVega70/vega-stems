# Vega Stems

**Vega Productions · AI stem separation for FL Studio** (Windows x64)

Drop in songs, get clean stems, and drag them straight into FL Studio.
It runs on the GPU through DirectML (tuned for the Minisforum AI X1 Pro's Radeon 890M) and falls back to the CPU on its own if the GPU has trouble.

## Download
Go to **Releases**, download the newest `VegaStems-Setup.exe` and run it.
The first time you use each separation type, its AI model downloads once to
`%LOCALAPPDATA%\Vega Productions\Vega Stems\models`. After that it works offline.

## What it does
| Split into | Model |
|---|---|
| Vocals + Instrumental: **Best** | BS-Roformer (Viperx 1297) |
| Vocals + Instrumental: **Fast** | MDX-Net Inst HQ 3 (ONNX) |
| 4 stems: vocals, drums, bass, other | Demucs v4 htdemucs_ft |
| 6 stems: vocals, drums, bass, guitar, piano, other | Demucs v4 htdemucs_6s |
| Vocal clean-up only | for a vocal you already have |

**Clean mode (2-pass)**
* Vocals/Instrumental: a second pass runs the vocal through a bleedless vocal model and the instrumental through a bleed suppressor.
* 4/6 stems: BS-Roformer pulls the vocal out first, then Demucs splits only the instrumental, so drums, bass and the rest carry no vocal bleed.

**Vocal clean-up:** remove reverb (MelBand Roformer de-reverb), remove echo/delay, remove noise/hiss, and split lead from backing vocals. You can also choose to save what was removed (the reverb tail, for example).

**Workflow:** batch queue (drop whole folders), a spectrogram for each stem (click it to seek, Space to play/pause), drag stems into FL Studio, and a right-click **Split with Vega Stems** option for audio files in Explorer.

Stems are saved as `Song\Song - Vocals.wav` and so on, in a `Vega Stems` folder next to the song, or anywhere you choose. They aren't re-normalised, so they still add back up to the mix.

## Command line
```
VegaStems.exe --cli "song.wav" --mode six --clean --dereverb --device auto --out D:\Stems
```

## Build
GitHub Actions (`.github/workflows/build.yml`) installs `requirements.txt` on Python 3.11, runs the tests, freezes the app with PyInstaller (ffmpeg bundled), smoke-tests real separations with the packaged exe, builds the Inno Setup installer and publishes a release.

Engine: [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator) with torch-directml + onnxruntime-directml.
