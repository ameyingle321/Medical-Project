/* Phase 5b — extracted theme + UX JS so every page ships the same handlers.
   Loaded once via <script src="/static/js/theme.js"> at the end of <body>.
   The theme FOUC-prevention block stays inline in <head> (see base.html)
   because it must run before first paint. */

/* -------- Theme toggle wiring (DOM-ready) -------- */
(function () {
    function syncIcon() {
        var btn = document.getElementById('theme-toggle');
        if (!btn) return;
        var theme = document.documentElement.getAttribute('data-theme') || 'light';
        btn.innerHTML = theme === 'dark'
            ? '<i class="bi bi-sun-fill"></i>'
            : '<i class="bi bi-moon-fill"></i>';
        btn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
        btn.setAttribute('title', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    }

    function bind() {
        var btn = document.getElementById('theme-toggle');
        if (!btn) return;
        btn.addEventListener('click', function () {
            var current = document.documentElement.getAttribute('data-theme') || 'light';
            var next = current === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', next);
            try { localStorage.setItem('hv-theme', next); } catch (e) { /* private mode */ }
            syncIcon();
        });
        syncIcon();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bind);
    } else {
        bind();
    }
})();

/* -------- Phase 5a — Submit-time loading state --------
   Disables the submit button and swaps its label for a spinner to
   prevent double-submits and signal that the action is in flight.
   data-loading-text on the button overrides the default label. */
(function () {
    document.addEventListener('submit', function (e) {
        var btn = e.submitter;
        if (!btn || btn.tagName !== 'BUTTON') return;
        if (btn.disabled) return;
        btn.dataset.originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.setAttribute('aria-busy', 'true');
        var label = btn.dataset.loadingText || 'Loading…';
        btn.innerHTML =
            '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> ' +
            label;
    });
})();
