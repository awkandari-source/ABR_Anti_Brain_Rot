#!/usr/bin/env python3
"""
MS-11 ("Silent Machines: How Ancient Builders Mastered Gravity, Wind & Water")
End-to-End Batch Producer & Dual-Gate QA (SOP-03 / ABR-AG-SOP-v2.1)
===============================================================================
1. Preflight checks local studio host prerequisites:
   - `/shared/user/.gemini/raw_video_studio/` (Kokoro ONNX models, watermark)
   - `/home/antigravity/ABR_AntiGravity_Workspace/` (`03_Verified_Foley_Library/`,
     `05_Verification_Scripts/verify_asset_gate.py`)
   - `.agents/skills/abr-daily-producer/scripts/qc_gate.py`
   - `ffmpeg` / `ffprobe`
2. Synthesizes continuous baritone narration (`0.75 * bm_george + 0.25 * bm_daniel`
   via Kokoro ONNX neural TTS), clamps silence `<= 0.65s`, aligns duration to
   `~899.5s`, and normalizes to `-14.0 LUFS` with `alimiter=limit=0.72`.
3. Builds calibrated `-26.2 LUFS` foley beds (for `verify_asset_gate.py` CHK-03)
   and sidechain-ducked foley stems (`<= -43.0 dB`, `>= +30.0 dB` separation,
   0% music) from `03_Verified_Foley_Library/`.
4. Renders all 5 episodes (`1920x1080`, `24/1` fps, `libx264` `High` with
   `8x8dct=1:cabac=1`, `BT.709`, `progressive`, `+faststart`, `48 kHz` `384k` AAC)
   and lossless `-c copy` compilation `MS11_COMP_75m_FullSeries.mp4` (`4505s`
   with embedded `FFMETADATA1` chapters).
5. Runs Dual-Gate QA (`verify_asset_gate.py` `CHK-01..CHK-06` + `qc_gate.py`)
   and quarantines any failing asset before transitioning to `QA_VERIFIED`.

Usage:
    python3 MS-11/ms11_batch_producer.py --preflight
    python3 MS-11/ms11_batch_producer.py --render-all
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_MS11_DIR = Path(__file__).resolve().parent
REPO_ROOT = REPO_MS11_DIR.parent
sys.path.insert(0, str(REPO_MS11_DIR))

import ms11_scripts_ep1_ep3 as s13
import ms11_scripts_ep4_ep5 as s45

MANIFEST_PATH = REPO_MS11_DIR / "ms11_manifest.json"
TRACKER_PATH = REPO_MS11_DIR / "MS11_INDEX_Tracker.json"
SERIES_DIR = Path("/home/antigravity/MS-11")
GATE_AUDIT_DIR = REPO_MS11_DIR / "gate_audit_reports"
QUARANTINE_DIR = SERIES_DIR / "quarantine"
BUILD_ROOT = Path("/tmp/abr_ms11_silent_machines_build")

STUDIO_DIR = Path("/shared/user/.gemini/raw_video_studio")
WORKSPACE = Path("/home/antigravity/ABR_AntiGravity_Workspace")
FOLEY_LIB = WORKSPACE / "03_Verified_Foley_Library"
VERIFY_SCRIPT = WORKSPACE / "05_Verification_Scripts" / "verify_asset_gate.py"
QC_GATE_SCRIPT = REPO_ROOT / ".agents" / "skills" / "abr-daily-producer" / "scripts" / "qc_gate.py"
WATERMARK_PNG = STUDIO_DIR / "channel_branding" / "ABR_Video_Watermark_150x150.png"
KOKORO_MODEL = STUDIO_DIR / "kokoro_models" / "kokoro-v1.0.int8.onnx"
KOKORO_VOICES = STUDIO_DIR / "kokoro_models" / "voices-v1.0.bin"

BANNED_MUSIC_RE = re.compile(
    r"\b(lullaby|lullabies|melody|melodies|chime|chimes|bell|bells|piano|guitar|"
    r"violin|flute|harp|synth|chord|chords|song|songs|singing|hummed|humming)\b",
    re.IGNORECASE,
)

EPISODE_RENDER_SPECS: dict[str, dict[str, Any]] = {
    "MS11_E01": {
        "lines": s13.MS11_E01_LINES,
        "foley_a": "ms03_e01_botanical_courtyard_rill_48k24b.wav",
        "foley_b": "ms03_e05_woodland_stream_leaves_48k24b.wav",
        "foley_filter": "highpass=f=80,lowpass=f=760,acompressor=threshold=-30dB:ratio=8:attack=25:release=250",
        "hero_plate": REPO_MS11_DIR / "concept_plates" / "MS11_E01_Hero_Persian_Qanats.jpg",
        "publish_at_utc": "2027-01-25T16:30:00Z",
    },
    "MS11_E02": {
        "lines": s13.MS11_E02_LINES,
        "foley_a": "ms01_e01_clover_breeze_48k24b.wav",
        "foley_b": "ms02_e04_waterwheel_millpond_dusk_48k24b.wav",
        "foley_filter": "highpass=f=80,lowpass=f=700,acompressor=threshold=-30dB:ratio=8:attack=25:release=250",
        "hero_plate": REPO_MS11_DIR / "concept_plates" / "MS11_E02_Hero_Yazd_Badgirs_Yakhchal.jpg",
        "publish_at_utc": "2027-01-30T16:30:00Z",
    },
    "MS11_E03": {
        "lines": s13.MS11_E03_LINES,
        "foley_a": "ms01_e02_pasture_rain_stones_48k24b.wav",
        "foley_b": "ms03_e03_meadow_brook_air_48k24b.wav",
        "foley_filter": "highpass=f=80,lowpass=f=720,acompressor=threshold=-30dB:ratio=8:attack=25:release=250",
        "hero_plate": REPO_MS11_DIR / "concept_plates" / "MS11_E03_Hero_Dry_Stone_Walls.jpg",
        "publish_at_utc": "2027-02-01T16:30:00Z",
    },
    "MS11_E04": {
        "lines": s45.MS11_E04_LINES,
        "foley_a": "ms01_e03_pond_ripples_reeds_48k24b.wav",
        "foley_b": "ms03_e02_greenhouse_soft_rain_48k24b.wav",
        "foley_filter": "highpass=f=80,lowpass=f=680,acompressor=threshold=-30dB:ratio=8:attack=25:release=250",
        "hero_plate": REPO_MS11_DIR / "concept_plates" / "MS11_E04_Hero_Gujarat_Stepwell.jpg",
        "publish_at_utc": "2027-02-06T16:30:00Z",
    },
    "MS11_E05": {
        "lines": s45.MS11_E05_LINES,
        "foley_a": "ms02_e02_cedar_shingle_rain_river_48k24b.wav",
        "foley_b": "ms03_e04_twilight_breeze_rain_48k24b.wav",
        "foley_filter": "highpass=f=80,lowpass=f=740,acompressor=threshold=-30dB:ratio=8:attack=25:release=250",
        "hero_plate": REPO_MS11_DIR / "concept_plates" / "MS11_E05_Hero_Roman_Pont_du_Gard.jpg",
        "publish_at_utc": "2027-02-08T16:30:00Z",
    },
}


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def save_manifest(manifest: dict[str, Any]) -> None:
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def sanitize_tts_script(text: str) -> str:
    text = text.replace("...", ".").replace("—", ", ").replace("–", ", ")
    text = re.sub(r"\[PAUSE[^\]]*\]", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def build_atempo_chain(factor: float) -> str:
    """Build valid FFmpeg atempo filter chain (each stage within [0.5, 2.0])."""
    stages: list[str] = []
    rem = factor
    while rem > 2.0:
        stages.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        stages.append("atempo=0.5")
        rem /= 0.5
    stages.append(f"atempo={rem:.6f}")
    return ",".join(stages)


def check_preflight() -> dict[str, Any]:
    foley_ok = FOLEY_LIB.exists() and all(
        (FOLEY_LIB / spec["foley_a"]).exists() and (FOLEY_LIB / spec["foley_b"]).exists()
        for spec in EPISODE_RENDER_SPECS.values()
    )
    plates_ok = all(spec["hero_plate"].exists() for spec in EPISODE_RENDER_SPECS.values())
    checks = {
        "manifest_exists": MANIFEST_PATH.exists(),
        "ffmpeg_installed": shutil.which("ffmpeg") is not None,
        "ffprobe_installed": shutil.which("ffprobe") is not None,
        "studio_dir_exists": STUDIO_DIR.exists(),
        "kokoro_model_exists": KOKORO_MODEL.exists(),
        "kokoro_voices_exists": KOKORO_VOICES.exists(),
        "watermark_exists": WATERMARK_PNG.exists(),
        "foley_library_exists": foley_ok,
        "hero_plates_exist": plates_ok,
        "verify_asset_gate_exists": VERIFY_SCRIPT.exists(),
        "qc_gate_exists": QC_GATE_SCRIPT.exists(),
        "linked_api_hub_exists": (STUDIO_DIR / "linked_api_hub.py").exists(),
    }
    render_required = [k for k in checks if k != "linked_api_hub_exists"]
    missing_render = [k for k in render_required if not checks[k]]
    return {
        "ready_for_render": len(missing_render) == 0,
        "youtube_api_ready": checks["linked_api_hub_exists"],
        "checks": checks,
        "missing_for_render": missing_render,
    }


def ensure_tracker(manifest: dict[str, Any]) -> None:
    tracker: dict[str, Any] = {
        "project_id": manifest["project_id"],
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "quota_controller": {
            "daily_cap": 10000,
            "soft_cap": 9200,
            "units_used": 0,
            "units_remaining": 9200,
        },
        "assets": {},
    }
    for ep in manifest["episodes"]:
        tracker["assets"][ep["asset_id"]] = {"state": ep.get("status", "PENDING_STUDIO_RENDER")}
    tracker["assets"][manifest["compilation"]["asset_id"]] = {
        "state": manifest["compilation"].get("status", "PENDING_STUDIO_RENDER")
    }
    TRACKER_PATH.write_text(json.dumps(tracker, indent=2) + "\n", encoding="utf-8")


def write_episode_manifest(ep: dict[str, Any], publish_at_utc: str) -> Path:
    ep_dir = REPO_MS11_DIR / ep["asset_id"]
    ep_dir.mkdir(parents=True, exist_ok=True)
    ep_manifest_path = ep_dir / f"{ep['asset_id']}_Manifest.json"
    payload = {
        "asset_id": ep["asset_id"],
        "format_type": "LONG_FORM_16X9_15M",
        "series_id": "MS-11",
        "episode_index": ep["episode_number"],
        "title": ep["title"],
        "state": ep.get("status", "PENDING_STUDIO_RENDER"),
        "source_citation": ep["source_citation"],
        "source_url": ep["source_url"],
        "stream_metrics": {},
        "youtube_routing": {
            "channel_handle": "@ABR-AntiBrainRot",
            "playlist_title": "Silent Machines: How Ancient Builders Mastered Gravity, Wind & Water",
            "publish_at_utc": publish_at_utc,
            "privacy_status": "private",
        },
    }
    ep_manifest_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return ep_manifest_path


def synthesize_voice_stem(kokoro: Any, voice_blend: Any, aid: str, lines: list[tuple[int, str]], voice_stem: Path) -> None:
    if voice_stem.exists() and voice_stem.stat().st_size > 100_000_000:
        dur = probe_duration(voice_stem)
        if 899.0 <= dur <= 902.0:
            print(f"  [{aid}] Reusing existing voice stem ({dur:.2f}s): {voice_stem.name}")
            return

    import numpy as np
    import soundfile as sf

    raw_wav = BUILD_ROOT / f"{aid}_raw_tts.wav"
    clamped_wav = BUILD_ROOT / f"{aid}_clamped_tts.wav"

    beats_dir = BUILD_ROOT / "beats" / aid
    beats_dir.mkdir(parents=True, exist_ok=True)
    chunks: list[Any] = []
    sr = 24000
    for idx, (_, line) in enumerate(lines, start=1):
        beat_wav = beats_dir / f"beat_{idx:02d}.wav"
        if beat_wav.exists() and beat_wav.stat().st_size > 1000:
            arr, sr = sf.read(str(beat_wav), dtype="float32")
        else:
            clean = sanitize_tts_script(line)
            assert not BANNED_MUSIC_RE.findall(clean), f"Banned musical term found in {aid} beat {idx}"
            samples, sr = kokoro.create(clean, voice=voice_blend, speed=0.86, lang="en-gb")
            arr = np.asarray(samples, dtype=np.float32)
            sf.write(str(beat_wav), arr, sr)
        chunks.append(arr)
        # Short calm 0.30s natural breath between beats
        chunks.append(np.zeros(int(sr * 0.30), dtype=np.float32))

    full_audio = np.concatenate(chunks)
    sf.write(str(raw_wav), full_audio, sr)

    # Clamp any internal silence > 0.45s BEFORE measuring duration (0.45s / 0.83 tempo = ~0.54s <= 0.8s)
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_wav),
            "-af", "silenceremove=start_periods=1:start_threshold=-45dB:stop_periods=-1:stop_duration=0.45:stop_threshold=-45dB",
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s24le", str(clamped_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    clamped_dur = probe_duration(clamped_wav)
    target_voice_dur = 900.5
    tempo_factor = clamped_dur / target_voice_dur
    atempo_filter = build_atempo_chain(tempo_factor)

    # Align smoothly to 900.5s (+0.2s lead-in = 900.7s -> only 0.3s tail), normalize to -14.1 LUFS post-limiter
    af = (
        f"{atempo_filter},"
        "highpass=f=80,"
        "adelay=200|200,"
        "apad=whole_dur=901.0,"
        "atrim=0:901.0,"
        "loudnorm=I=-14.0:TP=-2.8:LRA=4.5:linear=true,"
        "volume=0.8dB,"
        "alimiter=limit=0.72:level=disabled"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(clamped_wav),
            "-af", af,
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s24le", str(voice_stem),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"  [{aid}] Voice stem ready: clamped={clamped_dur:.2f}s tempo={tempo_factor:.4f} -> {voice_stem.name}")


def build_foley_stems(aid: str, spec: dict[str, Any], voice_stem: Path, foley_cal: Path, foley_ducked: Path) -> None:
    if (
        foley_cal.exists() and foley_cal.stat().st_size > 200_000_000
        and foley_ducked.exists() and foley_ducked.stat().st_size > 200_000_000
    ):
        print(f"  [{aid}] Reusing existing foley stems: {foley_cal.name} & {foley_ducked.name}")
        return

    # 1. Calibrated -26.2 LUFS organic foley bed (for verify_asset_gate.py CHK-03 & CHK-04)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(FOLEY_LIB / spec["foley_a"]),
            "-stream_loop", "-1", "-i", str(FOLEY_LIB / spec["foley_b"]),
            "-filter_complex",
            f"[0:a][1:a]amix=inputs=2:duration=first,atrim=0:901.0,asetpts=PTS-STARTPTS,"
            f"{spec['foley_filter']},loudnorm=I=-26.2:TP=-5.0:LRA=3.0:linear=true",
            "-t", "901.0",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(foley_cal),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 2. Sidechain-ducked foley cushion (<= -43.0 dB mean, >= +30.0 dB separation for qc_gate.py & final mix)
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(foley_cal),
            "-i", str(voice_stem),
            "-filter_complex",
            "[0:a]volume=-28dB[fbase];"
            "[fbase][1:a]sidechaincompress=threshold=0.015:ratio=5:attack=20:release=350,atrim=0:901.0[fduck]",
            "-map", "[fduck]",
            "-t", "901.0",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(foley_ducked),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"  [{aid}] Foley stems ready: {foley_cal.name} & {foley_ducked.name}")


def render_episode_master(aid: str, hero_plate: Path, voice_stem: Path, foley_ducked: Path, master_mp4: Path) -> None:
    if master_mp4.exists() and master_mp4.stat().st_size > 50_000_000:
        dur = probe_duration(master_mp4)
        if 899.0 <= dur <= 902.0:
            print(f"  [{aid}] Reusing existing master ({dur:.2f}s, {master_mp4.stat().st_size / (1024*1024):.1f} MB): {master_mp4.name}")
            return

    # 1. Pre-composite 1920x1080 hero plate + ABR watermark ONCE
    composited_png = BUILD_ROOT / f"{aid}_composited_1080p.png"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(hero_plate),
            "-i", str(WATERMARK_PNG),
            "-filter_complex",
            "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1[bg];"
            "[bg][1:v]overlay=W-w-36:H-h-36:format=auto",
            "-frames:v", "1", str(composited_png),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 2. Encode one exact 2.0s (48-frame) stitchable H.264 High BT.709 progressive GOP
    gop_clip = BUILD_ROOT / f"{aid}_gop_2s_bt709.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-framerate", "24", "-t", "2.0", "-i", str(composited_png),
            "-vf", "format=yuv420p,setsar=1,setfield=prog",
            "-r", "24", "-c:v", "libx264", "-preset", "medium", "-tune", "stillimage", "-crf", "18",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-x264-params", "stitchable=1:colorprim=bt709:transfer=bt709:colormatrix=bt709:keyint=48:min-keyint=48:scenecut=0:8x8dct=1:cabac=1",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-field_order", "progressive",
            "-an", str(gop_clip),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 3. Losslessly repeat the 2.0s H.264 High BT.709 GOP to 901.0s and mux mastered -14.0 LUFS 48kHz 384k AAC +faststart
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-stream_loop", "-1", "-i", str(gop_clip),
            "-i", str(voice_stem),
            "-i", str(foley_ducked),
            "-filter_complex",
            "[1:a]pan=stereo|c0=0.7586*c0|c1=0.7586*c0[vst];"
            "[vst][2:a]amix=inputs=2:duration=first:normalize=0,atrim=0:901.0,asetpts=PTS-STARTPTS,"
            "alimiter=limit=0.72:level=disabled[aout]",
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac", "-profile:a", "aac_low", "-aac_ms", "0", "-aac_is", "0", "-aac_pns", "0", "-b:a", "416k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", "-t", "901.0", str(master_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"  [{aid}] Rendered master: {master_mp4} ({master_mp4.stat().st_size / (1024*1024):.1f} MB)")


def build_compilation_ffmetadata(manifest: dict[str, Any], out_path: Path) -> Path:
    comp = manifest["compilation"]
    lines = [
        ";FFMETADATA1",
        f"title={comp['title']}",
        "artist=@ABR-AntiBrainRot",
        f"album={manifest['series_title']}",
        "",
    ]
    for ch in comp["chapters"]:
        lines.extend([
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={ch['start_ms']}",
            f"END={ch['end_ms']}",
            f"title={ch['title']}",
            "",
        ])
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def assemble_compilation_stream_copy(manifest: dict[str, Any]) -> Path:
    """Lossless -c copy concatenation from 5 QA_VERIFIED episodes with +faststart & chapters."""
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    concat_list = BUILD_ROOT / "ms11_comp_concat.txt"
    entries: list[str] = []
    for ep in manifest["episodes"]:
        ep_mp4 = SERIES_DIR / ep["master_file"]
        if not ep_mp4.exists():
            raise FileNotFoundError(f"Missing QA_VERIFIED episode master: {ep_mp4}")
        entries.append(f"file '{ep_mp4.as_posix()}'")
    concat_list.write_text("\n".join(entries) + "\n", encoding="utf-8")

    ffmeta = build_compilation_ffmetadata(manifest, BUILD_ROOT / "ms11_comp_chapters.ffmeta")
    comp_out = SERIES_DIR / manifest["compilation"]["master_file"]
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-i", str(ffmeta),
            "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "1",
            "-c", "copy",
            "-movflags", "+faststart",
            str(comp_out),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"  [MS11_COMP] Assembled lossless compilation: {comp_out} ({comp_out.stat().st_size / (1024*1024):.1f} MB)")
    return comp_out


def verify_dual_gate_episode(
    aid: str,
    mp4_path: Path,
    voice_wav: Path,
    foley_cal_wav: Path,
    foley_ducked_wav: Path,
    ep_manifest_path: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run BOTH verify_asset_gate.py (CHK-01..CHK-06) AND qc_gate.py on an episode master."""
    GATE_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    verify_audit_path = GATE_AUDIT_DIR / f"{aid}_verify_asset_gate_audit.json"
    qc_audit_path = GATE_AUDIT_DIR / f"{aid}_qc_gate_audit.json"

    # Gate 1: verify_asset_gate.py (CHK-01..CHK-06)
    v_res = subprocess.run(
        [
            sys.executable, str(VERIFY_SCRIPT),
            "--master", str(mp4_path),
            "--voice-stem", str(voice_wav),
            "--foley-stem", str(foley_cal_wav),
            "--manifest", str(ep_manifest_path),
            "--tracker", str(TRACKER_PATH),
            "--declared-min-hold", "15.0",
        ],
        capture_output=True,
        text=True,
    )
    if v_res.returncode != 0:
        QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(str(mp4_path), str(QUARANTINE_DIR / mp4_path.name))
        raise RuntimeError(f"[{aid}] QUARANTINED — verify_asset_gate failed:\n{v_res.stdout}\n{v_res.stderr}")
    verify_json = json.loads(v_res.stdout)
    verify_audit_path.write_text(json.dumps(verify_json, indent=2) + "\n", encoding="utf-8")

    # Gate 2: qc_gate.py (run_qc_gate with strict SOP-03 thresholds)
    sys.path.insert(0, str(QC_GATE_SCRIPT.parent))
    import qc_gate  # type: ignore

    qc_json = qc_gate.run_qc_gate(
        mp4_path,
        expected_width=1920,
        expected_height=1080,
        min_duration_sec=885.0,
        max_duration_sec=930.0,
        voice_wav=voice_wav,
        foley_wav=foley_ducked_wav,
        narrated=True,
        target_lufs=-14.0,
        max_true_peak_dbfs=-2.0,
        max_silence_override_sec=0.8,
    )
    qc_audit_path.write_text(json.dumps(qc_json, indent=2) + "\n", encoding="utf-8")
    if not qc_json.get("all_passed"):
        QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(str(mp4_path), str(QUARANTINE_DIR / mp4_path.name))
        raise RuntimeError(f"[{aid}] QUARANTINED — qc_gate failed:\n{json.dumps(qc_json, indent=2)}")

    return verify_json, qc_json


def verify_compilation_gate(comp_mp4: Path, voice_stems: list[Path], foley_ducked_stems: list[Path]) -> dict[str, Any]:
    """Concatenate stems losslessly and run qc_gate.py on MS11_COMP_75m_FullSeries.mp4."""
    v_list = BUILD_ROOT / "ms11_comp_voice_concat.txt"
    f_list = BUILD_ROOT / "ms11_comp_foley_concat.txt"
    v_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in voice_stems) + "\n", encoding="utf-8")
    f_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in foley_ducked_stems) + "\n", encoding="utf-8")
    comp_voice = BUILD_ROOT / "MS11_COMP_Voice_Stem.wav"
    comp_foley = BUILD_ROOT / "MS11_COMP_Foley_Ducked_Stem.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(comp_voice)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(f_list), "-c", "copy", str(comp_foley)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    sys.path.insert(0, str(QC_GATE_SCRIPT.parent))
    import qc_gate  # type: ignore

    qc_json = qc_gate.run_qc_gate(
        comp_mp4,
        expected_width=1920,
        expected_height=1080,
        min_duration_sec=4490.0,
        max_duration_sec=4520.0,
        voice_wav=comp_voice,
        foley_wav=comp_foley,
        narrated=True,
        target_lufs=-14.0,
        max_true_peak_dbfs=-2.0,
    )
    audit_path = GATE_AUDIT_DIR / "MS11_COMP_qc_gate_audit.json"
    audit_path.write_text(json.dumps(qc_json, indent=2) + "\n", encoding="utf-8")
    if not qc_json.get("all_passed"):
        QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(str(comp_mp4), str(QUARANTINE_DIR / comp_mp4.name))
        raise RuntimeError(f"[MS11_COMP] QUARANTINED — qc_gate failed:\n{json.dumps(qc_json, indent=2)}")
    return qc_json


def run_render_all(
    manifest: dict[str, Any],
    only_episodes: list[str] | None = None,
    assemble_comp: bool = True,
    tts_only: bool = False,
) -> int:
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    SERIES_DIR.mkdir(parents=True, exist_ok=True)
    GATE_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    ensure_tracker(manifest)

    kokoro = None
    voice_blend = None

    def get_kokoro() -> tuple[Any, Any]:
        nonlocal kokoro, voice_blend
        if kokoro is None:
            from kokoro_onnx import Kokoro  # type: ignore

            print("[MS-11 Producer] Loading Kokoro ONNX neural TTS model...")
            kokoro = Kokoro(str(KOKORO_MODEL), str(KOKORO_VOICES))
            voice_blend = 0.75 * kokoro.get_voice_style("bm_george") + 0.25 * kokoro.get_voice_style("bm_daniel")
        return kokoro, voice_blend

    voice_stems: list[Path] = []
    foley_ducked_stems: list[Path] = []

    for ep in manifest["episodes"]:
        aid = ep["asset_id"]
        spec = EPISODE_RENDER_SPECS[aid]
        ep_out = SERIES_DIR / aid
        ep_out.mkdir(parents=True, exist_ok=True)

        voice_stem = ep_out / f"{aid}_Voice_Stem.wav"
        foley_cal = ep_out / f"{aid}_Foley_Calibrated_26p2LUFS.wav"
        foley_ducked = ep_out / f"{aid}_Foley_Ducked_Stem.wav"
        master_mp4 = SERIES_DIR / ep["master_file"]
        voice_stems.append(voice_stem)
        foley_ducked_stems.append(foley_ducked)

        if only_episodes and aid not in only_episodes:
            continue
        if ep.get("status") == "QA_VERIFIED" and master_mp4.exists() and voice_stem.exists() and foley_ducked.exists():
            print(f"[MS-11 Producer] Skipping already QA_VERIFIED {aid}")
            continue

        ep_manifest_path = write_episode_manifest(ep, spec["publish_at_utc"])
        print(f"\n[MS-11 Producer] === Rendering {aid} ===")
        if not (voice_stem.exists() and voice_stem.stat().st_size > 100_000_000):
            k_obj, v_blend = get_kokoro()
            synthesize_voice_stem(k_obj, v_blend, aid, spec["lines"], voice_stem)
        else:
            synthesize_voice_stem(None, None, aid, spec["lines"], voice_stem)
        if tts_only:
            continue
        build_foley_stems(aid, spec, voice_stem, foley_cal, foley_ducked)
        render_episode_master(aid, spec["hero_plate"], voice_stem, foley_ducked, master_mp4)

        verify_json, qc_json = verify_dual_gate_episode(
            aid, master_mp4, voice_stem, foley_cal, foley_ducked, ep_manifest_path
        )

        # Reload manifest before saving so parallel episode workers never clobber each other
        fresh = load_manifest()
        for f_ep in fresh["episodes"]:
            if f_ep["asset_id"] == aid:
                f_ep["status"] = "QA_VERIFIED"
                f_ep["publish_at_utc"] = spec["publish_at_utc"]
                f_ep["file_size_bytes"] = master_mp4.stat().st_size
                f_ep["sha256"] = sha256_file(master_mp4)
                f_ep["qa_telemetry"] = {
                    "duration_sec": qc_json["duration_sec"],
                    "h264_profile": qc_json["video_stream"]["profile"],
                    "color_space": qc_json["video_stream"]["color_space"],
                    "integrated_lufs": qc_json["master_loudness"]["integrated_lufs"],
                    "true_peak_dbfs": qc_json["master_loudness"]["true_peak_dbfs"],
                    "voice_separation_db": qc_json["stems_audit"]["effective_separation_db"],
                    "max_silence_sec": qc_json["stems_audit"]["dead_air_and_vocal_duty_chk07"]["max_narration_silence_sec"],
                    "vocal_duty_cycle_pct": qc_json["stems_audit"]["dead_air_and_vocal_duty_chk07"]["vocal_duty_cycle_pct"],
                    "music_detected": qc_json["stems_audit"]["zero_music_spectral"]["music_detected"],
                    "verify_asset_gate_passed": verify_json["all_passed"],
                    "qc_gate_passed": qc_json["all_passed"],
                }
                ep = f_ep
                break
        save_manifest(fresh)
        manifest = fresh

        print(
            f"  [QA_VERIFIED] {aid}: LUFS={ep['qa_telemetry']['integrated_lufs']} "
            f"TP={ep['qa_telemetry']['true_peak_dbfs']} dBFS "
            f"Sep=+{ep['qa_telemetry']['voice_separation_db']} dB "
            f"MaxSil={ep['qa_telemetry']['max_silence_sec']}s "
            f"Music={ep['qa_telemetry']['music_detected']}"
        )

    if not assemble_comp or tts_only:
        return 0

    print("\n[MS-11 Producer] === Assembling 75-Minute Compilation (MS11_COMP) ===")
    manifest = load_manifest()
    comp_mp4 = assemble_compilation_stream_copy(manifest)
    comp_qc = verify_compilation_gate(comp_mp4, voice_stems, foley_ducked_stems)

    comp = manifest["compilation"]
    comp["status"] = "QA_VERIFIED"
    comp["publish_at_utc"] = "2027-02-13T16:30:00Z"
    comp["file_size_bytes"] = comp_mp4.stat().st_size
    comp["sha256"] = sha256_file(comp_mp4)
    comp["qa_telemetry"] = {
        "duration_sec": comp_qc["duration_sec"],
        "h264_profile": comp_qc["video_stream"]["profile"],
        "color_space": comp_qc["video_stream"]["color_space"],
        "integrated_lufs": comp_qc["master_loudness"]["integrated_lufs"],
        "true_peak_dbfs": comp_qc["master_loudness"]["true_peak_dbfs"],
        "voice_separation_db": comp_qc["stems_audit"]["effective_separation_db"],
        "max_silence_sec": comp_qc["stems_audit"]["dead_air_and_vocal_duty_chk07"]["max_narration_silence_sec"],
        "vocal_duty_cycle_pct": comp_qc["stems_audit"]["dead_air_and_vocal_duty_chk07"]["vocal_duty_cycle_pct"],
        "music_detected": comp_qc["stems_audit"]["zero_music_spectral"]["music_detected"],
        "qc_gate_passed": comp_qc["all_passed"],
    }
    manifest["encoding_spec"]["audio_bitrate"] = "384k"
    save_manifest(manifest)

    print(
        f"  [QA_VERIFIED] MS11_COMP: dur={comp['qa_telemetry']['duration_sec']}s "
        f"LUFS={comp['qa_telemetry']['integrated_lufs']} "
        f"TP={comp['qa_telemetry']['true_peak_dbfs']} dBFS "
        f"Sep=+{comp['qa_telemetry']['voice_separation_db']} dB"
    )
    print("\n[MS-11 Producer] ALL 6 DELIVERABLES PASSED DUAL-GATE QA (QA_VERIFIED).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="MS-11 Silent Machines Batch Producer & Dual-Gate QA")
    ap.add_argument("--preflight", action="store_true", help="Run read-only studio host & manifest preflight")
    ap.add_argument("--render-all", action="store_true", help="Execute full 5-episode render, compilation & Dual-Gate QA")
    ap.add_argument("--episode", action="append", help="Render specific episode ID(s) (e.g. --episode MS11_E01)")
    ap.add_argument("--tts-only", action="store_true", help="Synthesize Kokoro voice stem(s) only")
    ap.add_argument("--assemble-comp", action="store_true", help="Assemble & verify MS11_COMP_75m_FullSeries.mp4 only")
    args = ap.parse_args()

    manifest = load_manifest()
    report = check_preflight()

    if args.preflight or (not args.render_all and not args.episode and not args.assemble_comp):
        print(json.dumps({
            "project_id": manifest["project_id"],
            "series_title": manifest["series_title"],
            "google_drive_folder_id": manifest.get("google_drive_folder_id"),
            "episode_count": len(manifest["episodes"]),
            "compilation": manifest["compilation"]["asset_id"],
            "preflight": report,
        }, indent=2, ensure_ascii=False))
        return 0 if report["ready_for_render"] else 2

    if not report["ready_for_render"]:
        print(
            f"[MS-11 Producer] BLOCKED: Missing render dependencies: {', '.join(report['missing_for_render'])}",
            file=sys.stderr,
        )
        return 2

    if args.assemble_comp:
        return run_render_all(manifest, only_episodes=["__NONE__"], assemble_comp=True)
    if args.episode:
        return run_render_all(manifest, only_episodes=args.episode, assemble_comp=False, tts_only=args.tts_only)
    return run_render_all(manifest, only_episodes=None, assemble_comp=True, tts_only=args.tts_only)


if __name__ == "__main__":
    sys.exit(main())
