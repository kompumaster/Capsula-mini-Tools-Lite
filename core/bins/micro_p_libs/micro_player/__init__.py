"""micro_player: воспроизведение аудио по URL для MicroPython.

Публичный API: координатор `Player`, настройки `PlayerConfig`, ошибка
слоя. Источники, декодеры и приёмники подключаются фабриками.
"""

from micro_player.config import PlayerConfig
from micro_player.errors import PlayerError
from micro_player.player import Player

__version__ = "0.17.1"

__all__ = [
    "PlayerError", "PlayerConfig", "Player", "__version__",
]
