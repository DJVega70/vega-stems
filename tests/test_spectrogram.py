import numpy as np

from vega_stems.spectrogram import spectrogram_rgb


def test_tone_shows_up_at_right_height():
    sr = 22050
    t = np.arange(sr * 3) / sr
    y = np.sin(2 * np.pi * 440 * t).astype(np.float32)
    img = spectrogram_rgb(y, sr, width=400, height=200)
    assert img.shape == (200, 400, 3) and img.dtype == np.uint8
    row_brightness = img.mean(axis=(1, 2))
    peak_row = int(row_brightness.argmax())
    expected = 200 - 1 - int(np.log(440 / 30) / np.log((sr / 2) / 30) * 199)
    assert abs(peak_row - expected) <= 4


def test_short_file():
    img = spectrogram_rgb(np.zeros(100, np.float32), 22050, width=300, height=100)
    assert img.shape == (100, 300, 3)
