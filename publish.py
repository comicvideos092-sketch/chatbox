"""Queue quality-checked baby clips on the original Buffer channels."""

import argparse
import re
from datetime import timedelta
from direct_upload import configure, object_id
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
import youtube_direct as yt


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
        raise RuntimeError("The Buffer key does not belong to the configured publishing account.")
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
        "youtube":{"type":"short","title":title,"categoryId":"22","privacy":"public",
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

def source_url(digest, *, content=False):
    cfg = configure()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", cfg.cloud_name):
        raise ValueError("Cloudinary account unavailable")
    url=f"https://res.cloudinary.com/{cfg.cloud_name}/video/upload/v1/{object_id(digest)}.mp4"
    try:
        with urlopen(url,timeout=60) as response:
            if response.headers.get_content_type() != "video/mp4":
                raise ValueError("Unexpected media type")
            body=response.read(30_000_001)
            if len(body)>30_000_000 or hashlib.sha256(body).hexdigest()!=digest:
                raise ValueError("The original MP4 could not be verified")
    except URLError:
        raise RuntimeError("Cloudinary video is not ready") from None
    return body if content else url

def read_day(day):
    marker=json.loads(Path(f'babies/{day}.json').read_text())
    if marker!={"date":str(day),"kind":"baby-v1","hours":[17,19]}:
        raise ValueError('No valid baby publication manifest')
    plan={}
    for hour in (17,19):
        e=json.loads(Path(f'episodes/{day}-{hour}.json').read_text())
        if e['kind']!='baby-v1' or '#AIVideo' not in e['caption'] or not 0<len(e['title'])<=95:
            raise ValueError('Invalid episode')
        object_id(e['sha256'])
        plan[hour]=e
    if len({i['sha256'] for i in plan.values()})!=2 or len({i['caption'] for i in plan.values()})!=2:
        raise ValueError('Duplicate daily video or caption')
    return plan

def scan_future(org,channels,day):
    start=datetime.combine(day,clock(0),tzinfo=ISTANBUL)
    stop=start+timedelta(days=7)
    for service,channel in channels.items():
        payload=graphql("""
        query Slots($org: OrganizationId!, $channel: ChannelId!, $a: DateTime!, $b: DateTime!) {
          posts(first: 50, input: {organizationId:$org,filter:{
            channelIds:[$channel],dueAt:{start:$a,end:$b}
          }}) { edges {node {dueAt status text}} pageInfo {hasNextPage} }
        }""",dict(org=org,channel=channel,a=start.astimezone(timezone.utc).isoformat(),b=stop.astimezone(timezone.utc).isoformat()))['posts']
        if payload['pageInfo']['hasNextPage']:
            raise RuntimeError("Too many future posts to confirm")
        print(service, 'seven-day count',len(payload['edges']))
        for edge in payload['edges']:
            entry=edge['node']
            print(service,entry['dueAt'],entry['status'],'baby' if '#AIVideo' in (entry['text'] or '') else 'other')

def process(mode,day,org,channels):
    plan=read_day(day)
    failures=[]
    youtube=None
    for hour,e in plan.items():
        when=datetime.combine(day,clock(hour),tzinfo=ISTANBUL)
        due=when.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
        url=None
        for service,channel in channels.items():
            label=f'{day} {hour}:00 {service}'
            try:
                posts=items_at_slot(org,channel,due)
                if posts:
                    if len(posts)!=1 or posts[0]['text']!=e['caption']:
                        raise RuntimeError('Slot occupied. No change made.')
                    post=posts[0]
                elif service=='youtube' and yt.enabled(when):
                    if youtube is None:
                        youtube=yt.Channel()
                    media=(lambda digest:source_url(digest,content=True)) if mode=='schedule' else None
                    post=youtube.ensure(e,when,media)
                    if not post:
                        raise RuntimeError("YouTube receipt missing.")
                    label+=' direct'
                elif mode=='schedule' and datetime.now(ISTANBUL)<when:
                    if url is None:
                        url=source_url(e['sha256'])
                    if datetime.now(ISTANBUL)>=when:
                        raise RuntimeError('Too late to post')
                    post=schedule(channel,service,due,e,url)
                else:
                    raise RuntimeError('No receipt. No late post created.')
                allowed=('sent',) if datetime.now(ISTANBUL)>=when else ('scheduled','sending','sent')
                if post['status'] not in allowed:
                    raise RuntimeError('Unexpected status: '+post['status'])
                print(label, post['status'],post['dueAt'],flush=True)
            except Exception as exc:
                failures.append(label+' '+(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__))
    if failures: raise RuntimeError('\n'.join(failures))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['preflight','schedule','verify','check-media'])
    parser.add_argument('day',nargs='?',default='')
    args=parser.parse_args()
    today=datetime.now(ISTANBUL).date()
    day=date.fromisoformat(args.day) if args.day else today
    org,channels=resolve_channels()
    print('Active services:',','.join(channels),flush=True)
    if args.mode=='preflight':
        return scan_future(org,channels,day)
    if args.mode=='check-media':
        for hour,e in read_day(day).items():
            source_url(e['sha256'])
            print(day,hour,'media verified')
        return
    if args.mode=='schedule' and not today<=day<=today+timedelta(days=1):
        raise ValueError('Only today or tomorrow may be scheduled')
    process(args.mode,day,org,channels)

if __name__=='__main__':
    try:
        main()
    except (RuntimeError,ValueError,FileNotFoundError) as error:
        sys.exit(str(error))
