"""Sound: what was recorded, whether somebody spoke, and the microphone.

Nothing here is ever written to disk. The microphone is Windows' own winmm, through ctypes.
"""

import array
import bisect
import ctypes
from ctypes import wintypes
import threading

RATE = 16000                 # samples a second, 16 bit, one channel: what the engine takes
FRAME = RATE // 50           # 20 ms, the step in which sound is judged
BUFFER = RATE // 25 * 2      # bytes: 40 ms, one buffer of the microphone

_FAINT = 60                  # below this level nothing counts as sound
_ABOVE_ROOM = 2.5            # times the level of the room
_LOUD = 1200                 # above this level everything counts as sound, however loud the room is
_WINDOW = 1500               # frames, 30 s, from which the level of the room is taken
_SURE, _PERHAPS = 0.6, 0.5   # how much 40 ms must repeat themselves to be a voice, or to be one perhaps
MIN_VOICED = 4               # frames, 80 ms: most short words have six
_MIN_PERHAPS = 2             # frames in a short sound that is worth a question to the engine
_SHORT = 3 * RATE            # samples in which a short sound stands alone
_SHORT_MOST = 75             # frames of sound in them
_MIN_HOLD = 0.25             # seconds
PAUSE = 15                   # frames, 300 ms: shorter gaps lie inside words
_ALONE_PAUSE = 20            # frames before a last word that stands alone
_ALONE_MOST = 60             # frames of that word


def _level(frame):
    return (sum(map(int.__mul__, frame, frame)) / len(frame)) ** 0.5


def _pitch(samples):
    """How much 40 ms of sound repeat themselves at the pitch of a voice, up to 1. Noise and clicks do little."""
    most = 0.0
    low = [sum(samples[n:n + 4]) / 4 for n in range(0, len(samples) - 3, 4)]  # 4000 a second
    middle = sum(low) / len(low)
    low = [value - middle for value in low]
    for lag in range(10, 58):                                                 # 400 to 70 Hz
        first, second = low[:-lag], low[lag:]
        power = (sum(map(float.__mul__, first, first)) * sum(map(float.__mul__, second, second))) ** 0.5
        if power:
            most = max(most, sum(map(float.__mul__, first, second)) / power)
            if most > _SURE:
                break
    return most


class Take:
    """One listening: the sound, and for each 20 ms whether there was any.

    The level of the room is the one that a tenth of the last half minute stays below. It gets
    better with every pause, and then that half minute is judged again: a quiet voice that began at
    once must not be taken for the room.
    """

    def __init__(self):
        self.pcm = bytearray()
        self.active = []
        self._levels, self._sorted, self._voiced, self._perhaps = [], [], [], []
        self._bound = self._voiced_before = 0
        self._sound_before = self._voice_before = 0  # frames up to the last sound and the last voice before that half minute

    def add(self, data):
        self.pcm += data
        size = FRAME * 2
        while (len(self._levels) + 1) * size <= len(self.pcm):
            at = len(self._levels) * size
            level = _level(array.array("h", bytes(self.pcm[at:at + size])))
            self._levels.append(level)
            pitch = _pitch(array.array("h", bytes(self.pcm[at - size:at + size]))) if level > _FAINT and at >= size else 0.0
            self._voiced.append(pitch > _SURE)
            self._perhaps.append(pitch > _PERHAPS)
            bisect.insort(self._sorted, level)
            if len(self._sorted) > _WINDOW:
                left = len(self._levels) - _WINDOW - 1
                del self._sorted[bisect.bisect_left(self._sorted, self._levels[left])]
                if self.active[left]:
                    self._sound_before = left + 1
                    if self._voiced[left]:
                        self._voice_before, self._voiced_before = left + 1, self._voiced_before + 1
            bound = max(_FAINT, min(_LOUD, self._sorted[len(self._sorted) // 10] * _ABOVE_ROOM))
            self.active.append(level > bound)
            if bound != self._bound:
                self._bound = bound
                self.active[-_WINDOW:] = [each > bound for each in self._levels[-_WINDOW:]]

    @property
    def voiced(self):
        """How many frames hold a voice."""
        return self._voiced_before + sum(map(bool.__and__, self.active[-_WINDOW:], self._voiced[-_WINDOW:]))

    def voiced_from(self, start, end=None):
        """How many frames between two samples hold a voice."""
        first, last = start // FRAME, None if end is None else end // FRAME
        return sum(map(bool.__and__, self.active[first:last], self._voiced[first:last]))

    def next_voice(self, start):
        """The sample from `start` on where a voice begins, or may turn out to have begun: what is quiet
        now can still prove to be one, for half a minute. The end when there is none.
        """
        settled = len(self.active) - _WINDOW
        return next((n for n in range(start // FRAME, len(self.active)) if self._voiced[n] and (self.active[n] or n >= settled)),
                    len(self.active)) * FRAME

    @property
    def last_voice(self):
        """The sample after the last voice. Other noise does not count as one."""
        for n in range(len(self.active) - 1, max(-1, len(self.active) - 1 - _WINDOW), -1):
            if self.active[n] and self._voiced[n]:
                return (n + 1) * FRAME
        return self._voice_before * FRAME

    def silence(self):
        """Seconds since the last voice, or since the beginning."""
        return (len(self.active) * FRAME - self.last_voice) / RATE

    @property
    def seconds(self):
        return len(self.pcm) / 2 / RATE

    @property
    def last_sound(self):
        """The sample after the last sound."""
        for n in range(len(self.active) - 1, max(-1, len(self.active) - 1 - _WINDOW), -1):
            if self.active[n]:
                return (n + 1) * FRAME
        return self._sound_before * FRAME

    def sound_after(self, start):
        """The sample where the first sound from `start` on begins; the end when there is none."""
        begin = start // FRAME
        return next((n for n in range(begin, len(self.active)) if self.active[n]), len(self.active)) * FRAME

    def rest(self):
        """Seconds of silence at the end."""
        return (len(self.active) * FRAME - self.last_sound) / RATE

    def has_speech(self):
        return self.seconds >= _MIN_HOLD and self.voiced >= MIN_VOICED

    def short_sound(self, start=0):
        """The sample from which to listen when the last sound is short and only perhaps a voice, or None.

        The vowel of a quick "stop" often changes too fast for a sure pitch. A creak or a knock can look the same.
        """
        last = self.last_sound
        first = max(start, last - _SHORT)
        begin, end = first // FRAME, last // FRAME
        if self.seconds < _MIN_HOLD or sum(self.active[begin:end]) > _SHORT_MOST:
            return None
        return first if sum(map(bool.__and__, self.active[begin:end], self._perhaps[begin:end])) >= _MIN_PERHAPS else None

    def pauses(self, start=0):
        """The silent stretches between sounds from a sample on, as (first, last) samples."""
        found, begin, was_sound = [], None, False
        for number in range(start // FRAME, len(self.active)):
            if self.active[number]:
                if begin is not None and was_sound and number - begin >= PAUSE:
                    found.append((begin * FRAME, number * FRAME))
                begin, was_sound = None, True
            elif begin is None:
                begin = number
        return found

    def is_last_alone(self):
        """Whether the last thing said was short and came after a clear pause."""
        pauses = self.pauses()
        if not pauses:
            return False
        first, last = pauses[-1]
        return last - first >= _ALONE_PAUSE * FRAME and self.last_sound - last <= _ALONE_MOST * FRAME


# ---- the microphone --------------------------------------------------------------------------
DONE = 1                     # WHDR_DONE
_MAPPER, _CALLBACK_EVENT = 0xFFFFFFFF, 0x00050000


class WaveFormat(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD), ("rate", wintypes.DWORD), ("bytes_a_second", wintypes.DWORD),
                ("block", wintypes.WORD), ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


class WaveHeader(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("length", wintypes.DWORD), ("recorded", wintypes.DWORD), ("user", ctypes.c_size_t),
                ("flags", wintypes.DWORD), ("loops", wintypes.DWORD), ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


FORMAT = WaveFormat(1, 1, RATE, RATE * 2, 2, 16, 0)


class WindowsMicrophone:
    """The default microphone. Windows converts to the format we ask for."""

    def __init__(self):
        self._winmm, self._kernel = ctypes.WinDLL("winmm"), ctypes.WinDLL("kernel32")
        self._kernel.CreateEventW.restype = wintypes.HANDLE
        self._kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._winmm.waveInOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.POINTER(WaveFormat), ctypes.c_size_t,
                                           ctypes.c_size_t, wintypes.DWORD]
        for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
            getattr(self._winmm, name).argtypes = [wintypes.HANDLE, ctypes.POINTER(WaveHeader), wintypes.UINT]
        for name in ("waveInStart", "waveInReset", "waveInClose"):
            getattr(self._winmm, name).argtypes = [wintypes.HANDLE]
        self._device, self._headers = wintypes.HANDLE(), []
        self._event = self._kernel.CreateEventW(None, False, False, None)

    def _check(self, code):
        if code:
            text = ctypes.create_unicode_buffer(256)
            self._winmm.waveInGetErrorTextW(code, text, 256)
            raise OSError(f"the microphone cannot be used: {text.value or code}")

    def open(self, _event=None):
        try:
            self._check(self._winmm.waveInOpen(ctypes.byref(self._device), _MAPPER, ctypes.byref(FORMAT), self._event, 0, _CALLBACK_EVENT))
        except OSError:
            self._kernel.CloseHandle(self._event)
            raise

    def add(self, header):
        size = ctypes.sizeof(header)
        if header not in self._headers:
            self._check(self._winmm.waveInPrepareHeader(self._device, ctypes.byref(header), size))
            self._headers.append(header)
        self._check(self._winmm.waveInAddBuffer(self._device, ctypes.byref(header), size))

    def start(self):
        self._check(self._winmm.waveInStart(self._device))

    def wait(self, _event=None):
        self._kernel.WaitForSingleObject(self._event, 50)

    def reset(self):
        """Hands back every buffer, the unfinished one too."""
        self._check(self._winmm.waveInReset(self._device))

    def close(self):
        for header in self._headers:
            self._winmm.waveInUnprepareHeader(self._device, ctypes.byref(header), ctypes.sizeof(header))
        self._winmm.waveInClose(self._device)
        self._kernel.CloseHandle(self._event)


class Recording:
    """The microphone, open from now until `stop`. Sound and errors arrive on a thread of its own."""

    def __init__(self, on_sound, on_error, device=WindowsMicrophone):
        self._on_sound, self._on_error, self._make = on_sound, on_error, device
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="microphone", daemon=True)
        self._thread.start()

    def stop(self):
        """Closes the microphone. When this returns, all sound has arrived."""
        self._stop.set()
        self._thread.join()

    def _run(self):
        try:
            device = self._make()
            device.open(None)
        except OSError as error:
            return self._on_error(error)
        memory = [ctypes.create_string_buffer(BUFFER) for _ in range(8)]
        try:
            waiting = [WaveHeader(data=ctypes.addressof(each), length=BUFFER) for each in memory]
            for header in waiting:
                device.add(header)
            device.start()
            while not self._stop.is_set():
                device.wait(None)
                while waiting[0].flags & DONE:
                    header = waiting.pop(0)
                    self._pass_on(header)
                    header.flags &= ~DONE
                    device.add(header)
                    waiting.append(header)
            device.reset()
            for header in waiting:
                self._pass_on(header)
        except OSError as error:
            self._on_error(error)
        finally:
            device.close()

    def _pass_on(self, header):
        if header.recorded:
            self._on_sound(ctypes.string_at(header.data, header.recorded))
