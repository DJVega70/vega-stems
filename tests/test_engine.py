"""Engine tests with a fake separator (no models needed)."""
import os

import numpy as np
import soundfile as sf

from vega_stems.engine import (M_DEREVERB, M_GPU_INST, M_GPU_VOCALS, M_INST_BLEED, M_KARAOKE, M_SIX, M_VOX_BEST,
                               M_VOX_BLEEDLESS, M_VOX_FAST, Engine, JobSettings, plan_passes, stem_from_filename)

STEMS = {
    M_VOX_BEST: ["Vocals", "Instrumental"],
    M_VOX_FAST: ["Instrumental", "Vocals"],
    M_GPU_VOCALS: ["Vocals", "Instrumental"],
    M_GPU_INST: ["Instrumental", "Vocals"],
    M_VOX_BLEEDLESS: ["Vocals", "Instrumental"],
    M_INST_BLEED: ["Instrumental", "Bleed"],
    M_SIX: ["Vocals", "Drums", "Bass", "Guitar", "Piano", "Other"],
    M_DEREVERB: ["noreverb", "reverb"],
    M_KARAOKE: ["Vocals", "Instrumental"],
}


class FakeSep:
    def __init__(self, device, out, fmt, calls, fail_gpu=False):
        self.device, self.output_dir, self.fmt, self.calls, self.fail_gpu = device, out, fmt, calls, fail_gpu
        self.model = None

    def load_model(self, model_filename):
        self.model = model_filename

    def separate(self, path):
        if self.fail_gpu and self.device == "gpu":
            raise RuntimeError("DirectML device lost")
        self.calls.append((self.device, self.model, os.path.basename(path)))
        base = os.path.splitext(os.path.basename(path))[0]
        out = []
        for st in STEMS[self.model]:
            name = f"{base}_({st})_{self.model.split('.')[0]}.{self.fmt.lower()}"
            t = np.arange(44100) / 44100
            tone = (0.5 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
            sf.write(os.path.join(self.output_dir, name), np.stack([tone, tone], 1), 44100, subtype="PCM_24")
            out.append(name)  # relative, like audio-separator
        return out


def song(tmp_path):
    p = tmp_path / "My Song.wav"
    sf.write(p, np.random.default_rng(0).standard_normal((44100, 2)).astype(np.float32) * 0.1, 44100)
    return str(p)


def make(calls, **kw):
    return Engine(lambda d, o, f: FakeSep(d, o, f, calls, **kw))


def test_stem_name_parse():
    assert stem_from_filename("My Song_(Vocals)_model_bs.wav") == "Vocals"
    assert stem_from_filename("a_(b)_(No Reverb)_x.flac") == "No Reverb"


def test_vocals_basic(tmp_path):
    calls = []
    r = make(calls).run(song(tmp_path), JobSettings(device="cpu"))
    assert not r.error, r.error
    assert list(r.stems) == ["Vocals", "Instrumental"]
    for p in r.stems.values():
        assert os.path.exists(p) and os.path.basename(p).startswith("My Song - ")
    assert r.folder.endswith(os.path.join("Vega Stems", "My Song"))


def test_clean_six_stems_two_pass(tmp_path):
    calls = []
    s = JobSettings(mode="six", quality="best", clean=True, dereverb=True, split_backing=True, keep_removed=True, device="cpu")
    r = make(calls).run(song(tmp_path), s)
    assert not r.error, r.error
    models = [c[1] for c in calls]
    assert models == [M_VOX_BEST, M_SIX, M_DEREVERB, M_KARAOKE]
    # demucs ran on the instrumental from pass 1, not the original mix
    assert "(Instrumental)" in calls[1][2]
    assert {"Vocals", "Lead Vocals", "Backing Vocals", "Drums", "Bass", "Guitar", "Piano", "Other",
            "Reverb"} <= set(r.stems)
    assert len(plan_passes(s)) == 4


def test_clean_vocals(tmp_path):
    calls = []
    r = make(calls).run(song(tmp_path), JobSettings(quality="best", clean=True, device="cpu"))
    assert [c[1] for c in calls] == [M_VOX_BEST, M_VOX_BLEEDLESS, M_INST_BLEED]
    assert set(r.stems) == {"Vocals", "Instrumental"}


def test_gpu_falls_back_to_cpu(tmp_path):
    calls = []
    eng = make(calls, fail_gpu=True)
    r = eng.run(song(tmp_path), JobSettings(quality="fast", device="auto"))
    assert not r.error
    assert calls[0][0] == "cpu" and eng.gpu_failed
    assert "switched to CPU" in r.device_used


def test_fast_uses_two_specialised_gpu_models(tmp_path):
    calls = []
    r = make(calls).run(song(tmp_path), JobSettings(device="cpu"))
    assert [c[1] for c in calls] == [M_GPU_VOCALS, M_GPU_INST]
    assert set(r.stems) == {"Vocals", "Instrumental"}
    assert plan_passes(JobSettings()) == ["vocals", "instrumental"]


def test_roformer_gpu_failure_is_not_sticky_for_mdx(tmp_path):
    calls = []

    class RoformerOOM(FakeSep):
        def separate(self, path):
            if self.device == "gpu" and self.model.endswith(".ckpt"):
                raise RuntimeError("DML allocator out of memory")
            return super().separate(path)

    eng = Engine(lambda d, o, f: RoformerOOM(d, o, f, calls))
    r = eng.run(song(tmp_path), JobSettings(mode="six", clean=True, quality="best", roformer_gpu=True))
    assert not r.error, r.error
    assert eng.roformer_gpu_failed and not eng.gpu_failed
    assert calls[0] == ("cpu", M_VOX_BEST, "My Song.wav")
    assert calls[1][0] == "gpu"  # demucs still went to the GPU
    assert "Roformer" in r.device_used


def test_gpu_only_reports_error(tmp_path):
    r = make([], fail_gpu=True).run(song(tmp_path), JobSettings(device="gpu"))
    assert "DirectML" in r.error


def test_cleanup_mode_custom_output(tmp_path):
    calls = []
    out = tmp_path / "out"
    r = make(calls).run(song(tmp_path), JobSettings(mode="cleanup", dereverb=True, device="cpu", output_dir=str(out)))
    assert not r.error
    assert list(r.stems) == ["Vocals"]
    assert r.stems["Vocals"].startswith(str(out))


def test_rerun_with_locked_old_stem_keeps_going(tmp_path, monkeypatch):
    from pathlib import Path
    calls = []
    src = song(tmp_path)
    eng = make(calls)
    first = eng.run(src, JobSettings(device="cpu"))
    locked = first.stems["Instrumental"]
    real_unlink = Path.unlink

    def unlink(self, *a, **k):
        if str(self) == locked:
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", unlink)
    second = eng.run(src, JobSettings(device="cpu"))
    assert not second.error, second.error
    assert second.stems["Instrumental"].endswith("My Song - Instrumental (2).flac")
    assert second.stems["Vocals"] == first.stems["Vocals"]  # unlocked file was simply replaced


def test_gpu_only_still_finishes_roformer_on_cpu_when_experiment_fails(tmp_path):
    calls = []

    class RoformerOOM(FakeSep):
        def separate(self, path):
            if self.device == "gpu" and self.model.endswith(".ckpt"):
                raise RuntimeError("Could not allocate tensor. There is not enough GPU video memory available!")
            return super().separate(path)

    r = Engine(lambda d, o, f: RoformerOOM(d, o, f, calls)).run(
        song(tmp_path), JobSettings(quality="best", device="gpu", roformer_gpu=True))
    assert not r.error, r.error
    assert calls == [("cpu", M_VOX_BEST, "My Song.wav")]


def test_stems_match_hires_source_rate(tmp_path):
    src = tmp_path / "Aja.flac"
    sf.write(src, (np.random.default_rng(1).standard_normal((192000, 2)) * 0.1).astype(np.float32), 192000,
             subtype="PCM_24")
    r = make([]).run(str(src), JobSettings(device="cpu"))
    assert not r.error, r.error
    for p in r.stems.values():
        info = sf.info(p)
        assert p.endswith(".flac") and info.samplerate == 192000 and info.subtype == "PCM_24"
        assert abs(info.duration - 1.0) < 0.01
        y, _ = sf.read(p)
        # the 1 kHz tone survives the conversion at the right pitch
        spec = np.abs(np.fft.rfft(y[:, 0]))
        assert abs(np.fft.rfftfreq(len(y), 1 / 192000)[spec.argmax()] - 1000) < 5


def test_keep_44k_when_asked(tmp_path):
    src = tmp_path / "Aja.flac"
    sf.write(src, np.zeros((96000, 2), np.float32), 96000, subtype="PCM_24")
    r = make([]).run(str(src), JobSettings(device="cpu", match_source_rate=False))
    assert all(sf.info(p).samplerate == 44100 for p in r.stems.values())
