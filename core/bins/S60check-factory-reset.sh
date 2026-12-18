#!/bin/sh
#
# Check reset button
#

case "$1" in
  start)
    check-factory-reset \
        --input=/dev/input/event0 \
        --keys=114,115 \
        --playback=pulse:alsa_playback

    # factory reset combo pressed
    if [ $? = 1 ]; then
        touch /data/do_factory_reset
        sync /data
        # activate boot animation
        if [ -x /etc/init.d/S02leds ]; then
            /etc/init.d/S02leds stop
        fi
        # shutdown pulseaudio
        if [ -x /etc/init.d/S50pulseaudio ]; then
            /etc/init.d/S50pulseaudio stop
            sleep 1
        fi
        # force reboot
        reboot -f
    fi
    ;;
  *)
    exit 0
esac
