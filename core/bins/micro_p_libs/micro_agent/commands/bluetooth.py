"""Команды включения и выключения Bluetooth."""

from micro_agent.commands.base import Command

BT_WORDS = ("bluetooth", "блютуз", "блютус", "блютз", "bt")
ON_WORDS = ("включи", "вруби", "активируй", "запусти", "подключи", "старт", "вкл", "on")
OFF_WORDS = ("выключи", "отключи", "отруби", "стоп", "выкл", "off")


def _bt(text, actions):
    words = text.split()
    if len(words) != 2:
        return False
    a, b = words
    return ((a in actions and b in BT_WORDS)
            or (b in actions and a in BT_WORDS))


class BluetoothOff(Command):
    name = "bluetooth.off"
    order = 10
    ack_text = "блютус выключен"

    def matches(self, text):
        return _bt(text, OFF_WORDS)

    def run(self, context):
        return context.bt_disable()


class BluetoothOn(Command):
    name = "bluetooth.on"
    order = 11
    ack_text = "блютус включен"

    def matches(self, text):
        return _bt(text, ON_WORDS)

    def run(self, context):
        return context.bt_enable()
