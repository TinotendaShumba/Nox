"""Searching for pictures (Wikimedia/Pexels) and videos (YouTube API / yt-dlp)."""

import socket
import importlib.util
import json
import re
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode

from PyQt6.QtCore import QObject, pyqtSignal

from ..config import conf
from ..parsing import SEARCH_VERB


# ---------------------------------------------------------------- the hub: pictures and videos
HTTP_HEADERS = {"User-Agent": "NoxDesktopCompanion/1.0 (personal desktop assistant; python urllib)"}


class NoVideoSource(Exception):
    pass


def http_get(url, headers=None, timeout=15):
    req = urllib.request.Request(url, headers=dict(HTTP_HEADERS, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_json(url, headers=None, timeout=15):
    return json.loads(http_get(url, headers, timeout).decode("utf-8"))


def format_seconds(sec):
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return ("%d:%02d:%02d" % (h, m, s)) if h else ("%d:%02d" % (m, s))


def iso_duration(text):
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text or "")
    if not m:
        return ""
    h, mi, se = (int(x or 0) for x in m.groups())
    return format_seconds(h * 3600 + mi * 60 + se)


def clean_query(q):
    q = re.sub(r"\s+(?:please|for me|on the screen|on screen)$", "", q.strip())
    q = re.sub(r"^(?:an?|the|some)\s+", "", q)
    return q.strip()[:80]


JUNK_QUERIES = {"me", "you", "us", "it", "them", "some", "a few", "something", "anything", "stuff",
                "that", "this", "these", "those", "any"}


def useful_query(q):
    q = clean_query(q)
    if not q or q.lower() in JUNK_QUERIES or re.fullmatch(SEARCH_VERB, q):
        return ""
    return q


def page_slice(items, n, page):
    """Pages are n results long; for sources that can't skip ahead we fetch n*page and keep the last n."""
    return items[(page - 1) * n:page * n]


def search_pexels(query, n, key, page=1):
    data = http_json("https://api.pexels.com/v1/search?" + urlencode({"query": query, "per_page": n, "page": page}),
                     {"Authorization": key})
    items = []
    for ph in data.get("photos", []):
        src = ph.get("src") or {}
        items.append(dict(kind="image", title=(ph.get("alt") or query)[:90],
                          thumb=src.get("medium") or src.get("small"), full=src.get("large") or src.get("original"),
                          page=ph.get("url"), credit="Photo by %s on Pexels" % ph.get("photographer", "unknown")))
    return [i for i in items if i["thumb"]]


def search_wikimedia(query, n, page=1):
    limit = min(50, n * 3)
    params = {"action": "query", "format": "json", "generator": "search",
              "gsrsearch": "filetype:bitmap " + query, "gsrnamespace": "6", "gsrlimit": str(limit),
              "gsroffset": str((page - 1) * limit),
              "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "640"}
    data = http_json("https://commons.wikimedia.org/w/api.php?" + urlencode(params))
    pages = sorted(((data.get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    items = []
    for page in pages:
        info = (page.get("imageinfo") or [None])[0]
        if not info or info.get("mime") not in ("image/jpeg", "image/png"):
            continue
        if min(info.get("width", 0), info.get("height", 0)) < 300:
            continue
        meta = info.get("extmetadata") or {}
        artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        title = re.sub(r"\.\w+$", "", page.get("title", "").replace("File:", "")).replace("_", " ")
        who = ", ".join(x for x in (artist[:40], lic) if x)
        url = info.get("thumburl") or info.get("url")
        items.append(dict(kind="image", title=title[:90], thumb=url, full=url,
                          page=info.get("descriptionurl") or info.get("url"),
                          credit=(who + " via Wikimedia Commons") if who else "Wikimedia Commons"))
        if len(items) >= n:
            break
    return items


def search_images(query, n=12, pexels_key="", page=1):
    if pexels_key:
        try:
            items = search_pexels(query, n, pexels_key, page)
            if items:
                return items
        except Exception as exc:
            print("[Nox] Pexels failed (%s), using Wikimedia" % exc)
    return search_wikimedia(query, n, page)


def video_item(vid, title, channel, duration):
    return dict(kind="video", title=(title or "Untitled")[:100], thumb="https://i.ytimg.com/vi/%s/mqdefault.jpg" % vid,
                full="https://i.ytimg.com/vi/%s/hqdefault.jpg" % vid, page="https://www.youtube.com/watch?v=%s" % vid,
                credit=channel or "", extra=duration or "")


def search_youtube_api(query, n, key, page=1):
    data = http_json("https://www.googleapis.com/youtube/v3/search?" + urlencode(
        {"part": "snippet", "q": query, "type": "video", "maxResults": min(50, n * page), "key": key,
         "safeSearch": "moderate", "videoEmbeddable": "true"}))
    found = [(it["id"]["videoId"], it.get("snippet") or {}) for it in data.get("items", [])
             if (it.get("id") or {}).get("videoId")]
    durations = {}
    if found:
        det = http_json("https://www.googleapis.com/youtube/v3/videos?" + urlencode(
            {"part": "contentDetails", "id": ",".join(v for v, _ in found), "key": key}))
        for v in det.get("items", []):
            durations[v["id"]] = iso_duration((v.get("contentDetails") or {}).get("duration"))
    return page_slice([video_item(v, sn.get("title"), sn.get("channelTitle"), durations.get(v)) for v, sn in found],
                      n, page)


def search_ytdlp(query, n, page=1):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info("ytsearch%d:%s" % (min(50, n * page), query), download=False)
    items = []
    for e in (info or {}).get("entries") or []:
        if e and e.get("id"):
            items.append(video_item(e["id"], e.get("title"), e.get("channel") or e.get("uploader"),
                                    format_seconds(e["duration"]) if e.get("duration") else ""))
    return page_slice(items, n, page)


def search_videos(query, n=8, key="", page=1):
    error = None
    if key:
        try:
            return search_youtube_api(query, n, key, page)
        except Exception as exc:
            error = exc
    if importlib.util.find_spec("yt_dlp") is not None:
        return search_ytdlp(query, n, page)
    if error:
        raise error
    raise NoVideoSource()


class Searcher(QObject):
    done = pyqtSignal(str, str, object, int)       # kind, query, items, page
    failed = pyqtSignal(str, str, str)

    def search(self, kind, query, page=1):
        threading.Thread(target=self._run, args=(kind, query, page), daemon=True).start()

    def _run(self, kind, query, page=1):
        try:
            n = int(conf("hub", "results") or 12)
            if kind == "images":
                items = search_images(query, n, str(conf("hub", "pexels_key") or ""), page)
            else:
                items = search_videos(query, min(n, 10), str(conf("hub", "youtube_key") or ""), page)
        except NoVideoSource:
            self.failed.emit(kind, query, "nokey")
            return
        except urllib.error.HTTPError as exc:
            self.failed.emit(kind, query, "badkey" if exc.code in (400, 401, 403) else "error")
            return
        except (urllib.error.URLError, socket.timeout, ConnectionError, OSError):
            self.failed.emit(kind, query, "offline")
            return
        except Exception as exc:
            print("[Nox] search problem:", exc)
            self.failed.emit(kind, query, "error")
            return
        if items:
            self.done.emit(kind, query, items, page)
        else:
            self.failed.emit(kind, query, "empty")
