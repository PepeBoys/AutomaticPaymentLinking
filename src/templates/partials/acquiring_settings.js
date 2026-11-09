// Настройки эквайринга. Значения МойСклад вставляются через textContent.
{
    const card = document.querySelector('#acquiring-settings');
    const form = card.querySelector('[data-acquiring-form]');
    const fields = card.querySelector('[data-acquiring-fields]');
    const rulesBox = card.querySelector('[data-acquiring-rules]');
    const status = card.querySelector('[data-acquiring-status]');
    const result = card.querySelector('[data-acquiring-result]');
    const addButton = card.querySelector('[data-acquiring-add]');
    const reloadButton = card.querySelector('[data-acquiring-reload]');
    let options;

    function showStatus(text, error = false) {
        status.textContent = text;
        status.style.color = error ? '#b91c1c' : '#6b7280';
    }

    async function request(path, body, method = 'POST') {
        const response = await fetch(buildApiUrl('/api/acquiring/' + path), {
            method: body === undefined ? 'GET' : method,
            headers: buildHeaders({ 'Content-Type': 'application/json' }),
            ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        });
        const data = await response.json();
        if (!response.ok) {
            const detail = data.detail;
            const message = Array.isArray(detail)
                ? detail.map(item => item.msg).join('; ')
                : detail;
            throw new Error(message || 'Не удалось выполнить запрос');
        }
        return data;
    }

    function refreshRules() {
        const count = rulesBox.children.length;
        card.querySelector('[data-acquiring-empty]').hidden = count > 0;
        addButton.disabled = count >= 50;
    }

    function fillOptions(select, items, value, placeholder) {
        select.add(new Option(placeholder, ''));
        items.forEach(item => select.add(new Option(item.name, item.id)));
        if (value && !items.some(item => item.id === value)) {
            select.add(new Option('Недоступно в МойСклад — выберите другое значение', value));
        }
        select.value = value || '';
    }

    function addRule(rule = {}) {
        const fragment = card.querySelector('[data-acquiring-rule-template]').content.cloneNode(true);
        const row = fragment.firstElementChild;
        row.querySelector('[data-rule-name]').value = rule.name || '';
        row.querySelector('[data-rule-enabled]').checked = Boolean(rule.enabled);
        row.querySelector('[data-rule-percent]').value = rule.commission_percent || '2';
        row.querySelector('[data-rule-phrases]').value = (rule.phrases || []).join('\n');
        fillOptions(row.querySelector('[data-rule-expense]'), options.expense_items,
            rule.expense_item_id, 'Выберите статью расходов');
        fillOptions(row.querySelector('[data-rule-service]'), options.services,
            rule.service_id, 'Выберите услугу');
        fillOptions(row.querySelector('[data-rule-store]'), options.stores, rule.store_id,
            options.stores.length === 1 ? 'Единственный доступный склад' : 'Выберите склад');
        if (options.stores.length !== 1) row.querySelector('[data-rule-store]').required = true;
        row.querySelector('[data-rule-remove]').addEventListener('click', () => {
            row.remove();
            refreshRules();
            showStatus('Есть несохранённые изменения');
            result.textContent = '';
        });
        rulesBox.append(fragment);
        refreshRules();
    }

    function readRules() {
        if (!form.reportValidity()) return null;
        return {
            rules: [...rulesBox.children].map(row => ({
                name: row.querySelector('[data-rule-name]').value.trim(),
                enabled: row.querySelector('[data-rule-enabled]').checked,
                phrases: row.querySelector('[data-rule-phrases]').value.split(/\r?\n/)
                    .map(text => text.trim()).filter(Boolean),
                commission_percent: row.querySelector('[data-rule-percent]').value,
                expense_item_id: row.querySelector('[data-rule-expense]').value,
                service_id: row.querySelector('[data-rule-service]').value,
                store_id: row.querySelector('[data-rule-store]').value || null,
            })),
        };
    }

    async function load() {
        fields.disabled = true;
        reloadButton.hidden = true;
        showStatus('Загрузка…');
        try {
            const [settings, dictionaries] = await Promise.all([
                request('settings'), request('options'),
            ]);
            options = dictionaries;
            rulesBox.replaceChildren();
            settings.rules.forEach(addRule);
            refreshRules();
            fields.disabled = false;
            showStatus('Настройки загружены');
        } catch (error) {
            showStatus(error.message, true);
            reloadButton.hidden = false;
        }
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        const settings = readRules();
        if (!settings) return;
        fields.disabled = true;
        showStatus('Сохранение…');
        try {
            const saved = await request('settings', settings, 'PUT');
            rulesBox.replaceChildren();
            saved.rules.forEach(addRule);
            refreshRules();
            showStatus('Сохранено');
        } catch (error) {
            showStatus(error.message, true);
        } finally {
            fields.disabled = false;
        }
    });
    form.addEventListener('input', event => {
        result.textContent = '';
        if (!event.target.closest('.acquiring-rule')) return;
        showStatus('Есть несохранённые изменения');
    });
    addButton.addEventListener('click', () => {
        addRule();
        showStatus('Заполните новое правило и сохраните настройки');
    });
    reloadButton.addEventListener('click', load);
    card.querySelector('[data-acquiring-preview]').addEventListener('click', async () => {
        const settings = readRules();
        if (!settings) return;
        const entered = card.querySelector('[data-acquiring-amount]').value.trim().replace(',', '.');
        if (!/^\d+(\.\d{1,2})?$/.test(entered)) {
            result.textContent = 'Введите сумму в рублях, например 98000,00';
            return;
        }
        const [rubles, kopecks = ''] = entered.split('.');
        const amount = Number(rubles) * 100 + Number(kopecks.padEnd(2, '0'));
        if (!Number.isSafeInteger(amount) || amount <= 0) {
            result.textContent = 'Введите положительную сумму';
            return;
        }
        fields.disabled = true;
        result.textContent = 'Проверка…';
        try {
            const data = await request('preview', {
                settings, net_kopecks: amount,
                purpose: card.querySelector('[data-acquiring-purpose]').value,
            });
            const messages = {
                no_match: 'Ни одно включённое правило не совпало',
                ambiguous: 'Совпало несколько правил. Уточните фразы, чтобы выбрать одно',
                zero_commission: 'Комиссия после округления равна нулю',
            };
            result.textContent = data.status === 'matched'
                ? 'Правило «' + data.rule.name + '». Комиссия ' +
                    (data.commission_kopecks / 100).toLocaleString('ru-RU', {
                        style: 'currency', currency: 'RUB',
                    })
                : messages[data.status];
        } catch (error) {
            result.textContent = error.message;
        } finally {
            fields.disabled = false;
        }
    });
    load();
}
