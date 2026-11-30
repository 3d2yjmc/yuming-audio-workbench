"""Decode a local media stream and separate a mono speech stem with Hybrid Demucs."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import zipfile

import numpy as np
import soundfile as sf

RATE = 44100
WHEEL = "https://files.pythonhosted.org/packages/2c/c6/fa760e12a2483469e2bf5058c5faff664acf66cadb4df2ad6205b016a73d/imageio_ffmpeg-0.6.0-py3-none-win_amd64.whl"
WHEEL_SHA = "02fa47c83703c37df6bfe4896aab339013f62bf02c5ebf2dce6da56af04ffc0a"
MODEL = "https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt"
MODEL_SHA = "a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816"


def fetch_asset(url, digest, target, report):
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as out, urlopen(url, timeout=30) as source:
            total = int(source.headers.get("Content-Length") or 0)
            hasher = hashlib.sha256()
            while block := source.read(1024 * 1024):
                hasher.update(block)
                out.write(block)
                report(f"下载组件 {out.tell() // 1048576} MB" + (f" / {total // 1048576} MB" if total else ""))
        if hasher.hexdigest() != digest:
            raise ValueError("组件校验失败，请重试下载。")
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def decoder(cache, report):
    exe = cache / "ffmpeg.exe"
    if not exe.is_file():
        wheel = cache / "imageio-ffmpeg-0.6.0.whl"
        fetch_asset(WHEEL, WHEEL_SHA, wheel, report)
        with zipfile.ZipFile(wheel) as archive:
            item, = [n for n in archive.namelist() if n.startswith("imageio_ffmpeg/binaries/") and n.endswith(".exe")]
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as out, archive.open(item) as source:
                shutil.copyfileobj(source, out)
            os.replace(out.name, exe)
    return exe


def prepare(source, folder, cache, report):
    import torch
    from torchaudio.models import hdemucs_high

    exe = decoder(cache, report)
    report("正在提取原声 WAV")
    stereo = folder / "原声.wav"
    run = subprocess.run([str(exe), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                          "-protocol_whitelist", "file,pipe", "-i", str(source), "-map", "0:a:0",
                          "-vn", "-ac", "2", "-ar", str(RATE), "-c:a", "pcm_s16le", str(stereo)],
                         capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if run.returncode or not stereo.is_file() or not sf.info(stereo).frames:
        raise ValueError("未能提取音轨。请确认素材含有可播放的声音。")
    report("正在准备人声分离模型")
    weights = cache / "hdemucs_high_trained.pt"
    fetch_asset(MODEL, MODEL_SHA, weights, report)
    sources = ["drums", "bass", "other", "vocals"]
    model = hdemucs_high(sources=sources)
    model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
    model.eval()
    # CPU inference keeps the Drama model's GPU budget available.
    window, overlap = 6 * RATE, RATE // 2
    step = window - overlap
    full = folder / "完整人声.wav"
    with torch.inference_mode(), sf.SoundFile(stereo) as audio, sf.SoundFile(
            full, "w", samplerate=RATE, channels=1, subtype="PCM_16") as output:
        pending = None
        for start in range(0, audio.frames, step):
            report(f"正在分离人声 {round(100 * start / audio.frames)}%")
            audio.seek(start)
            x = torch.from_numpy(audio.read(window, dtype="float32", always_2d=True).T.copy())
            count = x.shape[-1]
            mean, scale = x.mean(), x.std(unbiased=False).clamp_min(1e-5)
            padded = torch.nn.functional.pad((x - mean) / scale, (0, window - count))
            y = (model(padded.unsqueeze(0))[0, 3, :, :count].mean(0) * scale + mean).numpy()
            if pending is not None:
                n = min(len(pending), count)
                fade = np.linspace(0, 1, n, dtype=np.float32)
                y[:n] = pending[:n] * (1 - fade) + y[:n] * fade
            if start + count >= audio.frames:
                output.write(y)
                break
            output.write(y[:step])
            pending = y[step:].copy()
    return full
