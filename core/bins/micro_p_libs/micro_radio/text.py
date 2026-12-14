"""Нормализация названий станций для поиска.

MicroPython плохо знает Unicode, поэтому нижний регистр для кириллицы
делается вручную, а пунктуация заменяется пробелами. Дальше имя
приводится к нескольким ключам: обычному, короткому алиасу и
транслиту. Поиск будет сравнивать запрос с этими ключами.
"""

STOPWORDS = ("радио", "radio", "fm", "онлайн", "online")

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d",
    "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}


def _lower(text):
    result = []
    for char in text:
        code = ord(char)
        if 0x41 <= code <= 0x5A:
            char = chr(code + 0x20)
        elif 0x410 <= code <= 0x42F:
            char = chr(code + 0x20)
        elif 0x400 <= code <= 0x40F:
            char = chr(code + 0x50)
        else:
            char = char.lower()
        result.append(char)
    return "".join(result)


def _keep(char):
    code = ord(char)
    if 0x30 <= code <= 0x39:
        return True
    if 0x61 <= code <= 0x7A:
        return True
    if 0x430 <= code <= 0x44F:
        return True
    return code in (0x451, 0x454, 0x456, 0x457, 0x491)


def normalize(text):
    """Нижний регистр, ё -> е, пунктуация -> пробел."""
    text = _lower(str(text)).replace("ё", "е")
    chars = []
    for char in text:
        chars.append(char if _keep(char) else " ")
    return " ".join("".join(chars).split())


def translit(text):
    """Русский текст в латиницу; ожидает уже нормализованную строку."""
    result = []
    for char in text:
        result.append(_TRANSLIT.get(char, char))
    return "".join(result)


def _strip_brackets(text):
    result = []
    depth = 0
    for char in text:
        if char in "([{":
            depth += 1
            result.append(" ")
        elif char in ")]}":
            if depth > 0:
                depth -= 1
            result.append(" ")
        elif depth == 0:
            result.append(char)
    return "".join(result)


def _digits_only(token):
    if not token:
        return False
    for char in token:
        code = ord(char)
        if code < 0x30 or code > 0x39:
            return False
    return True


def alias(text):
    """Короткий алиас без `радио`, `fm`, скобок и битрейта."""
    value = normalize(_strip_brackets(str(text)))
    tokens = []
    for token in value.split(" "):
        if not token:
            continue
        if token in STOPWORDS or _digits_only(token):
            continue
        tokens.append(token)
    result = " ".join(tokens)
    return result if result else value


def match_keys(name):
    """Ключи станции: имя, алиас и их транслит."""
    full = normalize(name)
    short = alias(name)
    keys = [full, short, translit(full), translit(short)]
    unique = []
    for key in keys:
        if key and key not in unique:
            unique.append(key)
    return {
        "name": full,
        "alias": short,
        "translit": translit(full),
        "translit_alias": translit(short),
        "keys": unique,
        "tokens": full.split(" ") if full else [],
    }


def _is_speech_char(char):
    """Буква или цифра, которые можно оставить в тексте для TTS."""
    code = ord(char)
    if 0x30 <= code <= 0x39:
        return True
    if 0x41 <= code <= 0x5A or 0x61 <= code <= 0x7A:
        return True
    if 0x400 <= code <= 0x4FF:
        return True
    if 0xC0 <= code <= 0x24F and code not in (0xD7, 0xF7):
        return True
    return False


def _trim_token(token):
    start = 0
    end = len(token)
    while start < end and not _is_speech_char(token[start]):
        start += 1
    while end > start and not _is_speech_char(token[end - 1]):
        end -= 1
    return token[start:end]


_DASH_CHARS = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"


def _is_dash(char):
    return char in _DASH_CHARS


def _speech_clean(text, keep_dash=False):
    chars = []
    for char in text:
        if _is_speech_char(char):
            chars.append(char)
        elif keep_dash and _is_dash(char):
            chars.append("-")
        else:
            chars.append(" ")
    tokens = "".join(chars).split()
    if not keep_dash:
        return " ".join(tokens)
    result = []
    for token in tokens:
        if token and all(char == "-" for char in token):
            if not result or result[-1] == "-":
                continue
            result.append("-")
            continue
        while token.startswith("-"):
            token = token[1:]
        while token.endswith("-"):
            token = token[:-1]
        if not token:
            continue
        result.append(token)
    while result and result[-1] == "-":
        result.pop()
    return " ".join(result)


_FREQ_UNITS = ("fm", "фм", "мгц", "mhz")


def _unit_kind(token):
    value = _lower(_trim_token(token))
    if value in _FREQ_UNITS:
        return True
    for unit in _FREQ_UNITS:
        if value.startswith(unit + "-"):
            return True
    return False


def _before_unit(token):
    return _lower(_trim_token(token)) in _FREQ_UNITS


def _parse_frequency(token):
    """Вернуть True/False для частоты (с единицей/без) или None."""
    value = _trim_token(token)
    if not value:
        return None
    index = 0
    length = len(value)
    while index < length and "0" <= value[index] <= "9":
        index += 1
    if index == 0 or index >= length or value[index] not in ".,":
        return None
    dot = index
    index += 1
    digits = index
    while index < length and "0" <= value[index] <= "9":
        index += 1
    if index == digits:
        return None
    number = value[:dot] + "." + value[dot + 1:index]
    try:
        freq = float(number)
    except (TypeError, ValueError):
        return None
    if freq < 65.0 or freq > 108.0:
        return None
    rest = value[index:]
    if not rest:
        return False
    lower = _lower(rest)
    for unit in _FREQ_UNITS:
        if lower == unit or lower.startswith(unit + "-"):
            return True
    return None


def _strip_frequency(text):
    tokens = text.split()
    if not tokens:
        return text
    removed = [False] * len(tokens)
    changed = False
    for index, token in enumerate(tokens):
        attached = _parse_frequency(token)
        if attached is None:
            continue
        removed[index] = True
        changed = True
        if not attached and index + 1 < len(tokens):
            if _unit_kind(tokens[index + 1]):
                removed[index + 1] = True
        if index > 0 and _before_unit(tokens[index - 1]):
            if index - 2 < 0 or not _trim_token(tokens[index - 2]):
                removed[index - 1] = True
    if not changed:
        return text
    return " ".join(
        token for index, token in enumerate(tokens)
        if not removed[index])


def speech_text(text, keep_dash=False):
    """Текст для TTS: буквы/цифры, без символов и эмодзи, один пробел.

    `keep_dash=True` оставляет тире/дефис между словами как разделитель
    (для названий треков), но убирает одиночные и крайние тире.
    """
    if text is None:
        return ""
    return _speech_clean(str(text), keep_dash)


def announce_name(name):
    """Название станции для озвучки: без частоты, символов и эмодзи."""
    if name is None:
        return ""
    return speech_text(_strip_frequency(str(name)))
