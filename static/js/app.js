(() => {
    const AUTO_DISMISS_DEFAULT_MS = 5000;
    const DISMISS_FADE_MS = 260;
    const activeDismissTimers = new Map();
    const activeFadeTimers = new Map();
    const activeCopyTimers = new Map();

    const cancelAutoDismiss = (element) => {
        if (!element) return;
        const timerId = activeDismissTimers.get(element);
        if (timerId !== undefined) {
            window.clearTimeout(timerId);
            activeDismissTimers.delete(element);
        }
        const fadeId = activeFadeTimers.get(element);
        if (fadeId !== undefined) {
            window.clearTimeout(fadeId);
            activeFadeTimers.delete(element);
        }
        element.classList.remove("loyola-alert-dismissing");
    };

    const cleanupEmptyMessageContainer = (container) => {
        if (!container) return;
        if (!container.querySelector(".alert")) {
            container.remove();
        }
    };

    const dismissAlert = (element, onDismiss) => {
        if (!element) return;
        cancelAutoDismiss(element);
        const finalize = () => {
            activeFadeTimers.delete(element);
            if (typeof onDismiss === "function") {
                onDismiss(element);
                return;
            }
            const container = element.closest("[data-messages-container], .messages");
            element.remove();
            cleanupEmptyMessageContainer(container);
        };
        if (element.classList.contains("hidden")) {
            finalize();
            return;
        }
        element.classList.add("loyola-alert-dismissing");
        const fadeTimer = window.setTimeout(finalize, DISMISS_FADE_MS);
        activeFadeTimers.set(element, fadeTimer);
    };

    const scheduleAutoDismiss = (element, delayMs, onDismiss) => {
        if (!element) return;
        cancelAutoDismiss(element);
        const parsedDelay = Number(delayMs);
        const timeoutMs = Number.isFinite(parsedDelay) && parsedDelay > 0 ? parsedDelay : AUTO_DISMISS_DEFAULT_MS;
        const timerId = window.setTimeout(() => {
            activeDismissTimers.delete(element);
            dismissAlert(element, onDismiss);
        }, timeoutMs);
        activeDismissTimers.set(element, timerId);
    };

    const clearAllNotificationTimers = () => {
        activeDismissTimers.forEach((timerId) => window.clearTimeout(timerId));
        activeDismissTimers.clear();
        activeFadeTimers.forEach((timerId) => window.clearTimeout(timerId));
        activeFadeTimers.clear();
        activeCopyTimers.forEach((timerId) => window.clearTimeout(timerId));
        activeCopyTimers.clear();
    };

    window.loyolaScheduleAutoDismiss = scheduleAutoDismiss;
    window.loyolaCancelAutoDismiss = cancelAutoDismiss;
    window.loyolaDismissAlert = dismissAlert;

    window.addEventListener("pagehide", clearAllNotificationTimers);
    window.addEventListener("beforeunload", clearAllNotificationTimers);

    document.querySelectorAll("[data-dismiss]").forEach((button) => {
        button.addEventListener("click", () => {
            const alert = button.closest(".alert, [data-auto-dismiss]");
            if (alert) {
                dismissAlert(alert);
            }
        });
    });

    document.querySelectorAll(".alert[data-auto-dismiss], [data-auto-dismiss]").forEach((banner) => {
        if (banner.classList.contains("hidden")) {
            return;
        }
        const delayAttr = banner.getAttribute("data-auto-dismiss");
        const delayMs = delayAttr ? parseInt(delayAttr, 10) : AUTO_DISMISS_DEFAULT_MS;
        scheduleAutoDismiss(banner, delayMs);
    });

    document.querySelectorAll(".alert").forEach((banner) => {
        if (banner.hasAttribute("data-auto-dismiss") || banner.classList.contains("hidden")) {
            return;
        }
        if (banner.querySelector("[data-dismiss]")) {
            scheduleAutoDismiss(banner, AUTO_DISMISS_DEFAULT_MS);
        }
    });

    const copyText = async (text) => {
        if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(text);
            return;
        }

        const textarea = document.createElement("textarea");
        textarea.value = text;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        document.execCommand("copy");
        textarea.remove();
    };

    document.querySelectorAll("[data-copy-target]").forEach((button) => {
        button.addEventListener("click", async () => {
            const target = document.getElementById(button.dataset.copyTarget);
            if (!target) {
                return;
            }

            const existingTimer = activeCopyTimers.get(button);
            if (existingTimer !== undefined) {
                window.clearTimeout(existingTimer);
                activeCopyTimers.delete(button);
            }

            if (!button.dataset.copyOriginalHtml) {
                button.dataset.copyOriginalHtml = button.innerHTML;
            }
            try {
                const rawCopy = typeof target.value === "string" && target.value.trim()
                    ? target.value.trim()
                    : (target.textContent || "").trim();
                await copyText(rawCopy);
                button.innerHTML = '<i class="fa-solid fa-check text-[11px]" aria-hidden="true"></i> Copiado';
            } catch (error) {
                button.textContent = "No se pudo copiar";
            }

            const restoreTimer = window.setTimeout(() => {
                if (button.dataset.copyOriginalHtml) {
                    button.innerHTML = button.dataset.copyOriginalHtml;
                }
                activeCopyTimers.delete(button);
            }, 1800);
            activeCopyTimers.set(button, restoreTimer);
        });
    });

    const ensureConfirmModal = () => {
        let backdrop = document.getElementById("loyola-confirm-modal");
        if (backdrop) {
            return backdrop;
        }
        backdrop = document.createElement("div");
        backdrop.id = "loyola-confirm-modal";
        backdrop.className = "loyola-confirm-backdrop";
        backdrop.hidden = true;
        backdrop.setAttribute("role", "dialog");
        backdrop.setAttribute("aria-modal", "true");
        backdrop.setAttribute("aria-labelledby", "loyola-confirm-title");
        backdrop.setAttribute("aria-describedby", "loyola-confirm-message");
        backdrop.innerHTML =
            '<div class="loyola-confirm-dialog modal-animate" role="document">' +
                '<div class="loyola-confirm-body">' +
                    '<div class="loyola-confirm-icon" aria-hidden="true">' +
                        '<i id="loyola-confirm-icon-glyph" class="fa-solid fa-trash-can"></i>' +
                    "</div>" +
                    '<div class="loyola-confirm-copy">' +
                        '<h3 id="loyola-confirm-title" class="loyola-confirm-title">Confirmar eliminación</h3>' +
                        '<p id="loyola-confirm-message" class="loyola-confirm-message"></p>' +
                    "</div>" +
                "</div>" +
                '<div class="loyola-confirm-actions">' +
                    '<button type="button" id="loyola-confirm-cancel" class="loyola-confirm-btn loyola-confirm-btn-cancel">Cancelar</button>' +
                    '<button type="button" id="loyola-confirm-accept" class="loyola-confirm-btn loyola-confirm-btn-danger">Eliminar</button>' +
                "</div>" +
            "</div>";
        document.body.appendChild(backdrop);
        return backdrop;
    };

    let activeConfirmResolve = null;
    let activeConfirmPreviousFocus = null;

    const closeConfirmModal = (confirmed) => {
        const backdrop = document.getElementById("loyola-confirm-modal");
        if (backdrop) {
            backdrop.hidden = true;
            backdrop.classList.remove("is-open");
        }
        const resolve = activeConfirmResolve;
        const previousFocus = activeConfirmPreviousFocus;
        activeConfirmResolve = null;
        activeConfirmPreviousFocus = null;
        if (previousFocus && typeof previousFocus.focus === "function") {
            try {
                previousFocus.focus();
            } catch (_) {
                /* ignore */
            }
        }
        if (typeof resolve === "function") {
            resolve(Boolean(confirmed));
        }
    };

    const bindConfirmModalOnce = (backdrop) => {
        if (backdrop.dataset.bound === "1") {
            return;
        }
        backdrop.dataset.bound = "1";

        const cancelBtn = backdrop.querySelector("#loyola-confirm-cancel");
        const acceptBtn = backdrop.querySelector("#loyola-confirm-accept");

        if (cancelBtn) {
            cancelBtn.addEventListener("click", () => closeConfirmModal(false));
        }
        if (acceptBtn) {
            acceptBtn.addEventListener("click", () => closeConfirmModal(true));
        }
        backdrop.addEventListener("click", (event) => {
            if (event.target === backdrop) {
                closeConfirmModal(false);
            }
        });
        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && !backdrop.hidden) {
                event.preventDefault();
                closeConfirmModal(false);
            }
        });
    };

    window.loyolaConfirm = (options) => {
        const opts = typeof options === "string" ? { message: options } : (options || {});
        const message = opts.message || "¿Confirmas que deseas continuar con esta acción?";
        const isDelete =
            opts.danger !== undefined
                ? Boolean(opts.danger)
                : /eliminar|borrar/i.test(`${opts.title || ""} ${message} ${opts.confirmLabel || ""}`);

        const title = opts.title || (isDelete ? "Confirmar eliminación" : "Confirmar acción");
        const confirmLabel = opts.confirmLabel || (isDelete ? "Eliminar" : "Confirmar");
        const cancelLabel = opts.cancelLabel || "Cancelar";

        if (activeConfirmResolve) {
            closeConfirmModal(false);
        }

        const backdrop = ensureConfirmModal();
        bindConfirmModalOnce(backdrop);

        const titleEl = backdrop.querySelector("#loyola-confirm-title");
        const messageEl = backdrop.querySelector("#loyola-confirm-message");
        const iconWrapEl = backdrop.querySelector(".loyola-confirm-icon");
        const iconEl = backdrop.querySelector("#loyola-confirm-icon-glyph");
        const cancelBtn = backdrop.querySelector("#loyola-confirm-cancel");
        const acceptBtn = backdrop.querySelector("#loyola-confirm-accept");

        if (titleEl) titleEl.textContent = title;
        if (messageEl) messageEl.textContent = message;
        if (iconWrapEl) {
            iconWrapEl.classList.toggle("loyola-confirm-icon-neutral", !isDelete);
        }
        if (iconEl) {
            iconEl.className = opts.icon || (isDelete ? "fa-solid fa-trash-can" : "fa-solid fa-triangle-exclamation");
        }
        if (cancelBtn) {
            cancelBtn.hidden = false;
            cancelBtn.textContent = cancelLabel;
        }
        if (acceptBtn) {
            acceptBtn.textContent = confirmLabel;
            acceptBtn.classList.toggle("loyola-confirm-btn-danger", isDelete);
            acceptBtn.classList.toggle("loyola-confirm-btn-primary", !isDelete);
        }

        activeConfirmPreviousFocus = document.activeElement;
        backdrop.hidden = false;
        backdrop.classList.add("is-open");

        if (cancelBtn) {
            window.requestAnimationFrame(() => cancelBtn.focus());
        }

        return new Promise((resolve) => {
            activeConfirmResolve = resolve;
        });
    };

    window.loyolaAlert = (options) => {
        const opts = typeof options === "string" ? { message: options } : (options || {});
        const message = opts.message || "";
        const title = opts.title || "Aviso";
        const confirmLabel = opts.confirmLabel || "Entendido";

        if (activeConfirmResolve) {
            closeConfirmModal(false);
        }

        const backdrop = ensureConfirmModal();
        bindConfirmModalOnce(backdrop);

        const titleEl = backdrop.querySelector("#loyola-confirm-title");
        const messageEl = backdrop.querySelector("#loyola-confirm-message");
        const iconWrapEl = backdrop.querySelector(".loyola-confirm-icon");
        const iconEl = backdrop.querySelector("#loyola-confirm-icon-glyph");
        const cancelBtn = backdrop.querySelector("#loyola-confirm-cancel");
        const acceptBtn = backdrop.querySelector("#loyola-confirm-accept");

        if (titleEl) titleEl.textContent = title;
        if (messageEl) messageEl.textContent = message;
        if (iconWrapEl) {
            iconWrapEl.classList.remove("loyola-confirm-icon-neutral");
        }
        if (iconEl) {
            iconEl.className = opts.icon || "fa-solid fa-circle-exclamation";
        }
        if (cancelBtn) {
            cancelBtn.hidden = true;
        }
        if (acceptBtn) {
            acceptBtn.textContent = confirmLabel;
            acceptBtn.classList.add("loyola-confirm-btn-danger");
            acceptBtn.classList.remove("loyola-confirm-btn-primary");
        }

        activeConfirmPreviousFocus = document.activeElement;
        backdrop.hidden = false;
        backdrop.classList.add("is-open");

        if (acceptBtn) {
            window.requestAnimationFrame(() => acceptBtn.focus());
        }

        return new Promise((resolve) => {
            activeConfirmResolve = resolve;
        });
    };

    document.addEventListener("submit", (event) => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || !form.matches("form[data-confirm]")) {
            return;
        }
        if (form.dataset.submitting === "1") {
            event.preventDefault();
            return;
        }
        if (form.dataset.confirmed === "1") {
            delete form.dataset.confirmed;
            form.dataset.submitting = "1";
            form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                btn.disabled = true;
                btn.setAttribute("aria-disabled", "true");
            });
            return;
        }

        event.preventDefault();
        const submitter = event.submitter || form.querySelector('button[type="submit"], input[type="submit"]');
        const submitterText = submitter ? (submitter.textContent || submitter.value || "").trim() : "";
        const rawDanger = (form.dataset.confirmDanger || "").trim().toLowerCase();
        const isDeleteAction =
            rawDanger === "false"
                ? false
                : rawDanger === "true"
                    ? true
                    : /eliminar|borrar|papelera/i.test(`${submitterText} ${form.dataset.confirm || ""}`);

        window.loyolaConfirm({
            title: form.dataset.confirmTitle || (isDeleteAction ? "Confirmar eliminación" : "Confirmar acción"),
            message: form.dataset.confirm,
            confirmLabel: form.dataset.confirmLabel || (isDeleteAction ? "Eliminar" : "Confirmar"),
            cancelLabel: "Cancelar",
            danger: isDeleteAction,
            icon: form.dataset.confirmIcon || undefined,
        }).then((confirmed) => {
            if (!confirmed || form.dataset.submitting === "1") {
                return;
            }
            if (isDeleteAction && typeof window.creatorCancelPendingSavesForExam === "function") {
                let deletedId = "";
                try {
                    const actionPath = new URL(form.action || "", window.location.origin).pathname;
                    const match =
                        actionPath.match(/^\/docente\/evaluaciones\/(\d+)\/(?:eliminar|depurar)\/?$/) ||
                        actionPath.match(/^\/educator\/exams\/(\d+)\/(?:delete|purge)\/?$/);
                    if (match) deletedId = match[1];
                } catch (_) { /* ignore */ }
                window.creatorCancelPendingSavesForExam(deletedId || null);
            }
            form.dataset.confirmed = "1";
            if (typeof form.requestSubmit === "function") {
                form.requestSubmit();
            } else {
                form.dataset.submitting = "1";
                form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                    btn.disabled = true;
                    btn.setAttribute("aria-disabled", "true");
                });
                if (typeof window.showLoyolaLoader === "function") {
                    window.showLoyolaLoader();
                }
                form.submit();
            }
        });
    });

    let loaderFailsafeTimer = null;
    window.showLoyolaLoader = () => {
        const loader = document.getElementById("loyola-page-loader");
        if (!loader) return;
        loader.classList.remove("is-hidden");
        window.clearTimeout(loaderFailsafeTimer);
        loaderFailsafeTimer = window.setTimeout(() => {
            loader.classList.add("is-hidden");
        }, 6000);
    };
    window.hideLoyolaLoader = () => {
        const loader = document.getElementById("loyola-page-loader");
        if (loader) loader.classList.add("is-hidden");
        window.clearTimeout(loaderFailsafeTimer);
    };

    window.addEventListener("pageshow", () => {
        window.hideLoyolaLoader();
        document.querySelectorAll('form[data-submitting="1"], form[data-delete-submitted="1"]').forEach((form) => {
            delete form.dataset.submitting;
            delete form.dataset.deleteSubmitted;
            form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((btn) => {
                btn.disabled = false;
                btn.removeAttribute("aria-disabled");
            });
        });
    });

    document.addEventListener("click", (event) => {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }
        const anchor = event.target && event.target.closest ? event.target.closest("a[href]") : null;
        if (!anchor) return;
        const rawHref = (anchor.getAttribute("href") || "").trim();
        if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("javascript:") || rawHref.startsWith("mailto:") || rawHref.startsWith("tel:")) {
            return;
        }
        if (anchor.hasAttribute("download") || (anchor.target && anchor.target !== "_self")) {
            return;
        }
        try {
            const targetUrl = new URL(anchor.href, window.location.origin);
            if (targetUrl.origin !== window.location.origin) return;
            if (targetUrl.pathname === window.location.pathname && targetUrl.search === window.location.search && targetUrl.hash) {
                return;
            }
            window.showLoyolaLoader();
        } catch (_) {
            /* ignore */
        }
    });

    document.addEventListener("submit", (event) => {
        if (event.defaultPrevented) return;
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        if (form.id === "exam-form" || form.hasAttribute("data-no-loader")) return;
        if (form.target && form.target !== "_self") return;
        window.showLoyolaLoader();
    });
})();
