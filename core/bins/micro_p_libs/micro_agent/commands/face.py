"""Команда показа смайла на дисплее."""

from micro_agent.commands.base import Command

# В диалоге «список» и «персональный» содержат «спи» и «сон».
# Сравниваем всю нормализованную просьбу.
FACE_REQUESTS = (
    ("flat", ("спокойной ночи", "спи", "спать", "сон", "покажи сон", "покажи сонный смайлик")),
    ("wink", ("подмигни", "подмигни мне", "можешь подмигнуть")),
    ("smile", ("улыбнись", "покажи улыбку", "покажи веселый смайлик")),
    ("wide", ("удивись", "покажи удивление", "покажи удивленный смайлик")),
    ("narrow", ("покажи грусть", "покажи грустный смайлик")),
    ("eyes", ("покажи глаза", "покажи свои глаза")),
    ("calm", ("покажи спокойный смайлик", "покажи спокойное лицо")),
    ("big", ("открой глаза широко", "покажи большой смайлик")),
    ("round", ("смайл", "смайлик", "покажи лицо", "покажи смайл",
               "покажи смайлик", "покажи круг", "покажи круглый смайлик")),
)


class FaceCommand(Command):
    name = "face"
    order = 40
    ack_text = "смайл на экране"

    def __init__(self):
        self.face = None

    def matches(self, text):
        self.face = None
        phrase = text
        if text.startswith("покажи ") and text.endswith(" на экране"):
            phrase = text[:-len(" на экране")]
        for name, requests in FACE_REQUESTS:
            if phrase in requests:
                self.face = name
                return True
        return False

    def run(self, context):
        return context.show_face(self.face)
