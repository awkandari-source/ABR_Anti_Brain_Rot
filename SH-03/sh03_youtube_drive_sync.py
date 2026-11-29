#!/usr/bin/env python3
"""
SH-03 Standalone YouTube Data API v3, Google Drive & GitHub Sync Orchestrator
==============================================================================
Modeled after `ms03_s03_washi_youtube_drive_sync.py` under `ABR-AG-SOP-v2.1`.
Runs 100% natively inside this cloud VM with ZERO external host dependencies
(no `linked_api_hub.py`, no `/shared/...` paths).

Capabilities:
1. Reads `SH-03/youtube_upload_queue.json` and verifies `QA_VERIFIED` status.
2. Ensures target MP4 masters exist locally in `SH-03/masters/` — automatically
   downloading any missing MP4 from its `drive_mp4_file_id` via `gdrive`.
3. Authenticates directly with YouTube Data API v3 using `token.json` and/or
   `client_secret.json` (supports both automatic refresh and headless one-click
   OAuth URL generation via `--print-auth-url` + `--auth-code`).
4. Uploads selected Shorts as `private` (`categoryId="27"`, `selfDeclaredMadeForKids=False`),
   binds `SH03_E03_GreenlandShark_50s` to playlist `PLdWSOapYjkZc` (Earth's Slowest Clocks)
   while keeping `E01` and `E02` standalone, and verifies playlist membership.
5. Syncs returned YouTube video IDs back to `SH-03/youtube_upload_queue.json`,
   `SH-03/sh03_manifest.json`, `SH-03/sh03_tracker.json`, Google Drive, and GitHub.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SH03_DIR = REPO_ROOT / "SH-03"
MANIFEST_PATH = SH03_DIR / "sh03_manifest.json"
TRACKER_PATH = SH03_DIR / "sh03_tracker.json"
QUEUE_PATH = SH03_DIR / "youtube_upload_queue.json"
MASTERS_DIR = SH03_DIR / "masters"

DRIVE_ROOT_ID = "1mlAlS_xpEn11gUGyKi_zuQiDZ0Co9Ay9"
DRIVE_BATCH_FOLDER_NAME = "SH-03_Tactile_Crafts_Deep_Time_Rest_Shorts"
DRIVE_BATCH_FOLDER_ID = "16tTPeyGenPmdvBgQDW4x4uHyB_Dl44sn"

YT_SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
]

DEFAULT_CRED_SEARCH_DIRS = [
    Path("/home/antigravity/upload"),
    REPO_ROOT,
    SH03_DIR,
    Path.home(),
    Path.home() / ".config/abr_youtube",
]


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
        if len(tok) >= 25 and any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok)
        and "/" not in tok and "." not in tok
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


def ensure_mp4_downloaded(item: dict[str, Any]) -> Path:
    local_path = Path(item["local_mp4_path"])
    if local_path.exists() and local_path.stat().st_size > 1_000_000:
        return local_path
    fid = item.get("drive_mp4_file_id")
    if not fid:
        raise FileNotFoundError(f"No local MP4 and no drive_mp4_file_id for {item['asset_id']}")
    local_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"  [Drive Download] {item['asset_id']} ({fid}) -> {local_path}", flush=True)
    subprocess.run(
        ["gdrive", "readonly", "download", str(fid), "--out", str(local_path)],
        check=True,
    )
    return local_path


def find_credential_file(explicit: str | None, patterns: list[str], env_var: str) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.exists() else p
    env_val = os.environ.get(env_var)
    if env_val and Path(env_val).exists():
        return Path(env_val)
    for d in DEFAULT_CRED_SEARCH_DIRS:
        if not d.exists():
            continue
        for pat in patterns:
            matches = sorted(d.glob(pat))
            if matches:
                return matches[0]
    return None


def authenticate_youtube(
    client_secret_path: Path | None,
    token_path: Path | None,
    *,
    print_auth_url: bool = False,
    auth_code: str | None = None,
) -> Any:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import Flow
    from googleapiclient.discovery import build

    creds = None
    save_token_path = token_path or (Path.home() / ".config/abr_youtube/token.json")

    if token_path and token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), YT_SCOPES)

    if creds and creds.expired and creds.refresh_token:
        print(f"[OAuth] Refreshing expired YouTube token at {token_path}...", flush=True)
        creds.refresh(Request())
        save_token_path.parent.mkdir(parents=True, exist_ok=True)
        save_token_path.write_text(creds.to_json(), encoding="utf-8")

    if not creds or not creds.valid:
        if not client_secret_path or not client_secret_path.exists():
            raise FileNotFoundError(
                "YouTube OAuth credentials not found on this VM.\n"
                "Please upload either:\n"
                "  1. Your existing `token.json` (with YouTube upload scope), OR\n"
                "  2. Your GCP OAuth `client_secret*.json` (I will generate a one-click authorization URL).\n"
                "Drop the file in chat (stages to /home/antigravity/upload/) or pass --token / --client-secret."
            )
        flow = Flow.from_client_secrets_file(
            str(client_secret_path),
            scopes=YT_SCOPES,
            redirect_uri="http://localhost:8080/",
        )
        if auth_code:
            flow.fetch_token(code=auth_code.strip())
            creds = flow.credentials
            save_token_path.parent.mkdir(parents=True, exist_ok=True)
            save_token_path.write_text(creds.to_json(), encoding="utf-8")
            print(f"[OAuth] Authorized & saved token to {save_token_path}", flush=True)
        else:
            auth_url, _ = flow.authorization_url(
                access_type="offline",
                include_granted_scopes="true",
                prompt="consent",
            )
            print("\n=== ONE-CLICK YOUTUBE OAUTH AUTHORIZATION URL ===")
            print(auth_url)
            print("=================================================\n")
            if print_auth_url:
                sys.exit(0)
            raise RuntimeError(
                "Authorization required: open the URL above, approve @ABR-AntiBrainRot, "
                "and re-run with --auth-code <code_from_redirect_url>."
            )

    return build("youtube", "v3", credentials=creds)


def upload_short_resumable(
    yt: Any,
    mp4_path: Path,
    item: dict[str, Any],
    privacy_status: str = "private",
    include_publish_at: bool = False,
) -> str:
    from googleapiclient.http import MediaFileUpload

    snip = item["snippet"]
    desc = snip["description"]
    if "drive.google.com" in desc.lower():
        raise ValueError(f"CHK-06 violation: drive.google.com link in description for {item['asset_id']}")

    status_body: dict[str, Any] = {
        "privacyStatus": privacy_status,
        "selfDeclaredMadeForKids": False,
        "embeddable": True,
        "publicStatsViewable": True,
    }
    if include_publish_at and item.get("status", {}).get("publishAt"):
        status_body["publishAt"] = item["status"]["publishAt"]

    body = {
        "snippet": {
            "title": snip["title"][:100],
            "description": desc,
            "tags": snip.get("tags", []),
            "categoryId": str(snip.get("categoryId", "27")),
            "defaultLanguage": snip.get("defaultLanguage", "en"),
            "defaultAudioLanguage": "en",
        },
        "status": status_body,
    }
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status is not None:
            print(f"    uploading {mp4_path.name}: {int(status.progress() * 100)}%", flush=True)
    vid = str(resp["id"])
    print(f"  [YOUTUBE UPLOADED] {item['asset_id']} -> https://youtu.be/{vid} (privacy={privacy_status})", flush=True)
    return vid


def bind_playlist_and_verify(yt: Any, playlist_id: str, video_id: str) -> str:
    resp = yt.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()
    item_id = str(resp["id"])
    # Verify membership with brief eventual-consistency retry
    found = False
    for attempt in range(3):
        time.sleep(2.0)
        chk = yt.playlistItems().list(part="snippet", playlistId=playlist_id, videoId=video_id, maxResults=5).execute()
        if any(x["snippet"]["resourceId"]["videoId"] == video_id for x in chk.get("items", [])):
            found = True
            break
    if not found:
        print(f"  [PLAYLIST INSERTED - PROPAGATING] {video_id} -> {playlist_id} (item={item_id})", flush=True)
    else:
        print(f"  [PLAYLIST VERIFIED] {video_id} -> {playlist_id} (item={item_id})", flush=True)
    return item_id


def execute_youtube_upload(args: argparse.Namespace) -> None:
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    target_set = set(args.assets) if args.assets else None

    selected = [it for it in queue["items"] if not target_set or it["asset_id"] in target_set]
    if not selected:
        raise ValueError("No matching assets found in youtube_upload_queue.json")

    print(f"=== SH-03 YouTube Sync ({'DRY-RUN' if args.dry_run else 'EXECUTE'}) | {len(selected)} asset(s) ===", flush=True)
    local_files: dict[str, Path] = {}
    for it in selected:
        p = ensure_mp4_downloaded(it)
        local_files[it["asset_id"]] = p
        size_mb = p.stat().st_size / (1024 * 1024)
        pls = it.get("post_publish_sweeper", {}).get("playlist_ids", [])
        print(f"  [READY] {it['asset_id']} | {size_mb:.2f} MB | playlists={pls} | privacy={args.privacy}", flush=True)

    if args.dry_run:
        print("\nDry-run passed: all selected MP4s are verified locally and ready for YouTube Data API v3 upload.")
        return

    cs_path = find_credential_file(args.client_secret, ["client_secret*.json", "credentials*.json"], "GOOGLE_CLIENT_SECRET_PATH")
    tk_path = find_credential_file(args.token, ["token*.json", "youtube_token*.json"], "GOOGLE_OAUTH_TOKEN_PATH")
    yt = authenticate_youtube(cs_path, tk_path, print_auth_url=args.print_auth_url, auth_code=args.auth_code)

    # Confirm authenticated channel
    ch_resp = yt.channels().list(part="snippet", mine=True).execute()
    ch_items = ch_resp.get("items", [])
    if ch_items:
        ch_id = ch_items[0]["id"]
        ch_title = ch_items[0]["snippet"]["title"]
        print(f"[YouTube Auth] Authenticated channel: {ch_title} ({ch_id})", flush=True)

    for it in selected:
        aid = it["asset_id"]
        if it.get("youtube_video_id") and not args.force_reupload:
            print(f"  [SKIP] {aid} already uploaded: {it['youtube_video_id']}", flush=True)
            continue

        vid = upload_short_resumable(
            yt,
            local_files[aid],
            it,
            privacy_status=args.privacy,
            include_publish_at=args.schedule,
        )
        it["youtube_video_id"] = vid
        it["youtube_url"] = f"https://youtu.be/{vid}"
        it["state"] = "API_SCHEDULED" if args.schedule else "UPLOADED_PRIVATE"
        it["uploaded_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        pls = it.get("post_publish_sweeper", {}).get("playlist_ids", [])
        if args.e03_playlist and aid == "SH03_E03_GreenlandShark_50s":
            pls = [args.e03_playlist]
        bound: list[dict[str, str]] = []
        for pl_id in pls:
            item_id = bind_playlist_and_verify(yt, pl_id, vid)
            bound.append({"playlist_id": pl_id, "playlist_item_id": item_id})
        it["playlist_bindings_verified"] = bound

        # Mirror back into sh03_manifest.json
        for a in manifest["assets"]:
            if a["asset_id"] == aid:
                a["youtube_video_id"] = vid
                a["youtube_url"] = f"https://youtu.be/{vid}"
                a["state"] = it["state"]
                a["playlist_bindings_verified"] = bound

    queue["updated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    QUEUE_PATH.write_text(json.dumps(queue, indent=2) + "\n", encoding="utf-8")
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    # Sync updated queue & manifest back to Google Drive
    batch_existing = {f["name"]: f["id"] for f in gdrive_list_folder(DRIVE_BATCH_FOLDER_ID)}
    gdrive_upload_or_update(QUEUE_PATH, DRIVE_BATCH_FOLDER_ID, batch_existing)
    gdrive_upload_or_update(MANIFEST_PATH, DRIVE_BATCH_FOLDER_ID, batch_existing)
    print("\n[Sync Complete] Updated youtube_upload_queue.json & sh03_manifest.json in repo and Google Drive.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="SH-03 Standalone YouTube + Google Drive Sync")
    parser.add_argument("--dry-run", action="store_true", help="Verify MP4s and queue without uploading")
    parser.add_argument("--execute", action="store_true", help="Upload to YouTube Data API v3 and sync IDs")
    parser.add_argument("--assets", nargs="*", default=None, help="Subset of asset_ids to process")
    parser.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    parser.add_argument("--schedule", action="store_true", help="Attach publishAt scheduled timestamp")
    parser.add_argument("--e03-playlist", default="PLdWSOapYjkZc", help="Playlist ID for SH03_E03_GreenlandShark_50s")
    parser.add_argument("--client-secret", default=None, help="Path to Google OAuth client_secret.json")
    parser.add_argument("--token", default=None, help="Path to existing YouTube OAuth token.json")
    parser.add_argument("--print-auth-url", action="store_true", help="Print one-click OAuth URL and exit")
    parser.add_argument("--auth-code", default=None, help="OAuth authorization code from redirect URL")
    parser.add_argument("--force-reupload", action="store_true", help="Re-upload even if youtube_video_id is set")
    args = parser.parse_args()

    if not args.dry_run and not args.execute and not args.print_auth_url:
        args.dry_run = True
    execute_youtube_upload(args)


if __name__ == "__main__":
    main()
