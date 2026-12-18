#!/bin/sh
#
# Set hostname
#

case "$1" in
  start)
    test -f /etc/fwlabel && mv /etc/fwlabel /data/
    ;;
esac

