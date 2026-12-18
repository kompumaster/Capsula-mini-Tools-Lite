#!/bin/sh

[ "$1" = "start" ] || exit 0

. /etc/overlaymount

do_overlay_mount /data/overlay

