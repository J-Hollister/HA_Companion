"""Bounded in-memory queue for short announcements."""

from collections import deque
from dataclasses import dataclass
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

MAX_QUEUED = 8
PENDING_SECONDS = 300
ACTIVE_SECONDS = 150
ONLINE_SECONDS = 180


def supported_media(content: str) -> bool:
    """Accept Home Assistant TTS references and local MP3 paths."""
    if len(content) > 8192:
        return False
    if re.fullmatch(r"/local/[a-z0-9_/-]+(?:\.[a-z0-9_-]+)*\.mp3", content, re.I):
        return True
    reference = urlsplit(content)
    if (
        reference.scheme != "media-source"
        or reference.netloc != "tts"
        or not re.fullmatch(r"/tts\.[a-z0-9_]+", reference.path)
    ):
        return False
    message = parse_qs(reference.query).get("message", [""])[0]
    return bool(message.strip()) and len(message) <= 360


@dataclass(frozen=True)
class Announcement:
    """A single playback request."""

    uid: str
    content: str
    queued_at: float


class AnnouncementQueue:
    """Track queued, dispatched and playing announcements."""

    def __init__(self) -> None:
        self.pending: deque[Announcement] = deque()
        self.active: Announcement | None = None
        self.active_until = 0.0
        self.playing = False
        self.last_contact: float | None = None

    def expire(self, now: float) -> None:
        """Discard stale alerts so they do not play after a long interruption."""
        while self.pending and now - self.pending[0].queued_at >= PENDING_SECONDS:
            self.pending.popleft()
        if self.active and now >= self.active_until:
            self.active = None
            self.playing = False

    def enqueue(self, content: str, now: float) -> bool:
        """Append an announcement if the queue has room."""
        self.expire(now)
        if len(self.pending) >= MAX_QUEUED:
            return False
        self.pending.append(Announcement(uuid4().hex, content, now))
        return True

    def poll(self, now: float) -> dict[str, str | bool]:
        """Give the watch the next message and record its heartbeat."""
        self.expire(now)
        self.last_contact = now
        if self.active or not self.pending:
            return {"empty": True}
        self.active = self.pending.popleft()
        self.active_until = now + ACTIVE_SECONDS
        return {"uid": self.active.uid, "content": self.active.content}

    def report(self, uid: str, status: str, now: float) -> None:
        """Acknowledge playback only for the matching announcement."""
        self.expire(now)
        self.last_contact = now
        if not self.active or self.active.uid != uid:
            return
        if status == "playing":
            self.playing = True
        else:
            self.active = None
            self.playing = False

    def online(self, now: float) -> bool:
        """The watch has contacted Home Assistant recently."""
        return self.last_contact is not None and now - self.last_contact < ONLINE_SECONDS
