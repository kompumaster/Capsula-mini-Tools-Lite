#!/bin/sh

case $1 in
    start)
        /usr/libexec/ioctl /dev/wifi_power 0x6d03
        insmod /lib/modules/4.9.113/kernel/aml/aml_sdio.ko
        insmod /lib/modules/4.9.113/kernel/aml/vlsicomm.ko country_code=WW conf_path=/etc/wifi/w1 vif1opmode=2 plt_ver=gva
        ;;
    stop)
        # nothing to do
        ;;
esac

exit ?$

