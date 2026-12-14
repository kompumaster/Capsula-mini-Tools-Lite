"""Оценка качества потока по названию станции.

Используется только как вторичный ключ сортировки поиска: сначала
совпадение имени, потом качество. Число - условный балл: lossless
(`FLAC`, `WAV`, `ALAC`, `PCM`) выше любого битрейта, битрейт в кбит/с
идёт как есть, кодек без битрейта (`mp3`, `aac`, `ogg`, `opus`) -
как 128. Частоты (`96.4 FM`), годы и `80-х` битрейтом не считаются.
"""

from micro_radio.text import _lower

LOSSLESS_SCORE = 10000
DEFAULT_LOSSY_SCORE = 128

LOSSLESS_TOKENS = (
    "flac", "alac", "wav", "wave", "pcm", "ape", "dsd", "lossless",
)
LOSSY_TOKENS = (
    "mp3", "aac", "aacplus", "ogg", "opus", "vorbis", "m4a", "wma",
    "mp2",
)
SUPPORT_TOKENS = (
    "channel", "stream", "hq", "hd", "hdr", "stereo", "mono",
    "bitrate", "kbps", "kbit", "kbits", "kb", "кбит", "кбитс",
    "кб", "s", "с", "качество", "канала",
)
UNIT_TOKENS = (
    "kbps", "kbit", "kbits", "kb", "k", "кбит", "кбитс", "кб",
)
STANDALONE_BITRATES = (
    16, 24, 32, 40, 48, 56, 64, 96, 112, 128, 160, 192, 224, 256, 320,
)
SKIP_AFTER_NUMBER = ("х", "x", "s", "год", "года", "году", "гг")
SKIP_BEFORE_NUMBER = ("fm", "фм")


def _is_digit(char):
    code = ord(char)
    return 0x30 <= code <= 0x39


def _is_word(char):
    code = ord(char)
    if 0x30 <= code <= 0x39:
        return True
    if 0x61 <= code <= 0x7a:
        return True
    if 0x430 <= code <= 0x44f:
        return True
    return code in (0x451, 0x454, 0x456, 0x457, 0x491)


def _tokens(text):
    text = _lower(str(text))
    tokens = []
    current = []
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if _is_word(char):
            current.append(char)
        elif (char == "." and current and index + 1 < size
              and _is_digit(current[-1]) and _is_digit(text[index + 1])):
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
        index += 1
    if current:
        tokens.append("".join(current))
    return tokens


def _number_and_unit(token):
    index = 0
    size = len(token)
    while index < size and _is_digit(token[index]):
        index += 1
    if index == 0:
        return None, ""
    value = int(token[:index])
    return value, token[index:]


def _bitrate(tokens, index):
    value, unit = _number_and_unit(tokens[index])
    if value is None:
        return None, False
    if unit:
        if unit in UNIT_TOKENS:
            return value, True
        return None, False
    if (index + 1 < len(tokens)
            and tokens[index + 1] in UNIT_TOKENS):
        return value, False
    if value not in STANDALONE_BITRATES:
        return None, False
    if (index > 0 and tokens[index - 1] in SKIP_BEFORE_NUMBER):
        return None, False
    for offset in (1, 2):
        if index + offset < len(tokens):
            following = tokens[index + offset]
            if following in ("fm", "фм", "fm-hd") or \
                    following in SKIP_AFTER_NUMBER:
                return None, False
    return value, False


def score(name):
    """Условный балл качества названия станции."""
    tokens = _tokens(name)
    lossless = False
    lossy = False
    bitrates = []
    for index, token in enumerate(tokens):
        if token in LOSSLESS_TOKENS:
            lossless = True
            continue
        if token in LOSSY_TOKENS:
            lossy = True
            continue
        value, attached = _bitrate(tokens, index)
        if value is None:
            continue
        if attached:
            bitrates.append(value)
            continue
        if index + 1 < len(tokens) and tokens[index + 1] in UNIT_TOKENS:
            bitrates.append(value)
            continue
        if 8 <= value <= 1024:
            bitrates.append(value)
    if lossless:
        return LOSSLESS_SCORE
    if bitrates:
        return max(bitrates)
    if lossy:
        return DEFAULT_LOSSY_SCORE
    return 0


def base_name(key):
    """Убрать с конца форматы/битрейты: `sector jazz flac` -> `sector jazz`."""
    words = str(key).strip().split()
    if len(words) <= 1:
        return " ".join(words)
    for cut in range(1, len(words)):
        if is_format_suffix(" ".join(words[cut:])):
            return " ".join(words[:cut])
    return " ".join(words)


def is_format_suffix(text):
    """True, если `text` состоит только из обозначений формата/качества."""
    value = str(text).strip()
    if not value:
        return False
    tokens = value.split()
    strong = False
    for index, token in enumerate(tokens):
        if token in LOSSLESS_TOKENS or token in LOSSY_TOKENS:
            strong = True
            continue
        if token in SUPPORT_TOKENS or token in UNIT_TOKENS:
            continue
        number, attached = _number_and_unit(token)
        if number is None:
            return False
        if attached and attached in UNIT_TOKENS:
            strong = True
            continue
        if attached:
            return False
        if number in STANDALONE_BITRATES:
            strong = True
            continue
        if (index + 1 < len(tokens)
                and tokens[index + 1] in UNIT_TOKENS):
            strong = True
            continue
        return False
    return strong
