"""Minimal, dependency-free checks on uploaded capture media.

The server never decodes images. It only walks JPEG segment headers to find
EXIF metadata and looks for a GPS IFD pointer (tag 0x8825), and checks that
a blob's leading bytes match its declared media type. The phone strips
metadata before upload; this is the server-side backstop.
"""
from __future__ import annotations

import struct


def sniff_ok(data: bytes, media_type: str) -> bool:
    if media_type == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if media_type == "audio/wav":
        return data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if media_type == "audio/mp4":
        return data[4:8] == b"ftyp"
    if media_type == "model/gltf-binary":
        return data[:4] == b"glTF"
    return True  # application/octet-stream (depth) has no signature


def _exif_segments(data: bytes):
    i = 2
    n = len(data)
    while i + 4 <= n and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xD9, 0xDA):  # EOI / start of scan: no more metadata
            return
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            i += 2
            continue
        (seglen,) = struct.unpack(">H", data[i + 2:i + 4])
        body = data[i + 4:i + 2 + seglen]
        if marker == 0xE1 and body[:6] == b"Exif\x00\x00":
            yield body[6:]
        i += 2 + seglen


def _ifd_tags(tiff: bytes, offset: int, endian: str) -> dict[int, int]:
    if offset + 2 > len(tiff):
        return {}
    (count,) = struct.unpack(endian + "H", tiff[offset:offset + 2])
    tags = {}
    for k in range(min(count, 512)):
        e = offset + 2 + 12 * k
        if e + 12 > len(tiff):
            break
        tag, typ, cnt = struct.unpack(endian + "HHI", tiff[e:e + 8])
        val = struct.unpack(endian + "I", tiff[e + 8:e + 12])[0] if typ == 4 else struct.unpack(endian + "H", tiff[e + 8:e + 10])[0]
        tags[tag] = val
    return tags


def jpeg_metadata(data: bytes) -> dict:
    """Return {"exif": bool, "gps": bool, "gps_fields": int}. Malformed EXIF counts as present (fail closed)."""
    out = {"exif": False, "gps": False, "gps_fields": 0}
    for tiff in _exif_segments(data):
        out["exif"] = True
        try:
            endian = {b"II": "<", b"MM": ">"}[tiff[:2]]
            (ifd0,) = struct.unpack(endian + "I", tiff[4:8])
            tags = _ifd_tags(tiff, ifd0, endian)
            if 0x8825 in tags:
                out["gps"] = True
                out["gps_fields"] = len(_ifd_tags(tiff, tags[0x8825], endian))
        except (KeyError, struct.error):
            out["gps"] = True  # cannot prove there is no location; reject
    return out


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Drop APP1..APP15 and COM segments (EXIF, XMP, IPTC, comments) without re-encoding.

    Pixels stay byte-identical; JFIF (APP0) and everything from start-of-scan on is kept.
    The Android app does the same before a photo ever leaves the phone.
    """
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(b"\xff\xd8")
    i, n = 2, len(data)
    while i + 4 <= n and data[i] == 0xFF:
        marker = data[i + 1]
        if marker == 0xDA:
            break
        (seglen,) = struct.unpack(">H", data[i + 2:i + 4])
        if not (0xE1 <= marker <= 0xEF or marker == 0xFE):
            out += data[i:i + 2 + seglen]
        i += 2 + seglen
    out += data[i:]
    return bytes(out)
