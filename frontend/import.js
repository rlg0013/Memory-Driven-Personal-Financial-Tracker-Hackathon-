const get = id => document.getElementById("import-" + id);
const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const reasons = {
    missing_date: "Add a date",
    invalid_date: "Check the date",
    conflicting_dates: "Dates disagree",
    missing_merchant: "Add a merchant to the SMS",
    unclear_direction: "Specify who sent or received the transfer",
    invalid_flow: "Choose a compatible cash flow",
    invalid_category: "Choose a category",
    unrecognized_transaction: "No matching payment",
    multiple_transactions: "Split into separate messages",
    not_completed: "Payment not completed",
    unconfirmed: "Payment pending",
    reversal: "Possible reversal",
    invalid_amount: "Check the amount",
    duplicate: "Already included",
    conflict: "ID used for a different message",
    legacy_match: "Possible older import",
    eligible: "Ready",
};
const reason = row => reasons[row.reason || row.action] || "Review message";

export function parseSource(text, json = false) {
    text = text.trim();
    if (!text) throw new Error("Paste a message or choose a file first.");
    if (new Blob([text]).size > 2 * 1024 * 1024) throw new Error("Use a file or paste under 2 MB.");
    let rows;
    if (json || /^[\[{]/.test(text)) {
        let data;
        try { data = JSON.parse(text); }
        catch { throw new Error("Invalid JSON. Check the supported formats below."); }
        rows = Array.isArray(data) ? data : data?.messages;
    } else {
        rows = text.split(/\r\n?|\n/).map(line => line.trim()).filter(Boolean).map(text => ({ text }));
    }
    if (!Array.isArray(rows) || !rows.length || rows.length > 1000) {
        throw new Error("Provide between 1 and 1,000 messages.");
    }
    return rows.map((row, index) => {
        const fail = field => { throw new Error("Message " + (index + 1) + " has an invalid " + field + "."); };
        if (!row || typeof row.text !== "string" || !row.text.trim() || row.text.length > 4096) fail("SMS text (1–4,096 characters)");
        const result = { text: row.text.trim() };
        for (const [key, limit] of [["id", 200], ["date", 32], ["category", 40], ["flow", 32]]) {
            if (row[key] == null) continue;
            if (typeof row[key] !== "string" || !row[key].trim() || row[key].length > limit) fail(key);
            result[key] = row[key];
        }
        return result;
    });
}

function element(tag, text, cls) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
}

async function submit(messages, preview) {
    const response = await fetch("/sms/ingest?preview=" + preview, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages }), signal: AbortSignal.timeout(30000),
    });
    if (!response.ok) throw new Error("The ledger could not process this batch. Check the server and retry.");
    return response.json();
}

export function setupImport(refresh) {
    const dialog = document.getElementById("sms-import");
    const paste = get("paste");
    const next = get("next");
    const back = get("back");
    let edited = false;
    let messages, report, stage, busy, dirty, selected;
    function show(step, title, label) {
        stage = step;
        for (const id of ["source", "review", "receipt"]) get(id).hidden = step !== id;
        get("step").textContent = label;
        get("title").textContent = title;
        get("title").focus();
        get("error").textContent = "";
        dialog.querySelector(".import-body").scrollTop = 0;
        back.hidden = step === "receipt";
        back.textContent = step === "review" ? "Back" : "Cancel";
        next.textContent = step === "source" ? "Review messages" : "View transactions";
    }

    function reset() {
        messages = [];
        selected = new Set();
        report = null;
        paste.value = "";
        get("file").value = "";
        get("rows").replaceChildren();
        get("count").textContent = "";
        get("error").textContent = "";
        dirty = false;
        edited = false;
    }

    function lock(value) {
        busy = value;
        dialog.querySelector(".import-body").inert = value;
        dialog.setAttribute("aria-busy", String(value));
        get("close").disabled = back.disabled = next.disabled = value;
        if (!value && stage === "review") update();
    }

    function update() {
        let count = 0, spent = 0, income = 0;
        for (const row of report.results) {
            if (row.action !== "eligible" || !selected.has(row.index)) continue;
            count++;
            const tx = report.transactions[row.transaction];
            if (tx.type === "credit") income += tx.amount_paise;
            else if (tx.flow === "spending") spent += tx.amount_paise;
        }
        const stats = get("stats");
        if (dirty) stats.textContent = "Recheck your edits before saving.";
        else if (report.duplicates === messages.length) stats.textContent = "All messages are duplicates. Nothing new to save.";
        else if (!count) stats.textContent = "Select a ready transaction or edit a flagged message.";
        else stats.textContent =
            count + " of " + messages.length + " selected · " + money.format(spent / 100) +
            " spent · " + money.format(income / 100) + " credited";
        next.textContent = dirty ? "Recheck changes" : !count ? "Nothing to save" : "Save " + count + (count === 1 ? " transaction" : " transactions");
        next.disabled = busy || (!dirty && !count);
    }

    function renderRow(row) {
        const index = row.index;
        const sms = messages[index];
        const tx = report.transactions[row.transaction];
        const ready = row.action === "eligible";
        const item = element("article", null, "sms-row");
        const line = element("div", null, "sms-line");
        const check = element("input");
        check.type = "checkbox";
        check.checked = ready && selected.has(index);
        check.disabled = !ready;
        check.setAttribute("aria-label", "Include message " + (index + 1));
        check.onchange = () => {
            if (check.checked) selected.add(index);
            else selected.delete(index);
            update();
        };
        const info = element("div");
        info.append(element("strong", tx ? tx.merchant : "Message " + (index + 1)),
            element("small", tx ? tx.date + " · " + (tx.flow === "spending" ? tx.category : tx.flow).replaceAll("_", " ") : sms.text.slice(0, 90)));
        line.append(check, info);
        if (tx) line.append(element("b", (tx.type === "credit" ? "+" : "−") + money.format(tx.amount_paise / 100), tx.type));
        const status = element("span", reason(row), ready ? "ready" : "flag");
        const edit = element("button", "Edit", "import-link");
        edit.setAttribute("aria-label", "Edit message " + (index + 1));
        edit.setAttribute("aria-expanded", "false");
        const tools = element("div", null, "sms-tools");
        tools.append(status, edit);
        const editor = element("div", null, "sms-editor");
        editor.hidden = true;
        edit.onclick = () => {
            editor.hidden = !editor.hidden;
            edit.setAttribute("aria-expanded", String(!editor.hidden));
            edit.textContent = editor.hidden ? "Edit" : "Collapse";
            if (editor.childElementCount) return;
            const text = element("textarea");
            text.rows = 3;
            text.maxLength = 4096;
            text.value = sms.text;
            const date = element("input");
            date.type = "date";
            date.value = sms.date || "";
            const category = element("select");
            category.add(new Option("Auto-detect", ""));
            for (const name of report.categories) category.add(new Option(name.replaceAll("_", " "), name));
            category.value = sms.category || "";
            const flow = element("select");
            flow.add(new Option("Auto-detect", ""));
            for (const name of (tx ? report.flows[tx.type] : Object.values(report.flows).flat())) {
                flow.add(new Option(name.replaceAll("_", " "), name));
            }
            flow.value = sms.flow || "";
            if (tx) editor.append(element("small", tx.flow_reason));
            for (const [field, input, caption] of [
                ["text", text, "SMS · correct the merchant, amount or embedded date"],
                ["date", date, "Date if missing from SMS"],
                ["category", category, "Category"],
                ["flow", flow, "Cash flow"],
            ]) {
                const label = element("label", caption);
                label.append(input);
                editor.append(label);
                input.oninput = () => {
                    sms[field] = input.value || undefined;
                    edited = dirty = true;
                    status.textContent = "Edited";
                    update();
                };
            }
            text.focus();
        };
        item.append(line, tools, editor);
        return item;
    }

    async function review() {
        const old = stage === "review" ? report : null;
        if (!old) messages = parseSource(paste.value);
        if (messages.some(sms => !sms.text?.trim())) throw new Error("Each message needs SMS text.");
        report = await submit(messages, true);
        for (const row of report.results) {
            if (row.action !== "eligible") selected.delete(row.index);
            else if (old?.results[row.index].action !== "eligible") selected.add(row.index);
        }
        dirty = false;
        get("rows").replaceChildren(...report.results.map(renderRow));
        show("review", "Review transactions", "Step 2 of 3 · Confirm selections");
    }

    async function save() {
        const indices = report.results.filter(r => r.action === "eligible" && selected.has(r.index)).map(r => r.index);
        if (!indices.length) return;
        const saved = await submit(indices.map(i => messages[i]), false);
        const outcomes = report.results.map(row => row.action === "eligible" ? "Not selected" : reason(row));
        const months = [];
        for (const row of saved.results) {
            const original = indices[row.index];
            outcomes[original] = row.action === "created" ? null : reason(row);
            if (row.action === "created") months.push(saved.transactions[row.transaction].date.slice(0, 7));
        }
        const skipped = outcomes.filter(Boolean).length;
        const duplicates = outcomes.filter(x => x === reasons.duplicate).length;
        const rejected = report.rejected + saved.rejected;
        const totals = get("totals");
        totals.replaceChildren();
        for (const [label, value] of [["Saved", saved.stored], ["Skipped", skipped - rejected], ["Rejected", rejected]]) {
            const card = element("div");
            card.append(element("strong", value), element("small", label));
            totals.append(card);
        }
        get("result").textContent = messages.length + (messages.length === 1 ? " message checked. " : " messages checked. ") +
            duplicates + (duplicates === 1 ? " duplicate. " : " duplicates. ") +
            (saved.stored ? "Saved locally on this computer." : "Your ledger is unchanged.");
        const list = get("reasons").querySelector("ol");
        list.replaceChildren();
        outcomes.forEach((why, i) => { if (why) list.append(element("li", "Message " + (i + 1) + " · " + why)); });
        get("reasons").open = false;
        get("reasons").hidden = !skipped;
        show("receipt", saved.stored ? "Import complete" : "No new transactions", "Step 3 of 3 · Import summary");
        reset();
        refresh(months.sort().at(-1));
    }

    function changed() {
        get("error").textContent = "";
        const lines = paste.value.split(/\r?\n/).filter(s => s.trim()).length;
        get("count").textContent = lines ? lines + (lines === 1 ? " line" : " lines") : "";
    }

    async function readFile(file) {
        if (!file || busy) return;
        lock(true);
        try {
            if (!/\.(txt|json)$/i.test(file.name) || file.size > 2 * 1024 * 1024)
                throw new Error("Choose a TXT or JSON file up to 2 MB.");
            const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
            const rows = parseSource(text, /\.json$/i.test(file.name));
            paste.value = text;
            get("count").textContent = file.name + " · " + rows.length + (rows.length === 1 ? " message" : " messages");
            get("error").textContent = "";
        } catch (error) {
            get("error").textContent = error.message;
        } finally {
            get("file").value = "";
            lock(false);
        }
    }

    document.querySelectorAll("[data-import]").forEach(button => button.onclick = () => {
        reset();
        dialog.showModal();
        edited = false;
        selected.clear();
        show("source", "Import bank SMS", "Step 1 of 3 · Add messages");
        lock(false);
        paste.focus();
    });
    paste.oninput = changed;
    get("example").onclick = () => {
        paste.value = "₹450.75 debited at ZOMATO on 2026-03-14\nINR 2500 credited to SALARY on 2026-03-15\nRs 120 paid at UBER";
        changed();
    };
    get("drop").onclick = () => get("file").click();
    get("file").onchange = event => readFile(event.target.files[0]);
    get("drop").ondragover = event => { event.preventDefault(); get("drop").classList.add("over"); };
    get("drop").ondragleave = () => get("drop").classList.remove("over");
    get("drop").ondrop = event => {
        event.preventDefault();
        get("drop").classList.remove("over");
        if (event.dataTransfer.files.length === 1) readFile(event.dataTransfer.files[0]);
        else get("error").textContent = "Drop one file at a time.";
    };
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    dialog.onclose = reset;
    get("close").onclick = () => dialog.close();
    back.onclick = () => {
        if (stage === "source") return dialog.close();
        if (edited) {
            paste.value = messages.some(m => m.category || m.flow || m.date || m.id || m.text?.includes("\n"))
                ? JSON.stringify(messages, null, 2) : messages.map(m => m.text).join("\n");
            changed();
        }
        edited = false;
        selected.clear();
        show("source", "Import bank SMS", "Step 1 of 3 · Add messages");
        lock(false);
    };
    next.onclick = async () => {
        if (busy) return;
        if (stage === "receipt") {
            dialog.close();
            document.querySelector('[data-section="transactions"]').click();
            return;
        }
        const saving = stage === "review" && !dirty;
        lock(true);
        get("error").textContent = "";
        next.textContent = saving ? "Saving…" : "Checking…";
        try {
            if (saving) await save();
            else await review();
        } catch (error) {
            get("error").textContent = saving ? "Save could not be confirmed. Recheck before retrying." : error.message;
            get("error").scrollIntoView({ block: "nearest" });
            if (saving) dirty = true;
            if (stage === "source") next.textContent = "Review messages";
        } finally {
            lock(false);
        }
    };
}
