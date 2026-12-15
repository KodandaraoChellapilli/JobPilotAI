/* apply the saved theme before first paint (light is the default); kept external so the CSP can forbid inline scripts */
try { document.documentElement.dataset.theme = localStorage.getItem("jp_theme") || "light"; } catch (e) { /* storage blocked: stay light */ }
