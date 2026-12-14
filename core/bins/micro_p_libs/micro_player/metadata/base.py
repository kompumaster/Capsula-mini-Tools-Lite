"""Обёртка парсера метаданных: изоляция ошибок и накопление полей."""


class MetadataTracker:
    """Безопасно кормит парсер байтами и хранит последние поля."""

    def __init__(self, parser=None):
        self.parser = parser
        self.error = None
        self._metadata = {}
        self._disabled = parser is None

    def feed(self, data):
        if self._disabled or not data:
            return
        try:
            update = self.parser.feed(data)
        except Exception as exc:
            self.error = str(exc) or exc.__class__.__name__
            self._disabled = True
            return
        if isinstance(update, dict):
            for key, value in update.items():
                if value:
                    self._metadata[key] = value
        if getattr(self.parser, "done", False):
            self._disabled = True

    def metadata(self):
        return dict(self._metadata)

    def done(self):
        return self._disabled

    def active(self):
        return not self._disabled
