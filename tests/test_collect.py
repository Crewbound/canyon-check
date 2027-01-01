"""Run from the project folder with: python -m unittest discover tests

Samples are real responses saved on Jan 1, 2027, trimmed to the parts the collector reads.
"""
import json, sys, tempfile, unittest
from datetime import datetime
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

    def test_lookalikes(self):
        for text in ("Wait for the bus (Alta parking could fill before you reach your destination)",
                     "Alta parking could be full by 9am.", "Alta parking is not full.", "Alta lots aren’t full yet.",
                     "Brighton parking is almost full.", "If Solitude lots are full, take the bus.",
                     "Arrive before Snowbird parking is full.", "Alta parking reservations are full today.",
                     "Brighton parking was full yesterday.", "Click for full details on Alta parking.",
                     "Snowbird parking is no longer full.", "Parking is full."):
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

    def test_changed_page_is_an_error_not_a_guess(self):
        with self.assertRaises(RuntimeError):
            collect.parse_alta("<html>Parking</html>", NOON)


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
        self.assertEqual(sorted(data["ok"]), ["alta", "cams", "counts", "posts", "times"])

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
        self.assertEqual(after["ok"], {})
        self.assertEqual(after["marks"], {"Alta": {"cars": 3500, "n": 1}})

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
