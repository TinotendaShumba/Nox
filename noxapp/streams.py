"""Finding a playable stream for a YouTube link with yt-dlp (call resolve() from a worker thread)."""

import importlib.util
import re


def available():
    return importlib.util.find_spec("yt_dlp") is not None


def video_id(url):
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url or "") or re.search(r"youtu\.be/([A-Za-z0-9_-]{6,})", url or "")
    return m.group(1) if m else None


def resolve(page_url, max_height=720):
    """Returns {"url", "title", "duration"} for a single muxed stream (video + sound together)."""
    import yt_dlp
    h = int(max_height)
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True,
            "source_address": "0.0.0.0",          # IPv4, so the link matches what the relay connects with
            "format": "best[height<=%d][vcodec!=none][acodec!=none]/best[height<=%d]/best" % (h, h)}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(page_url, download=False)
    if not info:
        raise RuntimeError("no video information")
    url = info.get("url")
    if not url:
        fmts = info.get("requested_formats") or info.get("formats") or []
        for f in reversed(fmts):
            if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("acodec") not in (None, "none"):
                url = f["url"]
                break
    if not url:
        raise RuntimeError("no playable stream")
    return {"url": url, "title": info.get("title") or "", "duration": info.get("duration") or 0,
            "headers": dict(info.get("http_headers") or {})}


def download(page_url, folder, progress=None, max_height=720):
    """Last resort: download the video to a file first (progress(done, total) is called along the way)."""
    import os
    import yt_dlp
    folder.mkdir(parents=True, exist_ok=True)
    vid = video_id(page_url) or "video"
    for name in os.listdir(str(folder)):
        if name.startswith(vid + ".") and not name.endswith((".part", ".ytdl")) and os.path.getsize(str(folder / name)) > 100000:
            return str(folder / name)
    h = int(max_height)

    def hook(d):
        if progress and d.get("status") == "downloading":
            progress(d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "source_address": "0.0.0.0",
            "format": "best[height<=%d][vcodec!=none][acodec!=none]/best[height<=%d]/best" % (h, h),
            "outtmpl": str(folder / (vid + ".%(ext)s")), "progress_hooks": [hook], "merge_output_format": "mp4"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([page_url])
    for name in os.listdir(str(folder)):
        if name.startswith(vid + ".") and not name.endswith((".part", ".ytdl")):
            _prune(folder, keep=3)
            return str(folder / name)
    raise RuntimeError("the download didn't produce a file")


def _prune(folder, keep=3):
    import os
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[keep:]:
        try:
            os.remove(str(f))
        except OSError:
            pass
