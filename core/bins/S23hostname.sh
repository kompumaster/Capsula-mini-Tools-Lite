#!/bin/sh
#
# Set hostname
#

case "$1" in
  start)
    eval `devinfo --serial`
    ( echo "$HOSTNAME" | grep -q "$SERIAL" ) && exit 0
    echo "$HOSTNAME-$SERIAL" > /etc/hostname
    hostname -F /etc/hostname
    ;;
esac

