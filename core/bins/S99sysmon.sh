#!/bin/sh
#
# Start/stop sysmon
#


case "$1" in
  start)
    echo "Starting sysmon..."
    start-stop-daemon -S -x sysmon -b -- -logtosyslog
    ;;
  stop)
    echo "Stopping sysmon..."
    start-stop-daemon -K -x sysmon -o
    ;;
  restart)
    "$0" stop
    sleep 1
    "$0" start
    ;;
  *)
    echo "Usage: $0 {start|stop|restart}"
    exit 1
esac
