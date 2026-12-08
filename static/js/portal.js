(function () {
    "use strict";

    function toggleElement(panelId, chevronId) {
        const panel = document.getElementById(panelId);
        const chevron = chevronId ? document.getElementById(chevronId) : null;
        if (!panel) {
            return;
        }
        panel.classList.toggle("hidden");
        if (chevron) {
            chevron.classList.toggle("rotate-180");
        }
    }

    function setAccordionOpenState(panelId, chevronId, isOpen) {
        const panel = document.getElementById(panelId);
        const chevron = chevronId ? document.getElementById(chevronId) : null;
        if (!panel) {
            return;
        }
        panel.classList.toggle("hidden", !isOpen);
        if (chevron) {
            chevron.classList.toggle("rotate-180", isOpen);
        }
    }

    function getActiveModalHost() {
        return (
            document.fullscreenElement ||
            document.webkitFullscreenElement ||
            document.msFullscreenElement ||
            document.body
        );
    }

    function mountModalInCurrentContext(modalEl) {
        if (!modalEl) {
            return;
        }
        const host = getActiveModalHost();
        if (modalEl.parentElement !== host) {
            host.appendChild(modalEl);
        }
        modalEl.style.zIndex = "9999";
    }

    function openPortalModal(id) {
        const modal = document.getElementById(id);
        if (!modal) {
            return;
        }
        mountModalInCurrentContext(modal);
        modal.classList.remove("hidden");
        modal.classList.add("flex");
    }

    function closePortalModal(id) {
        const modal = document.getElementById(id);
        if (!modal) {
            return;
        }
        modal.classList.add("hidden");
        modal.classList.remove("flex");
    }

    function readJsonScript(id) {
        const el = document.getElementById(id);
        if (!el) {
            return null;
        }
        try {
            return JSON.parse(el.textContent);
        } catch (error) {
            return null;
        }
    }

    window.toggleElement = toggleElement;
    window.setAccordionOpenState = setAccordionOpenState;
    window.mountModalInCurrentContext = mountModalInCurrentContext;
    window.openPortalModal = openPortalModal;
    window.closePortalModal = closePortalModal;
    window.readJsonScript = readJsonScript;

    const sidebarToggle = document.getElementById("portal-sidebar-toggle");
    if (sidebarToggle) {
        const closeSidebar = function () {
            document.body.classList.remove("portal-sidebar-open");
            sidebarToggle.setAttribute("aria-expanded", "false");
        };
        sidebarToggle.addEventListener("click", function (event) {
            event.stopPropagation();
            const open = document.body.classList.toggle("portal-sidebar-open");
            sidebarToggle.setAttribute("aria-expanded", String(open));
        });
        document.addEventListener("click", function (event) {
            if (document.body.classList.contains("portal-sidebar-open") && !event.target.closest("#portal-sidebar-toggle")) {
                closeSidebar();
            }
        });
        window.addEventListener("resize", function () {
            if (window.innerWidth >= 768) {
                closeSidebar();
            }
        });
    }

    document.addEventListener("fullscreenchange", function () {
        document.querySelectorAll("[data-portal-modal]").forEach(function (modal) {
            if (!modal.classList.contains("hidden")) {
                mountModalInCurrentContext(modal);
            }
        });
    });

    function initPortalNavHistory() {
        const back = document.getElementById("portal-nav-back");
        const forward = document.getElementById("portal-nav-forward");
        if (!back && !forward) return;

        const key = "portalNavHistory";
        const stateKey = "portalNavIndex";
        const url = window.location.href;
        let stack = [];
        let idx = 0;
        try { stack = JSON.parse(sessionStorage.getItem(key) || "[]"); } catch (_) { stack = []; }
        if (!Array.isArray(stack)) stack = [];
        const storedIdx = Number(sessionStorage.getItem(stateKey));
        if (Number.isFinite(storedIdx) && storedIdx >= 0 && storedIdx < stack.length && stack[storedIdx] === url) {
            idx = storedIdx;
        } else {
            // New navigation: trim forward history and push
            if (stack.length && storedIdx >= 0 && storedIdx < stack.length) {
                stack = stack.slice(0, storedIdx + 1);
            }
            if (stack[stack.length - 1] !== url) {
                stack.push(url);
            }
            idx = stack.length - 1;
            try {
                sessionStorage.setItem(key, JSON.stringify(stack.slice(-50)));
                sessionStorage.setItem(stateKey, String(idx));
            } catch (_) { /* ignore */ }
        }

        const sync = () => {
            if (back) back.disabled = idx <= 0;
            if (forward) forward.disabled = idx >= stack.length - 1;
        };
        sync();

        if (back) back.addEventListener("click", function () {
            if (idx <= 0) return;
            idx -= 1;
            try { sessionStorage.setItem(stateKey, String(idx)); } catch (_) { /* ignore */ }
            window.location.href = stack[idx];
        });
        if (forward) forward.addEventListener("click", function () {
            if (idx >= stack.length - 1) return;
            idx += 1;
            try { sessionStorage.setItem(stateKey, String(idx)); } catch (_) { /* ignore */ }
            window.location.href = stack[idx];
        });
    }

    initPortalNavHistory();

    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape") {
            return;
        }
        document.body.classList.remove("portal-sidebar-open");
        if (sidebarToggle) {
            sidebarToggle.setAttribute("aria-expanded", "false");
        }
        document.querySelectorAll("[data-portal-modal]").forEach(function (modal) {
            if (!modal.classList.contains("hidden")) {
                modal.classList.add("hidden");
                modal.classList.remove("flex");
            }
        });
    });
})();
