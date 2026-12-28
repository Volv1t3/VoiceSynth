"""Just enough WebSocket (RFC 6455) for the link between two VoiceSynths, with no dependency."""

import base64
import hashlib
import os
import socket
import struct
import threading
import urllib.parse

_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
LARGEST = 96 * 1024 * 1024
QUIET = 60  # seconds without a byte before the other end is taken to be gone
PING = 20


def _accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1(key.encode() + _GUID).digest()).decode()


class WebSocket:
    def __init__(self, sock, reader, mask: bool):
        self.sock, self._reader, self._mask = sock, reader, mask
        self._lock = threading.Lock()
        self.closed = threading.Event()
        sock.settimeout(QUIET)
        threading.Thread(target=self._keep_alive, daemon=True).start()

    def _keep_alive(self):
        while not self.closed.wait(PING):
            try:
                self._frame(0x9, b"")
            except OSError:
                self.close()

    def _frame(self, opcode: int, data: bytes):
        head = bytearray([0x80 | opcode])
        bit = 0x80 if self._mask else 0
        if len(data) < 126:
            head.append(bit | len(data))
        elif len(data) < 65536:
            head += bytes([bit | 126]) + struct.pack(">H", len(data))
        else:
            head += bytes([bit | 127]) + struct.pack(">Q", len(data))
        if self._mask:
            key = os.urandom(4)
            head += key
            data = _xor(data, key)
        with self._lock:
            self.sock.sendall(bytes(head) + data)

    def send(self, text: str):
        self._frame(0x1, text.encode())

    def _read(self, n: int) -> bytes:
        data = self._reader.read(n)
        if len(data) != n:
            raise OSError("The connection closed.")
        return data

    def receive(self):
        """The next message, or None once the connection is over."""
        parts, size = [], 0
        try:
            while True:
                first, second = self._read(2)
                opcode, length = first & 0x0F, second & 0x7F
                if length == 126:
                    length = struct.unpack(">H", self._read(2))[0]
                elif length == 127:
                    length = struct.unpack(">Q", self._read(8))[0]
                if length + size > LARGEST:
                    raise OSError("That message is too large.")
                key = self._read(4) if second & 0x80 else None
                data = self._read(length)
                if key:
                    data = _xor(data, key)
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    self._frame(0xA, data)
                elif opcode in (0x0, 0x1, 0x2):
                    parts.append(data)
                    size += length
                    if first & 0x80:
                        return b"".join(parts).decode()
        except (OSError, ValueError):
            pass
        self.close()
        return None

    def close(self):
        if not self.closed.is_set():
            self.closed.set()
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _xor(data: bytes, key: bytes) -> bytes:
    pad = (key * (len(data) // 4 + 1))[: len(data)]
    return (int.from_bytes(data, "little") ^ int.from_bytes(pad, "little")).to_bytes(len(data), "little")


def accept(handler) -> WebSocket:
    """Turn a request the HTTP server is handling into a socket."""
    key = handler.headers.get("Sec-WebSocket-Key")
    if not key or handler.headers.get("Upgrade", "").lower() != "websocket":
        raise ValueError("This address is for a WebSocket.")
    handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         f"Sec-WebSocket-Accept: {_accept_key(key)}\r\n\r\n").encode())
    handler.wfile.flush()
    handler.close_connection = True
    return WebSocket(handler.connection, handler.rfile, mask=False)


def connect(url: str, token: str, path: str) -> WebSocket:
    parts = urllib.parse.urlsplit(url if "://" in url else "http://" + url)
    sock = socket.create_connection((parts.hostname, parts.port or 80), timeout=10)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                      f"Authorization: Bearer {token}\r\n\r\n").encode())
        reader = sock.makefile("rb")
        status = reader.readline(4096)
        headers = {}
        while (line := reader.readline(4096).strip()):
            name, _, value = line.decode("latin-1").partition(":")
            headers[name.strip().lower()] = value.strip()
        if b" 101 " not in status or headers.get("sec-websocket-accept") != _accept_key(key):
            raise OSError(f"The other computer refused the link: {status.decode(errors='replace').strip()}")
    except Exception:
        sock.close()
        raise
    return WebSocket(sock, reader, mask=True)
