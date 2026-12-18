#!/bin/sh
#
# Start/stop stereoctl
#

case "$1" in
  start)
    pgrep -x stereoctl > /dev/null
    if [ $? = 0 ]; then
        echo "Already running"
        exit 0
    fi

    echo "Starting stereoctl..."
    stereoctl -logtosyslog &
    ;;
  stop)
    echo "Stopping stereoctl..."
    pkill -x stereoctl
    ;;
  restart)
    "$0" stop
    "$0" start
    ;;
  *)
    echo "Usage: $0 {start|stop|restart}"
    exit 1
esac
