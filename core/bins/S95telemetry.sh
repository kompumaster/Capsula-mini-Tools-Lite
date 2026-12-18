#!/bin/sh
#
# Start/stop telemetry
#

kill_telemetry() {
    ATTEMPTS=0
    SIGNAL="-15"

    while true; do
        let "ATTEMPTS=ATTEMPTS+1"
        if [ $ATTEMPTS -gt 5 ]; then
            SIGNAL="-9"
        fi

        killall $SIGNAL telemetryd > /dev/null 2>&1 || break
        sleep 1
        pgrep -x telemetryd > /dev/null || break
    done
}

case "$1" in
  start)
    pgrep -x telemetryd > /dev/null
    if [ $? = 0 ]; then
        echo "Already running"
        exit 0
    fi

    echo "Starting telemetry..."
    telemetryd > /dev/null 2>&1
    ;;
  stop)
    echo "Stopping telemetry..."
    kill_telemetry
    ;;
  restart)
    "$0" stop
    "$0" start
    ;;
  *)
    echo "Usage: $0 {start|stop|restart}"
    exit 1
esac
