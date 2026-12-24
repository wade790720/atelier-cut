"""Ambience and transition SFX: procedural synthesis plus optional AudioLDM2 (48kHz stereo WAV)."""
import wave
from pathlib import Path

import numpy as np

from .common import ROOT
from .workspace import cmd_catalog

SR = 48000


def _spectral_noise(n, slope, lo_hz, hi_hz, rng):
    """Generate smooth FFT-shaped colored noise (slope=0 white, 1 pink, 2 brown) band-limited to [lo_hz, hi_hz]."""
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    mag = np.zeros_like(freqs)
    mask = freqs >= 1.0
    mag[mask] = 1.0 / (freqs[mask] ** (slope * 0.5))
    hp = np.clip((freqs - lo_hz * 0.5) / (lo_hz * 0.75), 0.0, 1.0)
    lp = np.clip((hi_hz * 1.4 - freqs) / (hi_hz * 0.7), 0.0, 1.0)
    mag *= (0.5 - 0.5 * np.cos(np.pi * hp)) * (0.5 - 0.5 * np.cos(np.pi * lp))
    y = np.fft.irfft(spec * mag, n=n)
    return y / (np.max(np.abs(y)) + 1e-9)


def _write_stereo_wav(path, left, right, peak_db=-2.0):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) + 1e-9
    gain = (10.0 ** (peak_db / 20.0)) / peak
    pcm = np.clip(stereo * gain, -1.0, 1.0)
    data = (pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(data.tobytes())
    return path


def _smooth_edges(y, fade_s=0.35):
    m = min(len(y) // 4, int(fade_s * SR))
    if m > 1:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.linspace(0, 1, m))
        y[:m] *= ramp
        y[-m:] *= ramp[::-1]
    return y


def _gen_wind_snow(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    gust_l = np.clip(0.50 + 0.32 * np.sin(2 * np.pi * 0.13 * t + 0.4) + 0.16 * np.sin(2 * np.pi * 0.31 * t), 0.05, 1.0)
    gust_r = np.clip(0.50 + 0.32 * np.sin(2 * np.pi * 0.13 * t + 1.1) + 0.16 * np.sin(2 * np.pi * 0.29 * t + 0.7), 0.05, 1.0)
    low_l = _spectral_noise(n, slope=1.8, lo_hz=45, hi_hz=650, rng=rng) * gust_l
    low_r = _spectral_noise(n, slope=1.8, lo_hz=45, hi_hz=650, rng=rng) * gust_r
    air_l = _spectral_noise(n, slope=0.9, lo_hz=900, hi_hz=5500, rng=rng) * (0.28 * gust_l ** 1.6)
    air_r = _spectral_noise(n, slope=0.9, lo_hz=900, hi_hz=5500, rng=rng) * (0.28 * gust_r ** 1.6)
    return _smooth_edges(low_l + air_l), _smooth_edges(low_r + air_r)


def _gen_city_night(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    bed_l = _spectral_noise(n, slope=1.9, lo_hz=35, hi_hz=900, rng=rng) * 0.75
    bed_r = _spectral_noise(n, slope=1.9, lo_hz=35, hi_hz=900, rng=rng) * 0.75
    car_l, car_r = np.zeros(n), np.zeros(n)
    for c_t in np.linspace(dur * 0.18, dur * 0.85, max(2, int(dur // 6))):
        env = np.exp(-0.5 * ((t - c_t) / 1.35) ** 2)
        pan = np.clip((t - c_t) / 2.2, -1.0, 1.0)
        sig = _spectral_noise(n, slope=1.3, lo_hz=120, hi_hz=2200, rng=rng) * env * 0.45
        car_l += sig * (0.6 - 0.4 * pan)
        car_r += sig * (0.6 + 0.4 * pan)
    return _smooth_edges(bed_l + car_l), _smooth_edges(bed_r + car_r)


def _gen_ocean_mist(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    wave_l = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.15 * t)) ** 1.8
    wave_r = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.15 * t + 0.35)) ** 1.8
    body_l = _spectral_noise(n, slope=1.4, lo_hz=60, hi_hz=2400, rng=rng) * wave_l
    body_r = _spectral_noise(n, slope=1.4, lo_hz=60, hi_hz=2400, rng=rng) * wave_r
    mist_l = _spectral_noise(n, slope=0.6, lo_hz=1800, hi_hz=8500, rng=rng) * (0.22 * wave_l)
    mist_r = _spectral_noise(n, slope=0.6, lo_hz=1800, hi_hz=8500, rng=rng) * (0.22 * wave_r)
    return _smooth_edges(body_l + mist_l), _smooth_edges(body_r + mist_r)


def _gen_forest_breeze(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    sway_l = 0.5 + 0.35 * np.sin(2 * np.pi * 0.18 * t + 0.2) + 0.15 * np.sin(2 * np.pi * 0.43 * t)
    sway_r = 0.5 + 0.35 * np.sin(2 * np.pi * 0.17 * t + 1.4) + 0.15 * np.sin(2 * np.pi * 0.41 * t)
    l_ = _spectral_noise(n, slope=1.1, lo_hz=280, hi_hz=4800, rng=rng) * sway_l
    r_ = _spectral_noise(n, slope=1.1, lo_hz=280, hi_hz=4800, rng=rng) * sway_r
    return _smooth_edges(l_), _smooth_edges(r_)


def _gen_room_tone(dur, rng):
    n = int(dur * SR)
    l_ = _spectral_noise(n, slope=1.6, lo_hz=50, hi_hz=1400, rng=rng)
    r_ = _spectral_noise(n, slope=1.6, lo_hz=50, hi_hz=1400, rng=rng)
    return _smooth_edges(l_), _smooth_edges(r_)


def _gen_film_crackle(dur, rng):
    n = int(dur * SR)
    base_l = _spectral_noise(n, slope=1.5, lo_hz=90, hi_hz=3200, rng=rng) * 0.25
    base_r = _spectral_noise(n, slope=1.5, lo_hz=90, hi_hz=3200, rng=rng) * 0.25
    pops = rng.random(n) < (14.0 / SR)
    imp = np.where(pops, rng.uniform(0.3, 1.0, n) * rng.choice([-1.0, 1.0], n), 0.0)
    k = np.exp(-np.linspace(0, 5, int(0.002 * SR)))
    crackle = np.convolve(imp, k, mode="same") * 0.55
    return _smooth_edges(base_l + crackle), _smooth_edges(base_r + crackle * 0.9)


def _gen_whoosh_soft(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, 1, n, endpoint=False)
    env = np.sin(np.pi * t) ** 2.2
    core = _spectral_noise(n, slope=1.2, lo_hz=90, hi_hz=3600, rng=rng) * env
    air = _spectral_noise(n, slope=0.7, lo_hz=800, hi_hz=7000, rng=rng) * (env ** 1.6) * 0.45
    sig = core + air
    pan = np.linspace(-0.75, 0.75, n)
    return sig * (0.65 - 0.35 * pan), sig * (0.65 + 0.35 * pan)


def _gen_riser_cinematic(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    p = t / max(dur, 1e-6)
    env = (p ** 2.4) * np.clip((1.0 - p) * 25.0, 0.0, 1.0)
    freq = 55.0 * (2.0 ** (2.2 * p))
    phase = 2 * np.pi * np.cumsum(freq) / SR
    tone = (0.65 * np.sin(phase) + 0.25 * np.sin(2 * phase)) * env
    air_l = _spectral_noise(n, slope=0.9, lo_hz=250, hi_hz=6500, rng=rng) * env * 0.55
    air_r = _spectral_noise(n, slope=0.9, lo_hz=250, hi_hz=6500, rng=rng) * env * 0.55
    return tone + air_l, tone + air_r


def _gen_sub_drop(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    freq = 32.0 + 58.0 * np.exp(-t * 2.8)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    env = np.clip(t / 0.015, 0.0, 1.0) * np.exp(-t * 1.6)
    sub = np.sin(phase) * env
    hit = _spectral_noise(n, slope=1.8, lo_hz=40, hi_hz=450, rng=rng) * np.exp(-t * 14.0) * 0.35
    return sub + hit, sub + hit


def _gen_clock_tick(dur, rng):
    n = int(dur * SR)
    t = np.linspace(0, dur, n, endpoint=False)
    env = np.exp(-t * 48.0)
    click = (
        0.55 * np.sin(2 * np.pi * 1650 * t)
        + 0.35 * np.sin(2 * np.pi * 3400 * t)
        + 0.45 * _spectral_noise(n, slope=0.4, lo_hz=900, hi_hz=8000, rng=rng)
    ) * env
    return click, click * 0.96


SFX_PRESETS = {
    "wind_snow": ("ambience", 20.0, "高山雪地風聲與冷空氣層", _gen_wind_snow),
    "city_night": ("ambience", 20.0, "夜晚城市遠景低頻與緩慢車流", _gen_city_night),
    "ocean_mist": ("ambience", 20.0, "海浪／水霧／瀑布節奏環境音", _gen_ocean_mist),
    "forest_breeze": ("ambience", 20.0, "樹冠微風與葉片沙沙聲", _gen_forest_breeze),
    "room_tone": ("ambience", 20.0, "室內電影級溫暖底噪（黏合靜音段）", _gen_room_tone),
    "film_crackle": ("ambience", 20.0, "復古底片／微黑膠暖噪", _gen_film_crackle),
    "whoosh_soft": ("transitions", 1.6, "柔和電影感左右聲像過場風聲", _gen_whoosh_soft),
    "riser_cinematic": ("transitions", 3.0, "情緒推升 Riser（進章節／高潮前）", _gen_riser_cinematic),
    "sub_drop": ("transitions", 2.2, "低頻重音落點 Sub Drop（90Hz→32Hz）", _gen_sub_drop),
    "clock_tick": ("transitions", 0.6, "清脆翻頁時鐘／機械快門滴答聲", _gen_clock_tick),
}


def generate_sfx(name, out_path=None, dur=None, seed=42):
    if name not in SFX_PRESETS:
        raise ValueError(f"未知音效預設：{name}。可用：{', '.join(SFX_PRESETS)}")
    cat, default_dur, _, fn = SFX_PRESETS[name]
    actual_dur = float(dur if dur is not None else default_dur)
    dest = Path(out_path) if out_path else (ROOT / "library" / "sfx" / cat / f"{name}.wav")
    rng = np.random.default_rng(seed)
    left, right = fn(actual_dur, rng)
    return _write_stereo_wav(dest, left, right, peak_db=-2.0)


def generate_ai_sfx(prompt, out_path, dur=10.0, negative_prompt="low quality, harsh noise, distortion, speech, music", steps=100, seed=42, model_id="cvssp/audioldm2"):
    """使用本機 CUDA AudioLDM2 依文字提示生成寫實 Foley / 環境音效（48kHz 立體聲 WAV，Peak -2 dBFS）。"""
    import torch
    from diffusers import AudioLDM2Pipeline
    from scipy.signal import resample_poly

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    pipe = AudioLDM2Pipeline.from_pretrained(model_id, torch_dtype=dtype).to(device)
    gen = torch.Generator(device=device).manual_seed(seed)
    audio = pipe(
        prompt,
        negative_prompt=negative_prompt,
        num_inference_steps=steps,
        audio_length_in_s=float(dur),
        generator=gen,
    ).audios[0]
    # AudioLDM2 輸出 16kHz 單聲道：升到 48kHz，右聲道延遲 12ms 做出立體聲寬度
    y48 = resample_poly(audio.astype(np.float64), 3, 1)
    y48 = _smooth_edges(y48, fade_s=min(0.25, dur * 0.1))
    shift = int(0.012 * SR)
    right = np.roll(y48, shift)
    right[:shift] = y48[:shift]
    return _write_stereo_wav(out_path, y48, right, peak_db=-2.0)


def cmd_sfx(a):
    if a.action == "list":
        for k, (cat, d, desc, _) in SFX_PRESETS.items():
            print(f"{k:18s} | {cat:11s} | {d:4.1f}s | {desc}")
        return
    if a.action == "init":
        for i, name in enumerate(SFX_PRESETS):
            p = generate_sfx(name, seed=100 + i)
            print(f"生成：{p.relative_to(ROOT).as_posix()}")
        cmd_catalog(a)
        return
    if a.action == "gen":
        assert a.name, "請指定音效預設名稱（可用 studio.py sfx list 查看）"
        p = generate_sfx(a.name, out_path=a.out, dur=a.dur)
        print(f"已生成：{p}")
        return
    if a.action == "ai":
        assert a.name, "請提供英文音效描述 prompt（例：studio.py sfx ai \"peaceful kyoto temple birds chirping\" --out out.wav）"
        out = Path(a.out) if a.out else (ROOT / "library" / "sfx" / "ai_foley" / "custom_ai_sfx.wav")
        p = generate_ai_sfx(a.name, out, dur=a.dur or 10.0)
        print(f"AI 寫實音效已生成：{p}")
