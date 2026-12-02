const target = document.getElementById("live-content");
if (target) {
    const partial = new URL(window.location.href);
    partial.searchParams.set("partial", "1");
    let previous = target.innerHTML.trim();
    async function refresh() {
        if (!document.hidden && !target.contains(document.activeElement)) {
            try {
                const response = await fetch(partial, {cache: "no-store"});
                if (response.status === 401) {
                    window.location.reload();
                    return;
                }
                if (response.ok) {
                    const html = (await response.text()).trim();
                    if (html !== previous) {
                        target.innerHTML = html;
                        previous = html;
                    }
                }
            } catch {
                // Retry after a brief interruption.
            }
        }
        window.setTimeout(refresh, 3000);
    }
    window.setTimeout(refresh, 3000);
}

const chat = document.querySelector("[data-chat]");
if (chat) {
    const history = chat.querySelector("[data-chat-history]");
    const turn = chat.querySelector("[data-chat-turn]");
    const area = chat.querySelector("[data-chat-scroll]");
    const compose = chat.querySelector("[data-chat-compose]");
    const field = compose.elements.text;
    const problem = compose.querySelector("[data-chat-error]");
    let busy = false;

    function updateSelection() {
        const batch = turn.querySelector("[data-chat-batch]");
        if (batch) {
            const count = batch.querySelectorAll('[name="selected"]:checked').length;
            const submit = batch.querySelector("[data-save-selected]");
            submit.disabled = busy || count === 0;
            submit.textContent = count ? `선택한 지출 ${count}건 저장` : "선택한 지출 저장";
        }
    }

    function showCurrentTurn() {
        if (!turn.children.length) return;
        const turnTop = turn.getBoundingClientRect().top - area.getBoundingClientRect().top;
        area.scrollTop = area.scrollTop + turnTop - 8;
    }

    chat.addEventListener("click", (event) => {
        const example = event.target.closest("[data-fill]");
        if (example && !busy) {
            field.value = example.dataset.fill;
            field.focus();
        }
        if (event.target.closest("[data-chat-cancel]")) {
            event.preventDefault();
            if (busy) return;
            turn.replaceChildren();
            area.scrollTop = area.scrollHeight;
            problem.hidden = true;
            field.focus();
        }
    });

    chat.addEventListener("change", (event) => {
        if (event.target.matches('[name="selected"]')) updateSelection();
    });

    chat.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form.matches("[data-chat-compose], [data-chat-save]")) return;
        event.preventDefault();
        if (busy) return;
        busy = true;
        problem.hidden = true;
        const buttons = [...chat.querySelectorAll("button")];
        buttons.forEach((button) => { button.disabled = true; });
        const saving = form.hasAttribute("data-chat-save");
        const body = new FormData(form);
        try {
            const headers = form.hasAttribute("data-chat-batch") ? {Accept: "application/json"} : {};
            const response = await fetch(form.action, {method: "POST", body, headers});
            if (!response.ok) {
                if (response.headers.get("Content-Type")?.includes("application/json")) {
                    throw new Error((await response.json()).error);
                }
                throw new Error("가계부와 다시 연결한 뒤 시도해 주세요.");
            }
            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            const nextTurn = page.querySelector("[data-chat-turn]");
            if (!nextTurn) {
                window.location.assign(response.url);
                return;
            }
            for (const message of turn.querySelectorAll("[data-user-message], [data-chat-status]")) {
                history.append(message);
            }
            while (history.children.length > 16) history.firstElementChild.remove();
            turn.replaceChildren(...nextTurn.children);
            if (!saving) field.value = page.querySelector("[data-chat-compose] [name=text]").value;
            showCurrentTurn();
        } catch (error) {
            problem.textContent = error.message || "잠시 후 다시 시도해 주세요.";
            problem.hidden = false;
        } finally {
            buttons.forEach((button) => { button.disabled = false; });
            busy = false;
            updateSelection();
        }
    });
    showCurrentTurn();
    updateSelection();
}
