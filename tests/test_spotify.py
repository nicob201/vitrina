from __future__ import annotations

import hashlib
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from vitrina.spotify import OSASCRIPT, SCRIPT, Helper, Spotify, SpotifyError, download_cover

URL = "https://i.scdn.co/image/abc"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20
# Speaks the same protocol as the script, without Spotify.
FAKE = """
import json, os, sys
for order in sys.stdin:
    order = order.strip()
    if order == "die": sys.exit(1)
    if order == "garbage": print("???", flush=True); continue
    if order == "denied": print(json.dumps({"error": "Not authorized", "number": -1743}), flush=True); continue
    if order == "closed": print("null", flush=True); continue
    print(json.dumps({"order": order, "pid": os.getpid(), "name": "Canción ñ 🎵"}, ensure_ascii=False), flush=True)
"""

NOW = {"state": "playing", "id": "spotify:track:A", "position": 62.3}
TRACK = dict(NOW, name="Monster", artist="Imagine Dragons", duration=249493, art=URL)
CODE = hashlib.sha256(URL.encode()).hexdigest()[:16]


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.helper = Helper([sys.executable, "-X", "utf8", "-u", "-c", FAKE])
        self.addCleanup(self.helper.close)

    def test_one_process_answers_every_order(self):
        a, b = self.helper.ask("now"), self.helper.ask("track")
        self.assertEqual((a["order"], b["order"], a["name"]), ("now", "track", "Canción ñ 🎵"))
        self.assertEqual(a["pid"], b["pid"])

    def test_spotify_closed(self):
        self.assertIsNone(self.helper.ask("closed"))

    def test_opens_another_one_after_it_dies_or_talks_nonsense(self):
        for bad in ("die", "garbage"):
            with self.subTest(bad=bad):
                before = self.helper.ask("now")["pid"]
                with self.assertRaises(SpotifyError):
                    self.helper.ask(bad)
                self.assertNotEqual(self.helper.ask("now")["pid"], before)

    def test_a_missing_permission_says_where_to_give_it(self):
        with self.assertRaisesRegex(SpotifyError, "Privacy & Security > Automation"):
            self.helper.ask("denied")


class ScriptTest(unittest.TestCase):
    def test_only_reads(self):
        for word in ("play(", "pause(", "playpause", "nextTrack", "previousTrack", "activate", "launch", "open("):
            with self.subTest(word=word):
                self.assertNotIn(word, SCRIPT)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_real_script_ends_when_the_server_goes_away(self):  # without orders it never talks to Spotify
        done = subprocess.run(OSASCRIPT, input="", capture_output=True, text=True, timeout=10)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


class CoverTest(unittest.TestCase):
    def test_images(self):
        for body, kind in ((JPEG, "image/jpeg"), (b"\x89PNG\r\n\x1a\n..", "image/png"), (b"RIFF1234WEBPVP8 ", "image/webp")):
            with self.subTest(kind=kind):
                fetch = mock.Mock(return_value=body)
                self.assertEqual(download_cover(URL, fetch), (body, kind))
                fetch.assert_called_once_with(URL, timeout=3, limit=5 * 1024 * 1024, redirects=False)

    def test_other_addresses_are_never_asked(self):
        fetch = mock.Mock()
        for url in ("", "http://i.scdn.co/a", "https://evil.example/a", "https://i.scdn.co.evil.example/a",
                    "https://i.scdn.co@evil.example/a", "https://i.scdn.co:8443/a", "file:///etc/passwd"):
            with self.subTest(url=url):
                self.assertIsNone(download_cover(url, fetch))
        fetch.assert_not_called()

    def test_something_else_is_not_a_cover(self):
        self.assertIsNone(download_cover(URL, lambda *a, **k: b"<html>"))


class SpotifyTest(unittest.TestCase):
    def setUp(self):
        self.answers = {"now": NOW, "track": TRACK}
        self.ask = mock.Mock(side_effect=lambda order: self.answers[order])
        self.download = mock.Mock(return_value=(JPEG, "image/jpeg"))
        self.logs = []
        self.time = [100.0]
        self.spotify = Spotify(self.ask, self.download, self.logs.append, clock=lambda: self.time[0])

    def test_a_song_playing(self):
        self.spotify.read()
        self.assertEqual(self.spotify.now(wait=0), {
            "playing": True, "id": "spotify:track:A", "name": "Monster", "artist": "Imagine Dragons",
            "duration": 249.493, "position": 62.3, "cover": f"/api/spotify/cover/{CODE}"})
        self.assertEqual(self.spotify.cover(CODE), (JPEG, "image/jpeg"))
        self.assertIsNone(self.spotify.cover("0" * 16))

    def test_nothing_playing(self):
        for answer in (None, {"state": "paused"}, {"state": "stopped"}):
            with self.subTest(answer=answer):
                self.answers["now"] = NOW
                self.spotify.read()
                self.assertIsNotNone(self.spotify.now(wait=0))
                self.answers["now"] = answer
                self.spotify.read()
                self.assertIsNone(self.spotify.now(wait=0))

    def test_details_and_cover_are_asked_once_per_song(self):
        for _ in range(3):
            self.spotify.read()
        self.assertEqual([c.args[0] for c in self.ask.call_args_list], ["now", "track", "now", "now"])
        self.answers = {"now": dict(NOW, id="B"), "track": dict(TRACK, id="B")}  # another song, same cover
        self.spotify.read()
        self.assertEqual(self.spotify.now(wait=0)["id"], "B")
        self.assertEqual(self.download.call_count, 1)

    def test_a_song_that_changes_between_the_two_questions(self):
        self.answers["track"] = dict(TRACK, id="B", name="Next", position=0.1)
        self.spotify.read()
        body = self.spotify.now(wait=0)
        self.assertEqual((body["id"], body["name"], body["position"]), ("B", "Next", 0.1))

    def test_music_that_stops_between_the_two_questions(self):
        self.answers["track"] = {"state": "paused"}
        self.spotify.read()
        self.assertIsNone(self.spotify.now(wait=0))

    def test_missing_details(self):
        self.answers["track"] = dict(TRACK, artist=None, duration=0, art=None)
        self.spotify.read()
        body = self.spotify.now(wait=0)
        self.assertEqual((body["artist"], body["duration"], body["cover"]), ("", None, None))
        self.download.assert_not_called()

    def test_a_song_without_a_name_is_not_shown(self):
        self.answers["track"] = dict(TRACK, name="")
        self.spotify.read()
        self.assertIsNone(self.spotify.now(wait=0))
        self.answers["track"] = TRACK  # it was still loading
        self.spotify.read()
        self.assertEqual(self.spotify.now(wait=0)["name"], "Monster")

    def test_very_long_texts_are_cut(self):
        self.answers["track"] = dict(TRACK, name="x" * 1000)
        self.spotify.read()
        self.assertEqual(len(self.spotify.now(wait=0)["name"]), 300)

    def test_position_keeps_going_until_the_end(self):
        self.spotify.read()
        self.time[0] += 2
        self.assertAlmostEqual(self.spotify.now(wait=0)["position"], 64.3)
        self.answers["now"] = dict(NOW, position=249.0)
        self.spotify.read()
        self.time[0] += 5
        self.assertEqual(self.spotify.now(wait=0)["position"], 249.493)

    def test_a_slow_cover_does_not_delay_the_position(self):
        def slow(url):
            self.time[0] += 3
            return JPEG, "image/jpeg"
        self.download.side_effect = slow
        self.spotify.read()
        self.assertAlmostEqual(self.spotify.now(wait=0)["position"], 65.3)

    def test_a_reading_lasts_until_the_phone_asks_again(self):
        # With another panel on screen it asks every 30 s, and a slow cover can miss that request's wait.
        self.spotify.read()
        self.time[0] += 31
        self.assertEqual(self.spotify.now(wait=0)["name"], "Monster")
        self.time[0] += 14.1
        self.assertIsNone(self.spotify.now(wait=0))

    def test_a_failure_hides_the_panel_and_is_logged_once(self):
        self.spotify.read()
        for error in (SpotifyError("nope"), SpotifyError("nope"), RuntimeError("a bug")):
            self.ask.side_effect = error
            self.spotify.read()
            self.assertIsNone(self.spotify.now(wait=0))
        self.assertEqual(self.logs, ["Spotify: nope"])
        self.ask.side_effect = lambda order: self.answers[order]
        self.spotify.read()
        self.ask.side_effect = SpotifyError("again")
        self.spotify.read()
        self.assertEqual(self.logs, ["Spotify: nope", "Spotify: again"])

    def test_a_cover_that_fails_leaves_the_song_without_it(self):
        self.download.side_effect = OSError("offline")
        self.spotify.read()
        self.spotify.read()
        body = self.spotify.now(wait=0)
        self.assertEqual((body["name"], body["cover"]), ("Monster", None))
        self.assertEqual(self.download.call_count, 1)  # it doesn't insist during the same song
        self.assertEqual(self.logs, ["Spotify cover: offline"])

    def test_a_cover_that_failed_is_tried_again_with_the_next_song_of_the_album(self):
        self.download.side_effect = OSError("offline")
        self.spotify.read()
        self.download.side_effect = None
        self.answers = {"now": dict(NOW, id="B"), "track": dict(TRACK, id="B")}
        self.spotify.read()
        self.assertEqual(self.spotify.now(wait=0)["cover"], f"/api/spotify/cover/{CODE}")
        self.assertEqual(self.spotify.cover(CODE), (JPEG, "image/jpeg"))

    def test_the_previous_cover_stays_until_the_next_song_is_ready(self):
        self.spotify.read()
        during = []

        def download(url):
            during.append((self.spotify.now(wait=0)["name"], self.spotify.cover(CODE)))
            return b"next", "image/png"
        self.download.side_effect = download
        self.answers = {"now": dict(NOW, id="B"), "track": dict(TRACK, id="B", name="Next", art=URL + "d")}
        self.spotify.read()
        self.assertEqual(during, [("Monster", (JPEG, "image/jpeg"))])
        self.assertIsNone(self.spotify.cover(CODE))
        self.assertEqual(self.spotify.cover(self.spotify.now(wait=0)["cover"][-16:]), (b"next", "image/png"))

    def test_nobody_asks_nobody_reads(self):
        self.spotify.start()
        time.sleep(0.1)
        self.ask.assert_not_called()
        self.assertEqual(self.spotify.now()["name"], "Monster")  # the first request already has the song

    def test_a_request_waits_for_a_reading_newer_than_itself(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def ask(order):
            answer = self.answers[order]  # what was playing when this reading started
            if order == "now" and not started.is_set():
                started.set()
                release.wait(5)
            return answer
        self.ask.side_effect = ask
        self.spotify.start()
        first = threading.Thread(target=self.spotify.now, daemon=True)
        first.start()
        self.assertTrue(started.wait(5))
        self.answers["now"] = {"state": "paused"}
        threading.Timer(0.1, release.set).start()
        self.assertIsNone(self.spotify.now(wait=5))
        first.join(5)

    def test_a_stuck_spotify_never_blocks_requests(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.ask.side_effect = lambda order: release.wait(10) and None
        self.spotify.start()
        began = time.monotonic()
        for _ in range(3):
            self.assertIsNone(self.spotify.now(wait=0.05))
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(self.ask.call_count, 1)  # requests don't pile up


if __name__ == "__main__":
    unittest.main()
