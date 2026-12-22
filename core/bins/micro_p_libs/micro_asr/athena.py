"""Опциональный вход single_plugin для Капсулы Мини. См. extras/athena."""

import struct

from micro_asr.errors import AsrError

COMMAND = "exec /home/microp/micro_asr/bins/mini-athena live 2>/dev/null"
FRAME_MS = 16
PACKET = 516  # uint32 LE (номер << 1 | VAD) и 256 отсчётов S16_LE


class Endpoint:
    """Решения Athena до AGC. Время считаем по звуку, включая начало."""

    def __init__(self, silence, start_timeout, max_seconds, min_speech):
        import math
        if not (silence > 0 and start_timeout >= 0 and max_seconds > 0
                and 0 < min_speech <= 10):
            raise AsrError("недопустимые интервалы Athena")
        self.silence = math.ceil(silence * 1000)
        self.start = math.ceil(start_timeout * 1000)
        self.limit = math.ceil(max_seconds * 1000)
        self.need = max(17, math.ceil(min_speech * 1000 / FRAME_MS))
        self.history = bytearray(max(25, self.need))
        self.ms = self.last = self.pos = self.count = 0
        self.speech = self.finished = False

    def update(self, bit):
        self.ms += FRAME_MS
        if not self.speech:
            self.count += bit - self.history[self.pos]
            self.history[self.pos] = bit
            self.pos = (self.pos + 1) % len(self.history)
            self.speech = self.count >= self.need
        if self.speech:
            if bit:
                self.last = self.ms
            elif self.ms - self.last >= self.silence:
                self.finished = True
        elif self.ms >= self.start:
            self.finished = True
        if self.ms >= self.limit:
            self.finished = True


class AthenaMic:
    """Один процесс DSP на два последовательных потребителя WW → ASR."""

    source = "athena"

    def __init__(self):
        self.pipe = None
        self.frame = bytearray(PACKET)
        self.seq = self.last = None

    def _start(self):
        # Только MicroPython Unix на колонке. Обычным входам ffi не нужен.
        import ffi
        import select
        import time
        self.clock = time.ticks_ms
        self.diff = time.ticks_diff
        self.lib = ffi.open("libc.so.6")
        popen = self.lib.func("p", "popen", "ss")
        fileno = self.lib.func("i", "fileno", "p")
        self.pclose = self.lib.func("i", "pclose", "p")
        self.recv = self.lib.func("i", "read", "ipi")
        self.wait = select.poll()
        self.pipe = popen(COMMAND, "r")
        if not self.pipe:
            raise AsrError("не удалось запустить mini-athena")
        self.fd = fileno(self.pipe)
        self.wait.register(self.fd, 1)

    def open(self, rate=16000, channels=1):
        if rate != 16000 or channels != 1:
            raise AsrError("Athena требует моно 16 кГц")
        try:
            if not self.pipe:
                self._start()
            self._flush()
        except Exception:
            self.shutdown()
            raise
        return self

    def _ready(self, timeout):
        events = self.wait.poll(timeout)
        if events and events[0][1] != 1:  # в том числе POLLIN | POLLHUP
            self.shutdown()
            raise AsrError("mini-athena остановлен, проверьте check и mute")
        return bool(events)

    def _receive(self):
        if self.recv(self.fd, self.frame, PACKET) != PACKET:
            self.shutdown()
            raise AsrError("неполный пакет mini-athena")

    def _flush(self):
        # Не отправлять в ASR очередь со словом активации и сигналом готовности.
        self.seq = self.last = None
        for _ in range(256):
            if not self._ready(0):
                return
            self._receive()
        self.shutdown()
        raise AsrError("не удалось очистить очередь mini-athena")

    def _packet(self, strict):
        if not self.pipe or not self._ready(1200):
            self.shutdown()
            raise AsrError("нет данных mini-athena")
        self._receive()
        tag = struct.unpack_from("<I", self.frame, 0)[0]
        seq = tag >> 1
        if strict and self.seq is not None and seq != (self.seq + 1) % 2147483648:
            self.shutdown()
            raise AsrError("пропуск звука в вопросе")
        self.seq = seq
        return self.frame[4:], tag & 1

    def read(self, size=None):
        # Два блока для microWakeWord. После долгой паузы забываем старый звук.
        if self.last is not None and self.diff(self.clock(), self.last) > 200:
            self._flush()
        data = self._packet(False)[0] + self._packet(False)[0]
        self.last = self.clock()
        return bytes(data)

    def read_until_silence(self, silence, start_timeout, max_seconds,
                           min_speech, check, cancel):
        ep = Endpoint(silence, start_timeout, max_seconds, min_speech)
        data = bytearray()
        while not ep.finished:
            check(cancel)
            pcm, bit = self._packet(True)
            data.extend(pcm)
            ep.update(bit)
        check(cancel)
        return bytes(data), ep.speech

    def close(self):
        # WW и ASR отпускают источник по очереди. Процесс принадлежит Speech.
        self.last = None

    def shutdown(self):
        if self.pipe:
            pipe, self.pipe = self.pipe, None
            self.pclose(pipe)
