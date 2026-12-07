"""Функции решения, которые можно выносить в тарифы.

Базовая автопривязка платежей доступна всегда и сюда не входит.
"""

FEATURE_EXPENSE_ITEMS = "expense_items"
FEATURE_INCOME_ITEMS = "income_items"
FEATURE_DOCUMENT_ITEMS = "document_items"
FEATURE_DOCUMENT_STATUS = "document_status"
FEATURE_MONEY_TRANSFER = "money_transfer"

PRO_FEATURES = frozenset({
    FEATURE_EXPENSE_ITEMS,
    FEATURE_INCOME_ITEMS,
    FEATURE_DOCUMENT_ITEMS,
    FEATURE_DOCUMENT_STATUS,
    FEATURE_MONEY_TRANSFER,
})

FEATURE_LABELS = {
    FEATURE_EXPENSE_ITEMS: "Статья расходов из контрагента",
    FEATURE_INCOME_ITEMS: "Статья доходов из контрагента",
    FEATURE_DOCUMENT_ITEMS: "Статьи в документах",
    FEATURE_DOCUMENT_STATUS: "Изменение статуса связанного документа",
    FEATURE_MONEY_TRANSFER: "Перемещение средств",
}

# Повторный запрос подписки у МС, если прошлый не удался (аккаунт без тарифа).
SUBSCRIPTION_SYNC_RETRY_SECONDS = 3600
