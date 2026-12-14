(function () {
    "use strict";

    const MONITOR_POLL_INTERVAL_MS = 30000;
    const ELAPSED_TICK_INTERVAL_MS = 1000;

    const monitorPanel = document.querySelector('[data-eval-panel="monitor"]');
    const monitorUrl = monitorPanel && monitorPanel.dataset.monitorUrl;
    const activeBody = monitorPanel && monitorPanel.querySelector("[data-monitor-active-body]");
    const doneBody = monitorPanel && monitorPanel.querySelector("[data-monitor-done-body]");
    const legacyBody = monitorPanel && monitorPanel.querySelector("[data-monitor-body]");
    const activeEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-active-empty]");
    const doneEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-done-empty]");
    const listBody = document.querySelector("[data-list-submissions-body]");

    let activeTab = "list";
    let monitorLoading = false;
    let monitorPollTimer = null;
    let elapsedTickTimer = null;
    let monitorAbortController = null;

    function pad(n) {
        return String(n).padStart(2, "0");
    }

    function formatElapsed(totalSeconds) {
        const s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const sec = s % 60;
        return h > 0 ? (h + ":" + pad(m) + ":" + pad(sec)) : (pad(m) + ":" + pad(sec));
    }

    function formatDateTime(value) {
        if (!value) return "—";
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return String(value);
        return d.toLocaleString(undefined, {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
        });
    }

    function formatShortDateTime(value) {
        if (!value) return "—";
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return String(value);
        return d.toLocaleString(undefined, {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
        });
    }

    function formatTime(value) {
        if (!value) return "—";
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return String(value);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function setText(el, value) {
        const next = value == null ? "" : String(value);
        if (el && el.textContent !== next) {
            el.textContent = next;
        }
    }

    function captureScrollPositions(containers) {
        return containers
            .filter(Boolean)
            .map((el) => ({ el, top: el.scrollTop, left: el.scrollLeft }));
    }

    function restoreScrollPositions(snapshots) {
        snapshots.forEach((snap) => {
            if (!snap || !snap.el) return;
            if (snap.el.scrollTop !== snap.top) snap.el.scrollTop = snap.top;
            if (snap.el.scrollLeft !== snap.left) snap.el.scrollLeft = snap.left;
        });
    }

    function ensureCells(row, count, classes) {
        if (row.children.length !== count) {
            row.innerHTML = "";
            for (let i = 0; i < count; i += 1) {
                const td = document.createElement("td");
                if (classes[i]) td.className = classes[i];
                row.appendChild(td);
            }
        }
        return row.children;
    }

    function syncOrderedRows(body, rows, keyAttr, buildRow) {
        if (!body) return;
        const existingMap = new Map();
        Array.from(body.querySelectorAll("[" + keyAttr + "]")).forEach((row) => {
            existingMap.set(row.getAttribute(keyAttr), row);
        });

        const desired = [];
        rows.forEach((submission) => {
            const key = "sub-" + submission.id;
            let row = existingMap.get(key);
            if (!row) {
                row = document.createElement("tr");
                row.setAttribute(keyAttr, key);
            }
            buildRow(row, submission);
            desired.push(row);
            existingMap.delete(key);
        });

        existingMap.forEach((staleRow) => staleRow.remove());

        // Remove any non-keyed placeholder rows when real rows exist
        if (desired.length > 0) {
            Array.from(body.children).forEach((child) => {
                if (!child.hasAttribute(keyAttr)) child.remove();
            });
        }

        // Reconcile order in place without moving nodes that are already positioned correctly
        desired.forEach((row, index) => {
            const currentAtIndex = body.children[index];
            if (currentAtIndex !== row) {
                body.insertBefore(row, currentAtIndex || null);
            }
        });
    }

    function updateActiveRow(row, submission) {
        const cells = ensureCells(row, 6, [
            "px-5 py-3 font-bold text-neutral-900",
            "px-5 py-3 text-neutral-600",
            "px-5 py-3 text-neutral-500",
            "px-5 py-3 text-neutral-700 font-semibold",
            "px-5 py-3 text-neutral-700 font-semibold",
            "px-5 py-3 text-neutral-500",
        ]);
        setText(cells[0], submission.student || "");
        setText(cells[1], submission.id_number || "—");
        setText(cells[2], formatDateTime(submission.started_at));
        cells[3].dataset.monitorElapsed = "1";
        cells[3].dataset.startedAt = submission.started_at || "";
        setText(cells[3], formatElapsed(submission.elapsed_seconds));

        const total = Number(submission.total_questions || 0);
        const answered = Number(submission.answered_count || 0);
        setText(cells[4], total > 0 ? (answered + " / " + total) : String(answered));
        setText(cells[5], formatTime(submission.last_activity_at));
    }

    function updateDoneRow(row, submission) {
        const cells = ensureCells(row, 6, [
            "px-5 py-3 font-bold text-neutral-900",
            "px-5 py-3 text-neutral-600",
            "px-5 py-3 text-neutral-700 font-semibold",
            "px-5 py-3 text-neutral-500",
            "px-5 py-3 text-neutral-500",
            "px-5 py-3",
        ]);
        setText(cells[0], submission.student || "");
        setText(cells[1], submission.id_number || "—");
        setText(
            cells[2],
            (submission.status_label || submission.status || "") + (submission.is_late ? " · Tardío" : "")
        );
        setText(cells[3], formatDateTime(submission.submitted_at));
        setText(cells[4], formatTime(submission.last_activity_at));

        const actionCell = cells[5];
        const desiredState = submission.ready_to_grade && submission.grade_url
            ? "grade:" + submission.grade_url
            : (submission.status === "graded" && submission.grade_url ? "view:" + submission.grade_url : "none");
        if (actionCell.dataset.actionState !== desiredState) {
            actionCell.dataset.actionState = desiredState;
            actionCell.innerHTML = "";
            if (submission.ready_to_grade && submission.grade_url) {
                const link = document.createElement("a");
                link.href = submission.grade_url;
                link.className = "text-loyola font-bold underline";
                link.textContent = "Calificar";
                actionCell.appendChild(link);
            } else if (submission.status === "graded" && submission.grade_url) {
                const link = document.createElement("a");
                link.href = submission.grade_url;
                link.className = "text-neutral-700 font-bold underline";
                link.textContent = "Ver";
                actionCell.appendChild(link);
            } else {
                const dash = document.createElement("span");
                dash.className = "text-neutral-400";
                dash.textContent = "—";
                actionCell.appendChild(dash);
            }
        }
    }

    function updateListRow(row, submission) {
        row.className = "hover:bg-neutral-50/70";
        const cells = ensureCells(row, 6, [
            "px-4 py-2.5 truncate",
            "px-3 py-2.5",
            "px-3 py-2.5 text-neutral-500 whitespace-nowrap",
            "px-3 py-2.5 text-neutral-500 whitespace-nowrap",
            "px-3 py-2.5 font-bold text-neutral-800 whitespace-nowrap",
            "px-4 py-2.5 text-right whitespace-nowrap",
        ]);

        const metaText = [
            submission.id_number || "",
            [submission.grade || "", submission.section || ""].filter(Boolean).join("-"),
        ].filter(Boolean).join(" · ");
        const studentSig = (submission.student || "") + "|" + metaText;
        if (cells[0].dataset.sig !== studentSig) {
            cells[0].dataset.sig = studentSig;
            cells[0].innerHTML = "";
            const strong = document.createElement("strong");
            strong.className = "text-neutral-900 block truncate";
            strong.textContent = submission.student || "";
            const sub = document.createElement("span");
            sub.className = "block text-[10px] text-neutral-500 truncate";
            sub.textContent = metaText;
            cells[0].append(strong, sub);
        }

        const statusSig = (submission.status_label || "") + "|" + (submission.is_late ? "1" : "0");
        if (cells[1].dataset.sig !== statusSig) {
            cells[1].dataset.sig = statusSig;
            cells[1].innerHTML = "";
            const badge = document.createElement("span");
            badge.className = "bg-neutral-100 text-neutral-700 border border-neutral-200 px-2.5 py-0.5 rounded-full font-semibold text-[10px]";
            badge.textContent = submission.status_label || submission.status || "";
            cells[1].appendChild(badge);
            if (submission.is_late) {
                const late = document.createElement("span");
                late.className = "block mt-1 text-[10px] font-bold text-loyola";
                late.textContent = "Tardío";
                cells[1].appendChild(late);
            }
        }

        setText(cells[2], formatShortDateTime(submission.started_at));
        setText(cells[3], submission.submitted_at ? formatShortDateTime(submission.submitted_at) : "—");

        const scoreSig = submission.final_score != null ? ("score:" + submission.final_score) : "pending";
        if (cells[4].dataset.sig !== scoreSig) {
            cells[4].dataset.sig = scoreSig;
            cells[4].innerHTML = "";
            if (submission.final_score != null) {
                cells[4].textContent = submission.final_score + " / 20";
            } else {
                const pill = document.createElement("span");
                pill.className = "loyola-status-pill loyola-status-pill-pending inline-flex items-center rounded-full bg-loyola text-white px-2.5 py-0.5 text-[10px] font-bold";
                pill.textContent = "Pendiente";
                cells[4].appendChild(pill);
            }
        }

        const actSig = submission.status + "|" + (submission.grade_url || "");
        if (cells[5].dataset.sig !== actSig) {
            cells[5].dataset.sig = actSig;
            cells[5].innerHTML = "";
            if (submission.status === "in_progress") {
                const span = document.createElement("span");
                span.className = "text-neutral-400";
                span.textContent = "En curso";
                cells[5].appendChild(span);
            } else if (submission.grade_url) {
                const link = document.createElement("a");
                link.className = "text-loyola font-bold underline";
                link.href = submission.grade_url;
                link.textContent = submission.status === "graded" ? "Revisar nota" : "Calificar";
                cells[5].appendChild(link);
            } else {
                cells[5].textContent = "—";
            }
        }
    }

    function renderLegacy(payload) {
        if (!legacyBody || !payload || !Array.isArray(payload.submissions)) return;
        legacyBody.innerHTML = "";
        payload.submissions.forEach((submission) => {
            const tr = document.createElement("tr");
            const studentCell = document.createElement("td");
            studentCell.className = "px-5 py-3 font-bold text-neutral-900";
            studentCell.textContent = submission.student || "";
            const idLine = document.createElement("span");
            idLine.className = "block text-[10px] font-medium text-neutral-500";
            idLine.textContent = submission.id_number || "";
            studentCell.appendChild(idLine);
            const statusCell = document.createElement("td");
            statusCell.className = "px-5 py-3 text-neutral-700 font-semibold";
            statusCell.textContent =
                (submission.status_label || submission.status || "") + (submission.is_late ? " · Tardío" : "");
            const activityCell = document.createElement("td");
            activityCell.className = "px-5 py-3 text-neutral-500";
            activityCell.textContent = submission.last_activity_at ? formatDateTime(submission.last_activity_at) : "—";
            const actionCell = document.createElement("td");
            actionCell.className = "px-5 py-3";
            if (submission.ready_to_grade && submission.grade_url) {
                const link = document.createElement("a");
                link.href = submission.grade_url;
                link.className = "text-loyola font-bold underline";
                link.textContent = "Calificar";
                actionCell.appendChild(link);
            } else {
                actionCell.textContent = "—";
            }
            tr.append(studentCell, statusCell, activityCell, actionCell);
            legacyBody.appendChild(tr);
        });
        if (!payload.submissions.length) {
            const tr = document.createElement("tr");
            const td = document.createElement("td");
            td.colSpan = 4;
            td.className = "px-5 py-8 text-center text-neutral-500";
            td.textContent = "Sin actividad.";
            tr.appendChild(td);
            legacyBody.appendChild(tr);
        }
    }

    function renderMonitor(payload) {
        if (!payload) return;
        const submissions = Array.isArray(payload.submissions) ? payload.submissions : [];
        const scrollTargets = [
            document.getElementById("main-content"),
            activeBody && activeBody.closest(".overflow-x-auto"),
            doneBody && doneBody.closest(".overflow-x-auto"),
            listBody && listBody.closest(".loyola-roster-scroll"),
        ];
        const scrollSnapshots = captureScrollPositions(scrollTargets);

        document.querySelectorAll("[data-monitor-count]").forEach((element) => {
            const count = payload.counts && payload.counts[element.dataset.monitorCount];
            if (count !== undefined) setText(element, count);
        });

        const updated = monitorPanel && monitorPanel.querySelector("[data-monitor-updated]");
        if (updated && payload.updated_at) {
            const date = new Date(payload.updated_at);
            setText(updated, Number.isNaN(date.getTime()) ? payload.updated_at : date.toLocaleTimeString());
        }

        if (activeBody && doneBody) {
            const active = submissions.filter((s) => s.status === "in_progress");
            const done = submissions.filter((s) => s.status !== "in_progress");
            syncOrderedRows(activeBody, active, "data-monitor-row", updateActiveRow);
            syncOrderedRows(doneBody, done, "data-monitor-row", updateDoneRow);
            if (activeEmpty) activeEmpty.classList.toggle("hidden", active.length > 0);
            if (doneEmpty) doneEmpty.classList.toggle("hidden", done.length > 0);
        } else {
            renderLegacy(payload);
        }

        if (listBody) {
            syncOrderedRows(listBody, submissions, "data-list-row", updateListRow);
            if (!submissions.length && !listBody.children.length) {
                const tr = document.createElement("tr");
                const td = document.createElement("td");
                td.colSpan = 6;
                td.className = "px-4 py-8 text-center text-neutral-500";
                td.textContent = "Ningún estudiante ha iniciado esta evaluación.";
                tr.appendChild(td);
                listBody.appendChild(tr);
            }
        }

        restoreScrollPositions(scrollSnapshots);
    }

    function tickElapsed() {
        if (!monitorPanel || monitorPanel.classList.contains("hidden")) return;
        const now = Date.now();
        monitorPanel.querySelectorAll("[data-monitor-elapsed][data-started-at]").forEach((el) => {
            const started = new Date(el.dataset.startedAt).getTime();
            if (Number.isNaN(started)) return;
            setText(el, formatElapsed((now - started) / 1000));
        });
    }

    async function loadMonitor() {
        if (!monitorUrl || monitorLoading || !monitorPanel || monitorPanel.classList.contains("hidden")) {
            return;
        }
        monitorLoading = true;
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        monitorAbortController = controller;
        try {
            const response = await fetch(monitorUrl, {
                headers: { Accept: "application/json" },
                credentials: "same-origin",
                cache: "no-store",
                signal: controller ? controller.signal : undefined,
            });
            if (response.ok && activeTab === "monitor" && !monitorPanel.classList.contains("hidden")) {
                renderMonitor(await response.json());
            }
        } catch (error) {
            // keep last rendered state cleanly (including on AbortError)
        } finally {
            if (monitorAbortController === controller) {
                monitorAbortController = null;
            }
            monitorLoading = false;
        }
    }

    function stopMonitorPolling() {
        if (monitorPollTimer !== null) {
            window.clearInterval(monitorPollTimer);
            monitorPollTimer = null;
        }
        if (elapsedTickTimer !== null) {
            window.clearInterval(elapsedTickTimer);
            elapsedTickTimer = null;
        }
        if (monitorAbortController) {
            try {
                monitorAbortController.abort();
            } catch (_) {
                /* noop */
            }
            monitorAbortController = null;
        }
        monitorLoading = false;
    }

    function startMonitorPolling() {
        stopMonitorPolling();
        if (!monitorUrl || !monitorPanel || monitorPanel.classList.contains("hidden") || document.hidden) {
            return;
        }
        tickElapsed();
        loadMonitor();
        monitorPollTimer = window.setInterval(loadMonitor, MONITOR_POLL_INTERVAL_MS);
        elapsedTickTimer = window.setInterval(tickElapsed, ELAPSED_TICK_INTERVAL_MS);
    }

    function switchTab(tab) {
        activeTab = tab;
        document.querySelectorAll("[data-eval-panel]").forEach((panel) => {
            panel.classList.toggle("hidden", panel.dataset.evalPanel !== tab);
        });
        document.querySelectorAll("[data-eval-tab]").forEach((button) => {
            const active = button.dataset.evalTab === tab;
            const spanClass = button.dataset.evalTab === "roster" ? "col-span-2 " : "";
            button.className = active
                ? spanClass + "text-xs font-bold px-3.5 py-2.5 rounded-lg bg-charcoal text-white text-left"
                : spanClass + "text-xs font-bold px-3.5 py-2.5 rounded-lg bg-white border border-neutral-300 text-neutral-800 hover:bg-neutral-50 text-left";
        });
        if (tab === "monitor") {
            startMonitorPolling();
        } else {
            stopMonitorPolling();
        }
    }

    document.querySelectorAll("[data-eval-tab]").forEach((button) => {
        button.addEventListener("click", () => switchTab(button.dataset.evalTab));
    });

    if (monitorUrl) {
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) {
                stopMonitorPolling();
            } else if (activeTab === "monitor") {
                startMonitorPolling();
            }
        });
        window.addEventListener("pagehide", stopMonitorPolling);
        window.addEventListener("beforeunload", stopMonitorPolling);
    }

    const initialTab = window.location.hash.replace("#", "");
    if (["list", "monitor", "grading", "content", "roster"].includes(initialTab)) {
        switchTab(initialTab);
    } else if (monitorPanel && !monitorPanel.classList.contains("hidden")) {
        activeTab = "monitor";
        startMonitorPolling();
    }

    const rosterSearch = document.querySelector("[data-roster-search]");
    if (rosterSearch) {
        const cards = Array.from(document.querySelectorAll("[data-roster-card]"));
        const emptyMsg = document.querySelector("[data-roster-search-empty]");
        const badge = document.querySelector("[data-roster-count-badge]");
        const total = Number((badge && badge.dataset.total) || cards.length);
        rosterSearch.addEventListener("input", () => {
            const q = (rosterSearch.value || "").trim().toLowerCase();
            let shown = 0;
            cards.forEach((card) => {
                const hay = (card.dataset.search || "").toLowerCase();
                const match = !q || hay.includes(q);
                card.classList.toggle("hidden", !match);
                if (match) shown += 1;
            });
            if (emptyMsg) emptyMsg.classList.toggle("hidden", shown > 0);
            if (badge) {
                badge.textContent = q ? (shown + " / " + total + " autorizados") : (total + " autorizados");
            }
        });
    }
})();
