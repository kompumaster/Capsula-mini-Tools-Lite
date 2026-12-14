"""Состояния медиаплеера.

Переходы:

    idle -> opening -> buffering -> ready -> playing <-> paused
                                  playing -> idle   (конец потока)
    любое -> error -> idle (после stop)

`ready` - поток открыт и буфер наполнен, но вывод ещё удерживается
до `release()` (например, перед TTS-анонсом станции).

`reconnecting` зарезервировано для сетевого источника: он сообщает
плееру о переподключении, пока буфер ещё играет.
"""

IDLE = "idle"
OPENING = "opening"
BUFFERING = "buffering"
READY = "ready"
PLAYING = "playing"
PAUSED = "paused"
RECONNECTING = "reconnecting"
STOPPING = "stopping"
ERROR = "error"

ACTIVE = (OPENING, BUFFERING, READY, PLAYING, PAUSED, RECONNECTING)


def active(value):
    """Идёт ли сеанс: открытие, буфер, готовность, игра, пауза,
    реконнект."""
    return value in ACTIVE
