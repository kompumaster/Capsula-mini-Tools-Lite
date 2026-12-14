#!/bin/sh
#
# micro_player - плеер отдельным процессом.
# Установка: /etc/init.d/S97micro_player.sh и /rom/etc/init.d/S97micro_player.sh
# (rcS видит нижний каталог до overlay), права 755.
#
# Режим supervisor: фоновый watcher перезапускает пару
# «сервис + log.py» при неожиданном завершении с backoff 1..60 с.
#
SELF=/etc/init.d/S97micro_player.sh
PROG=/home/microp/micro_player/service.py
LOGWRITER=/home/microp/micro_player/log.py
PYTHON=/usr/bin/micropython
HEAPSIZE=32M
PIDFILE=/tmp/micro_player.pid
LOGPIDFILE=/tmp/micro_player_log.pid
SUPERVISOR_PIDFILE=/tmp/micro_player_supervisor.pid
LOGDIR=/home/microp/logs
SUPLOG="$LOGDIR/micro_player_supervisor.log"
BLOCK_PROG=

export MICROPYPATH=/home/microp:/usr/lib/micropython:.frozen
export PYTHONUNBUFFERED=1

mkdir -p "$LOGDIR"

read_pid() {
    [ -f "$1" ] || return 1
    PID=$(cat "$1" 2>/dev/null)
    [ -n "$PID" ] || return 1
    kill -0 "$PID" 2>/dev/null
}

running() {
    read_pid "$PIDFILE"
}

writer_running() {
    read_pid "$LOGPIDFILE"
}

supervisor_running() {
    read_pid "$SUPERVISOR_PIDFILE"
}

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >>"$SUPLOG" 2>/dev/null
}

kill_pid() {
    PID=$1
    [ -n "$PID" ] || return 0
    kill -0 "$PID" 2>/dev/null || return 0
    kill "$PID" 2>/dev/null
    i=0
    while [ "$i" -lt 10 ] && kill -0 "$PID" 2>/dev/null; do
        sleep 0.5
        i=$((i + 1))
    done
    if kill -0 "$PID" 2>/dev/null; then
        kill -9 "$PID" 2>/dev/null
    fi
    return 0
}

stop_child() {
    CHILD=$(cat "$PIDFILE" 2>/dev/null)
    kill_pid "$CHILD"
    for P in $(pgrep -f "$PROG" 2>/dev/null); do
        kill_pid "$P"
    done
    rm -f "$PIDFILE"
}

stop_writer() {
    WRITER=$(cat "$LOGPIDFILE" 2>/dev/null)
    kill_pid "$WRITER"
    rm -f "$LOGPIDFILE"
}

start_children() {
    rm -f "$PIDFILE" "$LOGPIDFILE"
    "$PYTHON" -X "heapsize=$HEAPSIZE" "$PROG" 2>&1 | \
        "$PYTHON" "$LOGWRITER" "$LOGDIR" \
        >/dev/null 2>&1 &
    WRITER_PID=$!
    echo "$WRITER_PID" >"$LOGPIDFILE"
    i=0
    CHILD_PID=
    while [ "$i" -lt 20 ]; do
        CHILD_PID=$(pgrep -f "$PROG" 2>/dev/null | head -n 1)
        [ -n "$CHILD_PID" ] && break
        sleep 0.5
        i=$((i + 1))
    done
    if [ -z "$CHILD_PID" ]; then
        stop_writer
        return 1
    fi
    echo "$CHILD_PID" >"$PIDFILE"
    return 0
}

on_term() {
    [ -n "$CHILD_PID" ] && kill "$CHILD_PID" 2>/dev/null
    [ -n "$WRITER_PID" ] && kill "$WRITER_PID" 2>/dev/null
    exit 0
}

supervise() {
    trap 'on_term' TERM INT
    delay=1
    while true; do
        if [ -n "$BLOCK_PROG" ] && \
                pgrep -x "$BLOCK_PROG" >/dev/null 2>&1; then
            log "ожидание: $BLOCK_PROG запущен"
            sleep 10
            continue
        fi
        stop_child
        stop_writer
        started=$(date +%s)
        if ! start_children; then
            log "сервис не запустился"
            sleep "$delay"
            delay=$((delay * 2))
            [ "$delay" -gt 60 ] && delay=60
            continue
        fi
        log "запущен: сервис PID $CHILD_PID, лог PID $WRITER_PID"
        while true; do
            sleep 1
            if ! running || ! writer_running; then
                break
            fi
        done
        stop_child
        stop_writer
        now=$(date +%s)
        runtime=$((now - started))
        if [ "$runtime" -ge 60 ]; then
            delay=1
        fi
        log "сервис завершился за ${runtime} с, перезапуск через ${delay} с"
        sleep "$delay"
        delay=$((delay * 2))
        if [ "$delay" -gt 60 ]; then
            delay=60
        fi
    done
}

start() {
    if supervisor_running; then
        echo "micro_player уже под управлением supervisor (PID $(cat "$SUPERVISOR_PIDFILE"))"
        return 0
    fi
    if running; then
        echo "micro_player уже запущен без supervisor (PID $(cat "$PIDFILE")), нужен restart" >&2
        return 1
    fi
    if [ -n "$BLOCK_PROG" ] && \
            pgrep -x "$BLOCK_PROG" >/dev/null 2>&1; then
        echo "$BLOCK_PROG запущен - micro_player не стартует" >&2
        return 1
    fi
    rm -f "$PIDFILE" "$LOGPIDFILE" "$SUPERVISOR_PIDFILE"
    echo "Запуск micro_player (supervisor), логи: $LOGDIR"
    /bin/sh "$SELF" _supervise >/dev/null 2>&1 &
    SUP=$!
    echo "$SUP" >"$SUPERVISOR_PIDFILE"
    i=0
    while [ "$i" -lt 20 ]; do
        if running; then
            return 0
        fi
        kill -0 "$SUP" 2>/dev/null || break
        sleep 0.5
        i=$((i + 1))
    done
    echo "micro_player не запустился, смотрите $LOGDIR" >&2
    stop
    return 1
}

stop() {
    SUP=$(cat "$SUPERVISOR_PIDFILE" 2>/dev/null)
    CHILD=$(cat "$PIDFILE" 2>/dev/null)
    WRITER=$(cat "$LOGPIDFILE" 2>/dev/null)
    if [ -n "$SUP" ] && kill -0 "$SUP" 2>/dev/null; then
        echo "Остановка supervisor micro_player (PID $SUP)"
        kill "$SUP" 2>/dev/null
        i=0
        while [ "$i" -lt 10 ] && kill -0 "$SUP" 2>/dev/null; do
            sleep 0.5
            i=$((i + 1))
        done
        if kill -0 "$SUP" 2>/dev/null; then
            kill -9 "$SUP" 2>/dev/null
        fi
    fi
    if [ -n "$CHILD" ] && kill -0 "$CHILD" 2>/dev/null; then
        echo "Остановка micro_player (PID $CHILD)"
    fi
    kill_pid "$CHILD"
    for P in $(pgrep -f "$PROG" 2>/dev/null); do
        kill_pid "$P"
    done
    kill_pid "$WRITER"
    rm -f "$SUPERVISOR_PIDFILE" "$PIDFILE" "$LOGPIDFILE"
    return 0
}

status() {
    RC=1
    if supervisor_running; then
        echo "supervisor micro_player работает (PID $(cat "$SUPERVISOR_PIDFILE"))"
    else
        echo "supervisor micro_player остановлен"
    fi
    if running; then
        echo "micro_player работает (PID $(cat "$PIDFILE"))"
        RC=0
    else
        echo "micro_player остановлен"
    fi
    if writer_running; then
        echo "лог-ротатор работает (PID $(cat "$LOGPIDFILE"))"
    else
        echo "лог-ротатор не работает"
    fi
    return $RC
}

case "$1" in
    start) start ;;
    stop) stop ;;
    restart) stop; sleep 1; start ;;
    status) status ;;
    _supervise) supervise ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac
