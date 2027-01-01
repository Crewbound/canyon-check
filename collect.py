#!/usr/bin/env python3
"""Saves UDOT canyon counts, drive times and road posts to data/data.json.

Standard library only. UDOT keeps about 48 hours of counts, so each run
backfills anything missed since the last one.
"""
import json, re, statistics, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta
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
KEEP_DAYS = 150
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


# Words that, coming before "full", mean it isn't full right now ("could be full", "if lots are full").
NOT_YET = re.compile(r"(\b(not|no longer|if|when|once|before|until|could|may|might|expect(ed)?|likely|will|almost|nearly|near|close to)\b"
                     r"|n['’]t\b).*\bfull\b", re.I)
NOT_NOW = re.compile(r"\b(reservations?|yesterday|full (details|info|information|list|map|requirements|schedule|traction))\b", re.I)
HAS_ROOM = re.compile(r"\b(open|available|space|spaces|room)\b", re.I)


def full_resorts(post):
    """Resorts this post says are full right now."""
    found = set()
    for s in re.split(r"(?<=[.!?])\s+|\n", "\n".join(post["text"])):
        # "Alta lots are full, but Snowbird is open": judge each part on its own.
        parts = re.split(r"[,;]|\bbut\b|\bwhile\b", s, flags=re.I) if HAS_ROOM.search(s) else [s]
        if not re.search(r"parking|\blots?\b|\bfull:", s, re.I) or NOT_NOW.search(s):
            continue
        for part in parts:
            if re.search(r"\bfull\b", part, re.I) and not NOT_YET.search(part) and not HAS_ROOM.search(part):
                found |= {r for r in RESORTS if re.search(rf"\b{r}\b", part, re.I)}
    return found


def add_posts(data, now):
    posts = parse_posts(get(POSTS), now)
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
    day = at.date().isoformat()
    if not any(f["day"] == day and f["resort"] == resort for f in data["fulls"]):
        data["fulls"].append({"day": day, "resort": resort, "min": at.hour * 60 + at.minute})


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
    data.pop("alta", None)
    a = parse_alta(get(ALTA), now)
    if not a:
        return
    data["alta"] = {"text": a["text"], "more": a["more"], "t": now.isoformat(timespec="minutes")}
    # Only count it if Alta switched it to full today, and use that time rather than ours.
    full = re.search(r"\bfull\b", a["text"], re.I) and not NOT_YET.search(a["text"])
    if full and a["changed"] and a["changed"].date() == now.date():
        record_full(data, "Alta", a["changed"])


def add_cams(data, now):
    """Once a day, look up the current video ID for each lot camera by its title."""
    if data.get("camday") == now.date().isoformat():
        return
    titles = {}
    for channel in {c for c, _ in CAMS.values()}:
        page = get(f"https://www.youtube.com/{channel}/streams")
        for vid in list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', page)))[:20]:
            q = {"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"}
            try:
                titles.setdefault(channel, []).append((json.loads(get("https://www.youtube.com/oembed", q))["title"], vid))
            except (OSError, ValueError, KeyError):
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
    data["camday"] = now.date().isoformat()
    if missing:
        raise RuntimeError("no stream titled as expected for " + ", ".join(missing))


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
    errors = []
    for name, step in (("counts", lambda: add_counts(data)), ("times", lambda: add_times(data)),
                       ("posts", lambda: add_posts(data, now)), ("alta", lambda: add_alta(data, now)),
                       ("cams", lambda: add_cams(data, now))):
        try:
            step()
            data["ok"][name] = now.isoformat(timespec="minutes")
        except Exception as e:
            errors.append(f"{name}: {e}")
    learn(data)
    oldest = (now.date() - timedelta(days=KEEP_DAYS)).isoformat()
    for k in ("days", "times"):
        data[k] = {d: v for d, v in data[k].items() if d >= oldest}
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
