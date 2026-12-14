"""Упрощённый фонетический транслит для поиска станций.

Обычный `translit()` разводит «сектор» (`sektor`) и `sector`, «джаз»
(`dzhaz`) и `jazz`, «прогрессив» (`progressiv`) и `progressive`.
Здесь латиница после транслита упрощается: буквосочетания сводятся к
одному звуку, двойные буквы и немая конечная `e` убираются. Цифры не
меняются, чтобы битрейты и номера оставались точными.
"""

from micro_radio.text import normalize, translit

_VOWELS = "aeiouy"


def _is_digit(char):
    code = ord(char)
    return 0x30 <= code <= 0x39


def _emit(out, char):
    if out and char == out[-1] and not _is_digit(char):
        return
    out.append(char)


def _fold_token(token):
    value = token.lower()
    out = []
    index = 0
    size = len(value)
    while index < size:
        char = value[index]
        if char == "s" and index + 3 < size \
                and value[index + 1] == "h" \
                and value[index + 2] == "c" \
                and value[index + 3] == "h":
            _emit(out, "s")
            _emit(out, "h")
            index += 4
            continue
        if char == "d" and index + 2 < size \
                and value[index + 1] == "z" \
                and value[index + 2] == "h":
            _emit(out, "j")
            index += 3
            continue
        if char == "z" and index + 1 < size \
                and value[index + 1] == "h":
            _emit(out, "j")
            index += 2
            continue
        if char == "k" and index + 1 < size \
                and value[index + 1] == "h":
            _emit(out, "h")
            index += 2
            continue
        if char == "p" and index + 1 < size \
                and value[index + 1] == "h":
            _emit(out, "f")
            index += 2
            continue
        if char == "t" and index + 1 < size \
                and value[index + 1] == "h":
            _emit(out, "t")
            index += 2
            continue
        if char == "c" and index + 1 < size \
                and value[index + 1] == "k":
            _emit(out, "k")
            index += 2
            continue
        if char == "y" and index + 1 < size:
            following = value[index + 1]
            if following == "u":
                _emit(out, "u")
                index += 2
                continue
            if following == "a":
                _emit(out, "a")
                index += 2
                continue
            if following == "o":
                _emit(out, "o")
                index += 2
                continue
            if following == "e":
                _emit(out, "e")
                index += 2
                continue
        if char == "x":
            _emit(out, "k")
            _emit(out, "s")
        elif char == "w":
            _emit(out, "v")
        elif char == "c" or char == "q":
            _emit(out, "k")
        else:
            _emit(out, char)
        index += 1
    value = "".join(out)
    if (len(value) > 3 and value.endswith("e")
            and not _is_digit(value[-2])
            and value[-2] not in _VOWELS):
        value = value[:-1]
    return value


def fold(text):
    """Упростить уже нормализованный и транслитерированный текст."""
    result = []
    for token in str(text).split(" "):
        if token:
            result.append(_fold_token(token))
    return " ".join(result)


def key(text):
    """Упростить нормализованный ключ станции или запроса."""
    return fold(translit(str(text)))


def simplify(text):
    """Нормализовать, транслитерировать и упростить произвольный текст."""
    return key(normalize(text))
