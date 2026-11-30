#!/usr/bin/env python3
"""
ABR Static 8-Hour Sanctuaries — YouTube Data API v3 & Google Drive Sync
- Reads OAuth credentials from ~/.config/abr_youtube/ (strictly outside Git)
- Enforces ABR-AG-SOP-v2.1 qc_report.json == PASS before any upload
- Resumable 16 MB chunk upload for 8-hour 1080p MP4 masters
- Schedules private -> publishAt, binds playlist, syncs to Google Drive baseline folder
"""

import argparse
import json
import os
import time
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]

OAUTH_DIR = Path.home() / ".config/abr_youtube"
CLIENT_SECRET_PATH = OAUTH_DIR / "client_secret.json"
TOKEN_PATH = OAUTH_DIR / "token.json"
DRIVE_CONFIG_PATH = OAUTH_DIR / "drive_target.json"

PLAYLIST_TITLE = "ABR Static 8-Hour Sanctuaries (Zero Speech • No Music)"
PLAYLIST_DESCRIPTION = (
    "8-hour motionless static-screen sanctuaries for deep office focus and restorative sleep. "
    "100% zero speech, zero music, non-looped organic soundscapes."
)
RECEIPT_PATH = Path("output/abr_sanctuaries_sync_receipt.json")


def get_credentials() -> Credentials:
    OAUTH_DIR.mkdir(parents=True, exist_ok=True)
    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CLIENT_SECRET_PATH.exists():
                raise FileNotFoundError(
                    f"Missing OAuth client file at {CLIENT_SECRET_PATH}. Place client_secret.json there first."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return creds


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
    return created["id"]


def upload_video_resumable(youtube, manifest: dict, publish_at_utc: str) -> str:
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

    media = MediaFileUpload(
        str(mp4_path),
        mimetype="video/mp4",
        chunksize=16 * 1024 * 1024,  # 16 MB chunks for reliable 8-hour upload
        resumable=True,
    )
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    last_pct = -1
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                pct = int(status.progress() * 100)
                if pct >= last_pct + 10:
                    print(f"[{manifest['episode_id']}] YouTube upload progress: {pct}%")
                    last_pct = pct
        except HttpError as err:
            if err.resp.status in (500, 502, 503, 504):
                time.sleep(5)
                continue
            raise

    video_id = response["id"]
    print(f"[{manifest['episode_id']}] Scheduled on YouTube -> https://youtu.be/{video_id} (publishAt={publish_at_utc})")
    return video_id


def bind_video_to_playlist(youtube, playlist_id: str, video_id: str) -> None:
    youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()


def resolve_drive_parent_folder(drive) -> str | None:
    if DRIVE_CONFIG_PATH.exists():
        cfg = json.loads(DRIVE_CONFIG_PATH.read_text(encoding="utf-8"))
        if cfg.get("parent_folder_id"):
            return cfg["parent_folder_id"]

    # Fallback: locate the ABR baseline folder by name in Drive
    q = (
        "mimeType = 'application/vnd.google-apps.folder' and trashed = false and "
        "(name contains 'ABR' or name contains 'AntiBrainRot' or name contains 'Anti-Brain')"
    )
    res = drive.files().list(q=q, fields="files(id, name)", pageSize=10).execute()
    folders = res.get("files", [])
    return folders[0]["id"] if folders else None


def upsert_file_to_drive(drive, local_path: Path, parent_id: str | None, mimetype: str) -> str:
    query = f"name = '{local_path.name}' and trashed = false"
    if parent_id:
        query += f" and '{parent_id}' in parents"
    existing = drive.files().list(q=query, fields="files(id, name)", pageSize=5).execute().get("files", [])

    media = MediaFileUpload(str(local_path), mimetype=mimetype, chunksize=16 * 1024 * 1024, resumable=True)
    if existing:
        updated = drive.files().update(fileId=existing[0]["id"], media_body=media).execute()
        return updated["id"]

    meta = {"name": local_path.name}
    if parent_id:
        meta["parents"] = [parent_id]
    created = drive.files().create(body=meta, media_body=media, fields="id").execute()
    return created["id"]


def main():
    parser = argparse.ArgumentParser(description="Upload & sync ABR 8-hour static sanctuaries.")
    parser.add_argument("--fs01-publish-at", default="2026-12-07T05:00:00Z", help="ISO-8601 UTC schedule for ABR_FS01")
    parser.add_argument("--ns04-publish-at", default="2026-12-10T18:00:00Z", help="ISO-8601 UTC schedule for ABR_NS04")
    args = parser.parse_args()

    candidates = [
        ("ABR_FS01", Path("manifests/ABR_FS01_manifest.json"), args.fs01_publish_at, True),
        ("ABR_NS04", Path("manifests/ABR_NS04_manifest.json"), args.ns04_publish_at, False),
    ]

    creds = get_credentials()
    youtube = build("youtube", "v3", credentials=creds)
    drive = build("drive", "v3", credentials=creds)

    playlist_id = get_or_create_playlist(youtube, PLAYLIST_TITLE, PLAYLIST_DESCRIPTION)
    drive_parent_id = resolve_drive_parent_folder(drive)

    receipt = {
        "sop_version": "ABR-AG-SOP-v2.1",
        "channel": "@ABR-AntiBrainRot",
        "playlist_title": PLAYLIST_TITLE,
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
            print(f"[{ep_id}] Skipping for now (QC report not ready yet: {qc_path}).")
            receipt["skipped_episodes"].append({"episode_id": ep_id, "reason": "qc_report_not_ready"})
            continue

        verify_sop_qc(qc_path)
        video_id = upload_video_resumable(youtube, manifest, publish_at)
        bind_video_to_playlist(youtube, playlist_id, video_id)

        mp4_path = Path(manifest["assets"]["final_master_mp4"])
        upsert_file_to_drive(drive, mp4_path, drive_parent_id, "video/mp4")
        upsert_file_to_drive(drive, manifest_path, drive_parent_id, "application/json")
        upsert_file_to_drive(drive, qc_path, drive_parent_id, "application/json")

        receipt["synced_episodes"].append({
            "episode_id": ep_id,
            "youtube_url": f"https://youtu.be/{video_id}",
            "privacy_status": "private",
            "publish_at_utc": publish_at,
            "drive_synced": True,
        })

    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT_PATH.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
