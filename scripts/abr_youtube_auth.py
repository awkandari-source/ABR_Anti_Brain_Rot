#!/usr/bin/env python3
"""
ABR Anti-Brain Rot (@ABR-AntiBrainRot) — Unified YouTube Data API v3 OAuth Helper
=================================================================================
Single source of truth for YouTube OAuth 2.0 credentials across all upload and
sync scripts in this repository:
  - Cloud source of truth (private, owner-only): Google Drive folder
    `ABR_Admin_Credentials_Private` (ID: 1Qx-n_Y8w0aQgaeaSrKI_xjaHkZrN1xYb)
  - Exclusive local credential directory (`chmod 700` dir / `chmod 600` files):
    /home/antigravity/.config/abr_youtube/client_secret.json
    /home/antigravity/.config/abr_youtube/token.json

Behavior:
  1. On VM cold start (if local credential files are missing), automatically
     downloads `client_secret.json` and `token.json` from
     `ABR_Admin_Credentials_Private` via the authenticated `gdrive` CLI.
  2. Whenever `token.json` refreshes locally via `google-auth`, automatically
     overwrites `token.json` in-place inside `ABR_Admin_Credentials_Private`
     (via `gdrive mutate update`, preserving file ID & owner-only permissions
     without creating duplicates).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DRIVE_CREDENTIALS_FOLDER_NAME = "ABR_Admin_Credentials_Private"
DRIVE_CREDENTIALS_FOLDER_ID = "1Qx-n_Y8w0aQgaeaSrKI_xjaHkZrN1xYb"

OAUTH_DIR = Path.home() / ".config/abr_youtube"
CLIENT_SECRET_PATH = OAUTH_DIR / "client_secret.json"
TOKEN_PATH = OAUTH_DIR / "token.json"

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
]


def _run_gdrive(args: list[str]) -> str:
    if not shutil.which("gdrive"):
        raise RuntimeError("`gdrive` CLI not found on PATH; cannot sync credentials with Google Drive.")
    proc = subprocess.run(
        ["gdrive", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def find_drive_credentials_folder_id() -> str:
    """Resolve the single private Google Drive credentials folder ID."""
    try:
        out = _run_gdrive(["readonly", "search", "--name-exact", DRIVE_CREDENTIALS_FOLDER_NAME, "--json"])
        items = json.loads(out) if out else []
        for item in items:
            if item.get("mimeType") == "application/vnd.google-apps.folder" and item.get("id"):
                return str(item["id"])
    except Exception:
        pass
    return DRIVE_CREDENTIALS_FOLDER_ID


def _list_drive_credential_files(folder_id: str) -> dict[str, str]:
    out = _run_gdrive(["readonly", "ls", folder_id, "--json"])
    items = json.loads(out) if out else []
    return {str(it["name"]): str(it["id"]) for it in items if it.get("name") and it.get("id")}


def _lock_permissions(path: Path) -> None:
    if path.exists():
        os.chmod(path, 0o600)


def hydrate_credentials_from_drive(*, force: bool = False) -> tuple[Path, Path]:
    """Ensure ~/.config/abr_youtube/{client_secret.json,token.json} exist locally.

    On VM cold start (or when force=True), downloads missing files directly from
    the private `ABR_Admin_Credentials_Private` folder in Google Drive and locks
    permissions to 0600.
    """
    OAUTH_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(OAUTH_DIR, 0o700)

    need_client = force or not CLIENT_SECRET_PATH.exists()
    need_token = force or not TOKEN_PATH.exists()

    if need_client or need_token:
        folder_id = find_drive_credentials_folder_id()
        files = _list_drive_credential_files(folder_id)

        if need_client and "client_secret.json" in files:
            _run_gdrive(["readonly", "download", files["client_secret.json"], "--out", str(CLIENT_SECRET_PATH)])
            _lock_permissions(CLIENT_SECRET_PATH)

        if need_token and "token.json" in files:
            _run_gdrive(["readonly", "download", files["token.json"], "--out", str(TOKEN_PATH)])
            _lock_permissions(TOKEN_PATH)

    _lock_permissions(CLIENT_SECRET_PATH)
    _lock_permissions(TOKEN_PATH)
    return CLIENT_SECRET_PATH, TOKEN_PATH


def sync_token_to_drive(token_path: Path = TOKEN_PATH) -> str:
    """Overwrite token.json in-place inside ABR_Admin_Credentials_Private."""
    if not token_path.exists():
        raise FileNotFoundError(f"Cannot sync missing token file: {token_path}")
    folder_id = find_drive_credentials_folder_id()
    files = _list_drive_credential_files(folder_id)
    if "token.json" in files:
        file_id = files["token.json"]
        _run_gdrive(["mutate", "update", file_id, str(token_path), "--mime-type", "application/json"])
        return file_id
    out = _run_gdrive([
        "mutate",
        "upload",
        str(token_path),
        "--parent",
        folder_id,
        "--mime-type",
        "application/json",
        "--json",
    ])
    parsed = json.loads(out)
    return str(parsed["id"])


def get_youtube_credentials(
    scopes: list[str] | None = None,
    *,
    print_auth_url: bool = False,
    auth_code: str | None = None,
    sync_drive: bool = True,
) -> Any:
    """Load, hydrate, refresh, and (when refreshed) cloud-sync YouTube OAuth credentials."""
    from google.auth.transport.requests import Request  # type: ignore
    from google.oauth2.credentials import Credentials  # type: ignore
    from google_auth_oauthlib.flow import Flow  # type: ignore

    req_scopes = list(scopes or YOUTUBE_SCOPES)
    hydrate_credentials_from_drive(force=False)

    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), req_scopes)

    refreshed_or_created = False
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        refreshed_or_created = True

    if not creds or not creds.valid:
        if not CLIENT_SECRET_PATH.exists():
            raise FileNotFoundError(
                f"Missing OAuth client secret at {CLIENT_SECRET_PATH} and not found in "
                f"Google Drive folder '{DRIVE_CREDENTIALS_FOLDER_NAME}'."
            )
        flow = Flow.from_client_secrets_file(
            str(CLIENT_SECRET_PATH),
            scopes=req_scopes,
            redirect_uri="http://localhost",
        )
        if auth_code:
            flow.fetch_token(code=auth_code.strip())
            creds = flow.credentials
            refreshed_or_created = True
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
                "YouTube OAuth authorization required: open the URL above, approve @ABR-AntiBrainRot, "
                "and re-run with --auth-code <code_from_redirect_url>."
            )

    if refreshed_or_created:
        OAUTH_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(OAUTH_DIR, 0o700)
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        _lock_permissions(TOKEN_PATH)
        if sync_drive and shutil.which("gdrive"):
            sync_token_to_drive(TOKEN_PATH)

    return creds


def get_youtube_service(
    scopes: list[str] | None = None,
    *,
    print_auth_url: bool = False,
    auth_code: str | None = None,
    sync_drive: bool = True,
) -> Any:
    """Return an authenticated YouTube Data API v3 service client."""
    from googleapiclient.discovery import build  # type: ignore

    creds = get_youtube_credentials(
        scopes=scopes,
        print_auth_url=print_auth_url,
        auth_code=auth_code,
        sync_drive=sync_drive,
    )
    return build("youtube", "v3", credentials=creds)


def verify_youtube_channel(yt: Any | None = None) -> dict[str, Any]:
    """Run non-destructive channels.list(part='id,snippet', mine=True) verification."""
    creds = get_youtube_credentials()
    if yt is None:
        from googleapiclient.discovery import build  # type: ignore

        yt = build("youtube", "v3", credentials=creds)

    resp = yt.channels().list(part="id,snippet", mine=True).execute()
    items = resp.get("items", [])
    channel = items[0] if items else {}
    snippet = channel.get("snippet", {})
    return {
        "channel_id": channel.get("id"),
        "title": snippet.get("title"),
        "custom_url": snippet.get("customUrl"),
        "scopes": list(creds.scopes or []),
        "has_refresh_token": bool(creds.refresh_token),
        "valid": bool(creds.valid),
        "expired": bool(creds.expired),
        "expiry_utc": creds.expiry.isoformat() + "Z" if getattr(creds, "expiry", None) else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="ABR Unified YouTube OAuth Helper")
    parser.add_argument("--hydrate", action="store_true", help="Force-download credentials from ABR_Admin_Credentials_Private")
    parser.add_argument("--sync-token", action="store_true", help="Push local token.json in-place to ABR_Admin_Credentials_Private")
    parser.add_argument("--verify", action="store_true", help="Run channels.list(part='id,snippet', mine=True) preflight")
    parser.add_argument("--print-auth-url", action="store_true", help="Print one-click OAuth URL if re-auth is needed")
    parser.add_argument("--auth-code", default=None, help="Exchange authorization code and save/sync token.json")
    args = parser.parse_args()

    if args.hydrate:
        cs, tk = hydrate_credentials_from_drive(force=True)
        print(f"[Hydrated] {cs} & {tk} from {DRIVE_CREDENTIALS_FOLDER_NAME}")

    if args.auth_code or args.print_auth_url:
        get_youtube_credentials(print_auth_url=args.print_auth_url, auth_code=args.auth_code)
        print(f"[Authorized] Saved & synced {TOKEN_PATH}")

    if args.sync_token:
        fid = sync_token_to_drive(TOKEN_PATH)
        print(f"[Synced] token.json -> Drive file ID {fid}")

    if args.verify or not any([args.hydrate, args.sync_token, args.print_auth_url, args.auth_code]):
        info = verify_youtube_channel()
        print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
