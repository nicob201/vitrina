from __future__ import annotations

import subprocess
import sys
import unittest
from unittest import mock

from vitrina.spotify import OSASCRIPT, SCRIPT, Helper, SpotifyError, download_cover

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
                fetch.assert_called_once_with(URL, timeout=3, limit=5 * 1024 * 1024)

    def test_other_addresses_are_never_asked(self):
        fetch = mock.Mock()
        for url in ("", "http://i.scdn.co/a", "https://evil.example/a", "https://i.scdn.co.evil.example/a",
                    "https://i.scdn.co@evil.example/a", "https://i.scdn.co:8443/a", "file:///etc/passwd"):
            with self.subTest(url=url):
                self.assertIsNone(download_cover(url, fetch))
        fetch.assert_not_called()

    def test_something_else_is_not_a_cover(self):
        self.assertIsNone(download_cover(URL, lambda *a, **k: b"<html>"))


if __name__ == "__main__":
    unittest.main()
