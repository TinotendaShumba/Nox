"""Explaining a Chinese character or word: dictionary text from Wiktionary, then a plain explanation from the local model."""

import json
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

CJK_RUN = re.compile(r"[\u3400-\u9fff]+")
HEADERS = {"User-Agent": "NoxDesktopCompanion/1.5 (personal desktop assistant)"}

EXPLAIN_SYSTEM = (
    "You explain Chinese characters and words to a student who is learning Chinese. Use ONLY the dictionary text you are "
    "given for facts. If it doesn't say something, leave it out; never invent etymology. Answer in exactly this shape, "
    "plain text, no markdown:\n"
    "Line 1: the pinyin with tone marks, then the main meanings in English.\n"
    "Then 'Structure:' one short line (radical or components), if the text gives it.\n"
    "Then 'Origin:' one or two short sentences, if the text gives it.\n"
    "Then 'Examples:' two or three common words with pinyin and meaning.\n"
    "Keep it under 130 words.")
FALLBACK_SYSTEM = (
    "You explain Chinese characters and words to a student. Answer in plain text, no markdown: line 1 the pinyin and main "
    "English meanings; then 'Structure:' one short line; then 'Examples:' two or three common words with pinyin and "
    "meaning. Keep it under 110 words. Start with the pinyin.")


def terms_in(text):
    """The Chinese runs in some text, longest-first order kept as written."""
    return CJK_RUN.findall(text or "")


def pick_term(text):
    """The first Chinese run, shortened to a word-sized piece (a character, or up to 4 characters)."""
    runs = terms_in(text)
    return runs[0][:4] if runs else ""


def page_url(term):
    return "https://en.wiktionary.org/wiki/" + urllib.parse.quote(term)


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def chinese_section(text):
    m = re.search(r"^==\s*Chinese\s*==\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    n = re.search(r"^==\s*[^=\n][^\n]*?==\s*$", rest, re.M)
    return (rest[:n.start()] if n else rest).strip()


class _Text(HTMLParser):
    """Turns Wiktionary's HTML into plain text with '== Heading ==' lines (so chinese_section() can cut it)."""

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.head = [], 0, None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "sup", "table"):
            self.skip += 1
        elif tag in ("h2", "h3", "h4"):
            self.head = tag
            self.out.append("\n\n" + {"h2": "== ", "h3": "=== ", "h4": "==== "}[tag])
        elif tag in ("p", "li", "div", "br", "dd", "dt"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "sup", "table"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("h2", "h3", "h4"):
            self.out.append(" " + {"h2": "==", "h3": "===", "h4": "===="}[tag] + "\n")
            self.head = None

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html):
    parser = _Text()
    parser.feed(html)
    text = re.sub(r"\n{3,}", "\n\n", "".join(parser.out))
    return re.sub(r"[ \t]+", " ", text)


def fetch_entry(term):
    """The Chinese part of the Wiktionary entry for a term ("" if there isn't one)."""
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                                "format": "json", "titles": term})
    try:
        pages = (json.loads(_get("https://en.wiktionary.org/w/api.php?" + q)).get("query") or {}).get("pages") or {}
        text = next(iter(pages.values()), {}).get("extract", "") if pages else ""
        section = chinese_section(text)
        if section:
            return section[:3800]
    except Exception as exc:
        print("[Nox] Wiktionary extract failed:", exc)
    try:
        html = _get("https://en.wiktionary.org/api/rest_v1/page/html/" + urllib.parse.quote(term))
        return chinese_section(html_to_text(html))[:3800]
    except Exception as exc:
        print("[Nox] Wiktionary page failed:", exc)
        return ""


def pinyin_of(term):
    try:
        from pypinyin import Style, pinyin
        return " ".join(x[0] for x in pinyin(term, style=Style.TONE))
    except Exception:
        return ""
