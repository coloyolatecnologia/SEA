(function () {
    "use strict";

    function switchTab(tab) {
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
            loadMonitor();
        }
    }

    document.querySelectorAll("[data-eval-tab]").forEach((button) => {
        button.addEventListener("click", () => switchTab(button.dataset.evalTab));
    });

    const initialTab = window.location.hash.replace("#", "");
    if (["list", "monitor", "grading", "content", "roster"].includes(initialTab)) {
        switchTab(initialTab);
    }

    const monitorPanel = document.querySelector('[data-eval-panel="monitor"]');
    const monitorUrl = monitorPanel && monitorPanel.dataset.monitorUrl;
    const activeBody = monitorPanel && monitorPanel.querySelector("[data-monitor-active-body]");
    const doneBody = monitorPanel && monitorPanel.querySelector("[data-monitor-done-body]");
    const legacyBody = monitorPanel && monitorPanel.querySelector("[data-monitor-body]");
    const activeEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-active-empty]");
    const doneEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-done-empty]");
    let monitorLoading = false;
    let lastPayload = null;

    function pad(n) { return String(n).padStart(2, "0"); }

    function formatElapsed(totalSeconds) {
        const s = Math.max(0, Math.floor(Number(totalSeconds) || 0));
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const sec = s % 60;
        return h > 0 ? (h + ":" + pad(m) + ":" + pad(sec)) : (pad(m) + ":" + pad(sec));
    }

    function formatDateTime(value) {
        if (!value) return "?";
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return String(value);
        return d.toLocaleString(undefined, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function formatTime(value) {
        if (!value) return "?";
        const d = new Date(value);
        if (Number.isNaN(d.getTime())) return String(value);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    }

    function setText(el, value) {
        const next = value == null ? "" : String(value);
        if (el && el.textContent !== next) el.textContent = next;
    }

    function ensureRow(body, id) {
        let row = body.querySelector('[data-monitor-row="sub-' + id + '"]');
        if (row) return row;
        row = document.createElement("tr");
        row.dataset.monitorRow = "sub-" + id;
        body.appendChild(row);
        return row;
    }

    function syncTable(body, rows, buildRow) {
        const seen = new Set();
        rows.forEach((submission) => {
            const row = ensureRow(body, submission.id);
            seen.add(row);
            buildRow(row, submission);
            body.appendChild(row);
        });
        Array.from(body.querySelectorAll("[data-monitor-row]")).forEach((row) => {
            if (!seen.has(row)) row.remove();
        });
    }

    function buildActiveRow(row, submission) {
        row.innerHTML = "";
        const name = document.createElement("td");
        name.className = "px-5 py-3 font-bold text-neutral-900";
        name.textContent = submission.student || "";

        const id = document.createElement("td");
        id.className = "px-5 py-3 text-neutral-600";
        id.textContent = submission.id_number || "?";

        const started = document.createElement("td");
        started.className = "px-5 py-3 text-neutral-500";
        started.textContent = formatDateTime(submission.started_at);

        const elapsed = document.createElement("td");
        elapsed.className = "px-5 py-3 text-neutral-700 font-semibold";
        elapsed.dataset.monitorElapsed = "1";
        elapsed.dataset.startedAt = submission.started_at || "";
        elapsed.textContent = formatElapsed(submission.elapsed_seconds);

        const progress = document.createElement("td");
        progress.className = "px-5 py-3 text-neutral-700 font-semibold";
        const total = Number(submission.total_questions || 0);
        const answered = Number(submission.answered_count || 0);
        progress.textContent = total > 0 ? (answered + " / " + total) : String(answered);

        const activity = document.createElement("td");
        activity.className = "px-5 py-3 text-neutral-500";
        activity.textContent = formatTime(submission.last_activity_at);

        row.append(name, id, started, elapsed, progress, activity);
    }

    function buildDoneRow(row, submission) {
        row.innerHTML = "";
        const name = document.createElement("td");
        name.className = "px-5 py-3 font-bold text-neutral-900";
        name.textContent = submission.student || "";

        const id = document.createElement("td");
        id.className = "px-5 py-3 text-neutral-600";
        id.textContent = submission.id_number || "?";

        const status = document.createElement("td");
        status.className = "px-5 py-3 text-neutral-700 font-semibold";
        status.textContent = (submission.status_label || submission.status || "") + (submission.is_late ? " ? Tard?o" : "");

        const submitted = document.createElement("td");
        submitted.className = "px-5 py-3 text-neutral-500";
        submitted.textContent = formatDateTime(submission.submitted_at);

        const activity = document.createElement("td");
        activity.className = "px-5 py-3 text-neutral-500";
        activity.textContent = formatTime(submission.last_activity_at);

        const action = document.createElement("td");
        action.className = "px-5 py-3";
        if (submission.ready_to_grade && submission.grade_url) {
            const link = document.createElement("a");
            link.href = submission.grade_url;
            link.className = "text-loyola font-bold underline";
            link.textContent = "Calificar";
            action.appendChild(link);
        } else if (submission.status === "graded") {
            const link = document.createElement("a");
            link.href = submission.grade_url;
            link.className = "text-neutral-700 font-bold underline";
            link.textContent = "Ver";
            action.appendChild(link);
        } else {
            action.textContent = "?";
            action.className += " text-neutral-400";
        }

        row.append(name, id, status, submitted, activity, action);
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
            statusCell.textContent = (submission.status_label || submission.status || "") + (submission.is_late ? " ? Tard?o" : "");
            const activityCell = document.createElement("td");
            activityCell.className = "px-5 py-3 text-neutral-500";
            activityCell.textContent = submission.last_activity_at ? formatDateTime(submission.last_activity_at) : "?";
            const actionCell = document.createElement("td");
            actionCell.className = "px-5 py-3";
            if (submission.ready_to_grade && submission.grade_url) {
                const link = document.createElement("a");
                link.href = submission.grade_url;
                link.className = "text-loyola font-bold underline";
                link.textContent = "Calificar";
                actionCell.appendChild(link);
            } else { actionCell.textContent = "?"; }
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
        lastPayload = payload;
        const submissions = Array.isArray(payload.submissions) ? payload.submissions : [];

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
            syncTable(activeBody, active, buildActiveRow);
            syncTable(doneBody, done, buildDoneRow);
            if (activeEmpty) activeEmpty.classList.toggle("hidden", active.length > 0);
            if (doneEmpty) doneEmpty.classList.toggle("hidden", done.length > 0);
        } else {
            renderLegacy(payload);
        }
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
        try {
            const response = await fetch(monitorUrl, {
                headers: { Accept: "application/json" },
                credentials: "same-origin",
                cache: "no-store",
            });
            if (response.ok) {
                renderMonitor(await response.json());
            }
        } catch (error) {
            // keep last rendered state
        } finally {
            monitorLoading = false;
        }
    }

    if (monitorUrl) {
        // Initial render pass for server-rendered active rows (elapsed)
        tickElapsed();
        loadMonitor();
        window.setInterval(loadMonitor, 5000);
        window.setInterval(tickElapsed, 1000);
        document.addEventListener("visibilitychange", () => {
            if (!document.hidden) { loadMonitor(); tickElapsed(); }
        });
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
