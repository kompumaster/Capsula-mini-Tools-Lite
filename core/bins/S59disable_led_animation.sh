#! /bin/sh

if [ "$1" = "start" ]; then
   for led in /sys/class/leds/*; do
       echo none > $led/trigger
       echo 0 > $led/brightness
   done
fi

