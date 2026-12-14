"""Метаданные контейнеров и потоков.

Парсеры чистые и потоковые: получают те же байты, что декодер, не
ходят в сеть и не блокируют цикл. Ошибка парсера отключает только
метаданные, аудио продолжает играть.
"""

from micro_player.metadata.base import MetadataTracker
from micro_player.metadata.flac import FlacMetadataParser
from micro_player.metadata.id3 import Id3Parser
from micro_player.metadata.ogg import OggMetadataParser
from micro_player.metadata.wav import WavMetadataParser


def parser_for(fmt):
    """Парсер метаданных для формата декодера или None."""
    if fmt in ("mp3", "aac"):
        return Id3Parser()
    if fmt in ("ogg", "opus"):
        return OggMetadataParser()
    if fmt == "flac":
        return FlacMetadataParser()
    if fmt == "wav":
        return WavMetadataParser()
    return None


__all__ = [
    "FlacMetadataParser", "Id3Parser", "MetadataTracker",
    "OggMetadataParser", "WavMetadataParser", "parser_for",
]
