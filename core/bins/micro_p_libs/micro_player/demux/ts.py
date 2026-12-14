"""MPEG-TS: PAT/PMT, PES, извлечение аудио и timed ID3-метаданных.

На вход идут 188-байтные пакеты, на выходе - элементарный поток
AAC (ADTS) или MP3, который понимают обычные декодеры. Разбор
потоковый: `feed()` можно давать куски любого размера.

Сегменты HLS сбрасывают состояние на границе: PAT/PMT в каждом
сегменте повторяются, а PES-заголовки начинаются заново.
"""

from micro_player.metadata.id3 import id3_size, parse_tag

TS_PACKET = 188
TS_SYNC = 0x47
PAT_PID = 0
STREAM_AAC = 0x0F
STREAM_MP3 = (0x03, 0x04)
STREAM_METADATA = 0x15
AUDIO_TYPES = (STREAM_AAC,) + STREAM_MP3
MAX_METADATA_TAG = 64 * 1024


class TsDemuxer:
    """Потоковый демуксер TS -> AAC/MP3."""

    def __init__(self):
        self.reset()

    def reset(self):
        self._data = bytearray()
        self._pos = 0
        self._out = bytearray()
        self._pmt_pid = None
        self._audio_pid = None
        self._metadata_pid = None
        self._stream_type = None
        self._meta_buffer = bytearray()
        self._metadata = {}

    @property
    def stream_type(self):
        return self._stream_type

    def metadata(self):
        return dict(self._metadata)

    def feed(self, data):
        """Скормить произвольный кусок; вернуть готовый аудиопоток."""
        if data:
            self._data.extend(data)
        while len(self._data) - self._pos >= TS_PACKET:
            if self._data[self._pos] != TS_SYNC:
                index = self._find_sync()
                if index < 0:
                    tail = min(len(self._data) - self._pos,
                               TS_PACKET - 1)
                    self._pos = len(self._data) - tail
                    break
                self._pos = index
                continue
            packet = bytes(self._data[self._pos:self._pos + TS_PACKET])
            self._pos += TS_PACKET
            self._packet(packet)
        if self._pos > 4096:
            self._data = self._data[self._pos:]
            self._pos = 0
        result = bytes(self._out)
        self._out = bytearray()
        return result

    def _find_sync(self):
        size = len(self._data)
        index = self._data.find(b"\x47", self._pos)
        while index >= 0:
            if index + TS_PACKET >= size:
                return index
            if self._data[index + TS_PACKET] == TS_SYNC:
                return index
            index = self._data.find(b"\x47", index + 1)
        return -1

    def _packet(self, packet):
        if packet[3] & 0x80:
            return  # scrambled
        pid = ((packet[1] & 0x1F) << 8) | packet[2]
        pusi = bool(packet[1] & 0x40)
        control = (packet[3] >> 4) & 0x03
        offset = 4
        if control & 0x02:
            if offset >= TS_PACKET:
                return
            length = packet[offset]
            offset += 1 + length
        if not control & 0x01 or offset >= TS_PACKET:
            return
        payload = packet[offset:]
        if pid == PAT_PID:
            self._pat(payload, pusi)
        elif self._pmt_pid is not None and pid == self._pmt_pid:
            self._pmt(payload, pusi)
        elif self._audio_pid is not None and pid == self._audio_pid:
            self._pes(payload, pusi)
        elif self._metadata_pid is not None and pid == self._metadata_pid:
            self._metadata_pes(payload, pusi)

    def _section(self, payload, pusi):
        if not pusi or not payload:
            return None
        pointer = payload[0]
        start = 1 + pointer
        if start >= len(payload):
            return None
        section = payload[start:]
        if len(section) < 3:
            return None
        length = ((section[1] & 0x0F) << 8) | section[2]
        return section[:3 + length]

    def _pat(self, payload, pusi):
        section = self._section(payload, pusi)
        if not section or len(section) < 12 or section[0] != 0x00:
            return
        end = min(len(section), 3 + (((section[1] & 0x0F) << 8)
                                     | section[2]) - 4)
        pos = 8
        while pos + 4 <= end:
            program = (section[pos] << 8) | section[pos + 1]
            pid = ((section[pos + 2] & 0x1F) << 8) | section[pos + 3]
            if program != 0:
                self._pmt_pid = pid
                return
            pos += 4

    def _pmt(self, payload, pusi):
        section = self._section(payload, pusi)
        if not section or len(section) < 16 or section[0] != 0x02:
            return
        info_length = ((section[10] & 0x0F) << 8) | section[11]
        pos = 12 + info_length
        end = min(len(section), 3 + (((section[1] & 0x0F) << 8)
                                     | section[2]) - 4)
        while pos + 5 <= end:
            stream_type = section[pos]
            pid = ((section[pos + 1] & 0x1F) << 8) | section[pos + 2]
            es_length = ((section[pos + 3] & 0x0F) << 8) | section[pos + 4]
            if stream_type in AUDIO_TYPES:
                self._audio_pid = pid
                self._stream_type = stream_type
            elif stream_type == STREAM_METADATA:
                self._metadata_pid = pid
            pos += 5 + es_length

    def _pes(self, payload, pusi):
        if pusi:
            if len(payload) < 9 or payload[:3] != b"\x00\x00\x01":
                return
            header = payload[8]
            start = 9 + header
            if start > len(payload):
                return
            self._out.extend(payload[start:])
        else:
            self._out.extend(payload)

    def _metadata_pes(self, payload, pusi):
        if pusi:
            if len(payload) < 9 or payload[:3] != b"\x00\x00\x01":
                return
            header = payload[8]
            start = 9 + header
            if start > len(payload):
                return
            self._meta_buffer = bytearray(payload[start:])
        else:
            self._meta_buffer.extend(payload)
        self._consume_metadata()

    def _consume_metadata(self):
        data = self._meta_buffer
        while data:
            size = id3_size(data, 0)
            if size == 0:
                return
            if size < 0 or size > MAX_METADATA_TAG:
                self._meta_buffer = bytearray()
                return
            if len(data) < size:
                return
            parsed = parse_tag(data, 0)
            if parsed:
                self._metadata.update(parsed)
            self._meta_buffer = data[size:]
            data = self._meta_buffer
