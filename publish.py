"""Queue a Chat Stories episode on the three authorized channels."""

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, time as clock, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


TARGETS = ("instagram", "tiktok", "youtube")
ISTANBUL = ZoneInfo("Europe/Istanbul")

def setting(*names):
    return next((os.environ[name] for name in names if os.environ.get(name)), "")

def graphql(query, variables=None, *, mutation=False):
    key = setting("BUFFER_API_KEY", "BUFFER_ACCESS_TOKEN", "BUFFER_TOKEN")
    if not key:
        raise RuntimeError("No Buffer API key is available to this workflow.")
    data = json.dumps({"query": query, "variables": variables or {}}).encode()
    request = Request("https://api.buffer.com", data, {
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"
    })
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                result = json.load(response)
            break
        except URLError as error:
            status = getattr(error, "code", None)
            if mutation or attempt == 2 or (status is not None and status < 500 and status != 429):
                code = f"HTTP {status}" if status is not None else "connection interruption"
                raise RuntimeError(f"Buffer request failed ({code}).") from None
            time.sleep(2 ** attempt)
    if result.get("errors"):
        message = result["errors"][0].get("message", "Unknown GraphQL error")
        raise RuntimeError(f"Buffer GraphQL: {message}")
    return result["data"]

def sha256_email(email):
    return hashlib.sha256(email.strip().casefold().encode()).hexdigest()

def resolve_channels():
    account = graphql("query { account { email organizations { id } } }")["account"]
    expected_email = os.environ.get("BUFFER_ACCOUNT_EMAIL")
    expected_email_hash = (sha256_email(expected_email) if expected_email else
                           "02ff6356b7638f1a308af3dd7b6935b0ce07d849fce2fc492eb3133d7c287684")
    if not account or sha256_email(account["email"]) != expected_email_hash:
        raise RuntimeError("The Buffer key does not belong to the configured Chat Stories account.")
    requested_org = setting("BUFFER_ORGANIZATION_ID")
    candidates = []
    missing = set(TARGETS)
    for organization in account["organizations"]:
        if requested_org and organization["id"] != requested_org:
            continue
        channels = graphql("""
            query Channels($id: OrganizationId!) {
              channels(input: {organizationId:$id}) {
                id service type isDisconnected isLocked isQueuePaused allowedActions
              }
            }
        """, {"id": organization["id"]})["channels"]
        ready = {}
        for service in TARGETS:
            matches = [
                c for c in channels if c["service"] == service and
                not (c["isDisconnected"] or c["isLocked"] or c["isQueuePaused"])
                and "scheduleUpdates" in c["allowedActions"]
            ]
            if len(matches) == 1:
                ready[service] = matches[0]["id"]
        if len(set(TARGETS) - ready.keys()) < len(missing):
            missing = set(TARGETS) - ready.keys()
        if len(ready) == len(TARGETS):
            candidates.append((organization["id"], ready))
    if len(candidates) != 1:
        detail = ", ".join(sorted(missing)) or "multiple eligible organizations"
        raise RuntimeError(f"Could not resolve one active channel per service: {detail}.")
    return candidates[0]

def upload_video(video, slot):
    raw_url = os.environ.pop("CLOUDINARY_URL", "").strip().strip("'\"")
    cloud_url = raw_url.removeprefix("CLOUDINARY_URL=").strip().strip("'\"")
    cloud, key, secret = (setting(f"CLOUDINARY_{n}").strip() for n in ("CLOUD_NAME","API_KEY","API_SECRET"))
    if not all((cloud,key,secret)) and not cloud_url.startswith("cloudinary://"):
        raise RuntimeError("Cloudinary needs a cloudinary:// URL or the three separate Actions secrets.")
    if not all((cloud,key,secret)):
        os.environ["CLOUDINARY_URL"] = cloud_url
    try:
        import cloudinary
        import cloudinary.uploader
    except ValueError:
        raise RuntimeError("The Cloudinary credentials URL is malformed.") from None
    if all((cloud,key,secret)):
        cloudinary.config(cloud_name=cloud, api_key=key, api_secret=secret, secure=True)
    digest = hashlib.sha256(video.read_bytes()).hexdigest()[:16]
    try:
        uploaded = cloudinary.uploader.upload(
            str(video), resource_type="video", public_id=f"chat-stories/{slot}-{digest}", overwrite=False,
            timeout=90,
        )
    except Exception as error:
        raise RuntimeError(f"Cloudinary upload failed ({type(error).__name__}).") from None
    url = uploaded.get("secure_url", "")
    if urlsplit(url).scheme != "https" or not url.endswith(".mp4"):
        raise RuntimeError("Cloudinary did not return a public HTTPS MP4 URL.")
    try:
        with urlopen(Request(url, method="HEAD"), timeout=15) as response:
            if response.headers.get_content_type() != "video/mp4":
                raise RuntimeError("The Cloudinary URL does not serve an MP4.")
    except URLError:
        raise RuntimeError("Buffer cannot be given an unreachable Cloudinary URL.") from None
    return url

def items_at_slot(org, channel, due):
    result = graphql("""
        query Slot($organization: OrganizationId!, $channel: ChannelId!, $due: DateTime!) {
          posts(first: 20, input: {organizationId:$organization, filter:{
            channelIds:[$channel], dueAt:{start:$due,end:$due}
          }}) {
            edges { node { id text dueAt status } }
            pageInfo { hasNextPage }
          }
        }
    """, {"organization": org, "channel": channel, "due": due})["posts"]
    if result["pageInfo"]["hasNextPage"]:
        raise RuntimeError("Unexpected number of Buffer posts in one publication slot.")
    return [edge["node"] for edge in result["edges"]]

def schedule(channel, service, due, episode, video_url):
    title = episode["title"]
    metadata = {
        "instagram":{"type":"reel","shouldShareToFeed":True,"isAiGenerated":True},
        "tiktok":{"isAiGenerated":True},
        "youtube":{"type":"short","title":title,"categoryId":"23","privacy":"public",
                   "madeForKids":False,"isAiGenerated":True},
    }
    video = {"url":video_url}
    if service in ("instagram","tiktok"):
        video["metadata"] = {"thumbnailOffset":900}
    payload = {"channelId":channel,"text":episode["caption"],"dueAt":due,"mode":"customScheduled",
               "schedulingType":"automatic","aiAssisted":True,"assets":[{"video":video}],
               "metadata":{service:metadata[service]}}
    result = graphql("""
        mutation Schedule($input: CreatePostInput!) {
          createPost(input:$input) {
            ... on PostActionSuccess { post { id dueAt status } }
            ... on MutationError { message }
          }
        }
    """, {"input":payload}, mutation=True)["createPost"]
    if not result.get("post"):
        raise RuntimeError(f"Buffer rejected the post: {result.get('message','no receipt returned')}")
    post = result["post"]
    if post["status"] not in ("scheduled","sending","sent"):
        raise RuntimeError(f"Buffer recorded {post['status']} instead of scheduling automatic publication.")
    if datetime.fromisoformat(post["dueAt"]) != datetime.fromisoformat(due):
        raise RuntimeError("Buffer returned a different publication time.")
    return post

def reschedule(post_id, due):
    result = graphql("""
        mutation MoveEpisode($input: EditPostInput!) {
          editPost(input:$input) {
            ... on PostActionSuccess { post { id dueAt status } }
            ... on MutationError { message }
          }
        }
    """, {"input":{"id":post_id,"dueAt":due,"mode":"customScheduled","schedulingType":"automatic"}},
        mutation=True)["editPost"]
    post = result.get("post")
    if not post:
        raise RuntimeError(f"Buffer rejected the new time: {result.get('message','no receipt returned')}")
    if datetime.fromisoformat(post["dueAt"]) != datetime.fromisoformat(due) or post["status"] != "scheduled":
        raise RuntimeError("Buffer did not confirm a scheduled post at 19:00.")
    return post

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["schedule","verify","preflight"])
    parser.add_argument("day", nargs="?", default=datetime.now(ISTANBUL).date().isoformat())
    parser.add_argument("--video", type=Path)
    parser.add_argument("--hour", type=int, choices=(17, 19), default=19)
    args = parser.parse_args()
    day = date.fromisoformat(args.day)
    hour = args.hour
    slot = f"{day}-{hour:02d}"
    clock_label = f"{hour:02d}:00"
    evening = datetime.combine(day,clock(hour),tzinfo=ISTANBUL)
    due = evening.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
    old_due = evening.replace(hour=12).astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")

    org, channels = resolve_channels()
    print(f"Verified active Buffer channels for Chat Stories: {', '.join(channels)}.", flush=True)
    if args.mode == "preflight":
        return
    episode_path = Path(f"episodes/{slot}.json")
    if not episode_path.exists() and hour == 19:
        episode_path = Path(f"episodes/{day}.json")
    episode = json.loads(episode_path.read_text())
    if args.mode == "schedule" and datetime.now(ISTANBUL) >= evening:
        raise RuntimeError(f"Istanbul {clock_label} has passed for this episode. No late post was created.")
    video_url = None
    failures = []
    for service, channel in channels.items():
        try:
            items = items_at_slot(org,channel,due)
            matches = [post for post in items if post["text"] == episode["caption"]]
            if len(matches) > 1:
                raise RuntimeError(f"Multiple matching posts at {clock_label}.")
            earlier = []
            if args.mode == "schedule" and hour == 19 and day == date(2026,12,2):
                earlier = [
                    item for item in items_at_slot(org, channel, old_due)
                    if item["text"] == episode["caption"] and item["status"] in ("scheduled","sending","sent")
                ]
            if earlier:
                if len(earlier) > 1 or items or earlier[0]["status"] != "scheduled":
                    raise RuntimeError("An earlier matching post exists. No duplicate was created.")
                post = reschedule(earlier[0]["id"], due)
            elif matches:
                post = matches[0]
            elif args.mode == "verify":
                raise RuntimeError(f"No matching Buffer receipt for {clock_label}.")
            elif items:
                raise RuntimeError(f"{clock_label} is occupied by different content.")
            else:
                if video_url is None:
                    video_url = upload_video(args.video,slot)
                post = schedule(channel,service,due,episode,video_url)
            eligible = ("sent",) if args.mode == "verify" else ("scheduled","sending","sent")
            if post["status"] not in eligible:
                raise RuntimeError(f"Buffer status is {post['status']}.")
            print(f"{clock_label} {service}: {post['status']} at {post['dueAt']}")
        except (RuntimeError,ValueError,KeyError) as error:
            failures.append(f"{service}: {error}")
    if failures:
        raise RuntimeError("\n".join(failures))

if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        sys.exit(str(error))
