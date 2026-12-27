"""Full-screen looping video behind the altar's symbols.

ffmpeg decodes the file, scales it to the screen and sends raw frames down a pipe. A thread
reads them into a few reusable pygame surfaces, so the main loop only ever copies a finished
frame and the dials stay responsive. Used by altar.py; web.py uses list_videos().
"""
import fcntl
import queue
import subprocess
import sys
import threading
from pathlib import Path

VIDEO_EXT = (".mp4", ".m4v", ".mov", ".mkv", ".webm")
FADE = 0.6         # seconds to cross-fade between videos
RETRY = 2.0        # seconds before restarting a video whose ffmpeg stopped
MAX_FAILURES = 3   # give up on a video after this many failures in a row
F_SETPIPE_SZ = 1031


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def list_videos(folder):
    """{name: path} of the videos in a folder. The name is the file name without extension."""
    try:
        files = sorted(p for p in Path(folder).iterdir()
                       if p.suffix.lower() in VIDEO_EXT and not p.name.startswith("."))
    except OSError:
        return {}
    out = {}
    for p in files:
        out.setdefault(p.stem, p)
    return out


class Player:
    """One looping video, decoded by its own ffmpeg process."""

    def __init__(self, path, screen, fps, brightness):
        import pygame
        self.fps = fps
        self.frame = None      # the surface to show now
        self.due = None        # when the next frame should be shown
        self.failed = False
        self.stopping = False
        self.free, self.ready = queue.Queue(), queue.Queue()
        w, h = screen.get_size()
        for _ in range(4):
            self.free.put(pygame.Surface((w, h), 0, 32, (0xFF0000, 0xFF00, 0xFF, 0)))
        k = brightness / 100
        dim = (f"lutyuv=y=(val-16)*{k}+16:u=(val-128)*{k}+128:v=(val-128)*{k}+128,"
               if k < 1 else "")
        vf = (f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase:flags=bilinear,"
              f"crop={w}:{h},format=yuv420p,{dim}format=bgr0")
        self.proc = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-stream_loop", "-1", "-i", str(path),
             "-an", "-sn", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr0", "pipe:1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
        try:
            fcntl.fcntl(self.proc.stdout, F_SETPIPE_SZ, 1 << 20)  # fewer, larger reads
        except OSError:
            pass
        threading.Thread(target=self._read, daemon=True).start()

    def _fill(self, surf):
        # The surface is locked while the view exists, so it must be gone before it is drawn.
        with memoryview(surf.get_view("0")) as view:
            got = 0
            while got < len(view):
                n = self.proc.stdout.readinto(view[got:])
                if not n:
                    return False
                got += n
        return True

    def _read(self):
        try:
            while not self.stopping:
                try:
                    surf = self.free.get(timeout=0.5)
                except queue.Empty:
                    continue
                if not self._fill(surf):
                    break
                self.ready.put(surf)
        except Exception as exc:
            if not self.stopping:
                log(f"video reader stopped ({exc})")
        self.failed = not self.stopping
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()

    def update(self, now):
        """Move on to the next frame if it is time. True if the picture changed."""
        if self.due is not None and now < self.due - 0.005:
            return False
        try:
            surf = self.ready.get_nowait()
        except queue.Empty:
            return False
        if self.frame is not None:
            self.free.put(self.frame)
        self.frame = surf
        step = 1 / self.fps
        # Keep a steady beat, but don't race to catch up after a hiccup
        self.due = now + step if self.due is None or now - self.due > step else self.due + step
        return True

    def stop(self):
        self.stopping = True
        try:
            self.proc.kill()
        except OSError:
            pass


class Background:
    """The layer behind the symbols: a plain colour, or a video, with fades between them."""

    def __init__(self, folder, screen, colour, fps, brightness):
        self.folder, self.screen, self.colour = folder, screen, colour
        self.fps, self.brightness = fps, brightness
        self.name = None       # the video asked for, or None for the plain colour
        self.current = None    # Player on screen
        self.incoming = None   # Player waiting for its first frame
        self.old = None        # last frame of the previous video, fading out
        self.fade_at = 0.0
        self.failures = 0
        self.retry_at = None

    def set(self, name, now):
        """Switch to a video by name, or None for the plain colour."""
        if name is not None and name not in list_videos(self.folder):
            raise ValueError(f"no video called {name!r} in {self.folder}")
        if name == self.name:
            return
        self.name, self.failures, self.retry_at = name, 0, None
        if self.incoming:
            self.incoming.stop()
            self.incoming = None
        if name is None:
            self._swap(None, now)
        else:
            self._start(now)

    def _start(self, now):
        self.retry_at = None
        path = list_videos(self.folder).get(self.name)
        try:
            if path is None:
                raise OSError("file has gone")
            self.incoming = Player(path, self.screen, self.fps, self.brightness)
        except OSError as exc:  # ffmpeg missing, for example
            log(f"video {self.name} can't start ({exc})")
            self._failed(now)

    def _failed(self, now):
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            log(f"giving up on video {self.name}; showing the plain background")
            self.name = None
            self._swap(None, now)
        else:
            self.retry_at = now + RETRY

    def _swap(self, player, now):
        if self.current:
            self.old = self.current.frame
            self.current.stop()
        self.current, self.fade_at = player, now

    def update(self, now):
        """Call every loop. True if the background needs drawing again."""
        changed = self.old is not None
        if self.retry_at is not None and now >= self.retry_at:
            self._start(now)
        if self.incoming:
            if self.incoming.update(now):
                player, self.incoming = self.incoming, None
                self._swap(player, now)
                return True
            if self.incoming.failed:
                self.incoming = None
                self._failed(now)
        if self.current:
            if self.current.update(now):
                changed = True
                if now - self.fade_at > 10:
                    self.failures = 0
            elif (self.current.failed and self.current.ready.empty()
                  and not self.incoming and self.retry_at is None and self.name):
                log(f"video {self.name} stopped; restarting it")
                self._failed(now)  # the last frame stays up meanwhile
        return changed

    def draw(self, now):
        if self.current:
            self.screen.blit(self.current.frame, (0, 0))
        else:
            self.screen.fill(self.colour)
        if self.old is not None:
            left = 1 - (now - self.fade_at) / FADE
            if left > 0:
                self.old.set_alpha(int(255 * left))
                self.screen.blit(self.old, (0, 0))
            else:
                self.old = None

    def close(self):
        for p in (self.current, self.incoming):
            if p:
                p.stop()
