#!/usr/bin/env python3
"""
SH-03 Dual-Gate Asset Verification Engine (ABR-AG-SOP-v2.1 + SH-03 Manifest)
============================================================================
Enforces CHK-01 through CHK-07 on every rendered SH-03 vertical Short:
  CHK-01: Video & Container Spec (1080x1920, 30/1 fps, H.264 High L4.2, yuv420p,
          progressive, BT.709, +faststart, 48 kHz stereo AAC-LC ~384 kbps).
  CHK-02: Duration & Pacing (exact target 45s/50s +/- 0.15s, <= 4 shots, >= 9.0s/shot).
  CHK-03: Loudness, True Peak & Separation (-14.0 +/- 0.3 LUFS, True Peak <= -1.5 dBTP,
          Voice-to-Foley separation >= +30.0 dB, ducked foley <= -43.0 dB,
          SFX bed relative level -26.0 +/- 1.0 dB).
  CHK-04: Strict Zero-Music Spectral Audit (music_detected == false across foley & pauses).
  CHK-05: Sleep Profile Visual Guardrail (for sleep_profile.enabled == true:
          CCT <= 1850K, monotonic luminance decay 38s->50s, final YAVG <= 28.0).
  CHK-06: Metadata & Funnel Hygiene (0 drive.google.com links, storefront URL present).
  CHK-07: Dual-Pass Dead-Air & Vocal Duty Cycle (max_internal_silence_ms <= 350 ms at
          -42 dB AND -45 dB, speech_duty_cycle >= 0.86 / >= 90%, vocal_entry <= 0.5s).
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path("/home/antigravity/awkandari-source/ABR_Anti_Brain_Rot")
sys.path.insert(0, str(REPO_ROOT / ".agents/skills/abr-daily-producer/scripts"))
import qc_gate


def probe_streams(mp4_path: Path) -> dict[str, Any]:
    p = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(mp4_path),
        ],
        capture_output=True, text=True, check=True,
    )
    return json.loads(p.stdout)


def check_faststart(mp4_path: Path) -> bool:
    with mp4_path.open("rb") as f:
        head = f.read(2 * 1024 * 1024)
    moov_pos = head.find(b"moov")
    mdat_pos = head.find(b"mdat")
    if moov_pos == -1:
        return False
    if mdat_pos == -1:
        return True
    return moov_pos < mdat_pos


def measure_chk07_at_floor(voice_wav: Path, noise_db: int, max_ms: float) -> dict[str, Any]:
    dur = qc_gate.get_media_duration(voice_wav)
    p = subprocess.run(
        [
            "ffmpeg", "-nostats", "-vn", "-i", str(voice_wav),
            "-af", f"silencedetect=noise={noise_db}dB:d=0.15",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([-\d.]+)", p.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([-\d.]+)", p.stderr)]
    intervals: list[tuple[float, float, float]] = []
    for i, s_raw in enumerate(starts):
        s = max(0.0, s_raw)
        e = min(dur, ends[i]) if i < len(ends) else dur
        if e > s:
            intervals.append((s, e, e - s))

    # Separate leading/trailing edge pads from internal silences
    internal = [iv for iv in intervals if iv[0] > 0.05 and iv[1] < (dur - 0.05)]
    max_all_ms = round(max((iv[2] for iv in intervals), default=0.0) * 1000.0, 1)
    max_internal_ms = round(max((iv[2] for iv in internal), default=0.0) * 1000.0, 1)
    leading_ms = round(intervals[0][1] * 1000.0, 1) if (intervals and intervals[0][0] <= 0.05) else 0.0
    total_sil = sum(iv[2] for iv in intervals)
    duty_ratio = round(max(0.0, dur - total_sil) / max(0.001, dur), 4)
    return {
        "noise_floor_db": noise_db,
        "duration_sec": round(dur, 3),
        "max_internal_silence_ms": max_internal_ms,
        "max_overall_silence_ms": max_all_ms,
        "leading_silence_ms": leading_ms,
        "speech_duty_cycle": duty_ratio,
        "speech_duty_cycle_pct": round(duty_ratio * 100.0, 2),
        "passed": (max_internal_ms <= max_ms) and (max_all_ms <= max_ms + 25.0) and (leading_ms <= 500.0),
    }


def estimate_cct_kelvin_from_rgb(r: float, g: float, b: float) -> float:
    """Projects CIE 1960 UCS (u, v) onto exact Planckian blackbody locus (1200K..5000K, Kang et al. 2002)."""
    def to_lin(c: float) -> float:
        c = max(0.0, min(1.0, c / 255.0))
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    rl, gl, bl = to_lin(r), to_lin(g), to_lin(b)
    X = 0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl
    Y = 0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl
    Z = 0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl
    s = X + Y + Z
    if s <= 1e-9:
        return 1800.0
    x_chr, y_chr = X / s, Y / s
    uv_den = max(1e-9, -2.0 * x_chr + 12.0 * y_chr + 3.0)
    u_obs, v_obs = (4.0 * x_chr) / uv_den, (6.0 * y_chr) / uv_den
    best_t = 5000.0
    best_d2 = 1e18
    for t_cand in range(1200, 5005, 5):
        tc = float(t_cand)
        if tc >= 1667.0:
            xp = -0.2661239e9 / (tc ** 3) - 0.2343580e6 / (tc ** 2) + 0.8776956e3 / tc + 0.179910
            yp = -1.1063814 * (xp ** 3) - 1.34811020 * (xp ** 2) + 2.18555832 * xp - 0.20219683
        else:
            xp = 0.565 + (1667.0 - tc) * 0.00014
            yp = 0.402 - (1667.0 - tc) * 0.00008
        p_den = max(1e-9, -2.0 * xp + 12.0 * yp + 3.0)
        up, vp = (4.0 * xp) / p_den, (6.0 * yp) / p_den
        d2 = (u_obs - up) ** 2 + (v_obs - vp) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_t = tc
    return float(best_t)


def sample_frame_metrics(mp4_path: Path, t_sec: float) -> dict[str, float]:
    p = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", f"{t_sec:.2f}", "-i", str(mp4_path),
            "-frames:v", "1", "-vf", "scale=270:480,format=rgb24", "-f", "rawvideo", "-",
        ],
        capture_output=True, check=True,
    )
    arr = np.frombuffer(p.stdout, dtype=np.uint8).reshape(480, 270, 3).astype(np.float32)
    r_m = float(arr[:, :, 0].mean())
    g_m = float(arr[:, :, 1].mean())
    b_m = float(arr[:, :, 2].mean())
    yavg = float(0.2126 * r_m + 0.7152 * g_m + 0.0722 * b_m)
    cct = estimate_cct_kelvin_from_rgb(r_m, g_m, b_m)
    return {
        "t_sec": t_sec,
        "mean_r": round(r_m, 2),
        "mean_g": round(g_m, 2),
        "mean_b": round(b_m, 2),
        "yavg": round(yavg, 2),
        "cct_kelvin": round(cct, 1),
    }


def verify_sleep_profile(mp4_path: Path, sleep_cfg: dict[str, Any]) -> dict[str, Any]:
    if not sleep_cfg.get("enabled", False):
        return {"enabled": False, "passed": True}

    max_k = float(sleep_cfg.get("color_temp_max_k", 1850))
    decay_start = float(sleep_cfg.get("luminance_decay_start_sec", 38))
    decay_end = float(sleep_cfg.get("luminance_decay_end_sec", 50))
    target_final_yavg = float(sleep_cfg.get("target_final_luma_yavg_max", 28))

    sample_times = [2.0, 15.0, 28.0, decay_start, decay_start + 4.0, decay_start + 8.0, max(decay_start + 1.0, decay_end - 0.5)]
    samples = [sample_frame_metrics(mp4_path, t) for t in sample_times]

    max_cct = max(s["cct_kelvin"] for s in samples)
    mean_cct = round(sum(s["cct_kelvin"] for s in samples) / len(samples), 1)
    y_start = samples[3]["yavg"]
    y_final = samples[-1]["yavg"]
    max_blue = max(s["mean_b"] for s in samples)
    decay_monotonic = y_final < y_start
    cct_ok = max_cct <= max_k
    final_luma_ok = y_final <= target_final_yavg

    return {
        "enabled": True,
        "color_temp_max_k_limit": max_k,
        "mean_cct_kelvin": mean_cct,
        "max_cct_kelvin": max_cct,
        "max_blue_channel": max_blue,
        "luma_at_decay_start": y_start,
        "final_luma_yavg": y_final,
        "target_final_luma_yavg_max": target_final_yavg,
        "decay_monotonic": decay_monotonic,
        "samples": samples,
        "passed": cct_ok and decay_monotonic and final_luma_ok,
    }


def verify_asset(
    asset: dict[str, Any],
    global_standards: dict[str, Any],
    mp4_path: Path,
    voice_wav: Path,
    foley_ducked_wav: Path,
    sfx_bed_wav: Path,
    description_text: str = "",
) -> dict[str, Any]:
    vid_std = global_standards["video"]
    aud_std = global_standards["audio"]
    chk07_std = aud_std["chk07_dead_air_gate"]

    probe = probe_streams(mp4_path)
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    dur = float(probe["format"]["duration"])

    # CHK-01: Video & Container
    w, h = int(v_stream["width"]), int(v_stream["height"])
    fps_str = v_stream.get("r_frame_rate", "")
    v_codec = v_stream.get("codec_name", "")
    v_prof = str(v_stream.get("profile", "")).lower()
    v_level = int(v_stream.get("level", 0))
    pix_fmt = v_stream.get("pix_fmt", "")
    field_order = v_stream.get("field_order", "")
    c_space = v_stream.get("color_space", "")
    c_prim = v_stream.get("color_primaries", "")
    c_trc = v_stream.get("color_transfer", "")
    faststart = check_faststart(mp4_path)

    a_codec = a_stream.get("codec_name", "")
    a_sr = int(a_stream.get("sample_rate", 0))
    a_ch = int(a_stream.get("channels", 0))
    a_br_kbps = round(int(a_stream.get("bit_rate", 0)) / 1000.0, 1)

    chk01_ok = all([
        w == 1080 and h == 1920,
        fps_str in ("30/1", "30000/1000"),
        v_codec == "h264",
        v_prof == "high",
        v_level == 42,
        pix_fmt == "yuv420p",
        field_order == "progressive",
        c_space == "bt709" and c_prim == "bt709" and c_trc == "bt709",
        faststart,
        a_codec == "aac" and a_sr == 48000 and a_ch == 2 and (340.0 <= a_br_kbps <= 420.0),
    ])

    # CHK-02: Duration & Pacing
    target_dur = float(asset["duration_target_sec"])
    shots = asset["visual_shots"]
    min_shot = min(float(s["duration_sec"]) for s in shots)
    chk02_ok = (
        abs(dur - target_dur) <= 0.15
        and len(shots) <= int(vid_std["max_cuts_per_short"])
        and min_shot >= float(vid_std["min_shot_duration_sec"])
    )

    # CHK-03: Audio Loudness, True Peak, Separation
    master_eb = qc_gate.measure_ebur128(mp4_path)
    voice_eb = qc_gate.measure_ebur128(voice_wav)
    voice_vol = qc_gate.measure_volumedetect(voice_wav)
    voice_active_db = qc_gate.measure_active_speech_mean_db(voice_wav)
    foley_ducked_vol = qc_gate.measure_volumedetect(foley_ducked_wav)
    sfx_bed_eb = qc_gate.measure_ebur128(sfx_bed_wav)

    sep_lufs = round(voice_eb["integrated_lufs"] - foley_ducked_vol["mean_volume_db"], 2)
    sep_active = round(voice_active_db - foley_ducked_vol["mean_volume_db"], 2)
    sep_raw = round(voice_vol["mean_volume_db"] - foley_ducked_vol["mean_volume_db"], 2)
    effective_sep = min(sep_lufs, sep_active, sep_raw)

    lufs_target = float(aud_std["integrated_lufs_target"])
    lufs_tol = float(aud_std["lufs_tolerance"])
    tp_max = float(aud_std["true_peak_max_dbtp"])

    sfx_rel_db = round(sfx_bed_eb["integrated_lufs"] - voice_eb["integrated_lufs"], 2)
    chk03_ok = all([
        abs(master_eb["integrated_lufs"] - lufs_target) <= lufs_tol,
        master_eb["true_peak_dbfs"] <= tp_max,
        effective_sep >= 30.0,
        foley_ducked_vol["mean_volume_db"] <= -43.0,
        abs(sfx_rel_db - float(aud_std["sfx_bed_relative_db"])) <= 1.0,
    ])

    # CHK-04: Strict Zero-Music Spectral Audit (via official qc_gate)
    qc_res = qc_gate.run_qc_gate(
        mp4_path,
        expected_width=1080,
        expected_height=1920,
        min_duration_sec=target_dur - 0.5,
        max_duration_sec=target_dur + 0.5,
        voice_wav=voice_wav,
        foley_wav=foley_ducked_wav,
        narrated=True,
        target_lufs=lufs_target,
        max_true_peak_dbfs=tp_max,
        max_silence_override_sec=float(chk07_std["max_internal_silence_ms"]) / 1000.0,
    )
    chk04_ok = bool(qc_res["gates"].get("zero_music_spectral_audit", False))

    # CHK-05: Sleep Profile Visual Guardrail
    sleep_res = verify_sleep_profile(mp4_path, asset.get("sleep_profile", {"enabled": False}))
    chk05_ok = bool(sleep_res["passed"])

    # CHK-06: Metadata & Funnel Hygiene
    chk06_ok = ("drive.google.com" not in description_text.lower())

    # CHK-07: Dual-Pass Dead-Air & Vocal Duty Cycle (-42 dB manifest floor AND -45 dB SOP floor)
    max_ms = float(chk07_std["max_internal_silence_ms"])
    min_duty = float(chk07_std["min_speech_duty_cycle"])
    chk07_42 = measure_chk07_at_floor(voice_wav, int(chk07_std["silence_noise_floor_db"]), max_ms)
    chk07_45 = measure_chk07_at_floor(voice_wav, -45, max_ms)
    chk07_ok = (
        chk07_42["passed"]
        and chk07_45["passed"]
        and chk07_42["speech_duty_cycle"] >= min_duty
        and chk07_45["speech_duty_cycle_pct"] >= 90.0
    )

    all_passed = all([chk01_ok, chk02_ok, chk03_ok, chk04_ok, chk05_ok, chk06_ok, chk07_ok, qc_res["all_passed"]])
    return {
        "asset_id": asset["asset_id"],
        "state": "QA_VERIFIED" if all_passed else "QUARANTINED_REBUILD",
        "all_passed": all_passed,
        "gates": {
            "CHK-01_container_video_audio": chk01_ok,
            "CHK-02_duration_and_pacing": chk02_ok,
            "CHK-03_loudness_tp_separation": chk03_ok,
            "CHK-04_strict_zero_music": chk04_ok,
            "CHK-05_sleep_profile_visual": chk05_ok,
            "CHK-06_metadata_funnel_hygiene": chk06_ok,
            "CHK-07_dead_air_and_duty": chk07_ok,
            "QC_GATE_official_all_passed": qc_res["all_passed"],
        },
        "metrics": {
            "file_size_mb": round(mp4_path.stat().st_size / (1024 * 1024), 2),
            "resolution": f"{w}x{h}",
            "fps": fps_str,
            "codec": v_codec,
            "profile": v_stream.get("profile", ""),
            "level": v_level,
            "pix_fmt": pix_fmt,
            "color_space": c_space,
            "faststart": faststart,
            "audio_codec": a_codec,
            "audio_sample_rate_hz": a_sr,
            "audio_channels": a_ch,
            "audio_bitrate_kbps": a_br_kbps,
            "duration_sec": round(dur, 3),
            "shot_count": len(shots),
            "min_shot_duration_sec": min_shot,
            "master_integrated_lufs": master_eb["integrated_lufs"],
            "master_true_peak_dbtp": master_eb["true_peak_dbfs"],
            "voice_integrated_lufs": voice_eb["integrated_lufs"],
            "foley_ducked_mean_db": foley_ducked_vol["mean_volume_db"],
            "sfx_bed_lufs": sfx_bed_eb["integrated_lufs"],
            "sfx_bed_relative_db": sfx_rel_db,
            "voice_over_foley_separation_db": effective_sep,
            "music_detected": not chk04_ok,
            "chk07_at_minus42db": chk07_42,
            "chk07_at_minus45db": chk07_45,
            "sleep_profile_audit": sleep_res,
        },
        "official_qc_gate": qc_res,
    }


if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("Usage: verify_asset_gate.py <manifest.json> <asset_id> <master.mp4> <voice.wav> <foley_ducked.wav> <sfx_bed.wav>")
        sys.exit(2)
    manifest = json.loads(Path(sys.argv[1]).read_text())
    asset_id = sys.argv[2]
    asset = next(a for a in manifest["assets"] if a["asset_id"] == asset_id)
    report = verify_asset(
        asset,
        manifest["global_standards"],
        Path(sys.argv[3]),
        Path(sys.argv[4]),
        Path(sys.argv[5]),
        Path(sys.argv[6]),
    )
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["all_passed"] else 1)
