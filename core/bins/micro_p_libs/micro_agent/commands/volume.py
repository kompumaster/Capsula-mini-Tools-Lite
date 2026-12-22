"""Команды громкости: выше и ниже."""

from micro_agent.commands.base import Command


def _volume(text, directions, actions):
    words = text.split()
    if text in ("плюс", "минус"):
        return text in actions
    if len(words) == 1:
        return text in directions
    if len(words) == 2:
        verb, obj = words
        return ((verb in actions and obj in ("громкость", "звук"))
                or (verb in ("сделай", "звук", "громкость") and obj in directions))
    return (len(words) == 3 and words[0] == "сделай"
            and words[1] in ("звук", "громкость") and words[2] in directions)


class VolumeUp(Command):
    name = "volume.up"
    order = 20
    ack_text = "громкость повышена"

    def matches(self, text):
        return _volume(text, ("громче", "погромче"),
                       ("плюс", "прибавь", "увеличь", "добавь", "повысь"))

    def run(self, context):
        return context.volume_up()


class VolumeDown(Command):
    name = "volume.down"
    order = 21
    ack_text = "громкость понижена"

    def matches(self, text):
        return _volume(text, ("тише", "потише"),
                       ("минус", "убавь", "уменьши", "сбавь", "понизь"))

    def run(self, context):
        return context.volume_down()
