"""A tiny local web relay so Qt's video player can read YouTube streams reliably.

Qt's player talks to the stream server directly and often fails with "Demuxing failed, I/O error" (it may pick an IPv6
address while the link is tied to your IPv4 address, and it doesn't send the headers yt-dlp suggests). The relay fetches
the stream itself, over IPv4 and with those headers, and gives Qt a plain http://127.0.0.1 link that supports seeking.
"""

import http.client
import http.server
import itertools
import re
import socket
import threading
import urllib.parse

DEFAULT_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                 "Chrome/124.0 Safari/537.36")
PASS_HEADERS = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


def _connect_v4(conn):
    infos = socket.getaddrinfo(conn.host, conn.port, socket.AF_INET, socket.SOCK_STREAM)
    last = None
    for family, kind, proto, _canon, addr in infos:
        try:
            sock = socket.socket(family, kind, proto)
            sock.settimeout(conn.timeout)
            sock.connect(addr)
            return sock
        except OSError as exc:
            last = exc
    raise last or OSError("no IPv4 address for " + str(conn.host))


class _V4Http(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect_v4(self)


class _V4Https(http.client.HTTPSConnection):
    def connect(self):
        sock = _connect_v4(self)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def open_upstream(url, headers, rng, timeout=20, tries=3):
    parts = urllib.parse.urlsplit(url)
    path = parts.path + ("?" + parts.query if parts.query else "")
    send = {"User-Agent": headers.get("User-Agent") or DEFAULT_AGENT, "Accept": "*/*",
            "Accept-Language": headers.get("Accept-Language") or "en-us,en;q=0.5",
            "Origin": "https://www.youtube.com", "Referer": "https://www.youtube.com/", "Range": rng or "bytes=0-"}
    last = None
    for _ in range(tries):
        try:
            cls = _V4Https if parts.scheme == "https" else _V4Http
            conn = cls(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), timeout=timeout)
            conn.request("GET", path, headers=send)
            resp = conn.getresponse()
            if resp.status in (200, 206):
                return conn, resp
            last = OSError("upstream answered %d" % resp.status)
            conn.close()
        except (OSError, http.client.HTTPException) as exc:
            last = exc
    raise last or OSError("upstream failed")


class _Handler(http.server.BaseHTTPRequestHandler):
    relay = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _serve(self, head):
        m = re.match(r"/s/(\d+)", self.path)
        src = self.relay.sources.get(int(m.group(1))) if m else None
        if not src:
            self.send_error(404)
            return
        url, headers = src
        try:
            conn, resp = open_upstream(url, headers, self.headers.get("Range"))
        except Exception as exc:
            print("[Nox] relay could not reach the stream:", exc)
            self.send_error(502)
            return
        try:
            plain = not self.headers.get("Range")      # the player didn't ask for a range: answer with a plain 200
            self.send_response(200 if (plain and resp.status == 206) else resp.status)
            for name in PASS_HEADERS:
                value = resp.getheader(name)
                if value and not (plain and name == "Content-Range"):
                    self.send_header(name, value)
            if not resp.getheader("Accept-Ranges"):
                self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            if not head:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass                                    # the player closed the connection (a seek, or it's done)
        finally:
            conn.close()


class Relay:
    def __init__(self):
        self.sources = {}
        self._seq = itertools.count(1)
        self.server = None
        self._lock = threading.Lock()

    def start(self):
        with self._lock:
            if self.server is None:
                handler = type("Handler", (_Handler,), {"relay": self})
                self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
                self.server.daemon_threads = True
                threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def add(self, url, headers=None):
        """Register a stream; returns the local link to give to the player."""
        self.start()
        n = next(self._seq)
        self.sources[n] = (url, dict(headers or {}))
        if len(self.sources) > 12:
            for k in sorted(self.sources)[:-12]:
                self.sources.pop(k, None)
        return "http://127.0.0.1:%d/s/%d.mp4" % (self.server.server_address[1], n)


RELAY = Relay()
