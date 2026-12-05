"""把 JPEG 帧写成 Windows 能直接播放的 MJPEG AVI。"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image


def write_mjpeg_avi(path: Path, jpegs: list[bytes], width: int, height: int, fps: int = 8) -> None:
    if not jpegs:
        raise ValueError("没有视频帧")
    if fps < 1:
        fps = 1
    payload = _avi(jpegs, width, height, fps)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _pack(value: int) -> bytes:
    return struct.pack("<I", value)


def _chunk(tag: bytes, data: bytes) -> bytes:
    pad = b"\x00" if len(data) % 2 else b""
    return tag + _pack(len(data)) + data + pad


def _avi(jpegs: list[bytes], width: int, height: int, fps: int) -> bytes:
    count = len(jpegs)
    largest = max(len(item) for item in jpegs)
    avih = struct.pack(
        "<14I",
        int(1_000_000 / fps),
        largest * fps,
        0,
        0x10,
        count,
        0,
        1,
        largest,
        width,
        height,
        0,
        0,
        0,
        0,
    )
    strh = struct.pack(
        "<4s4sIHHIIIIIIIIhhhh",
        b"vids",
        b"MJPG",
        0,
        0,
        0,
        0,
        1,
        fps,
        0,
        count,
        largest,
        0xFFFFFFFF,
        0,
        0,
        0,
        width,
        height,
    )
    strf = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        struct.unpack("<I", b"MJPG")[0],
        width * height * 3,
        0,
        0,
        0,
        0,
    )
    strl = b"strl" + _chunk(b"strh", strh) + _chunk(b"strf", strf)
    hdrl = b"hdrl" + _chunk(b"avih", avih) + _chunk(b"LIST", strl)
    movi = bytearray()
    index = bytearray()
    offset = 4
    for jpeg in jpegs:
        block = _chunk(b"00dc", jpeg)
        index += b"00dc" + struct.pack("<III", 0x10, offset, len(jpeg))
        offset += len(block)
        movi += block
    body = _chunk(b"LIST", hdrl) + _chunk(b"LIST", b"movi" + bytes(movi)) + _chunk(b"idx1", bytes(index))
    return b"RIFF" + _pack(4 + len(body)) + b"AVI " + body


def self_check_avi() -> None:
    frames = []
    for color in ((20, 40, 60), (200, 10, 10)):
        image = Image.new("RGB", (8, 4), color)
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=80)
        frames.append(buf.getvalue())
    data = _avi(frames, 8, 4, 8)
    if not data.startswith(b"RIFF") or data[8:12] != b"AVI ":
        raise RuntimeError("AVI 头不正确")
    if data.count(b"00dc") < 2 or b"MJPG" not in data:
        raise RuntimeError("AVI 里没有 MJPEG 帧")
    first = data.find(b"\xff\xd8")
    if first < 0 or Image.open(io.BytesIO(frames[0])).size != (8, 4):
        raise RuntimeError("AVI 中的 JPEG 无法读回")
