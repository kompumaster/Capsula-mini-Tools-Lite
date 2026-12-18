#!/bin/sh
#
# insmod basic modules for bt
#

case "$1" in
  start)
    insmod /lib/modules/4.9.113/kernel/aml/bt/sdio_bt.ko
    hciattach /dev/ttyS1 aml &
    sleep 2
    hciconfig hci0 up
    ;;
  stop)
    pkill -x hciattach
    rmmod sdio_bt
    ;;
esac

