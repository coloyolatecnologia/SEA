(function () {
    "use strict";

    const MONITOR_POLL_INTERVAL_MS = 4000;
    const ELAPSED_TICK_INTERVAL_MS = 1000;

    const monitorPanel = document.querySelector('[data-eval-panel="monitor"]');
    const monitorUrl = monitorPanel && monitorPanel.dataset.monitorUrl;
    const activeBody = monitorPanel && monitorPanel.querySelector("[data-monitor-active-body]");
    const historyBody = monitorPanel && monitorPanel.querySelector("[data-monitor-history-body]");
    const doneBody = monitorPanel && monitorPanel.querySelector("[data-monitor-done-body]");
    const legacyBody = monitorPanel && monitorPanel.querySelector("[data-monitor-body]");
    const activeEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-active-empty]");
    const historyEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-history-empty]");
    const doneEmpty = monitorPanel && monitorPanel.querySelector("[data-monitor-done-empty]");

    let activeTab = "monitor";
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

        if (desired.length > 0) {
            Array.from(body.children).forEach((child) => {
                if (!child.hasAttribute(keyAttr)) child.remove();
            });
        }

        desired.forEach((row, index) => {
            const currentAtIndex = body.children[index];
            if (currentAtIndex !== row) {
                body.insertBefore(row, currentAtIndex || null);
            }
            if (typeof applyActiveRosterFilters === "function") {
                applyActiveRosterFilters();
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

    function deduplicateSubmissions(items) {
        if (!Array.isArray(items)) return [];
        const seen = new Set();
        const unique = [];
        items.forEach((item) => {
            if (!item) return;
            const key = item.student_id != null ? ("stu-" + item.student_id) : ("sub-" + item.id);
            if (seen.has(key)) return;
            seen.add(key);
            unique.push(item);
        });
        return unique;
    }

    function updateHistoryRow(row, submission) {
        row.className = "hover:bg-neutral-50/70";
        if (submission.student_id != null) {
            row.setAttribute("data-student-id", String(submission.student_id));
        }
        const cells = ensureCells(row, 5, [
            "px-4 py-2.5",
            "px-3 py-2.5 whitespace-nowrap",
            "px-3 py-2.5 text-neutral-600 whitespace-nowrap",
            "px-3 py-2.5 font-bold text-neutral-800 whitespace-nowrap tabular-nums",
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
            strong.className = "text-neutral-900 block";
            strong.textContent = submission.student || "";
            const sub = document.createElement("span");
            sub.className = "block text-[10px] text-neutral-500";
            sub.textContent = metaText;
            cells[0].append(strong, sub);
        }

        const statusSig = (submission.status || "") + "|" + (submission.status_label || "") + "|" + (submission.is_late ? "1" : "0");
        if (cells[1].dataset.sig !== statusSig) {
            cells[1].dataset.sig = statusSig;
            cells[1].innerHTML = "";
            const badge = document.createElement("span");
            if (submission.status === "in_progress") {
                badge.className = "loyola-en-curso-pill inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full font-bold text-[10px]";
                const dot = document.createElement("span");
                dot.className = "loyola-en-curso-dot w-1.5 h-1.5 rounded-full";
                dot.setAttribute("aria-hidden", "true");
                badge.append(dot, document.createTextNode(" En curso"));
            } else if (submission.status === "graded") {
                badge.className = "loyola-success-pill inline-flex items-center bg-[#14532d] text-white border border-[#0f3f22] px-2.5 py-0.5 rounded-full font-bold text-[10px]";
                badge.textContent = submission.status_label || "Calificado";
            } else {
                badge.className = "bg-neutral-100 text-neutral-700 border border-neutral-200 px-2.5 py-0.5 rounded-full font-semibold text-[10px]";
                badge.textContent = submission.status_label || submission.status || "";
            }
            cells[1].appendChild(badge);
            if (submission.is_late) {
                const late = document.createElement("span");
                late.className = "loyola-deep-red-text block mt-1 text-[10px] font-bold";
                late.textContent = "Tardío";
                cells[1].appendChild(late);
            }
        }

        const totalQ = Number(submission.total_questions || 0);
        const answeredQ = Number(submission.answered_count || 0);
        const progressLabel = totalQ > 0 ? (answeredQ + " / " + totalQ) : String(answeredQ);
        const startedText = formatShortDateTime(submission.started_at);
        const submittedText = submission.submitted_at ? formatShortDateTime(submission.submitted_at) : "—";
        const timelineSig = submission.status === "in_progress"
            ? ("active|" + progressLabel + "|" + (submission.started_at || ""))
            : ("done|" + startedText + "|" + submittedText);
        if (cells[2].dataset.sig !== timelineSig) {
            cells[2].dataset.sig = timelineSig;
            cells[2].innerHTML = "";
            if (submission.status === "in_progress") {
                const prog = document.createElement("span");
                prog.className = "font-bold text-neutral-800 tabular-nums";
                prog.setAttribute("data-monitor-progress", "");
                prog.textContent = progressLabel;
                const detail = document.createElement("span");
                detail.className = "block text-[10px] text-neutral-500 mt-0.5";
                const elapsed = document.createElement("strong");
                elapsed.className = "font-semibold text-neutral-700 tabular-nums";
                elapsed.setAttribute("data-monitor-elapsed", "1");
                elapsed.setAttribute("data-started-at", submission.started_at || "");
                elapsed.textContent = formatElapsed(submission.elapsed_seconds);
                detail.append(
                    document.createTextNode("Tiempo: "),
                    elapsed,
                    document.createTextNode(" · Inicio " + startedText)
                );
                cells[2].append(prog, detail);
            } else {
                const startLine = document.createElement("span");
                startLine.className = "text-neutral-700";
                startLine.textContent = "Inicio " + startedText;
                const submitLine = document.createElement("span");
                submitLine.className = "block text-[10px] text-neutral-500 mt-0.5";
                submitLine.textContent = "Entrega " + submittedText;
                cells[2].append(startLine, submitLine);
            }
        } else if (submission.status === "in_progress") {
            const elapsedEl = cells[2].querySelector("[data-monitor-elapsed]");
            if (elapsedEl) {
                setText(elapsedEl, formatElapsed(submission.elapsed_seconds));
            }
        }

        const maxLabel = submission.max_points_es || "20,00";
        const scoreLabel = submission.final_score_es != null
            ? submission.final_score_es
            : (submission.final_score != null ? Number(submission.final_score).toFixed(2).replace(".", ",") : null);
        const scoreSig = scoreLabel != null
            ? ("score:" + scoreLabel + "/" + maxLabel)
            : ("st:" + (submission.status || ""));
        if (cells[3].dataset.sig !== scoreSig) {
            cells[3].dataset.sig = scoreSig;
            cells[3].innerHTML = "";
            if (scoreLabel != null) {
                cells[3].textContent = scoreLabel + " / " + maxLabel;
            } else if (submission.status === "in_progress") {
                const span = document.createElement("span");
                span.className = "text-neutral-400 font-semibold";
                span.textContent = "En curso";
                cells[3].appendChild(span);
            } else {
                const pill = document.createElement("span");
                pill.className = "loyola-status-pill loyola-status-pill-pending inline-flex items-center rounded-full bg-loyola text-white px-2.5 py-0.5 text-[10px] font-bold";
                pill.textContent = "Pendiente";
                cells[3].appendChild(pill);
            }
        }

        const actSig = submission.status + "|" + (submission.grade_url || "");
        if (cells[4].dataset.sig !== actSig) {
            cells[4].dataset.sig = actSig;
            cells[4].innerHTML = "";
            if (submission.status === "in_progress") {
                const span = document.createElement("span");
                span.className = "text-neutral-400";
                span.textContent = "En curso";
                cells[4].appendChild(span);
            } else if (submission.grade_url) {
                const link = document.createElement("a");
                link.className = "text-loyola font-bold underline";
                link.href = submission.grade_url;
                link.textContent = submission.status === "graded" ? "Revisar nota" : "Calificar";
                cells[4].appendChild(link);
            } else {
                cells[4].textContent = "—";
            }
        }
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

    function updateRosterCardsFromMonitor(submissions, payload) {
        if (!monitorPanel) return;
        const grid = monitorPanel.querySelector("[data-roster-cards-grid]");
        let cards = Array.from(monitorPanel.querySelectorAll("[data-roster-card][data-student-id]"));
        const subByStudentId = new Map();
        submissions.forEach((sub) => {
            if (sub && sub.student_id != null) {
                subByStudentId.set(String(sub.student_id), sub);
            }
        });
        if (grid) {
            const existingIds = new Set(cards.map((c) => c.getAttribute("data-student-id")));
            submissions.forEach((sub) => {
                if (!sub || sub.student_id == null) return;
                const sid = String(sub.student_id);
                if (existingIds.has(sid)) return;
                existingIds.add(sid);
                const card = document.createElement("div");
                card.setAttribute("data-roster-card", "");
                card.setAttribute("data-student-id", sid);
                card.setAttribute("data-roster-section", sub.section || "");
                card.setAttribute("data-missing-id", "false");
                card.setAttribute("data-entry-used", "true");
                card.setAttribute(
                    "data-search",
                    ((sub.student || "") + " " + (sub.id_number || "")).toLowerCase()
                );
                card.className = "flex items-center justify-between gap-3 rounded-xl border border-neutral-200 bg-neutral-50/70 hover:bg-white transition-colors px-3.5 py-3";
                const left = document.createElement("div");
                left.className = "flex items-center gap-2.5 min-w-0";
                const idxSpan = document.createElement("span");
                idxSpan.className = "text-[10px] font-black text-neutral-400 tabular-nums shrink-0";
                idxSpan.textContent = "#" + String(cards.length + 1).padStart(2, "0");
                const info = document.createElement("div");
                info.className = "min-w-0";
                const nameP = document.createElement("p");
                nameP.className = "text-xs font-bold text-neutral-900 truncate";
                nameP.textContent = sub.student || "";
                const metaP = document.createElement("p");
                metaP.className = "text-[10px] text-neutral-500 truncate";
                metaP.textContent = [
                    sub.id_number || "",
                    [sub.grade || "", sub.section ? ("Sec. " + sub.section) : ""].filter(Boolean).join(" - "),
                ].filter(Boolean).join(" · ");
                info.append(nameP, metaP);
                left.append(idxSpan, info);
                const statusBox = document.createElement("div");
                statusBox.className = "flex items-center gap-2 shrink-0";
                statusBox.setAttribute("data-roster-status-box", "");
                card.append(left, statusBox);
                grid.appendChild(card);
                cards.push(card);
            });
        }
        if (!cards.length) return;
        const totalQuestions = Number((payload && payload.total_questions) || 0);
        const defaultMaxEs = (payload && payload.max_points_es) || "20,00";

        cards.forEach((card) => {
            const box = card.querySelector("[data-roster-status-box]");
            if (!box) return;
            const studentId = card.getAttribute("data-student-id");
            const sub = studentId ? subByStudentId.get(studentId) : null;
            if (sub) {
                card.setAttribute("data-entry-used", "true");
            }
            const missingId = card.getAttribute("data-missing-id") === "true";
            const entryUsed = card.getAttribute("data-entry-used") === "true";

            let sig = "";
            if (sub) {
                sig = [
                    sub.status || "",
                    sub.final_score_es != null ? sub.final_score_es : (sub.final_score != null ? String(sub.final_score) : ""),
                    sub.max_points_es || defaultMaxEs,
                    sub.answered_count != null ? String(sub.answered_count) : "",
                    totalQuestions ? String(totalQuestions) : "",
                    sub.grade_url || "",
                ].join("|");
            } else {
                sig = missingId ? "missing_id" : (entryUsed ? "used" : "pending");
            }
            if (box.dataset.statusSig === sig) return;
            box.dataset.statusSig = sig;
            box.innerHTML = "";

            if (sub && sub.status === "graded") {
                const maxEs = sub.max_points_es || defaultMaxEs;
                const scoreEs = sub.final_score_es != null
                    ? sub.final_score_es
                    : (sub.final_score != null ? Number(sub.final_score).toFixed(2).replace(".", ",") : "0,00");
                const pill = document.createElement("span");
                pill.className = "loyola-success-pill rounded-full bg-[#14532d] text-white border border-[#0f3f22] px-2.5 py-0.5 text-[10px] font-bold tabular-nums";
                pill.textContent = scoreEs + " / " + maxEs;
                box.appendChild(pill);
                if (sub.grade_url) {
                    const link = document.createElement("a");
                    link.href = sub.grade_url;
                    link.className = "text-[11px] font-bold text-loyola hover:underline";
                    link.textContent = "Revisar";
                    box.appendChild(link);
                }
            } else if (sub && sub.status === "submitted") {
                const pill = document.createElement("span");
                pill.className = "rounded-full bg-neutral-200 text-neutral-800 px-2.5 py-0.5 text-[10px] font-bold tabular-nums";
                const scoreEs = sub.final_score_es != null
                    ? sub.final_score_es
                    : (sub.final_score != null ? Number(sub.final_score).toFixed(2).replace(".", ",") : null);
                pill.textContent = scoreEs != null ? ("Entregado · " + scoreEs + " pts") : "Entregado";
                box.appendChild(pill);
                if (sub.grade_url) {
                    const link = document.createElement("a");
                    link.href = sub.grade_url;
                    link.className = "text-[11px] font-bold text-loyola hover:underline";
                    link.textContent = "Calificar";
                    box.appendChild(link);
                }
            } else if (sub && sub.status === "in_progress") {
                const pill = document.createElement("span");
                pill.className = "loyola-en-curso-pill inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold";
                const dot = document.createElement("span");
                dot.className = "loyola-en-curso-dot w-1.5 h-1.5 rounded-full";
                dot.setAttribute("aria-hidden", "true");
                const txt = document.createElement("span");
                txt.textContent = "En curso";
                pill.append(dot, txt);
                const qTotal = Number(sub.total_questions || totalQuestions || 0);
                if (qTotal > 0) {
                    const prog = document.createElement("span");
                    prog.className = "opacity-85 tabular-nums";
                    prog.textContent = "· " + Number(sub.answered_count || 0) + "/" + qTotal;
                    pill.appendChild(prog);
                }
                box.appendChild(pill);
            } else if (missingId) {
                const pill = document.createElement("span");
                pill.className = "rounded-full bg-neutral-100 text-neutral-600 border border-neutral-300 px-2.5 py-0.5 text-[10px] font-bold";
                pill.textContent = "Sin cédula";
                box.appendChild(pill);
            } else if (entryUsed) {
                const pill = document.createElement("span");
                pill.className = "rounded-full bg-neutral-200 text-neutral-800 px-2.5 py-0.5 text-[10px] font-bold";
                pill.textContent = "Entregado";
                box.appendChild(pill);
            } else {
                const pill = document.createElement("span");
                pill.className = "loyola-status-pill loyola-status-pill-pending rounded-full bg-loyola text-white px-2.5 py-0.5 text-[10px] font-bold";
                pill.textContent = "Pendiente";
                box.appendChild(pill);
            }
            if (typeof applyActiveRosterFilters === "function") {
                applyActiveRosterFilters();
            }
        });
    }

    function renderMonitor(payload) {
        if (!payload) return;
        const submissions = deduplicateSubmissions(payload.submissions);
        const rosterScroll = monitorPanel && monitorPanel.querySelector("[data-roster-scroll-container]");
        const scrollTargets = [
            document.getElementById("main-content"),
            rosterScroll,
            activeBody && activeBody.closest(".overflow-x-auto"),
            historyBody && historyBody.closest(".loyola-roster-scroll"),
            doneBody && doneBody.closest(".overflow-x-auto"),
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

        updateRosterCardsFromMonitor(submissions, payload);

        if (activeBody) {
            const active = submissions.filter((s) => s.status === "in_progress");
            syncOrderedRows(activeBody, active, "data-monitor-row", updateActiveRow);
            if (activeEmpty) activeEmpty.classList.toggle("hidden", active.length > 0);
        }

        if (historyBody) {
            syncOrderedRows(historyBody, submissions, "data-monitor-history-row", updateHistoryRow);
            if (historyEmpty) historyEmpty.classList.toggle("hidden", submissions.length > 0);
        } else if (doneBody) {
            const done = submissions.filter((s) => s.status !== "in_progress");
            syncOrderedRows(doneBody, done, "data-monitor-row", updateDoneRow);
            if (doneEmpty) doneEmpty.classList.toggle("hidden", done.length > 0);
        } else if (!activeBody && legacyBody) {
            renderLegacy(payload);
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

    function normalizeTab(rawTab) {
        const cleaned = String(rawTab || "").trim().toLowerCase();
        if (cleaned === "list" || cleaned === "history" || cleaned === "grading" || cleaned === "roster" || !cleaned) {
            return "monitor";
        }
        return ["monitor", "content"].includes(cleaned) ? cleaned : "monitor";
    }

    function switchTab(tab) {
        const normalized = normalizeTab(tab);
        activeTab = normalized;
        document.querySelectorAll("[data-eval-panel]").forEach((panel) => {
            panel.classList.toggle("hidden", panel.dataset.evalPanel !== normalized);
        });
        document.querySelectorAll("[data-eval-tab]").forEach((button) => {
            const active = button.dataset.evalTab === normalized;
            button.setAttribute("aria-selected", active ? "true" : "false");
            button.className = active
                ? "text-xs font-bold px-4 py-2.5 rounded-lg bg-charcoal text-white flex items-center justify-center gap-2 transition-colors"
                : "text-xs font-bold px-4 py-2.5 rounded-lg bg-white border border-neutral-300 text-neutral-800 hover:bg-neutral-50 flex items-center justify-center gap-2 transition-colors";
        });
        if (normalized === "monitor") {
            startMonitorPolling();
        } else {
            stopMonitorPolling();
        }
    }

    document.querySelectorAll("[data-eval-tab]").forEach((button) => {
        button.addEventListener("click", () => switchTab(button.dataset.evalTab));
    });

    let applyActiveRosterFilters = null;

    if (monitorUrl) {
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) {
                stopMonitorPolling();
            } else if (activeTab === "monitor") {
                startMonitorPolling();
            }
        });
        window.addEventListener("focus", () => {
            if (!document.hidden && activeTab === "monitor") {
                loadMonitor();
            }
        });
        try {
            if (typeof BroadcastChannel === "function") {
                const activityChannel = new BroadcastChannel("loyola_exam_activity");
                activityChannel.addEventListener("message", () => {
                    if (!document.hidden && activeTab === "monitor") {
                        loadMonitor();
                    }
                });
                window.addEventListener("pagehide", () => {
                    try { activityChannel.close(); } catch (_) { /* noop */ }
                });
            }
        } catch (_) {
            /* noop */
        }
        window.addEventListener("pagehide", stopMonitorPolling);
        window.addEventListener("beforeunload", stopMonitorPolling);
    }

    function initExamTimeTracker() {
        const tracker = document.querySelector("[data-exam-time-tracker]");
        if (!tracker) return;
        const countdownEl = tracker.querySelector("[data-exam-close-countdown]");
        if (!countdownEl) return;

        const deadlineIso = (tracker.dataset.deadlineIso || "").trim();
        if (!deadlineIso) {
            setText(countdownEl, "Sin cierre programado");
            return;
        }
        const deadlineMs = new Date(deadlineIso).getTime();
        if (Number.isNaN(deadlineMs)) {
            setText(countdownEl, "Sin cierre programado");
            return;
        }
        const serverNowIso = (tracker.dataset.serverNowIso || "").trim();
        const serverNowMs = serverNowIso ? new Date(serverNowIso).getTime() : NaN;
        const serverOffsetMs = Number.isNaN(serverNowMs) ? 0 : (serverNowMs - Date.now());
        let trackerInterval = null;

        const formatCountdown = (totalSeconds) => {
            const secs = Math.max(0, Math.floor(totalSeconds));
            const days = Math.floor(secs / 86400);
            const hours = Math.floor((secs % 86400) / 3600);
            const mins = Math.floor((secs % 3600) / 60);
            const remSecs = secs % 60;
            if (days > 0) {
                return days + "d " + pad(hours) + ":" + pad(mins) + ":" + pad(remSecs);
            }
            if (hours > 0) {
                return pad(hours) + ":" + pad(mins) + ":" + pad(remSecs);
            }
            return pad(mins) + ":" + pad(remSecs);
        };

        const stopTracker = () => {
            if (trackerInterval !== null) {
                window.clearInterval(trackerInterval);
                trackerInterval = null;
            }
        };

        const renderCountdown = () => {
            const nowMs = Date.now() + serverOffsetMs;
            const remainingSec = Math.ceil((deadlineMs - nowMs) / 1000);
            if (remainingSec <= 0) {
                setText(countdownEl, "Tiempo finalizado");
                tracker.classList.remove("is-warning");
                tracker.classList.add("is-expired");
                countdownEl.classList.remove("text-loyola");
                countdownEl.classList.add("text-neutral-500");
                document.querySelectorAll('[data-close-exam-form="true"]').forEach((formEl) => {
                    formEl.classList.add("hidden");
                });
                stopTracker();
                return;
            }
            setText(countdownEl, formatCountdown(remainingSec));
            const isWarning = remainingSec <= 300;
            tracker.classList.toggle("is-warning", isWarning);
            countdownEl.classList.toggle("text-loyola", isWarning);
            countdownEl.classList.toggle("text-neutral-900", !isWarning);
        };

        renderCountdown();
        if (!tracker.classList.contains("is-expired")) {
            trackerInterval = window.setInterval(renderCountdown, ELAPSED_TICK_INTERVAL_MS);
        }
        document.addEventListener("visibilitychange", () => {
            if (!document.hidden && !tracker.classList.contains("is-expired")) {
                renderCountdown();
            }
        });
        window.addEventListener("pagehide", stopTracker);
        window.addEventListener("beforeunload", stopTracker);
    }

    initExamTimeTracker();

    const initialTab = normalizeTab(window.location.hash.replace("#", ""));
    switchTab(initialTab);

    const rosterSearch = document.querySelector("[data-roster-search]");
    const rosterSecButtons = Array.from(document.querySelectorAll("[data-roster-sec-btn]"));
    const rosterExportBtn = document.querySelector("[data-roster-export-csv]");
    if (rosterSearch || rosterSecButtons.length || rosterExportBtn) {
        const emptyMsg = document.querySelector("[data-roster-search-empty]");
        const badge = document.querySelector("[data-roster-count-badge]");
        const singleSectionOnly = rosterSecButtons.length === 1;
        let activeRosterSec = singleSectionOnly ? (rosterSecButtons[0].dataset.rosterSecBtn || "") : "";

        const syncExportCsvHref = () => {
            if (!rosterExportBtn) return;
            const baseUrl = (rosterExportBtn.dataset.baseUrl || rosterExportBtn.getAttribute("href") || "").split("?")[0];
            if (!baseUrl) return;
            const nextHref = activeRosterSec && activeRosterSec !== "ALL"
                ? (baseUrl + "?seccion=" + encodeURIComponent(activeRosterSec))
                : baseUrl;
            rosterExportBtn.setAttribute("href", nextHref);
            rosterExportBtn.dataset.activeSection = activeRosterSec || "ALL";
        };

        const syncRosterSecButtonsUI = () => {
            rosterSecButtons.forEach((btn) => {
                const secVal = btn.dataset.rosterSecBtn || "";
                const isAct = Boolean(activeRosterSec) && secVal === activeRosterSec;
                btn.setAttribute("aria-pressed", isAct ? "true" : "false");
                btn.className = isAct
                    ? "text-[10px] font-bold px-2.5 py-1 rounded-md bg-charcoal text-white"
                    : "text-[10px] font-bold px-2.5 py-1 rounded-md text-neutral-700 hover:bg-white";
            });
        };

        const applyRosterFilters = () => {
            const cards = Array.from(document.querySelectorAll("[data-roster-card]"));
            const total = Number((badge && badge.dataset.total) || cards.length);
            const q = rosterSearch ? (rosterSearch.value || "").trim().toLowerCase() : "";
            let shown = 0;
            cards.forEach((card) => {
                const hay = (card.dataset.search || "").toLowerCase();
                const cardSec = (card.dataset.rosterSection || "").trim();
                const matchText = !q || hay.includes(q);
                const matchSec = !activeRosterSec || activeRosterSec === "ALL" || cardSec === activeRosterSec;
                const match = matchText && matchSec;
                card.classList.toggle("hidden", !match);
                if (match) shown += 1;
            });
            if (emptyMsg) emptyMsg.classList.toggle("hidden", shown > 0);
            if (badge) {
                badge.textContent = (q || (activeRosterSec && activeRosterSec !== "ALL"))
                    ? (shown + " / " + total + " estudiantes")
                    : (total + " estudiantes");
            }
            syncExportCsvHref();
        };
        applyActiveRosterFilters = applyRosterFilters;

        if (rosterSearch) {
            rosterSearch.addEventListener("input", applyRosterFilters);
        }
        rosterSecButtons.forEach((btn) => {
            btn.addEventListener("click", () => {
                const clickedSec = btn.dataset.rosterSecBtn || "";
                if (singleSectionOnly) {
                    activeRosterSec = clickedSec;
                } else {
                    activeRosterSec = activeRosterSec === clickedSec ? "" : clickedSec;
                }
                syncRosterSecButtonsUI();
                applyRosterFilters();
            });
        });
        syncRosterSecButtonsUI();
        applyRosterFilters();
    }
})();
