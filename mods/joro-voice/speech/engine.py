"""The speech engine: whisper-server, kept loaded, ours alone, and gone when we are."""

import http.client
import json
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import threading
import time

import listen
import sound
import windows

MODEL = "ggml-medium.en-q5_0.bin"  # knows English only; a model for all languages wrote English speech down in another one
# The engine hears 50 steps a second. 768 is 15 seconds; at 384 it starts to repeat words.
WHOLE, QUICK = 768, 512
_BOUNDARY = "joro-voice-" + secrets.token_hex(8)
_NOT_WORDS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[\u266a\u266b]+")


def wave_file(pcm):
    """A WAV file in memory."""
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(pcm), b"WAVE", b"fmt ", 16, 1, 1, sound.RATE, sound.RATE * 2, 2, 16,
                       b"data", len(pcm)) + pcm


def form(fields, pcm):
    parts = [f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields.items()]
    parts.append(f'--{_BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                 "Content-Type: audio/wav\r\n\r\n".encode() + wave_file(pcm) + f"\r\n--{_BOUNDARY}--\r\n".encode())
    return b"".join(parts)


class Engine:
    """One request at a time. `cancel` may come from another thread.

    The server listens on 127.0.0.1 only, on a free port, and answers only under a path nobody can
    guess. Before any sound is sent, the port's owner is checked to be the process started here.
    """

    def __init__(self, folder, model=MODEL):
        self._folder, self._model = Path(folder), model
        self._path = "/" + secrets.token_urlsafe(24)
        self._process = self._job = self._connection = None
        self._switch, self._current = threading.Lock(), threading.Lock()
        self._is_closed = False

    @property
    def pid(self):
        return self._process.pid if self._process else None

    def start(self):
        """Starts the server unless it runs, and waits until the model is loaded."""
        with self._switch:
            if self._is_closed:
                raise listen.Cancelled
            if self._process and self._process.poll() is None:
                return
            program, model = self._folder / "whisper-server.exe", self._folder / self._model
            for needed in (program, model):
                if not needed.is_file():
                    raise OSError(f"the speech engine is not complete: {needed} is missing")
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self._port = probe.getsockname()[1]
            self._process = subprocess.Popen(
                [str(program), "--model", str(model), "--host", "127.0.0.1", "--port", str(self._port), "--request-path", self._path,
                 "--language", "en", "--beam-size", "1", "--best-of", "1", "--audio-ctx", str(WHOLE), "--no-fallback", "--suppress-nst",
                 "--no-language-probabilities"],
                cwd=self._folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self._job = windows.end_with_us(self._process)
            self._wait_until_ready()
        self.recognize(bytes(sound.RATE * 2), "")  # the first request is slow; let it be this one

    def _wait_until_ready(self, seconds=60):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self._process.poll() is not None:
                raise OSError(f"the speech engine ended while starting (code {self._process.returncode})")
            owner = windows.listener_of(self._port)
            if owner is not None and owner != self._process.pid:
                self._process.kill()
                raise OSError("another program took the speech engine's port; switch voice on again")
            if owner is not None:
                try:
                    status, _ = self._ask("GET", "/health", None, 2)
                    if status == 200:
                        return
                except (OSError, http.client.HTTPException):
                    pass
            time.sleep(0.05)
        self._process.kill()
        raise OSError("the speech engine did not start in time")

    def _ask(self, method, path, body, seconds):
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=seconds)
        try:
            connection.connect()
            with self._current:
                self._connection = connection
            connection.request(method, self._path + path, body, {"Content-Type": f"multipart/form-data; boundary={_BOUNDARY}"} if body else {})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            with self._current:
                was_cancelled = self._connection is not connection
                self._connection = None
            connection.close()
            if was_cancelled and body:
                raise listen.Cancelled

    def recognize(self, pcm, hint, is_quick=False, seconds=30):
        """The text of at most 15 seconds of sound. TimeoutError when the engine takes longer than `seconds`."""
        if len(pcm) < sound.RATE * 2:
            pcm += bytes(sound.RATE * 2 - len(pcm))  # the engine wants one second at least
        if self._process is None or self._process.poll() is not None:
            self.start()
        fields = {"response_format": "json", "temperature": "0", "no_timestamps": "true", "prompt": hint, "audio_ctx": QUICK if is_quick else WHOLE}
        status, answer = self._ask("POST", "/inference", form(fields, pcm), seconds)
        if status != 200:
            raise OSError(f"the speech engine answered with an error ({status})")
        return " ".join(_NOT_WORDS.sub(" ", json.loads(answer)["text"]).split())

    def cancel(self):
        """Drops the running request; the server stops working on it when it sees the closed connection."""
        with self._current:
            connection, self._connection = self._connection, None
            if connection and connection.sock:
                try:
                    connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self):
        self._is_closed = True
        self.cancel()
        if self._process:
            self._process.kill()
            self._process.wait(5)
