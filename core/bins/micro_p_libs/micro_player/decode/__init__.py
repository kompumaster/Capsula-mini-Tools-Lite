"""Декодеры micro_player."""

from micro_player.decode.aac import AacDecoder
from micro_player.decode.base import Decoder
from micro_player.decode.fake import FakeDecoder
from micro_player.decode.flac import FlacDecoder
from micro_player.decode.mp3 import Mp3Decoder
from micro_player.decode.ogg import OggDecoder
from micro_player.decode.opus import OpusDecoder
from micro_player.decode.wav import WavDecoder

__all__ = ["AacDecoder", "Decoder", "FakeDecoder", "FlacDecoder",
           "Mp3Decoder", "OggDecoder", "OpusDecoder", "WavDecoder"]
