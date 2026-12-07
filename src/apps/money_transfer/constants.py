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

# Имя в старом дескрипторе оставлено для уже установленных решений.
LEGACY_COUNTER_BUTTON_NAME = "create-counter-payment"
CREATE_TRANSFER_BUTTON_NAME = "create-transfer-documents"

# Карточки документов, в которых показывается кнопка → тип документа.
CARD_EXTENSION_POINTS = {
    "document.paymentin.edit": "paymentin",
    "document.paymentout.edit": "paymentout",
}

# Список платежей (входящие/исходящие платежи и кассовые ордера).
LIST_EXTENSION_POINT = "document.finance.list"

MS_APP_URL = "https://online.moysklad.ru/app/"
