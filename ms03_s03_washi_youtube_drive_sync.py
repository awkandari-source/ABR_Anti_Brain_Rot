#!/usr/bin/env python3
"""
MS-03 Season 3 (Ch. 1–4) + ABR_SH_Washi_45s
Standalone YouTube Data API v3, Google Drive & GitHub Sync Orchestrator
===============================================================================
Modeled after `MS-11/ms11_youtube_drive_sync.py` under `ABR-AG-SOP-v2.1`.

Capabilities:
1. Authenticates with Google Drive v3 and YouTube Data API v3 using local OAuth
   credentials (`client_secret.json` / `token.json`).
2. Downloads the 4 MS-03 Season 3 `.mp4` masters, 4 `1280x720` `.jpg` thumbnails,
   and manifests from Google Drive (`History in Seconds /
   MS03_S03_Reclaiming_The_Developing_Mind_Season3_2Hr_Masterclass`), plus
   `ABR_SH_Washi_45s_FINAL.mp4`, `ABR_SH_Washi_45s_Manifest.json`,
   `metadata.json`, and `pinned_comment.txt` from
   `History in Seconds / 01 Baseline / ABR_SH_Washi_45s`.
3. Enforces `SOP-03` (`CHK-01`..`CHK-07`) verification and `CHK-05` public
   metadata hygiene (strips any `drive.google.com` URLs or local filesystem
   paths, verifies zero-music disclosure, includes peer-reviewed citations and
   the Parent Reset Kit storefront `https://awkandari-source.github.io/ABR_Anti_Brain_Rot/`).
4. Enforces `QuotaLedger` (`9,200`-unit PT daily soft cap) and uploads all 5
   videos as `private` with `selfDeclaredMadeForKids=False`, `categoryId="27"`,
   `defaultLanguage="en"`, custom thumbnails (MS03_S03_E01..E04), playlist
   bindings, and override `publishAt` UTC timestamps.
5. Updates JSON manifests (`state: "API_SCHEDULED"`), `INDEX_Tracker.json`,
   `ABR_Anti_Brain_Rot_Index.md`, and `ABR_Anti_Brain_Rot_Videos_Index.csv`,
   saves an execution receipt (`MS03_S03_Washi_Execution_Receipt.json`), and
   syncs updated metadata/index files back to Google Drive and GitHub.

Usage:
    python3 ms03_s03_washi_youtube_drive_sync.py --dry-run
    python3 ms03_s03_washi_youtube_drive_sync.py --execute \
        --client-secret /path/to/client_secret.json \
        --token /path/to/token.json
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants & Canonical Identifiers
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent
STUDIO_DIR = Path("/shared/user/.gemini/raw_video_studio")
DEFAULT_WORK_DIR = REPO_ROOT / "staging_ms03_s03_washi"

INDEX_MD_PATH = REPO_ROOT / "ABR_Anti_Brain_Rot_Index.md"
INDEX_TRACKER_PATH = REPO_ROOT / "INDEX_Tracker.json"
INDEX_CSV_PATH = REPO_ROOT / "ABR_Anti_Brain_Rot_Videos_Index.csv"
RECEIPT_PATH = REPO_ROOT / "MS03_S03_Washi_Execution_Receipt.json"
SWEEPER_QUEUE_PATH = REPO_ROOT / "ms03_s03_washi_sweeper_queue.json"

DRIVE_ROOT_ID = "1mlAlS_xpEn11gUGyKi_zuQiDZ0Co9Ay9"
DRIVE_MS03_S03_FOLDER_ID = "1_7Ro0KVFCeVN7G6s9IST0j3r4b5xN4l6"
DRIVE_WASHI_FOLDER_ID = "1lsikXtbn4xi4KRboW86VpQefEwMqsfs5"

PARENT_KIT_URL = "https://awkandari-source.github.io/ABR_Anti_Brain_Rot/"
BRAIN_SCIENCE_PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLSpo6LDB5RsE"
SLEEP_SANCTUARY_PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLO3jEEgHm_Iw"
SHORTS_PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLUt7V0-ta200"

OAUTH_SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
]

QUOTA_DAILY_CAP = 10_000
QUOTA_SOFT_CAP = 9_200
QUOTA_COST_VIDEO_UPLOAD = 1_600
QUOTA_COST_THUMBNAIL_SET = 50
QUOTA_COST_PLAYLIST_INSERT = 50

ZERO_MUSIC_DISCLOSURE = (
    "Zero music — human voice and natural organic environmental foley only (0% background music)."
)

# Regex patterns stripped from any public YouTube title, description, or comment (CHK-05)
FORBIDDEN_DRIVE_URL_RE = re.compile(r"https?://(?:drive|docs)\.google\.com/\S+", re.IGNORECASE)
FORBIDDEN_LOCAL_PATH_RE = re.compile(
    r"(?:(?:/shared/|/home/|/tmp/|/Users/|/var/|file://)[^\s)\"']+|[A-Za-z]:\\[^\s)\"']+)"
)


@dataclass(frozen=True)
class AssetSpec:
    asset_id: str
    folder_id: str
    video_filename: str
    video_drive_id: str
    thumbnail_filename: str | None
    thumbnail_drive_id: str | None
    manifest_filename: str
    manifest_drive_id: str
    publish_at_utc: str
    playlist_ids: tuple[str, ...]
    format_type: str
    extra_files: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    tags: tuple[str, ...] = field(default_factory=tuple)
    citations: tuple[str, ...] = field(default_factory=tuple)
    chapters: tuple[str, ...] = field(default_factory=tuple)
    premise: str = ""
    pinned_comment_default: str = ""


TARGET_ASSETS: tuple[AssetSpec, ...] = (
    AssetSpec(
        asset_id="ABR_SH_Washi_45s",
        folder_id=DRIVE_WASHI_FOLDER_ID,
        video_filename="ABR_SH_Washi_45s_FINAL.mp4",
        video_drive_id="1xcP0OpUe3nKdxnUZ5NfqMAKnXsvHg6ej",
        thumbnail_filename=None,
        thumbnail_drive_id=None,
        manifest_filename="ABR_SH_Washi_45s_Manifest.json",
        manifest_drive_id="1XvdSOSpGUZqCC6c2gcSnuZ3yWwu4C8qa",
        publish_at_utc="2026-12-31T15:00:00Z",
        playlist_ids=("PLY-xpre4jtzU", "PLUt7V0-ta200"),
        format_type="9:16_YOUTUBE_SHORT",
        extra_files=(
            ("metadata.json", "1haxbtBXje6Mf8fyZnDFFqaWGR0kSXP_g"),
            ("pinned_comment.txt", "13nZZB0diB3puwc6K3-kOJwb8OGZ1nH56"),
        ),
        tags=(
            "JapaneseWashi",
            "AttentionRestoration",
            "SoftFascination",
            "SlowCraft",
            "AntiBrainRot",
            "LowStimulation",
            "ZeroMusic",
            "Shorts",
        ),
        citations=(
            "Kaplan, R. & Kaplan, S. (1989). The Experience of Nature: A Psychological Perspective (Attention Restoration Theory).",
            "NIH / PubMed Central — Human Attention Restoration, Flow, and Creativity: https://pmc.ncbi.nlm.nih.gov/articles/PMC11050943/",
            "The Japanese Paper Place — Traditional Washi Papermaking (Kozo, Rokubu-Heguri, Tororo-Aoi): https://www.japanesepaperplace.com/papermaking-in-japan/",
        ),
    ),
    AssetSpec(
        asset_id="MS03_S03_E01",
        folder_id=DRIVE_MS03_S03_FOLDER_ID,
        video_filename="MS03_S03_E01_15m_Master.mp4",
        video_drive_id="12GVKdfj5dYGYU8bQUdw2EpdVG45k4JDo",
        thumbnail_filename="MS03_S03_E01_Thumbnail_1280x720.jpg",
        thumbnail_drive_id="16R9P7LSInR--9PEDYcDZ460aNIoIi7VT",
        manifest_filename="MS03_S03_E01_Manifest.json",
        manifest_drive_id="1lbMowtS0Zmo0F9vr-yNOx-rGkevV41Ih",
        publish_at_utc="2027-01-02T15:00:00Z",
        playlist_ids=("PLSpo6LDB5RsE",),
        format_type="16:9_LONG_FORM_15M",
        tags=(
            "AntiBrainRot",
            "ReclaimingTheDevelopingMind",
            "CognitiveOffloading",
            "WorkingMemory",
            "PediatricNeuroscience",
            "ZeroMusic",
            "LowStimulation",
            "ParentScience",
        ),
        premise=(
            "How constant algorithmic lookup and external digital memory reshape working memory "
            "and prefrontal consolidation in developing minds—and calm, screen-free habits that "
            "restore active recall."
        ),
        citations=(
            "Risko, E. F., & Gilbert, S. J. (2016). Cognitive Offloading. Trends in Cognitive Sciences, 20(9), 676–688.",
            "Sparrow, B., Liu, J., & Wegner, D. M. (2011). Google Effects on Memory: Cognitive Consequences of Having Information at Our Fingertips. Science, 333(6043), 776–778.",
            "Ward, A. F., Duke, K., Gneezy, A., & Bos, M. W. (2017). Brain Drain: The Mere Presence of One's Own Smartphone Reduces Available Cognitive Capacity. Journal of the Association for Consumer Research, 2(2), 140–154.",
        ),
        chapters=(
            "00:00 Quiet Introduction & The External Memory Trap",
            "03:30 Working Memory Architecture & Prefrontal Load",
            "08:00 Cognitive Offloading vs. Retrieval Practice",
            "12:00 Calm Family Protocols for Active Recall",
        ),
        pinned_comment_default=(
            "Which daily habit in your home gets offloaded to a screen first—directions, reminders, "
            "or quick facts—and what happens when you pause to recall it together first?\n\n"
            "Peer-reviewed references:\n"
            "- Risko & Gilbert (2016), Trends in Cognitive Sciences\n"
            "- Sparrow, Liu & Wegner (2011), Science\n"
            "- Ward et al. (2017), Journal of the Association for Consumer Research\n\n"
            f"Free Printable Parent Reset Kit: {PARENT_KIT_URL}"
        ),
    ),
    AssetSpec(
        asset_id="MS03_S03_E02",
        folder_id=DRIVE_MS03_S03_FOLDER_ID,
        video_filename="MS03_S03_E02_15m_Master.mp4",
        video_drive_id="115R-xjw9LC1g_CTHG-y2hpHfXsmr_KTT",
        thumbnail_filename="MS03_S03_E02_Thumbnail_1280x720.jpg",
        thumbnail_drive_id="1AsqaDPI9utT1YBErTvqOovHJs1oMZNqU",
        manifest_filename="MS03_S03_E02_Manifest.json",
        manifest_drive_id="1LhYFkSeFZ2ouQEW0YOuUNvmM4gkrPzNC",
        publish_at_utc="2027-01-09T15:00:00Z",
        playlist_ids=("PLSpo6LDB5RsE",),
        format_type="16:9_LONG_FORM_15M",
        tags=(
            "AntiBrainRot",
            "ReclaimingTheDevelopingMind",
            "AcousticEcology",
            "ClassroomNoise",
            "DevelopingHippocampus",
            "PediatricNeuroscience",
            "ZeroMusic",
            "LowStimulation",
        ),
        premise=(
            "How chronic background noise, overlapping media audio, and harsh classroom acoustics "
            "elevate cortisol and tax the developing hippocampus—and how quiet acoustic sanctuaries "
            "protect reading comprehension and memory."
        ),
        citations=(
            "Stansfeld, S. A., et al. (2005). Aircraft and road traffic noise and children's cognition and health: a cross-national study (RANCH). The Lancet, 365(9475), 1942–1949.",
            "Klatte, M., Bergström, K., & Lachmann, T. (2013). Does noise affect learning? A short review on noise effects on cognitive performance in children. Frontiers in Psychology, 4, 578.",
            "Kraus, N., & White-Schwoch, T. (2015). Unraveling the Biology of Auditory Learning: A Cognitive-Sensorimotor-Reward Framework. Trends in Cognitive Sciences, 19(11), 642–654.",
        ),
        chapters=(
            "00:00 Quiet Introduction & The Invisible Acoustic Load",
            "03:45 Auditory Processing, Cortisol & Hippocampal Encoding",
            "08:15 Classroom Reverberation & Background Media Interference",
            "12:15 Designing a Calm Acoustic Sanctuary at Home",
        ),
        pinned_comment_default=(
            "Have you noticed a difference in your child's focus or mood when background TV/music "
            "is turned completely off during homework or play?\n\n"
            "Peer-reviewed references:\n"
            "- Stansfeld et al. (2005), The Lancet (RANCH Study)\n"
            "- Klatte, Bergström & Lachmann (2013), Frontiers in Psychology\n"
            "- Kraus & White-Schwoch (2015), Trends in Cognitive Sciences\n\n"
            f"Free Printable Parent Reset Kit: {PARENT_KIT_URL}"
        ),
    ),
    AssetSpec(
        asset_id="MS03_S03_E03",
        folder_id=DRIVE_MS03_S03_FOLDER_ID,
        video_filename="MS03_S03_E03_15m_Master.mp4",
        video_drive_id="1tMP4vjxrFhcGh7pK1NG0S_28sMiWbHqu",
        thumbnail_filename="MS03_S03_E03_Thumbnail_1280x720.jpg",
        thumbnail_drive_id="1TMbbcxSeZEMksRW8SYGLEJyppJIz3dRu",
        manifest_filename="MS03_S03_E03_Manifest.json",
        manifest_drive_id="13RMQ9_jDPSJUEB1vcOYJtvkuNLMJox7A",
        publish_at_utc="2027-01-16T15:00:00Z",
        playlist_ids=("PLSpo6LDB5RsE",),
        format_type="16:9_LONG_FORM_15M",
        tags=(
            "AntiBrainRot",
            "ReclaimingTheDevelopingMind",
            "IntrinsicMotivation",
            "Gamification",
            "DopamineLoop",
            "PediatricNeuroscience",
            "ZeroMusic",
            "LowStimulation",
        ),
        premise=(
            "Why variable-ratio streaks, digital badges, and leaderboard loops crowd out intrinsic "
            "curiosity via the overjustification effect—and how unhurried, self-directed exploration "
            "rebuilds durable motivation."
        ),
        citations=(
            "Deci, E. L., Koestner, R., & Ryan, R. M. (1999). A meta-analytic review of experiments examining the effects of extrinsic rewards on intrinsic motivation. Psychological Bulletin, 125(6), 627–668.",
            "Lepper, M. R., Greene, D., & Nisbett, R. E. (1973). Undermining children's intrinsic interest with extrinsic reward: A test of the 'overjustification' hypothesis. Journal of Personality and Social Psychology, 28(1), 129–137.",
            "Gruber, M. J., Gelman, B. D., & Ranganath, C. (2014). States of Curiosity Modulate Hippocampus-Dependent Learning via the Dopaminergic Circuit. Neuron, 84(2), 486–496.",
        ),
        chapters=(
            "00:00 Quiet Introduction & The Streak Anxiety Loop",
            "03:30 Extrinsic Rewards & The Overjustification Effect",
            "08:00 Curiosity-Driven Dopamine vs. Gamified Conditioning",
            "12:00 Protecting Unstructured Curiosity at Home",
        ),
        pinned_comment_default=(
            "What is one activity your child lost interest in once points, streaks, or screen "
            "rewards were attached to it—and how did curiosity return?\n\n"
            "Peer-reviewed references:\n"
            "- Deci, Koestner & Ryan (1999), Psychological Bulletin\n"
            "- Lepper, Greene & Nisbett (1973), JPSP\n"
            "- Gruber, Gelman & Ranganath (2014), Neuron\n\n"
            f"Free Printable Parent Reset Kit: {PARENT_KIT_URL}"
        ),
    ),
    AssetSpec(
        asset_id="MS03_S03_E04",
        folder_id=DRIVE_MS03_S03_FOLDER_ID,
        video_filename="MS03_S03_E04_15m_Master.mp4",
        video_drive_id="14N9Pz2wJZMA-wol9pjrrea0d0Zi2RDk4",
        thumbnail_filename="MS03_S03_E04_Thumbnail_1280x720.jpg",
        thumbnail_drive_id="1JoYjrCS3EIprCHk-GJRG0ywnuh-GMrtB",
        manifest_filename="MS03_S03_E04_Manifest.json",
        manifest_drive_id="11dSZGznVskP_dClUv84_MBJMaqPhhQWo",
        publish_at_utc="2027-01-23T15:00:00Z",
        playlist_ids=("PLSpo6LDB5RsE",),
        format_type="16:9_LONG_FORM_15M",
        tags=(
            "AntiBrainRot",
            "ReclaimingTheDevelopingMind",
            "Handwriting",
            "GenerativeEncoding",
            "DeepLearning",
            "PediatricNeuroscience",
            "ZeroMusic",
            "LowStimulation",
        ),
        premise=(
            "How cursive and print handwriting, margin sketching, and generative summarization "
            "activate wide sensorimotor and parietal-central EEG networks far beyond passive "
            "typing—strengthening deep conceptual retention."
        ),
        citations=(
            "Van der Weel, F. R., & Van der Meer, A. L. H. (2024). Handwriting but not typewriting leads to widespread brain connectivity: a high-density EEG study with implications for the classroom. Frontiers in Psychology, 14, 1219945.",
            "Mueller, P. A., & Oppenheimer, D. M. (2014). The Pen Is Mightier Than the Keyboard: Advantages of Longhand Over Laptop Note Taking. Psychological Science, 25(6), 1159–1168.",
            "Wammes, J. D., Meade, M. E., & Fernandes, M. A. (2016). The drawing effect: Evidence for reliable and robust memory benefits in free recall. Quarterly Journal of Experimental Psychology, 69(9), 1752–1776.",
        ),
        chapters=(
            "00:00 Quiet Introduction & The Friction of Ink on Paper",
            "03:45 High-Density EEG Connectivity During Handwriting",
            "08:15 Generative Summarization & The Drawing Effect",
            "12:15 Bringing Paper Notebooks Back Into Daily Learning",
        ),
        pinned_comment_default=(
            "Do you or your children retain ideas better when sketching diagrams and writing "
            "longhand notes on paper instead of typing?\n\n"
            "Peer-reviewed references:\n"
            "- Van der Weel & Van der Meer (2024), Frontiers in Psychology\n"
            "- Mueller & Oppenheimer (2014), Psychological Science\n"
            "- Wammes, Meade & Fernandes (2016), Quarterly Journal of Experimental Psychology\n\n"
            f"Free Printable Parent Reset Kit: {PARENT_KIT_URL}"
        ),
    ),
)


# ---------------------------------------------------------------------------
# OAuth2 Authentication (Google Drive v3 + YouTube Data API v3)
# ---------------------------------------------------------------------------

YT_ONLY_SCOPES = [
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.upload",
]


def get_google_credentials(
    client_secret_path: Path,
    token_path: Path,
    use_gdrive_cli: bool = False,
) -> tuple[Any, bool]:
    """Authenticate using local OAuth credentials (`client_secret.json` / `token.json`).

    Returns `(creds, using_gdrive_cli)`. If `token.json` has YouTube scopes and
    `gdrive` CLI is available on PATH (or `--use-gdrive-cli` is set), Drive ops
    automatically use the authenticated `gdrive` CLI while YouTube ops use OAuth.
    """
    from google.auth.transport.requests import Request  # type: ignore
    from google.oauth2.credentials import Credentials  # type: ignore
    from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore

    gdrive_available = shutil.which("gdrive") is not None
    req_scopes = YT_ONLY_SCOPES if use_gdrive_cli else OAUTH_SCOPES

    creds = None
    if token_path.exists():
        raw_creds = Credentials.from_authorized_user_file(str(token_path))
        if raw_creds.has_scopes(OAUTH_SCOPES) and not use_gdrive_cli:
            creds = raw_creds
            using_cli = False
        elif raw_creds.has_scopes(YT_ONLY_SCOPES) and gdrive_available:
            creds = raw_creds
            using_cli = True
        else:
            print("[OAuth] Existing token is missing required scopes; re-authorizing...")
            creds = None
            using_cli = use_gdrive_cli
    else:
        using_cli = use_gdrive_cli

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print(f"[OAuth] Refreshing expired token at {token_path}...")
            creds.refresh(Request())
        else:
            if not client_secret_path.exists():
                raise FileNotFoundError(
                    f"OAuth client secret file not found: {client_secret_path}. "
                    "Pass --client-secret /path/to/client_secret.json or set GOOGLE_CLIENT_SECRET_PATH."
                )
            print(f"[OAuth] Running local OAuth flow using {client_secret_path}...")
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), req_scopes)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        print(f"[OAuth] Saved refreshed credentials to {token_path}")

    return creds, using_cli


def build_google_services(
    client_secret_path: Path,
    token_path: Path,
    use_gdrive_cli: bool = False,
) -> tuple[Any, Any]:
    from googleapiclient.discovery import build  # type: ignore

    creds, using_cli = get_google_credentials(client_secret_path, token_path, use_gdrive_cli=use_gdrive_cli)
    drive = None if using_cli else build("drive", "v3", credentials=creds)
    if using_cli:
        print("[Drive] Using authenticated `gdrive` CLI backend.")
    youtube = build("youtube", "v3", credentials=creds)
    return drive, youtube


# ---------------------------------------------------------------------------
# Google Drive v3 / gdrive CLI Download & Upload Helpers
# ---------------------------------------------------------------------------

def drive_list_folder_map(drive: Any, folder_id: str) -> dict[str, str]:
    """Return {filename: file_id} for non-trashed items in a Drive folder."""
    if drive is None:
        res = subprocess.run(
            ["gdrive", "readonly", "ls", folder_id, "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        items = json.loads(res.stdout) if res.stdout.strip() else []
        return {item["name"]: item["id"] for item in items}

    result: dict[str, str] = {}
    page_token: str | None = None
    while True:
        resp = drive.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="nextPageToken, files(id, name, size)",
            pageSize=200,
            pageToken=page_token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        for item in resp.get("files", []):
            result[item["name"]] = item["id"]
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return result


def drive_download_file(
    drive: Any,
    file_id: str,
    dest_path: Path,
    force: bool = False,
) -> Path:
    """Download a binary or text file from Google Drive."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    if drive is None:
        if not force and dest_path.exists() and dest_path.stat().st_size > 0:
            print(f"  [DRIVE CACHED] {dest_path.name} ({dest_path.stat().st_size:,} bytes)")
            return dest_path
        subprocess.run(
            ["gdrive", "readonly", "download", file_id, "--out", str(dest_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        print(f"  [DRIVE DOWNLOADED] {dest_path.name} ({dest_path.stat().st_size:,} bytes)")
        return dest_path

    from googleapiclient.http import MediaIoBaseDownload  # type: ignore

    meta = drive.files().get(
        fileId=file_id,
        fields="id, name, size",
        supportsAllDrives=True,
    ).execute()
    expected_size = int(meta.get("size", 0))

    if not force and dest_path.exists() and expected_size > 0 and dest_path.stat().st_size == expected_size:
        print(f"  [DRIVE CACHED] {dest_path.name} ({expected_size:,} bytes)")
        return dest_path

    request = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    with io.FileIO(str(tmp_path), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=16 * 1024 * 1024)
        done = False
        last_pct = -1
        while not done:
            status, done = downloader.next_chunk()
            if status is not None:
                pct = int(status.progress() * 100)
                if pct >= last_pct + 25:
                    print(f"    downloading {dest_path.name}: {pct}%")
                    last_pct = pct
    tmp_path.replace(dest_path)
    print(f"  [DRIVE DOWNLOADED] {dest_path.name} ({dest_path.stat().st_size:,} bytes)")
    return dest_path


def drive_upload_or_update(
    drive: Any,
    local_path: Path,
    folder_id: str,
    existing_map: dict[str, str],
    mime_type: str | None = None,
) -> str:
    """Upload a file to Google Drive or update it in place if the filename exists."""
    name = local_path.name
    if drive is None:
        if name in existing_map:
            fid = existing_map[name]
            subprocess.run(
                ["gdrive", "mutate", "update", fid, str(local_path)],
                check=True,
                capture_output=True,
                text=True,
            )
            print(f"  [DRIVE UPDATED] {name} -> {fid}")
            return fid
        res = subprocess.run(
            ["gdrive", "mutate", "upload", str(local_path), "--parent", folder_id, "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        fid = ""
        try:
            fid = json.loads(res.stdout).get("id", "")
        except Exception:
            m = re.search(r"ID:\s*([A-Za-z0-9_-]+)", res.stdout)
            if m:
                fid = m.group(1)
        if not fid:
            fid = drive_list_folder_map(None, folder_id).get(name, "")
        existing_map[name] = fid
        print(f"  [DRIVE UPLOADED] {name} -> {fid}")
        return fid

    from googleapiclient.http import MediaFileUpload  # type: ignore

    if mime_type is None:
        ext = local_path.suffix.lower()
        mime_type = {
            ".json": "application/json",
            ".md": "text/markdown",
            ".csv": "text/csv",
            ".txt": "text/plain",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".mp4": "video/mp4",
        }.get(ext, "application/octet-stream")

    media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=True)
    if name in existing_map:
        fid = existing_map[name]
        drive.files().update(
            fileId=fid,
            media_body=media,
            supportsAllDrives=True,
        ).execute()
        print(f"  [DRIVE UPDATED] {name} -> {fid}")
        return fid

    resp = drive.files().create(
        body={"name": name, "parents": [folder_id]},
        media_body=media,
        fields="id",
        supportsAllDrives=True,
    ).execute()
    fid = resp["id"]
    existing_map[name] = fid
    print(f"  [DRIVE UPLOADED] {name} -> {fid}")
    return fid


def download_all_assets(drive: Any, work_dir: Path, force: bool = False) -> dict[str, dict[str, Path]]:
    """Download all 5 target asset bundles from Google Drive into `work_dir`."""
    print(f"[Drive Download] Staging 5 target asset bundles into {work_dir}...")
    folder_maps = {
        DRIVE_MS03_S03_FOLDER_ID: drive_list_folder_map(drive, DRIVE_MS03_S03_FOLDER_ID),
        DRIVE_WASHI_FOLDER_ID: drive_list_folder_map(drive, DRIVE_WASHI_FOLDER_ID),
    }

    staged: dict[str, dict[str, Path]] = {}
    for spec in TARGET_ASSETS:
        asset_dir = work_dir / spec.asset_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        fmap = folder_maps[spec.folder_id]
        entry: dict[str, Path] = {}

        vid_id = fmap.get(spec.video_filename, spec.video_drive_id)
        entry["video"] = drive_download_file(drive, vid_id, asset_dir / spec.video_filename, force=force)

        if spec.thumbnail_filename and spec.thumbnail_drive_id:
            th_id = fmap.get(spec.thumbnail_filename, spec.thumbnail_drive_id)
            entry["thumbnail"] = drive_download_file(
                drive, th_id, asset_dir / spec.thumbnail_filename, force=force
            )

        mf_id = fmap.get(spec.manifest_filename, spec.manifest_drive_id)
        entry["manifest"] = drive_download_file(
            drive, mf_id, asset_dir / spec.manifest_filename, force=force
        )

        for extra_name, fallback_id in spec.extra_files:
            ex_id = fmap.get(extra_name, fallback_id)
            entry[extra_name] = drive_download_file(drive, ex_id, asset_dir / extra_name, force=force)

        staged[spec.asset_id] = entry
    return staged


# ---------------------------------------------------------------------------
# SOP-03 Verification & CHK-05 Public Metadata Hygiene
# ---------------------------------------------------------------------------

def verify_sop03_manifest(manifest: dict[str, Any], asset_id: str) -> None:
    """Assert that the manifest is QA_VERIFIED (or already API_SCHEDULED) and passes CHK-01..CHK-07."""
    state = manifest.get("state")
    if state not in {"QA_VERIFIED", "API_SCHEDULED"}:
        raise ValueError(f"{asset_id}: unexpected manifest state '{state}' (expected QA_VERIFIED)")
    sop = manifest.get("sop03_verification", {})
    required_checks = [f"CHK-0{i}" for i in range(1, 8)]
    failed = [chk for chk in required_checks if not (isinstance(sop.get(chk), dict) and sop[chk].get("pass") is True)]
    if failed:
        raise ValueError(f"{asset_id}: failed SOP-03 verification checks: {failed}")


def sanitize_public_text(text: str) -> str:
    """Strip any Google Drive URLs and local filesystem paths per CHK-05."""
    cleaned = FORBIDDEN_DRIVE_URL_RE.sub("", text)
    cleaned = FORBIDDEN_LOCAL_PATH_RE.sub("", cleaned)
    # Collapse excess spaces/blank lines left behind by stripping
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def safe_youtube_title(title: str) -> str:
    """Enforce CHK-05 hygiene and YouTube's strict 100-character title cap."""
    title = sanitize_public_text(title)
    if len(title) <= 100:
        return title
    for suffix in (" (Zero Music)", " | Reclaiming the Developing Mind"):
        if suffix in title:
            candidate = title.replace(suffix, "")
            if len(candidate) <= 100:
                return candidate.rstrip(" —-|:")
    return title[:100].rstrip(" —-|:")


def enforce_chk05_description(desc: str, asset_id: str) -> str:
    """Enforce CHK-05 hygiene: zero Drive/local paths, zero-music disclosure, storefront link, < 4,900 bytes."""
    cleaned = sanitize_public_text(desc)

    if not re.search(r"zero[- ]music|0%\s*(?:background\s*)?music|no\s+background\s+music", cleaned, re.IGNORECASE):
        cleaned = f"{cleaned}\n\n{ZERO_MUSIC_DISCLOSURE}"

    if PARENT_KIT_URL not in cleaned:
        cleaned = f"{cleaned}\n\nPrintable Parent Reset Kit & Screen-Free Guides: {PARENT_KIT_URL}"

    # Final hard assertions
    if "drive.google.com" in cleaned.lower() or "docs.google.com" in cleaned.lower():
        raise ValueError(f"{asset_id}: forbidden Google Drive URL remained in description after sanitization")
    if FORBIDDEN_LOCAL_PATH_RE.search(cleaned):
        raise ValueError(f"{asset_id}: forbidden local filesystem path remained in description after sanitization")
    if len(cleaned.encode("utf-8")) >= 4900:
        raise ValueError(
            f"{asset_id}: description exceeds 4,900 UTF-8 bytes ({len(cleaned.encode('utf-8'))} bytes)"
        )
    return cleaned


def build_asset_payload(
    spec: AssetSpec,
    manifest: dict[str, Any],
    washi_metadata: dict[str, Any] | None = None,
    washi_pinned_comment: str | None = None,
) -> dict[str, Any]:
    """Build CHK-05-verified title, description, tags, and pinned comment for an asset."""
    if spec.asset_id == "ABR_SH_Washi_45s" and washi_metadata:
        raw_title = washi_metadata.get("title") or manifest.get("title", "")
        base_desc = washi_metadata.get("description", "")
        # Insert storefront + citations block cleanly before hashtags if present
        funnel_block = (
            f"Printable Parent Reset Kit & Screen-Free Guides: {PARENT_KIT_URL}\n"
            f"More Evidence-Based Media & Sleep Shorts: {SHORTS_PLAYLIST_URL}\n\n"
            "Peer-Reviewed & Primary Sources:\n"
            + "\n".join(f"- {c}" for c in spec.citations)
        )
        if PARENT_KIT_URL not in base_desc:
            base_desc = f"{base_desc.rstrip()}\n\n{funnel_block}"
        description = enforce_chk05_description(base_desc, spec.asset_id)
        tags = list(washi_metadata.get("tags") or spec.tags)
        pinned_comment = sanitize_public_text(washi_pinned_comment or "")
        if PARENT_KIT_URL not in pinned_comment:
            pinned_comment = f"{pinned_comment}\n\nFree Printable Parent Reset Kit: {PARENT_KIT_URL}".strip()
    else:
        raw_title = manifest.get("title", "")
        lines = [
            spec.premise,
            "",
            ZERO_MUSIC_DISCLOSURE,
            "",
            f"Printable Parent Reset Kit & Screen-Free Guides: {PARENT_KIT_URL}",
            f"Full Pediatric Brain Science Series: {BRAIN_SCIENCE_PLAYLIST_URL}",
            f"3-Hour Neuro-Acoustic Sleep Sanctuaries: {SLEEP_SANCTUARY_PLAYLIST_URL}",
            "",
            "Peer-Reviewed Scientific Citations:",
            *[f"- {c}" for c in spec.citations],
            "",
            "Chapters:",
            *spec.chapters,
            "",
            "#AntiBrainRot #PediatricNeuroscience #ZeroMusic #LowStimulation #ReclaimingTheDevelopingMind",
        ]
        description = enforce_chk05_description("\n".join(lines), spec.asset_id)
        tags = list(spec.tags)
        pinned_comment = sanitize_public_text(spec.pinned_comment_default)

    return {
        "asset_id": spec.asset_id,
        "title": safe_youtube_title(raw_title),
        "description": description,
        "tags": tags[:30],
        "pinned_comment": pinned_comment,
        "publish_at_utc": spec.publish_at_utc,
        "playlist_ids": list(spec.playlist_ids),
    }


# ---------------------------------------------------------------------------
# QuotaLedger Guard (9,200 PT Soft Cap)
# ---------------------------------------------------------------------------

class QuotaGuard:
    def __init__(self, ledger_path: Path | None) -> None:
        self.ledger_path = ledger_path
        self.units_used = 0
        self.data: dict[str, Any] = {}
        if ledger_path and ledger_path.exists():
            try:
                self.data = json.loads(ledger_path.read_text(encoding="utf-8"))
                self.units_used = int(self.data.get("units_used", self.data.get("daily_units_used", 0)))
            except Exception as exc:
                print(f"[QuotaGuard] Warning: could not parse {ledger_path}: {exc}")

    @property
    def remaining(self) -> int:
        return max(0, QUOTA_SOFT_CAP - self.units_used)

    def can_afford(self, cost: int) -> bool:
        return (self.units_used + cost) <= QUOTA_SOFT_CAP

    def charge(self, cost: int, action: str) -> None:
        self.units_used += cost
        if self.ledger_path and self.ledger_path.exists():
            self.data["units_used"] = self.units_used
            self.data["units_remaining"] = self.remaining
            self.data["last_action"] = action
            self.data["updated_utc"] = datetime.now(timezone.utc).isoformat()
            self.ledger_path.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# YouTube Data API v3 Upload, Thumbnail & Playlist Binding
# ---------------------------------------------------------------------------

def upload_video_resumable(
    yt: Any,
    mp4_path: Path,
    payload: dict[str, Any],
) -> str:
    from googleapiclient.http import MediaFileUpload  # type: ignore

    body = {
        "snippet": {
            "title": payload["title"],
            "description": payload["description"],
            "tags": payload["tags"],
            "categoryId": "27",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": payload["publish_at_utc"],
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
            "publicStatsViewable": True,
        },
    }
    media = MediaFileUpload(str(mp4_path), mimetype="video/mp4", chunksize=16 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    last_pct = -1
    while resp is None:
        status, resp = req.next_chunk()
        if status is not None:
            pct = int(status.progress() * 100)
            if pct >= last_pct + 20:
                print(f"    uploading {mp4_path.name}: {pct}%")
                last_pct = pct
    vid = resp["id"]
    print(
        f"  [YOUTUBE UPLOADED] {payload['asset_id']} -> https://youtu.be/{vid} "
        f"(publishAt={payload['publish_at_utc']}, title={len(payload['title'])}c)"
    )
    return vid


def set_custom_thumbnail(yt: Any, video_id: str, thumb_path: Path) -> None:
    from googleapiclient.http import MediaFileUpload  # type: ignore

    media = MediaFileUpload(str(thumb_path), mimetype="image/jpeg", resumable=False)
    yt.thumbnails().set(videoId=video_id, media_body=media).execute()
    print(f"  [THUMBNAIL SET] {video_id} <- {thumb_path.name}")


def insert_into_playlist(yt: Any, playlist_id: str, video_id: str) -> str:
    resp = yt.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()
    item_id = resp["id"]
    print(f"  [PLAYLIST BOUND] {video_id} -> {playlist_id} (item={item_id})")
    return item_id


# ---------------------------------------------------------------------------
# Index Reconciliation (JSON, Markdown, CSV) & Git Sync
# ---------------------------------------------------------------------------

def update_index_tracker(results: list[dict[str, Any]], quota: QuotaGuard) -> None:
    tracker: dict[str, Any] = {}
    if INDEX_TRACKER_PATH.exists():
        try:
            tracker = json.loads(INDEX_TRACKER_PATH.read_text(encoding="utf-8"))
        except Exception:
            tracker = {}

    tracker["updated_utc"] = datetime.now(timezone.utc).isoformat()
    tracker["quota_controller"] = {
        "daily_cap": QUOTA_DAILY_CAP,
        "soft_cap": QUOTA_SOFT_CAP,
        "units_used": quota.units_used,
        "units_remaining": quota.remaining,
    }
    assets = tracker.setdefault("assets", {})
    for r in results:
        assets[r["asset_id"]] = {
            "state": r["state"],
            "youtube_video_id": r.get("youtube_video_id"),
            "youtube_url": r.get("youtube_url"),
            "publish_at_utc": r.get("publish_at_utc"),
            "playlist_ids": r.get("playlist_ids", []),
            "playlist_bound": r.get("playlist_bound", False),
            "thumbnail_bound": r.get("thumbnail_bound", False),
        }
    INDEX_TRACKER_PATH.write_text(json.dumps(tracker, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[Index] Updated {INDEX_TRACKER_PATH.name}")


def update_index_markdown(results: list[dict[str, Any]]) -> None:
    if not INDEX_MD_PATH.exists():
        print(f"[Index] Warning: {INDEX_MD_PATH} not found; skipping Markdown update.")
        return

    text = INDEX_MD_PATH.read_text(encoding="utf-8")
    for r in results:
        if r.get("state") != "API_SCHEDULED" or not r.get("youtube_video_id"):
            continue
        aid = r["asset_id"]
        vid = r["youtube_video_id"]
        pub = r["publish_at_utc"]
        # Update matching Section 7 table row status cell
        pattern = re.compile(
            rf"^(\|\s*`{re.escape(aid)}`\s*\|[^\n]*?\|\s*)\*\*QA_VERIFIED[^|]*(\|)\s*$",
            re.MULTILINE,
        )
        replacement = (
            rf"\1**API_SCHEDULED (`{pub}`)** — [`{vid}`](https://youtu.be/{vid}) \2"
        )
        text, count = pattern.subn(replacement, text, count=1)
        if count:
            print(f"[Index] Updated Markdown row for {aid} -> API_SCHEDULED ({vid})")
    INDEX_MD_PATH.write_text(text, encoding="utf-8")


def update_index_csv(results: list[dict[str, Any]]) -> None:
    fieldnames = [
        "asset_id",
        "title",
        "format_type",
        "state",
        "youtube_video_id",
        "youtube_url",
        "publish_at_utc",
        "playlist_ids",
        "playlist_bound",
        "thumbnail_bound",
        "updated_utc",
    ]
    rows_by_id: dict[str, dict[str, str]] = {}
    if INDEX_CSV_PATH.exists():
        with INDEX_CSV_PATH.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if row.get("asset_id"):
                    rows_by_id[row["asset_id"]] = row

    now_iso = datetime.now(timezone.utc).isoformat()
    for r in results:
        rows_by_id[r["asset_id"]] = {
            "asset_id": r["asset_id"],
            "title": r["title"],
            "format_type": r["format_type"],
            "state": r["state"],
            "youtube_video_id": r.get("youtube_video_id") or "",
            "youtube_url": r.get("youtube_url") or "",
            "publish_at_utc": r.get("publish_at_utc") or "",
            "playlist_ids": ";".join(r.get("playlist_ids", [])),
            "playlist_bound": str(bool(r.get("playlist_bound", False))),
            "thumbnail_bound": str(bool(r.get("thumbnail_bound", False))),
            "updated_utc": now_iso,
        }

    with INDEX_CSV_PATH.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for aid in sorted(rows_by_id.keys()):
            writer.writerow(rows_by_id[aid])
    print(f"[Index] Updated {INDEX_CSV_PATH.name} ({len(rows_by_id)} rows)")


def maybe_run_studio_rebuilder() -> None:
    rebuilder = STUDIO_DIR / "rebuild_master_index.py"
    if rebuilder.exists():
        print(f"[Index] Running studio master index reconciler: {rebuilder}")
        subprocess.run([sys.executable, str(rebuilder)], check=True)


def git_commit_and_push_clean(repo_dir: Path, paths: list[str], commit_msg: str, push: bool = True) -> str:
    """Preserves clean git status --porcelain verification modeled on MS-11."""
    agents_dir = repo_dir / ".agents"
    if agents_dir.exists():
        for pyc_dir in agents_dir.rglob("__pycache__"):
            shutil.rmtree(pyc_dir, ignore_errors=True)

    existing_paths = [p for p in paths if (repo_dir / p).exists()]
    if existing_paths:
        subprocess.run(["git", "add", "-A", *existing_paths], cwd=str(repo_dir), check=True)

    diff_chk = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    if diff_chk.stdout.strip():
        subprocess.run(["git", "commit", "-m", commit_msg], cwd=str(repo_dir), check=True)
        if push:
            subprocess.run(["git", "push", "origin", "HEAD"], cwd=str(repo_dir), check=True)

    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(repo_dir), text=True).strip()


# ---------------------------------------------------------------------------
# Main Orchestration
# ---------------------------------------------------------------------------

def run_dry_run() -> dict[str, Any]:
    """Validate schedule, quota budget, and CHK-05 payloads without calling Google APIs."""
    items = []
    total_quota = 0
    for spec in TARGET_ASSETS:
        dummy_manifest = {"title": f"{spec.asset_id} Preview Title"}
        payload = build_asset_payload(spec, dummy_manifest)
        cost = (
            QUOTA_COST_VIDEO_UPLOAD
            + (QUOTA_COST_THUMBNAIL_SET if spec.thumbnail_filename else 0)
            + QUOTA_COST_PLAYLIST_INSERT * len(spec.playlist_ids)
        )
        total_quota += cost
        items.append({
            "asset_id": spec.asset_id,
            "publish_at_utc": spec.publish_at_utc,
            "playlist_ids": list(spec.playlist_ids),
            "custom_thumbnail": spec.thumbnail_filename,
            "description_utf8_bytes": len(payload["description"].encode("utf-8")),
            "chk05_storefront_present": PARENT_KIT_URL in payload["description"],
            "chk05_zero_drive_urls": "drive.google.com" not in payload["description"].lower(),
            "estimated_quota_units": cost,
        })
    return {
        "mode": "DRY_RUN",
        "total_assets": len(items),
        "estimated_total_quota_units": total_quota,
        "within_9200_soft_cap": total_quota <= QUOTA_SOFT_CAP,
        "assets": items,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="MS-03 Season 3 (Ch. 1–4) + ABR_SH_Washi_45s YouTube, Drive & GitHub Sync"
    )
    ap.add_argument("--dry-run", action="store_true", help="Validate schedule, quota math & CHK-05 hygiene only")
    ap.add_argument("--execute", action="store_true", help="Run full Drive download, YouTube upload & sync")
    ap.add_argument(
        "--client-secret",
        type=Path,
        default=Path(os.environ.get("GOOGLE_CLIENT_SECRET_PATH", "client_secret.json")),
        help="Path to OAuth2 client_secret.json",
    )
    ap.add_argument(
        "--token",
        type=Path,
        default=Path(os.environ.get("GOOGLE_OAUTH_TOKEN_PATH", "token.json")),
        help="Path to OAuth2 token.json (created/refreshed automatically)",
    )
    ap.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR, help="Local staging directory")
    ap.add_argument(
        "--quota-ledger",
        type=Path,
        default=STUDIO_DIR / "youtube_quota_ledger.json",
        help="Optional path to youtube_quota_ledger.json",
    )
    ap.add_argument("--force-download", action="store_true", help="Re-download files even if cached locally")
    ap.add_argument("--force-upload", action="store_true", help="Re-upload even if manifest already has video ID")
    ap.add_argument("--use-gdrive-cli", action="store_true", help="Use authenticated gdrive CLI for Drive ops")
    ap.add_argument("--no-git-push", action="store_true", help="Commit locally without pushing to origin")
    args = ap.parse_args()

    if args.dry_run or not args.execute:
        print(json.dumps(run_dry_run(), indent=2, ensure_ascii=False))
        return 0

    quota = QuotaGuard(args.quota_ledger)
    print(f"[Quota] Remaining before run: {quota.remaining} / {QUOTA_SOFT_CAP} soft cap")

    drive, yt = build_google_services(args.client_secret, args.token, use_gdrive_cli=args.use_gdrive_cli)
    ch_resp = yt.channels().list(part="snippet", mine=True).execute()
    ch_item = ch_resp["items"][0]
    print(f"[YouTube] Authenticated channel: {ch_item['snippet']['title']} ({ch_item['snippet'].get('customUrl')})")

    staged = download_all_assets(drive, args.work_dir, force=args.force_download)

    results: list[dict[str, Any]] = []
    sweeper_entries: list[dict[str, Any]] = []
    drive_folder_maps = {
        DRIVE_MS03_S03_FOLDER_ID: drive_list_folder_map(drive, DRIVE_MS03_S03_FOLDER_ID),
        DRIVE_WASHI_FOLDER_ID: drive_list_folder_map(drive, DRIVE_WASHI_FOLDER_ID),
        DRIVE_ROOT_ID: drive_list_folder_map(drive, DRIVE_ROOT_ID),
    }

    for spec in TARGET_ASSETS:
        files = staged[spec.asset_id]
        manifest_path = files["manifest"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        verify_sop03_manifest(manifest, spec.asset_id)

        washi_meta = None
        washi_meta_path = files.get("metadata.json")
        washi_pinned = None
        if spec.asset_id == "ABR_SH_Washi_45s":
            # Explicitly override delivery_policy.google_drive_only -> False
            manifest.setdefault("delivery_policy", {})["google_drive_only"] = False
            if washi_meta_path and washi_meta_path.exists():
                washi_meta = json.loads(washi_meta_path.read_text(encoding="utf-8"))
                washi_meta.setdefault("delivery_policy", {})["google_drive_only"] = False
            pc_path = files.get("pinned_comment.txt")
            if pc_path and pc_path.exists():
                washi_pinned = pc_path.read_text(encoding="utf-8")

        payload = build_asset_payload(spec, manifest, washi_meta, washi_pinned)
        needed_cost = (
            (0 if (manifest.get("youtube_video_id") and not args.force_upload) else QUOTA_COST_VIDEO_UPLOAD)
            + (QUOTA_COST_THUMBNAIL_SET if spec.thumbnail_filename else 0)
            + QUOTA_COST_PLAYLIST_INSERT * len(spec.playlist_ids)
        )

        if not quota.can_afford(needed_cost):
            print(
                f"  [QUOTA SOFT CAP REACHED] Skipping {spec.asset_id} "
                f"(needs {needed_cost} units, remaining {quota.remaining}). Leaving staged."
            )
            results.append({
                "asset_id": spec.asset_id,
                "title": payload["title"],
                "format_type": spec.format_type,
                "state": "STAGED_QUOTA_DEFERRED",
                "publish_at_utc": spec.publish_at_utc,
                "playlist_ids": list(spec.playlist_ids),
                "playlist_bound": False,
                "thumbnail_bound": False,
            })
            continue

        # 1. Video upload (resumable)
        if manifest.get("youtube_video_id") and not args.force_upload:
            video_id = manifest["youtube_video_id"]
            print(f"  [YOUTUBE EXISTING] {spec.asset_id} -> https://youtu.be/{video_id}")
        else:
            video_id = upload_video_resumable(yt, files["video"], payload)
            quota.charge(QUOTA_COST_VIDEO_UPLOAD, f"videos.insert:{spec.asset_id}")

        # 2. Custom thumbnail binding (MS03_S03_E01..E04)
        thumbnail_bound = False
        if spec.thumbnail_filename and "thumbnail" in files:
            set_custom_thumbnail(yt, video_id, files["thumbnail"])
            quota.charge(QUOTA_COST_THUMBNAIL_SET, f"thumbnails.set:{spec.asset_id}")
            thumbnail_bound = True

        # 3. Playlist insertions
        playlist_item_ids: dict[str, str] = {}
        for pl_id in spec.playlist_ids:
            playlist_item_ids[pl_id] = insert_into_playlist(yt, pl_id, video_id)
            quota.charge(QUOTA_COST_PLAYLIST_INSERT, f"playlistItems.insert:{spec.asset_id}:{pl_id}")

        # 4. Update manifest & Washi metadata.json
        youtube_url = f"https://youtu.be/{video_id}"
        manifest["state"] = "API_SCHEDULED"
        manifest["youtube_video_id"] = video_id
        manifest["youtube_url"] = youtube_url
        manifest["publish_at_utc"] = spec.publish_at_utc
        manifest["playlist_bound"] = True
        manifest["thumbnail_bound"] = thumbnail_bound
        manifest.setdefault("youtube_routing", {}).update({
            "privacy_status": "private",
            "publish_at_utc": spec.publish_at_utc,
            "made_for_kids": False,
            "category_id": "27",
            "default_language": "en",
            "playlist_ids": list(spec.playlist_ids),
            "playlist_item_ids": playlist_item_ids,
            "youtube_video_id": video_id,
            "youtube_url": youtube_url,
        })
        if spec.asset_id == "ABR_SH_Washi_45s":
            manifest["delivery_policy"]["youtube_upload_executed"] = True
            manifest["delivery_policy"]["youtube_upload_calls"] = (
                int(manifest["delivery_policy"].get("youtube_upload_calls", 0)) + 1
            )
            if washi_meta is not None and washi_meta_path is not None:
                washi_meta["description"] = payload["description"]
                washi_meta["delivery_policy"]["youtube_upload_executed"] = True
                washi_meta["delivery_policy"]["youtube_upload_calls"] = 1
                washi_meta["youtube_video_id"] = video_id
                washi_meta["youtube_url"] = youtube_url
                washi_meta["publish_at_utc"] = spec.publish_at_utc
                washi_meta_path.write_text(
                    json.dumps(washi_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
                drive_upload_or_update(
                    drive, washi_meta_path, spec.folder_id, drive_folder_maps[spec.folder_id]
                )

        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        drive_upload_or_update(drive, manifest_path, spec.folder_id, drive_folder_maps[spec.folder_id])

        # Write per-asset youtube_publish_metadata.json for autonomous_scheduled_sweeper.py
        pub_meta = {
            "asset_id": spec.asset_id,
            "youtube_video_id": video_id,
            "youtube_url": youtube_url,
            "title": payload["title"],
            "publish_at_utc": spec.publish_at_utc,
            "playlist_ids": list(spec.playlist_ids),
            "playlist_bound": True,
            "pinned_comment": payload["pinned_comment"],
            "comment_posted": False,
        }
        pub_meta_path = manifest_path.parent / f"{spec.asset_id}_youtube_publish_metadata.json"
        pub_meta_path.write_text(json.dumps(pub_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        drive_upload_or_update(drive, pub_meta_path, spec.folder_id, drive_folder_maps[spec.folder_id])
        sweeper_entries.append(pub_meta)

        results.append({
            "asset_id": spec.asset_id,
            "title": payload["title"],
            "format_type": spec.format_type,
            "state": "API_SCHEDULED",
            "youtube_video_id": video_id,
            "youtube_url": youtube_url,
            "publish_at_utc": spec.publish_at_utc,
            "playlist_ids": list(spec.playlist_ids),
            "playlist_item_ids": playlist_item_ids,
            "playlist_bound": True,
            "thumbnail_bound": thumbnail_bound,
        })

    # 5. Sweeper queue, Master Index reconciliation & Execution Receipt
    SWEEPER_QUEUE_PATH.write_text(
        json.dumps({"updated_utc": datetime.now(timezone.utc).isoformat(), "items": sweeper_entries}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    maybe_run_studio_rebuilder()
    update_index_tracker(results, quota)
    update_index_markdown(results)
    update_index_csv(results)

    receipt = {
        "mission": "MS03_S03_CH1_CH4_AND_WASHI_SHORT_SCHEDULE_SYNC",
        "executed_utc": datetime.now(timezone.utc).isoformat(),
        "channel_id": ch_item["id"],
        "channel_handle": ch_item["snippet"].get("customUrl"),
        "quota_units_used": quota.units_used,
        "quota_units_remaining": quota.remaining,
        "assets": results,
    }
    RECEIPT_PATH.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 6. Upload updated index files & execution receipt to Google Drive
    for sync_file in (INDEX_TRACKER_PATH, INDEX_MD_PATH, INDEX_CSV_PATH, RECEIPT_PATH):
        if sync_file.exists():
            drive_upload_or_update(drive, sync_file, DRIVE_ROOT_ID, drive_folder_maps[DRIVE_ROOT_ID])
    drive_upload_or_update(
        drive, RECEIPT_PATH, DRIVE_MS03_S03_FOLDER_ID, drive_folder_maps[DRIVE_MS03_S03_FOLDER_ID]
    )

    # 7. Commit & push updated metadata/index files to GitHub
    commit_paths = [
        Path(__file__).name,
        INDEX_MD_PATH.name,
        INDEX_TRACKER_PATH.name,
        INDEX_CSV_PATH.name,
        RECEIPT_PATH.name,
        SWEEPER_QUEUE_PATH.name,
    ]
    commit_hash = git_commit_and_push_clean(
        REPO_ROOT,
        commit_paths,
        "feat(ms03-s03-washi): schedule MS03 S03 Ch.1-4 & Washi Short on YouTube and sync indexes",
        push=not args.no_git_push,
    )
    receipt["github_commit_hash"] = commit_hash
    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
