"""The daily briefing: weather (Open-Meteo, no key needed), reminders, notes and what you last did."""

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime

KINDS = [(range(0, 1), "clear"), (range(1, 4), "cloudy"), ((45, 48), "fog"), (range(51, 58), "rain"),
         (range(61, 68), "rain"), (range(71, 78), "snow"), (range(80, 83), "rain"), ((85, 86), "snow"),
         ((95, 96, 99), "storm")]
WORDS = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy",
         51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow",
         73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
         85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
         99: "thunderstorms with hail"}


def weather_kind(code):
    for codes, kind in KINDS:
        if code in codes:
            return kind
    return "clear"


def _get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "NoxDesktopCompanion/1.5"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_weather(city, units="c"):
    geo = _get("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": city, "count": 1, "language": "en", "format": "json"}))
    places = geo.get("results") or []
    if not places:
        raise RuntimeError("I couldn't find a place called %s" % city)
    p = places[0]
    unit = "fahrenheit" if str(units).lower().startswith("f") else "celsius"
    data = _get("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
        {"latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto", "forecast_days": 1,
         "temperature_unit": unit, "current": "temperature_2m,apparent_temperature,weather_code",
         "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"}))
    cur, day = data.get("current") or {}, data.get("daily") or {}
    code = int(cur.get("weather_code", 0))
    return {"city": p.get("name") or city, "temp": cur.get("temperature_2m"), "feels": cur.get("apparent_temperature"),
            "code": code, "text": WORDS.get(code, "clear"), "kind": weather_kind(code),
            "high": (day.get("temperature_2m_max") or [None])[0], "low": (day.get("temperature_2m_min") or [None])[0],
            "rain": (day.get("precipitation_probability_max") or [None])[0], "deg": "F" if unit == "fahrenheit" else "C"}


def weather_sentence(w):
    if not w:
        return ""
    s = "In %s it's %d degrees and %s" % (w["city"], round(w["temp"]), w["text"])
    if w.get("high") is not None and w.get("low") is not None:
        s += ", with a high of %d and a low of %d" % (round(w["high"]), round(w["low"]))
    if w.get("rain") is not None and w["rain"] >= 40:
        s += ". %d percent chance of rain, so take an umbrella" % round(w["rain"])
    return s + "."


def greeting_for(hour):
    if hour < 5:
        return "It's late"
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"


def reminders_today(reminders, now=None):
    """(overdue, later today) as lists of (time text, message)."""
    now = now or time.time()
    today = datetime.fromtimestamp(now).date()
    over, later = [], []
    for r in reminders:
        when = datetime.fromtimestamp(r["at"])
        item = (when.strftime("%I:%M %p").lstrip("0"), r.get("msg") or "reminder")
        if r["at"] <= now:
            over.append(item)
        elif when.date() == today:
            later.append(item)
    return over, later


def ago(t, now=None):
    d = (now or time.time()) - t
    if d < 3600:
        return "a little while ago"
    if d < 86400:
        return "earlier today" if datetime.fromtimestamp(t).date() == datetime.now().date() else "yesterday"
    days = int(d // 86400)
    return "yesterday" if days == 1 else "%d days ago" % days


def outfit_for(hour, kind=None):
    """Which outfit suits the hour and the weather."""
    if kind in ("rain", "storm", "snow", "fog"):
        return "ocean"
    if hour >= 22 or hour < 5:
        return "shadow"
    if hour < 9:
        return "golden"
    if hour < 17:
        return "forest"
    return "crimson"


def build(now, weather, reminders, notes_count, last, nox_name="Young Master"):
    dt = datetime.fromtimestamp(now)
    over, later = reminders_today(reminders, now)
    spoken = ["%s, %s. It's %s on %s." % (greeting_for(dt.hour), nox_name, dt.strftime("%I:%M %p").lstrip("0"),
                                           dt.strftime("%A, %B %d").replace(" 0", " "))]
    lines = ["%s  \u2022  %s" % (dt.strftime("%A, %B %d").replace(" 0", " "), dt.strftime("%I:%M %p").lstrip("0"))]
    if weather:
        spoken.append(weather_sentence(weather))
        lines.append("Weather: %s, %d\u00b0%s now (feels like %d\u00b0), high %d\u00b0 / low %d\u00b0%s" % (
            weather["text"], round(weather["temp"]), weather["deg"], round(weather["feels"] if weather["feels"] is not None else weather["temp"]),
            round(weather["high"] or 0), round(weather["low"] or 0),
            (", rain chance %d%%" % round(weather["rain"])) if weather.get("rain") is not None else ""))
    if over:
        spoken.append("You have %d missed reminder%s." % (len(over), "" if len(over) == 1 else "s"))
        lines += ["Missed: %s (%s)" % (m, t) for t, m in over[:4]]
    if later:
        spoken.append("Later today: " + "; ".join("%s at %s" % (m, t) for t, m in later[:3]) + ".")
        lines += ["Today: %s at %s" % (m, t) for t, m in later[:5]]
    if not over and not later:
        spoken.append("No reminders today.")
        lines.append("No reminders today.")
    if notes_count:
        lines.append("Notes: %d saved" % notes_count)
    if last:
        kind, text, t = last
        phrase = {"app": "you opened %s", "search": "you searched for %s", "video": "you were watching %s"}.get(kind, "you did %s") % text
        spoken.append("Last time, %s, %s." % (phrase, ago(t, now)))
        lines.append("Last time: %s (%s)" % (phrase, ago(t, now)))
    return " ".join(spoken), "\n".join(lines)
