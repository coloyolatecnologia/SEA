(function () {
    "use strict";

    function normalizeSearch(value) {
        return String(value || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase()
            .trim();
    }

    function initGradingQueue() {
        const panel = document.getElementById("grading-submissions-queue");
        if (!panel || panel.dataset.queueBound === "true") {
            return;
        }
        panel.dataset.queueBound = "true";

        const filterButtons = Array.prototype.slice.call(
            panel.querySelectorAll("[data-queue-filter]")
        );
        const searchInput = document.getElementById("grading-queue-search");
        const clearBtn = document.getElementById("grading-queue-search-clear");
        const listEl = document.getElementById("grading-queue-list");
        const emptyEl = document.getElementById("grading-queue-empty");
        const resetBtn = document.getElementById("grading-queue-reset-btn");
        const countEl = document.getElementById("grading-queue-visible-count");
        const examSwitcher = document.getElementById("grading-exam-switcher");
        const items = listEl
            ? Array.prototype.slice.call(listEl.querySelectorAll("[data-queue-item]"))
            : [];

        const totalCount = items.length;
        const isTestQueue = panel.dataset.isTestQueue === "true";
        let activeStatus = (panel.dataset.initialStatus || "all").toLowerCase();
        if (activeStatus !== "pending" && activeStatus !== "graded") {
            activeStatus = "all";
        }
        let searchQuery = searchInput ? String(searchInput.value || "") : "";

        function buildFilteredHref(baseHref) {
            try {
                const url = new URL(baseHref, window.location.origin);
                if (activeStatus && activeStatus !== "all") {
                    url.searchParams.set("status", activeStatus);
                } else {
                    url.searchParams.delete("status");
                }
                const trimmedQ = searchQuery.trim();
                if (trimmedQ) {
                    url.searchParams.set("q", trimmedQ);
                } else {
                    url.searchParams.delete("q");
                }
                return url.pathname + url.search + url.hash;
            } catch (_) {
                return baseHref;
            }
        }

        function syncFilterButtons() {
            filterButtons.forEach(function (btn) {
                const key = (btn.getAttribute("data-queue-filter") || "all").toLowerCase();
                const selected = key === activeStatus;
                btn.setAttribute("aria-selected", selected ? "true" : "false");
                btn.classList.toggle("is-selected", selected);
            });
        }

        function applyFilters() {
            const needle = normalizeSearch(searchQuery);
            const digitsNeedle = needle.replace(/[^0-9]/g, "");
            let visible = 0;

            items.forEach(function (item) {
                const itemStatus = (item.getAttribute("data-status") || "").toLowerCase();
                const statusMatch = activeStatus === "all" || itemStatus === activeStatus;

                let queryMatch = true;
                if (needle) {
                    const haystack = normalizeSearch(
                        item.getAttribute("data-search") || item.textContent || ""
                    );
                    queryMatch = haystack.indexOf(needle) !== -1;
                    if (!queryMatch && digitsNeedle.length >= 2) {
                        const haystackDigits = haystack.replace(/[^0-9]/g, "");
                        queryMatch = haystackDigits.indexOf(digitsNeedle) !== -1;
                    }
                }

                const show = statusMatch && queryMatch;
                item.classList.toggle("hidden", !show);
                if (show) {
                    visible += 1;
                }

                const baseHref = item.getAttribute("data-base-href") || item.getAttribute("href") || "";
                if (baseHref) {
                    item.setAttribute("href", buildFilteredHref(baseHref));
                }
            });

            if (countEl) {
                if (visible === totalCount) {
                    const unit = isTestQueue
                        ? (totalCount === 1 ? "prueba" : "pruebas")
                        : (totalCount === 1 ? "entrega" : "entregas");
                    countEl.textContent = totalCount + " " + unit;
                } else {
                    countEl.textContent = visible + " / " + totalCount;
                }
            }
            if (emptyEl) {
                emptyEl.classList.toggle("hidden", visible > 0);
            }
            if (clearBtn) {
                clearBtn.classList.toggle("hidden", !searchQuery.trim());
            }
            syncFilterButtons();
        }

        filterButtons.forEach(function (btn) {
            btn.addEventListener("click", function () {
                activeStatus = (btn.getAttribute("data-queue-filter") || "all").toLowerCase();
                applyFilters();
            });
        });

        if (searchInput) {
            searchInput.addEventListener("input", function () {
                searchQuery = searchInput.value || "";
                applyFilters();
            });
            searchInput.addEventListener("keydown", function (evt) {
                if (evt.key === "Escape" && searchInput.value) {
                    evt.preventDefault();
                    searchInput.value = "";
                    searchQuery = "";
                    applyFilters();
                }
            });
        }

        if (clearBtn && searchInput) {
            clearBtn.addEventListener("click", function () {
                searchInput.value = "";
                searchQuery = "";
                applyFilters();
                try {
                    searchInput.focus();
                } catch (_) {}
            });
        }

        if (resetBtn) {
            resetBtn.addEventListener("click", function () {
                activeStatus = "all";
                searchQuery = "";
                if (searchInput) {
                    searchInput.value = "";
                }
                applyFilters();
            });
        }

        if (examSwitcher) {
            examSwitcher.addEventListener("change", function () {
                const targetUrl = String(examSwitcher.value || "").trim();
                if (!targetUrl) {
                    return;
                }
                if (typeof window.showLoyolaLoader === "function") {
                    window.showLoyolaLoader();
                }
                window.location.assign(targetUrl);
            });
        }

        applyFilters();

        const selectedItem = listEl
            ? listEl.querySelector('[data-selected-student="true"]:not(.hidden)')
            : null;
        if (selectedItem && typeof selectedItem.scrollIntoView === "function") {
            try {
                selectedItem.scrollIntoView({ block: "nearest" });
            } catch (_) {}
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initGradingQueue);
    } else {
        initGradingQueue();
    }
})();
