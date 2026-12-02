(() => {
    const storageKey = "hanjul-theme";
    const themes = new Set(["pink", "yellow", "green", "blue", "purple", "black"]);
    const root = document.documentElement;

    function applyTheme(value) {
        const theme = themes.has(value) ? value : "purple";
        root.dataset.theme = theme;
        return theme;
    }

    try {
        applyTheme(localStorage.getItem(storageKey));
    } catch {
        applyTheme("purple");
    }

    document.addEventListener("DOMContentLoaded", () => {
        const picker = document.querySelector("[data-theme-picker]");
        const options = picker ? [...picker.querySelectorAll('input[name="ui-theme"]')] : [];

        function updateControls() {
            const color = getComputedStyle(root).getPropertyValue("--canvas").trim();
            document.querySelector('meta[name="theme-color"]').content = color;
            options.forEach((option) => { option.checked = option.value === root.dataset.theme; });
        }

        updateControls();
        window.addEventListener("storage", (event) => {
            if (event.key === storageKey) {
                applyTheme(event.newValue);
                updateControls();
            }
        });
        if (!picker) return;

        picker.hidden = false;
        picker.addEventListener("change", (event) => {
            if (!options.includes(event.target)) return;
            const theme = applyTheme(event.target.value);
            updateControls();
            try {
                localStorage.setItem(storageKey, theme);
            } catch {
                // The current page still uses the selected color when storage is unavailable.
            }
        });
        document.addEventListener("click", (event) => {
            if (!picker.contains(event.target)) picker.open = false;
        });
        picker.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && picker.open) {
                picker.open = false;
                picker.querySelector("summary").focus();
            }
        });
    });
})();
