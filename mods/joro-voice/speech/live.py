"""Tells the open talk page what is new, at the moment it is there. It only shows: nothing that comes in is read.

The page is a file, so it reaches us by a WebSocket, the one connection that such a page may open without our
loosening anything for other pages. A small file beside the talks tells it the port and the secret; both are new each
time voice starts. Who asks without the secret, under another name than ours, or from a web site, gets nothing.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import secrets
import socket
import threading
import time

PLACE = "live.js"
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_MOST_HEAD, _MOST_PAGES, _MOST_WAITING = 8192, 16, 500
_MOST_ASKING, _ASKING = 8, 5.0       # so many may be asking at the same time, and for so many seconds in all
_FROM_A_FILE = "null"        # what a browser calls the origin of a page that is a file; a web site has its own


def frame(text, kind=1):
    """One whole message, as a server sends it."""
    data = text.encode()
    if len(data) < 126:
        size = bytes([len(data)])
    elif len(data) < 65536:
        size = b"\x7e" + len(data).to_bytes(2)
    else:
        size = b"\x7f" + len(data).to_bytes(8)
    return bytes([0x80 | kind]) + size + data


def wanted(head, port, secret):
    """The key and the talk that this request names, or None when it is not from our page."""
    first, *lines = head.split("\r\n")
    method, _, rest = first.partition(" ")
    path = rest.partition(" ")[0]
    given = {}
    for line in lines:
        name, colon, value = line.partition(":")
        if colon and given.setdefault(name.strip().lower(), value.strip()) != value.strip():
            return None          # twice, and not the same
    _, _, after = path.partition("/")
    said, _, talk = after.partition("/")
    is_ours = secrets.compare_digest(said.encode(), secret.encode())
    if not is_ours or method != "GET" or given.get("host") != f"127.0.0.1:{port}" or given.get("origin") != _FROM_A_FILE \
            or given.get("upgrade", "").lower() != "websocket" or not given.get("sec-websocket-key"):
        return None
    return given["sec-websocket-key"], talk


class Live:
    """`first(talk)` gives what a page gets that has just come, or None. It is called from another thread, and holds
    `changing`, the one lock for what the talks are and what the pages were told of them."""

    def __init__(self, folder, first, changing):
        self._place, self._first, self._changing = Path(folder) / PLACE, first, changing
        self._pages, self._asking = {}, threading.BoundedSemaphore(_MOST_ASKING)
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)     # nobody else can take this port beside us
        self._server.bind(("127.0.0.1", 0))
        self._server.listen()
        self.port, self.secret = self._server.getsockname()[1], secrets.token_urlsafe(32)
        self._written = f"live({json.dumps({'port': self.port, 'secret': self.secret})})\n"
        try:
            self._place.parent.mkdir(parents=True, exist_ok=True)
            beside = self._place.with_suffix(".new")
            beside.write_text(self._written, encoding="ascii")
            replace(beside, self._place)
            threading.Thread(target=self._accept, name="pages", daemon=True).start()
        except BaseException:
            self._server.close()
            raise

    @property
    def is_seen(self):
        return bool(self._pages)

    def send(self, message):
        """To every page. One that takes nothing any more is dropped; it comes back by itself and gets everything."""
        data = frame(json.dumps(message))
        with self._changing:
            for page, waiting in list(self._pages.items()):
                if waiting.qsize() > _MOST_WAITING:
                    self._drop(page)
                else:
                    waiting.put(data)

    def close(self):
        self._server.close()
        with self._changing:
            for page in list(self._pages):
                self._drop(page)
        try:
            if self._place.read_text(encoding="ascii") == self._written:   # voice may have moved to another program already
                self._place.unlink()
        except (OSError, ValueError):
            pass

    def _drop(self, page):
        waiting = self._pages.pop(page, None)
        if waiting:
            waiting.put(None)
            try:
                page.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _accept(self):
        while True:
            try:
                page, _ = self._server.accept()
            except OSError:
                if self._server.fileno() < 0:
                    return                       # closed by us
                time.sleep(0.05)                 # the other side was gone again already
                continue
            if not self._asking.acquire(blocking=False):
                page.close()                     # ours tries again by itself
                continue
            try:
                threading.Thread(target=self._serve, args=(page,), name="page", daemon=True).start()
            except RuntimeError:                 # no thread to be had just now
                self._asking.release()
                page.close()

    def _serve(self, page):
        try:
            with page:
                try:
                    talk = self._let_in(page)
                finally:
                    self._asking.release()
                if talk is not None:
                    page.settimeout(None)
                    self._show(page, talk)
        except (OSError, RuntimeError):
            pass
        finally:
            with self._changing:
                self._drop(page)

    def _let_in(self, page):
        """The talk that our page asks for, or None for anybody else."""
        end, head = time.monotonic() + _ASKING, b""
        while b"\r\n\r\n" not in head and len(head) < _MOST_HEAD:
            page.settimeout(max(end - time.monotonic(), 0.001))
            piece = page.recv(4096)
            if not piece:
                return None
            head += piece
        asked = wanted(head.partition(b"\r\n\r\n")[0].decode("latin-1"), self.port, self.secret)
        if asked is None or len(self._pages) >= _MOST_PAGES:
            page.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return None
        key, talk = asked
        accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
        page.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
        return talk

    def _show(self, page, talk):
        waiting = queue.SimpleQueue()
        with self._changing:                    # what is new from here on comes after what it gets first
            self._pages[page] = waiting
            first = self._first(talk)
            if first is not None:
                waiting.put(frame(json.dumps(first)))
        threading.Thread(target=self._until_it_goes, args=(page,), name="page gone", daemon=True).start()
        while True:
            data = waiting.get()
            if data is None:
                return
            page.sendall(data)

    def _until_it_goes(self, page):
        """What a page sends is thrown away. Only that it has gone counts."""
        try:
            while page.recv(4096):
                pass
        except OSError:
            pass
        with self._changing:
            self._drop(page)


def replace(source, target, tries=40):
    """Windows refuses it while somebody reads the file, which lasts a moment."""
    for left in reversed(range(tries)):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(0.025)
