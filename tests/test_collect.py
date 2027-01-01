"""Run from the project folder with: python -m unittest discover tests

Samples are real responses saved on Jan 1, 2027, trimmed to the parts the collector reads.
"""
import json, re, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import collect

SAMPLES = Path(__file__).parent / "samples"
NOON = datetime(2027, 1, 1, 12, 0, tzinfo=collect.TZ)


def sample(name):
    return (SAMPLES / name).read_text("utf-8")


def empty():
    return {"days": {}, "times": {}, "posts": [], "fulls": [], "marks": {}, "ok": {}}


def fake_get(url, params=None):
    """Stands in for the network: a saved response for every site."""
    streams = json.loads(sample("streams.json"))
    if "api.weather.gov" in url:
        if "/points/" in url:
            name = "nws_alta" if url.endswith(collect.SNOW["210"]) else "nws_brighton"
            return json.dumps({"properties": {"forecastGridData": "https://api.weather.gov/" + name}})
        return sample(url.split("/")[-1] + ".json")
    if "oembed" in url:
        vid = params["url"].split("=")[1]
        return json.dumps({"title": next(t for s in streams.values() for v, t in s if v == vid)})
    if "youtube" in url:
        return "".join(f'"videoId":"{v}"' for v, _ in streams[url.split("/")[3]])
    return sample({collect.COUNTS: "counts.json", collect.TIMES: "times.json",
                   collect.POSTS: "udot_posts.html", collect.ALTA: "alta_morning.html"}[url])


class FullPosts(unittest.TestCase):
    def check(self, want, *lines):
        self.assertEqual(collect.full_resorts({"text": list(lines)}), set(want), lines)

    def test_real_full_posts(self):
        self.check(["Brighton"], "🅿️ SR-190 UPDATE", "❌ FULL: Brighton Resort parking")
        self.check(["Alta"], "🅿️ SR-210: Parking is FULL for Alta Ski Area and AltaCentral, plan wisely today.")
        self.check(["Snowbird"], "Parking at Snowbird in free and paid lots is now FULL")
        self.check(["Brighton"], "Brighton Resort parking lot is FULL, adjust your travel plans accordingly.")

    def test_made_up_full_posts(self):
        self.check(["Alta", "Snowbird"], "Alta and Snowbird parking lots are full.")
        self.check(["Solitude"], "Solitude parking is FULL, do not drive up until later.")
        self.check(["Alta"], "Alta parking is full, Snowbird still has space.")
        self.check(["Alta"], "❌ FULL: Alta")
        self.check(["Brighton"], "PARKING UPDATE", "Brighton: FULL")
        self.check(["Brighton"], "Brighton parking is full with no spaces available.")
        self.check(["Alta"], "Buses are running, Alta parking is full.")

    def test_only_the_full_resort_is_marked(self):
        self.check(["Brighton"], "Brighton parking is FULL, head to Solitude instead.")
        self.check(["Brighton"], "Brighton parking is full, Solitude is filling fast.")
        self.check(["Alta"], "Alta parking is full but Snowbird still has parking.")
        self.check(["Brighton"], "Parking is FULL at Brighton, head to Solitude instead.")
        self.check(["Brighton"], "❌ FULL: Brighton Resort parking, consider Solitude")
        self.check(["Alta"], "Parking is FULL for Alta Ski Area, Snowbird is filling fast.")
        self.check(["Brighton"], "Solitude parking is filling fast, Brighton parking is full.")
        self.check(["Brighton"], "Brighton parking is full, use the park and ride lots.")
        self.check(["Brighton"], "Brighton parking is full with no parking available.")
        self.check(["Alta", "Snowbird"], "Alta, Snowbird lots are full")
        self.check(["Alta", "Snowbird", "Brighton"], "Alta, Snowbird, and Brighton lots are full.")
        self.check(["Alta", "Snowbird"], "FULL: Alta, Snowbird parking")

    def test_lookalikes(self):
        for text in ("Wait for the bus (Alta parking could fill before you reach your destination)",
                     "Alta parking could be full by 9am.", "Alta parking is not full.", "Alta lots aren’t full yet.",
                     "Brighton parking is almost full.", "If Solitude lots are full, take the bus.",
                     "Arrive before Snowbird parking is full.", "Alta parking reservations are full today.",
                     "Brighton parking was full yesterday.", "Click for full details on Alta parking.",
                     "Snowbird parking is no longer full.",
                     "Snowbird parking is 80% full.", "Solitude lots are about 3/4 full.", "Brighton lots are half full.",
                     "Brighton parking is usually full by 9am.", "Alta parking lots were full by 8:30am last Saturday.",
                     "Brighton parking has reopened after being full.", "Plan for full parking lots at Alta this weekend.",
                     "Park and ride lot for Brighton buses is full.", "Buses to Alta are full, park at the 9400 S lot.",
                     "Full closure of SR-210 at the Alta parking lots.", "Parking is full."):
            self.check([], text)


class Posts(unittest.TestCase):
    def test_real_page(self):
        posts = collect.parse_posts(sample("udot_posts.html"), NOON)
        self.assertEqual(len(posts), 10)
        self.assertEqual(posts[0]["t"], "2027-01-01T11:37-07:00")
        self.assertIn("❌ FULL: Brighton Resort parking", posts[0]["text"])
        self.assertEqual(posts[-1]["t"][:10], "2026-12-31")  # no year on the page: December is last year
        self.assertEqual([collect.full_resorts(p) for p in posts], [{"Brighton"}] + [set()] * 9)

    def test_full_report_is_kept_once_at_its_earliest_time(self):
        data = empty()
        with mock.patch.object(collect, "get", fake_get):
            collect.add_posts(data, NOON)
            collect.add_posts(data, NOON)
        self.assertEqual(data["fulls"], [{"day": "2027-01-01", "resort": "Brighton", "min": 697}])


    def test_empty_feed_is_fine_but_a_missing_feed_is_an_error(self):
        data = {**empty(), "posts": ["old"]}
        with mock.patch.object(collect, "get", lambda *a: "<h1>Down for maintenance</h1>"):
            self.assertRaises(RuntimeError, collect.add_posts, data, NOON)
        self.assertEqual(data["posts"], ["old"])
        with mock.patch.object(collect, "get", lambda *a: "<h2>Road and Parking Status Updates</h2>"):
            collect.add_posts(data, NOON)
        self.assertEqual(data["posts"], [])

    def test_fulls_from_earlier_days_are_kept(self):
        old = {"day": "2026-12-20", "resort": "Alta", "min": 600}
        data = {**empty(), "fulls": [old]}
        with mock.patch.object(collect, "get", fake_get):
            collect.add_posts(data, NOON)
        self.assertEqual([f["resort"] for f in data["fulls"]], ["Alta", "Brighton"])


class Alta(unittest.TestCase):
    def test_real_morning_and_afternoon(self):
        self.assertEqual(collect.parse_alta(sample("alta_morning.html"), NOON)["text"], "Reservation Req")
        self.assertEqual(collect.parse_alta(sample("alta_afternoon.html"), NOON.replace(hour=14))["text"], "Available")

    def test_expired_afternoon_alert_is_ignored(self):
        self.assertIsNone(collect.parse_alta(sample("alta_afternoon.html"), NOON.replace(hour=18)))

    def fulls(self, status, now, name="alta_afternoon.html"):
        data = empty()
        page = sample(name).replace('"Available"', json.dumps(status)).replace('"Reservation Req"', json.dumps(status))
        with mock.patch.object(collect, "get", lambda *a: page):
            collect.add_alta(data, now)
        return data["fulls"]

    def test_full_uses_the_time_alta_changed_it(self):
        self.assertEqual(self.fulls("Lots Full", NOON.replace(hour=15)), [{"day": "2027-01-01", "resort": "Alta", "min": 782}])
        self.assertEqual(self.fulls("Almost Full", NOON.replace(hour=15)), [])
        self.assertEqual(self.fulls("Lots Full", NOON, "alta_morning.html"), [])  # last changed two days earlier

        self.assertEqual(self.fulls("Reservations Full", NOON.replace(hour=15)), [])
        self.assertEqual(self.fulls("75% Full", NOON.replace(hour=15)), [])

    def test_earliest_full_time_wins(self):
        data = {**empty(), "fulls": [{"day": "2027-01-01", "resort": "Alta", "min": 690}]}
        collect.record_full(data, "Alta", NOON.replace(hour=9))
        collect.record_full(data, "Alta", NOON)
        self.assertEqual(data["fulls"], [{"day": "2027-01-01", "resort": "Alta", "min": 540}])

    def test_failed_check_keeps_the_last_status(self):
        data = {**empty(), "alta": {"text": "Available"}}
        with mock.patch.object(collect, "get", mock.Mock(side_effect=OSError)):
            self.assertRaises(OSError, collect.add_alta, data, NOON)
        self.assertEqual(data["alta"]["text"], "Available")

    def test_changed_page_is_an_error_not_a_guess(self):
        with self.assertRaises(RuntimeError):
            collect.parse_alta("<html>Parking</html>", NOON)


class Snow(unittest.TestCase):
    def test_real_forecast(self):
        data = empty()
        with mock.patch.object(collect, "get", fake_get):
            collect.add_snow(data, NOON)
        # 12.7 mm is 0.5 in; 68.58 + 119.38 mm is 7.4 in
        self.assertEqual({k: data["snow"]["2027-01-02"]["210"][k] for k in ("night", "day", "split")},
                         {"night": 0.5, "day": 7.4, "split": 300})
        self.assertEqual(sorted(data["snow"]), ["2027-01-02", "2027-01-03"])

    def layer(self, *values):
        return {"uom": "wmoUnit:mm", "values": [{"validTime": t, "value": v} for t, v in values]}

    def test_one_canyon_failing_does_not_stop_the_other(self):
        data = empty()

        def get(url, params=None):
            if url.endswith("nws_alta"):
                raise OSError("500")
            return fake_get(url, params)
        with mock.patch.object(collect, "get", get):
            self.assertRaises(RuntimeError, collect.add_snow, data, NOON)
        self.assertEqual(list(data["snow"]["2027-01-02"]), ["190"])

    def test_uncovered_evening_keeps_the_last_forecast(self):
        data = empty()
        with mock.patch.object(collect, "get", fake_get):
            collect.add_snow(data, NOON)
            before = json.dumps(data["snow"]["2027-01-03"])
            grid = json.loads(sample("nws_alta.json"))
            grid["properties"]["snowfallAmount"]["values"] = []
        with mock.patch.object(collect, "get", lambda u, p=None: fake_get(u) if "/points/" in u else json.dumps(grid)):
            collect.add_snow(data, NOON.replace(hour=20))
        self.assertEqual(json.dumps(data["snow"]["2027-01-03"]), before)

    def test_gaps_are_unknown_not_zero(self):
        a = datetime(2027, 1, 2, tzinfo=timezone.utc)
        b = a + timedelta(hours=12)
        full = ("2027-01-02T00:00:00+00:00/PT6H", 25.4), ("2027-01-02T06:00:00+00:00/PT6H", 0)
        self.assertEqual(collect.snow_between(self.layer(*full), a, b), 1.0)
        self.assertIsNone(collect.snow_between(self.layer(full[0]), a, b))
        self.assertIsNone(collect.snow_between(self.layer(full[0], (full[1][0], None)), a, b))

    def test_wrong_unit_is_an_error(self):
        a = datetime(2027, 1, 2, tzinfo=timezone.utc)
        self.assertRaises(RuntimeError, collect.snow_between, {"uom": "wmoUnit:m", "values": []}, a, a + timedelta(hours=6))

    def test_period_lengths(self):
        self.assertEqual([collect.hours(x) for x in ("PT6H", "P1D", "P1DT12H")], [6, 24, 36])
        self.assertRaises(RuntimeError, collect.hours, "PT30M")


class Weather(unittest.TestCase):
    EMPTY = {"snow": None, "temp": None, "gust": None, "vis": None}

    def add(self, data, now, **layers):
        """Runs add_weather with both canyons' sample forecast, or with these layers in place of it."""
        def get(url, params=None):
            return json.dumps({"properties": layers}) if layers and "/points/" not in url else fake_get(url, params)
        with mock.patch.object(collect, "get", get):
            collect.add_weather(data, now)
        return data["weather"]

    def layer(self, unit, *values):
        return {"uom": "wmoUnit:" + unit, "values": [{"validTime": t, "value": v} for t, v in values]}

    def hazard(self, when, *codes):
        return {"values": [{"validTime": when, "value": [{"phenomenon": c, "significance": "Y"} for c in codes]}]}

    def values(self, block):
        return {k: block[k] for k in self.EMPTY}

    def test_real_forecast(self):
        w = self.add(empty(), NOON)
        self.assertEqual(sorted(w), ["2027-01-01", "2027-01-02", "2027-01-03"])
        for canyons in w.values():
            self.assertEqual(sorted(canyons), ["190", "210"])
            for c in canyons.values():
                self.assertEqual(sorted(c), ["advisory", "at", "blocks"])
                self.assertEqual([(b["from"], b["to"]) for b in c["blocks"]], [(m, m + 180) for m in range(0, 1440, 180)])
        sat = w["2027-01-02"]["210"]
        self.assertEqual(sat["at"], "2027-01-01T12:00-07:00")
        # 6-9am is all inside 5-11am, when 68.58 mm is due: half of that is 1.35 in
        self.assertAlmostEqual(sat["blocks"][2]["snow"], 1.35, delta=0.051)
        self.assertEqual([w[d]["210"]["advisory"] for d in sorted(w)], [True, True, True])  # 11pm Friday to 5am Sunday
        self.assertIsNone(w["2027-01-03"]["210"]["blocks"][2]["vis"])  # visibility is only forecast for a day and a half
        self.assertIsNotNone(w["2027-01-03"]["210"]["blocks"][2]["gust"])

    def test_units_and_how_each_field_is_combined(self):
        # 6-9am Utah time is 13:00-16:00 UTC
        w = self.add(empty(), NOON, snowfallAmount=self.layer("mm", ("2027-01-02T12:00:00+00:00/PT6H", 50.8)),
                     temperature=self.layer("degC", ("2027-01-02T13:00:00+00:00/PT1H", 0), ("2027-01-02T14:00:00+00:00/PT2H", -15)),
                     windGust=self.layer("km_h-1", ("2027-01-02T12:00:00+00:00/PT2H", 80.4672), ("2027-01-02T14:00:00+00:00/PT3H", 16)),
                     visibility=self.layer("m", ("2027-01-02T13:00:00+00:00/PT2H", 16093.44), ("2027-01-02T15:00:00+00:00/PT1H", 804.672)))
        blocks = w["2027-01-02"]["190"]["blocks"]
        self.assertEqual(blocks[2], {"from": 360, "to": 540, "snow": 1.0, "temp": 14.0, "gust": 50.0, "vis": 0.5})
        self.assertEqual(self.values(blocks[1]), self.EMPTY)  # only partly covered
        self.assertFalse(w["2027-01-02"]["190"]["advisory"])

    def test_missing_layers_are_unknown_not_zero(self):
        w = self.add(empty(), NOON, windGust=self.layer("km_h-1", ("2027-01-02T00:00:00+00:00/P1D", 0)),
                     snowfallAmount={"values": []}, temperature=self.layer("degC", ("2027-01-02T00:00:00+00:00/P1D", None)))
        self.assertEqual(self.values(w["2027-01-02"]["210"]["blocks"][2]), {**self.EMPTY, "gust": 0.0})

    def test_wrong_unit_is_an_error_and_saves_nothing(self):
        data = empty()
        with self.assertRaises(RuntimeError):
            self.add(data, NOON, temperature=self.layer("degF", ("2027-01-02T00:00:00+00:00/P1D", 20)))
        self.assertNotIn("weather", data)

    def test_today_updates_but_finished_and_uncovered_blocks_keep_their_values(self):
        data, gust = empty(), lambda when, v: self.layer("km_h-1", (when, v))
        self.add(data, NOON.replace(hour=5), windGust=gust("2027-01-01T07:00:00+00:00/P3D", 16.09344))
        w = self.add(data, NOON, windGust=gust("2027-01-01T07:00:00+00:00/PT15H", 32.18688))  # up to 3pm
        today = w["2027-01-01"]["210"]
        self.assertEqual([b["gust"] for b in today["blocks"]], [10, 10, 10, 10, 20, 10, 10, 10])
        self.assertEqual(today["at"], "2027-01-01T12:00-07:00")
        self.assertEqual(w["2027-01-02"]["210"]["at"], "2027-01-01T05:00-07:00")  # nothing new about tomorrow

    def test_advisories(self):
        gust = self.layer("km_h-1", ("2027-01-01T07:00:00+00:00/P3D", 16))
        def days(when, *codes, data=None, now=NOON):
            w = self.add(data or empty(), now, windGust=gust, hazards=self.hazard(when, *codes))
            return [w[d]["210"]["advisory"] for d in ("2027-01-01", "2027-01-02", "2027-01-03")]
        for code in ("WW", "WS", "BZ", "SQ", "IS"):
            self.assertEqual(days("2027-01-02T07:00:00+00:00/P1D", "HW", code), [False, True, False])  # midnight to midnight
        self.assertEqual(days("2027-01-02T07:00:00+00:00/P1D", "HW"), [False] * 3)
        self.assertEqual(days("2027-01-02T07:00:00+00:00/P1D"), [False] * 3)

    def test_advisory_that_ended_today_still_counts_but_a_cancelled_one_does_not(self):
        data = empty()
        gust = self.layer("km_h-1", ("2027-01-01T07:00:00+00:00/P3D", 16))
        self.add(data, NOON.replace(hour=5), windGust=gust, hazards=self.hazard("2027-01-01T12:00:00+00:00/P1DT6H", "WS"))
        w = self.add(data, NOON, windGust=gust, hazards={"values": []})
        self.assertEqual([w[d]["210"]["advisory"] for d in sorted(w)], [True, False, False])

    def test_clock_changes(self):
        for day, lengths in ((datetime(2027, 3, 14, tzinfo=collect.TZ), [2] + [3] * 7),
                             (datetime(2027, 11, 7, tzinfo=collect.TZ), [4] + [3] * 7)):
            utc = day.astimezone(timezone.utc).replace(hour=0)
            # 25.4 mm every hour, so a block's inches are its length in hours
            w = self.add(empty(), day.replace(hour=12), snowfallAmount=self.layer("mm", (utc.isoformat() + "/P4D", 25.4 * 96)))
            self.assertEqual([b["snow"] for b in w[day.date().isoformat()]["190"]["blocks"]], lengths)

    def test_one_canyon_failing_keeps_the_other_and_its_own_last_forecast(self):
        data = empty()
        before = json.dumps(self.add(data, NOON)["2027-01-02"]["210"])

        def get(url, params=None):
            if url.endswith("nws_alta"):
                raise OSError("500")
            return fake_get(url, params)
        with mock.patch.object(collect, "get", get):
            self.assertRaises(RuntimeError, collect.add_weather, data, NOON.replace(hour=13))
        self.assertEqual(json.dumps(data["weather"]["2027-01-02"]["210"]), before)
        self.assertEqual(data["weather"]["2027-01-02"]["190"]["at"], "2027-01-01T13:00-07:00")


class Log(unittest.TestCase):
    """A made-up day climbs steadily from 5am, peaks at noon, then empties."""

    def day(self, peak, start=300):
        return {str(m): max(0, round(peak * (1 - abs(m - 720) / (720 - start)))) for m in range(0, 1440, 15)}

    def data(self, **days):
        return {**empty(), "days": {"2027-" + d[1:].replace("_", "-"): {"190": v} for d, v in days.items()}}

    def test_busy_days_match_the_page(self):
        page = (Path(collect.__file__).parent / "index.html").read_text("utf-8")
        line = re.search(r"const HOL=.*", page)[0]
        want = set(re.findall(r"'(\d{4}-\d\d-\d\d)'", line))
        for first, last, prefix in re.findall(r"let d=(\d+);d<=(\d+);d\+\+\)HOL\.add\('([\d-]+)'", line):
            want |= {f"{prefix}{d}" for d in range(int(first), int(last) + 1)}
        self.assertEqual(collect.HOLIDAYS, want)

    def test_predicts_from_days_like_it(self):
        data = self.data(_01_09=self.day(2800), _01_10=self.day(3200), _01_12=self.day(900))
        p = collect.predict(data, "2027-01-16", "190", datetime(2027, 1, 14, 12, tzinfo=collect.TZ))
        self.assertEqual((p["n"], p["alike"], p["peak"], p["peakAt"], p["half"]), (2, True, 3000, 720, 510))
        p = collect.predict(data, "2027-01-15", "190", datetime(2027, 1, 14, 12, tzinfo=collect.TZ))
        self.assertEqual((p["n"], p["peak"], p["half"]), (1, 900, None))

    def test_prediction_freezes_when_its_day_starts_then_gets_scored(self):
        data = self.data(_01_09=self.day(3000))
        at = lambda d, h: datetime(2027, 1, d, h, tzinfo=collect.TZ)
        collect.update_log(data, at(15, 20))
        before = {k: v for k, v in data["log"]["2027-01-16"]["190"].items() if k != "curve"}
        data["days"]["2027-01-16"] = {"190": self.day(2000)}
        data["fulls"] = [{"day": "2027-01-16", "resort": "Brighton", "min": 690}]
        collect.update_log(data, at(16, 20))
        self.assertEqual(data["log"]["2027-01-16"]["190"], before)
        collect.update_log(data, at(17, 1))
        done = data["log"]["2027-01-16"]["190"]
        self.assertEqual(done["made"], before["made"])
        self.assertEqual(done["actual"], {"half": 615, "fills": None, "peak": 2000, "peakAt": 720, "full": {"Brighton": 690}})
        self.assertEqual(data["accuracy"]["190"], {"days": 1, "timed": 1, "typical": 105, "worst": 105, "wrong": 0})

    def test_one_missing_count_does_not_bend_the_average(self):
        quiet = self.day(800)
        at = datetime(2027, 1, 14, 12, tzinfo=collect.TZ)
        want = collect.predict(self.data(_01_09=quiet, _01_10=self.day(3000)), "2027-01-16", "190", at)
        del quiet["600"]
        got = collect.predict(self.data(_01_09=quiet, _01_10=self.day(3000)), "2027-01-16", "190", at)
        self.assertEqual((got["half"], got["peak"]), (want["half"], want["peak"]))

    def test_road_closures_are_left_out(self):
        data = self.data(_01_09=self.day(3000), _01_10=self.day(200))
        at = datetime(2027, 1, 14, 12, tzinfo=collect.TZ)
        west, south = "6200 S to Brighton", "9000 S to Brighton"
        data["times"]["2027-01-10"] = {west: {"480": -1, "495": -1}, south: {"480": 30, "495": 30}}
        self.assertEqual(collect.predict(data, "2027-01-16", "190", at)["n"], 2)  # one way was open
        data["times"]["2027-01-10"][south] = {"480": -1, "495": -1}
        self.assertEqual(collect.predict(data, "2027-01-16", "190", at)["peak"], 3000)
        data["log"] = {"2027-01-10": {"190": collect.predict(data, "2027-01-16", "190", at)}}
        collect.update_log(data, datetime(2027, 1, 11, 1, tzinfo=collect.TZ))
        self.assertTrue(data["log"]["2027-01-10"]["190"]["closed"])
        self.assertNotIn("190", data["accuracy"])

    def test_fill_time_and_starter_guess(self):
        data = self.data(_01_09=self.day(3600))
        at = datetime(2027, 1, 14, 12, tzinfo=collect.TZ)
        p = collect.predict(data, "2027-01-16", "190", at)
        self.assertEqual((p["mark"], p["learned"], p["fills"], p["peakAt"]), (3000, False, 660, 720))
        data["marks"] = {"Brighton": {"cars": 3400, "n": 1}}  # Solitude's 3,000 guess still fills first
        self.assertEqual([collect.predict(data, "2027-01-16", "190", at)[k] for k in ("mark", "learned")], [3000, False])
        data["marks"] = {"Brighton": {"cars": 2000, "n": 1}}
        self.assertEqual([collect.predict(data, "2027-01-16", "190", at)[k] for k in ("mark", "learned")], [2000, True])

    def test_accuracy_over_several_days(self):
        pairs = [(500, 520), (500, 500), (500, 600), (500, None), (None, None)]
        log = {f"2027-01-0{i}": {"190": {"half": a, "actual": {"half": b}, "closed": False}} for i, (a, b) in enumerate(pairs, 1)}
        self.assertEqual(collect.accuracy(log, "190"), {"days": 5, "timed": 3, "typical": 20, "worst": 100, "wrong": 1})
        self.assertIsNone(collect.accuracy(log, "210"))

    def test_days_with_holes_are_not_used_or_scored(self):
        holes = {m: v for m, v in self.day(3000).items() if not 480 < int(m) < 600}
        self.assertIsNone(collect.whole_day(holes))
        self.assertIsNone(collect.whole_day({}))
        self.assertIsNone(collect.predict(self.data(_01_09=holes), "2027-01-16", "190", datetime(2027, 1, 14, tzinfo=collect.TZ)))


class Collector(unittest.TestCase):
    def run_main(self, out, get=fake_get):
        with mock.patch.object(collect, "OUT", out), mock.patch.object(collect, "get", get), \
                mock.patch("builtins.print"):
            collect.main()
        return json.loads(out.read_text("utf-8"))

    def test_counts_are_utc_and_negative_times_are_kept(self):
        data = empty()
        with mock.patch.object(collect, "get", fake_get):
            collect.add_counts(data)
        self.assertEqual(data["days"]["2027-01-01"]["210"]["660"], 3643)  # 18:00 UTC is 11:00 in Utah
        closed = json.loads(sample("times.json"))
        closed["features"][0]["attributes"]["Current_Travel_Time__min_"] = -1
        with mock.patch.object(collect, "get", lambda *a: json.dumps(closed)):
            collect.add_times(data)
        self.assertEqual(data["times"]["2027-01-01"]["9000 S to LCC Park N' Ride"], {"675": -1})

    def test_whole_run_saves_emoji_and_cameras(self):
        with tempfile.TemporaryDirectory() as d:
            data = self.run_main(Path(d) / "data.json")
        self.assertEqual(data["cams"], {"Solitude": "k5Lg7GsnMRs", "Brighton": "uZ24vqOWEkQ", "Brighton lot": "4a-3iEM7bHk"})
        self.assertIn("🅿️", data["posts"][0]["text"][0])
        self.assertEqual(sorted(data["ok"]), ["alta", "cams", "counts", "learn", "log", "posts", "snow", "times", "weather"])

    def test_each_forecast_page_is_fetched_once_even_if_it_fails(self):
        for broken in (False, True):
            urls = []

            def get(url, params=None):
                urls.append(url)
                if broken and url.endswith("nws_alta"):
                    raise OSError("500")
                return fake_get(url, params)
            with tempfile.TemporaryDirectory() as d, mock.patch.object(collect.sys, "stderr"):
                self.run_main(Path(d) / "data.json", get)
            asked = [u for u in urls if "api.weather.gov" in u]
            self.assertEqual((len(asked), len(set(asked))), (4, 4))

    def test_cameras_are_tried_again_after_a_youtube_failure(self):
        def get(url, params=None):
            if "brighton" in url:
                raise OSError("503")
            return fake_get(url, params)
        data = empty()
        with mock.patch.object(collect, "get", get):
            self.assertRaises(RuntimeError, collect.add_cams, data, NOON)
        self.assertEqual(data["cams"], {"Solitude": "k5Lg7GsnMRs"})
        self.assertNotIn("camday", data)
        with mock.patch.object(collect, "get", fake_get):
            collect.add_cams(data, NOON)
        self.assertEqual((len(data["cams"]), data["camday"]), (3, "2027-01-01"))

    def test_dead_sites_leave_saved_history_alone(self):
        def dead(*a):
            raise OSError("offline")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "data.json"
            before = {**empty(), "fulls": [{"day": "2027-01-01", "resort": "Alta", "min": 600, "cars": 3500}]}
            out.write_text(json.dumps(before), "utf-8")
            with self.assertRaises(SystemExit), mock.patch.object(collect.sys, "stderr"):
                self.run_main(out, dead)
            after = json.loads(out.read_text("utf-8"))
        self.assertEqual(after["fulls"], before["fulls"])
        self.assertEqual(sorted(after["ok"]), ["learn", "log"])
        self.assertEqual(after["marks"], {"Alta": {"cars": 3500, "n": 1}})

    def test_old_history_is_pruned_and_one_dead_site_is_not_fatal(self):
        def get(url, params=None):
            if url == collect.POSTS:
                raise OSError("offline")
            return fake_get(url, params)
        today = datetime.now(collect.TZ).date()
        keep, drop = ((today - timedelta(days=n)).isoformat() for n in (149, 151))
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "data.json"
            out.write_text(json.dumps({**empty(), **{k: {keep: {}, drop: {}} for k in ("days", "times", "log", "snow", "weather")}}), "utf-8")
            after = self.run_main(out, get)
        for k in ("days", "times", "log", "snow", "weather"):
            self.assertIn(keep, after[k])
            self.assertNotIn(drop, after[k])
        self.assertNotIn("posts", after["ok"])

    def test_counts_are_fetched_in_pages(self):
        row = {"FREEWAY_ID": "190", "TIME_ID": 1798826400000, "NET_VOLUME_ON_ROUTE": 5}
        pages = [[{**row, "NET_VOLUME_ON_ROUTE": None}] * 1000, [row]]
        data = empty()
        with mock.patch.object(collect, "query", side_effect=pages) as q:
            collect.add_counts(data)
        self.assertEqual(q.call_args.kwargs["resultOffset"], 1000)
        self.assertEqual(data["days"], {"2027-01-01": {"190": {"660": 5}}})

    def test_mark_is_the_median_of_full_days(self):
        data = empty()
        for day, cars in (("2027-01-01", 2900), ("2027-01-02", 2700), ("2027-01-03", 3100)):
            data["days"][day] = {"190": {"600": cars}}
            data["fulls"].append({"day": day, "resort": "Brighton", "min": 610})
        data["fulls"].append({"day": "2027-01-01", "resort": "Solitude", "min": 900})  # no count near then
        collect.learn(data)
        self.assertEqual(data["marks"], {"Brighton": {"cars": 2900, "n": 3}})


if __name__ == "__main__":
    unittest.main()
