#!/usr/bin/env python3
"""
ABR_FS01 Non-Looped 8-Hour Office Focus Foley Generator (ABR-AG-SOP-v2.1)
- Zero speech, zero music, zero loops, zero sharp transients
- Limestone courtyard rain + cypress leaf breeze + quiet study room floor
- Steady -22.0 LUFS speech-masking floor across all 480 minutes
- Subtle 90-minute (5400s) ultradian breeze cue (minutes 85-90 of each block)
- Uses RF64 WAV header (EBU Tech 3306) to support 5.15 GiB (> 4 GiB RIFF limit)
"""

import os
import shutil
import struct
import numpy as np
from scipy.signal import butter, lfilter, lfilter_zi

SAMPLE_RATE = 48000
CHANNELS = 2
TOTAL_SECONDS = 28800  # 8 hours
CHUNK_SECONDS = 30     # 30s chunks keep RAM usage < 50 MB
OUTPUT_WAV = "build/ABR_FS01_8hr_courtyard_foley_raw.wav"
SEED = 20261130


def write_rf64_header(f, total_frames: int, sample_rate: int, channels: int, bits_per_sample: int = 16) -> None:
    """Write an 80-byte RF64 WAV header supporting > 4 GiB PCM streams (8h @ 48kHz stereo = 5.15 GiB)."""
    bytes_per_sample = bits_per_sample // 8
    block_align = channels * bytes_per_sample
    byte_rate = sample_rate * block_align
    data_size = total_frames * block_align
    riff_size = 72 + data_size

    f.seek(0)
    f.write(b"RF64")
    f.write(struct.pack("<I", 0xFFFFFFFF))
    f.write(b"WAVE")

    f.write(b"ds64")
    f.write(struct.pack("<I", 28))
    f.write(struct.pack("<QQQI", riff_size, data_size, total_frames, 0))

    f.write(b"fmt ")
    f.write(struct.pack("<I", 16))
    f.write(struct.pack("<HHIIHH", 1, channels, sample_rate, byte_rate, block_align, bits_per_sample))

    f.write(b"data")
    f.write(struct.pack("<I", 0xFFFFFFFF))


def check_disk_space(path: str, min_gb: float = 15.0) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _, _, free = shutil.disk_usage(os.path.dirname(os.path.abspath(path)))
    free_gb = free / (1024 ** 3)
    if free_gb < min_gb:
        raise RuntimeError(f"Insufficient disk space: {free_gb:.2f} GB free, need >= {min_gb:.1f} GB.")


def design_filters(fs: int):
    # 1. Courtyard stone rain (180 Hz - 3.4 kHz pink-slope masking for speech frequencies)
    b_rain_lp1, a_rain_lp1 = butter(2, 1750.0 / (0.5 * fs), btype="low")
    b_rain_lp2, a_rain_lp2 = butter(2, 3400.0 / (0.5 * fs), btype="low")
    b_rain_hp, a_rain_hp = butter(2, 110.0 / (0.5 * fs), btype="high")
    # 2. Cypress leaf breeze (band-limited 140 Hz - 620 Hz)
    b_wind, a_wind = butter(2, [140.0 / (0.5 * fs), 620.0 / (0.5 * fs)], btype="band")
    # 3. Study room acoustic floor (50 Hz - 160 Hz)
    b_room, a_room = butter(2, [50.0 / (0.5 * fs), 160.0 / (0.5 * fs)], btype="band")
    return {
        "rain_lp1": (b_rain_lp1, a_rain_lp1),
        "rain_lp2": (b_rain_lp2, a_rain_lp2),
        "rain_hp": (b_rain_hp, a_rain_hp),
        "wind": (b_wind, a_wind),
        "room": (b_room, a_room),
    }


def init_states(filters: dict):
    return {
        ch: {name: lfilter_zi(b, a) * 0.0 for name, (b, a) in filters.items()}
        for ch in range(CHANNELS)
    }


def compute_office_envelope(t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    - Smooth 15s fade-in at start and 30s cosine fade-out at 08:00:00
    - Every 90-minute (5400s) ultradian block: minutes 85-90 (5100s-5400s) gently soften rain
      by ~2.2 dB and warm the cypress breeze as an unobtrusive break cue.
    """
    master_env = np.ones_like(t, dtype=np.float64)

    # Fade in (0 - 15s)
    m_in = t < 15.0
    master_env[m_in] = 0.5 * (1.0 - np.cos(np.pi * (t[m_in] / 15.0)))

    # Fade out (28770 - 28800s)
    m_out = t >= 28770.0
    fade_out_prog = np.clip((t[m_out] - 28770.0) / 30.0, 0.0, 1.0)
    master_env[m_out] = 0.5 * (1.0 + np.cos(np.pi * fade_out_prog))

    # 90-minute ultradian breather window (5100s to 5400s within each 5400s cycle, except final block end)
    cycle_t = np.mod(t, 5400.0)
    in_breather = (cycle_t >= 5100.0) & (t < 28500.0)
    breather_shape = np.zeros_like(t, dtype=np.float64)
    breather_shape[in_breather] = np.sin(np.pi * ((cycle_t[in_breather] - 5100.0) / 300.0)) ** 2

    rain_mod = master_env * (1.0 - 0.22 * breather_shape)
    wind_mod = master_env * (1.0 + 0.25 * breather_shape)
    return rain_mod, wind_mod


def generate_foley():
    check_disk_space(OUTPUT_WAV, min_gb=15.0)
    rng = np.random.default_rng(SEED)
    filters = design_filters(SAMPLE_RATE)
    states = init_states(filters)

    chunk_samples = SAMPLE_RATE * CHUNK_SECONDS
    total_chunks = TOTAL_SECONDS // CHUNK_SECONDS
    total_frames = TOTAL_SECONDS * SAMPLE_RATE
    cal_scale = None

    with open(OUTPUT_WAV, "wb") as wf:
        write_rf64_header(wf, total_frames=total_frames, sample_rate=SAMPLE_RATE, channels=CHANNELS)

        for idx in range(total_chunks):
            t0 = idx * CHUNK_SECONDS
            t = t0 + (np.arange(chunk_samples, dtype=np.float64) / SAMPLE_RATE)
            rain_mod, wind_mod = compute_office_envelope(t)

            # Non-periodic cypress breeze modulation (incommensurate frequencies)
            breeze_L = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.0231 * t + 0.3) * np.cos(2.0 * np.pi * 0.0083 * t)
            breeze_R = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.0227 * t + 1.7) * np.cos(2.0 * np.pi * 0.0079 * t)
            breeze_lr = [breeze_L, breeze_R]

            shared_white = rng.standard_normal(chunk_samples)
            stereo_out = np.empty((chunk_samples, CHANNELS), dtype=np.float64)

            for ch in range(CHANNELS):
                indep_white = rng.standard_normal(chunk_samples)
                rain_src = np.tanh((0.30 * shared_white + 0.70 * indep_white) * 0.85)

                r1, states[ch]["rain_lp1"] = lfilter(*filters["rain_lp1"], rain_src, zi=states[ch]["rain_lp1"])
                r2, states[ch]["rain_lp2"] = lfilter(*filters["rain_lp2"], r1, zi=states[ch]["rain_lp2"])
                rain_bed, states[ch]["rain_hp"] = lfilter(*filters["rain_hp"], r2, zi=states[ch]["rain_hp"])

                wind_src = rng.standard_normal(chunk_samples)
                wind_raw, states[ch]["wind"] = lfilter(*filters["wind"], wind_src, zi=states[ch]["wind"])
                wind_bed = wind_raw * breeze_lr[ch] * 1.4

                room_src = rng.standard_normal(chunk_samples)
                room_bed, states[ch]["room"] = lfilter(*filters["room"], room_src, zi=states[ch]["room"])

                stereo_out[:, ch] = (0.72 * rain_bed * rain_mod) + (0.18 * wind_bed * wind_mod) + (0.10 * room_bed * rain_mod)

            # Calibrate steady masking level to -22.0 LUFS using full-amplitude chunk 1 (t = 30..60s)
            if idx == 1:
                rms = np.sqrt(np.mean(stereo_out ** 2))
                target_rms = 10.0 ** (-22.0 / 20.0)
                cal_scale = target_rms / max(rms, 1e-12)
            elif cal_scale is None:
                rms = np.sqrt(np.mean((stereo_out / np.maximum(rain_mod[:, None], 1e-3)) ** 2))
                target_rms = 10.0 ** (-22.0 / 20.0)
                cal_scale = target_rms / max(rms, 1e-12)

            stereo_out *= cal_scale

            # Soft-knee limiter ceiling at 0.72 (-2.85 dBFS)
            ceiling = 0.72
            stereo_out = ceiling * np.tanh(stereo_out / ceiling)

            pcm16 = np.clip(np.round(stereo_out * 32767.0), -32768, 32767).astype("<i2")
            wf.write(pcm16.tobytes())

            if (idx + 1) % 60 == 0:
                mins = (idx + 1) * CHUNK_SECONDS // 60
                print(f"[ABR_FS01] Synthesized {mins}/480 minutes...", flush=True)

    print(f"[ABR_FS01] Completed 8-hour office masking foley WAV: {OUTPUT_WAV}")


if __name__ == "__main__":
    generate_foley()
