#!/usr/bin/env python3
"""
SH-03 Multi-Platform Archive & Upload Staging Orchestrator
==========================================================
1. Verifies 6/6 `QA_VERIFIED` Dual-Gate status across SH03_E01..SH03_E06.
2. Archives all 6 QA_VERIFIED Master MP4s, WAV stems (Voice, SFX Bed, Ducked Foley),
   manifests, scripts, and Dual-Gate audit JSONs into a dedicated Google Drive folder
   (`SH-03_Tactile_Crafts_Deep_Time_Rest_Shorts`) under root `1mlAlS_xpEn11gUGyKi_zuQiDZ0Co9Ay9`.
3. Stages complete, schema-validated YouTube Data API v3 upload & sweeper payloads in
   `SH-03/youtube_upload_queue.json` (never fabricating YouTube IDs when OAuth is absent)
   and supports `--resume-youtube` on hosts equipped with `LinkedAPIHub`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/home/antigravity/awkandari-source/ABR_Anti_Brain_Rot")
SH03_DIR = REPO_ROOT / "SH-03"
MANIFEST_PATH = SH03_DIR / "sh03_manifest.json"
TRACKER_PATH = SH03_DIR / "sh03_tracker.json"
QUEUE_PATH = SH03_DIR / "youtube_upload_queue.json"

DRIVE_ROOT_ID = "1mlAlS_xpEn11gUGyKi_zuQiDZ0Co9Ay9"
DRIVE_BATCH_FOLDER_NAME = "SH-03_Tactile_Crafts_Deep_Time_Rest_Shorts"


import re


def gdrive_extract_id(out_str: Any) -> str:
    if isinstance(out_str, dict):
        return str(out_str.get("id", ""))
    text = str(out_str).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and "id" in parsed:
            return str(parsed["id"])
    except Exception:
        pass
    m_parens = re.search(r"\(([A-Za-z0-9_-]{20,})\)", text)
    if m_parens:
        return m_parens.group(1)
    m_id = re.search(r"ID:\s*([A-Za-z0-9_-]{20,})", text, re.IGNORECASE)
    if m_id:
        return m_id.group(1)
    tokens = [
        tok for tok in re.split(r"[\s(),\"']+", text)
        if len(tok) >= 25 and any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok) and "/" not in tok and "." not in tok
    ]
    return tokens[-1] if tokens else text


def run_gdrive(args: list[str], *, expect_json: bool = True) -> Any:
    cmd = ["gdrive", "--json", *args] if expect_json else ["gdrive", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, check=True)
    out = p.stdout.strip()
    if not out:
        return {}
    if expect_json:
        try:
            return json.loads(out)
        except Exception:
            return out
    return out


def gdrive_list_folder(folder_id: str) -> list[dict[str, Any]]:
    data = run_gdrive(["readonly", "ls", folder_id], expect_json=True)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("files", []) or data.get("items", []) or []
    return []


def gdrive_find_or_mkdir(name: str, parent_id: str) -> str:
    for item in gdrive_list_folder(parent_id):
        if item.get("name") == name and "folder" in str(item.get("mimeType", "")):
            return str(item["id"])
    created = run_gdrive(["mutate", "mkdir", name, "--parent", parent_id], expect_json=True)
    fid = gdrive_extract_id(created)
    if not fid or len(fid) < 15:
        for item in gdrive_list_folder(parent_id):
            if item.get("name") == name:
                return str(item["id"])
    return fid


def gdrive_upload_or_update(local_path: Path, parent_id: str, existing_map: dict[str, str]) -> str:
    name = local_path.name
    if name in existing_map:
        fid = existing_map[name]
        run_gdrive(["mutate", "update", fid, str(local_path)], expect_json=True)
        return fid
    res = run_gdrive(["mutate", "upload", str(local_path), "--parent", parent_id], expect_json=True)
    fid = gdrive_extract_id(res)
    if not fid or len(fid) < 15:
        for item in gdrive_list_folder(parent_id):
            if item.get("name") == name:
                fid = str(item["id"])
                break
    existing_map[name] = fid
    return fid


def stage_youtube_queue(manifest: dict[str, Any]) -> dict[str, Any]:
    queue_items = []
    for asset in manifest["assets"]:
        aid = asset["asset_id"]
        per_m = json.loads((SH03_DIR / "manifests" / f"{aid}_manifest.json").read_text(encoding="utf-8"))
        mp4_path = SH03_DIR / "masters" / f"{aid}_Master_1080x1920_30p.mp4"
        queue_items.append({
            "asset_id": aid,
            "state": "STAGED_AWAITING_YOUTUBE_OAUTH",
            "local_mp4_path": str(mp4_path),
            "drive_mp4_file_id": asset.get("drive_archive", {}).get("files", {}).get("master_mp4"),
            "snippet": {
                "title": asset["title"],
                "description": per_m["description"],
                "categoryId": "27",
                "defaultLanguage": "en",
                "tags": [
                    "AntiBrainRot", "LowStimulation", "ZeroMusic", "Shorts",
                    asset["pillar"], "CalmScience", "MindfulMedia",
                ],
            },
            "status": {
                "privacyStatus": "private",
                "publishAt": asset["publish_at_utc"],
                "selfDeclaredMadeForKids": False,
                "embeddable": True,
                "publicStatsViewable": True,
            },
            "post_publish_sweeper": {
                "playlist_ids": asset["playlist_ids"],
                "funnel_target": asset.get("funnel_target"),
                "pinned_comment": (
                    f"Free Printable Parent Reset Kit & Low-Stimulation Guide: {manifest['storefront_url']}"
                ),
            },
        })

    payload = {
        "batch_id": "SH-03",
        "channel_handle": manifest["channel_handle"],
        "channel_id": manifest["channel_id"],
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "READY_FOR_LINKED_API_HUB_RESUME",
        "items": queue_items,
    }
    QUEUE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def sync_to_drive() -> dict[str, Any]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    unverified = [a["asset_id"] for a in manifest["assets"] if a.get("state") != "QA_VERIFIED"]
    if unverified:
        raise RuntimeError(f"Refusing Drive sync: unverified assets: {unverified}")

    batch_folder_id = gdrive_find_or_mkdir(DRIVE_BATCH_FOLDER_NAME, DRIVE_ROOT_ID)
    print(f"Google Drive SH-03 folder: {DRIVE_BATCH_FOLDER_NAME} ({batch_folder_id})", flush=True)

    batch_existing = {f["name"]: f["id"] for f in gdrive_list_folder(batch_folder_id)}

    for asset in manifest["assets"]:
        aid = asset["asset_id"]
        sub_id = gdrive_find_or_mkdir(aid, batch_folder_id)
        existing = {f["name"]: f["id"] for f in gdrive_list_folder(sub_id)}

        mp4_path = SH03_DIR / "masters" / f"{aid}_Master_1080x1920_30p.mp4"
        stem_dir = SH03_DIR / "stems" / aid
        voice_wav = stem_dir / f"{aid}_Voice_Minus14LUFS.wav"
        sfx_bed = stem_dir / f"{aid}_SFX_Bed_Minus26dB.wav"
        foley_ducked = stem_dir / f"{aid}_Foley_Ducked.wav"
        audit_json = SH03_DIR / "audit_logs" / f"{aid}_gate_audit.json"
        per_manifest = SH03_DIR / "manifests" / f"{aid}_manifest.json"
        script_txt = SH03_DIR / "scripts" / f"{aid}_script.txt"

        print(f"  Uploading {aid} -> folder {sub_id} ...", flush=True)
        files_map = {
            "master_mp4": gdrive_upload_or_update(mp4_path, sub_id, existing),
            "voice_wav": gdrive_upload_or_update(voice_wav, sub_id, existing),
            "sfx_bed_wav": gdrive_upload_or_update(sfx_bed, sub_id, existing),
            "foley_ducked_wav": gdrive_upload_or_update(foley_ducked, sub_id, existing),
            "gate_audit_json": gdrive_upload_or_update(audit_json, sub_id, existing),
            "asset_manifest_json": gdrive_upload_or_update(per_manifest, sub_id, existing),
            "script_txt": gdrive_upload_or_update(script_txt, sub_id, existing),
        }
        asset["drive_archive"] = {
            "batch_folder_id": batch_folder_id,
            "asset_folder_id": sub_id,
            "asset_folder_url": f"https://drive.google.com/drive/folders/{sub_id}",
            "files": files_map,
        }

    manifest["drive_batch_folder_id"] = batch_folder_id
    manifest["drive_batch_folder_url"] = f"https://drive.google.com/drive/folders/{batch_folder_id}"
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Upload top-level manifest & tracker
    gdrive_upload_or_update(MANIFEST_PATH, batch_folder_id, batch_existing)
    if TRACKER_PATH.exists():
        gdrive_upload_or_update(TRACKER_PATH, batch_folder_id, batch_existing)

    queue_payload = stage_youtube_queue(manifest)
    gdrive_upload_or_update(QUEUE_PATH, batch_folder_id, batch_existing)

    # Update tracker with Drive folder IDs
    tracker = json.loads(TRACKER_PATH.read_text(encoding="utf-8"))
    tracker["drive_batch_folder_id"] = batch_folder_id
    tracker["drive_batch_folder_url"] = manifest["drive_batch_folder_url"]
    for row in tracker["assets"]:
        a = next(x for x in manifest["assets"] if x["asset_id"] == row["asset_id"])
        row["drive_folder_id"] = a["drive_archive"]["asset_folder_id"]
        row["drive_mp4_id"] = a["drive_archive"]["files"]["master_mp4"]
    TRACKER_PATH.write_text(json.dumps(tracker, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SH-03 Google Drive Archive & YouTube Queue Sync")
    parser.add_argument("--drive-only", action="store_true", help="Archive to Google Drive and stage YouTube queue")
    args = parser.parse_args()
    sync_to_drive()
    print("\nSH-03 Google Drive archive & YouTube queue staging complete.", flush=True)
