"""Исключения модуля встречных документов при перемещении денег."""


class MoneyTransferBaseException(Exception):
    """Базовое исключение модуля."""

    def __init__(self, message: str, details: dict | None = None) -> None:
        self.message = message
        self.details = details or {}
        super().__init__(self.message)


class MoneyTransferNotAllowedError(MoneyTransferBaseException):
    """Документ нельзя обработать (не перемещение, неподдерживаемый тип).

    Сообщение показывается пользователю как есть.
    """


class MoneyTransferAPIError(MoneyTransferBaseException):
    """Ошибка при работе с API МойСклад."""
