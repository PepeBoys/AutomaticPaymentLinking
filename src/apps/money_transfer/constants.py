"""Константы модуля встречных документов при перемещении денег."""

# Тип исходного документа → тип встречного.
COUNTER_DOCUMENT_TYPES = {
    "paymentout": "paymentin",
    "paymentin": "paymentout",
    "cashout": "cashin",
    "cashin": "cashout",
}

# Документы со счетами организации/контрагента (у кассовых ордеров счетов нет).
ACCOUNT_DOCUMENT_TYPES = ("paymentin", "paymentout")

# Расходные документы, для которых МС требует статью расходов.
OUTGOING_DOCUMENT_TYPES = ("paymentout", "cashout")

# Системная статья расходов МС для внутренних перемещений.
TRANSFER_EXPENSE_ITEM_NAME = "Перемещение"

DOCUMENT_LABELS = {
    "paymentin": "входящий платёж",
    "paymentout": "исходящий платёж",
    "cashin": "приходный ордер",
    "cashout": "расходный ордер",
}
