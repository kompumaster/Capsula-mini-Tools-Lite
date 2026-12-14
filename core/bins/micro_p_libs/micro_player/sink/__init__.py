"""Приёмники micro_player."""

from micro_player.sink.base import Sink
from micro_player.sink.fake import FakeSink
from micro_player.sink.speaker import SpeakerSink

__all__ = ["Sink", "FakeSink", "SpeakerSink"]
