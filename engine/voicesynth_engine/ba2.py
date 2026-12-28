"""Read files out of a Bethesda .ba2 archive (general type: voices, not textures).

Header: "BTDX", version, "GNRL", file count, offset of the name table. Then one 36-byte
record per file; the names follow the data, each as a uint16 length and the text.
"""

import struct
import zlib

_HEADER = struct.Struct("<4sI4sIQ")
_RECORD = struct.Struct("<I4sIIQIII")  # name hash, ext, folder hash, flags, offset, packed, size, marker
LARGEST = 100_000_000  # far beyond any voice line


def entries(archive) -> dict:
    """{relative path with /: (offset, packed size, size)}"""
    with open(archive, "rb") as f:
        head = f.read(_HEADER.size)
        if len(head) < _HEADER.size or head[:4] != b"BTDX":
            raise ValueError(f"Not a .ba2 archive: {archive}")
        _, version, kind, count, names_at = _HEADER.unpack(head)
        if kind != b"GNRL" or version not in (1, 7, 8):
            raise ValueError(f"This archive holds no voice files ({kind.decode(errors='replace')} v{version}).")
        records = f.read(count * _RECORD.size)
        f.seek(names_at)
        found = {}
        for i in range(count):
            _, _, _, _, offset, packed, size, _ = _RECORD.unpack_from(records, i * _RECORD.size)
            (length,) = struct.unpack("<H", f.read(2))
            name = f.read(length).decode("utf-8", errors="replace").replace("\\", "/")
            found[name] = (offset, packed, size)
    return found


def read(archive, entry) -> bytes:
    offset, packed, size = entry
    if max(packed, size) > LARGEST:
        raise ValueError("That archive entry is implausibly large.")
    with open(archive, "rb") as f:
        f.seek(offset)
        data = f.read(packed or size)
    return zlib.decompressobj().decompress(data, size) if packed else data
