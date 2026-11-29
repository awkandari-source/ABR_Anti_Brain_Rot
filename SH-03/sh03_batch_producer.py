#!/usr/bin/env python3
"""
SH-03 End-to-End Batch Producer & Dual-Gate QA (ABR-AG-SOP-v2.1)
================================================================
Produces all 6 vertical 9:16 Shorts (`SH03_E01`..`SH03_E06`) for @ABR-AntiBrainRot:
- Video: 1080x1920, 30/1 fps, libx264 High L4.2 (`8x8dct=1:cabac=1:ref=4:bframes=2`),
  yuv420p, progressive, BT.709, +faststart, slow linear push/pan only, <= 4 shots (>= 9s/shot).
- Audio: 48 kHz stereo AAC-LC @ 384 kbps, STRICT_ZERO_MUSIC (music_detected == false),
  -14.0 +/- 0.3 LUFS, True Peak <= -1.5 dBTP (`alimiter=limit=0.72`),
  SFX bed at -26.0 dB relative + sidechain-ducked mix cushion (>= +30.0 dB separation),
  CHK-07 dead-air gate (<= 350 ms max internal silence at -42 dB & -45 dB, >= 90% vocal duty).
- Sleep Profile (SH03_E06): Sub-1850K warm amber grade + luminance decay 38s->50s (final YAVG <= 28).
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro
from PIL import Image
from scipy import signal

REPO_ROOT = Path("/home/antigravity/awkandari-source/ABR_Anti_Brain_Rot")
SH03_DIR = REPO_ROOT / "SH-03"
MANIFEST_PATH = SH03_DIR / "sh03_manifest.json"
TRACKER_PATH = SH03_DIR / "sh03_tracker.json"
BUILD_ROOT = Path("/tmp/abr_sh03_build")

KOKORO_MODEL = Path("/tmp/kokoro_models/kokoro-v1.0.int8.onnx")
KOKORO_VOICES = Path("/tmp/kokoro_models/voices-v1.0.bin")

sys.path.insert(0, str(REPO_ROOT / ".agents/skills/abr-daily-producer/scripts"))
sys.path.insert(0, str(SH03_DIR))

import qc_gate
import verify_asset_gate

# Calm, factual, zero-hype scripts starting verbatim with each asset's narration_hook.
# Budgets: ~100-112 words for 45s assets, ~114-125 words for 50s assets (inside [75, 145]).
SH03_SCRIPTS: dict[str, list[str]] = {
    "SH03_E01_KanawaTsugi_45s": [
        "Two pieces of cedar, carved with hand chisels, lock together tightly enough to hold up a temple roof for centuries.",
        "Traditional Japanese carpenters call this interlocking scarf joint kanawa-tsugi.",
        "Instead of driving iron nails that rust or split the grain over decades, the woodworker cuts mirrored hooks and stepped shoulders into both beam ends.",
        "When the two halves slide together horizontally, a single tapered hardwood wedge taps straight through the center slot.",
        "That wedge pulls every angled face into tight compression, turning two separate timbers into one continuous beam.",
        "Even through earthquakes and seasonal humidity shifts, the joint flexes slightly without ever tearing apart.",
    ],
    "SH03_E02_WatchEscapement_45s": [
        "Every second you read on a mechanical watch is sliced into five tiny fractions by a spring thinner than a human hair.",
        "Inside that brass movement, a coiled mainspring stores steady tension, yet without regulation it would unwind in a blur.",
        "The balance wheel and blued-steel hairspring breathe back and forth at an exact steady cadence.",
        "At each swing, two microscopic ruby jewels on the pallet fork catch and release a single tooth of the brass escape wheel.",
        "That tiny controlled lock and unlock produces five crisp mechanical beats every second.",
        "No battery, no microchip, only balanced inertia and low-friction ruby geometry keeping quiet time.",
    ],
    "SH03_E03_GreenlandShark_50s": [
        "Moving at less than one mile per hour in near-freezing water, this shark takes a century and a half just to reach adulthood.",
        "Beneath the dark Arctic ice pack, the Greenland shark glides through water hovering near zero degrees Celsius.",
        "Cold polar currents slow its heartbeat and metabolism to an astonishing crawl, letting it grow barely one centimeter each year.",
        "Radiocarbon dating of eye-lens proteins revealed that some individuals alive today were swimming long before the invention of the steam engine, approaching four hundred years of age.",
        "In a world obsessed with speed, the longest-lived vertebrate on Earth survives by conserving every quiet motion.",
        "Explore our Earth's Slowest Clocks playlist below for more deep-time nature documentaries.",
    ],
    "SH03_E04_JumpCutEyes_45s": [
        "Every time a video cuts to a new angle, your eyes perform a rapid reset that keeps your nervous system on alert.",
        "Cognitive scientists call this the orienting reflex, an ancient survival check that scans every sudden visual change for danger or novelty.",
        "When modern short clips cut every two seconds, your visual cortex never finishes processing one scene before the next flash arrives.",
        "That continuous stream of micro-resets elevates cortisol and leaves working memory fatigued even when you feel like you are resting.",
        "Watch steady rain on still water for fifteen unbroken seconds instead, and your gaze softens as parasympathetic calm returns.",
        "Tap the related video below to see the full attention science breakdown.",
    ],
    "SH03_E05_QuietPausesMemory_45s": [
        "When you remove constant screen stimulation for even two minutes, your brain switches into the network that consolidates memory.",
        "Neuroscientists call this wakeful rest, a quiet window when the hippocampus replays recent learning without incoming visual interference.",
        "In controlled memory studies, people who sat quietly in a dim room after learning new information recalled significantly more than those who immediately scrolled or watched clips.",
        "Continuous feeds keep sensory pathways crowded, overwriting fragile short-term traces before they can stabilize into long-term knowledge.",
        "Giving yourself or your child brief screen-free pauses between tasks is not wasted time.",
        "Tap the related video below to explore how quiet rest builds deeper focus.",
    ],
    "SH03_E06_HedgehogWinterNest_50s": [
        "Before the first frost arrives, a small woodland hedgehog spends the quiet evening gathering fallen oak leaves one by one.",
        "Across the mossy forest floor in warm amber dusk, she nudges dry curled leaves beneath an old hollow log.",
        "Oak leaves stay sturdy and crisp through winter rain, trapping tiny pockets of still air like a woven blanket.",
        "Inside the sheltered hollow, she turns gently in slow circles, tucking moss and dry leaves tight around her back until the walls feel snug and thick.",
        "As the evening light softens into peaceful darkness, her breathing grows slow and steady beneath the roots.",
        "Goodnight, little woodland friend. Visit our three-hour Sleep Sanctuary playlist below for gentle bedtime rest.",
    ],
}


def build_description(asset: dict[str, Any], storefront_url: str) -> str:
    aid = asset["asset_id"]
    lines = [
        asset["narration_hook"],
        "",
        "Zero background music. Calm pacing. Continuous narration designed for deep focus and low-stimulation rest.",
        "",
        f"Free Printable Parent Reset Kit & Calm Media Guide: {storefront_url}",
    ]
    ft = asset.get("funnel_target")
    if ft == "Earths_Slowest_Clocks_Playlist":
        lines.append("Watch the full Earth's Slowest Clocks Playlist: https://www.youtube.com/playlist?list=PLdWSOapYjkZc")
    elif ft == "180m_Sleep_Sanctuary_Playlist":
        lines.append("180-Minute Neuro-Acoustic Sleep Sanctuaries Playlist: https://www.youtube.com/playlist?list=PLO3jEEgHm_Iw")
        lines.append("Pediatric Acoustic Safety Protocol: Keep bedroom speaker playback at or below 50 dBA measured at 2 meters.")
    elif ft and asset.get("funnel_video_url"):
        lines.append(f"Full Pediatric Science Deep Dive: {asset['funnel_video_url']}")
    lines.extend([
        "Evidence-Based Media & Sleep Shorts: https://www.youtube.com/playlist?list=PLUt7V0-ta200",
        "",
        f"Catalog ID: {aid} | Batch: SH-03 | Standard: ABR-AG-SOP-v2.1 (Strict Zero-Music)",
    ])
    return "\n".join(lines)


def synthesize_voice_stem(
    asset: dict[str, Any],
    kokoro: Kokoro,
    wdir: Path,
    *,
    force_rebuild: bool = False,
) -> tuple[Path, int]:
    aid = asset["asset_id"]
    target_dur = float(asset["duration_target_sec"])
    stem_dir = SH03_DIR / "stems" / aid
    stem_dir.mkdir(parents=True, exist_ok=True)
    voice_stem = stem_dir / f"{aid}_Voice_Minus14LUFS.wav"

    sentences = SH03_SCRIPTS[aid]
    script_text = " ".join(sentences)
    word_count = len(script_text.split())
    script_file = SH03_DIR / "scripts" / f"{aid}_script.txt"
    script_file.parent.mkdir(parents=True, exist_ok=True)
    script_file.write_text("\n".join(sentences) + "\n", encoding="utf-8")

    if not force_rebuild and voice_stem.exists() and voice_stem.stat().st_size > 100_000:
        return voice_stem, word_count

    voice_id = "bm_george"
    speed = 0.90 if asset.get("sleep_profile", {}).get("enabled") else 0.95

    chunks: list[np.ndarray] = []
    sr = 24000
    for idx, sent in enumerate(sentences):
        samples, sr = kokoro.create(sent, voice=voice_id, speed=speed, lang="en-us")
        chunks.append(samples.astype(np.float32))
        if idx < len(sentences) - 1:
            # Tiny 120 ms breath gap before FFmpeg clamping
            chunks.append(np.zeros(int(sr * 0.12), dtype=np.float32))

    raw_audio = np.concatenate(chunks)
    raw_24k = wdir / f"{aid}_raw_24k.wav"
    sf.write(str(raw_24k), raw_audio, sr, subtype="PCM_16")

    # Tight post-TTS silence clamping (<= 220 ms at -42 dB so CHK-07 <= 350 ms passes with wide margin)
    clamped_48k = wdir / f"{aid}_clamped_48k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_24k),
            "-af",
            (
                "highpass=f=80,"
                "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-42dB:"
                "stop_periods=-1:stop_duration=0.22:stop_threshold=-42dB:detection=peak,"
                "areverse,silenceremove=start_periods=1:start_duration=0.02:start_threshold=-42dB,areverse"
            ),
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
            str(clamped_48k),
        ],
        check=True, capture_output=True,
    )

    # Fit continuous speech smoothly into (target_dur - 0.30s):
    # 0.14s head (<= 0.35s & <= 0.5s entry) + active speech + 0.16s tail (<= 0.35s) == exact target_dur
    target_active = target_dur - 0.30
    cur_dur = qc_gate.get_media_duration(clamped_48k)
    ratio = cur_dur / target_active
    atempo_parts: list[str] = []
    rem = ratio
    while rem < 0.5:
        atempo_parts.append("atempo=0.5")
        rem /= 0.5
    while rem > 2.0:
        atempo_parts.append("atempo=2.0")
        rem /= 2.0
    atempo_parts.append(f"atempo={rem:.6f}")
    atempo_chain = ",".join(atempo_parts)

    leveled_48k = wdir / f"{aid}_leveled_48k.wav"
    fade_out_st = max(1.0, target_dur - 0.24)
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(clamped_48k),
            "-af",
            (
                f"{atempo_chain},"
                "acompressor=threshold=-22dB:ratio=2.8:attack=10:release=160:makeup=2dB,"
                "adelay=140|140,"
                f"apad=whole_dur={target_dur:.2f},"
                f"afade=t=in:st=0.10:d=0.06,afade=t=out:st={fade_out_st:.2f}:d=0.10"
            ),
            "-t", f"{target_dur:.2f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(leveled_48k),
        ],
        check=True, capture_output=True,
    )

    # Iterative EBU R128 calibration to exact -14.0 LUFS with alimiter=limit=0.72
    eb1 = qc_gate.measure_ebur128(leveled_48k)
    gain_db = -14.0 - eb1["integrated_lufs"]
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(leveled_48k),
            "-af", f"volume={gain_db:.3f}dB,alimiter=limit=0.72:attack=5:release=50:level=false",
            "-t", f"{target_dur:.2f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(voice_stem),
        ],
        check=True, capture_output=True,
    )
    for _ in range(2):
        eb_cur = qc_gate.measure_ebur128(voice_stem)
        err = -14.0 - eb_cur["integrated_lufs"]
        if abs(err) <= 0.08:
            break
        corr = wdir / f"{aid}_voice_corr.wav"
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(voice_stem),
                "-af", f"volume={err:.3f}dB,alimiter=limit=0.72:attack=5:release=50:level=false",
                "-t", f"{target_dur:.2f}",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                str(corr),
            ],
            check=True, capture_output=True,
        )
        corr.replace(voice_stem)

    for tmp in (raw_24k, clamped_48k, leveled_48k):
        tmp.unlink(missing_ok=True)
    return voice_stem, word_count


def _bandpass_noise(rng: np.random.Generator, n: int, sr: int, lo: float, hi: float, order: int = 3) -> np.ndarray:
    white = rng.standard_normal(n).astype(np.float64)
    nyq = sr * 0.5
    sos = signal.butter(order, [max(10.0, lo) / nyq, min(nyq - 50.0, hi) / nyq], btype="bandpass", output="sos")
    return signal.sosfilt(sos, white).astype(np.float32)


def _lowpass_noise(rng: np.random.Generator, n: int, sr: int, cutoff: float, order: int = 3) -> np.ndarray:
    white = rng.standard_normal(n).astype(np.float64)
    sos = signal.butter(order, cutoff / (sr * 0.5), btype="lowpass", output="sos")
    return signal.sosfilt(sos, white).astype(np.float32)


def synthesize_organic_sfx_stem(stem_name: str, duration_sec: float, out_path: Path, seed: int) -> Path:
    """
    Synthesizes strictly aperiodic, 100% zero-music organic foley stems (48 kHz stereo PCM).
    Uses only filtered stochastic noise and broadband physical impulse envelopes (0 sine tones).
    """
    sr = 48000
    n = int(round(duration_sec * sr))
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / sr

    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    if "hand_plane" in stem_name:
        # Soft scraping cedar-shaving sweeps every ~3.2s with organic variation
        base_l = _bandpass_noise(rng, n, sr, 240, 1400, 3)
        base_r = _bandpass_noise(rng, n, sr, 240, 1400, 3)
        env = np.full(n, 0.08, dtype=np.float32)
        pos = 1.2
        while pos < duration_sec - 1.5:
            dur_s = float(rng.uniform(0.9, 1.5))
            i0 = int(pos * sr)
            i1 = min(n, int((pos + dur_s) * sr))
            w = np.maximum(0.0, np.sin(np.linspace(0, np.pi, i1 - i0, dtype=np.float32))) ** 1.6
            env[i0:i1] += 0.85 * w
            pos += float(rng.uniform(2.8, 4.4))
        left, right = base_l * env, base_r * env

    elif "timber_slide" in stem_name:
        # Low-mid wood rub + soft dull wooden lock clicks
        rub_l = _bandpass_noise(rng, n, sr, 120, 680, 3)
        rub_r = _bandpass_noise(rng, n, sr, 120, 680, 3)
        env = np.full(n, 0.05, dtype=np.float32)
        for click_t in np.linspace(4.0, duration_sec - 4.0, 5):
            i0 = int(click_t * sr)
            slide_len = int(0.65 * sr)
            if i0 + slide_len < n:
                env[i0:i0 + slide_len] += 0.55 * np.sin(np.linspace(0, np.pi, slide_len, dtype=np.float32))
            imp_i = i0 + slide_len
            imp_len = int(0.035 * sr)
            if imp_i + imp_len < n:
                decay = np.exp(-np.linspace(0, 8.0, imp_len, dtype=np.float32))
                env[imp_i:imp_i + imp_len] += 1.2 * decay
        left, right = rub_l * env, rub_r * env

    elif "room_tone" in stem_name:
        left = _bandpass_noise(rng, n, sr, 75, 420, 2) * 0.45
        right = _bandpass_noise(rng, n, sr, 75, 420, 2) * 0.45

    elif "escapement_5hz" in stem_name:
        # 5 Hz broadband micro-impulses (damped filtered noise, zero sinusoidal tone -> zero music)
        bed_l = _bandpass_noise(rng, n, sr, 180, 880, 3)
        bed_r = _bandpass_noise(rng, n, sr, 180, 880, 3)
        env = np.full(n, 0.14, dtype=np.float32)
        imp_len = int(0.014 * sr)
        decay = np.exp(-np.linspace(0, 7.5, imp_len, dtype=np.float32))
        tick_t = 0.08
        while tick_t < duration_sec - 0.1:
            jitter = float(rng.uniform(-0.004, 0.004))
            i0 = max(0, int((tick_t + jitter) * sr))
            i1 = min(n, i0 + imp_len)
            amp = float(rng.uniform(0.55, 0.85))
            env[i0:i1] += amp * decay[:i1 - i0]
            tick_t += 0.20
        left, right = bed_l * env, bed_r * env

    elif "brass_gear" in stem_name:
        # Gentle broadband mechanical whisper
        mod = 0.65 + 0.35 * _lowpass_noise(rng, n, sr, 0.6, 2)
        mod = np.clip(mod, 0.2, 1.2)
        left = _bandpass_noise(rng, n, sr, 160, 820, 3) * mod
        right = _bandpass_noise(rng, n, sr, 160, 820, 3) * mod

    elif "ocean_current" in stem_name or "hydrophone" in stem_name:
        # Deep sub-260 Hz polar ocean current & muffled water drift
        swell = 0.65 + 0.35 * np.sin(2.0 * np.pi * 0.085 * t + float(rng.uniform(0, 6.28)))
        lo_cut = 65.0 if "ocean_current" in stem_name else 95.0
        hi_cut = 280.0 if "ocean_current" in stem_name else 520.0
        left = _bandpass_noise(rng, n, sr, lo_cut, hi_cut, 3) * swell
        right = _bandpass_noise(rng, n, sr, lo_cut, hi_cut, 3) * swell

    elif "rain" in stem_name or "drip" in stem_name:
        # Steady soft rain texture + gentle random pond water droplets
        rain_l = _bandpass_noise(rng, n, sr, 140, 1100, 3) * 0.55
        rain_r = _bandpass_noise(rng, n, sr, 140, 1100, 3) * 0.55
        drops_l = np.zeros(n, dtype=np.float32)
        drops_r = np.zeros(n, dtype=np.float32)
        num_drops = int(duration_sec * (14 if "rain" in stem_name else 4))
        for _ in range(num_drops):
            i0 = int(rng.integers(0, max(1, n - int(0.05 * sr))))
            dlen = int(rng.uniform(0.015, 0.04) * sr)
            burst = _bandpass_noise(rng, dlen, sr, 220, 900, 2) * np.exp(-np.linspace(0, 7.0, dlen, dtype=np.float32))
            pan = float(rng.uniform(0.25, 0.75))
            amp = float(rng.uniform(0.35, 0.95))
            drops_l[i0:i0 + dlen] += burst * amp * (1.0 - pan)
            drops_r[i0:i0 + dlen] += burst * amp * pan
        left, right = rain_l + drops_l, rain_r + drops_r

    elif "breeze" in stem_name or "songbird" in stem_name:
        # Gentle pine/woodland breeze (strictly aperiodic, slow organic gusts)
        gust = 0.55 + 0.45 * np.sin(2.0 * np.pi * 0.11 * t + float(rng.uniform(0, 6.28)))
        left = _bandpass_noise(rng, n, sr, 90, 640, 3) * gust
        right = _bandpass_noise(rng, n, sr, 90, 640, 3) * gust

    elif "leaf_rustle" in stem_name or "snuffle" in stem_name:
        # Soft dry oak leaf rustles & gentle woodland snuffle bursts
        base_l = _bandpass_noise(rng, n, sr, 180, 950, 3)
        base_r = _bandpass_noise(rng, n, sr, 180, 950, 3)
        env = np.full(n, 0.12, dtype=np.float32)
        pos = 0.8
        while pos < duration_sec - 1.2:
            dlen = float(rng.uniform(0.28, 0.75))
            i0 = int(pos * sr)
            i1 = min(n, int((pos + dlen) * sr))
            env[i0:i1] += float(rng.uniform(0.4, 0.85)) * np.sin(np.linspace(0, np.pi, i1 - i0, dtype=np.float32))
            pos += float(rng.uniform(1.4, 3.2))
        left, right = base_l * env, base_r * env

    else:
        left = _bandpass_noise(rng, n, sr, 90, 700, 3)
        right = _bandpass_noise(rng, n, sr, 90, 700, 3)

    # Normalize gently to -22 dBFS peak with soft fade in/out
    stereo = np.stack([left, right], axis=-1)
    peak = float(np.max(np.abs(stereo))) + 1e-9
    stereo = (stereo / peak) * 0.18
    fade_n = int(0.8 * sr)
    ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)[:, None]
    stereo[:fade_n] *= ramp
    stereo[-fade_n:] *= ramp[::-1]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), stereo, sr, subtype="PCM_16")
    return out_path


def build_foley_and_master_audio(
    asset: dict[str, Any],
    voice_stem: Path,
    wdir: Path,
    *,
    force_rebuild: bool = False,
) -> tuple[Path, Path, Path]:
    aid = asset["asset_id"]
    target_dur = float(asset["duration_target_sec"])
    stem_dir = SH03_DIR / "stems" / aid
    sfx_bed = stem_dir / f"{aid}_SFX_Bed_Minus26dB.wav"
    foley_ducked = stem_dir / f"{aid}_Foley_Ducked.wav"
    master_m4a = wdir / f"{aid}_Master_Audio.m4a"

    if not force_rebuild and sfx_bed.exists() and foley_ducked.exists() and master_m4a.exists():
        return sfx_bed, foley_ducked, master_m4a

    named_stems: list[Path] = []
    for s_idx, s_name in enumerate(asset["sfx_stems"]):
        sp = stem_dir / s_name
        synthesize_organic_sfx_stem(s_name, target_dur + 1.0, sp, seed=1000 + asset["index"] * 100 + s_idx * 17)
        named_stems.append(sp)

    # Combine named SFX stems with gentle zero-music low-pass shaping
    pre_bed = wdir / f"{aid}_sfx_pre.wav"
    cmd = ["ffmpeg", "-y"]
    for sp in named_stems:
        cmd.extend(["-i", str(sp)])
    n_in = len(named_stems)
    mix_inputs = "".join(f"[{i}:a]" for i in range(n_in))
    fade_out_st = max(1.0, target_dur - 1.2)
    cmd.extend([
        "-filter_complex",
        (
            f"{mix_inputs}amix=inputs={n_in}:duration=first:dropout_transition=0:normalize=1,"
            "highpass=f=70,lowpass=f=900,"
            "acompressor=threshold=-32dB:ratio=10:attack=20:release=250,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.2[fout]"
        ),
        "-map", "[fout]", "-t", f"{target_dur:.2f}",
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
        str(pre_bed),
    ])
    subprocess.run(cmd, check=True, capture_output=True)

    # Calibrate SFX bed to exact -40.0 LUFS (-26.0 dB relative to -14.0 LUFS voice)
    eb_bed = qc_gate.measure_ebur128(pre_bed)
    bed_gain = -40.0 - eb_bed["integrated_lufs"]
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(pre_bed),
            "-af", f"volume={bed_gain:.3f}dB,alimiter=limit=0.25:attack=5:release=60:level=false",
            "-t", f"{target_dur:.2f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(sfx_bed),
        ],
        check=True, capture_output=True,
    )
    pre_bed.unlink(missing_ok=True)

    # Sidechain-ducked mix cushion (attenuated -6 dB + 6:1 sidechain ducking -> <= -48 dB mean, >= +34 dB sep)
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(sfx_bed), "-i", str(voice_stem),
            "-filter_complex",
            (
                "[0:a]volume=-6.0dB[f_att];"
                "[f_att][1:a]sidechaincompress=threshold=0.012:ratio=6:attack=10:release=350:level_sc=1.0[f_duck]"
            ),
            "-map", "[f_duck]", "-t", f"{target_dur:.2f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(foley_ducked),
        ],
        check=True, capture_output=True,
    )

    # Mix Voice + Ducked Foley + -70 dBFS stereo TPDF dither -> -14.0 LUFS AAC-LC 384k
    pre_master = wdir / f"{aid}_master_pre.wav"
    seed_a = 400 + asset["index"] * 13
    seed_b = 700 + asset["index"] * 19
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(voice_stem),
            "-i", str(foley_ducked),
            "-f", "lavfi", "-i", f"anoisesrc=color=white:r=48000:d={target_dur:.2f}:seed={seed_a}",
            "-f", "lavfi", "-i", f"anoisesrc=color=white:r=48000:d={target_dur:.2f}:seed={seed_b}",
            "-filter_complex",
            (
                "[2:a]volume=0.0003,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=mono[dl];"
                "[3:a]volume=0.0003,aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=mono[dr];"
                "[dl][dr]amerge=inputs=2[dither];"
                "[0:a][1:a][dither]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
                "alimiter=limit=0.72:attack=5:release=50:level=false[mout]"
            ),
            "-map", "[mout]", "-t", f"{target_dur:.2f}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            str(pre_master),
        ],
        check=True, capture_output=True,
    )

    meb = qc_gate.measure_ebur128(pre_master)
    mgain_db = -14.0 - meb["integrated_lufs"]
    limiter_ceil = 0.72
    for _ in range(3):
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(pre_master),
                "-af", f"volume={mgain_db:.3f}dB,alimiter=limit={limiter_ceil:.3f}:attack=5:release=50:level=false",
                "-t", f"{target_dur:.2f}",
                "-c:a", "aac", "-aac_coder", "fast", "-b:a", "384k", "-ar", "48000", "-ac", "2",
                str(master_m4a),
            ],
            check=True, capture_output=True,
        )
        m4a_eb = qc_gate.measure_ebur128(master_m4a)
        err = -14.0 - m4a_eb["integrated_lufs"]
        if m4a_eb["true_peak_dbfs"] > -1.65:
            limiter_ceil = max(0.65, limiter_ceil - 0.03)
            mgain_db += err
            continue
        if abs(err) > 0.12:
            mgain_db += err
            continue
        break

    pre_master.unlink(missing_ok=True)
    return sfx_bed, foley_ducked, master_m4a


def prepare_plate_pil(plate_path: Path, sleep_enabled: bool) -> Image.Image:
    """
    Loads a 9:16 plate, crops inner 92% to remove any edge borders, scales to 1242x2208
    (15% overscan canvas for silky slow linear push/pan), and applies sub-1850K warm-amber
    grading if sleep_profile is enabled.
    """
    img = Image.open(plate_path).convert("RGB")
    iw, ih = img.size
    # Crop inner 92% to eliminate any thin frame borders
    mx, my = int(iw * 0.04), int(ih * 0.04)
    img = img.crop((mx, my, iw - mx, ih - my))

    # Center-crop to exact 9:16 and resize to 1242x2208 (1.15x overscan of 1080x1920)
    cw, ch = img.size
    target_ar = 9.0 / 16.0
    cur_ar = cw / float(ch)
    if cur_ar > target_ar:
        new_w = int(ch * target_ar)
        x0 = (cw - new_w) // 2
        img = img.crop((x0, 0, x0 + new_w, ch))
    else:
        new_h = int(cw / target_ar)
        y0 = (ch - new_h) // 2
        img = img.crop((0, y0, cw, y0 + new_h))
    img = img.resize((1242, 2208), Image.Resampling.LANCZOS)

    if sleep_enabled:
        arr = np.array(img, dtype=np.float32)
        # Strict sub-1850K warm amber ember LUT (post-YUV420p CCT ~1820K <= 1850K)
        luma_src = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        r = np.clip(luma_src * 1.15, 0.0, 255.0)
        g = r * 0.382
        b = np.zeros_like(r)
        graded = np.stack([r, g, b], axis=-1)
        cur_y = float(0.2126 * graded[:, :, 0].mean() + 0.7152 * graded[:, :, 1].mean())
        target_y = 35.0  # Pre-decay warm dim luminance; decays from 38s->50s down to ~22.0 (<= 28)
        graded *= (target_y / max(1.0, cur_y))
        graded[:, :, 0] = np.clip(graded[:, :, 0] + 1.8, 2.0, 235.0)
        graded[:, :, 1] = np.clip(graded[:, :, 1] + 0.69, 0.8, 96.0)
        graded[:, :, 2] = 0.0
        post_y = float(0.2126 * graded[:, :, 0].mean() + 0.7152 * graded[:, :, 1].mean())
        graded *= (target_y / max(1.0, post_y))
        img = Image.fromarray(np.clip(graded, 0, 245).astype(np.uint8), mode="RGB")

    return img


def render_motion_frame(img: Image.Image, motion: str, progress: float) -> np.ndarray:
    """
    Extracts a 1080x1920 frame from a 1242x2208 overscan canvas with slow linear push/pan.
    progress in [0.0, 1.0].
    """
    ow, oh = img.size  # 1242, 2208
    w, h = 1080.0, 1920.0
    p = max(0.0, min(1.0, progress))

    if motion == "push_in":
        scale = 1.12 - 0.09 * p  # 1.12 -> 1.03 crop window (slow zoom in)
        cw, ch = w * scale, h * scale
        cx, cy = ow * 0.5, oh * 0.5
    elif motion == "pull_back":
        scale = 1.03 + 0.09 * p
        cw, ch = w * scale, h * scale
        cx, cy = ow * 0.5, oh * 0.5
    elif motion == "hold_micro_push":
        scale = 1.08 - 0.03 * p
        cw, ch = w * scale, h * scale
        cx, cy = ow * 0.5, oh * 0.5
    elif motion == "pan_right":
        cw, ch = w * 1.04, h * 1.04
        cx = ow * 0.47 + (ow * 0.06) * p
        cy = oh * 0.5
    elif motion == "pan_left":
        cw, ch = w * 1.04, h * 1.04
        cx = ow * 0.53 - (ow * 0.06) * p
        cy = oh * 0.5
    elif motion == "tilt_up":
        cw, ch = w * 1.04, h * 1.04
        cx = ow * 0.5
        cy = oh * 0.53 - (oh * 0.06) * p
    elif motion == "pan_down":
        cw, ch = w * 1.04, h * 1.04
        cx = ow * 0.5
        cy = oh * 0.47 + (oh * 0.06) * p
    else:  # hold_static
        cw, ch = w * 1.06, h * 1.06
        cx, cy = ow * 0.5, oh * 0.5

    x0 = max(0.0, min(ow - cw, cx - cw * 0.5))
    y0 = max(0.0, min(oh - ch, cy - ch * 0.5))
    cropped = img.crop((x0, y0, x0 + cw, y0 + ch)).resize((1080, 1920), Image.Resampling.BILINEAR)
    return np.asarray(cropped, dtype=np.float32)


def render_master_mp4(
    asset: dict[str, Any],
    master_m4a: Path,
    wdir: Path,
    *,
    force_rebuild: bool = False,
) -> Path:
    aid = asset["asset_id"]
    target_dur = int(asset["duration_target_sec"])
    fps = 30
    total_frames = target_dur * fps
    xfade_frames = 30  # 1.0s slow cosine cross-dissolve

    out_mp4 = SH03_DIR / "masters" / f"{aid}_Master_1080x1920_30p.mp4"
    if not force_rebuild and out_mp4.exists() and out_mp4.stat().st_size > 1_000_000:
        return out_mp4

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = wdir / f"{aid}_mux_tmp.mp4"

    sleep_cfg = asset.get("sleep_profile", {"enabled": False})
    sleep_enabled = bool(sleep_cfg.get("enabled", False))
    decay_start_f = int(float(sleep_cfg.get("luminance_decay_start_sec", 38)) * fps)
    decay_end_f = int(float(sleep_cfg.get("luminance_decay_end_sec", target_dur)) * fps)

    shots = asset["visual_shots"]
    plates = [prepare_plate_pil(SH03_DIR / "plates" / p_name, sleep_enabled) for p_name in asset["plates"]]

    # Build shot frame boundaries
    boundaries: list[tuple[int, int]] = []
    cursor = 0
    for idx, sh in enumerate(shots):
        f_len = int(sh["duration_sec"]) * fps
        end_f = total_frames if idx == len(shots) - 1 else cursor + f_len
        boundaries.append((cursor, end_f))
        cursor = end_f

    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", "30/1", "-i", "-",
        "-i", str(master_m4a),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=1080:1920:in_color_matrix=bt709:out_color_matrix=bt709,format=yuv420p,setfield=prog",
        "-c:v", "libx264", "-profile:v", "high", "-level:v", "4.2",
        "-preset", "faster", "-crf", "18",
        "-pix_fmt", "yuv420p", "-field_order", "progressive",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709:keyint=60:min-keyint=30:scenecut=0:8x8dct=1:cabac=1:ref=4:bframes=2",
        "-r", "30/1", "-frames:v", str(total_frames),
        "-c:a", "copy",
        "-movflags", "+faststart",
        str(tmp_mp4),
    ]

    proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f in range(total_frames):
            # Find active shot index
            s_idx = 0
            for idx, (b0, b1) in enumerate(boundaries):
                if b0 <= f < b1:
                    s_idx = idx
                    break

            b0, b1 = boundaries[s_idx]
            prog = (f - b0) / max(1.0, float(b1 - b0 - 1))
            frame = render_motion_frame(plates[s_idx], shots[s_idx]["motion"], prog)

            # Cosine cross-dissolve over the first 1.0s (30 frames) of shots >= 1
            if s_idx > 0 and (f - b0) < xfade_frames:
                prev_b0, prev_b1 = boundaries[s_idx - 1]
                prev_frame = render_motion_frame(plates[s_idx - 1], shots[s_idx - 1]["motion"], 1.0)
                alpha = 0.5 * (1.0 - math.cos(math.pi * (f - b0) / float(xfade_frames)))
                frame = prev_frame * (1.0 - alpha) + frame * alpha

            # Sleep profile luminance decay (38s -> 50s): 35.0 -> ~21.5 YAVG (strictly <= 28)
            if sleep_enabled and f >= decay_start_f:
                frac = min(1.0, (f - decay_start_f) / max(1.0, float(decay_end_f - decay_start_f)))
                decay = 1.0 - 0.38 * frac
                frame = frame * decay

            proc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
    finally:
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg encode failed for {aid} (rc={rc}): {stderr[-1200:]}")

    tmp_mp4.replace(out_mp4)
    return out_mp4


def produce_batch(target_ids: list[str] | None = None, force_rebuild: bool = False) -> dict[str, Any]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    kokoro = Kokoro(str(KOKORO_MODEL), str(KOKORO_VOICES))

    summary_rows: list[dict[str, Any]] = []
    for asset in manifest["assets"]:
        aid = asset["asset_id"]
        if target_ids and aid not in target_ids:
            continue

        t0 = time.time()
        print(f"\n=== [{asset['index']}/6] Producing {aid} ({asset['duration_target_sec']}s) ===", flush=True)
        wdir = BUILD_ROOT / aid
        wdir.mkdir(parents=True, exist_ok=True)

        voice_stem, word_count = synthesize_voice_stem(asset, kokoro, wdir, force_rebuild=force_rebuild)
        sfx_bed, foley_ducked, master_m4a = build_foley_and_master_audio(
            asset, voice_stem, wdir, force_rebuild=force_rebuild
        )
        out_mp4 = render_master_mp4(asset, master_m4a, wdir, force_rebuild=force_rebuild)

        desc = build_description(asset, manifest["storefront_url"])
        report = verify_asset_gate.verify_asset(
            asset,
            manifest["global_standards"],
            out_mp4,
            voice_stem,
            foley_ducked,
            sfx_bed,
            description_text=desc,
        )
        report["word_count"] = word_count
        report["render_elapsed_sec"] = round(time.time() - t0, 1)

        audit_path = SH03_DIR / "audit_logs" / f"{aid}_gate_audit.json"
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        per_manifest = {
            "batch_id": "SH-03",
            "asset_id": aid,
            "title": asset["title"],
            "pillar": asset["pillar"],
            "duration_target_sec": asset["duration_target_sec"],
            "publish_at_utc": asset["publish_at_utc"],
            "funnel_target": asset["funnel_target"],
            "playlist_ids": asset["playlist_ids"],
            "word_count": word_count,
            "description": desc,
            "state": report["state"],
            "gates": report["gates"],
            "metrics": report["metrics"],
        }
        (SH03_DIR / "manifests" / f"{aid}_manifest.json").write_text(
            json.dumps(per_manifest, indent=2), encoding="utf-8"
        )

        asset["state"] = report["state"]
        asset["word_count"] = word_count
        asset["qa_metrics"] = report["metrics"]
        asset["qa_gates"] = report["gates"]

        m = report["metrics"]
        print(
            f"  -> {report['state']} | {m['resolution']}@{m['fps']} | {m['duration_sec']}s | "
            f"{m['master_integrated_lufs']} LUFS | TP {m['master_true_peak_dbtp']} dBTP | "
            f"Sep +{m['voice_over_foley_separation_db']} dB | "
            f"CHK-07(-42dB) max={m['chk07_at_minus42db']['max_internal_silence_ms']}ms "
            f"duty={m['chk07_at_minus42db']['speech_duty_cycle_pct']}% | "
            f"Music={m['music_detected']} | {report['render_elapsed_sec']}s",
            flush=True,
        )
        if not report["all_passed"]:
            failed = [k for k, v in report["gates"].items() if not v]
            print(f"  !! FAILED GATES: {failed}", flush=True)
        summary_rows.append(per_manifest)

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    tracker = {
        "batch_id": "SH-03",
        "manifest_version": "ABR-AG-SOP-v2.1",
        "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "assets": [
            {
                "asset_id": a["asset_id"],
                "title": a["title"],
                "state": a.get("state", "PENDING"),
                "publish_at_utc": a.get("publish_at_utc"),
                "duration_sec": a.get("qa_metrics", {}).get("duration_sec"),
                "lufs": a.get("qa_metrics", {}).get("master_integrated_lufs"),
                "true_peak_dbtp": a.get("qa_metrics", {}).get("master_true_peak_dbtp"),
                "voice_sep_db": a.get("qa_metrics", {}).get("voice_over_foley_separation_db"),
            }
            for a in manifest["assets"]
        ],
    }
    TRACKER_PATH.write_text(json.dumps(tracker, indent=2), encoding="utf-8")
    return tracker


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SH-03 End-to-End Batch Producer & Dual-Gate QA")
    parser.add_argument("--assets", nargs="*", default=None, help="Optional subset of asset_ids")
    parser.add_argument("--force", action="store_true", help="Force rebuild of all stems and masters")
    args = parser.parse_args()
    produce_batch(target_ids=args.assets, force_rebuild=args.force)
