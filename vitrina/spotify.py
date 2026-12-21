from __future__ import annotations

import hashlib
import json
import math
import subprocess
import threading
import time
from typing import Callable
from urllib.parse import urlsplit

from . import net

# Reads one order per line and answers one line of JSON. It only reads, and never opens Spotify: any other use of
# `app` would launch it, so running() goes first. When the server ends its input closes, and it ends too.
SCRIPT = """
ObjC.import('Foundation');
const input = $.NSFileHandle.fileHandleWithStandardInput;
const output = $.NSFileHandle.fileHandleWithStandardOutput;
function answer(order) {
  const app = Application('Spotify');
  if (!app.running()) return null;
  const state = app.playerState();
  if (state !== 'playing') return { state };
  const track = app.currentTrack;
  if (order === 'now') return { state, id: track.id(), position: app.playerPosition() };
  return { state, id: track.id(), position: app.playerPosition(), name: track.name(), artist: track.artist(),
           duration: track.duration(), art: track.artworkUrl() };
}
for (;;) {
  const data = input.availableData;
  if (data.length == 0) break;
  const order = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding).js.trim();
  let reply;
  try { reply = answer(order); } catch (e) { reply = { error: String(e.message || e), number: e.errorNumber || 0 }; }
  output.writeData($(JSON.stringify(reply) + '\\n').dataUsingEncoding($.NSUTF8StringEncoding));
}
"""
OSASCRIPT = ["/usr/bin/osascript", "-l", "JavaScript", "-e", SCRIPT]
_NOT_ALLOWED = -1743  # errAEEventNotPermitted

WAIT = 1.0  # seconds a request waits for a new reading
# Older than this, a reading no longer counts. It must outlast the 30 s between the phone's /api/state requests:
# while a slow cover downloads, the previous song keeps the panel in the rotation.
STALE = 45.0
_TEXT_LIMIT = 300

_COVER_HOST = "i.scdn.co"
_COVER_TIMEOUT = 3
_COVER_LIMIT = 5 * 1024 * 1024


class SpotifyError(Exception):
    """Spotify can't be read; the message goes to the log as is."""


class Helper:
    """One osascript left open: starting it for every reading costs three times more CPU."""

    def __init__(self, cmd: list[str] = OSASCRIPT) -> None:
        self._cmd = cmd
        self._process: subprocess.Popen | None = None

    def ask(self, order: str) -> dict | None:
        """The script's answer; None if Spotify is closed."""
        if self._process is None:
            self._process = subprocess.Popen(self._cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, encoding="utf-8")
        try:
            self._process.stdin.write(order + "\n")
            self._process.stdin.flush()
            answer = json.loads(self._process.stdout.readline())
        except (OSError, ValueError):  # it died (a closed pipe, an empty line) or that wasn't JSON
            self.close()
            raise SpotifyError("the helper process stopped answering") from None
        if answer and "error" in answer:
            if answer.get("number") == _NOT_ALLOWED:
                raise SpotifyError("macOS didn't allow it. "
                                   "Turn it on in System Settings > Privacy & Security > Automation.")
            raise SpotifyError(answer["error"])
        return answer

    def close(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.kill()
        try:
            process.communicate()  # closes the pipes and waits for it
        except (OSError, ValueError):
            pass  # an order it never read, or bytes that aren't text


def download_cover(url: str, fetch=net.fetch) -> tuple[bytes, str] | None:
    """The image and its type; None if the address or the content isn't a cover. Network errors go up."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != _COVER_HOST:  # the whole netloc: no port, no user
        return None
    # A redirect could leave the only server allowed.
    body = fetch(url, timeout=_COVER_TIMEOUT, limit=_COVER_LIMIT, redirects=False)
    kind = _image_type(body)
    return (body, kind) if kind else None


def _image_type(body: bytes) -> str | None:
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return None


class Spotify:
    """What is playing, read only when a request asks. A single thread talks to Spotify, so one that hangs (or a
    permission nobody answers) holds up that thread and never a request."""

    def __init__(self, ask: Callable[[str], dict | None], download: Callable[[str], tuple[bytes, str] | None],
                 log: Callable[[str], None], clock: Callable[[], float] = time.monotonic) -> None:
        self._ask = ask
        self._download = download
        self._log = log
        self._clock = clock
        # Only the reader's thread touches these.
        self._failing: set[str] = set()
        self._track: dict = {}
        self._art = ""
        self._image: tuple[bytes, str] | None = None
        # Shared with the requests, always under the lock.
        self._changed = threading.Condition()
        self._wanted = False
        self._started = 0
        self._finished = 0
        self._song: dict | None = None
        self._read_at = 0.0
        self._cover: tuple[str, tuple[bytes, str]] | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="Spotify", daemon=True).start()

    def _loop(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._wanted)
                self._wanted = False
                self._started += 1
            self.read()
            with self._changed:
                self._finished = self._started
                self._changed.notify_all()

    def read(self) -> None:
        """One reading. Only the reader's thread calls it; it never raises."""
        song, at = None, self._clock()
        try:
            song, at = self._playing()
            self._failing.discard("Spotify")
        except Exception as e:
            self._report("Spotify", e)
        cover = (_code(self._art), self._image) if song and self._image else None
        with self._changed:
            self._song, self._read_at, self._cover = song, at, cover

    def _playing(self) -> tuple[dict | None, float]:
        answer = self._ask("now")
        at = self._clock()
        if not _is_playing(answer):
            return None, at
        if not answer.get("id") or answer["id"] != self._track.get("id"):
            answer = self._ask("track")  # the song may have changed since "now": everything comes from this one
            at = self._clock()
            if not _is_playing(answer) or not answer.get("name"):
                return None, at
            self._load_cover(_text(answer.get("art")))
            self._track = {
                "id": _text(answer.get("id")),
                "name": _text(answer.get("name")),
                "artist": _text(answer.get("artist")),
                "duration": (_number(answer.get("duration")) or 0) / 1000 or None,
                "cover": f"/api/spotify/cover/{_code(self._art)}" if self._image else None,
            }
        return dict(self._track, position=_number(answer.get("position")) or 0), at

    def _load_cover(self, art: str) -> None:
        if art == self._art:
            return
        self._art, self._image = art, None
        if not art:
            return
        try:
            self._image = self._download(art)
            self._failing.discard("Spotify cover")
        except Exception as e:
            self._art = ""  # the album's next song has the same address: try again then
            self._report("Spotify cover", e)

    def _report(self, what: str, error: Exception) -> None:
        """Log a failure when it starts, not on every reading."""
        if what not in self._failing:
            self._failing.add(what)
            self._log(f"{what}: {error}")

    def now(self, wait: float = WAIT) -> dict | None:
        """The song playing, from a reading made after this call if it arrives in time; None if nothing plays."""
        with self._changed:
            self._wanted = True
            self._changed.notify_all()
            newer = self._started + 1
            self._changed.wait_for(lambda: self._finished >= newer, wait)
            elapsed = self._clock() - self._read_at
            if self._song is None or elapsed > STALE:
                return None
            position = self._song["position"] + elapsed
            duration = self._song["duration"]
            return dict(self._song, playing=True, position=min(position, duration) if duration else position)

    def cover(self, code: str) -> tuple[bytes, str] | None:
        with self._changed:
            return self._cover[1] if self._cover and self._cover[0] == code else None


def _is_playing(answer: dict | None) -> bool:
    return bool(answer) and answer.get("state") == "playing"


def _code(art: str) -> str:
    return hashlib.sha256(art.encode("utf-8", "replace")).hexdigest()[:16]


def _text(value) -> str:
    return str(value or "")[:_TEXT_LIMIT]


def _number(value) -> float | None:
    ok = isinstance(value, (int, float)) and math.isfinite(value) and value >= 0
    return value if ok else None
