#!/bin/sh

case $1 in
  start)
    aplay -Dstereo_playback -c 2 -r 48000 -f S16 -t raw --samples 4800 /dev/zero
    ;;
  *)
    exit 0
    ;;
esac
