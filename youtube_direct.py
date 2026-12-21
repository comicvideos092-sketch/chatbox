"""Owner-authorized YouTube uploads and read-only receipt checks."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
from urllib.parse import urlsplit

import requests


def enabled(when):
    start = os.getenv("YOUTUBE_DIRECT_FROM", "").strip()
    if not start:
        return False
    boundary = stamp(start)
    if boundary.tzinfo is None:
        raise RuntimeError("YouTube start time must include its UTC offset.")
    return when >= boundary


def _request(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=(12, 90), allow_redirects=False, **kwargs)
        if response.status_code not in (200, 201):
            raise RuntimeError(f"YouTube request failed (HTTP {response.status_code}). Check authorization and quota.")
        return response
    except requests.RequestException:
        raise RuntimeError("YouTube connection interrupted. Confirm the channel before retrying.") from None


def now():
    return datetime.now(timezone.utc)


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Channel:
    def __init__(self, credentials=None):
        config = credentials or json.loads(os.environ["YOUTUBE_OAUTH"])
        self.channel = config["channel_id"]
        token = _request("POST", "https://oauth2.googleapis.com/token", data={
            "grant_type": "refresh_token",
            **{k: config[k] for k in ("client_id", "client_secret", "refresh_token")}
        }).json()["access_token"]
        self.headers = {"Authorization": "Bearer " + token}
        response = self.get("channels", part="contentDetails", mine="true")
        mine = response.get("items", [])
        if [c["id"] for c in mine] != [self.channel] or response.get("nextPageToken"):
            raise RuntimeError("YouTube channel mismatch. Upload disabled.")
        self.uploads = mine[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        self.recent = None

    def get(self, resource, **params):
        return _request("GET", "https://www.googleapis.com/youtube/v3/" + resource,
                        params=params, headers=self.headers).json()

    def videos(self, ids):
        if not ids:
            return []
        rows = self.get("videos", part="snippet,status", id=",".join(ids)).get("items", [])
        if {v["id"] for v in rows} != set(ids) or any(v["snippet"]["channelId"] != self.channel for v in rows):
            raise RuntimeError("YouTube returned incomplete or mismatched video records.")
        return rows

    def lookup(self, episode, when):
        if self.recent is None:
            data = self.get("playlistItems", part="contentDetails", playlistId=self.uploads, maxResults=50)
            ids = [row["contentDetails"]["videoId"] for row in data["items"]]
            self.recent = self.videos(ids)
        matches = []
        for video in self.recent:
            info = video["snippet"]
            plan = video["status"].get("publishAt")
            if (episode["caption"] == info.get("description") or episode["title"] == info["title"]
                    or (plan and stamp(plan) == when)):
                matches.append(video)
        if not matches:
            return None
        if len(matches) != 1:
            raise RuntimeError("Ambiguous YouTube matches. No upload.")
        return self.receipt(matches[0], episode, when)

    def receipt(self, video, episode, when):
        info, status = video["snippet"], video["status"]
        if (info["title"] != episode["title"] or info.get("description") != episode["caption"]
                or info["channelId"] != self.channel):
            raise RuntimeError("YouTube slot occupied or metadata mismatch.")
        if status.get("uploadStatus") not in ("uploaded", "processed"):
            raise RuntimeError("YouTube upload failed or was rejected.")
        # videos.list omits the disclosure flag. Only a write can confirm it.
        if status.get("containsSyntheticMedia") is False:
            raise RuntimeError("YouTube AI disclosure was rejected. Review existing upload.")
        if status["privacyStatus"] == "public" and now() >= when:
            sent = stamp(info["publishedAt"])
            if not when - timedelta(minutes=1) <= sent < when + timedelta(hours=1):
                raise RuntimeError("Unexpected YouTube publication time.")
            return dict(id=video["id"], status="sent", dueAt=when.isoformat(), sentAt=sent.isoformat(),
                        externalLink="https://www.youtube.com/shorts/" + video["id"])
        if (status["privacyStatus"] == "private" and status.get("publishAt")
                and stamp(status["publishAt"]) == when and now() < when):
            return dict(id=video["id"], status="scheduled", dueAt=when.isoformat())
        raise RuntimeError("YouTube time or visibility not confirmed. Check Studio, do not re-upload.")

    def ensure(self, episode, when, media=None):
        existing = self.lookup(episode, when)
        if existing or media is None:
            return existing
        if when <= now() + timedelta(minutes=10):
            raise RuntimeError("Too late for a safe scheduled upload.")
        body = media(episode["sha256"])
        metadata = {
            "snippet": {"title": episode["title"], "description": episode["caption"], "categoryId": "22"},
            "status": {"privacyStatus": "private", "publishAt": when.astimezone(timezone.utc).isoformat(),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
        }
        session = _request("POST", "https://www.googleapis.com/upload/youtube/v3/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={**self.headers, "X-Upload-Content-Type": "video/mp4",
                     "X-Upload-Content-Length": str(len(body))}, json=metadata).headers["Location"]
        endpoint = urlsplit(session)
        if endpoint.scheme != "https" or endpoint.hostname not in {"www.googleapis.com", "youtube.googleapis.com"}:
            raise RuntimeError("Unrecognized YouTube upload endpoint.")
        if when <= now() + timedelta(minutes=5):
            raise RuntimeError("Upload window closed.")
        # Never retry an upload after a lost or ambiguous response.
        created = _request("PUT", session, data=body,
            headers={**self.headers, "Content-Type": "video/mp4"}).json()
        result = self.videos([created["id"]])[0]
        self.recent.append(result)
        if created.get("status", {}).get("containsSyntheticMedia") is not True:
            raise RuntimeError("YouTube AI disclosure unconfirmed on insert. Review existing upload.")
        return self.receipt(result, episode, when)
