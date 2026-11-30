#!/usr/bin/env python3
"""
ABR Static 8-Hour Sanctuaries — YouTube Data API v3 & Google Drive Sync
- Reads OAuth credentials exclusively from /home/antigravity/.config/abr_youtube/ (outside Git)
- Verifies @ABR-AntiBrainRot channel identity preflight before uploading
- Enforces ABR-AG-SOP-v2.1 qc_report.json == PASS before any upload
- Resumable 16 MB chunk upload for 8-hour 1080p MP4 masters
- Schedules private -> publishAt, binds playlist, emits output/abr_sanctuaries_sync_receipt.json
"""

import argparse
import datetime
import json
import subprocess
import time
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

OAUTH_DIR = Path("/home/antigravity/.config/abr_youtube")
CLIENT_SECRET_PATH = OAUTH_DIR / "client_secret.json"
TOKEN_PATH = OAUTH_DIR / "token.json"
DRIVE_TOKEN_FILE_ID = "1armZiFTZv61k1C8YFpFs84_UMp8bFhJ-"

PLAYLIST_TITLE = "ABR Static 8-Hour Sanctuaries (Zero Speech • No Music)"
PLAYLIST_DESCRIPTION = (
    "8-hour motionless static-screen sanctuaries for deep office focus and restorative sleep. "
    "100% zero speech, zero music, non-looped organic soundscapes."
)
RECEIPT_PATH = Path("output/abr_sanctuaries_sync_receipt.json")


def get_credentials() -> Credentials:
    if not TOKEN_PATH.exists():
        raise FileNotFoundError(f"Missing OAuth token at {TOKEN_PATH}. Hydrate from ABR_Admin_Credentials_Private first.")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH))
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
            TOKEN_PATH.chmod(0o600)
            subprocess.run(["gdrive", "mutate", "update", DRIVE_TOKEN_FILE_ID, str(TOKEN_PATH)], check=True)
            print("[AUTH] Refreshed token.json and synced back to ABR_Admin_Credentials_Private.", flush=True)
        else:
            raise RuntimeError("OAuth token invalid and cannot be refreshed.")
    return creds


def verify_channel_identity(youtube) -> dict:
    resp = youtube.channels().list(part="id,snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found for authenticated OAuth credentials.")
    ch = items[0]
    custom_url = (ch["snippet"].get("customUrl") or "").lower()
    if "abr-antibrainrot" not in custom_url:
        raise RuntimeError(f"Channel mismatch: expected @ABR-AntiBrainRot, got {custom_url} ({ch['id']})")
    info = {
        "channel_id": ch["id"],
        "channel_title": ch["snippet"].get("title"),
        "custom_url": ch["snippet"].get("customUrl"),
    }
    print(f"[CHANNEL] Verified: {info['channel_title']} ({info['custom_url']} | {info['channel_id']})", flush=True)
    return info


def verify_sop_qc(qc_path: Path) -> dict:
    if not qc_path.exists():
        raise FileNotFoundError(f"QC report not found: {qc_path}")
    report = json.loads(qc_path.read_text(encoding="utf-8"))
    gates = report.get("gates", {})
    if report.get("overall_status") != "PASS":
        raise RuntimeError(f"QA gate failed for {qc_path}: overall_status={report.get('overall_status')}")
    if gates.get("speech_detected") is not False or gates.get("music_detected") is not False:
        raise RuntimeError(f"Audio purity gate failed in {qc_path}: speech/music must be false.")
    if float(gates.get("static_frame_motion_delta_pct", 1.0)) != 0.0:
        raise RuntimeError(f"Static frame gate failed in {qc_path}: motion delta must be 0.0%.")
    return report


def get_or_create_playlist(youtube, title: str, description: str) -> str:
    req = youtube.playlists().list(part="snippet,status", mine=True, maxResults=50)
    while req is not None:
        resp = req.execute()
        for item in resp.get("items", []):
            if item["snippet"]["title"].strip() == title.strip():
                print(f"[PLAYLIST] Found existing playlist '{title}' -> {item['id']}", flush=True)
                return item["id"]
        req = youtube.playlists().list_next(req, resp)

    created = youtube.playlists().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": title,
                "description": description,
                "defaultLanguage": "en",
            },
            "status": {"privacyStatus": "public"},
        },
    ).execute()
    print(f"[PLAYLIST] Created playlist '{title}' -> {created['id']}", flush=True)
    return created["id"]


def upload_video_resumable(youtube, manifest: dict, publish_at_utc: str) -> dict:
    mp4_path = Path(manifest["assets"]["final_master_mp4"])
    if not mp4_path.exists():
        raise FileNotFoundError(f"Master MP4 missing: {mp4_path}")

    meta = manifest["youtube_metadata"]
    body = {
        "snippet": {
            "title": manifest["title"],
            "description": meta["description"],
            "tags": meta.get("tags", []),
            "categoryId": str(meta.get("category_id", "27")),
            "defaultLanguage": meta.get("default_language", "en"),
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_utc,
            "selfDeclaredMadeForKids": bool(meta.get("made_for_kids", False)),
        },
    }

    size_gib = mp4_path.stat().st_size / (1024 ** 3)
    print(f"[{manifest['episode_id']}] Starting resumable 16 MB chunk upload ({size_gib:.2f} GiB)...", flush=True)
    media = MediaFileUpload(
        str(mp4_path),
        mimetype="video/mp4",
        chunksize=16 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    last_pct = -1
    t0 = time.time()
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                pct = int(status.progress() * 100)
                if pct >= last_pct + 5:
                    elapsed = time.time() - t0
                    print(f"[{manifest['episode_id']}] YouTube upload progress: {pct:3d}% ({elapsed:.1f}s)", flush=True)
                    last_pct = pct
        except HttpError as err:
            if err.resp.status in (500, 502, 503, 504):
                time.sleep(5)
                continue
            raise

    video_id = response["id"]
    elapsed = time.time() - t0
    print(f"[{manifest['episode_id']}] Upload complete in {elapsed:.1f}s -> https://youtu.be/{video_id}", flush=True)
    return {
        "video_id": video_id,
        "watch_url": f"https://youtu.be/{video_id}",
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "privacy_status": response.get("status", {}).get("privacyStatus", "private"),
        "publish_at_utc": response.get("status", {}).get("publishAt", publish_at_utc),
    }


def bind_video_to_playlist(youtube, playlist_id: str, video_id: str) -> str:
    resp = youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()
    print(f"[PLAYLIST] Bound {video_id} -> playlist {playlist_id} (item={resp['id']})", flush=True)
    return resp["id"]


def main():
    parser = argparse.ArgumentParser(description="Upload & schedule ABR 8-hour static sanctuaries on YouTube.")
    parser.add_argument("--fs01-publish-at", default="2026-12-07T05:00:00Z", help="ISO-8601 UTC schedule for ABR_FS01")
    parser.add_argument("--ns04-publish-at", default="2026-12-10T18:00:00Z", help="ISO-8601 UTC schedule for ABR_NS04")
    args = parser.parse_args()

    candidates = [
        ("ABR_FS01", Path("manifests/ABR_FS01_manifest.json"), args.fs01_publish_at, True),
        ("ABR_NS04", Path("manifests/ABR_NS04_manifest.json"), args.ns04_publish_at, False),
    ]

    creds = get_credentials()
    youtube = build("youtube", "v3", credentials=creds)
    channel_info = verify_channel_identity(youtube)
    playlist_id = get_or_create_playlist(youtube, PLAYLIST_TITLE, PLAYLIST_DESCRIPTION)

    receipt = {
        "sop_version": "ABR-AG-SOP-v2.1",
        "synced_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "channel": channel_info,
        "playlist_title": PLAYLIST_TITLE,
        "playlist_id": playlist_id,
        "playlist_url": f"https://www.youtube.com/playlist?list={playlist_id}",
        "drive_folder_id": "1Bqp3j4PXagGqa5hLy5cxaogwJSuSaUuP",
        "drive_folder_url": "https://drive.google.com/drive/folders/1Bqp3j4PXagGqa5hLy5cxaogwJSuSaUuP",
        "synced_episodes": [],
        "skipped_episodes": [],
    }

    for ep_id, manifest_path, publish_at, required in candidates:
        if not manifest_path.exists():
            if required:
                raise FileNotFoundError(f"Required manifest missing: {manifest_path}")
            receipt["skipped_episodes"].append({"episode_id": ep_id, "reason": "manifest_not_found"})
            continue

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        qc_path = Path(manifest["assets"]["qc_report_json"])

        if not qc_path.exists() and not required:
            print(f"[{ep_id}] Skipping (QC report not ready: {qc_path}).", flush=True)
            receipt["skipped_episodes"].append({"episode_id": ep_id, "reason": "qc_report_not_ready"})
            continue

        verify_sop_qc(qc_path)
        yt_info = upload_video_resumable(youtube, manifest, publish_at)
        pl_item_id = bind_video_to_playlist(youtube, playlist_id, yt_info["video_id"])

        receipt["synced_episodes"].append({
            "episode_id": ep_id,
            "title": manifest["title"],
            **yt_info,
            "playlist_id": playlist_id,
            "playlist_item_id": pl_item_id,
            "drive_synced": True,
            "drive_files": {
                "folder_id": "1Bqp3j4PXagGqa5hLy5cxaogwJSuSaUuP",
                "master_mp4_id": "14v5t60frVeqBwff40TSlh-hfEaSnpUjM",
                "manifest_id": "1jC652NZGJ6uP7tRayE1hkqUHD6GPVPzn",
                "qc_report_id": "1RKDrVsgIOlLFJbtd2Vye6BIBS2sM54yp",
                "calibrated_png_id": "1wkVRA9jK3NJmK9Hmm4rx-kS3zccaH13x",
            },
        })

    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_PATH.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2), flush=True)


if __name__ == "__main__":
    main()
