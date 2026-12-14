(() => {
    document.querySelectorAll("[data-dismiss]").forEach((button) => {
        button.addEventListener("click", () => {
            const alert = button.closest(".alert");
            if (alert) {
                alert.remove();
            }
        });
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

            const originalLabel = button.textContent;
            try {
                await copyText(target.textContent.trim());
                button.textContent = "Copiado";
            } catch (error) {
                button.textContent = "No se pudo copiar";
            }

            window.setTimeout(() => {
                button.textContent = originalLabel;
            }, 1800);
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
        const iconEl = backdrop.querySelector("#loyola-confirm-icon-glyph");
        const cancelBtn = backdrop.querySelector("#loyola-confirm-cancel");
        const acceptBtn = backdrop.querySelector("#loyola-confirm-accept");

        if (titleEl) titleEl.textContent = title;
        if (messageEl) messageEl.textContent = message;
        if (iconEl) {
            iconEl.className = opts.icon || (isDelete ? "fa-solid fa-trash-can" : "fa-solid fa-triangle-exclamation");
        }
        if (cancelBtn) {
            cancelBtn.hidden = false;
            cancelBtn.textContent = cancelLabel;
        }
        if (acceptBtn) acceptBtn.textContent = confirmLabel;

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
        const iconEl = backdrop.querySelector("#loyola-confirm-icon-glyph");
        const cancelBtn = backdrop.querySelector("#loyola-confirm-cancel");
        const acceptBtn = backdrop.querySelector("#loyola-confirm-accept");

        if (titleEl) titleEl.textContent = title;
        if (messageEl) messageEl.textContent = message;
        if (iconEl) {
            iconEl.className = opts.icon || "fa-solid fa-circle-exclamation";
        }
        if (cancelBtn) {
            cancelBtn.hidden = true;
        }
        if (acceptBtn) {
            acceptBtn.textContent = confirmLabel;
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
        if (form.dataset.confirmed === "1") {
            delete form.dataset.confirmed;
            return;
        }

        event.preventDefault();
        const submitter = event.submitter || form.querySelector('button[type="submit"], input[type="submit"]');
        const submitterText = submitter ? (submitter.textContent || submitter.value || "").trim() : "";
        const isDeleteAction = /eliminar|borrar/i.test(`${submitterText} ${form.dataset.confirm || ""}`);

        window.loyolaConfirm({
            title: form.dataset.confirmTitle || (isDeleteAction ? "Confirmar eliminación" : "Confirmar acción"),
            message: form.dataset.confirm,
            confirmLabel: form.dataset.confirmLabel || (isDeleteAction ? "Eliminar" : "Confirmar"),
            cancelLabel: "Cancelar",
            danger: isDeleteAction,
        }).then((confirmed) => {
            if (!confirmed) {
                return;
            }
            form.dataset.confirmed = "1";
            if (typeof form.requestSubmit === "function") {
                form.requestSubmit();
            } else {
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
