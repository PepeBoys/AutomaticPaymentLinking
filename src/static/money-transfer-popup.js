(() => {
    const host = "https://online.moysklad.ru";
    const popupName = "create-transfer-documents";
    const api = "/api/money-transfer/";
    const form = document.getElementById("transfer-form");
    const status = document.getElementById("status");
    const documents = document.getElementById("documents");
    const reload = document.getElementById("reload");
    const submit = document.getElementById("submit");
    const sides = Array.from(form.querySelectorAll("[data-side]"), (fieldset) => ({
        name: fieldset.dataset.side,
        organization: fieldset.querySelector('select[name$="-organization"]'),
        account: fieldset.querySelector('select[name$="-account"]'),
        status: fieldset.querySelector("[data-accounts-status]"),
    }));
    let accessToken;
    let requestToRetry;

    function showStatus(message, error = false) {
        status.textContent = message;
        status.classList.toggle("error", error);
    }

    async function request(path, token, body) {
        const headers = {Authorization: `Bearer ${token}`};
        const options = {headers, credentials: "omit", cache: "no-store"};
        if (body) {
            headers["Content-Type"] = "application/json";
            options.method = "POST";
            options.body = JSON.stringify(body);
        }
        const response = await fetch(api + path, options);
        const data = await response.json().catch(() => null);
        if (!response.ok || data === null) {
            const detail = data?.detail;
            const validationError = Array.isArray(detail) ? detail[0]?.msg : null;
            const error = new Error(
                detail?.message || (typeof detail === "string" && detail)
                || validationError?.replace(/^Value error, /, "")
                || "Запрос не выполнен. Попробуйте ещё раз."
            );
            error.status = response.status;
            error.outgoing = detail?.outgoing;
            throw error;
        }
        return data;
    }

    function resetAccounts(side) {
        side.account.replaceChildren(
            new Option("Выберите счёт или кассу", ""),
            new Option("Касса", "cash"),
            new Option("Расчётный счёт (без реквизитов)", "bank"),
        );
        side.account.disabled = !side.organization.value;
        side.status.textContent = "";
    }

    async function loadAccounts(side) {
        const token = accessToken;
        const organization = side.organization.value;
        const loadId = Symbol();
        side.loadId = loadId;
        resetAccounts(side);
        if (!organization) return;
        side.status.textContent = "Загружаем расчётные счета…";
        try {
            const accounts = await request(`organizations/${organization}/accounts`, token);
            if (token !== accessToken || side.loadId !== loadId) return;
            for (const account of accounts) {
                const label = account.bank ? `${account.bank} · ${account.number}` : account.number;
                side.account.add(new Option(label, account.id));
            }
            side.status.textContent = "";
        } catch {
            if (token !== accessToken || side.loadId !== loadId) return;
            const retry = document.createElement("button");
            retry.type = "button";
            retry.textContent = "Повторить загрузку счетов";
            retry.addEventListener("click", () => loadAccounts(side));
            side.status.replaceChildren(retry);
        }
    }

    function lockInputs(locked) {
        for (const side of sides) {
            side.organization.disabled = locked;
            side.account.disabled = locked || !side.organization.value;
        }
        form.elements.amount.disabled = locked;
    }

    async function openForm(token) {
        requestToRetry = null;
        form.hidden = true;
        reload.hidden = true;
        documents.hidden = true;
        submit.disabled = false;
        submit.textContent = "Создать документы";
        form.reset();
        lockInputs(false);
        showStatus("Загружаем организации…");
        try {
            const organizations = await request("organizations", token);
            if (token !== accessToken) return;
            if (!organizations.length) {
                showStatus("В МойСклад нет действующих организаций.", true);
                return;
            }
            for (const side of sides) {
                side.organization.replaceChildren(new Option("Выберите организацию", ""));
                for (const organization of organizations) {
                    side.organization.add(new Option(organization.name, organization.id));
                }
                resetAccounts(side);
            }
            showStatus("");
            form.hidden = false;
        } catch (error) {
            if (token !== accessToken) return;
            showStatus(error.message, true);
            reload.hidden = error.status === 401;
        }
    }

    function readForm() {
        const amountText = form.elements.amount.value.replace(/\s/g, "");
        const match = /^(\d+)(?:[,.](\d{1,2}))?$/.exec(amountText);
        const amount = match ? Number(match[1] + (match[2] || "").padEnd(2, "0")) : 0;
        if (!Number.isSafeInteger(amount) || amount <= 0) {
            throw new Error("Введите положительную сумму, до двух знаков после запятой.");
        }
        const payload = {amount};
        for (const side of sides) {
            const account = side.account.value;
            payload[side.name] = {
                organization_id: side.organization.value,
                kind: account === "cash" ? "cash" : "bank",
                bank_account_id: account === "cash" || account === "bank" ? null : account,
            };
        }
        return payload;
    }

    function showDocuments(created) {
        documents.replaceChildren();
        for (const doc of created) {
            const li = document.createElement("li");
            const link = document.createElement("a");
            link.href = doc.url;
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = doc.number ? `${doc.label} №${doc.number}` : doc.label;
            li.append(link);
            documents.append(li);
        }
        documents.hidden = !created.length;
    }

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const token = accessToken;
        if (!token || submit.disabled) return;
        let payload;
        try {
            payload = requestToRetry || readForm();
        } catch (error) {
            showStatus(error.message, true);
            return;
        }
        lockInputs(true);
        submit.disabled = true;
        showStatus("Создаём документы…");
        try {
            const result = await request("documents", token, payload);
            if (token !== accessToken) return;
            form.hidden = true;
            showStatus("Оба документа созданы.");
            showDocuments([result.outgoing, result.incoming]);
        } catch (error) {
            if (token !== accessToken) return;
            requestToRetry = error.status === 422 ? null : payload;
            if (!requestToRetry) lockInputs(false);
            showStatus(error.message, true);
            if (error.outgoing) showDocuments([error.outgoing]);
            submit.textContent = requestToRetry ? "Повторить отправку" : "Создать документы";
            submit.disabled = error.status === 401;
        }
    });

    for (const side of sides) {
        side.organization.addEventListener("change", () => loadAccounts(side));
    }
    reload.addEventListener("click", () => openForm(accessToken));
    window.addEventListener("message", (event) => {
        if (event.origin !== host || event.source !== window.parent || window.parent === window) return;
        const data = event.data;
        if (data?.name !== "OpenPopup" || data.popupName !== popupName) return;
        const token = data.popupParameters?.token;
        if (typeof token !== "string" || token === accessToken) return;
        accessToken = token;
        openForm(token);
    });
    if (window.parent !== window) {
        new ResizeObserver(() => {
            window.parent.postMessage({height: document.body.scrollHeight + 16}, host);
        }).observe(document.body);
    }
})();
