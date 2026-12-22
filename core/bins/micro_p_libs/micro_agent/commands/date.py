"""Команда показа даты на дисплее."""

from micro_agent.commands.base import Command


class DateCommand(Command):
    name = "date"
    order = 30
    ack_text = "дата на экране"

    def matches(self, text):
        return text in (
            "дата", "дату", "число", "покажи дату", "покажи дату на экране", "покажи сегодняшнюю дату",
            "покажи сегодняшнее число", "покажи текущую дату",
            "какое сегодня число", "какое число сегодня",
            "какая сегодня дата", "какая дата сегодня",
        )

    def run(self, context):
        return context.show_date()
