"""Separation worker process.

The heavy lifting (PyTorch, DirectML, ONNX Runtime) runs in its own process so
the window never freezes, Stop can kill a job instantly, and a GPU driver crash
can't take the app down with it.
"""
from __future__ import annotations

import dataclasses
import io
import os
import sys
import time
import traceback


def _quiet_std():
    # Windowed (no-console) builds have no stdout/stderr; libraries that print would crash.
    if sys.stdout is None:
        sys.stdout = io.StringIO()
    if sys.stderr is None:
        sys.stderr = io.StringIO()


def _hide_child_consoles():
    """audio-separator calls `ffmpeg -version`; don't flash a black window each time."""
    if os.name != "nt":
        return
    import subprocess

    orig = subprocess.Popen.__init__

    def init(self, *a, **kw):
        kw["creationflags"] = kw.get("creationflags", 0) | 0x08000000  # CREATE_NO_WINDOW
        orig(self, *a, **kw)

    subprocess.Popen.__init__ = init


def _patch_tqdm(report):
    """Route audio-separator's tqdm progress bars to the GUI (must run before it is imported)."""
    import tqdm as tqdm_mod

    base = tqdm_mod.tqdm

    class Reporting(base):
        def __init__(self, *a, **kw):
            kw["file"] = io.StringIO()
            kw.pop("disable", None)
            super().__init__(*a, **kw)
            self._last = 0.0

        def update(self, n=1):
            r = super().update(n)
            now = time.time()
            if self.total and now - self._last > 0.25:
                self._last = now
                report(self.n / self.total)
            return r

    tqdm_mod.tqdm = Reporting
    try:
        import tqdm.auto as ta

        ta.tqdm = Reporting
    except Exception:
        pass


def _ensure_soxr():
    """librosa imports `soxr` for resampling. If its native DLL can't load, fall back to scipy."""
    try:
        import soxr  # noqa: F401
        return
    except Exception as e:  # pragma: no cover - only hit in broken frozen builds
        import logging
        import types

        logging.getLogger("vega_stems").warning("soxr unavailable (%s); using scipy resampler", e)
        from math import gcd

        import numpy as np
        from scipy.signal import resample_poly

        def resample(x, in_rate, out_rate, quality="HQ"):
            in_rate, out_rate = int(round(in_rate)), int(round(out_rate))
            g = gcd(in_rate, out_rate)
            return resample_poly(np.asarray(x), out_rate // g, in_rate // g, axis=0).astype(np.asarray(x).dtype)

        mod = types.ModuleType("soxr")
        mod.resample = resample
        mod.__version__ = "0.0-scipy"
        for q in ("QQ", "LQ", "MQ", "HQ", "VHQ"):
            setattr(mod, q, q)
        sys.modules["soxr"] = mod


def _add_bundled_ffmpeg():
    here = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    for cand in (os.path.join(here, "ffmpeg"), os.path.join(here, "_internal", "ffmpeg"), here):
        if os.path.exists(os.path.join(cand, "ffmpeg.exe")) or os.path.exists(os.path.join(cand, "ffmpeg")):
            os.environ["PATH"] = cand + os.pathsep + os.environ.get("PATH", "")
            return


def worker_main(cmd_q, evt_q):
    """Entry point of the worker process. Reads ("job", id, path, settings-dict) commands."""
    _quiet_std()
    _hide_child_consoles()
    _add_bundled_ffmpeg()
    _ensure_soxr()

    current = {"cb": None}

    def on_tqdm(frac):
        cb = current["cb"]
        if cb:
            cb(frac)

    _patch_tqdm(on_tqdm)

    import logging

    log_path = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                            "Vega Productions", "Vega Stems", "vega-stems.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logging.basicConfig(filename=log_path, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from .engine import Engine, JobSettings

    engine = Engine()
    evt_q.put(("gpu", Engine.gpu_info()))

    while True:
        cmd = cmd_q.get()
        if cmd is None or cmd[0] == "quit":
            break
        if cmd[0] != "job":
            continue
        _, job_id, path, sdict = cmd
        settings = JobSettings(**{k: v for k, v in sdict.items() if k in {f.name for f in dataclasses.fields(JobSettings)}})

        def progress(msg, frac, _id=job_id):
            evt_q.put(("progress", _id, msg, float(frac)))

        def hook(cb):
            current["cb"] = cb

        try:
            res = engine.run(path, settings, progress, hook)
            evt_q.put(("done", job_id, dataclasses.asdict(res)))
        except Exception:
            evt_q.put(("done", job_id, {"source": path, "error": traceback.format_exc(limit=3), "stems": {}}))
        finally:
            current["cb"] = None
