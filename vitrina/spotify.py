from __future__ import annotations

import json
import subprocess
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
    body = fetch(url, timeout=_COVER_TIMEOUT, limit=_COVER_LIMIT)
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
