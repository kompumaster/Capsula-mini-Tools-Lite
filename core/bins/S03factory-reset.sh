#!/bin/sh
#
# facotry reset
#

factory_reset() {
    find /data/ -mindepth 1 -maxdepth 1 \
      ! -name crashes \
      ! -name permanent \
      ! -name telemetry_dump \
      ! -name fwlabel \
      ! -name update_successful \
      ! -name do_factory_reset \
      -exec rm -rf '{}' ';'

    if [ -d /data/telemetry_dump ]; then
        cd /data/telemetry_dump
        rm -f $(ls -1t ./ | tail -n +11)
    fi

    if [ -d /data/crashes ]; then
        cd /data/crashes
        rm -f $(ls -1t ./ | tail -n +11)
    fi

    sync /data
    rm /data/do_factory_reset
    sync /data
}

case "$1" in
  start)
    if [ -f /data/do_factory_reset ]; then
        factory_reset
    fi
    ;;
  stop)
    ;;
  *)
    exit 1
esac

exit $?

