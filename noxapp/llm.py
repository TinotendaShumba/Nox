"""One-off jobs for the local Ollama model (clipboard actions, reading the screen)."""

import base64
import json
import urllib.error
import urllib.request

from .config import conf


class LLMError(Exception):
    def __init__(self, message, missing_model=False, offline=False):
        super().__init__(message)
        self.missing_model = missing_model
        self.offline = offline


def host():
    return str(conf("brain", "host") or "http://localhost:11434").rstrip("/")


def b64(data):
    return base64.b64encode(data).decode("ascii")


def chat(model, system, user, images=None, temperature=0.3, num_predict=500, timeout=180):
    message = {"role": "user", "content": user}
    if images:
        message["images"] = list(images)
    body = {"model": model, "stream": False, "keep_alive": conf("brain", "keep_alive") or "5m",
            "messages": [{"role": "system", "content": system}, message],
            "options": {"temperature": temperature, "num_predict": num_predict}}
    req = urllib.request.Request(host() + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = str(json.loads(exc.read().decode("utf-8")).get("error", ""))
        except Exception:
            pass
        raise LLMError(detail or "HTTP %d" % exc.code, missing_model=(exc.code == 404 or "not found" in detail.lower()))
    except urllib.error.URLError:
        raise LLMError("Ollama isn't running", offline=True)
    return ((data.get("message") or {}).get("content") or "").strip()
