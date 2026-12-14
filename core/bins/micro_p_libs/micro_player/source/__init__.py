"""Источники micro_player."""

from micro_player.source.base import Source
from micro_player.source.file import FileSource
from micro_player.source.http import HttpSource
from micro_player.source.memory import MemorySource

__all__ = ["Source", "FileSource", "HttpSource", "MemorySource"]
