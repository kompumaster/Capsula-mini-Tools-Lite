#!/usr/bin/env python3
"""Пример: проиграть MP3-файл через `pacat`.

Запуск на колонке:

    micropython -X heapsize=32M examples/play_file.py /home/music/test.mp3
"""

import sys
import time

from micro_player import Player, PlayerConfig
from micro_player.decode.mp3 import Mp3Decoder
from micro_player.sink.speaker import SpeakerSink
from micro_player.source.file import FileSource


def now_ms():
    ticks = getattr(time, "ticks_ms", None)
    if ticks is not None:
        return int(ticks())
    return int(time.monotonic() * 1000)


def main(path):
    player = Player(
        PlayerConfig(),
        sink=SpeakerSink(sink="master", latency_msec=300))
    player.open("file://" + path, FileSource(path), Mp3Decoder())
    sleep_ms = getattr(time, "sleep_ms", None)
    while player.active():
        player.pump(now_ms())
        if sleep_ms is not None:
            sleep_ms(10)
        else:
            time.sleep(0.01)
    print(player.status())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: play_file.py FILE.mp3")
    else:
        main(sys.argv[1])
