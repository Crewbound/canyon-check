#!/usr/bin/env python3
"""Saves UDOT canyon counts, drive times and road posts to data/data.json.

Standard library only. UDOT keeps about 48 hours of counts, so each run
backfills anything missed since the last one.
"""
import json, re, statistics, sys, time, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Denver")
OUT = Path(__file__).parent / "data" / "data.json"
BASE = "https://services.arcgis.com/pA2nEVnB6tquxgOW/arcgis/rest/services/"
COUNTS = BASE + "CC_VolumeHistoric/FeatureServer/0/query"
TIMES = BASE + "Roads_To_Recreation_Data_Public_View/FeatureServer/0/query"
POSTS = "https://cottonwoodcanyons.udot.utah.gov/road-information/"
ALTA = "https://www.alta.com/weather"
# Lot cameras are YouTube live streams whose video IDs change when a stream restarts.
CAMS = {"Solitude": ("@SolitudeMountain", "Moonbeam Parking Lot"),
        "Brighton": ("@brightonresort9647", "Molly Greens View"),
        "Brighton lot": ("@brightonresort9647", "Parking Lot - Brighton")}
# National Weather Service forecast spots, one near the top of each canyon.
SNOW = {"210": "40.5884,-111.6386", "190": "40.5980,-111.5832"}
# NWS hazard codes for winter weather, winter storm, blizzard, snow squall, ice storm and lake effect snow.
WINTER = {"WW", "WS", "BZ", "SQ", "IS", "LE"}
KEEP_DAYS = 150
# Busy days besides weekends. index.html has the same list (HOL); a test checks that they match.
HOLIDAYS = {"2027-01-18", "2027-02-15", *(f"2026-12-{d}" for d in range(18, 32)), *(f"2027-01-0{d}" for d in range(1, 4))}
# Top of UDOT's own gauge for each canyon: the full mark until a lot is reported full.
GAUGE = {"210": 3700, "190": 3000}
# The resort at the top of each canyon, whose drive times show whether the road is open.
TOP = {"210": "Alta", "190": "Brighton"}
RESORTS = {"Alta": "210", "Snowbird": "210", "Brighton": "190", "Solitude": "190"}


def get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "canyon-check (personal project)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def query(url, **params):
    rows = json.loads(get(url, {"f": "json", "returnGeometry": "false", **params}))
    if "error" in rows:
        raise RuntimeError(rows["error"])
    return [f["attributes"] for f in rows["features"]]


def split(ms):
    t = datetime.fromtimestamp(ms / 1000, TZ)
    return t.date().isoformat(), t.hour * 60 + t.minute


def add_counts(data):
    offset = 0
    while True:
        rows = query(COUNTS, where="1=1", outFields="FREEWAY_ID,TIME_ID,NET_VOLUME_ON_ROUTE",
                     orderByFields="TIME_ID,FREEWAY_ID", resultOffset=offset, resultRecordCount=1000)
        for r in rows:
            if r["TIME_ID"] is None or r["NET_VOLUME_ON_ROUTE"] is None:
                continue
            day, minute = split(r["TIME_ID"])
            if minute % 15 == 0:
                data["days"].setdefault(day, {}).setdefault(r["FREEWAY_ID"], {})[str(minute)] = \
                    round(r["NET_VOLUME_ON_ROUTE"])
        if len(rows) < 1000:
            return
        offset += len(rows)


def add_times(data):
    for r in query(TIMES, where="CANYON LIKE '%Cottonwood%' AND DIRECTION='Up'",
                   outFields="Label,Current_Travel_Time__min_,LATEST_LOCAL_DATETIME"):
        if r["Current_Travel_Time__min_"] is None or not r["LATEST_LOCAL_DATETIME"]:
            continue
        day, minute = split(r["LATEST_LOCAL_DATETIME"])
        data["times"].setdefault(day, {}).setdefault(r["Label"], {})[str(minute // 15 * 15)] = \
            r["Current_Travel_Time__min_"]


class Lines(HTMLParser):
    """Visible text, one entry per paragraph, heading or line break."""
    BREAK = {"p", "br", "div", "h1", "h2", "h3", "h4", "h5", "li"}

    def __init__(self):
        super().__init__()
        self.lines, self.skip = [""], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in self.BREAK:
            self.lines.append("")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
        if tag in self.BREAK:
            self.lines.append("")

    def handle_data(self, text):
        if not self.skip:
            self.lines[-1] += text


STAMP = re.compile(r"^(?:(\d{1,2}):(\d{2})\s*([ap])m\s+(\d{1,2})/(\d{1,2})"
                   r"|(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})\s*([ap])m)$", re.I)
END = re.compile(r"^(Traffic Information|Traffic Cameras|UDOT (Road )?Signs)", re.I)


def parse_posts(html, now):
    p = Lines()
    p.feed(html)
    posts, cur, seen = [], None, set()
    for line in (re.sub(r"\s+", " ", x).strip() for x in p.lines):
        if not line:
            continue
        m = STAMP.match(line)
        if m:
            h, mi, ap, mo, d = m.group(1, 2, 3, 4, 5) if m.group(1) else m.group(8, 9, 10, 6, 7)
            hour = int(h) % 12 + (12 if ap.lower() == "p" else 0)
            t = datetime(now.year, int(mo), int(d), hour, int(mi), tzinfo=TZ)
            if t > now + timedelta(days=2):
                t = t.replace(year=now.year - 1)
            cur = {"t": t.isoformat(timespec="minutes"), "text": []}
            posts.append(cur)
        elif END.match(line):
            cur = None
        elif cur is not None:
            cur["text"].append(line)
    out = []
    for x in posts:
        key = (x["t"], " ".join(x["text"]))
        if x["text"] and key not in seen:
            seen.add(key)
            out.append(x)
    return out


# Words that, coming before "full", mean it isn't full right now ("could be full", "80% full", "usually full").
NOT_YET = re.compile(r"(\b(not|no longer|if|when|once|before|until|could|may|might|expect(ed)?|likely|will|almost|nearly|near"
                     r"|close to|half|quarter|usually|typically|often|was|were|after being|anticipate|plan for)\b"
                     r"|n['’]t\b|%|\d/\d).*\bfull\b", re.I)
# Full something else: reservations, buses, park-and-rides, a "full closure", "full details".
NOT_NOW = re.compile(r"\b(reservations?|yesterday|(park[ -](and|&|n)[ -]ride|bus(es)?)\b[^,;]*\bfull|full\b[^,;]*\bpark[ -](and|&|n)[ -]ride"
                     r"|full (closure|details|info|information|list|map|requirements|schedule|traction))\b", re.I)
HAS_ROOM = re.compile(r"(?<!\bno )\b(open|spaces?|room)\b"
                      r"|(?<!\bno )(?<!\bno space )(?<!\bno spaces )(?<!\bno room )(?<!\bno parking )(?<!\bno parking is )\bavailable\b", re.I)


JUST_A_RESORT = re.compile(rf"\W*(and\s+)?({'|'.join(RESORTS)})(\s+(ski area|resort|parking|lots?))*\W*", re.I)


def full_resorts(post):
    """Resorts this post says are full right now."""
    found = set()
    for s in re.split(r"(?<=[.!?])\s+|\n", "\n".join(post["text"])):
        # "Alta lots are full, but Snowbird is open": judge each part on its own.
        parts = re.split(r"[,;]|\bbut\b|\bwhile\b", s, flags=re.I) if HAS_ROOM.search(s) else [s]
        if not re.search(r"parking|\blots?\b|\bfull:|:\s*full\b", s, re.I) or NOT_NOW.search(s):
            continue
        for part in parts:
            if re.search(r"\bfull\b", part, re.I) and not NOT_YET.search(part) and not HAS_ROOM.search(part):
                # "Brighton is FULL, head to Solitude": look before "full", or right after "full:" or "full for",
                # and no further than a comma unless the next bit is only a resort's name ("Alta, Snowbird lots").
                before, after = re.split(r"\bfull\b", part, maxsplit=1, flags=re.I)
                *more, before = re.split(r"[,;]", before)
                after, *rest = re.split(r"[,;]", after if re.match(r":|\s+(for|at|in)\b", after, re.I) else "")
                more = [x for x in more + rest if JUST_A_RESORT.fullmatch(x)]
                names = " ".join([before, after, *more])
                found |= {r for r in RESORTS if re.search(rf"\b{r}\b", names, re.I)}
    return found


def add_posts(data, now):
    page = get(POSTS)
    posts = parse_posts(page, now)
    # UDOT says an empty feed means no alerts, so only a missing feed is a failure.
    if not posts and "Road and Parking Status Updates" not in page:
        raise RuntimeError("no status feed found on UDOT's road page")
    data["posts"] = posts[:12]
    known = {(f["day"], f["resort"]): f for f in data["fulls"]}
    for p in posts:
        t = datetime.fromisoformat(p["t"])
        for r in full_resorts(p):
            key, minute = (t.date().isoformat(), r), t.hour * 60 + t.minute
            if key not in known:
                known[key] = {"day": key[0], "resort": r, "min": minute}
            else:
                known[key]["min"] = min(known[key]["min"], minute)
    data["fulls"] = sorted(known.values(), key=lambda f: (f["day"], f["resort"]))


def record_full(data, resort, at):
    day, minute = at.date().isoformat(), at.hour * 60 + at.minute
    old = next((f for f in data["fulls"] if f["day"] == day and f["resort"] == resort), None)
    if old:
        old["min"] = min(old["min"], minute)
    else:
        data["fulls"].append({"day": day, "resort": resort, "min": minute})


def parse_alta(html, now):
    """Alta's parking alert, or None if it is switched off or expired.

    The page fills it in with JavaScript from a "window.Alta = {...}" block. Its times are Utah time.
    Alta swaps in a second alert for the afternoon, and leaves old expiry dates on alerts that
    aren't on a schedule ("publishable"), so those dates are ignored.
    """
    start = re.search(r"window\.Alta\s*=\s*", html)
    if not start:
        raise RuntimeError("no window.Alta data found on Alta's page")
    alerts = json.JSONDecoder().raw_decode(html, start.end())[0]["alerts"]
    a = next((x for x in alerts if x["type"] == "parking-status"), None)
    if not a:
        raise RuntimeError("no parking status found on Alta's page")

    def when(key):
        return datetime.fromisoformat(a[key]).replace(tzinfo=TZ) if a.get(key) else None

    if not a["enabled"] or not a["status"] or (a["publishable"] and when("expire_at") and when("expire_at") < now):
        return None
    return {"text": a["status"].strip(), "more": re.sub(r"<[^>]+>", "", a.get("message") or "").strip(),
            "changed": when("updated_at")}


def add_alta(data, now):
    a = parse_alta(get(ALTA), now)
    data.pop("alta", None)
    if not a:
        return
    data["alta"] = {"text": a["text"], "more": a["more"], "t": now.isoformat(timespec="minutes"),
                    "changed": a["changed"] and a["changed"].isoformat(timespec="minutes")}
    # Only count it if Alta switched it to full today, and use that time rather than ours.
    full = re.search(r"\bfull\b", a["text"], re.I) and not NOT_YET.search(a["text"]) \
        and not NOT_NOW.search(a["text"])
    if full and a["changed"] and a["changed"].date() == now.date():
        record_full(data, "Alta", a["changed"])


def add_cams(data, now):
    """Once a day, look up the current video ID for each lot camera by its title."""
    if data.get("camday") == now.date().isoformat():
        return
    titles, failed, stop = {}, False, time.monotonic() + 60  # a slow YouTube mustn't use up the whole run
    for channel in {c for c, _ in CAMS.values()}:
        try:
            page = get(f"https://www.youtube.com/{channel}/streams")
        except OSError:
            failed = True
            continue
        for vid in list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', page)))[:20]:
            if time.monotonic() > stop:
                failed = True
                break
            q = {"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"}
            try:
                titles.setdefault(channel, []).append((json.loads(get("https://www.youtube.com/oembed", q))["title"], vid))
            except (OSError, ValueError, KeyError):
                failed = True
                continue
    missing = []
    for name, (channel, title) in CAMS.items():
        hit = next((v for t, v in titles.get(channel, []) if title.lower() in t.lower()), None)
        if hit:
            data.setdefault("cams", {})[name] = hit
        else:
            missing.append(name)
    if not titles:
        raise RuntimeError("no live streams found")
    if not (missing and failed):  # a camera missing because YouTube failed is worth another try today
        data["camday"] = now.date().isoformat()
    if missing:
        raise RuntimeError("no stream titled as expected for " + ", ".join(missing))


def hours(text):
    """Length of an ISO duration such as PT6H or P1DT12H."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?)?", text)
    if not m or not any(m.groups()):
        raise RuntimeError(f"unexpected forecast period {text}")
    return int(m[1] or 0) * 24 + int(m[2] or 0)


def forecast_parts(layer, unit, start, end):
    """(value, seconds inside, seconds long) for each forecast period overlapping the two times.

    Empty if the forecast doesn't cover all of it.
    """
    if layer["uom"] != unit:
        raise RuntimeError(f"unexpected forecast unit {layer['uom']}, not {unit}")
    parts = []
    for v in layer["values"]:
        when, length = v["validTime"].split("/")
        a = datetime.fromisoformat(when)
        b = a + timedelta(hours=hours(length))
        inside = (min(b, end) - max(a, start)).total_seconds()
        if inside > 0 and v["value"] is not None:
            parts.append((v["value"], inside, (b - a).total_seconds()))
    return parts if sum(p[1] for p in parts) >= (end - start).total_seconds() else []


def snow_between(layer, start, end):
    """Inches forecast between two times, or None if the forecast doesn't cover all of it."""
    parts = forecast_parts(layer, "wmoUnit:mm", start, end)
    return round(sum(v * inside / long for v, inside, long in parts) / 25.4, 1) if parts else None


def nws(url, seen):
    """A forecast page, asked for once per run even if it failed: snow and weather share them."""
    if url not in seen:
        try:
            seen[url] = json.loads(get(url))
        except Exception as e:
            seen[url] = e
    if isinstance(seen[url], Exception):
        raise seen[url]
    return seen[url]


def forecast(canyon, seen):
    point = nws("https://api.weather.gov/points/" + SNOW[canyon], seen)
    return nws(point["properties"]["forecastGridData"], seen)["properties"]


def add_snow(data, now, seen=None):
    """Forecast snow for the next two days, in the forecast's own 12-hour halves.

    They split at 5am and 5pm Utah time in winter. A day's forecast is left alone once that day starts,
    so the log keeps what was forecast beforehand.
    """
    failed, seen = [], {} if seen is None else seen
    for canyon in SNOW:
        try:
            layer = forecast(canyon, seen)["snowfallAmount"]
            for ahead in (1, 2):
                day = now.date() + timedelta(days=ahead)
                start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
                mid, end = start + timedelta(hours=12), start + timedelta(hours=24)
                night, by_day = snow_between(layer, start, mid), snow_between(layer, mid, end)
                if night is None or by_day is None:
                    continue  # keep the last forecast that covered the whole day
                data.setdefault("snow", {}).setdefault(day.isoformat(), {})[canyon] = {
                    "night": night, "day": by_day, "split": mid.astimezone(TZ).hour * 60,
                    "at": now.isoformat(timespec="minutes")}
        except Exception as e:
            failed.append(f"{canyon}: {e}")
    if failed:
        raise RuntimeError("; ".join(failed))


def weather_block(grid, start, end):
    """Forecast between two times. A field the forecast doesn't fully cover is None, never 0."""
    def parts(name, unit):
        layer = grid.get(name) or {}
        return forecast_parts(layer, unit, start, end) if layer.get("values") else []  # an empty layer has no unit

    snow = grid.get("snowfallAmount") or {}
    temp = parts("temperature", "wmoUnit:degC")
    gust, vis = parts("windGust", "wmoUnit:km_h-1"), parts("visibility", "wmoUnit:m")
    return {"snow": snow_between(snow, start, end) if snow.get("values") else None,
            "temp": round(sum(v * s for v, s, _ in temp) / sum(s for _, s, _ in temp) * 9 / 5 + 32, 1) if temp else None,
            "gust": round(max(v for v, *_ in gust) / 1.609344, 1) if gust else None,
            "vis": round(min(v for v, *_ in vis) / 1609.344, 1) if vis else None}


def winter_hazard(grid, start, end):
    for v in (grid.get("hazards") or {}).get("values", []):
        when, length = v["validTime"].split("/")
        a = datetime.fromisoformat(when)
        if a < end and a + timedelta(hours=hours(length)) > start and any(h["phenomenon"] in WINTER for h in v["value"] or []):
            return True
    return False


def add_weather(data, now, seen=None):
    """Forecast for today and the next two days in 3-hour blocks, for working out when to leave.

    Unlike the snow above, today's keeps updating. Blocks that are over, and anything the forecast
    no longer covers, keep what was saved before.
    """
    failed, seen = [], {} if seen is None else seen
    for canyon in SNOW:
        try:
            grid, days = forecast(canyon, seen), {}
            for ahead in (0, 1, 2):
                day = now.date() + timedelta(days=ahead)
                # Clock times turned into UTC, so blocks are the right length when the clocks change.
                edges = [datetime(day.year, day.month, day.day, h, tzinfo=TZ).astimezone(timezone.utc) for h in range(0, 24, 3)]
                after = day + timedelta(days=1)
                edges.append(datetime(after.year, after.month, after.day, tzinfo=TZ).astimezone(timezone.utc))
                fresh = [weather_block(grid, a, b) for a, b in zip(edges, edges[1:])]
                if all(v is None for block in fresh for v in block.values()):
                    continue  # nothing about this day, so keep the last forecast that had it
                old = data.get("weather", {}).get(day.isoformat(), {}).get(canyon, {})
                blocks = []
                for i, new in enumerate(fresh):
                    was = old["blocks"][i] if old else {}
                    first, second = (was, new) if edges[i + 1] <= now else (new, was)
                    blocks.append({"from": i * 180, "to": i * 180 + 180,
                                   **{k: second.get(k) if first.get(k) is None else first[k] for k in new}})
                # The forecast drops an advisory once it ends, so one already seen today still counts.
                seen_today = ahead == 0 and old.get("advisory") and old["at"][:10] == day.isoformat()
                days[day.isoformat()] = {"at": now.isoformat(timespec="minutes"), "blocks": blocks,
                                         "advisory": bool(seen_today) or winter_hazard(grid, edges[0], edges[-1])}
            for day, entry in days.items():
                data.setdefault("weather", {}).setdefault(day, {})[canyon] = entry
        except Exception as e:
            failed.append(f"{canyon}: {e}")
    if failed:
        raise RuntimeError("; ".join(failed))


def busy(day):
    return date.fromisoformat(day).weekday() >= 5 or day in HOLIDAYS


def day_shape(points, mark):
    """When cars first pass half the full mark and the mark itself, and the peak."""
    peak_at, peak = max(points, key=lambda p: p[1])
    return {"half": next((m for m, v in points if v >= mark / 2), None),
            "fills": next((m for m, v in points if v >= mark), None), "peak": round(peak), "peakAt": peak_at}


def whole_day(vols):
    """A day's counts from 5am to 6pm as [minute, cars], or None if more than an hour is missing.

    Shorter gaps are filled with a straight line, so one missing count can't bend an average of several days.
    """
    points = sorted([int(m), v] for m, v in vols.items() if 300 <= int(m) <= 1080)
    minutes = [m for m, _ in points]
    gaps = [b - a for a, b in zip([300] + minutes, minutes + [1080])]
    if not points or max(gaps) > 60:
        return None
    filled = [[m, x + (y - x) * (m - a) / (b - a)] for (a, x), (b, y) in zip(points, points[1:]) for m in range(a, b, 15)]
    return filled + [points[-1]]


def closed_morning(data, day, canyon):
    """True if UDOT showed both approaches to the top resort closed for half an hour or more, 7am to noon."""
    times = [t for label, t in data["times"].get(day, {}).items() if label.endswith(" to " + TOP[canyon])]
    shut = [m for m in set().union(*times) if 420 <= int(m) < 720 and all(t.get(m, 0) < 0 for t in times)]
    return len(shut) >= 2


def predict(data, day, canyon, now):
    """A typical day: the average of saved days like this one (weekend or holiday, or weekday)."""
    past = {d: whole_day(v.get(canyon, {})) for d, v in data["days"].items() if d < now.date().isoformat()}
    today = data["days"].get(now.date().isoformat(), {}).get(canyon, {})
    if whole_day(today):
        past[now.date().isoformat()] = whole_day(today)
    past = {d: p for d, p in past.items() if p and not closed_morning(data, d, canyon)}
    alike = {d: p for d, p in past.items() if busy(d) == busy(day)}
    use = alike or past
    if not use:
        return None
    seen = {}
    for points in use.values():
        for m, v in points:
            seen.setdefault(m, []).append(v)
    curve = [[m, round(statistics.mean(v))] for m, v in sorted(seen.items())]
    # The lot that fills first sets the mark. A learned one wins a tie.
    mark, guess = min((data["marks"][r]["cars"], False) if r in data["marks"] else (GAUGE[canyon], True)
                      for r in RESORTS if RESORTS[r] == canyon)
    return {"made": now.isoformat(timespec="minutes"), "n": len(use), "alike": bool(alike), "mark": mark,
            "learned": not guess, **day_shape(curve, mark), "curve": curve}


def update_log(data, now):
    """Save predictions for the next two days, and what really happened on past ones.

    Each run replaces a day's prediction until that day starts, so the last one made beforehand is kept.
    """
    log, today = data.setdefault("log", {}), now.date().isoformat()
    for ahead in (1, 2):
        day = (now.date() + timedelta(days=ahead)).isoformat()
        for canyon in GAUGE:
            p = predict(data, day, canyon, now)
            if p:
                log.setdefault(day, {})[canyon] = p
    for day, canyons in log.items():
        for canyon, p in canyons.items():
            if day <= today:
                p.pop("curve", None)  # only needed for drawing upcoming days
            points = whole_day(data["days"].get(day, {}).get(canyon, {}))
            if day < today and points:
                p["actual"] = {**day_shape(points, p["mark"]),
                               "full": {f["resort"]: f["min"] for f in data["fulls"]
                                        if f["day"] == day and RESORTS[f["resort"]] == canyon}}
                p["closed"] = closed_morning(data, day, canyon)
    data["accuracy"] = {c: a for c in GAUGE if (a := accuracy(log, c))}


def accuracy(log, canyon):
    """How far off the half-full time was over the last 10 scored days, leaving out road closures."""
    done = [log[d][canyon] for d in sorted(log) if log[d].get(canyon, {}).get("actual") and not log[d][canyon]["closed"]][-10:]
    off = [abs(p["half"] - p["actual"]["half"]) for p in done if None not in (p["half"], p["actual"]["half"])]
    wrong = sum((p["half"] is None) != (p["actual"]["half"] is None) for p in done)
    return {"days": len(done), "timed": len(off), "typical": round(statistics.median(off)) if off else None,
            "worst": max(off, default=None), "wrong": wrong} if done else None


def learn(data):
    """Cars in the canyon when each lot was reported full: the median is its 'full' mark."""
    marks = {}
    for f in data["fulls"]:
        vols = data["days"].get(f["day"], {}).get(RESORTS[f["resort"]], {})
        near = min(vols, key=lambda m: abs(int(m) - f["min"]), default=None)
        if near is not None and abs(int(near) - f["min"]) <= 30:
            f["cars"] = vols[near]
        if f.get("cars"):
            marks.setdefault(f["resort"], []).append(f["cars"])
    data["marks"] = {r: {"cars": round(statistics.median(v)), "n": len(v)} for r, v in marks.items()}


def main():
    now = datetime.now(TZ)
    data = {"days": {}, "times": {}, "posts": [], "fulls": [], "marks": {}}
    if OUT.exists():
        data.update(json.loads(OUT.read_text("utf-8")))
    data.setdefault("ok", {})
    errors, seen = [], {}
    for name, step in (("counts", lambda: add_counts(data)), ("times", lambda: add_times(data)),
                       ("posts", lambda: add_posts(data, now)), ("alta", lambda: add_alta(data, now)),
                       ("cams", lambda: add_cams(data, now)), ("snow", lambda: add_snow(data, now, seen)),
                       ("weather", lambda: add_weather(data, now, seen)),
                       ("learn", lambda: learn(data)), ("log", lambda: update_log(data, now))):
        try:
            step()
            data["ok"][name] = now.isoformat(timespec="minutes")
        except Exception as e:
            errors.append(f"{name}: {e}")
    oldest = (now.date() - timedelta(days=KEEP_DAYS)).isoformat()
    for k in ("days", "times", "log", "snow", "weather"):
        data[k] = {d: v for d, v in data.get(k, {}).items() if d >= oldest}
    OUT.parent.mkdir(exist_ok=True)
    # Write beside it, then swap, so a crash can't leave data.json empty.
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), "utf-8")
    tmp.replace(OUT)
    print(f"{len(data['days'])} days, {len(data['posts'])} posts, {len(data['fulls'])} full-lot reports")
    for e in errors:
        print("FAILED", e, file=sys.stderr)
    if data["ok"].get("counts") != now.isoformat(timespec="minutes"):
        sys.exit(1)


if __name__ == "__main__":
    main()
