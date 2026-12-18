"""Spectrogram rendering (numpy only, no GUI imports) so it can be tested headless."""
from __future__ import annotations

import numpy as np


def _colormap() -> np.ndarray:
    """256x3 uint8 'Vega' palette: black -> deep purple -> magenta -> orange -> warm white."""
    stops = [
        (0.00, (8, 6, 14)),
        (0.25, (52, 18, 92)),
        (0.50, (168, 30, 140)),
        (0.75, (250, 120, 40)),
        (1.00, (255, 240, 200)),
    ]
    xs = np.linspace(0, 1, 256)
    out = np.zeros((256, 3), np.float32)
    for c in range(3):
        out[:, c] = np.interp(xs, [s[0] for s in stops], [s[1][c] for s in stops])
    return out.astype(np.uint8)


CMAP = _colormap()


def load_mono(path: str, max_sr: int = 22050):
    import soundfile as sf

    data, sr = sf.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    step = max(1, sr // max_sr)
    return mono[::step], sr / step


def spectrogram_rgb(samples: np.ndarray, sr: float, width: int = 1600, height: int = 360,
                    n_fft: int = 2048, floor_db: float = -90.0) -> np.ndarray:
    """Log-frequency spectrogram as an (height, width, 3) uint8 image, low notes at the bottom."""
    samples = np.asarray(samples, np.float32)
    if samples.size < n_fft:
        samples = np.pad(samples, (0, n_fft - samples.size))
    hop = max(1, (samples.size - n_fft) // max(1, width - 1))
    idx = np.arange(width) * hop
    idx = idx[idx + n_fft <= samples.size]
    frames = samples[idx[:, None] + np.arange(n_fft)[None, :]] * np.hanning(n_fft).astype(np.float32)
    mag = np.abs(np.fft.rfft(frames, axis=1)).T  # (bins, frames)
    db = 20 * np.log10(mag + 1e-9)
    db -= db.max() if np.isfinite(db.max()) else 0
    # log frequency axis 30 Hz .. Nyquist
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    target = np.geomspace(30, sr / 2, height)
    rows = np.clip(np.searchsorted(freqs, target), 0, len(freqs) - 1)
    img = db[rows][::-1]
    norm = np.clip((img - floor_db) / -floor_db, 0, 1)
    rgb = CMAP[(norm * 255).astype(np.uint8)]
    if rgb.shape[1] != width:  # very short files: stretch
        x = np.linspace(0, rgb.shape[1] - 1, width).astype(int)
        rgb = rgb[:, x]
    return np.ascontiguousarray(rgb)
