"""Command-line mode:  VegaStems.exe --cli song.wav [--mode six] [--clean] [--device cpu] ...

Also used by the GitHub Actions smoke test to prove the packaged app really separates audio.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys

from .engine import MODES, JobSettings


def run_cli(argv) -> int:
    ap = argparse.ArgumentParser(prog="VegaStems --cli")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--mode", choices=list(MODES), default="vocals")
    ap.add_argument("--quality", choices=["fast", "best", "max"], default="fast")
    ap.add_argument("--roformer-gpu", action="store_true", help="experimental: try Roformer models on the GPU")
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--dereverb", action="store_true")
    ap.add_argument("--deecho", action="store_true")
    ap.add_argument("--denoise", action="store_true")
    ap.add_argument("--backing", action="store_true")
    ap.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto")
    ap.add_argument("--format", choices=["WAV", "FLAC"], default="FLAC")
    ap.add_argument("--keep-44k", action="store_true", help="don't convert stems back to the song's sample rate")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="", help="write results to this JSON file")
    ap.add_argument("--gpu-info", action="store_true", help="print GPU detection and exit")
    a = ap.parse_args(argv)

    from . import worker

    worker._add_bundled_ffmpeg()
    worker._ensure_soxr()
    from .engine import Engine

    if a.gpu_info:
        info = Engine.gpu_info()
        print(json.dumps(info))
        if a.json:
            json.dump(info, open(a.json, "w"))
        return 0

    s = JobSettings(mode=a.mode, quality=a.quality, clean=a.clean, dereverb=a.dereverb, deecho=a.deecho,
                    denoise=a.denoise, split_backing=a.backing, device=a.device, roformer_gpu=a.roformer_gpu, output_format=a.format, match_source_rate=not a.keep_44k,
                    output_dir=a.out)
    eng = Engine()
    results, ok = [], True
    for f in a.files:
        r = eng.run(f, s, lambda m, p: print(f"[{p * 100:5.1f}%] {m}", flush=True))
        results.append(dataclasses.asdict(r))
        if r.error:
            ok = False
            print("ERROR:", r.error, file=sys.stderr)
        else:
            for k, v in r.stems.items():
                print(f"  {k}: {v}")
            print(f"  ({r.seconds:.1f}s on {r.device_used})")
    if a.json:
        json.dump(results, open(a.json, "w"), indent=2)
    return 0 if ok and a.files else 1
