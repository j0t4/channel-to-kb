# /// script
# requires-python = ">=3.10"
# dependencies = ["yt-dlp", "pytubefix", "youtube-transcript-api", "supadata"]
# ///
"""Fetch every transcript from a YouTube channel into immutable OKF raw/ pages.

One fetcher, three methods. Pick with --method (default: auto, which tries them in
order of reliability and falls through on failure):

    ytdlp     yt-dlp for both enumeration and subtitles. Free, no key, most reliable,
              gives real publish dates and durations. Recommended.
    api       pytubefix (enumeration) + youtube-transcript-api (transcripts). Free,
              no key, but can be IP-blocked on cloud hosts and has no publish dates.
    supadata  Supadata managed API. Needs SUPADATA_API_KEY. No IP blocking, and has
              an AI fallback for videos with no captions. ~1 credit per video.

Output (OKF-conformant, ready for the build pipeline):
    <output-dir>/<slug>.md      one immutable timestamped transcript per video
    <output-dir>/manifest.json  the video list + fetch stats + skip reasons

Usage:
    uv run fetch_transcripts.py @ChannelHandle --output-dir ./mykb/raw
    uv run fetch_transcripts.py @ChannelHandle --dry-run          # enumerate only
    uv run fetch_transcripts.py @ChannelHandle --resume           # skip existing
    uv run fetch_transcripts.py @ChannelHandle --method supadata --limit 25
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ----------------------------------------------------------------- helpers
def slugify(title: str) -> str:
    slug = title.lower()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-{2,}", "-", slug)
    return slug.strip("-")[:90].strip("-")


def format_ts(seconds: float) -> str:
    h, rem = int(seconds // 3600), seconds % 3600
    return f"{h}:{int(rem // 60):02d}:{int(rem % 60):02d}"


def format_duration(seconds: float) -> str:
    h, rem = int(seconds // 3600), seconds % 3600
    m, s = int(rem // 60), int(rem % 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def normalize_channel_url(channel: str) -> str:
    if channel.startswith("http"):
        return channel
    handle = channel if channel.startswith("@") else f"@{channel}"
    return f"https://www.youtube.com/{handle}/videos"


def normalize_handle(channel: str) -> str:
    if channel.startswith("http"):
        m = re.search(r"/(@[\w.-]+)", channel)
        if m:
            return m.group(1)
        return channel.rstrip("/").split("/")[-1]
    return channel if channel.startswith("@") else f"@{channel}"


def group_into_paragraphs(segments, target_words: int = 50):
    """Collapse caption fragments into ~50-word paragraphs, keeping the start time."""
    paragraphs, buf, start, wc = [], [], None, 0
    for seg in segments:
        if start is None:
            start = seg["start"]
        buf.append(seg["text"])
        wc += len(seg["text"].split())
        if wc >= target_words:
            paragraphs.append({"start": start, "text": " ".join(buf).strip()})
            buf, start, wc = [], None, 0
    if buf:
        paragraphs.append({"start": start, "text": " ".join(buf).strip()})
    return paragraphs


def parse_json3(data: dict) -> list[dict]:
    """yt-dlp json3 subtitle format -> common segment shape (seconds)."""
    segments = []
    for event in data.get("events", []):
        segs = event.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs).strip()
        if not text or text == "\n":
            continue
        segments.append({
            "start": event.get("tStartMs", 0) / 1000.0,
            "duration": event.get("dDurationMs", 0) / 1000.0,
            "text": text,
        })
    return segments


# ----------------------------------------------------------------- enumeration
def enumerate_ytdlp(channel: str, limit: int | None) -> list[dict]:
    import yt_dlp

    url = normalize_channel_url(channel)
    opts = {"extract_flat": True, "quiet": True, "no_warnings": True}
    if limit:
        opts["playlistend"] = limit
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    out = []
    for e in (info or {}).get("entries", []):
        if not e or not e.get("id"):
            continue
        # A flat channel listing usually omits upload_date; fall back to the release
        # timestamp when present, else leave it empty and fill it in after fetching.
        ud = e.get("upload_date") or ""
        published = f"{ud[:4]}-{ud[4:6]}-{ud[6:8]}" if len(ud) == 8 else ""
        if not published:
            tstamp = e.get("release_timestamp") or e.get("timestamp")
            if tstamp:
                published = datetime.fromtimestamp(tstamp, timezone.utc).strftime("%Y-%m-%d")
        out.append({
            "id": e["id"],
            "title": e.get("title") or e["id"],
            "published": published,
            "duration_sec": e.get("duration"),
        })
    return out


def enumerate_pytube(channel: str, limit: int | None) -> list[dict]:
    from pytubefix import Channel

    c = Channel(normalize_channel_url(channel).replace("/videos", ""))
    urls = list(c.video_urls)
    if limit:
        urls = urls[:limit]
    out = []
    for u in urls:
        u = str(u)
        if "v=" not in u:
            continue
        out.append({
            "id": u.split("v=")[1].split("&")[0],
            "title": "",          # pytubefix flat listing carries no titles
            "published": "",
            "duration_sec": None,
        })
    return out


def enumerate_supadata(channel: str, limit: int | None, api_key: str) -> list[dict]:
    from supadata import Supadata

    sd = Supadata(api_key=api_key)
    resp = sd.youtube.channel.videos(id=normalize_handle(channel), type="video",
                                     limit=limit or 5000)
    ids = getattr(resp, "videoIds", None) or (resp.get("videoIds", []) if isinstance(resp, dict) else [])
    return [{"id": i, "title": "", "published": "", "duration_sec": None} for i in ids]


# ----------------------------------------------------------------- transcripts
def transcript_ytdlp(vid_id: str, tmp: Path) -> tuple[list[dict], dict]:
    import yt_dlp

    opts = {
        "skip_download": True, "writeautomaticsub": True, "writesubtitles": True,
        "subtitleslangs": ["en"], "subtitlesformat": "json3",
        "outtmpl": str(tmp / f"{vid_id}.%(ext)s"),
        "quiet": True, "no_warnings": True, "ignoreerrors": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        meta = ydl.extract_info(f"https://www.youtube.com/watch?v={vid_id}", download=True) or {}
    sub = next(iter(tmp.glob(f"{vid_id}*.json3")), None)
    if not sub or not sub.exists():
        return [], meta
    segments = parse_json3(json.loads(sub.read_text(encoding="utf-8")))
    sub.unlink(missing_ok=True)
    return segments, meta


def transcript_api(vid_id: str) -> tuple[list[dict], dict]:
    """youtube-transcript-api, tolerant of both the 1.x and 0.6.x call styles."""
    from youtube_transcript_api import YouTubeTranscriptApi

    try:                                     # 1.x instance API
        raw = YouTubeTranscriptApi().fetch(vid_id, languages=["en"]).to_raw_data()
    except AttributeError:                   # 0.6.x classmethod API
        raw = YouTubeTranscriptApi.get_transcript(vid_id, languages=["en"])
    segments = [{"start": float(s["start"]), "duration": float(s.get("duration", 0)),
                 "text": s["text"]} for s in raw]
    title = ""
    try:
        from pytubefix import YouTube
        title = YouTube(f"https://www.youtube.com/watch?v={vid_id}").title or ""
    except Exception:
        pass
    return segments, {"title": title}


def transcript_supadata(vid_id: str, api_key: str) -> tuple[list[dict], dict]:
    from supadata import Supadata

    sd = Supadata(api_key=api_key)
    t = sd.transcript(url=f"https://www.youtube.com/watch?v={vid_id}", text=False,
                      lang="en", mode="native")
    content = getattr(t, "content", None) or (t.get("content", []) if isinstance(t, dict) else [])
    segments = []
    for c in content:                         # Supadata offsets are milliseconds
        off = getattr(c, "offset", None) if not isinstance(c, dict) else c.get("offset", 0)
        dur = getattr(c, "duration", None) if not isinstance(c, dict) else c.get("duration", 0)
        txt = getattr(c, "text", None) if not isinstance(c, dict) else c.get("text", "")
        segments.append({"start": (off or 0) / 1000.0, "duration": (dur or 0) / 1000.0,
                         "text": txt or ""})
    return segments, {"title": getattr(t, "title", "") or ""}


# ----------------------------------------------------------------- writing
def write_raw(out: Path, slug: str, vid_id: str, title: str, published: str,
              duration: str, paragraphs: list[dict]) -> None:
    safe_title = title.replace('"', '\\"')
    head = (
        "---\n"
        "type: raw-transcript\n"
        f'title: "{safe_title}"\n'
        f"youtube_id: {vid_id}\n"
        f"url: https://www.youtube.com/watch?v={vid_id}\n"
        f"slug: {slug}\n"
        f'published: "{published}"\n'
        f'duration: "{duration}"\n'
        f"fetched_at: {TODAY}\n"
        "immutable: true\n"
        "---\n\n## Transcript\n\n"
    )
    body = "".join(f"**[{format_ts(p['start'])}]** {p['text']}\n\n" for p in paragraphs)
    (out / f"{slug}.md").write_text(head + body, encoding="utf-8")


# ----------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch YouTube channel transcripts as OKF raw pages")
    ap.add_argument("channel", help="YouTube channel URL or @handle")
    ap.add_argument("--output-dir", default="./raw", help="Where to write raw/*.md (default: ./raw)")
    ap.add_argument("--method", default="auto", choices=["auto", "ytdlp", "api", "supadata"],
                    help="Transcript source (default: auto)")
    ap.add_argument("--api-key", default=None, help="Supadata API key (or set SUPADATA_API_KEY)")
    ap.add_argument("--limit", type=int, default=None, help="Cap the number of videos")
    ap.add_argument("--delay", type=float, default=2.0, help="Seconds between requests (default: 2.0)")
    ap.add_argument("--min-duration", type=int, default=180, metavar="SEC",
                    help="Skip videos shorter than this; filters Shorts (default: 180, 0 disables)")
    ap.add_argument("--since", default=None, metavar="YYYY-MM-DD",
                    help="Only videos published on/after this date (needs a method with dates)")
    ap.add_argument("--resume", action="store_true",
                    help="Skip videos already present in the output dir")
    ap.add_argument("--dry-run", action="store_true",
                    help="Enumerate only: write enumeration.json and exit without fetching")
    args = ap.parse_args()

    import os
    api_key = args.api_key or os.environ.get("SUPADATA_API_KEY")
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # ---- enumerate, falling through methods when auto ----
    order = {"auto": ["ytdlp", "api", "supadata"], "ytdlp": ["ytdlp"],
             "api": ["api"], "supadata": ["supadata"]}[args.method]
    videos, method, errors = [], None, []
    for m in order:
        if m == "supadata" and not api_key:
            errors.append("supadata: no API key (set SUPADATA_API_KEY)")
            continue
        try:
            print(f"Enumerating {args.channel} via {m} ...")
            videos = {"ytdlp": lambda: enumerate_ytdlp(args.channel, args.limit),
                      "api": lambda: enumerate_pytube(args.channel, args.limit),
                      "supadata": lambda: enumerate_supadata(args.channel, args.limit, api_key)}[m]()
            if videos:
                method = m
                break
            errors.append(f"{m}: returned no videos")
        except Exception as e:
            errors.append(f"{m}: {type(e).__name__}: {e}")
            print(f"  {m} failed: {e}", file=sys.stderr)

    if not videos:
        print("\nCould not enumerate the channel. Tried:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"Found {len(videos)} videos via {method}\n")

    # ---- filter: shorts, date, resume ----
    existing_ids: set[str] = set()
    manifest_path = out / "manifest.json"
    prior = {}
    if manifest_path.exists():
        try:
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing_ids = {v.get("youtube_id") for v in prior.get("videos", [])}
        except Exception:
            prior = {}

    kept, filtered = [], {"short": 0, "old": 0, "already_have": 0}
    for v in videos:
        d = v.get("duration_sec")
        if args.min_duration and d is not None and d < args.min_duration:
            filtered["short"] += 1
            continue
        if args.since and v.get("published") and v["published"] < args.since:
            filtered["old"] += 1
            continue
        if args.resume and v["id"] in existing_ids:
            filtered["already_have"] += 1
            continue
        kept.append(v)

    dated = [v["published"] for v in kept if v.get("published")]
    summary = {
        "channel": args.channel,
        "method": method,
        "enumerated": len(videos),
        "to_fetch": len(kept),
        "filtered_out": filtered,
        "date_range": [min(dated), max(dated)] if dated else None,
        "videos": kept,
    }
    (out / "enumeration.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                          encoding="utf-8")

    print(f"  to fetch:      {len(kept)}")
    print(f"  filtered out:  {filtered['short']} short, {filtered['old']} before --since, "
          f"{filtered['already_have']} already fetched")
    if dated:
        print(f"  date range:    {min(dated)} .. {max(dated)}")
    else:
        print("  date range:    unknown at enumeration (this method reports dates only "
              "after fetching; --since is applied then)")
    print(f"  wrote {out / 'enumeration.json'}")

    if args.dry_run:
        print("\nDry run: nothing fetched. Re-run without --dry-run to fetch.")
        return 0
    if not kept:
        print("\nNothing to fetch.")
        return 0

    # ---- fetch ----
    tmp = out / ".subs_tmp"
    tmp.mkdir(exist_ok=True)
    used_slugs = {p.stem for p in out.glob("*.md")}
    fetched = list(prior.get("videos", [])) if args.resume else []
    skipped = []

    for i, v in enumerate(kept, 1):
        vid_id, title = v["id"], v.get("title") or ""
        print(f"[{i}/{len(kept)}] {title or vid_id}")
        try:
            if method == "ytdlp":
                segments, meta = transcript_ytdlp(vid_id, tmp)
            elif method == "api":
                segments, meta = transcript_api(vid_id)
            else:
                segments, meta = transcript_supadata(vid_id, api_key)

            if not segments:
                skipped.append({"id": vid_id, "title": title, "reason": "no captions available"})
                print("  -> SKIPPED (no captions)")
                time.sleep(args.delay)
                continue

            title = title or meta.get("title") or vid_id
            published = v.get("published") or ""
            if not published and meta.get("upload_date"):
                ud = meta["upload_date"]
                published = f"{ud[:4]}-{ud[4:6]}-{ud[6:8]}"

            total_sec = meta.get("duration") or (segments[-1]["start"] + segments[-1].get("duration", 0))
            if args.min_duration and total_sec and total_sec < args.min_duration:
                skipped.append({"id": vid_id, "title": title,
                                "reason": f"shorter than --min-duration ({int(total_sec)}s)"})
                print(f"  -> SKIPPED (short: {int(total_sec)}s)")
                time.sleep(args.delay)
                continue
            # Enumeration often has no publish date, so --since is re-checked here, once
            # the real date is known. Without this the filter silently does nothing.
            if args.since and published and published < args.since:
                skipped.append({"id": vid_id, "title": title,
                                "reason": f"published {published}, before --since {args.since}"})
                print(f"  -> SKIPPED (published {published})")
                time.sleep(args.delay)
                continue

            slug = slugify(title) or vid_id
            if slug in used_slugs:
                n = 2
                while f"{slug}-{n}" in used_slugs:
                    n += 1
                slug = f"{slug}-{n}"
            used_slugs.add(slug)

            paragraphs = group_into_paragraphs(segments)
            write_raw(out, slug, vid_id, title, published, format_duration(total_sec), paragraphs)
            fetched.append({
                "slug": slug, "title": title, "youtube_id": vid_id,
                "url": f"https://www.youtube.com/watch?v={vid_id}",
                "published": published, "duration": format_duration(total_sec),
                "segments": len(segments), "paragraphs": len(paragraphs),
            })
            print(f"  -> {slug}.md ({len(paragraphs)} paragraphs)")
        except Exception as e:
            skipped.append({"id": vid_id, "title": title, "reason": f"{type(e).__name__}: {e}"})
            print(f"  -> ERROR: {e}")
        time.sleep(args.delay)

    for f in tmp.glob("*"):
        f.unlink(missing_ok=True)
    tmp.rmdir()

    # newest first, so recency_rank in the source pages is easy to assign later
    fetched.sort(key=lambda v: v.get("published") or "", reverse=True)
    manifest_path.write_text(json.dumps({
        "channel": args.channel, "method": method, "fetched_at": TODAY,
        "total_videos": len(videos), "transcripts_fetched": len(fetched),
        "skipped": len(skipped), "videos": fetched, "skipped_videos": skipped,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nDone: {len(fetched)} transcripts -> {out}/")
    if skipped:
        print(f"Skipped {len(skipped)} (see manifest.json skipped_videos)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
