"""Incremental index for MediaMTX fMP4. Skip mdat payloads, including incomplete tails."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import threading
import struct


def u32(b, p):
    return struct.unpack_from(">I", b, p)[0]


def boxes(b, kind):
    pos = 0
    while pos + 8 <= len(b):
        size = u32(b, pos)
        if size < 8 or pos + size > len(b):
            break
        if b[pos + 4 : pos + 8] == kind:
            yield b[pos + 8 : pos + size]
        pos += size


def get(b, kind):
    return next(boxes(b, kind), b"")


@dataclass(frozen=True)
class Window:
    offset: int
    until: int
    pos: int
    stop: int


class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.pos = self.header = self.track = self.scale = self.end = self.count = 0
        self.codec = ""
        self.keys = []
        self.windows = []
        self.version = None
        self.invalid = False

    def _init(self, b):
        for track in boxes(b, b"trak"):
            mdia = get(track, b"mdia")
            if get(mdia, b"hdlr")[8:12] != b"vide":
                continue
            tk = get(track, b"tkhd")
            md = get(mdia, b"mdhd")
            self.track = u32(tk, 20 if tk[0] else 12)
            self.scale = u32(md, 20 if md[0] else 12)
            stsd = get(get(get(mdia, b"minf"), b"stbl"), b"stsd")
            self.codec = {b"hvc1": "hevc", b"hev1": "hevc", b"avc1": "h264"}.get(
                stsd[12:16], ""
            )
            return

    def _part(self, b, pos, stop):
        for traf in boxes(b, b"traf"):
            tfhd = get(traf, b"tfhd")
            if u32(tfhd, 4) != self.track:
                continue
            tfdt = get(traf, b"tfdt")
            dts = int.from_bytes(tfdt[4:12], "big")
            for tr in boxes(traf, b"trun"):
                flags = u32(tr, 0) & 0xFFFFFF
                n = u32(tr, 4)
                if not flags & 0x100 or n > 100000:
                    raise ValueError("unexpected fragment")
                p = 8 + (4 if flags & 1 else 0)
                first = u32(tr, p) if flags & 4 else 0
                if flags & 4:
                    p += 4
                for i in range(n):
                    dur = u32(tr, p)
                    p += 4 + (4 if flags & 0x200 else 0)
                    sf = u32(tr, p) if flags & 0x400 else (first if i == 0 else 0x10000)
                    p += (4 if flags & 0x400 else 0) + (4 if flags & 0x800 else 0)
                    if not sf & 0x10000:
                        self.keys.append((dts, pos, stop))
                    dts += dur
                    self.count += 1
            self.end = max(self.end, dts)

    def _read(self, f, size):
        while self.pos + 8 <= size:
            pos = self.pos
            f.seek(pos)
            length, kind = struct.unpack(">I4s", f.read(8))
            if length < 8 or pos + length > size:
                return
            if kind in (b"moof", b"moov") and length > 8388608:
                raise ValueError("bad box")
            if kind == b"moov":
                self._init(f.read(length - 8))
                self.header = pos + length
            if kind == b"moof":
                if pos + length + 8 > size:
                    return
                body = f.read(length - 8)
                payload, tag = struct.unpack(">I4s", f.read(8))
                if tag != b"mdat" or payload < 8:
                    raise ValueError("bad mdat")
                if pos + length + payload > size:
                    return
                self._part(body, pos, pos + length + payload)
                length += payload
            self.pos += length

    def update(self, path):
        with self.lock:
            st = path.stat()
            version = st.st_size, st.st_mtime_ns
            if version == self.version or self.invalid:
                return self
            try:
                with path.open("rb") as f:
                    self._read(f, st.st_size)
            except (ValueError, struct.error, IndexError):
                self.invalid = True
                self.windows = []
                return self
            self.version = version
            if self.scale and self.codec and self.keys:
                # Playback windows are byte ranges, never new files in the archive.
                # Include the next moof if a keyframe falls inside it.
                start, offset, _ = self.keys[0]
                windows = []
                for dts, pos, stop in self.keys[1:]:
                    if dts - start >= self.scale * 55:
                        windows.append(Window(start, dts, offset, stop))
                        start, offset = dts, pos
                if self.end > start:
                    windows.append(Window(start, self.end, offset, self.pos))
                self.windows = windows
            return self

    def ms(self, ticks):
        return round(1000 * ticks / self.scale)

    @property
    def fps(self):
        return round(self.count * self.scale / max(1, self.end - self.keys[0][0]), 2)


@lru_cache(maxsize=32)
def cached(path: Path):
    return Index()


def inspect(path: Path):
    return cached(path).update(path)
