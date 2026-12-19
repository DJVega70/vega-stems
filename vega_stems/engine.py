"""Vega Stems separation engine.

Wraps python-audio-separator so the rest of the app only deals with
"jobs" (one song + settings) and "stems" (name -> wav file).

Every job runs as a chain of passes. A pass = one model run on one input
file. Passes write into a scratch folder, then the stems we keep are moved
into  <output>/<song name>/<song name> - <Stem>.wav
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("vega_stems")

# --------------------------------------------------------------------------
# Models (file names as published in the audio-separator model list)
# --------------------------------------------------------------------------
M_VOX_BEST = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"  # BS-Roformer Viperx 1297
M_VOX_FAST = "UVR-MDX-NET-Inst_HQ_3.onnx"  # legacy single-model fast split (kept for tests/CLI)
M_GPU_VOCALS = "Kim_Vocal_2.onnx"  # vocal-focused MDX-Net (vocals SDR ~10.2), ONNX on DirectML
M_GPU_INST = "UVR-MDX-NET-Inst_HQ_4.onnx"  # instrumental-focused MDX-Net (inst SDR ~15.5)
M_VOX_BLEEDLESS = "mel_band_roformer_kim_ft2_bleedless_unwa.ckpt"
M_INST_BLEED = "mel_band_roformer_bleed_suppressor_v1.ckpt"
M_SIX = "htdemucs_6s.yaml"
M_FOUR = "htdemucs_ft.yaml"
M_DEREVERB = "dereverb_mel_band_roformer_anvuew_sdr_19.1729.ckpt"
M_DEECHO = "UVR-De-Echo-Normal.pth"
M_DENOISE = "UVR-DeNoise.pth"
M_KARAOKE = "mel_band_roformer_karaoke_becruily.ckpt"

MODES = {
    "vocals": "Vocals + Instrumental",
    "four": "4 Stems (vocals, drums, bass, other)",
    "six": "6 Stems (vocals, drums, bass, guitar, piano, other)",
    "cleanup": "Vocal clean-up only (input is already a vocal)",
}

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg", ".m4a", ".aac", ".wma", ".opus"}

STEM_ORDER = ["Vocals", "Lead Vocals", "Backing Vocals", "Instrumental", "Drums", "Bass",
              "Guitar", "Piano", "Other", "Reverb", "Echo", "Noise"]


@dataclass
class JobSettings:
    mode: str = "vocals"  # key of MODES
    quality: str = "fast"  # "fast" (GPU MDX-Net) | "best" (Roformer, CPU) | "max" (Roformer, CPU, slowest)
    clean: bool = False  # two-pass clean mode
    dereverb: bool = False
    deecho: bool = False
    denoise: bool = False
    split_backing: bool = False  # lead / backing vocals
    keep_removed: bool = False  # also save the reverb/echo/noise that was removed
    device: str = "auto"  # "auto" | "gpu" | "cpu"
    roformer_gpu: bool = False  # experimental: run Roformer models on DirectML (falls back to CPU)
    output_format: str = "FLAC"  # "FLAC" | "WAV"
    match_source_rate: bool = True  # resample stems back to the song's own rate (e.g. 96 / 192 kHz)
    output_dir: str = ""  # empty = next to the song, in a "Vega Stems" folder


@dataclass
class JobResult:
    source: str
    folder: str = ""
    stems: dict = field(default_factory=dict)  # stem name -> file path
    seconds: float = 0.0
    device_used: str = ""
    error: str = ""


ProgressFn = Callable[[str, float], None]  # (message, fraction 0..1 for the whole job)


def default_output_dir(source: str) -> str:
    return str(Path(source).parent / "Vega Stems")


def models_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    d = os.path.join(base, "Vega Productions", "Vega Stems", "models")
    os.makedirs(d, exist_ok=True)
    return d


def stem_from_filename(path: str) -> str:
    """audio-separator names files  <song>_(<Stem>)_<model>.wav  -> 'Stem'."""
    found = re.findall(r"_\(([^)]+)\)", Path(path).name)
    return found[-1] if found else Path(path).stem


def norm_stem(name: str) -> str:
    key = re.sub(r"[^a-z]", "", name.lower())
    table = {
        "vocals": "Vocals", "vocal": "Vocals", "instrumental": "Instrumental", "inst": "Instrumental",
        "drums": "Drums", "bass": "Bass", "guitar": "Guitar", "piano": "Piano", "other": "Other",
        "noreverb": "No Reverb", "reverb": "Reverb", "noecho": "No Echo", "echo": "Echo",
        "nonoise": "No Noise", "noise": "Noise", "bleed": "Bleed", "karaoke": "Karaoke",
    }
    return table.get(key, name.strip().title())


def resample_file(path: str, target_sr: int) -> None:
    """Rewrite a stem at target_sr, keeping its bit depth (24-bit stays 24-bit)."""
    import numpy as np
    import soundfile as sf

    info = sf.info(path)
    if int(info.samplerate) == int(target_sr):
        return
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    try:
        import soxr

        out = soxr.resample(data, sr, target_sr, "VHQ")
    except Exception:  # soxr missing/broken: polyphase resampler from scipy
        from math import gcd

        from scipy.signal import resample_poly

        g = gcd(int(sr), int(target_sr))
        out = resample_poly(data, int(target_sr) // g, int(sr) // g, axis=0)
    out = np.clip(np.asarray(out, np.float32), -1.0, 1.0)
    subtype = info.subtype if info.subtype in ("PCM_16", "PCM_24", "PCM_32", "FLOAT") else "PCM_24"
    if info.format == "FLAC" and subtype not in ("PCM_16", "PCM_24"):
        subtype = "PCM_24"
    tmp = path + ".tmp"
    sf.write(tmp, out, int(target_sr), subtype=subtype, format=info.format)
    os.replace(tmp, path)


def free_dest(folder: Path, base: str, ext: str) -> Path:
    """Replace an older stem with the same name — unless it's open somewhere (FL Studio, a player),
    in which case keep it and save the new one as  'Song - Vocals (2).wav'."""
    n = 1
    while True:
        dest = folder / (f"{base}{ext}" if n == 1 else f"{base} ({n}){ext}")
        if not dest.exists():
            return dest
        try:
            dest.unlink()
            return dest
        except OSError:  # locked (WinError 32) or read-only
            n += 1


def plan_passes(s: JobSettings) -> list[str]:
    """Human-readable list of the passes a job will run (used for progress + tests)."""
    p: list[str] = []
    if s.mode == "vocals":
        p += ["vocals", "instrumental"] if s.quality == "fast" else ["split"]
        if s.clean:
            p += ["clean-vocals", "clean-instrumental"]
    elif s.mode in ("four", "six"):
        if s.clean:
            p += (["vocals", "instrumental"] if s.quality == "fast" else ["split"]) + ["stems-from-instrumental"]
        else:
            p.append("stems")
    if s.dereverb:
        p.append("dereverb")
    if s.deecho:
        p.append("deecho")
    if s.denoise:
        p.append("denoise")
    if s.split_backing:
        p.append("backing")
    return p


class Engine:
    """Runs separation jobs. One Engine lives in the worker process."""

    def __init__(self, separator_factory=None):
        # separator_factory(device:str, output_dir:str, fmt:str) -> object with
        # load_model(name) and separate(path) -> list[str]. Injected in tests.
        self._factory = separator_factory or self._real_separator
        self._cache: dict = {}  # (device, fmt) -> separator
        self.gpu_failed = False  # sticky: once DirectML breaks, stay on CPU this session
        self._quality = "best"
        self.roformer_gpu_failed = False

    # ------------------------------------------------------------------ devices
    @staticmethod
    def gpu_info() -> dict:
        """What GPU acceleration is available. Safe to call without models."""
        info = {"directml": False, "name": "", "onnx_dml": False, "torch": "", "error": ""}
        try:
            import torch

            info["torch"] = torch.__version__
            import torch_directml  # noqa

            if torch_directml.is_available():
                info["directml"] = True
                try:
                    info["name"] = str(torch_directml.device_name(torch_directml.default_device())).replace("\x00", "").strip()
                except Exception:
                    info["name"] = "DirectML GPU"
        except Exception as e:
            log.exception("GPU detection failed")
            info["error"] = f"{type(e).__name__}: {e}"
        try:
            import onnxruntime as ort

            info["onnx_dml"] = "DmlExecutionProvider" in ort.get_available_providers()
        except Exception:
            pass
        return info

    def _devices_for(self, s: JobSettings) -> list[str]:
        if s.device == "cpu" or self.gpu_failed:
            return ["cpu"]
        if s.device == "gpu":
            return ["gpu"]
        return ["gpu", "cpu"]

    def _real_separator(self, device: str, output_dir: str, fmt: str):
        import torch
        from audio_separator.separator import Separator

        # Leave PyTorch's thread count at its default (one per physical core). Forcing every
        # logical thread (24 on the Ryzen AI 9 HX 370) oversubscribes the cores and runs slower.
        overlap = {"fast": 2, "best": 2, "max": 4}.get(self._quality, 2)
        return Separator(
            log_level=logging.WARNING,
            model_file_dir=models_dir(),
            output_dir=output_dir,
            output_format=fmt,
            use_soundfile=True,
            use_directml=(device == "gpu"),
            normalization_threshold=1.0,  # don't re-normalise stems: they must still add back up
            # denoise runs each MDX model twice (normal + inverted) and cancels the model's own hiss/phasing
            mdx_params={"hop_length": 1024, "segment_size": 256, "overlap": 0.5, "batch_size": 1,
                        "enable_denoise": True},
            demucs_params={"segment_size": "Default", "shifts": 1 if self._quality != "max" else 2,
                           "overlap": 0.25, "segments_enabled": True},
            # Roformer windows: 2 halves the work of the model default (4-8) for a tiny quality cost
            mdxc_params={"segment_size": 256, "override_model_segment_size": False, "batch_size": 1,
                         "overlap": overlap, "pitch_shift": 0},
        )

    def _separator(self, device: str, fmt: str, scratch: str):
        key = (device, fmt, self._quality)
        sep = self._cache.get(key)
        if sep is None:
            sep = self._factory(device, scratch, fmt)
            self._cache[key] = sep
        # point every pass at this job's scratch folder
        sep.output_dir = scratch
        mi = getattr(sep, "model_instance", None)
        if mi is not None:
            mi.output_dir = scratch
        return sep

    # ------------------------------------------------------------------ passes
    def _run_model(self, model: str, src: str, s: JobSettings, scratch: str, state: dict) -> dict:
        """Run one model on one file; returns {stem name: path} (paths inside scratch)."""
        last_err = None
        is_roformer = model.endswith(".ckpt")
        if s.roformer_gpu and is_roformer and not self.roformer_gpu_failed:
            os.environ["AUDIO_SEPARATOR_FORCE_DML_MDXC"] = "1"
        else:
            os.environ.pop("AUDIO_SEPARATOR_FORCE_DML_MDXC", None)
        devices = self._devices_for(s)
        if is_roformer and s.roformer_gpu and "cpu" not in devices:
            devices = devices + ["cpu"]  # the experimental GPU try always promises a CPU finish
        for device in devices:
            try:
                sep = self._separator(device, s.output_format, scratch)
                if getattr(sep, "_vega_loaded", None) != model:
                    sep.load_model(model_filename=model)
                    sep._vega_loaded = model
                    mi = getattr(sep, "model_instance", None)
                    if mi is not None:
                        mi.output_dir = scratch
                files = sep.separate(src)
                out = {}
                for f in files:
                    p = f if os.path.isabs(f) else os.path.join(scratch, f)
                    out[norm_stem(stem_from_filename(p))] = p
                if not out:
                    raise RuntimeError(f"{model} produced no audio")
                state["device"] = "GPU (DirectML)" if device == "gpu" else "CPU"
                return out
            except Exception as e:  # GPU problems -> retry on CPU
                last_err = e
                log.exception("pass %s failed on %s", model, device)
                if device == "gpu" and is_roformer and s.roformer_gpu:
                    # Roformer on DirectML is experimental: only stop trying it, keep the GPU for MDX-Net
                    self.roformer_gpu_failed = True
                    os.environ.pop("AUDIO_SEPARATOR_FORCE_DML_MDXC", None)
                    state["note"] = "Roformer didn't fit on the GPU; finished it on CPU"
                elif device == "gpu":
                    self.gpu_failed = True
                    self._cache.pop(("gpu", s.output_format, self._quality), None)
                    state["note"] = f"GPU failed ({type(e).__name__}); switched to CPU"
        raise RuntimeError(f"{model}: {last_err}") from last_err

    # ------------------------------------------------------------------ job
    def run(self, source: str, s: JobSettings, progress: Optional[ProgressFn] = None,
            pass_progress_hook: Optional[Callable[[Callable[[float], None]], None]] = None) -> JobResult:
        t0 = time.time()
        progress = progress or (lambda m, f: None)
        res = JobResult(source=source)
        song = Path(source).stem
        out_root = Path(s.output_dir or default_output_dir(source))
        folder = out_root / song
        folder.mkdir(parents=True, exist_ok=True)
        res.folder = str(folder)
        scratch = tempfile.mkdtemp(prefix="vegastems_")
        steps = plan_passes(s) or ["copy"]
        state = {"device": "", "note": ""}
        done = 0

        def step(label: str, model: str, src: str) -> dict:
            nonlocal done
            base = done / len(steps)
            span = 1 / len(steps)
            progress(f"{label}…", base)
            if pass_progress_hook:
                pass_progress_hook(lambda f: progress(f"{label}…", base + span * max(0.0, min(1.0, f))))
            r = self._run_model(model, src, s, scratch, state)
            done += 1
            progress(f"{label} done", done / len(steps))
            return r

        stems: dict[str, str] = {}
        removed: dict[str, str] = {}
        self._quality = s.quality
        def split_vi(src):
            """Vocals + instrumental. Fast = two specialised MDX-Net models on the GPU, else BS-Roformer."""
            if s.quality == "fast":
                rv = step("GPU pass: vocals (Kim Vocal 2)", M_GPU_VOCALS, src)
                ri = step("GPU pass: instrumental (Inst HQ 4)", M_GPU_INST, src)
                return rv["Vocals"], ri["Instrumental"]
            r = step("Splitting vocals / instrumental (BS-Roformer)", M_VOX_BEST, src)
            return r["Vocals"], r["Instrumental"]

        try:
            if s.mode == "vocals":
                stems["Vocals"], stems["Instrumental"] = split_vi(source)
                if s.clean:
                    r2 = step("Clean pass: removing music bleed from vocals", M_VOX_BLEEDLESS, stems["Vocals"])
                    stems["Vocals"] = r2.get("Vocals", stems["Vocals"])
                    r3 = step("Clean pass: removing vocal bleed from instrumental", M_INST_BLEED, stems["Instrumental"])
                    stems["Instrumental"] = r3.get("Instrumental", stems["Instrumental"])
            elif s.mode in ("four", "six"):
                model = M_SIX if s.mode == "six" else M_FOUR
                if s.clean:
                    stems["Vocals"], inst = split_vi(source)
                    r2 = step("Splitting the instrumental into stems", model, inst)
                    for k, v in r2.items():
                        if k != "Vocals":
                            stems[k] = v
                    if "Vocals" in r2:  # leftover vocal bleed from pass 2 goes into Other
                        removed["Vocal Bleed"] = r2["Vocals"]
                else:
                    stems.update(step("Splitting stems", model, source))
            elif s.mode == "cleanup":
                stems["Vocals"] = source
            else:
                raise ValueError(f"unknown mode {s.mode}")

            # ---- vocal clean-up chain
            if "Vocals" in stems:
                v = stems["Vocals"]
                if s.dereverb:
                    r = step("De-reverb", M_DEREVERB, v)
                    v = r.get("No Reverb", v)
                    if "Reverb" in r:
                        removed["Reverb"] = r["Reverb"]
                if s.deecho:
                    r = step("De-echo", M_DEECHO, v)
                    v = r.get("No Echo", v)
                    if "Echo" in r:
                        removed["Echo"] = r["Echo"]
                if s.denoise:
                    r = step("De-noise", M_DENOISE, v)
                    v = r.get("No Noise", v)
                    if "Noise" in r:
                        removed["Noise"] = r["Noise"]
                stems["Vocals"] = v
                if s.split_backing:
                    r = step("Splitting lead / backing vocals", M_KARAOKE, v)
                    lead = next((k for k in r if k in ("Vocals", "Lead", "Lead Vocals")), None)
                    if lead is None:
                        lead = next(iter(r))
                    stems["Lead Vocals"] = r[lead]
                    rest = [k for k in r if k != lead]
                    if rest:
                        stems["Backing Vocals"] = r[rest[0]]

            if s.keep_removed:
                stems.update(removed)

            # ---- move results into the song folder
            ext = "." + s.output_format.lower()
            for name, path in stems.items():
                if s.mode == "cleanup" and path == source:
                    continue  # nothing was done to the original
                dest = free_dest(folder, f"{song} - {name}", ext)
                if os.path.abspath(path) == os.path.abspath(source):
                    shutil.copy2(path, dest)
                else:
                    shutil.move(path, dest)
                res.stems[name] = str(dest)
            if s.match_source_rate and res.stems:
                try:
                    import soundfile as sf

                    src_sr = int(sf.info(source).samplerate)
                except Exception:
                    src_sr = 0  # formats soundfile can't read (e.g. m4a): leave stems at 44.1 kHz
                if src_sr and src_sr != 44100:
                    progress(f"Matching the song's sample rate ({src_sr / 1000:g} kHz)…", 0.99)
                    for p in res.stems.values():
                        resample_file(p, src_sr)
            res.stems = dict(sorted(res.stems.items(),
                                    key=lambda kv: STEM_ORDER.index(kv[0]) if kv[0] in STEM_ORDER else 99))
            progress("Done" + (f" — {state['note']}" if state["note"] else ""), 1.0)
        except Exception as e:
            log.exception("job failed")
            res.error = str(e) or type(e).__name__
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
            res.seconds = time.time() - t0
            res.device_used = state["device"] + (f" ({state['note']})" if state["note"] else "")
        return res
