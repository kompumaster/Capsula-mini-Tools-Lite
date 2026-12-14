"""Машина состояний сценария micro_agent.

На входе - события, на выходе - команды модулям. Железо и таймеры
здесь не трогаются, поэтому переходы проверяются без платы.
"""

from micro_agent.core import events as ev
from micro_radio.text import announce_name

STATE_BASE = "base"
STATE_WAKE = "wake"
STATE_ASR = "asr"
STATE_THINK = "think"
STATE_SPEAK = "speak"
STATE_BT_MODE = "bt_mode"
STATE_MEDIA = "media"
STATE_NETLOST = "netlost"
STATE_APMODE = "apmode"
STATE_ERROR = "error"

RETURN_MODES = (STATE_BASE, STATE_BT_MODE, STATE_MEDIA)
UI_MEDIA = "music"
UI_SEARCH = "search"

CMD_UI = "ui"
CMD_ACK = "ack"
CMD_ASR_START = "asr_start"
CMD_ASR_STOP = "asr_stop"
CMD_THINK = "think"
CMD_SPEAK = "speak"
CMD_TTS_STOP = "tts_stop"
CMD_BT_AUDIO = "bt_audio"
CMD_AP = "ap"
CMD_ERROR = "error"
CMD_RADIO_SUSPEND = "radio_suspend"
CMD_RADIO_RESUME = "radio_resume"
CMD_RADIO_START = "radio_start"
CMD_RADIO_RELEASE = "radio_release"
CMD_RADIO_STOP = "radio_stop"

RADIO_NOT_FOUND_TEXT = "Станция не найдена"
RADIO_NOT_PLAYING_TEXT = "Сейчас радио не играет"
RADIO_EXCLUDED_TEXT = "Станция исключена"


def radio_excluded_text(name):
    spoken = announce_name(name or "")
    if spoken:
        return "Станция {} исключена".format(spoken)
    return RADIO_EXCLUDED_TEXT


def command(name, **data):
    return {"name": name, "data": data}


def _kind(event):
    if hasattr(event, "kind"):
        return event.kind
    if isinstance(event, dict):
        return event.get("kind")
    return None


def _get(event, name, default=None):
    if hasattr(event, "get"):
        return event.get(name, default)
    return default


def _station_info(value):
    """Нормализовать станцию события к словарю с `name`."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        return {"name": value.strip()}
    return None


class StateMachine:
    """Режимы колонки и переходы между ними."""

    def __init__(self, initial=STATE_BASE, dialog=False):
        if initial not in (STATE_BASE, STATE_BT_MODE):
            raise ValueError("неверное начальное состояние")
        self.state = initial
        self.return_mode = initial
        self.network_resume = initial
        self.dialog = bool(dialog)
        self.dialog_next = False
        self.pending_station = None
        self.preparing_station = None
        self.preparing_excluded = None

    # --- вспомогательное -------------------------------------------

    def set_dialog(self, enabled):
        """Включить/выключить режим диалога."""
        self.dialog = bool(enabled)
        if not self.dialog:
            self.dialog_next = False
        return self.dialog

    def _reset_dialog(self):
        self.dialog = False
        self.dialog_next = False

    def _clear_pending(self):
        had = (self.pending_station is not None
               or self.preparing_station is not None
               or self.preparing_excluded is not None)
        self.pending_station = None
        self.preparing_station = None
        self.preparing_excluded = None
        return had

    def _ui(self, mode):
        return command(CMD_UI, mode=UI_MEDIA if mode == STATE_MEDIA
                       else mode)

    def _bt_suspend(self, commands):
        if self.return_mode == STATE_BT_MODE:
            commands.append(command(CMD_BT_AUDIO, state="suspend"))

    def _return(self, commands, resume_bt=True, resume_radio=True):
        mode = self.return_mode
        self.state = mode
        self._reset_dialog()
        commands.append(self._ui(mode))
        if resume_bt and mode == STATE_BT_MODE:
            commands.append(command(CMD_BT_AUDIO, state="resume"))
        if mode == STATE_MEDIA and resume_radio:
            commands.append(command(CMD_RADIO_RESUME))
        return commands

    # --- события ---------------------------------------------------

    def handle(self, event):
        kind = _kind(event)
        if kind is None:
            return []

        if kind == ev.RADIO_PREPARING:
            return self._radio_preparing(event)
        if kind == ev.RADIO_READY:
            return self._radio_ready(event)
        if kind == ev.RADIO_ANNOUNCE:
            return self._radio_ready(event)
        if kind == ev.RADIO_NOT_FOUND:
            return self._radio_not_found(event)
        if kind == ev.RADIO_INFO:
            return self._radio_info(event)
        if kind == ev.RADIO_STARTED:
            return self._radio_started()
        if kind == ev.RADIO_STOPPED:
            return self._radio_stopped()
        if kind == ev.RADIO_FAILED:
            return self._radio_failed(event)

        if kind == ev.KEYWORD_DETECTED:
            return self._keyword(event)
        if kind == ev.ASR_STARTED:
            if self.state == STATE_ASR:
                # Диалог: захват уже идёт; после него - индикация asr.
                return [self._ui(STATE_ASR)]
            if self.state != STATE_WAKE:
                return []
            self.state = STATE_ASR
            return [self._ui(STATE_ASR)]
        if kind == ev.UTTERANCE:
            if self.state != STATE_ASR:
                return []
            self.dialog_next = False
            text = _get(event, "text", "")
            if not text:
                return self.handle(ev.Event(ev.UTTERANCE_EMPTY))
            self.state = STATE_THINK
            return [command(CMD_ASR_STOP),
                    command(CMD_THINK, text=text)]
        if kind == ev.UTTERANCE_EMPTY:
            if self.state != STATE_ASR:
                return []
            had_pending = self._clear_pending()
            commands = [command(CMD_ASR_STOP)]
            if had_pending:
                commands.append(command(CMD_RADIO_STOP))
            return self._return(commands, resume_radio=not had_pending)
        if kind == ev.COMMAND_EXECUTED:
            if self.state != STATE_ASR:
                return []
            self.dialog_next = False
            mode = _get(event, "mode")
            if mode in RETURN_MODES:
                self.return_mode = mode
            ack = _get(event, "ack")
            if ack:
                self.state = STATE_SPEAK
                return [command(CMD_ASR_STOP),
                        self._ui(STATE_SPEAK),
                        command(CMD_SPEAK, text=ack, cache=True)]
            commands = [command(CMD_ASR_STOP)]
            return self._return(commands)
        if kind == ev.ANSWER:
            if self.state != STATE_THINK:
                return []
            text = _get(event, "text", "")
            self.dialog_next = True
            self.state = STATE_SPEAK
            return [self._ui(STATE_SPEAK),
                    command(CMD_SPEAK, text=text)]
        if kind == ev.TTS_FINISHED:
            if self.state != STATE_SPEAK:
                return []
            if self.pending_station is not None:
                self.pending_station = None
                self.return_mode = STATE_MEDIA
                self.state = STATE_MEDIA
                return [command(CMD_RADIO_RELEASE),
                        self._ui(STATE_MEDIA)]
            if self.dialog and self.dialog_next:
                # Ответ LLM: сразу слушаем следующий вопрос, без ww.
                self.dialog_next = False
                self.state = STATE_ASR
                return [self._ui(STATE_WAKE),
                        command(CMD_ACK),
                        command(CMD_ASR_START)]
            return self._return([])
        if kind == ev.BT_MODE:
            if self.state not in (STATE_BASE, STATE_BT_MODE):
                return []
            self._reset_dialog()
            self.return_mode = STATE_BT_MODE
            self.state = STATE_BT_MODE
            return [self._ui(STATE_BT_MODE)]
        if kind == ev.BT_OFF:
            if self.state != STATE_BT_MODE:
                return []
            self._reset_dialog()
            self.return_mode = STATE_BASE
            self.state = STATE_BASE
            return [self._ui(STATE_BASE)]
        if kind == ev.NETWORK_LOST:
            return self._network_lost()
        if kind == ev.NETWORK_OK:
            return self._network_ok()
        if kind == ev.AP_MODE:
            if self.state != STATE_NETLOST:
                return []
            self.state = STATE_APMODE
            return [self._ui(STATE_APMODE),
                    command(CMD_AP, state="start")]
        if kind == ev.AP_STOP:
            return self._network_ok()
        if kind == ev.CANCEL:
            self._reset_dialog()
            had_pending = self._clear_pending()
            if self.state in RETURN_MODES:
                return ([command(CMD_RADIO_STOP)]
                        if had_pending else [])
            commands = [command(CMD_ASR_STOP),
                        command(CMD_TTS_STOP)]
            if had_pending:
                commands.append(command(CMD_RADIO_STOP))
            return self._return(commands, resume_radio=not had_pending)
        if kind == ev.ERROR:
            had_pending = self._clear_pending()
            return self._error(event, had_pending)
        if kind == ev.ERROR_CLEARED:
            if self.state != STATE_ERROR:
                return []
            commands = []
            return self._return(commands)
        return []

    def handle_all(self, events):
        commands = []
        for event in events:
            commands.extend(self.handle(event))
        return commands

    def _keyword(self, event):
        if self.state == STATE_BASE:
            self.return_mode = STATE_BASE
        elif self.state == STATE_BT_MODE:
            self.return_mode = STATE_BT_MODE
        elif self.state == STATE_MEDIA:
            self.return_mode = STATE_MEDIA
        elif self.state == STATE_SPEAK:
            pass
        else:
            return []
        commands = []
        had_pending = False
        if self.state == STATE_SPEAK:
            commands.append(command(CMD_TTS_STOP))
            had_pending = self._clear_pending()
            if had_pending:
                commands.append(command(CMD_RADIO_STOP))
        elif self.state == STATE_MEDIA:
            had_pending = self._clear_pending()
            if had_pending:
                commands.append(command(CMD_RADIO_STOP))
            else:
                commands.append(command(CMD_RADIO_SUSPEND))
        self._bt_suspend(commands)
        self.state = STATE_WAKE
        commands.append(self._ui(STATE_WAKE))
        commands.append(command(CMD_ACK))
        commands.append(command(CMD_ASR_START))
        return commands

    def _network_lost(self):
        if self.state in (STATE_NETLOST, STATE_APMODE):
            return []
        self._reset_dialog()
        had_pending = self._clear_pending()
        if self.state in RETURN_MODES:
            self.network_resume = self.state
        else:
            self.network_resume = STATE_BASE
        self.state = STATE_NETLOST
        commands = [self._ui(STATE_NETLOST),
                    command(CMD_ASR_STOP),
                    command(CMD_TTS_STOP)]
        if had_pending:
            commands.append(command(CMD_RADIO_STOP))
        return commands

    def _network_ok(self):
        if self.state not in (STATE_NETLOST, STATE_APMODE):
            return []
        self._reset_dialog()
        target = self.network_resume
        if target not in RETURN_MODES:
            target = STATE_BASE
        commands = []
        if self.state == STATE_APMODE:
            commands.append(command(CMD_AP, state="stop"))
        self.return_mode = target
        self.state = target
        commands.append(self._ui(target))
        if target == STATE_BT_MODE:
            commands.append(command(CMD_BT_AUDIO, state="resume"))
        if target == STATE_MEDIA:
            commands.append(command(CMD_RADIO_RESUME))
        return commands

    def _error(self, event, had_pending=False):
        self._reset_dialog()
        if not had_pending:
            self._clear_pending()
        data = {"message": _get(event, "message", "")}
        recover = _get(event, "recover_ms")
        if recover is not None:
            data["recover_ms"] = recover
        commands = [
            self._ui(STATE_ERROR),
            command(CMD_ASR_STOP),
            command(CMD_TTS_STOP),
        ]
        if had_pending:
            commands.append(command(CMD_RADIO_STOP))
        commands.append(command(CMD_ERROR, **data))
        self._bt_suspend(commands)
        self.state = STATE_ERROR
        return commands

    def _radio_preparing(self, event):
        station = _station_info(_get(event, "station"))
        if not station or self.state not in (
                STATE_BASE, STATE_MEDIA, STATE_SPEAK, STATE_ASR):
            return []
        was_asr = self.state == STATE_ASR
        was_speak = self.state == STATE_SPEAK
        self._reset_dialog()
        self._clear_pending()
        self.preparing_station = station
        excluded = _get(event, "excluded_station")
        self.preparing_excluded = (
            excluded if isinstance(excluded, str) and excluded else None)
        self.return_mode = STATE_MEDIA
        self.state = STATE_MEDIA
        commands = []
        if was_asr:
            commands.append(command(CMD_ASR_STOP))
        if was_speak:
            commands.append(command(CMD_TTS_STOP))
        commands.append(command(CMD_UI, mode=UI_SEARCH))
        return commands

    def _radio_ready(self, event):
        station = _station_info(_get(event, "station"))
        if not station:
            return []
        if self.state not in (
                STATE_BASE, STATE_MEDIA, STATE_SPEAK, STATE_ASR):
            self._clear_pending()
            return [command(CMD_RADIO_STOP)]
        was_asr = self.state == STATE_ASR
        was_speak = self.state == STATE_SPEAK
        self._reset_dialog()
        excluded_name = self.preparing_excluded
        self._clear_pending()
        self.return_mode = STATE_MEDIA
        name = station.get("name") or ""
        spoken = announce_name(name) if name else ""
        if excluded_name:
            prefix = radio_excluded_text(excluded_name)
            text = ((prefix + ", включаю " + spoken)
                    if spoken else prefix)
        else:
            text = spoken
        commands = []
        if was_asr:
            commands.append(command(CMD_ASR_STOP))
        if was_speak:
            commands.append(command(CMD_TTS_STOP))
        if not text:
            self.state = STATE_MEDIA
            commands.append(command(CMD_RADIO_RELEASE))
            commands.append(self._ui(STATE_MEDIA))
            return commands
        self.pending_station = station
        self.state = STATE_SPEAK
        commands.append(self._ui(STATE_SPEAK))
        commands.append(command(CMD_SPEAK, text=text, cache=True))
        return commands

    def _radio_speak(self, event, default_text):
        if self.state not in (
                STATE_BASE, STATE_MEDIA, STATE_SPEAK, STATE_ASR):
            return []
        was_asr = self.state == STATE_ASR
        self._reset_dialog()
        self._clear_pending()
        self.state = STATE_SPEAK
        text = _get(event, "text", "")
        if not isinstance(text, str) or not text.strip():
            text = default_text
        cache = _get(event, "cache", True)
        if not isinstance(cache, bool):
            cache = True
        commands = []
        if was_asr:
            commands.append(command(CMD_ASR_STOP))
        commands.append(self._ui(STATE_SPEAK))
        commands.append(command(CMD_SPEAK, text=text, cache=cache))
        return commands

    def _radio_not_found(self, event):
        return self._radio_speak(event, RADIO_NOT_FOUND_TEXT)

    def _radio_info(self, event):
        return self._radio_speak(event, RADIO_NOT_PLAYING_TEXT)

    def _radio_started(self):
        self._clear_pending()
        self.return_mode = STATE_MEDIA
        self.state = STATE_MEDIA
        return [self._ui(STATE_MEDIA)]

    def _radio_stopped(self):
        was_asr = self.state == STATE_ASR
        was_speak = self.state == STATE_SPEAK
        had_pending = self._clear_pending()
        self.return_mode = STATE_BASE
        self.state = STATE_BASE
        commands = []
        if was_asr:
            commands.append(command(CMD_ASR_STOP))
        if was_speak:
            commands.append(command(CMD_TTS_STOP))
        if had_pending:
            commands.append(command(CMD_RADIO_STOP))
        commands.append(self._ui(STATE_BASE))
        return commands

    def _radio_failed(self, event=None):
        if _get(event, "service_lost"):
            return []
        was_speak = self.state == STATE_SPEAK
        had_pending = self._clear_pending()
        self.return_mode = STATE_BASE
        self.state = STATE_BASE
        commands = []
        if was_speak:
            commands.append(command(CMD_TTS_STOP))
        if had_pending:
            commands.append(command(CMD_RADIO_STOP))
        commands.append(self._ui(STATE_BASE))
        return commands

    def status(self):
        return {
            "state": self.state,
            "return_mode": self.return_mode,
            "network_resume": self.network_resume,
            "dialog": self.dialog,
            "dialog_next": self.dialog_next,
            "pending_station": (
                self.pending_station.get("name")
                if self.pending_station else None),
            "preparing_station": (
                self.preparing_station.get("name")
                if self.preparing_station else None),
        }
