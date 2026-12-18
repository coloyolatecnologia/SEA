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

        const rawRole = (
            (back && back.getAttribute("data-nav-role")) ||
            (forward && forward.getAttribute("data-nav-role")) ||
            (window.location.pathname.indexOf("/supervision") === 0 ? "admin" : "educator")
        ).toLowerCase();
        const role = rawRole === "admin" ? "admin" : "educator";
        const key = "portalNavHistory:" + role;
        const stateKey = "portalNavIndex:" + role;
        const fallbackAttr = (back && back.getAttribute("data-fallback-url")) || "";

        try {
            sessionStorage.removeItem("portalNavHistory");
            sessionStorage.removeItem("portalNavIndex");
        } catch (_) { /* ignore */ }

        const isEducatorDashboardPath = (p) => (
            p === "/docente/" || p === "/docente" || p === "/educator/" || p === "/educator"
        );
        const getCanonicalEducatorBase = () => {
            const initEl = document.getElementById("portal-init-data");
            return (initEl && initEl.getAttribute("data-dashboard-url")) || "/docente/";
        };
        const isPermittedPortalUrl = (rawHref) => {
            if (!rawHref) return false;
            try {
                const parsed = new URL(rawHref, window.location.origin);
                if (parsed.origin !== window.location.origin) return false;
                const p = parsed.pathname || "/";
                if (
                    p.indexOf("/login") === 0 ||
                    p.indexOf("/logout") === 0 ||
                    p.indexOf("/iniciar-sesion") === 0 ||
                    p.indexOf("/cerrar-sesion") === 0
                ) return false;
                if (role === "educator") {
                    if (p.indexOf("/supervision") === 0) return false;
                    return (
                        p === "/" ||
                        p === "/docente" ||
                        p.indexOf("/docente/") === 0 ||
                        p === "/educator" ||
                        p.indexOf("/educator/") === 0 ||
                        p === "/nomina" ||
                        p.indexOf("/nomina/") === 0 ||
                        p === "/roster" ||
                        p.indexOf("/roster/") === 0
                    );
                }
                if (p.indexOf("/educator") === 0 || p.indexOf("/docente") === 0) return false;
                return (
                    p === "/" ||
                    p === "/supervision" ||
                    p.indexOf("/supervision/") === 0 ||
                    p === "/nomina" ||
                    p.indexOf("/nomina/") === 0 ||
                    p === "/roster" ||
                    p.indexOf("/roster/") === 0
                );
            } catch (_) {
                return false;
            }
        };

        const sanitizeStack = (items) => {
            const out = [];
            (Array.isArray(items) ? items : []).forEach((item) => {
                if (typeof item !== "string" || !isPermittedPortalUrl(item)) return;
                const normalized = new URL(item, window.location.origin).href;
                if (out[out.length - 1] !== normalized) {
                    out.push(normalized);
                }
            });
            return out;
        };

        const readStack = () => {
            try {
                const parsed = JSON.parse(sessionStorage.getItem(key) || "[]");
                return sanitizeStack(parsed);
            } catch (_) {
                return [];
            }
        };
        const writeStack = (nextStack, nextIdx) => {
            let trimmed = sanitizeStack(nextStack);
            let adjIdx = Math.min(Math.max(0, nextIdx), Math.max(0, trimmed.length - 1));
            if (trimmed.length > 50) {
                const drop = trimmed.length - 50;
                trimmed = trimmed.slice(drop);
                adjIdx = Math.max(0, adjIdx - drop);
            }
            try {
                sessionStorage.setItem(key, JSON.stringify(trimmed));
                sessionStorage.setItem(stateKey, String(adjIdx));
            } catch (_) { /* ignore */ }
            return { stack: trimmed, idx: adjIdx };
        };

        const isEvaluationsTrashHref = (rawHref) => {
            if (!rawHref) return false;
            try {
                const parsed = new URL(rawHref, window.location.origin);
                if (parsed.origin !== window.location.origin) return false;
                if (!isEducatorDashboardPath(parsed.pathname)) return false;
                const view = (parsed.searchParams.get("vista") || parsed.searchParams.get("view") || "").toLowerCase();
                const subview = (parsed.searchParams.get("subvista") || parsed.searchParams.get("subview") || "").toLowerCase();
                return (view === "evaluations" || view === "evaluaciones") && (subview === "trash" || subview === "papelera");
            } catch (_) {
                return false;
            }
        };

        const isEvaluationsMonitorHref = (rawHref) => {
            if (!rawHref) return false;
            try {
                const parsed = new URL(rawHref, window.location.origin);
                if (parsed.origin !== window.location.origin) return false;
                if (!isEducatorDashboardPath(parsed.pathname)) return false;
                const view = (parsed.searchParams.get("vista") || parsed.searchParams.get("view") || "").toLowerCase();
                const subview = (parsed.searchParams.get("subvista") || parsed.searchParams.get("subview") || "monitor").toLowerCase();
                return (view === "evaluations" || view === "evaluaciones") && subview !== "trash" && subview !== "papelera";
            } catch (_) {
                return false;
            }
        };

        const buildEvaluationsMonitorHref = (rawHref) => {
            const parsed = new URL(rawHref || window.location.href, window.location.origin);
            const next = new URL(getCanonicalEducatorBase(), window.location.origin);
            next.searchParams.set("vista", "evaluaciones");
            next.searchParams.set("subvista", "monitoreo");
            const grade = (parsed.searchParams.get("grado") || parsed.searchParams.get("grade") || "").trim();
            const section = (parsed.searchParams.get("seccion") || parsed.searchParams.get("section") || "").trim();
            if (grade && grade.toUpperCase() !== "ALL") next.searchParams.set("grado", grade);
            if (section && section.toUpperCase() !== "ALL") next.searchParams.set("seccion", section);
            return next.href;
        };

        let stack = readStack();
        let idx = Number(sessionStorage.getItem(stateKey));
        const currentUrl = window.location.href;

        if (isPermittedPortalUrl(currentUrl)) {
            if (Number.isFinite(idx) && idx >= 0 && idx < stack.length && stack[idx] === currentUrl) {
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
            } else {
                if (stack.length && Number.isFinite(idx) && idx >= 0 && idx < stack.length) {
                    stack = stack.slice(0, idx + 1);
                }
                if (stack[stack.length - 1] !== currentUrl) {
                    stack.push(currentUrl);
                }
                idx = stack.length - 1;
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
            }
            if (isEvaluationsTrashHref(currentUrl)) {
                const evalMonitorHref = buildEvaluationsMonitorHref(currentUrl);
                if (!(idx > 0 && isEvaluationsMonitorHref(stack[idx - 1]))) {
                    stack.splice(idx, 0, evalMonitorHref);
                    idx += 1;
                    const saved = writeStack(stack, idx);
                    stack = saved.stack;
                    idx = saved.idx;
                }
            }
        }

        const resolveFallbackParentHref = () => {
            const path = window.location.pathname;
            if (isEducatorDashboardPath(path)) {
                if (isEvaluationsTrashHref(window.location.href)) {
                    return buildEvaluationsMonitorHref(window.location.href);
                }
                const params = new URLSearchParams(window.location.search);
                const view = (params.get("vista") || params.get("view") || "home").toLowerCase();
                if (view && view !== "home" && view !== "inicio") {
                    return new URL(getCanonicalEducatorBase(), window.location.origin).href;
                }
                return "";
            }
            if (path === "/supervision/" || path === "/supervision" || path === "/") {
                return "";
            }
            if (!fallbackAttr) return "";
            const candidate = new URL(fallbackAttr, window.location.origin).href;
            return isPermittedPortalUrl(candidate) ? candidate : "";
        };

        const sync = () => {
            if (back) {
                back.disabled = idx <= 0 && !resolveFallbackParentHref();
            }
            if (forward) {
                forward.disabled = idx >= stack.length - 1;
            }
        };
        sync();

        const navigateToStackHref = (targetHref) => {
            if (!isPermittedPortalUrl(targetHref)) {
                const safeFallback = role === "admin" ? "/supervision/" : getCanonicalEducatorBase();
                window.location.href = safeFallback;
                return;
            }
            if (typeof window.educatorApplyInPageUrl === "function" && window.educatorApplyInPageUrl(targetHref)) {
                sync();
                return;
            }
            if (typeof window.showLoyolaLoader === "function") window.showLoyolaLoader();
            window.location.href = targetHref;
        };

        window.portalPushNavUrl = function (nextUrl, replaceCurrent) {
            const resolved = new URL(nextUrl || window.location.href, window.location.origin).href;
            if (!isPermittedPortalUrl(resolved)) return;
            stack = readStack();
            const stored = Number(sessionStorage.getItem(stateKey));
            if (Number.isFinite(stored) && stored >= 0 && stored < stack.length) {
                idx = stored;
            }
            if (replaceCurrent && stack.length > 0) {
                stack[idx] = resolved;
            } else if (stack[idx] !== resolved) {
                stack = stack.slice(0, idx + 1);
                stack.push(resolved);
                idx = stack.length - 1;
            }
            const saved = writeStack(stack, idx);
            stack = saved.stack;
            idx = saved.idx;
            sync();
        };

        window.portalLeaveTrashToEvaluations = function (monitorHref) {
            const targetHref = new URL(
                monitorHref || buildEvaluationsMonitorHref(window.location.href),
                window.location.origin
            ).href;
            stack = readStack();
            const stored = Number(sessionStorage.getItem(stateKey));
            if (Number.isFinite(stored) && stored >= 0 && stored < stack.length) {
                idx = stored;
            } else {
                idx = Math.max(0, stack.length - 1);
            }
            if (idx > 0 && isEvaluationsMonitorHref(stack[idx - 1])) {
                idx -= 1;
                stack[idx] = targetHref;
            } else if (stack.length > 0 && isEvaluationsTrashHref(stack[idx])) {
                stack.splice(idx, 0, targetHref);
            } else if (stack.length > 0) {
                stack[idx] = targetHref;
            } else {
                stack = [targetHref];
                idx = 0;
            }
            const saved = writeStack(stack, idx);
            stack = saved.stack;
            idx = saved.idx;
            sync();
        };

        window.portalGetPreviousUrl = function () {
            if (isEvaluationsTrashHref(window.location.href)) {
                return buildEvaluationsMonitorHref(window.location.href);
            }
            stack = readStack();
            const stored = Number(sessionStorage.getItem(stateKey));
            const curIdx = Number.isFinite(stored) && stored >= 0 && stored < stack.length
                ? stored
                : Math.max(0, stack.length - 1);
            if (curIdx > 0 && stack[curIdx - 1]) {
                return stack[curIdx - 1];
            }
            return resolveFallbackParentHref();
        };

        window.portalStepBackHistory = function () {
            stack = readStack();
            if (idx > stack.length - 1) idx = Math.max(0, stack.length - 1);
            if (idx > 0) {
                idx -= 1;
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
                sync();
                return stack[idx];
            }
            const parentHref = resolveFallbackParentHref();
            if (parentHref) {
                stack = [parentHref].concat(stack);
                idx = 0;
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
                sync();
                return parentHref;
            }
            return "";
        };

        window.addEventListener("popstate", function () {
            if (typeof window.creatorIsPopstateGuarded === "function" && window.creatorIsPopstateGuarded()) {
                return;
            }
            const nowHref = window.location.href;
            if (!isPermittedPortalUrl(nowHref)) return;
            stack = readStack();
            const matchIdx = stack.lastIndexOf(nowHref);
            if (matchIdx >= 0) {
                idx = matchIdx;
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
            }
            sync();
        });

        const pruneNavStack = (predicate) => {
            if (typeof predicate !== "function") return;
            stack = readStack();
            const stored = Number(sessionStorage.getItem(stateKey));
            let curIdx = Number.isFinite(stored) && stored >= 0 && stored < stack.length
                ? stored
                : Math.max(0, stack.length - 1);
            const nextStack = [];
            let nextIdx = -1;
            stack.forEach((href, i) => {
                if (predicate(href)) {
                    return;
                }
                if (i <= curIdx) {
                    nextIdx = nextStack.length;
                }
                nextStack.push(href);
            });
            if (nextIdx < 0 && nextStack.length > 0) {
                nextIdx = nextStack.length - 1;
            }
            const saved = writeStack(nextStack, Math.max(0, nextIdx));
            stack = saved.stack;
            idx = saved.idx;
            sync();
        };

        window.portalPruneNavUrls = pruneNavStack;

        document.addEventListener("submit", function (event) {
            const form = event.target;
            if (!form || !form.action) return;
            if (form.action.indexOf("/logout") >= 0 || form.action.indexOf("/cerrar-sesion") >= 0) {
                try {
                    sessionStorage.removeItem(key);
                    sessionStorage.removeItem(stateKey);
                } catch (_) { /* ignore */ }
                return;
            }
            try {
                const actionPath = new URL(form.action, window.location.origin).pathname;
                const examDelMatch =
                    actionPath.match(/^\/docente\/evaluaciones\/(\d+)\/eliminar\/?$/) ||
                    actionPath.match(/^\/educator\/exams\/(\d+)\/delete\/?$/);
                const emptyTrashMatch =
                    /^\/docente\/evaluaciones\/papelera\/vaciar\/?$/.test(actionPath) ||
                    /^\/educator\/exams\/trash\/empty\/?$/.test(actionPath);
                const purgeTrashMatch =
                    actionPath.match(/^\/docente\/evaluaciones\/(\d+)\/depurar\/?$/) ||
                    actionPath.match(/^\/educator\/exams\/(\d+)\/purge\/?$/);
                const restoreTrashMatch =
                    /^\/docente\/evaluaciones\/\d+\/restaurar\/?$/.test(actionPath) ||
                    /^\/docente\/evaluaciones\/papelera\/restaurar-todo\/?$/.test(actionPath) ||
                    /^\/educator\/exams\/\d+\/restore\/?$/.test(actionPath) ||
                    /^\/educator\/exams\/trash\/restore-all\/?$/.test(actionPath);
                if (restoreTrashMatch || purgeTrashMatch) {
                    if (event.defaultPrevented) {
                        return;
                    }
                    if (form.matches("form[data-confirm]") && form.dataset.confirmed !== "1") {
                        return;
                    }
                    if (form.dataset.deleteSubmitted === "1") {
                        event.preventDefault();
                        return;
                    }
                    form.dataset.deleteSubmitted = "1";
                    form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                        btn.disabled = true;
                        btn.setAttribute("aria-disabled", "true");
                    });
                    return;
                }
                if (examDelMatch || emptyTrashMatch) {
                    if (event.defaultPrevented) {
                        return;
                    }
                    if (form.matches("form[data-confirm]") && form.dataset.confirmed !== "1") {
                        return;
                    }
                    if (form.dataset.deleteSubmitted === "1") {
                        event.preventDefault();
                        return;
                    }
                    form.dataset.deleteSubmitted = "1";
                    form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                        btn.disabled = true;
                        btn.setAttribute("aria-disabled", "true");
                    });
                    if (typeof window.creatorCancelPendingSavesForExam === "function") {
                        window.creatorCancelPendingSavesForExam(examDelMatch ? examDelMatch[1] : null);
                    }
                    if (examDelMatch) {
                        const delExamPrefixes = [
                            "/docente/evaluaciones/" + examDelMatch[1] + "/",
                            "/educator/exams/" + examDelMatch[1] + "/",
                        ];
                        pruneNavStack((href) => {
                            try {
                                const p = new URL(href, window.location.origin).pathname;
                                return delExamPrefixes.some((pref) => p.indexOf(pref) === 0);
                            } catch (_) {
                                return false;
                            }
                        });
                    }
                    return;
                }
                const testDelMatch =
                    actionPath.match(/^\/docente\/evaluaciones\/(\d+)\/prueba\/(\d+)\/eliminar\/?$/) ||
                    actionPath.match(/^\/educator\/exams\/(\d+)\/test\/(\d+)\/delete\/?$/);
                if (testDelMatch) {
                    const delPrefixes = [
                        "/docente/evaluaciones/" + testDelMatch[1] + "/entregas/" + testDelMatch[2] + "/calificar",
                        "/docente/evaluaciones/" + testDelMatch[1] + "/prueba/",
                        "/educator/exams/" + testDelMatch[1] + "/submissions/" + testDelMatch[2] + "/grade",
                        "/educator/exams/" + testDelMatch[1] + "/test/",
                    ];
                    pruneNavStack((href) => {
                        try {
                            const p = new URL(href, window.location.origin).pathname;
                            return delPrefixes.some((pref) => p.indexOf(pref) === 0);
                        } catch (_) {
                            return false;
                        }
                    });
                }
            } catch (_) { /* ignore */ }
        });

        if (back) back.addEventListener("click", function () {
            const performBack = function (saveResult) {
                stack = readStack();
                if (idx > stack.length - 1) idx = Math.max(0, stack.length - 1);
                if (isEvaluationsTrashHref(window.location.href)) {
                    const evalMonitorHref = buildEvaluationsMonitorHref(window.location.href);
                    if (idx > 0 && isEvaluationsMonitorHref(stack[idx - 1])) {
                        idx -= 1;
                    } else {
                        stack.splice(idx, 0, evalMonitorHref);
                    }
                    const saved = writeStack(stack, idx);
                    stack = saved.stack;
                    idx = saved.idx;
                    navigateToStackHref(stack[idx] || evalMonitorHref);
                    return;
                }
                if (idx > 0) {
                    idx -= 1;
                    const saved = writeStack(stack, idx);
                    stack = saved.stack;
                    idx = saved.idx;
                    if (saveResult && saveResult.ok) {
                        if (typeof window.showLoyolaLoader === "function") window.showLoyolaLoader();
                        window.location.href = stack[idx];
                        return;
                    }
                    navigateToStackHref(stack[idx]);
                    return;
                }
                const parentHref = resolveFallbackParentHref();
                if (parentHref) {
                    stack = [parentHref].concat(stack);
                    idx = 0;
                    const saved = writeStack(stack, idx);
                    stack = saved.stack;
                    idx = saved.idx;
                    if (saveResult && saveResult.ok) {
                        if (typeof window.showLoyolaLoader === "function") window.showLoyolaLoader();
                        window.location.href = parentHref;
                        return;
                    }
                    navigateToStackHref(parentHref);
                }
            };
            if (typeof window.creatorGuardNavigation === "function" && window.creatorGuardNavigation(performBack, { mode: "back" })) {
                return;
            }
            performBack(null);
        });
        if (forward) forward.addEventListener("click", function () {
            const performForward = function (saveResult) {
                stack = readStack();
                if (idx >= stack.length - 1) return;
                idx += 1;
                const saved = writeStack(stack, idx);
                stack = saved.stack;
                idx = saved.idx;
                if (saveResult && saveResult.ok) {
                    if (typeof window.showLoyolaLoader === "function") window.showLoyolaLoader();
                    window.location.href = stack[idx];
                    return;
                }
                navigateToStackHref(stack[idx]);
            };
            if (typeof window.creatorGuardNavigation === "function" && window.creatorGuardNavigation(performForward, { mode: "navigate" })) {
                return;
            }
            performForward(null);
        });
    }

    initPortalNavHistory();

    function normalizeSearchToken(raw) {
        return String(raw || "")
            .toLowerCase()
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .trim();
    }

    function normalizeCedulaDigits(raw) {
        return String(raw || "").replace(/[^0-9a-z]/gi, "").toLowerCase();
    }

    function applyStatsDrilldownFilters(detailsEl) {
        if (!detailsEl) return;
        const activeBtn = detailsEl.querySelector('[data-stats-sec-btn][aria-pressed="true"]');
        const activeSection = activeBtn ? String(activeBtn.getAttribute("data-stats-sec-btn") || "").trim().toUpperCase() : "";
        const searchInput = detailsEl.querySelector("[data-stats-student-search]");
        const rawQuery = searchInput ? String(searchInput.value || "") : "";
        const normQuery = normalizeSearchToken(rawQuery);
        const digitQuery = normalizeCedulaDigits(rawQuery);

        detailsEl.querySelectorAll("[data-stats-outcome-col]").forEach(function (col) {
            const rows = Array.prototype.slice.call(col.querySelectorAll("[data-stats-student-row]"));
            let visibleCount = 0;
            rows.forEach(function (row) {
                const rowSec = String(row.getAttribute("data-student-section") || "").trim().toUpperCase();
                const rowName = normalizeSearchToken(row.getAttribute("data-student-name") || "");
                const rowIdRaw = normalizeSearchToken(row.getAttribute("data-student-id") || "");
                const rowIdCompact = normalizeCedulaDigits(row.getAttribute("data-student-id") || "");
                const secMatch = !activeSection || rowSec === activeSection;
                const textMatch = !normQuery ||
                    rowName.indexOf(normQuery) >= 0 ||
                    rowIdRaw.indexOf(normQuery) >= 0 ||
                    (digitQuery && rowIdCompact.indexOf(digitQuery) >= 0);
                const visible = secMatch && textMatch;
                row.classList.toggle("hidden", !visible);
                if (visible) visibleCount += 1;
            });
            const labelEl = col.querySelector("[data-stats-outcome-label]");
            if (labelEl) {
                const prefix = labelEl.getAttribute("data-stats-outcome-label") || "";
                labelEl.textContent = prefix + " (" + visibleCount + ")";
            }
            const emptyRow = col.querySelector("[data-stats-empty-row]");
            if (emptyRow) {
                emptyRow.classList.toggle("hidden", visibleCount > 0);
                emptyRow.textContent = rows.length > 0 && (activeSection || normQuery)
                    ? "Sin coincidencias"
                    : "Ninguno";
            }
        });
    }

    function initStatsQuestionDrilldown(scopeRoot) {
        const root = scopeRoot || document;
        const containers = root.matches && root.matches("[data-stats-question-breakdown]")
            ? [root]
            : Array.prototype.slice.call(root.querySelectorAll("[data-stats-question-breakdown]"));
        containers.forEach(function (container) {
            if (container.dataset.drilldownBound === "1") return;
            container.dataset.drilldownBound = "1";

            // Enforce single open drill-down at a time across all browsers
            container.addEventListener("toggle", function (event) {
                const target = event.target;
                if (!target || !target.matches || !target.matches("details[data-stats-question-item]")) return;
                if (!target.open) return;
                container.querySelectorAll("details[data-stats-question-item][open]").forEach(function (other) {
                    if (other !== target) {
                        other.open = false;
                    }
                });
            }, true);

            // Section filter pills (active exam sections only, toggleable)
            container.addEventListener("click", function (event) {
                const btn = event.target && event.target.closest ? event.target.closest("[data-stats-sec-btn]") : null;
                if (!btn || !container.contains(btn)) return;
                const detailsEl = btn.closest("details[data-stats-question-item]");
                if (!detailsEl) return;
                const wasActive = btn.getAttribute("aria-pressed") === "true";
                detailsEl.querySelectorAll("[data-stats-sec-btn]").forEach(function (pill) {
                    pill.setAttribute("aria-pressed", (!wasActive && pill === btn) ? "true" : "false");
                });
                applyStatsDrilldownFilters(detailsEl);
            });

            // Live name / cédula filter input
            container.addEventListener("input", function (event) {
                const input = event.target && event.target.closest ? event.target.closest("[data-stats-student-search]") : null;
                if (!input || !container.contains(input)) return;
                const detailsEl = input.closest("details[data-stats-question-item]");
                if (!detailsEl) return;
                applyStatsDrilldownFilters(detailsEl);
            });
        });
    }

    window.initStatsQuestionDrilldown = initStatsQuestionDrilldown;
    initStatsQuestionDrilldown(document);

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
