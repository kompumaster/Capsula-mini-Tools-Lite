"""FLAC metadata: native `fLaC` и Ogg FLAC (VORBIS_COMMENT)."""

from micro_player.metadata.vorbis import parse_comments

MAX_COMMENT_BYTES = 16 * 1024
MAX_BLOCKS = 128


class FlacBlockParser:
    """Потоковый разбор metadata blocks FLAC после сигнатуры `fLaC`."""

    def __init__(self):
        self.done = False
        self._buffer = bytearray()
        self._state = "header"
        self._skip = 0
        self._comment_len = 0
        self._last = False
        self._blocks = 0

    def feed(self, data):
        if self.done or not data:
            return None
        if self._skip:
            if len(data) <= self._skip:
                self._skip -= len(data)
                return None
            data = data[self._skip:]
            self._skip = 0
        self._buffer.extend(data)
        result = None
        while not self.done:
            if self._state == "header":
                if len(self._buffer) < 4:
                    break
                first = self._buffer[0]
                last = bool(first & 0x80)
                block_type = first & 0x7F
                length = ((self._buffer[1] << 16)
                          | (self._buffer[2] << 8)
                          | self._buffer[3])
                self._buffer = self._buffer[4:]
                self._blocks += 1
                if self._blocks > MAX_BLOCKS:
                    self.done = True
                    break
                if (block_type == 4 and 0 < length <= MAX_COMMENT_BYTES):
                    self._state = "comment"
                    self._comment_len = length
                    self._last = last
                    continue
                if last:
                    self.done = True
                    break
                if length:
                    if len(self._buffer) >= length:
                        self._buffer = self._buffer[length:]
                    else:
                        self._skip = length - len(self._buffer)
                        self._buffer = bytearray()
                        break
                continue
            # comment block
            if len(self._buffer) < self._comment_len:
                break
            payload = bytes(self._buffer[:self._comment_len])
            self._buffer = self._buffer[self._comment_len:]
            parsed = parse_comments(payload)
            if parsed:
                result = parsed
            self._state = "header"
            if self._last:
                self.done = True
                break
        return result


class FlacMetadataParser:
    """Определяет native FLAC или Ogg FLAC по первым байтам."""

    def __init__(self):
        self.done = False
        self._probe = bytearray()
        self._mode = None
        self._native = None
        self._ogg = None

    def feed(self, data):
        if self.done or not data:
            return None
        if self._mode is None:
            self._probe.extend(data)
            if len(self._probe) < 4:
                return None
            head = bytes(self._probe[:4])
            if head == b"fLaC":
                self._mode = "native"
                self._native = FlacBlockParser()
                rest = bytes(self._probe[4:])
                self._probe = None
                result = self._native.feed(rest)
                self.done = self._native.done
                return result
            if head == b"OggS":
                from micro_player.metadata.ogg import OggMetadataParser
                self._mode = "ogg"
                self._ogg = OggMetadataParser()
                payload = bytes(self._probe)
                self._probe = None
                result = self._ogg.feed(payload)
                self.done = self._ogg.done
                return result
            self.done = True
            return None
        if self._mode == "native":
            result = self._native.feed(data)
            self.done = self._native.done
            return result
        result = self._ogg.feed(data)
        self.done = self._ogg.done
        return result
