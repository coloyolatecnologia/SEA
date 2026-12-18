(function () {
    "use strict";

    var VIEWS = ["home", "creator", "evaluations", "stats"];
    var LABELS = {
        home: "Inicio",
        creator: "Creador de Exámenes",
        evaluations: "Evaluaciones",
        stats: "Estadísticas"
    };
    var SUBTABS = ["monitor", "trash"];
    var DASHBOARD_MONITOR_POLL_MS = 5000;
    var NOTIFICATION_AUTO_DISMISS_MS = 5000;
    var gradingState = { subPage: 1, selected: -1, qPage: 1, perPage: 15 };
    var historyState = { grade: "ALL", section: "ALL" };
    var activeSummaryFilter = null;
    var modalRosterGrade = "";
    var modalRosterSection = "";
    var rosterOriginalHtml = null;
    var currentTopView = "home";
    var currentEvalSubtab = "monitor";
    var dashboardMonitorTimer = null;
    var dashboardMonitorLoading = false;
    var dashboardMonitorAbort = null;
    var gradingFeedbackTimer = null;
    var creatorPastDateFeedbackTimer = null;

    function normalizeEvalSubtab(raw) {
        var cleaned = String(raw || "").trim().toLowerCase();
        if (cleaned === "papelera") {
            return "trash";
        }
        if (!cleaned || cleaned === "monitoreo" || cleaned === "list" || cleaned === "history" || cleaned === "sections" || cleaned === "grading" || cleaned === "calificar") {
            return "monitor";
        }
        return SUBTABS.indexOf(cleaned) >= 0 ? cleaned : "monitor";
    }

    function toSpanishTopView(view) {
        var resolved = normalizeTopViewName(view);
        var map = {
            home: "inicio",
            evaluations: "evaluaciones",
            stats: "estadisticas",
            creator: "creador"
        };
        return map[resolved] || "inicio";
    }

    function toSpanishEvalSubtab(subtab) {
        return normalizeEvalSubtab(subtab) === "trash" ? "papelera" : "monitoreo";
    }

    function getDirectGradingHref(grade, section) {
        var link = byId("subtab-btn-grading");
        var base = (link && link.getAttribute("data-educator-direct-grade-base")) || "/docente/calificar/";
        var g = grade !== undefined ? grade : historyState.grade;
        var s = section !== undefined ? section : historyState.section;
        var params = new URLSearchParams();
        if (g && g !== "ALL") params.set("grado", String(g).trim());
        if (s && s !== "ALL") params.set("seccion", String(s).trim());
        var qs = params.toString();
        if (qs) return base + "?" + qs;
        return (link && link.getAttribute("href")) || base;
    }

    function syncDirectGradingLink(grade, section) {
        var link = byId("subtab-btn-grading");
        if (!link) return;
        var base = link.getAttribute("data-educator-direct-grade-base") || "/docente/calificar/";
        if (!link.dataset.defaultDirectHref) {
            link.dataset.defaultDirectHref = link.getAttribute("href") || base;
        }
        var params = new URLSearchParams();
        if (grade && grade !== "ALL") params.set("grado", String(grade).trim());
        if (section && section !== "ALL") params.set("seccion", String(section).trim());
        var qs = params.toString();
        link.setAttribute("href", qs ? (base + "?" + qs) : link.dataset.defaultDirectHref);
    }

    function byId(id) {
        return id ? document.getElementById(id) : null;
    }

    function readJson(id) {
        var el = byId(id);
        if (!el) return null;
        try {
            return JSON.parse(el.textContent || "null");
        } catch (error) {
            return null;
        }
    }

    function textNode(tag, className, text) {
        var el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined && text !== null) el.textContent = String(text);
        return el;
    }

    function getDashboardBasePath() {
        var initEl = byId("portal-init-data");
        return (initEl && initEl.getAttribute("data-dashboard-url")) || "/docente/";
    }

    function isEducatorDashboardPath(pathname) {
        var p = String(pathname || window.location.pathname || "");
        return p === "/docente/" || p === "/docente" || p === "/educator/" || p === "/educator";
    }

    function buildEvaluationsUrl(subtab, grade, section) {
        var dashboardBase = getDashboardBasePath();
        var params = new URLSearchParams();
        params.set("vista", "evaluaciones");
        params.set("subvista", toSpanishEvalSubtab(subtab));
        var g = grade !== undefined ? grade : historyState.grade;
        var s = section !== undefined ? section : historyState.section;
        if (g && g !== "ALL") params.set("grado", String(g).trim());
        if (s && s !== "ALL") params.set("seccion", String(s).trim());
        return dashboardBase + "?" + params.toString();
    }

    function isExamEditPathname(pathname) {
        var p = String(pathname || window.location.pathname || "");
        return /^\/docente\/evaluaciones\/\d+\/editar\/?$/.test(p) || /^\/educator\/exams\/\d+\/edit\/?$/.test(p);
    }

    function normalizeTopViewName(raw) {
        var clean = String(raw || "").trim().toLowerCase();
        var map = {
            inicio: "home",
            evaluaciones: "evaluations",
            estadisticas: "stats",
            creador: "creator"
        };
        var resolved = map[clean] || clean;
        return VIEWS.indexOf(resolved) >= 0 ? resolved : "home";
    }

    function switchTopView(name, skipHistoryPush, forceBypassGuard) {
        var view = normalizeTopViewName(name);
        var dashboardBase = getDashboardBasePath();
        if (
            !forceBypassGuard &&
            window._educatorInitDone &&
            currentTopView === "creator" &&
            view !== "creator" &&
            typeof window.creatorGuardNavigation === "function" &&
            typeof window.creatorHasActiveCreationProgress === "function" &&
            window.creatorHasActiveCreationProgress()
        ) {
            window.creatorGuardNavigation(function (saveResult) {
                var nextParams = new URLSearchParams();
                nextParams.set("vista", toSpanishTopView(view));
                if (view === "evaluations") {
                    nextParams.set("subvista", "monitoreo");
                    if (saveResult && saveResult.exam_id) {
                        nextParams.set("borrador", String(saveResult.exam_id));
                    }
                }
                var nextQs = nextParams.toString();
                window.location.assign(dashboardBase + (nextQs ? ("?" + nextQs) : ""));
            }, { mode: "navigate", targetView: view });
            return false;
        }
        currentTopView = view;
        document.body.classList.remove("student-mode");
        document.querySelectorAll(".view-section").forEach(function (section) {
            section.classList.toggle("active", section.id === "view-" + view);
        });
        document.querySelectorAll('aside nav [id^="nav-"]').forEach(function (item) {
            var id = item.id || "";
            if (VIEWS.indexOf(id.slice(4)) < 0) return;
            var isActive = id === "nav-" + view || (view === "creator" && id === "nav-evaluations");
            item.classList.toggle("bg-neutral-800", isActive);
            item.classList.toggle("text-white", isActive);
            item.classList.toggle("border-loyola", isActive);
            item.classList.toggle("border-transparent", !isActive);
            item.classList.toggle("hover:bg-neutral-800/60", !isActive);
            item.classList.toggle("hover:text-white", !isActive);
            if (isActive) {
                item.setAttribute("aria-current", "page");
            } else {
                item.removeAttribute("aria-current");
            }
            var icon = item.querySelector("i");
            if (icon) {
                icon.classList.toggle("text-loyola", isActive);
                icon.classList.toggle("text-neutral-500", !isActive);
            }
        });
        var breadcrumb = byId("breadcrumb-current");
        if (breadcrumb) breadcrumb.textContent = LABELS[view];
        if (!skipHistoryPush && window._educatorInitDone && window.history && typeof window.history.pushState === "function") {
            var curParams = new URLSearchParams(window.location.search);
            var curView = isExamEditPathname()
                ? "creator"
                : normalizeTopViewName(curParams.get("vista") || curParams.get("view") || "home");
            var desiredSpanishView = toSpanishTopView(view);
            if (curView !== view || curParams.get("vista") !== desiredSpanishView || curParams.has("view")) {
                var nextUrlParams = new URLSearchParams();
                nextUrlParams.set("vista", desiredSpanishView);
                if (view === "creator") {
                    var activeDraftId = (typeof window.creatorGetEditingExamId === "function" && window.creatorGetEditingExamId()) ||
                        curParams.get("editar") ||
                        curParams.get("edit") ||
                        curParams.get("examen") ||
                        curParams.get("exam") ||
                        "";
                    if (activeDraftId) {
                        nextUrlParams.set("editar", String(activeDraftId));
                    }
                }
                if (view === "evaluations") {
                    nextUrlParams.set("subvista", "monitoreo");
                    if (historyState.grade && historyState.grade !== "ALL") nextUrlParams.set("grado", historyState.grade);
                    if (historyState.section && historyState.section !== "ALL") nextUrlParams.set("seccion", historyState.section);
                }
                var qs = nextUrlParams.toString();
                var nextHref = dashboardBase + (qs ? ("?" + qs) : "");
                window.history.pushState(
                    { educatorView: view, educatorSubview: view === "evaluations" ? "monitor" : undefined },
                    "",
                    nextHref
                );
                if (typeof window.portalPushNavUrl === "function") {
                    window.portalPushNavUrl(nextHref, false);
                }
            }
        }
        if (view === "creator") {
            if (typeof window.creatorSyncCustomSelects === "function") {
                window.creatorSyncCustomSelects();
            }
            if (typeof window.creatorArmHistoryGuard === "function") {
                window.creatorArmHistoryGuard();
            }
        }
        syncDashboardMonitorLifecycle();
        return true;
    }

    function applyEducatorUrlState(targetUrlObj) {
        var params = targetUrlObj.searchParams;
        var view = normalizeTopViewName(params.get("vista") || params.get("view") || "home");
        switchTopView(view, true, true);
        if (view === "evaluations") {
            var g = params.get("grado") || params.get("grade") || "ALL";
            var s = params.get("seccion") || params.get("section") || "ALL";
            applyEvaluationsScope(g, s, false);
            var rawSub = params.get("subvista") || params.get("subview") || "monitoreo";
            switchEvalSubtab(normalizeEvalSubtab(rawSub), { skipHistoryPush: true });
        } else if (view === "stats") {
            var targetExam = params.get("examen") || params.get("exam") || "";
            var select = byId("stats-exam-select");
            if (select && targetExam) {
                select.value = String(targetExam);
                updateStatsByExam();
            }
        }
    }

    function educatorApplyInPageUrl(targetHref) {
        try {
            var parsed = new URL(targetHref, window.location.origin);
            if (parsed.origin !== window.location.origin) return false;
            if (parsed.pathname !== window.location.pathname) return false;
            if (!isEducatorDashboardPath(parsed.pathname)) return false;
            var targetView = normalizeTopViewName(parsed.searchParams.get("vista") || parsed.searchParams.get("view") || "home");
            if (parsed.searchParams.get("editar") || parsed.searchParams.get("edit")) return false;
            if (targetView !== "stats" && (parsed.searchParams.get("examen") || parsed.searchParams.get("exam"))) return false;
            if (
                currentTopView === "creator" &&
                targetView !== "creator" &&
                typeof window.creatorGuardNavigation === "function" &&
                typeof window.creatorHasActiveCreationProgress === "function" &&
                window.creatorHasActiveCreationProgress()
            ) {
                window.creatorGuardNavigation(function () {
                    window.location.assign(parsed.href);
                }, { mode: "back" });
                return true;
            }
            var targetSubview = targetView === "evaluations"
                ? normalizeEvalSubtab(parsed.searchParams.get("subvista") || parsed.searchParams.get("subview") || "monitoreo")
                : undefined;
            window.history.replaceState(
                { educatorView: targetView, educatorSubview: targetSubview },
                "",
                parsed.href
            );
            applyEducatorUrlState(parsed);
            return true;
        } catch (_) {
            return false;
        }
    }

    function toggleElement(panelId, chevronId) {
        var panel = byId(panelId);
        if (!panel) return;
        panel.classList.toggle("hidden");
        var chevron = byId(chevronId);
        if (chevron) chevron.classList.toggle("rotate-180");
    }

    function setAccordionOpenState(panelId, chevronId, isOpen) {
        var panel = byId(panelId);
        if (!panel) return;
        panel.classList.toggle("hidden", !isOpen);
        var chevron = byId(chevronId);
        if (chevron) chevron.classList.toggle("rotate-180", isOpen);
    }

    function toggleAcademicYearAccordion(elementId) {
        var panel = byId("year-" + elementId + "-panel");
        var chevron = byId("year-" + elementId + "-chevron");
        if (!panel || !chevron) return;
        var shouldOpen = panel.classList.contains("hidden");
        var scope = (panel.closest && panel.closest("[data-subject-accordion-card]")) || document;
        scope.querySelectorAll('[id^="year-"][id$="-panel"]').forEach(function (otherPanel) {
            setAccordionOpenState(
                otherPanel.id,
                otherPanel.id.replace(/-panel$/, "-chevron"),
                false
            );
        });
        setAccordionOpenState(panel.id, chevron.id, shouldOpen);
    }

    function setAllSectionsCollapsed(shouldCollapse) {
        document.querySelectorAll(".section-collapsible-body").forEach(function (body) {
            body.classList.toggle("hidden", shouldCollapse);
        });
        document.querySelectorAll(".section-collapse-chevron").forEach(function (chevron) {
            chevron.classList.toggle("rotate-180", !shouldCollapse);
        });
    }

    function openEducatorModal(id) {
        var modal = byId(id);
        if (!modal || !modal.classList.contains("educator-modal")) return;
        modal.classList.remove("hidden");
        modal.classList.add("flex");
    }

    function closeEducatorModal(element) {
        var modal = element && element.closest ? element.closest(".educator-modal") : null;
        if (!modal) return;
        modal.classList.add("hidden");
        modal.classList.remove("flex");
        if (window.location.hash === "#" + modal.id) {
            window.history.replaceState(null, "", window.location.pathname + window.location.search);
        }
    }

    function closeModalById(id) {
        closeEducatorModal(byId(id));
    }

    var SUMMARY_FILTER_TITLES = {
        active: "En curso",
        drafts: "Borradores",
        grading: "Por calificar"
    };

    function setSummaryBadgeVisual(selected) {
        ["active", "drafts", "grading"].forEach(function (key) {
            var badge = byId("badge-" + key);
            if (!badge) return;
            var isSelected = Boolean(selected) && key === selected;
            badge.setAttribute("aria-selected", isSelected ? "true" : "false");
            if (isSelected) {
                badge.className = "px-3 py-1.5 bg-charcoal text-white border border-charcoal rounded-lg text-xs font-bold transition-colors cursor-pointer whitespace-nowrap";
            } else {
                badge.className = "px-3 py-1.5 bg-neutral-100 hover:bg-neutral-200 text-neutral-800 border border-transparent rounded-lg text-xs font-bold transition-colors cursor-pointer whitespace-nowrap";
            }
        });
    }

    function applySummaryFilter(filterType) {
        var resolved = filterType && SUMMARY_FILTER_TITLES[filterType] ? filterType : null;
        var isExpanded = Boolean(resolved);
        activeSummaryFilter = resolved;
        var panel = byId("home-inline-summary-panel");
        if (panel) {
            panel.setAttribute("data-summary-expanded", isExpanded ? "true" : "false");
            panel.classList.toggle("is-collapsed", !isExpanded);
        }
        var titleEl = byId("home-summary-panel-title");
        if (titleEl) {
            titleEl.textContent = resolved ? SUMMARY_FILTER_TITLES[resolved] : "Evaluaciones";
        }
        var content = byId("home-inline-summary-content");
        if (content) {
            content.scrollTop = 0;
            content.classList.toggle("hidden", !isExpanded);
            content.querySelectorAll("[data-summary-filter]").forEach(function (block) {
                block.classList.toggle("hidden", !isExpanded || block.getAttribute("data-summary-filter") !== resolved);
            });
        }
        setSummaryBadgeVisual(resolved);
    }

    function handleSummaryBadgeClick(filterType) {
        var homeSection = byId("view-home");
        var wasOnHome = Boolean(homeSection && homeSection.classList.contains("active"));
        if (switchTopView("home") === false) {
            return;
        }
        closeModalById("summary-badge-modal");
        var nextFilter = activeSummaryFilter === filterType ? null : (filterType || null);
        applySummaryFilter(nextFilter);
        var panel = byId("home-inline-summary-panel");
        if (panel && (!wasOnHome || nextFilter)) {
            panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
    }

    function openSectionStudents(grade, section) {
        modalRosterGrade = grade || "";
        modalRosterSection = section || "";
        var title = byId("students-modal-title");
        if (title) title.textContent = "Estudiantes · " + grade + " - Sección " + section;
        var tbody = byId("students-modal-tbody");
        if (!tbody) {
            openEducatorModal("students-modal");
            return;
        }
        if (rosterOriginalHtml === null) rosterOriginalHtml = tbody.innerHTML;
        var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-grade]"));
        if (!rows.length) {
            var directory = readJson("directory-data") || [];
            tbody.innerHTML = "";
            var index = 0;
            directory.forEach(function (entry) {
                (entry.students || []).forEach(function (student) {
                    index += 1;
                    var tr = textNode("tr");
                    tr.setAttribute("data-grade", entry.grade || "");
                    tr.setAttribute("data-section", entry.section || "");
                    tr.appendChild(textNode("td", "px-4 py-2.5 text-neutral-400 font-bold", String(index).padStart(2, "0")));
                    tr.appendChild(textNode("td", "px-4 py-2.5 font-bold text-neutral-900", student.name));
                    tr.appendChild(textNode("td", "px-4 py-2.5 text-neutral-500", student.id_number || "—"));
                    var statusTd = textNode("td", "px-4 py-2.5 text-right");
                    var pill = student.id_number
                        ? textNode("span", "inline-flex items-center rounded-full bg-neutral-100 border border-neutral-200 px-2.5 py-0.5 text-[10px] font-bold text-neutral-700", "Activo")
                        : textNode("span", "loyola-status-pill loyola-status-pill-pending inline-flex items-center rounded-full bg-loyola px-2.5 py-0.5 text-[10px] font-bold text-white", "Pendiente");
                    statusTd.appendChild(pill);
                    tr.appendChild(statusTd);
                    tbody.appendChild(tr);
                });
            });
            rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-grade]"));
        } else {
            tbody.innerHTML = rosterOriginalHtml;
            rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-grade]"));
        }
        var shown = 0;
        rows.forEach(function (row) {
            var matches = (!grade || row.getAttribute("data-grade") === grade) &&
                (!section || row.getAttribute("data-section") === section);
            row.classList.toggle("hidden", !matches);
            if (matches) {
                shown += 1;
                var numCell = row.querySelector("td");
                if (numCell) numCell.textContent = String(shown).padStart(2, "0");
            }
        });
        var subEl = byId("students-modal-subtitle");
        if (subEl) {
            subEl.textContent = shown + (shown === 1 ? " estudiante registrado en la sección" : " estudiantes registrados en la sección");
        }
        if (!shown && rows.length) {
            tbody.appendChild(textNode("tr", null));
            var emptyRow = tbody.lastChild;
            var cell = textNode("td", "px-4 py-6 text-center text-neutral-500", "No hay estudiantes registrados en esta sección.");
            cell.setAttribute("colspan", "4");
            emptyRow.appendChild(cell);
        }
        openEducatorModal("students-modal");
    }

    function goFromStudentsToEvaluations() {
        closeModalById("students-modal");
        openSectionEvaluations(modalRosterGrade, modalRosterSection, "list");
    }

    function setFilterValue(id, value) {
        var select = byId(id);
        if (!select || value === undefined || value === null) return false;
        var target = String(value).trim();
        var options = Array.prototype.slice.call(select.options || []);
        var exact = options.find(function (option) { return (option.value || "").trim() === target; });
        if (exact) {
            select.value = exact.value;
            return true;
        }
        var ci = options.find(function (option) { return (option.value || "").trim().toLowerCase() === target.toLowerCase(); });
        if (ci) {
            select.value = ci.value;
            return true;
        }
        return false;
    }

    function getBrowserLocalTodayIso() {
        var now = new Date();
        var y = now.getFullYear();
        var m = String(now.getMonth() + 1).padStart(2, "0");
        var d = String(now.getDate()).padStart(2, "0");
        return y + "-" + m + "-" + d;
    }

    function getActiveTodayIso() {
        var localToday = getBrowserLocalTodayIso();
        var creatorRoot = byId("view-creator");
        var homeRoot = byId("view-home");
        var serverToday = (creatorRoot && creatorRoot.getAttribute("data-today")) ||
            (homeRoot && homeRoot.getAttribute("data-today")) || "";
        if (!serverToday) return localToday;
        return serverToday > localToday ? serverToday : localToday;
    }

    function initHomeGreeting() {
        var el = byId("home-greeting-text");
        if (!el) return;
        var rawName = (el.getAttribute("data-educator-first-name") || el.getAttribute("data-educator-name") || "").trim();
        var firstName = rawName.split(/\s+/)[0] || rawName;
        if (firstName) {
            el.textContent = "Hola, profesor " + firstName + ".";
        }
    }

    function getDefaultEducatorSubject() {
        var home = byId("view-home");
        var evals = byId("view-evaluations");
        var fromAttr = (home && home.getAttribute("data-default-subject")) ||
            (evals && evals.getAttribute("data-default-subject")) || "";
        if (fromAttr) return fromAttr;
        var subjectEl = byId("creator-subject");
        if (subjectEl && subjectEl.options && subjectEl.options.length) {
            return subjectEl.options[0].value || "";
        }
        return "";
    }

    function openGeneralCreateModal(event) {
        if (event && event.preventDefault) event.preventDefault();
        var defaultSubject = getDefaultEducatorSubject();
        window._creatorContext = {
            subject: defaultSubject,
            grade: "",
            section: "",
            date: getActiveTodayIso()
        };
        var confirmMsg = byId("confirm-create-msg");
        if (confirmMsg) {
            confirmMsg.textContent = "¿Desea crear una nueva prueba?";
        }
        openEducatorModal("confirm-create-modal");
    }

    function openCreateFromEvaluationsView() {
        var prev = window._creatorContext || {};
        var hYear = historyState.grade && historyState.grade !== "ALL" ? historyState.grade : "";
        var hSec = historyState.section && historyState.section !== "ALL" ? historyState.section : "";
        var yearFilter = byId("grading-year-filter");
        var secFilter = byId("grading-section-filter");
        var grade = hYear || prev.grade || (yearFilter && yearFilter.value && yearFilter.value !== "ALL" ? yearFilter.value : "");
        var section = hSec || prev.section || (secFilter && secFilter.value && secFilter.value !== "ALL" ? secFilter.value : "");
        var subject = prev.subject || getDefaultEducatorSubject();
        window._creatorContext = {
            subject: subject,
            grade: grade,
            section: section,
            date: prev.date || ""
        };
        var confirmMsg = byId("confirm-create-msg");
        if (confirmMsg) {
            if (grade && section) {
                confirmMsg.textContent = "¿Desea crear una nueva prueba para " + grade + " - Sección " + section + (subject ? " · " + subject : "") + "?";
            } else {
                confirmMsg.textContent = "¿Desea crear una nueva prueba?";
            }
        }
        openEducatorModal("confirm-create-modal");
    }

    function openCreatorWithContext(ctx) {
        var context = ctx || window._creatorContext || {};
        if (typeof window.creatorClearRecovery === "function") {
            window.creatorClearRecovery({ resetToken: true });
        }
        if (typeof window.creatorResetForNew === "function") {
            window.creatorResetForNew();
        }
        if (typeof switchTopView === "function") {
            switchTopView("creator", true);
        }
        if (window.history && typeof window.history.replaceState === "function") {
            try {
                var cleanHref = getDashboardBasePath() + "?vista=creador";
                window.history.replaceState({ educatorView: "creator" }, "", cleanHref);
            } catch (_) {}
        }
        var subjectEl = byId("creator-subject");
        var gradeEl = byId("creator-grade");
        var sectionEl = byId("creator-section");
        var dateEl = byId("creator-date");
        var today = getActiveTodayIso();
        if (dateEl && today) {
            dateEl.setAttribute("min", today);
        }

        var chosenSubject = context.subject || getDefaultEducatorSubject();
        if (subjectEl && chosenSubject) {
            setFilterValue("creator-subject", chosenSubject);
        }
        if (gradeEl) {
            if (context.grade) {
                if (!setFilterValue("creator-grade", context.grade)) {
                    var extraGradeOpt = document.createElement("option");
                    extraGradeOpt.value = context.grade;
                    extraGradeOpt.textContent = context.grade;
                    gradeEl.appendChild(extraGradeOpt);
                    gradeEl.value = context.grade;
                }
            } else {
                gradeEl.value = "";
            }
            refreshCreatorSections(false);
            if (typeof window.creatorSyncSectionsForGrade === "function") {
                window.creatorSyncSectionsForGrade();
            }
        }
        if (sectionEl) {
            if (context.section) {
                sectionEl.disabled = false;
                if (typeof window.creatorSetSectionValue === "function") {
                    window.creatorSetSectionValue(context.section);
                } else {
                    setFilterValue("creator-section", context.section);
                }
                sectionEl.dispatchEvent(new Event("change", { bubbles: true }));
            } else if (!context.grade) {
                sectionEl.value = "";
            }
        }
        if (dateEl) {
            var targetDate = (context.date || "").trim();
            if (targetDate) {
                if (today && targetDate < today) {
                    dateEl.value = today;
                    var feedback = byId("creator-feedback");
                    if (feedback) {
                        feedback.textContent = "No se pueden crear evaluaciones en fechas pasadas (" + formatDateDisplay(targetDate) + "). Se estableció la fecha de hoy.";
                        feedback.className = "text-xs font-bold px-3.5 py-2.5 rounded-lg border bg-red-50 border-red-200 text-red-700";
                        if (typeof window.loyolaScheduleAutoDismiss === "function") {
                            window.loyolaScheduleAutoDismiss(feedback, NOTIFICATION_AUTO_DISMISS_MS, function (el) {
                                el.classList.add("hidden");
                                el.classList.remove("loyola-alert-dismissing");
                            });
                        } else {
                            if (creatorPastDateFeedbackTimer !== null) {
                                window.clearTimeout(creatorPastDateFeedbackTimer);
                            }
                            creatorPastDateFeedbackTimer = window.setTimeout(function () {
                                creatorPastDateFeedbackTimer = null;
                                if (feedback) feedback.classList.add("hidden");
                            }, NOTIFICATION_AUTO_DISMISS_MS);
                        }
                    }
                } else {
                    dateEl.value = targetDate;
                }
            } else if (today) {
                dateEl.value = today;
            }
            dateEl.dispatchEvent(new Event("change", { bubbles: true }));
        }
        if (typeof window.creatorSyncMeta === "function") {
            window.creatorSyncMeta();
        }
        if (typeof window.creatorSyncCustomSelects === "function") {
            window.creatorSyncCustomSelects();
        }
        if (typeof window.creatorWriteRecovery === "function") {
            window.creatorWriteRecovery({ assignTempTitle: false });
        }
    }

    function syncYearScopedSectionSelect(sectionSelectId, selectedYear, desiredSection) {
        var sectionSelect = byId(sectionSelectId);
        if (!sectionSelect) return "ALL";
        var year = selectedYear || "ALL";
        var targetSection = desiredSection || "ALL";
        var seenWhenAll = {};
        var options = Array.prototype.slice.call(sectionSelect.options || []);
        var matchedOption = null;

        options.forEach(function (option) {
            var val = (option.value || "").trim();
            if (val === "ALL") {
                option.hidden = false;
                option.disabled = false;
                return;
            }
            var optionYear = (option.getAttribute("data-year") || "").trim();
            var visible = false;
            if (year === "ALL") {
                if (!seenWhenAll[val]) {
                    seenWhenAll[val] = true;
                    visible = true;
                }
            } else {
                visible = !optionYear || optionYear === year;
            }
            option.hidden = !visible;
            option.disabled = !visible;
            if (visible && targetSection !== "ALL" && val === targetSection && !matchedOption) {
                matchedOption = option;
            }
        });

        if (targetSection !== "ALL" && matchedOption) {
            matchedOption.selected = true;
            return matchedOption.value;
        }
        var allOpt = options.find(function (o) { return o.value === "ALL"; });
        if (allOpt) allOpt.selected = true;
        sectionSelect.value = "ALL";
        return "ALL";
    }

    function updateEvaluationsHeading(grade, section) {
        var heading = byId("eval-section-heading");
        if (!heading) return;
        var hasGrade = Boolean(grade && grade !== "ALL");
        var hasSection = Boolean(section && section !== "ALL");
        if (hasGrade && hasSection) {
            heading.textContent = "Evaluaciones · " + grade + " - Sección " + section;
        } else if (hasGrade) {
            heading.textContent = "Evaluaciones · " + grade;
        } else if (hasSection) {
            heading.textContent = "Evaluaciones · Sección " + section;
        } else {
            heading.textContent = "Evaluaciones";
        }
    }

    function renderHistoryRows() {
        var tbody = byId("history-exams-tbody");
        if (!tbody) return;
        var rows = Array.prototype.slice.call(tbody.querySelectorAll(".history-exam-row"));
        var grade = historyState.grade || "ALL";
        var section = historyState.section || "ALL";
        var visibleCount = 0;

        rows.forEach(function (row) {
            var rowGrade = (row.getAttribute("data-grade") || "").trim();
            var rowSection = (row.getAttribute("data-section") || "").trim();
            var rowSections = rowSection
                ? rowSection.split(",").map(function (s) { return s.trim(); }).filter(Boolean)
                : [];
            var matchGrade = grade === "ALL" || rowGrade === grade;
            var matchSection = section === "ALL" || rowSection === section || rowSections.indexOf(section) >= 0;
            var matches = matchGrade && matchSection;
            row.classList.toggle("hidden", !matches);
            if (matches) visibleCount += 1;
        });

        var emptyRow = byId("history-filtered-empty");
        var emptyCell = byId("history-filtered-empty-cell");
        if (emptyRow) {
            var showEmpty = rows.length > 0 && visibleCount === 0;
            emptyRow.classList.toggle("hidden", !showEmpty);
            if (showEmpty && emptyCell) {
                if (grade !== "ALL" && section !== "ALL") {
                    emptyCell.textContent = "No hay evaluaciones registradas para " + grade + " - Sección " + section + ".";
                } else if (grade !== "ALL") {
                    emptyCell.textContent = "No hay evaluaciones registradas para " + grade + ".";
                } else {
                    emptyCell.textContent = "No hay evaluaciones registradas para este filtro.";
                }
            }
        }

        var summary = byId("history-volume-summary");
        if (summary) {
            summary.textContent = visibleCount + (visibleCount === 1 ? " evaluación" : " evaluaciones");
        }
        var resetBtn = byId("history-reset-filter-btn");
        if (resetBtn) {
            resetBtn.classList.toggle("hidden", grade === "ALL" && section === "ALL");
        }
        renderMonitorRows();
    }

    function renderMonitorRows() {
        var tbody = byId("monitor-submissions-tbody");
        if (!tbody) return;
        var rows = Array.prototype.slice.call(tbody.querySelectorAll(".monitor-submission-row"));
        var grade = historyState.grade || "ALL";
        var section = historyState.section || "ALL";
        var visible = 0;
        rows.forEach(function (row) {
            var rGrade = (row.getAttribute("data-grade") || "").trim();
            var rSection = (row.getAttribute("data-section") || "").trim();
            var rSections = rSection
                ? rSection.split(",").map(function (s) { return s.trim(); }).filter(Boolean)
                : [];
            var matches = (grade === "ALL" || rGrade === grade) && (section === "ALL" || rSection === section || rSections.indexOf(section) >= 0);
            row.classList.toggle("hidden", !matches);
            if (matches) visible += 1;
        });
        var serverEmpty = byId("monitor-server-empty");
        if (serverEmpty) {
            serverEmpty.classList.toggle("hidden", rows.length > 0);
        }
        var emptyRow = byId("monitor-filtered-empty");
        if (emptyRow) {
            emptyRow.classList.toggle("hidden", !(rows.length > 0 && visible === 0));
        }
    }

    function isDashboardMonitorActive() {
        var evalSection = byId("view-evaluations");
        var monitorView = byId("eval-subview-monitor");
        var tbody = byId("monitor-submissions-tbody");
        if (!evalSection || !monitorView || !tbody || document.hidden) return false;
        return (
            currentTopView === "evaluations" &&
            currentEvalSubtab === "monitor" &&
            evalSection.classList.contains("active") &&
            !monitorView.classList.contains("hidden")
        );
    }

    function setDashboardMonitorText(el, value) {
        var next = value == null ? "" : String(value);
        if (el && el.textContent !== next) {
            el.textContent = next;
        }
    }

    function buildOrUpdateDashboardMonitorRow(row, item) {
        row.className = "monitor-submission-row";
        row.setAttribute("data-monitor-sub-id", String(item.id));
        row.setAttribute("data-grade", item.grade || "");
        row.setAttribute("data-section", item.section || "");

        if (row.children.length !== 3) {
            row.innerHTML = "";
            var tdStudent = document.createElement("td");
            tdStudent.className = "px-5 py-3 font-bold text-neutral-900";
            var tdStatus = document.createElement("td");
            tdStatus.className = "px-5 py-3 text-neutral-700 font-semibold";
            var tdScore = document.createElement("td");
            tdScore.className = "px-5 py-3 font-bold";
            row.append(tdStudent, tdStatus, tdScore);
        }

        var cells = row.children;
        var studentSig = (item.name || "") + "|" + (item.grade || "") + "|" + (item.section || "") + "|" + (item.exam_title || "");
        if (cells[0].getAttribute("data-sig") !== studentSig) {
            cells[0].setAttribute("data-sig", studentSig);
            cells[0].innerHTML = "";
            cells[0].appendChild(document.createTextNode((item.name || "") + " "));
            var meta = document.createElement("span");
            meta.className = "text-[10px] font-normal text-neutral-500";
            meta.textContent = "· " + (item.grade || "") + " - Sec. " + (item.section || "") + " · " + (item.exam_title || "");
            cells[0].appendChild(meta);
        }

        var statusText = (item.status_label || item.status_code || "Entregada") + (item.is_late ? " · Tardío" : "");
        setDashboardMonitorText(cells[1], statusText);

        var maxLabel = item.max_points_es || "20";
        var scoreSig = item.score_es != null ? ("s:" + item.score_es + "/" + maxLabel) : ("st:" + (item.status || ""));
        if (cells[2].getAttribute("data-sig") !== scoreSig) {
            cells[2].setAttribute("data-sig", scoreSig);
            cells[2].innerHTML = "";
            if (item.score_es != null) {
                cells[2].textContent = item.score_es + " / " + maxLabel;
            } else {
                var span = document.createElement("span");
                span.className = item.status === "in_progress" ? "text-neutral-400 font-semibold" : "text-neutral-500 font-semibold";
                span.textContent = item.status === "in_progress" ? "En curso" : "Pendiente";
                cells[2].appendChild(span);
            }
        }
    }

    function applyDashboardMonitorPayload(payload) {
        if (!payload || !payload.ok) return;
        var monitorView = byId("eval-subview-monitor");
        var tbody = byId("monitor-submissions-tbody");
        if (!monitorView || !tbody) return;

        var mainEl = byId("main-content");
        var scrollWrap = tbody.closest(".loyola-roster-scroll");
        var mainScrollTop = mainEl ? mainEl.scrollTop : 0;
        var tableScrollTop = scrollWrap ? scrollWrap.scrollTop : 0;
        var tableScrollLeft = scrollWrap ? scrollWrap.scrollLeft : 0;

        var counts = payload.counts || {};
        var inProgEl = monitorView.querySelector('[data-dashboard-monitor-count="in_progress"]');
        if (inProgEl && counts.in_progress !== undefined && counts.student_count !== undefined) {
            setDashboardMonitorText(inProgEl, counts.in_progress + " / " + counts.student_count);
        }
        var subEl = monitorView.querySelector('[data-dashboard-monitor-count="submitted"]');
        if (subEl && counts.submitted !== undefined) {
            setDashboardMonitorText(subEl, counts.submitted);
        }
        var durEl = monitorView.querySelector('[data-dashboard-monitor-count="duration"]');
        if (durEl && counts.active_duration_minutes !== undefined) {
            setDashboardMonitorText(durEl, counts.active_duration_minutes + " min");
        }
        var updatedEl = monitorView.querySelector("[data-dashboard-monitor-updated]");
        if (updatedEl && payload.updated_at) {
            var dt = new Date(payload.updated_at);
            setDashboardMonitorText(updatedEl, Number.isNaN(dt.getTime()) ? payload.updated_at : dt.toLocaleTimeString());
        }

        var items = Array.isArray(payload.submissions) ? payload.submissions : [];
        var existingById = new Map();
        Array.prototype.slice.call(tbody.querySelectorAll(".monitor-submission-row")).forEach(function (row) {
            var id = row.getAttribute("data-monitor-sub-id");
            if (id) existingById.set(id, row);
            else row.remove();
        });

        var anchor = byId("monitor-server-empty") || byId("monitor-filtered-empty") || null;
        var desired = [];
        items.forEach(function (item) {
            var key = String(item.id);
            var row = existingById.get(key);
            if (!row) {
                row = document.createElement("tr");
            }
            buildOrUpdateDashboardMonitorRow(row, item);
            desired.push(row);
            existingById.delete(key);
        });

        existingById.forEach(function (stale) {
            stale.remove();
        });

        desired.forEach(function (row, idx) {
            var current = tbody.children[idx];
            if (current !== row) {
                tbody.insertBefore(row, current || anchor);
            }
        });

        renderMonitorRows();

        if (mainEl && mainEl.scrollTop !== mainScrollTop) mainEl.scrollTop = mainScrollTop;
        if (scrollWrap) {
            if (scrollWrap.scrollTop !== tableScrollTop) scrollWrap.scrollTop = tableScrollTop;
            if (scrollWrap.scrollLeft !== tableScrollLeft) scrollWrap.scrollLeft = tableScrollLeft;
        }
    }

    async function fetchDashboardMonitor() {
        var monitorView = byId("eval-subview-monitor");
        var baseUrl = monitorView && monitorView.getAttribute("data-monitor-url");
        if (!baseUrl || dashboardMonitorLoading || !isDashboardMonitorActive()) return;

        var params = new URLSearchParams();
        if (historyState.grade && historyState.grade !== "ALL") params.set("grado", historyState.grade);
        if (historyState.section && historyState.section !== "ALL") params.set("seccion", historyState.section);
        var url = baseUrl + (params.toString() ? ("?" + params.toString()) : "");

        dashboardMonitorLoading = true;
        var controller = typeof AbortController === "function" ? new AbortController() : null;
        dashboardMonitorAbort = controller;
        try {
            var response = await fetch(url, {
                headers: { Accept: "application/json" },
                credentials: "same-origin",
                cache: "no-store",
                signal: controller ? controller.signal : undefined
            });
            if (response.ok && isDashboardMonitorActive()) {
                applyDashboardMonitorPayload(await response.json());
            }
        } catch (_) {
            // Preserve current UI state on transient errors or abort
        } finally {
            if (dashboardMonitorAbort === controller) {
                dashboardMonitorAbort = null;
            }
            dashboardMonitorLoading = false;
        }
    }

    function stopDashboardMonitorPolling() {
        if (dashboardMonitorTimer !== null) {
            window.clearInterval(dashboardMonitorTimer);
            dashboardMonitorTimer = null;
        }
        if (dashboardMonitorAbort) {
            try { dashboardMonitorAbort.abort(); } catch (_) {}
            dashboardMonitorAbort = null;
        }
        dashboardMonitorLoading = false;
    }

    function startDashboardMonitorPolling() {
        stopDashboardMonitorPolling();
        if (!isDashboardMonitorActive()) return;
        fetchDashboardMonitor();
        dashboardMonitorTimer = window.setInterval(fetchDashboardMonitor, DASHBOARD_MONITOR_POLL_MS);
    }

    function syncDashboardMonitorLifecycle() {
        if (isDashboardMonitorActive()) {
            startDashboardMonitorPolling();
        } else {
            stopDashboardMonitorPolling();
        }
    }

    function applyEvaluationsScope(grade, section, syncUrl) {
        var evalRoot = byId("view-evaluations");
        var normGrade = (grade && grade !== "ALL") ? String(grade).trim() : "ALL";
        var normSection = (section && section !== "ALL") ? String(section).trim() : "ALL";

        if (evalRoot && evalRoot.getAttribute("data-server-filtered") === "true") {
            var initG = (evalRoot.getAttribute("data-initial-grade") || "").trim() || "ALL";
            var initS = (evalRoot.getAttribute("data-initial-section") || "").trim() || "ALL";
            if (normGrade !== initG || normSection !== initS) {
                var nextParams = new URLSearchParams();
                nextParams.set("vista", "evaluaciones");
                nextParams.set("subvista", toSpanishEvalSubtab(currentEvalSubtab || "monitor"));
                if (normGrade !== "ALL") nextParams.set("grado", normGrade);
                if (normSection !== "ALL") nextParams.set("seccion", normSection);
                window.location.assign(window.location.pathname + "?" + nextParams.toString());
                return;
            }
        }

        historyState.grade = normGrade;
        historyState.section = normSection;

        setFilterValue("history-year-filter", normGrade);
        historyState.section = syncYearScopedSectionSelect("history-section-filter", normGrade, normSection);

        setFilterValue("grading-year-filter", normGrade);
        syncYearScopedSectionSelect("grading-section-filter", normGrade, historyState.section);

        document.querySelectorAll('form[data-delete-exam-form="true"], form[data-empty-trash-form="true"], form[data-restore-exam-form="true"], form[data-restore-all-trash-form="true"], form[data-purge-exam-form="true"]').forEach(function (form) {
            var gInput = form.querySelector('input[name="grade"]');
            var sInput = form.querySelector('input[name="section"]');
            if (gInput) gInput.value = normGrade !== "ALL" ? normGrade : "";
            if (sInput) sInput.value = historyState.section !== "ALL" ? historyState.section : "";
        });

        var defaultSubject = getDefaultEducatorSubject();
        window._creatorContext = {
            subject: defaultSubject,
            grade: normGrade !== "ALL" ? normGrade : "",
            section: historyState.section !== "ALL" ? historyState.section : "",
            date: ""
        };
        var confirmMsg = byId("confirm-create-msg");
        if (confirmMsg) {
            if (normGrade !== "ALL" && historyState.section !== "ALL") {
                var subjectPart = defaultSubject ? (" · " + defaultSubject) : "";
                confirmMsg.textContent = "¿Desea crear una nueva prueba para " + normGrade + " - Sección " + historyState.section + subjectPart + "?";
            } else {
                confirmMsg.textContent = "¿Desea crear una nueva prueba?";
            }
        }

        updateEvaluationsHeading(normGrade, historyState.section);
        syncDirectGradingLink(normGrade, historyState.section);
        renderHistoryRows();
        gradingState.subPage = 1;
        renderGradingRows();
        if (isDashboardMonitorActive()) {
            fetchDashboardMonitor();
        }

        if (syncUrl && window.history && typeof window.history.replaceState === "function") {
            var urlParams = new URLSearchParams(window.location.search);
            urlParams.delete("view");
            urlParams.delete("subview");
            urlParams.delete("grade");
            urlParams.delete("section");
            urlParams.set("vista", "evaluaciones");
            urlParams.set("subvista", toSpanishEvalSubtab(currentEvalSubtab || "monitor"));
            if (normGrade !== "ALL") urlParams.set("grado", normGrade);
            else urlParams.delete("grado");
            if (historyState.section !== "ALL") urlParams.set("seccion", historyState.section);
            else urlParams.delete("seccion");
            var targetHref = window.location.pathname + "?" + urlParams.toString();
            var prevState = (window.history.state && typeof window.history.state === "object")
                ? Object.assign({}, window.history.state)
                : {};
            prevState.educatorView = "evaluations";
            prevState.educatorSubview = currentEvalSubtab || "monitor";
            window.history.replaceState(prevState, "", targetHref);
            if (typeof window.portalPushNavUrl === "function") {
                window.portalPushNavUrl(targetHref, true);
            }
        }
    }

    function handleHistoryYearChange() {
        var yearSelect = byId("history-year-filter");
        var year = yearSelect ? yearSelect.value : "ALL";
        var sectionSelect = byId("history-section-filter");
        var currentSec = sectionSelect ? sectionSelect.value : "ALL";
        var validSec = syncYearScopedSectionSelect("history-section-filter", year, currentSec);
        applyEvaluationsScope(year, validSec, true);
    }

    function handleHistoryFilterChange() {
        var yearSelect = byId("history-year-filter");
        var sectionSelect = byId("history-section-filter");
        var year = yearSelect ? yearSelect.value : "ALL";
        var sec = sectionSelect ? sectionSelect.value : "ALL";
        applyEvaluationsScope(year, sec, true);
    }

    function resetHistoryFilters() {
        applyEvaluationsScope("ALL", "ALL", true);
    }

    function openAllEvaluations() {
        if (switchTopView("evaluations") === false) {
            return;
        }
        var wasTrash = currentEvalSubtab === "trash";
        applyEvaluationsScope("ALL", "ALL", true);
        switchEvalSubtab("monitor", { skipHistoryPush: !wasTrash, replaceHistory: wasTrash });
    }

    function openExamRowInGrading(grade, section) {
        var targetGrade = grade || historyState.grade || "ALL";
        var targetSection = section || historyState.section || "ALL";
        window.location.assign(getDirectGradingHref(targetGrade, targetSection));
    }

    function openSectionEvaluations(grade, section, initialSubtab) {
        if (String(initialSubtab || "").trim().toLowerCase() === "grading") {
            window.location.assign(getDirectGradingHref(grade || "ALL", section || "ALL"));
            return;
        }
        var targetSub = normalizeEvalSubtab(initialSubtab || "monitor");
        switchTopView("evaluations");
        applyEvaluationsScope(grade || "ALL", section || "ALL", true);
        switchEvalSubtab(targetSub, { skipHistoryPush: targetSub === "monitor" });
    }

    function leaveTrashToEvaluations() {
        var monitorHref = buildEvaluationsUrl("monitor", historyState.grade, historyState.section);
        switchTopView("evaluations", true, true);
        switchEvalSubtab("monitor", { skipHistoryPush: true });
        if (window.history && typeof window.history.replaceState === "function") {
            window.history.replaceState(
                { educatorView: "evaluations", educatorSubview: "monitor" },
                "",
                monitorHref
            );
        }
        if (typeof window.portalLeaveTrashToEvaluations === "function") {
            window.portalLeaveTrashToEvaluations(monitorHref);
        } else if (typeof window.portalPushNavUrl === "function") {
            window.portalPushNavUrl(monitorHref, true);
        }
    }

    function switchEvalSubtab(subtab, opts) {
        if (String(subtab || "").trim().toLowerCase() === "grading") {
            window.location.assign(getDirectGradingHref(historyState.grade, historyState.section));
            return;
        }
        var active = normalizeEvalSubtab(subtab);
        var skipHistoryPush = Boolean(opts && opts.skipHistoryPush);
        var replaceHistory = Boolean(opts && opts.replaceHistory);
        var prevSubtab = currentEvalSubtab;
        currentEvalSubtab = active;
        SUBTABS.forEach(function (tab) {
            var view = byId("eval-subview-" + tab);
            if (view) view.classList.toggle("hidden", tab !== active);
            var btn = byId("subtab-btn-" + tab);
            if (!btn) return;
            var isActive = tab === active;
            if (tab === "trash") {
                btn.classList.toggle("is-active", isActive);
                btn.setAttribute("aria-pressed", isActive ? "true" : "false");
                return;
            }
            btn.setAttribute("aria-selected", isActive ? "true" : "false");
            btn.classList.toggle("bg-charcoal", isActive);
            btn.classList.toggle("text-white", isActive);
            btn.classList.toggle("shadow-2xs", isActive);
            btn.classList.toggle("text-neutral-700", !isActive);
            btn.classList.toggle("hover:bg-white", !isActive);
        });
        if (active === "monitor") {
            renderHistoryRows();
            renderMonitorRows();
        }
        if (
            !skipHistoryPush &&
            window._educatorInitDone &&
            currentTopView === "evaluations" &&
            window.history &&
            typeof window.history.pushState === "function"
        ) {
            var targetHref = buildEvaluationsUrl(active, historyState.grade, historyState.section);
            var curParams = new URLSearchParams(window.location.search);
            var curView = normalizeTopViewName(curParams.get("vista") || curParams.get("view") || "home");
            var curSub = normalizeEvalSubtab(curParams.get("subvista") || curParams.get("subview") || "monitoreo");
            if (curView !== "evaluations" || curSub !== active || prevSubtab !== active) {
                if (replaceHistory && typeof window.history.replaceState === "function") {
                    window.history.replaceState(
                        { educatorView: "evaluations", educatorSubview: active },
                        "",
                        targetHref
                    );
                    if (typeof window.portalPushNavUrl === "function") {
                        window.portalPushNavUrl(targetHref, true);
                    }
                } else {
                    if (active === "trash" && typeof window.history.replaceState === "function") {
                        var monitorHref = buildEvaluationsUrl("monitor", historyState.grade, historyState.section);
                        window.history.replaceState(
                            { educatorView: "evaluations", educatorSubview: "monitor", fromPapeleraBack: true },
                            "",
                            monitorHref
                        );
                        if (typeof window.portalPushNavUrl === "function") {
                            window.portalPushNavUrl(monitorHref, true);
                        }
                    }
                    window.history.pushState(
                        {
                            educatorView: "evaluations",
                            educatorSubview: active,
                            papeleraArmed: active === "trash"
                        },
                        "",
                        targetHref
                    );
                    if (typeof window.portalPushNavUrl === "function") {
                        window.portalPushNavUrl(targetHref, false);
                    }
                }
            }
        }
        syncDashboardMonitorLifecycle();
    }

    function openCalendarDayModal(button) {
        if (!button) return;
        var day = button.getAttribute("data-day") || "";
        var grid = byId("calendar-days-grid");
        var month = (grid && grid.getAttribute("data-month")) || "";
        var yearMonth = (grid && grid.getAttribute("data-year-month")) || "";
        var selectedDate = button.getAttribute("data-date") ||
            (yearMonth && day ? (yearMonth + "-" + String(day).padStart(2, "0")) : "");
        var todayIso = getActiveTodayIso();
        var isPastDate = button.getAttribute("data-is-past") === "true" ||
            Boolean(selectedDate && todayIso && selectedDate < todayIso);
        var prevCtx = window._creatorContext || {};
        var allCalExams = readCalendarExamsData();
        var matchingDayExam = Array.isArray(allCalExams)
            ? allCalExams.find(function (e) { return e && selectedDate && e.date === selectedDate; })
            : null;
        var createBtn = byId("cal-modal-create-btn");
        if (createBtn) {
            createBtn.disabled = isPastDate;
            createBtn.classList.toggle("hidden", isPastDate);
        }
        if (!isPastDate) {
            window._creatorContext = {
                subject: (matchingDayExam && matchingDayExam.subject && matchingDayExam.subject !== "General" ? matchingDayExam.subject : "") || prevCtx.subject || getDefaultEducatorSubject(),
                grade: (matchingDayExam && matchingDayExam.grade) || prevCtx.grade || "",
                section: (matchingDayExam && matchingDayExam.section) || prevCtx.section || "",
                date: selectedDate
            };
        }
        var title = byId("cal-modal-title");
        if (title) title.textContent = selectedDate ? formatDateDisplay(selectedDate) : (day + " de " + month);
        var subtitle = byId("cal-modal-subtitle");
        var list = byId("cal-modal-list");
        var data = readJson("calendar-evaluations-data") || {};
        var items = [];
        if (selectedDate && Array.isArray(data[selectedDate])) {
            items = data[selectedDate].slice();
        } else {
            var suffix = "-" + String(day).padStart(2, "0");
            Object.keys(data).forEach(function (key) {
                if (key.endsWith(suffix) && Array.isArray(data[key])) items = items.concat(data[key]);
            });
        }
        if (subtitle) {
            if (isPastDate) {
                subtitle.textContent = items.length
                    ? items.length + " evaluación(es) en esta fecha (fecha pasada)"
                    : "Fecha pasada · Para crear una prueba elige hoy o una fecha futura";
            } else {
                subtitle.textContent = items.length
                    ? items.length + " evaluación(es) programada(s) en este día"
                    : "No hay evaluaciones registradas para este día";
            }
        }
        if (list) {
            list.innerHTML = "";
            if (!items.length) {
                list.appendChild(textNode("p", "text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded-xl p-4 text-center", isPastDate ? "Esta fecha ya pasó. Si creas una nueva evaluación, deberás elegir hoy o una fecha futura." : "Día sin evaluaciones programadas."));
            } else {
                items.forEach(function (item) {
                    var label = typeof item === "string" ? item : (item.title || "");
                    var examObj = (item && typeof item === "object" && item.id) ? item : null;
                    if (!examObj && Array.isArray(allCalExams)) {
                        examObj = allCalExams.find(function (e) {
                            return e && e.title === label && (!selectedDate || e.date === selectedDate);
                        }) || allCalExams.find(function (e) { return e && e.title === label; }) || null;
                    }
                    var card = textNode("div", "w-full text-left p-3 rounded-xl bg-neutral-50 border border-neutral-200 flex items-center justify-between gap-2");
                    card.appendChild(textNode("span", "font-bold text-neutral-900 block truncate", label));
                    if (examObj && examObj.id) {
                        var isDraft = examObj.state === "draft";
                        var actionLink = document.createElement("a");
                        actionLink.href = isDraft ? ("?vista=creador&editar=" + examObj.id) : (examObj.detail_url || ("/docente/evaluaciones/" + examObj.id + "/"));
                        actionLink.className = isDraft
                            ? "shrink-0 text-[11px] font-bold px-2.5 py-1 rounded-lg bg-neutral-900 text-white hover:bg-neutral-800"
                            : "shrink-0 text-[11px] font-bold px-2.5 py-1 rounded-lg bg-loyola text-white hover:bg-red-800";
                        actionLink.textContent = isDraft ? "Editar" : "Ver";
                        card.appendChild(actionLink);
                    }
                    list.appendChild(card);
                });
            }
            list.scrollTop = 0;
        }
        openEducatorModal("calendar-modal");
    }

    function openMonthCalendarModal(event) {
        if (event && event.preventDefault) event.preventDefault();
        var grid = byId("calendar-days-grid");
        var month = (grid && grid.getAttribute("data-month")) || "Calendario";
        var yearMonth = (grid && grid.getAttribute("data-year-month")) || "";
        var title = byId("cal-modal-title");
        if (title) title.textContent = month;
        var subtitle = byId("cal-modal-subtitle");
        var createBtn = byId("cal-modal-create-btn");
        if (createBtn) {
            createBtn.disabled = false;
            createBtn.classList.remove("hidden");
        }
        var allCalExams = readCalendarExamsData();
        var data = readJson("calendar-evaluations-data") || {};
        var monthExams = Array.isArray(allCalExams)
            ? allCalExams.filter(function (e) {
                return e && (!yearMonth || !e.date || e.date.indexOf(yearMonth) === 0);
            }).sort(function (a, b) {
                return String(a.date + " " + a.start_time).localeCompare(String(b.date + " " + b.start_time));
            })
            : [];
        var list = byId("cal-modal-list");
        if (list) {
            list.innerHTML = "";
            if (monthExams.length) {
                if (subtitle) {
                    subtitle.textContent = "Evaluaciones programadas en esta fecha · " + monthExams.length + " registrada(s)";
                }
                monthExams.forEach(function (examObj) {
                    var card = textNode("div", "w-full text-left p-3 rounded-xl bg-neutral-50 border border-neutral-200 flex items-center justify-between gap-2");
                    var copy = textNode("div", "min-w-0");
                    copy.appendChild(textNode("p", "text-xs font-bold text-neutral-900 truncate", examObj.title));
                    var meta = (examObj.date ? formatDateDisplay(examObj.date) : "") +
                        (examObj.start_time ? (" · " + examObj.start_time) : "") +
                        (examObj.grade ? (" · " + examObj.grade + (examObj.section ? (" - Sección " + examObj.section) : "")) : "");
                    copy.appendChild(textNode("p", "text-[11px] text-neutral-500 mt-0.5 truncate", meta));
                    card.appendChild(copy);
                    if (examObj.id) {
                        var isDraft = examObj.state === "draft";
                        var actionLink = document.createElement("a");
                        actionLink.href = isDraft ? ("?vista=creador&editar=" + examObj.id) : (examObj.detail_url || ("/docente/evaluaciones/" + examObj.id + "/"));
                        actionLink.className = isDraft
                            ? "shrink-0 text-[11px] font-bold px-2.5 py-1 rounded-lg bg-neutral-900 text-white hover:bg-neutral-800"
                            : "shrink-0 text-[11px] font-bold px-2.5 py-1 rounded-lg bg-loyola text-white hover:bg-red-800";
                        actionLink.textContent = isDraft ? "Editar" : "Ver";
                        card.appendChild(actionLink);
                    }
                    list.appendChild(card);
                });
            } else {
                var dateKeys = Object.keys(data).sort();
                if (!dateKeys.length) {
                    if (subtitle) subtitle.textContent = "Evaluaciones programadas en esta fecha";
                    list.appendChild(textNode("p", "text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded-xl p-4 text-center", "No hay evaluaciones programadas este mes."));
                } else {
                    if (subtitle) subtitle.textContent = "Evaluaciones programadas en esta fecha";
                    dateKeys.forEach(function (dateKey) {
                        var card = textNode("div", "p-3 rounded-xl bg-neutral-50 border border-neutral-200");
                        card.appendChild(textNode("p", "text-xs font-bold text-neutral-900", dateKey));
                        (data[dateKey] || []).forEach(function (t) {
                            card.appendChild(textNode("p", "text-[11px] text-neutral-600 mt-1", typeof t === "string" ? t : (t.title || "")));
                        });
                        list.appendChild(card);
                    });
                }
            }
            list.scrollTop = 0;
        }
        openEducatorModal("calendar-modal");
    }

    function syncCalendarPastDates() {
        var grid = byId("calendar-days-grid");
        if (!grid) return;
        var todayIso = getActiveTodayIso();
        if (!todayIso) return;
        grid.querySelectorAll("button[data-date]").forEach(function (btn) {
            var iso = btn.getAttribute("data-date") || "";
            if (!iso) return;
            var inMonth = btn.getAttribute("data-in-month") !== "false";
            var isToday = iso === todayIso;
            var isPast = iso < todayIso;
            btn.setAttribute("data-is-today", isToday ? "true" : "false");
            btn.setAttribute("data-is-past", isPast ? "true" : "false");
            if (btn.parentElement) {
                btn.parentElement.setAttribute("data-is-today", isToday ? "true" : "false");
                btn.parentElement.setAttribute("data-is-past", isPast ? "true" : "false");
            }
            if (!inMonth) return;
            if (isToday) {
                btn.className = "absolute top-1 left-1 right-1 p-1.5 rounded-xl bg-charcoal text-white font-bold hover:bg-neutral-800 transition-colors z-10";
            } else if (isPast) {
                btn.className = "absolute top-1 left-1 right-1 p-1.5 rounded-xl calendar-day-past text-neutral-400 font-medium hover:bg-neutral-100/70 hover:text-neutral-500 transition-colors z-10";
            } else {
                btn.className = "absolute top-1 left-1 right-1 p-1.5 rounded-xl text-neutral-800 font-semibold hover:bg-neutral-100 transition-colors z-10";
            }
        });
    }

    // ============ Calendar Interactive Features ============
    var calendarExams = [];
    var draggedExamEvent = null;
    var dragOverDay = null;

    function readCalendarExamsData() {
        var el = byId("calendar-exams-data");
        if (!el) return [];
        try {
            return JSON.parse(el.textContent || "[]");
        } catch (error) {
            return [];
        }
    }

    function initCalendarInteractions() {
        calendarExams = readCalendarExamsData();
        syncCalendarPastDates();
        bindExamEventClicks();
    }

    function bindExamEventClicks() {
        document.querySelectorAll(".calendar-exam-event").forEach(function (eventEl) {
            eventEl.addEventListener("click", function (e) {
                e.stopPropagation();
                var examId = parseInt(eventEl.getAttribute("data-exam-id"), 10);
                openExamDetailModal(examId);
            });
            var examState = (eventEl.dataset.examState || "").toLowerCase();
            var isDraft = examState === "draft";
            eventEl.setAttribute("draggable", isDraft ? "true" : "false");
            if (isDraft) {
                eventEl.addEventListener("dragstart", handleDragStart);
                eventEl.addEventListener("dragend", handleDragEnd);
            }
        });

        // Bind drop zones (calendar day events containers)
        document.querySelectorAll(".calendar-day-events").forEach(function (dropZone) {
            dropZone.addEventListener("dragover", handleDragOver);
            dropZone.addEventListener("dragleave", handleDragLeave);
            dropZone.addEventListener("drop", handleDrop);
        });
    }

    function openExamDetailModal(examId) {
        var exam = calendarExams.find(function (e) { return e.id === examId; });
        if (!exam) return;

        var modal = byId("exam-detail-modal");
        if (!modal) return;

        // Populate modal
        byId("exam-detail-title").textContent = exam.title;
        byId("exam-detail-subject").textContent = exam.subject || "General";
        byId("exam-detail-grade-section").textContent = (exam.grade ? exam.grade + " - Sección " + exam.section : "General");
        byId("exam-detail-date").textContent = formatDateDisplay(exam.date);
        byId("exam-detail-time").textContent = exam.start_time + " - " + exam.end_time;
        byId("exam-detail-duration").textContent = exam.duration_minutes + " min";
        
        var stateEl = byId("exam-detail-state");
        var stateLabels = { draft: "Borrador", deployed: "Publicada", closed: "Cerrada" };
        stateEl.textContent = stateLabels[exam.state] || exam.state;
        
        var stateDot = byId("exam-detail-status-dot");
        stateDot.className = "w-3 h-3 rounded-full " +
            (exam.state === "deployed" && exam.is_active ? "bg-loyola" :
             exam.state === "deployed" ? "bg-charcoal" : "bg-neutral-400");

        byId("exam-detail-submissions").textContent = 
            exam.submission_count + " enviadas, " + exam.graded_count + " calificadas, " + exam.in_progress_count + " en curso";

        // Set links & published read-only lock
        var isDraft = exam.state === "draft";
        var detailLink = byId("exam-detail-edit-link");
        if (detailLink) {
            detailLink.href = exam.detail_url;
            detailLink.innerHTML = isDraft
                ? '<i class="fa-solid fa-gear"></i> Configuración completa'
                : '<i class="fa-solid fa-eye"></i> Ver evaluación';
        }
        var editSchedBtn = byId("exam-detail-edit-schedule-btn");
        if (editSchedBtn) {
            editSchedBtn.classList.toggle("hidden", !isDraft);
            editSchedBtn.disabled = !isDraft;
        }
        var lockedNote = byId("exam-detail-locked-note");
        if (lockedNote) {
            lockedNote.classList.toggle("hidden", isDraft);
        }
        modal.dataset.examId = examId;
        modal.dataset.scheduleUpdateUrl = exam.schedule_update_url;

        // Hide inline edit if open
        closeExamEditInline();

        openEducatorModal("exam-detail-modal");
    }

    function formatDateDisplay(dateStr) {
        if (!dateStr) return "—";
        var parts = dateStr.split("-");
        if (parts.length !== 3) return dateStr;
        var months = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
        var day = parseInt(parts[2], 10);
        var month = parseInt(parts[1], 10) - 1;
        var year = parts[0];
        return day + " de " + months[month] + " de " + year;
    }

    function openExamEditFromDetail() {
        var modal = byId("exam-detail-modal");
        if (!modal) return;
        var examId = parseInt(modal.dataset.examId, 10);
        var exam = calendarExams.find(function (e) { return e.id === examId; });
        if (!exam || exam.state !== "draft") return;

        var editDateInput = byId("edit-exam-date");
        var todayIso = getActiveTodayIso();
        if (editDateInput) {
            if (todayIso) editDateInput.setAttribute("min", todayIso);
            editDateInput.value = (todayIso && exam.date && exam.date < todayIso) ? todayIso : exam.date;
        }
        byId("edit-exam-start-time").value = exam.start_time;
        byId("edit-exam-end-time").value = exam.end_time;
        byId("edit-exam-duration").value = exam.duration_minutes;

        byId("exam-edit-inline").classList.remove("hidden");
    }

    function closeExamEditInline() {
        byId("exam-edit-inline").classList.add("hidden");
    }

    function showEducatorAlert(title, message) {
        if (typeof window.loyolaAlert === "function") {
            return window.loyolaAlert({
                title: title || "Aviso",
                message: message || "",
                confirmLabel: "Entendido",
            });
        }
        return Promise.resolve(false);
    }

    async function saveExamScheduleFromDetail(event) {
        var modal = byId("exam-detail-modal");
        if (!modal) return;
        var examId = parseInt(modal.dataset.examId, 10);
        var url = modal.dataset.scheduleUpdateUrl;

        var date = byId("edit-exam-date").value;
        var startTime = byId("edit-exam-start-time").value;
        var endTime = byId("edit-exam-end-time").value;
        var duration = parseInt(byId("edit-exam-duration").value, 10);

        if (!date || !startTime || !endTime || !duration) {
            await showEducatorAlert("Campos incompletos", "Complete todos los campos.");
            return;
        }
        var todayIso = getActiveTodayIso();
        if (todayIso && date < todayIso) {
            await showEducatorAlert("Fecha inválida", "La fecha de la evaluación no puede ser anterior a hoy.");
            return;
        }

        var startWindow = date + "T" + startTime;
        var endWindow = date + "T" + endTime;

        var saveBtn = event.target.closest("button");
        var originalHtml = saveBtn.innerHTML;
        saveBtn.disabled = true;
        saveBtn.innerHTML = '<img src="/static/img/logo-loyola.png" alt="" class="loyola-inline-loader" aria-hidden="true"> Guardando...';

        try {
            var csrfToken = getCookie("csrftoken");
            var response = await fetch(url, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({
                    start_window: startWindow,
                    end_window: endWindow,
                    duration_minutes: duration,
                }),
            });

            var result = await response.json();
            if (!response.ok || !result.ok) {
                throw new Error(result.error || "Error al guardar");
            }

            // Update local data
            var examIndex = calendarExams.findIndex(function (e) { return e.id === examId; });
            if (examIndex >= 0) {
                calendarExams[examIndex] = result.exam;
            }

            // Refresh calendar UI
            refreshCalendarUI();

            closeExamEditInline();
            openExamDetailModal(examId); // Re-open with updated data
        } catch (error) {
            await showEducatorAlert("No se pudo guardar", error.message || "Error al guardar los cambios.");
        } finally {
            saveBtn.disabled = false;
            saveBtn.innerHTML = originalHtml;
        }
    }

    function refreshCalendarUI() {
        // Re-render exam events in calendar
        document.querySelectorAll(".calendar-day-events").forEach(function (container) {
            var date = container.getAttribute("data-date");
            container.innerHTML = "";
            calendarExams.forEach(function (exam) {
                if (exam.date === date) {
                    var eventEl = createExamEventElement(exam);
                    container.appendChild(eventEl);
                }
            });
        });
        bindExamEventClicks();
    }

    function createExamEventElement(exam) {
        var el = document.createElement("div");
        el.className = "calendar-exam-event p-1.5 rounded-lg text-[10px] font-medium cursor-pointer hover:shadow-md transition-all";
        el.setAttribute("draggable", "true");
        el.dataset.examId = exam.id;
        el.dataset.examTitle = exam.title;
        el.dataset.examSubject = exam.subject || "General";
        el.dataset.examGrade = exam.grade || "";
        el.dataset.examSection = exam.section || "";
        el.dataset.examDate = exam.date;
        el.dataset.examTime = exam.start_time;
        el.dataset.examEndTime = exam.end_time;
        el.dataset.examDuration = exam.duration_minutes;
        el.dataset.examState = exam.state;
        el.dataset.examSubmissions = exam.submission_count;
        el.dataset.examGraded = exam.graded_count;

        var bgColor, borderColor, textColor;
        if (exam.state === "deployed" && exam.is_active) {
            bgColor = "#b42318"; borderColor = "#b42318"; textColor = "#ffffff";
        } else if (exam.state === "deployed") {
            bgColor = "#fffbeb"; borderColor = "#fde68a"; textColor = "#b45309";
        } else {
            bgColor = "#14532d"; borderColor = "#0f3f22"; textColor = "#ffffff";
        }
        el.style.background = bgColor;
        el.style.border = "1px solid " + borderColor;
        el.style.color = textColor;

        el.innerHTML = '<div class="font-bold truncate">' + escapeHtml(exam.title) + '</div>' +
            '<div class="flex items-center justify-between"><span>' + exam.start_time + '</span><span>' + exam.duration_minutes + ' min</span></div>';

        el.addEventListener("click", function (e) {
            e.stopPropagation();
            openExamDetailModal(exam.id);
        });
        el.addEventListener("dragstart", handleDragStart);
        el.addEventListener("dragend", handleDragEnd);

        return el;
    }

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text;
        return div.innerHTML;
    }

    function getCookie(name) {
        var prefix = name + "=";
        var parts = document.cookie ? document.cookie.split(";") : [];
        for (var i = 0; i < parts.length; i++) {
            var part = parts[i].trim();
            if (part.indexOf(prefix) === 0) return decodeURIComponent(part.slice(prefix.length));
        }
        return "";
    }

    // Drag and drop handlers
    function handleDragStart(e) {
        draggedExamEvent = e.target.closest(".calendar-exam-event");
        if (!draggedExamEvent) return;
        draggedExamEvent.classList.add("opacity-50", "rotate-2");
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", draggedExamEvent.dataset.examId);
    }

    function handleDragEnd(e) {
        if (draggedExamEvent) {
            draggedExamEvent.classList.remove("opacity-50", "rotate-2");
        }
        document.querySelectorAll(".calendar-day-events").forEach(function (zone) {
            zone.classList.remove("bg-loyola/10", "border-2", "border-loyola");
        });
        draggedExamEvent = null;
        dragOverDay = null;
    }

    function handleDragOver(e) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        var dropZone = e.target.closest(".calendar-day-events");
        if (!dropZone) return;
        if (dragOverDay !== dropZone) {
            document.querySelectorAll(".calendar-day-events").forEach(function (zone) {
                zone.classList.remove("bg-loyola/10", "border-2", "border-loyola");
            });
            dropZone.classList.add("bg-loyola/10", "border-2", "border-loyola");
            dragOverDay = dropZone;
        }
    }

    function handleDragLeave(e) {
        var dropZone = e.target.closest(".calendar-day-events");
        if (!dropZone) return;
        // Only remove highlight if actually leaving the element
        if (!dropZone.contains(e.relatedTarget)) {
            dropZone.classList.remove("bg-loyola/10", "border-2", "border-loyola");
            if (dragOverDay === dropZone) dragOverDay = null;
        }
    }

    async function handleDrop(e) {
        e.preventDefault();
        var dropZone = e.target.closest(".calendar-day-events");
        if (!dropZone || !draggedExamEvent) return;

        dropZone.classList.remove("bg-loyola/10", "border-2", "border-loyola");
        dragOverDay = null;

        var examId = parseInt(draggedExamEvent.dataset.examId, 10);
        var newDate = dropZone.getAttribute("data-date");
        var exam = calendarExams.find(function (e) { return e.id === examId; });
        if (!exam || exam.date === newDate) return;
        if (exam.state !== "draft") {
            await showEducatorAlert("Evaluación publicada", "No se puede editar el horario de una evaluación ya publicada.");
            return;
        }

        var todayIso = getActiveTodayIso();
        if (todayIso && newDate && newDate < todayIso) {
            await showEducatorAlert("Fecha inválida", "No se puede programar una evaluación en una fecha pasada.");
            return;
        }

        // Check if exam has submissions
        if (exam.submission_count > 0 || exam.in_progress_count > 0) {
            var confirmMsg = "Esta evaluación tiene " + exam.submission_count + " entrega(s) enviada(s) y " + exam.in_progress_count + " en curso. ¿Está seguro de querer moverla?";
            var confirmed = typeof window.loyolaConfirm === "function"
                ? await window.loyolaConfirm({
                    title: "Mover evaluación",
                    message: confirmMsg,
                    confirmLabel: "Confirmar",
                    cancelLabel: "Cancelar",
                    danger: false,
                })
                : false;
            if (!confirmed) return;
        }

        // Preserve time of day, just change date
        var startTime = exam.start_time;
        var endTime = exam.end_time;
        var duration = exam.duration_minutes;

        var url = exam.schedule_update_url || ("/educator/api/exams/" + examId + "/schedule/");
        var startWindow = newDate + "T" + startTime;
        var endWindow = newDate + "T" + endTime;

        var originalHtml = draggedExamEvent.innerHTML;
        draggedExamEvent.innerHTML = '<img src="/static/img/logo-loyola.png" alt="" class="loyola-inline-loader" aria-hidden="true"> Moviendo...';
        draggedExamEvent.style.pointerEvents = "none";

        try {
            var csrfToken = getCookie("csrftoken");
            var response = await fetch(url, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({
                    start_window: startWindow,
                    end_window: endWindow,
                    duration_minutes: duration,
                }),
            });

            var result = await response.json();
            if (!response.ok || !result.ok) {
                throw new Error(result.error || "Error al mover");
            }

            // Update local data
            var examIndex = calendarExams.findIndex(function (e) { return e.id === examId; });
            if (examIndex >= 0) {
                calendarExams[examIndex] = result.exam;
            }

            refreshCalendarUI();
        } catch (error) {
            await showEducatorAlert("No se pudo mover", error.message || "Error al mover la evaluación.");
            // Restore original position visually
            draggedExamEvent.innerHTML = originalHtml;
            draggedExamEvent.style.pointerEvents = "";
        } finally {
            draggedExamEvent.style.pointerEvents = "";
        }
    }

    // ============ End Calendar Interactive Features ============

    function gradingRows() {
        var list = byId("grading-submissions-list");
        if (!list) return [];
        return Array.prototype.slice.call(list.querySelectorAll(".grading-submission-row"));
    }

    function filteredGradingRows() {
        var year = (byId("grading-year-filter") || {}).value || "ALL";
        var section = (byId("grading-section-filter") || {}).value || "ALL";
        var status = (byId("grading-status-filter") || {}).value || "ALL";
        var rawQuery = (byId("grading-search-input") || {}).value || "";
        var query = rawQuery.trim().toLowerCase();
        return gradingRows().filter(function (row) {
            if (year !== "ALL" && row.getAttribute("data-grade") !== year) return false;
            if (section !== "ALL" && row.getAttribute("data-section") !== section) return false;
            var rowStatus = (row.getAttribute("data-status") || "").toUpperCase();
            if (status === "GRADED" && rowStatus !== "GRADED") return false;
            if (status === "PENDING" && rowStatus === "GRADED") return false;
            if (query) {
                var name = (row.getAttribute("data-name") || "").toLowerCase();
                var card = (row.getAttribute("data-id-card") || "").toLowerCase();
                if (name.indexOf(query) < 0 && card.indexOf(query) < 0) return false;
            }
            return true;
        });
    }

    function renderGradingRows() {
        var rows = gradingRows();
        var filtered = filteredGradingRows();
        rows.forEach(function (row) {
            row.classList.toggle("hidden", filtered.indexOf(row) < 0);
        });
        var count = byId("grading-filtered-count");
        if (count) count.textContent = String(filtered.length);
        var volSummary = byId("grading-volume-summary");
        if (volSummary) volSummary.textContent = filtered.length + (filtered.length === 1 ? " entrega" : " entregas");
        if (!filtered.some(function (row) { return row.getAttribute("data-index") === String(gradingState.selected); })) {
            gradingState.selected = filtered.length ? Number(filtered[0].getAttribute("data-index")) : -1;
            gradingState.qPage = 1;
        }
        renderGradingDetail();
        renderSectionTiles();
    }

    function selectGradingSubmissionById(index) {
        gradingState.selected = Number(index);
        gradingState.qPage = 1;
        renderGradingRows();
    }

    function changeGradingSubmissionsPage(delta) {
        gradingState.subPage = Math.max(1, gradingState.subPage + delta);
        renderGradingRows();
    }

    function handleGradingYearChange() {
        var yearSelect = byId("grading-year-filter");
        var year = yearSelect ? yearSelect.value : "ALL";
        var sectionSelect = byId("grading-section-filter");
        var prevSec = sectionSelect ? sectionSelect.value : "ALL";
        var validSec = syncYearScopedSectionSelect("grading-section-filter", year, prevSec);
        historyState.grade = year || "ALL";
        historyState.section = validSec || "ALL";
        setFilterValue("history-year-filter", historyState.grade);
        syncYearScopedSectionSelect("history-section-filter", historyState.grade, historyState.section);
        updateEvaluationsHeading(historyState.grade, historyState.section);
        renderHistoryRows();
        handleGradingFilterChange();
    }

    function handleGradingFilterChange() {
        var yearSelect = byId("grading-year-filter");
        var secSelect = byId("grading-section-filter");
        if (yearSelect) historyState.grade = yearSelect.value || "ALL";
        if (secSelect) historyState.section = secSelect.value || "ALL";
        setFilterValue("history-year-filter", historyState.grade);
        syncYearScopedSectionSelect("history-section-filter", historyState.grade, historyState.section);
        updateEvaluationsHeading(historyState.grade, historyState.section);
        renderHistoryRows();
        gradingState.subPage = 1;
        renderGradingRows();
    }

    function changeQuestionsPerPage(value) {
        gradingState.perPage = Number(value) || 15;
        gradingState.qPage = 1;
        renderGradingDetail();
    }

    function changeQuestionsPage(delta) {
        gradingState.qPage = Math.max(1, gradingState.qPage + delta);
        renderGradingDetail();
    }

    var MIN_AWARDED_SCORE = 0.1;
    var DEFAULT_MAX_SCORE = 20;
    var MAX_QUESTION_WEIGHT = 999.99;

    function parseGradingNum(val) {
        var n = parseFloat(String(val == null ? "0" : val).trim().replace(",", "."));
        return isNaN(n) ? 0 : n;
    }

    function roundHalfUp2(val) {
        var n = Number(val || 0);
        if (!isFinite(n) || n <= 0) return 0;
        return Math.floor(n * 100 + 0.5 + 1e-9) / 100;
    }

    function formatSpanishScore(val) {
        return roundHalfUp2(val).toFixed(2).replace(".", ",");
    }

    function formatSpanishCompact(val) {
        return formatSpanishScore(val);
    }

    function calculateProportionalGrade(rawEarnedVal, rawMaxVal, targetMaxVal) {
        if (!(rawMaxVal > 0) || !(targetMaxVal > 0)) return 0;
        var clampedEarned = Math.min(rawMaxVal, Math.max(0, rawEarnedVal));
        if (Math.abs(rawMaxVal - targetMaxVal) < 1e-9) {
            return roundHalfUp2(clampedEarned);
        }
        return roundHalfUp2((clampedEarned * targetMaxVal) / rawMaxVal);
    }

    function setInlineScoreWarning(input, warning) {
        if (!input) return;
        input.classList.toggle("is-invalid", Boolean(warning));
        var wrap = input.closest(".grading-question-card") || input.closest("div");
        var errEl = wrap ? wrap.querySelector("[data-inline-score-error]") : null;
        if (errEl) {
            errEl.textContent = warning || "";
            errEl.classList.toggle("hidden", !warning);
        }
    }

    function setGradingFeedback(message, tone) {
        var feedback = byId("grading-save-feedback");
        if (!feedback) return;
        if (gradingFeedbackTimer !== null) {
            window.clearTimeout(gradingFeedbackTimer);
            gradingFeedbackTimer = null;
        }
        feedback.textContent = message || "";
        feedback.className = tone === "error"
            ? "text-[11px] font-bold text-loyola"
            : tone === "success"
                ? "text-[11px] font-bold text-emerald-700"
                : "text-[11px] font-semibold text-neutral-600";
        if (tone === "success" && message) {
            gradingFeedbackTimer = window.setTimeout(function () {
                gradingFeedbackTimer = null;
                if (feedback) {
                    feedback.textContent = "Listo para guardar calificación";
                    feedback.className = "text-[11px] font-semibold text-neutral-500";
                }
            }, NOTIFICATION_AUTO_DISMISS_MS);
        }
    }

    function sanitizeInlineScoreInput(input, opts) {
        if (!input) return { value: 0, warning: "", isBelowMin: true };
        var isBlur = Boolean(opts && opts.isBlur);
        var raw = String(input.value || "");
        var rawMax = parseGradingNum(input.getAttribute("data-max-points") || input.getAttribute("max"));
        var max = rawMax > 0 ? rawMax : MAX_QUESTION_WEIGHT;
        var text = raw.replace(/\./g, ",").replace(/[^0-9,]/g, "");
        var firstComma = text.indexOf(",");
        var intPart = firstComma >= 0 ? text.slice(0, firstComma) : text;
        var decPart = firstComma >= 0 ? text.slice(firstComma + 1).replace(/,/g, "") : "";
        intPart = intPart.slice(0, 3);
        decPart = decPart.slice(0, 2);
        if (firstComma === 0 && !intPart) intPart = "0";
        var nextVal = firstComma >= 0 ? (intPart + "," + decPart) : intPart;
        if (isBlur && nextVal.endsWith(",")) {
            nextVal = nextVal.slice(0, -1);
        }

        var warning = "";
        if (raw !== nextVal && /[_\-+a-zA-Z]/.test(raw)) {
            warning = "Solo números y coma decimal (ej. 5,00).";
        }
        var numeric = parseGradingNum(nextVal);
        if (max > 0 && numeric > max) {
            nextVal = formatSpanishScore(max);
            numeric = max;
            warning = "Máximo permitido: " + formatSpanishScore(max) + " pts";
        } else if (isBlur && nextVal.trim()) {
            nextVal = formatSpanishScore(numeric);
            numeric = parseGradingNum(nextVal);
        }
        if (input.value !== nextVal) {
            input.value = nextVal;
        }
        var isBelowMin = !nextVal.trim() || numeric < MIN_AWARDED_SCORE;
        if (isBlur && !warning && isBelowMin) {
            warning = "No se puede guardar con 0 o 0,00. Asigna al menos 0,10 (ej. 0,10 o 0,20).";
        }
        setInlineScoreWarning(input, warning);
        return { value: Math.max(0, numeric), warning: warning, isBelowMin: isBelowMin };
    }

    function rowForGradingInput(inputEl) {
        if (inputEl && inputEl.closest) {
            var qSet = inputEl.closest(".grading-questions-set");
            if (qSet && qSet.id) {
                var match = gradingRows().find(function (row) {
                    return row.getAttribute("data-q-set") === qSet.id;
                });
                if (match) return match;
            }
        }
        return selectedGradingRow();
    }

    function syncInlineFinalScore(inputEl, warningMsg) {
        var row = rowForGradingInput(inputEl);
        if (!row) return;
        var breakdown = computeSelectedGradingBreakdown(row);
        var scoreInput = byId("grading-final-score");
        if (scoreInput) {
            scoreInput.value = formatSpanishScore(breakdown.total);
        }
        var summary = "Sin guardar · Auto: " + formatSpanishScore(breakdown.autoEarned) +
            " + Manual: " + formatSpanishScore(breakdown.manualTotal) +
            " = " + formatSpanishScore(breakdown.total) + " pts";
        setGradingFeedback(warningMsg ? (warningMsg + " · " + summary) : summary, warningMsg ? "error" : "neutral");
    }

    function selectedGradingRow() {
        return gradingRows().filter(function (row) {
            return row.getAttribute("data-index") === String(gradingState.selected) &&
                !row.classList.contains("hidden");
        })[0] || null;
    }

    function computeSelectedGradingBreakdown(selected) {
        if (!selected) {
            return { total: 0, autoEarned: 0, manualTotal: 0, manualScores: {}, hasManualInputs: false, totalPoints: DEFAULT_MAX_SCORE, rawMax: DEFAULT_MAX_SCORE };
        }
        var autoEarned = parseGradingNum(selected.getAttribute("data-auto-earned"));
        var configuredMaxScore = parseGradingNum(selected.getAttribute("data-max-score") || selected.getAttribute("data-total-points"));
        var targetMaxScore = configuredMaxScore > 0 ? configuredMaxScore : DEFAULT_MAX_SCORE;
        var configuredRawMax = parseGradingNum(selected.getAttribute("data-raw-max-points"));
        var rawMax = configuredRawMax > 0 ? configuredRawMax : targetMaxScore;
        var qSet = byId(selected.getAttribute("data-q-set"));
        var inputs = qSet
            ? Array.prototype.slice.call(qSet.querySelectorAll("[data-inline-manual-score]"))
            : [];
        var manualTotal = 0;
        var manualScores = {};
        inputs.forEach(function (input) {
            var qRawMax = parseGradingNum(input.getAttribute("data-max-points") || input.getAttribute("max"));
            var max = qRawMax > 0 ? qRawMax : MAX_QUESTION_WEIGHT;
            var val = parseGradingNum(input.value);
            if (val < 0) val = 0;
            if (max > 0 && val > max) val = max;
            manualTotal += val;
            var qid = input.getAttribute("data-question-id");
            if (qid) {
                manualScores[qid] = roundHalfUp2(val).toFixed(2);
            }
        });
        var rawEarned = inputs.length
            ? (autoEarned + manualTotal)
            : autoEarned;
        var total = calculateProportionalGrade(rawEarned, rawMax, targetMaxScore);
        return {
            total: total,
            autoEarned: autoEarned,
            manualTotal: manualTotal,
            manualScores: manualScores,
            hasManualInputs: inputs.length > 0,
            totalPoints: targetMaxScore,
            rawMax: rawMax
        };
    }

    function renderGradingDetail(overrideFeedback) {
        var title = byId("grading-student-title");
        var subtitle = byId("grading-exam-subtitle");
        var score = byId("grading-final-score");
        var maxPointsEl = byId("grading-max-points");
        var save = byId("grading-save-btn");
        var detailLink = byId("grading-detail-link");
        var feedback = byId("grading-save-feedback");
        var selected = selectedGradingRow();
        gradingRows().forEach(function (row) {
            var isSelected = Boolean(selected && row === selected);
            row.setAttribute("data-selected-student", isSelected ? "true" : "false");
            row.setAttribute("aria-current", isSelected ? "true" : "false");
            row.classList.toggle("grading-row-selected", isSelected);
            row.classList.toggle("border-2", isSelected);
            row.classList.toggle("border-emerald-600", isSelected);
            row.classList.toggle("ring-2", isSelected);
            row.classList.toggle("ring-emerald-500/35", isSelected);
            row.classList.toggle("bg-emerald-50/70", isSelected);
            row.classList.toggle("border-neutral-200", !isSelected);
            row.classList.toggle("border-neutral-100", false);
            row.classList.toggle("bg-white", !isSelected);
        });
        document.querySelectorAll(".grading-questions-set").forEach(function (set) {
            set.classList.toggle("hidden", !selected || set.id !== selected.getAttribute("data-q-set"));
        });
        var cards = selected && byId(selected.getAttribute("data-q-set"))
            ? Array.prototype.slice.call(byId(selected.getAttribute("data-q-set")).querySelectorAll(".grading-question-card"))
            : [];
        var totalPages = Math.max(1, Math.ceil(cards.length / gradingState.perPage));
        if (gradingState.qPage > totalPages) gradingState.qPage = totalPages;
        var start = (gradingState.qPage - 1) * gradingState.perPage;
        cards.forEach(function (card, index) {
            card.classList.toggle("hidden", index < start || index >= start + gradingState.perPage);
        });
        var questionInfo = byId("grading-q-page-info");
        if (questionInfo) {
            questionInfo.textContent = "Pág. " + gradingState.qPage + " / " + totalPages +
                (cards.length ? " (" + (start + 1) + "–" + Math.min(start + gradingState.perPage, cards.length) + ")" : "");
        }
        var prevQuestion = byId("grading-prev-q-btn");
        var nextQuestion = byId("grading-next-q-btn");
        if (prevQuestion) prevQuestion.disabled = gradingState.qPage <= 1;
        if (nextQuestion) nextQuestion.disabled = gradingState.qPage >= totalPages;

        if (!selected) {
            if (title) title.textContent = "Sin selección";
            if (subtitle) subtitle.textContent = "Ajusta los filtros de año o sección";
            if (score) score.value = "0,00";
            if (maxPointsEl) maxPointsEl.textContent = "/20,00";
            if (detailLink) detailLink.setAttribute("href", "#");
            if (save) save.disabled = true;
            if (feedback && overrideFeedback) feedback.textContent = overrideFeedback;
            return;
        }
        var name = selected.getAttribute("data-name") || "";
        var idCard = selected.getAttribute("data-id-card") || "";
        var rawTotalPts = parseGradingNum(selected.getAttribute("data-max-score") || selected.getAttribute("data-total-points"));
        var totalPoints = rawTotalPts > 0 ? rawTotalPts : DEFAULT_MAX_SCORE;
        var maxLabel = selected.getAttribute("data-total-points-es") || formatSpanishScore(totalPoints);
        if (title) title.textContent = name + (idCard ? " (" + idCard + ")" : "");
        if (subtitle) {
            subtitle.textContent = (selected.getAttribute("data-exam-title") || "") + " · " +
                (selected.getAttribute("data-grade") || "") + " - Sección " +
                (selected.getAttribute("data-section") || "");
        }
        if (maxPointsEl) maxPointsEl.textContent = "/" + maxLabel;
        var breakdown = computeSelectedGradingBreakdown(selected);
        if (score) score.value = formatSpanishScore(breakdown.total);
        if (detailLink) detailLink.setAttribute("href", selected.getAttribute("data-detail-url") || "#");
        if (save) save.disabled = false;
        if (feedback) {
            if (overrideFeedback) {
                feedback.textContent = overrideFeedback;
            } else {
                var isGraded = (selected.getAttribute("data-status") || "").toUpperCase() === "GRADED";
                if (!breakdown.hasManualInputs) {
                    feedback.textContent = "Evaluación calificada automáticamente (" +
                        formatSpanishScore(breakdown.total) + " / " + maxLabel + " pts)";
                } else {
                    feedback.textContent = isGraded
                        ? "Calificada · Auto: " + formatSpanishScore(breakdown.autoEarned) + " pts + Manual: " + formatSpanishScore(breakdown.manualTotal) + " pts"
                        : "Auto-calificado: " + formatSpanishScore(breakdown.autoEarned) + " pts · Asigna puntos y guarda";
                }
            }
        }
    }

    function findNextGradingRow(currentRow, visibleRowsBeforeSave) {
        if (!visibleRowsBeforeSave || !visibleRowsBeforeSave.length) return null;
        var currentPos = visibleRowsBeforeSave.indexOf(currentRow);
        var after = currentPos >= 0 ? visibleRowsBeforeSave.slice(currentPos + 1) : [];
        var before = currentPos > 0 ? visibleRowsBeforeSave.slice(0, currentPos) : [];
        var orderedCandidates = after.concat(before);
        var nextUngraded = orderedCandidates.find(function (row) {
            return row !== currentRow && (row.getAttribute("data-status") || "").toUpperCase() !== "GRADED";
        });
        if (nextUngraded) return nextUngraded;
        if (after.length > 0) return after[0];
        return null;
    }

    async function saveInlineGradingSubmission() {
        var selected = selectedGradingRow();
        if (!selected) return;
        var apiUrl = selected.getAttribute("data-grade-api-url");
        if (!apiUrl) {
            var fallbackUrl = selected.getAttribute("data-detail-url");
            if (fallbackUrl && fallbackUrl !== "#") window.location.href = fallbackUrl;
            return;
        }
        var qSet = byId(selected.getAttribute("data-q-set"));
        var examTotalPoints = parseGradingNum(selected.getAttribute("data-total-points"));
        if (examTotalPoints < MIN_AWARDED_SCORE) {
            setGradingFeedback("Error: No se puede calificar una evaluación con 0 puntos totales (mínimo 0,1 puntos).", "error");
            return;
        }
        var hasZeroPointQuestion = false;
        var firstBareZeroInput = null;
        if (qSet) {
            qSet.querySelectorAll("[data-inline-manual-score]").forEach(function (inp) {
                var qMax = parseGradingNum(inp.getAttribute("data-max-points") || inp.getAttribute("max"));
                if (qMax < MIN_AWARDED_SCORE) {
                    hasZeroPointQuestion = true;
                }
                var res = sanitizeInlineScoreInput(inp, { isBlur: true });
                if (res.isBelowMin) {
                    setInlineScoreWarning(inp, "No se puede guardar con 0 o 0,00. Asigna al menos 0,1 (ej. 0,1 o 0,2).");
                    if (!firstBareZeroInput) firstBareZeroInput = inp;
                }
            });
        }
        if (hasZeroPointQuestion) {
            setGradingFeedback("Error: No se puede calificar porque una pregunta tiene menos de 0,1 puntos.", "error");
            return;
        }
        if (firstBareZeroInput) {
            syncInlineFinalScore(firstBareZeroInput, "");
            setGradingFeedback(
                "No se puede guardar la nota con 0 o 0,00 en una pregunta. Asigna al menos 0,1 puntos (por ejemplo 0,1 o 0,2).",
                "error"
            );
            try {
                firstBareZeroInput.scrollIntoView({ behavior: "smooth", block: "center" });
                firstBareZeroInput.focus();
                firstBareZeroInput.select();
            } catch (_) {}
            return;
        }
        var visibleBefore = filteredGradingRows();
        var savedName = selected.getAttribute("data-name") || "Estudiante";
        var breakdown = computeSelectedGradingBreakdown(selected);
        var maxLabel = selected.getAttribute("data-total-points-es") || formatSpanishScore(breakdown.totalPoints || examTotalPoints || DEFAULT_MAX_SCORE);
        if (breakdown.hasManualInputs && breakdown.total < MIN_AWARDED_SCORE) {
            setGradingFeedback(
                "No se puede guardar una calificación final de 0 o 0,00. Asigna al menos 0,1 puntos (por ejemplo 0,1 o 0,2).",
                "error"
            );
            return;
        }
        var saveBtn = byId("grading-save-btn");
        var scoreInput = byId("grading-final-score");
        if (saveBtn) saveBtn.disabled = true;
        setGradingFeedback("Guardando calificación...", "neutral");

        try {
            var payload = { score: breakdown.total.toFixed(2) };
            if (breakdown.hasManualInputs) {
                payload.manual_scores = breakdown.manualScores;
            }
            var response = await fetch(apiUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCookie("csrftoken")
                },
                body: JSON.stringify(payload)
            });
            var result = await response.json();
            if (!response.ok || !result.ok) {
                throw new Error(result.error || "No se pudo guardar la calificación.");
            }
            var effectiveCap = breakdown.totalPoints > 0 ? breakdown.totalPoints : DEFAULT_MAX_SCORE;
            var savedScore = Math.min(effectiveCap, parseGradingNum(result.score));
            var resultMaxLabel = result.max_score_es || result.effective_max_points_es || maxLabel;
            selected.setAttribute("data-score", savedScore.toFixed(2));
            selected.setAttribute("data-status", result.status || "GRADED");
            var pill = selected.querySelector("[data-row-score-pill]");
            if (pill) {
                pill.textContent = formatSpanishScore(savedScore) + "/" + resultMaxLabel;
                pill.className = "loyola-success-pill text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0 bg-[#14532d] text-white border border-[#0f3f22]";
            }
            if (scoreInput) {
                scoreInput.value = formatSpanishScore(savedScore);
            }

            var nextRow = findNextGradingRow(selected, visibleBefore);
            var savedBanner = "Nota guardada para " + savedName + " (" + formatSpanishScore(savedScore) + "/" + resultMaxLabel + " pts)";
            if (nextRow) {
                gradingState.selected = Number(nextRow.getAttribute("data-index"));
                gradingState.qPage = 1;
                var nextName = nextRow.getAttribute("data-name") || "Siguiente entrega";
                renderGradingRows();
                renderGradingDetail(savedBanner + " · Siguiente entrega: " + nextName);
                setGradingFeedback(savedBanner + " · Siguiente entrega: " + nextName, "success");
                try {
                    nextRow.scrollIntoView({ behavior: "smooth", block: "nearest" });
                } catch (_) {}
                var scrollEl = byId("grading-questions-scroll");
                if (scrollEl) scrollEl.scrollTop = 0;
                var nextQSet = byId(nextRow.getAttribute("data-q-set"));
                var firstInput = nextQSet ? nextQSet.querySelector("[data-inline-manual-score]") : null;
                if (firstInput) {
                    window.setTimeout(function () { firstInput.focus(); }, 60);
                }
            } else {
                renderGradingRows();
                renderGradingDetail(savedBanner + " · Todas las entregas visibles han sido calificadas. Puedes hacer clic en cualquier entrega anterior para editarla.");
                setGradingFeedback(savedBanner + " · Todas las entregas visibles han sido calificadas. Puedes hacer clic en cualquier entrega anterior para editarla.", "success");
            }
            renderSectionTiles();
        } catch (err) {
            setGradingFeedback("Error: " + (err && err.message ? err.message : "No se pudo guardar."), "error");
        } finally {
            if (saveBtn) saveBtn.disabled = false;
        }
    }

    function renderSectionTiles() {
        var rows = gradingRows();
        document.querySelectorAll("[data-section-tile]").forEach(function (tile) {
            var grade = tile.getAttribute("data-grade") || "";
            var section = tile.getAttribute("data-section") || "";
            var matches = rows.filter(function (row) {
                return row.getAttribute("data-grade") === grade && row.getAttribute("data-section") === section;
            });
            var pending = matches.filter(function (row) {
                return (row.getAttribute("data-status") || "").toUpperCase() !== "GRADED";
            }).length;
            var count = tile.querySelector(".section-tile-count");
            var pendingEl = tile.querySelector(".section-tile-pending");
            var graded = tile.querySelector(".section-tile-graded");
            if (count) count.textContent = String(matches.length);
            if (pendingEl) pendingEl.textContent = String(pending);
            if (graded) graded.textContent = String(matches.length - pending);
        });
        document.querySelectorAll("[data-year-count]").forEach(function (badge) {
            var year = badge.getAttribute("data-year-count") || "";
            var matches = rows.filter(function (row) { return row.getAttribute("data-grade") === year; });
            var pending = matches.filter(function (row) {
                return (row.getAttribute("data-status") || "").toUpperCase() !== "GRADED";
            }).length;
            badge.textContent = pending + " pendientes / " + matches.length + " entregas";
        });
    }

    function openSectionInGrading(grade, section) {
        window.location.assign(getDirectGradingHref(grade || "ALL", section || "ALL"));
    }

    function resetGradingFiltersToAllAndOpen() {
        window.location.assign(getDirectGradingHref("ALL", "ALL"));
    }

    function buildStatsOutcomeColumn(colType, labelText, items, toneClass) {
        var col = document.createElement("div");
        col.setAttribute("data-stats-outcome-col", colType);
        col.className = "min-w-0";

        var header = document.createElement("div");
        header.className = "px-4 py-2 border-b border-neutral-200 flex items-center justify-between gap-2";
        var safeItems = Array.isArray(items) ? items : [];
        var labelSpan = textNode("span", "text-[10px] font-bold uppercase tracking-wider " + toneClass, labelText + " (" + safeItems.length + ")");
        labelSpan.setAttribute("data-stats-outcome-label", labelText);
        header.appendChild(labelSpan);
        col.appendChild(header);

        var colHead = document.createElement("div");
        colHead.className = "stats-drilldown-grid px-4 py-1.5 border-b border-neutral-200/80 text-[10px] font-bold uppercase tracking-wider text-neutral-400";
        colHead.appendChild(textNode("span", "", "Nombre"));
        colHead.appendChild(textNode("span", "", "Cédula"));
        colHead.appendChild(textNode("span", "", "Sección"));
        colHead.appendChild(textNode("span", "text-right", "Puntaje"));
        col.appendChild(colHead);

        var list = document.createElement("ul");
        list.setAttribute("data-stats-scroll-list", "");
        list.className = "stats-drilldown-scroll divide-y divide-neutral-200/70";
        safeItems.forEach(function (stu) {
            var li = document.createElement("li");
            li.setAttribute("data-stats-student-row", "");
            li.setAttribute("data-student-name", String(stu.name || "").toLowerCase());
            li.setAttribute("data-student-id", String(stu.id_number || "").toLowerCase());
            li.setAttribute("data-student-section", String(stu.section || "").toUpperCase());
            li.className = "stats-drilldown-grid px-4 py-2 text-xs hover:bg-neutral-100/60 transition-colors";

            var nameEl;
            if (stu.grade_url) {
                nameEl = textNode("a", "font-semibold text-neutral-900 hover:text-loyola hover:underline truncate", stu.name || "");
                nameEl.href = stu.grade_url;
            } else {
                nameEl = textNode("span", "font-semibold text-neutral-900 truncate", stu.name || "");
            }
            nameEl.title = stu.name || "";

            var idSpan = textNode("span", "text-[11px] text-neutral-500 tabular-nums whitespace-nowrap", stu.id_number || "—");
            var secSpan = textNode("span", "text-[11px] font-medium text-neutral-600 whitespace-nowrap", stu.section ? ("Sec. " + stu.section) : "—");
            var scoreSpan = textNode("span", "text-[11px] font-bold " + toneClass + " tabular-nums text-right whitespace-nowrap", (stu.score_es || "0,00") + " / " + (stu.max_es || "0,00"));

            li.appendChild(nameEl);
            li.appendChild(idSpan);
            li.appendChild(secSpan);
            li.appendChild(scoreSpan);
            list.appendChild(li);
        });

        var emptyLi = textNode("li", (safeItems.length ? "hidden " : "") + "px-4 py-4 text-xs text-neutral-500 text-center", "Ninguno");
        emptyLi.setAttribute("data-stats-empty-row", "");
        list.appendChild(emptyLi);

        col.appendChild(list);
        return col;
    }

    function updateStatsByExam() {
        var select = byId("stats-exam-select");
        if (!select) return;
        var rows = readJson("stats-rows-data") || [];
        var row = rows.filter(function (item) {
            return String(item.exam_id) === String(select.value);
        })[0] || rows[0];
        if (!row) return;
        var reportLink = byId("stats-full-report-link");
        if (reportLink && reportLink.dataset.reportBase) {
            reportLink.href = reportLink.dataset.reportBase + "&examen=" + encodeURIComponent(select.value);
        }
        var title = byId("stats-main-title");
        if (title) title.textContent = row.exam_title || "Estadísticas";
        var meta = byId("stats-exam-meta");
        if (meta) meta.textContent = row.exam_meta || "";

        var maxLabel = row.max_points_es || "20,00";
        var passEl = byId("stats-kpi-pass");
        if (passEl) {
            passEl.innerHTML = "";
            passEl.appendChild(textNode("span", "text-2xl font-black text-[#14532d] tabular-nums", String(row.pass_count || 0)));
            if (row.pass_percent !== null && row.pass_percent !== undefined) {
                passEl.appendChild(textNode("span", "text-xs font-semibold text-neutral-500 tabular-nums", row.pass_percent + "%"));
            }
        }
        var failEl = byId("stats-kpi-fail");
        if (failEl) {
            failEl.innerHTML = "";
            failEl.appendChild(textNode("span", "text-2xl font-black text-[#7f1d1d] tabular-nums", String(row.fail_count || 0)));
            if (row.fail_percent !== null && row.fail_percent !== undefined) {
                failEl.appendChild(textNode("span", "text-xs font-semibold text-neutral-500 tabular-nums", row.fail_percent + "%"));
            }
        }
        var subEl = byId("stats-kpi-submitted");
        if (subEl) {
            subEl.innerHTML = "";
            subEl.appendChild(textNode("span", "text-2xl font-black text-neutral-900 tabular-nums", String(row.submitted || 0)));
            if (row.roster_count) {
                subEl.appendChild(textNode("span", "text-xs font-semibold text-neutral-500 tabular-nums", "/ " + row.roster_count));
            }
        }
        var avgEl = byId("stats-kpi-avg");
        if (avgEl) {
            avgEl.innerHTML = "";
            avgEl.appendChild(textNode("span", "text-2xl font-black text-neutral-900", row.avg_es || "—"));
            avgEl.appendChild(textNode("span", "text-xs font-semibold text-neutral-500", "/ " + maxLabel));
        }

        var qList = byId("stats-questions-list");
        var qRows = Array.isArray(row.question_rows) ? row.question_rows : [];
        var activeSections = Array.isArray(row.section_list) ? row.section_list : [];
        var qCountEl = byId("stats-question-count");
        if (qCountEl) qCountEl.textContent = qRows.length + (qRows.length === 1 ? " pregunta" : " preguntas");
        if (qList) {
            qList.innerHTML = "";
            if (!qRows.length) {
                qList.appendChild(textNode("p", "px-4 py-6 text-xs text-neutral-500 text-center", "No hay preguntas registradas para esta evaluación."));
            } else {
                qRows.forEach(function (q) {
                    var details = document.createElement("details");
                    details.className = "group stats-question-item";
                    details.setAttribute("name", "stats-question-drilldown");
                    details.setAttribute("data-stats-question-item", String(q.question_id || q.number || ""));

                    var summary = document.createElement("summary");
                    summary.className = "list-none cursor-pointer px-4 py-3 hover:bg-neutral-50/70 transition-colors flex flex-wrap items-center justify-between gap-3";

                    var leftWrap = document.createElement("div");
                    leftWrap.className = "min-w-0 flex-1 flex items-start gap-3";
                    leftWrap.appendChild(textNode("span", "text-[11px] font-black text-loyola tabular-nums shrink-0 mt-0.5", "P" + q.number));
                    var promptWrap = document.createElement("div");
                    promptWrap.className = "min-w-0";
                    promptWrap.appendChild(textNode("p", "text-xs font-bold text-neutral-900 leading-snug", q.prompt || "Sin enunciado"));
                    promptWrap.appendChild(textNode("p", "text-[10px] text-neutral-500 mt-0.5", (q.type_label || "") + " · " + (q.max_points_es || "0,00") + " pts"));
                    leftWrap.appendChild(promptWrap);

                    var rightWrap = document.createElement("div");
                    rightWrap.className = "flex items-center gap-4 shrink-0 text-xs tabular-nums";
                    var okSpan = document.createElement("span");
                    okSpan.className = "inline-flex items-center gap-1.5 font-bold text-[#14532d]";
                    okSpan.appendChild(textNode("span", "", String(q.approved_count || 0)));
                    okSpan.appendChild(textNode("span", "text-[10px] font-semibold text-neutral-500", "aprob."));
                    var failSpan = document.createElement("span");
                    failSpan.className = "inline-flex items-center gap-1.5 font-bold text-[#7f1d1d]";
                    failSpan.appendChild(textNode("span", "", String(q.failed_count || 0)));
                    failSpan.appendChild(textNode("span", "text-[10px] font-semibold text-neutral-500", "reprob."));
                    var toggleSpan = document.createElement("span");
                    toggleSpan.className = "inline-flex items-center gap-1 text-[11px] font-bold text-neutral-600 group-open:text-loyola";
                    toggleSpan.appendChild(textNode("span", "", "Estudiantes"));
                    var chev = document.createElement("i");
                    chev.className = "fa-solid fa-chevron-down text-[9px] transition-transform duration-150 group-open:rotate-180";
                    chev.setAttribute("aria-hidden", "true");
                    toggleSpan.appendChild(chev);
                    rightWrap.appendChild(okSpan);
                    rightWrap.appendChild(failSpan);
                    rightWrap.appendChild(toggleSpan);

                    summary.appendChild(leftWrap);
                    summary.appendChild(rightWrap);
                    details.appendChild(summary);

                    var drawer = document.createElement("div");
                    drawer.setAttribute("data-stats-question-students", "");
                    drawer.className = "stats-drilldown-panel border-t border-neutral-200 bg-neutral-50/40";

                    // Single-line filter bar: active exam sections only + name/cédula input
                    var filterBar = document.createElement("div");
                    filterBar.setAttribute("data-stats-drilldown-filter-bar", "");
                    filterBar.className = "flex flex-wrap sm:flex-nowrap items-center justify-between gap-2 px-4 py-2 border-b border-neutral-200";

                    var secWrap = document.createElement("div");
                    secWrap.setAttribute("data-stats-section-filters", "");
                    secWrap.className = "flex flex-wrap items-center gap-1.5 shrink-0";
                    activeSections.forEach(function (sec) {
                        var btn = textNode("button", "stats-sec-pill text-[11px] font-bold px-2.5 py-1 border border-neutral-300 bg-white text-neutral-700 hover:bg-neutral-100 transition-colors whitespace-nowrap", "Sección " + sec);
                        btn.type = "button";
                        btn.setAttribute("data-stats-sec-btn", String(sec));
                        btn.setAttribute("aria-pressed", "false");
                        secWrap.appendChild(btn);
                    });

                    var searchWrap = document.createElement("div");
                    searchWrap.className = "relative w-full sm:w-64 sm:ml-auto";
                    var searchIcon = document.createElement("i");
                    searchIcon.className = "fa-solid fa-magnifying-glass text-[10px] text-neutral-400 pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2";
                    searchIcon.setAttribute("aria-hidden", "true");
                    var searchInput = document.createElement("input");
                    searchInput.type = "search";
                    searchInput.setAttribute("data-stats-student-search", "");
                    searchInput.placeholder = "Filtrar por nombre o cédula...";
                    searchInput.setAttribute("aria-label", "Filtrar por nombre o cédula");
                    searchInput.className = "w-full text-xs border border-neutral-300 bg-white pl-7 pr-2.5 py-1 text-neutral-900 placeholder:text-neutral-400 focus:outline-none focus:border-loyola";
                    searchWrap.appendChild(searchIcon);
                    searchWrap.appendChild(searchInput);

                    filterBar.appendChild(secWrap);
                    filterBar.appendChild(searchWrap);
                    drawer.appendChild(filterBar);

                    var colsGrid = document.createElement("div");
                    colsGrid.className = "grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-neutral-200";
                    colsGrid.appendChild(buildStatsOutcomeColumn("approved", "Aprobaron", q.approved_students, "text-[#14532d]"));
                    colsGrid.appendChild(buildStatsOutcomeColumn("failed", "Reprobaron", q.failed_students, "text-[#7f1d1d]"));
                    drawer.appendChild(colsGrid);

                    details.appendChild(drawer);
                    qList.appendChild(details);
                });
            }
            if (typeof window.initStatsQuestionDrilldown === "function") {
                window.initStatsQuestionDrilldown(qList.closest("[data-stats-question-breakdown]") || document);
            }
        }
    }

    function openStatsInGrading(gradeUrl) {
        window.location.assign(typeof gradeUrl === "string" && gradeUrl ? gradeUrl : getDirectGradingHref("ALL", "ALL"));
    }

    function handleGradingSectionChange() {
        handleGradingFilterChange();
    }

    function syncCreatorExamLinks() {
        var gradeSelect = byId("creator-grade");
        var sectionSelect = byId("creator-section");
        document.querySelectorAll("[data-creator-exam-link]").forEach(function (link) {
            var url = new URL(
                link.getAttribute("href") || window.location.href,
                window.location.origin
            );
            url.searchParams.delete("classic");
            url.searchParams.delete("grade");
            url.searchParams.delete("section");
            url.searchParams.set("completo", "1");
            if (gradeSelect && gradeSelect.value) {
                url.searchParams.set("grado", gradeSelect.value);
            } else {
                url.searchParams.delete("grado");
            }
            if (sectionSelect && sectionSelect.value) {
                url.searchParams.set("seccion", sectionSelect.value);
            } else {
                url.searchParams.delete("seccion");
            }
            link.setAttribute("href", url.pathname + "?" + url.searchParams.toString());
        });
    }

    function refreshCreatorSections(preserveLegacy) {
        if (typeof window.creatorSyncSectionsForGrade === "function") {
            window.creatorSyncSectionsForGrade();
            return;
        }
        var gradeSelect = byId("creator-grade");
        var sectionSelect = byId("creator-section");
        var sectionsByGrade = readJson("creator-sections-by-grade") || {};
        if (!gradeSelect || !sectionSelect) {
            return;
        }
        var selectedGrade = (gradeSelect.value || "").trim();
        var current = (sectionSelect.value || "").trim();
        sectionSelect.innerHTML = "";
        if (!selectedGrade) {
            sectionSelect.disabled = true;
            var emptyOpt = document.createElement("option");
            emptyOpt.value = "";
            emptyOpt.textContent = "Seleccione un año primero";
            sectionSelect.appendChild(emptyOpt);
            sectionSelect.value = "";
            return;
        }
        var allowed = ["A", "B", "C"];
        sectionSelect.disabled = false;
        var placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = "Seleccione una sección";
        sectionSelect.appendChild(placeholder);
        allowed.forEach(function (sec) {
            var opt = document.createElement("option");
            opt.value = sec;
            opt.textContent = sec;
            sectionSelect.appendChild(opt);
        });
        var allOpt = document.createElement("option");
        allOpt.value = allowed.join(",");
        allOpt.textContent = allowed.join(", ");
        allOpt.setAttribute("data-all-sections-option", "1");
        sectionSelect.appendChild(allOpt);
        sectionSelect.value = (allowed.indexOf(current) >= 0 || current === allOpt.value) ? current : "";
        if (typeof window.creatorSyncCustomSelects === "function") {
            window.creatorSyncCustomSelects();
        }
    }

    function initCreatorSelectors() {
        var gradeSelect = byId("creator-grade");
        var sectionSelect = byId("creator-section");
        if (!gradeSelect || !sectionSelect) {
            return;
        }
        gradeSelect.addEventListener("change", function () {
            refreshCreatorSections(false);
            syncCreatorExamLinks();
        });
        sectionSelect.addEventListener("change", syncCreatorExamLinks);
        refreshCreatorSections(true);
        syncCreatorExamLinks();
    }

    function bindInlineGradingListeners() {
        var gradingScroll = byId("grading-questions-scroll");
        if (!gradingScroll || gradingScroll.dataset.gradingListenersBound === "true") {
            return;
        }
        gradingScroll.dataset.gradingListenersBound = "true";

        gradingScroll.addEventListener("focusin", function (evt) {
            if (!evt.target || !evt.target.hasAttribute || !evt.target.hasAttribute("data-inline-manual-score")) {
                return;
            }
            var v = String(evt.target.value || "").trim();
            if (v === "0,00" || v === "0.00" || v === "0") {
                try { evt.target.select(); } catch (_) {}
            }
        });

        gradingScroll.addEventListener("keydown", function (evt) {
            if (!evt.target || !evt.target.hasAttribute || !evt.target.hasAttribute("data-inline-manual-score")) {
                return;
            }
            if (evt.ctrlKey || evt.metaKey || evt.altKey) return;
            var navKeys = ["Backspace", "Delete", "Tab", "ArrowLeft", "ArrowRight", "Home", "End", "Enter"];
            if (navKeys.indexOf(evt.key) >= 0) return;

            var inp = evt.target;
            var start = inp.selectionStart != null ? inp.selectionStart : inp.value.length;
            var end = inp.selectionEnd != null ? inp.selectionEnd : inp.value.length;
            var before = inp.value.slice(0, start);
            var after = inp.value.slice(end);

            if (evt.key === ".") {
                evt.preventDefault();
                if ((before + after).indexOf(",") < 0) {
                    var left = before || "0";
                    inp.value = left + "," + after;
                    var caretPos = left.length + 1;
                    var resDot = sanitizeInlineScoreInput(inp);
                    try {
                        var clampedCaret = Math.min(caretPos, inp.value.length);
                        inp.setSelectionRange(clampedCaret, clampedCaret);
                    } catch (_) {}
                    syncInlineFinalScore(inp, resDot.warning);
                }
                return;
            }

            if (!/^[0-9,]$/.test(evt.key)) {
                evt.preventDefault();
                setInlineScoreWarning(inp, "Solo números y coma decimal (ej. 5,00).");
                return;
            }

            var candidate = before + evt.key + after;
            if (evt.key === "," && (before + after).indexOf(",") >= 0) {
                evt.preventDefault();
                return;
            }
            var parts = candidate.split(",");
            if (parts[0].length > 3 || (parts.length > 1 && parts[1].length > 2)) {
                evt.preventDefault();
                setInlineScoreWarning(inp, "Máximo 3 dígitos enteros y 2 decimales (ej. 5,00).");
                return;
            }
            var max = parseGradingNum(inp.getAttribute("data-max-points") || inp.getAttribute("max"));
            var candNum = parseGradingNum(candidate);
            if (max > 0 && candNum > max) {
                evt.preventDefault();
                inp.value = formatSpanishScore(max);
                setInlineScoreWarning(inp, "Máximo permitido: " + formatSpanishScore(max) + " pts");
                syncInlineFinalScore(inp, "Máximo permitido: " + formatSpanishScore(max) + " pts");
                return;
            }
        });

        var onInlineManualChange = function (evt) {
            if (!evt.target || !evt.target.hasAttribute || !evt.target.hasAttribute("data-inline-manual-score")) {
                return;
            }
            var res = sanitizeInlineScoreInput(evt.target);
            syncInlineFinalScore(evt.target, res.warning);
        };
        gradingScroll.addEventListener("input", onInlineManualChange);
        gradingScroll.addEventListener("change", onInlineManualChange);
        gradingScroll.addEventListener("paste", function (evt) {
            if (!evt.target || !evt.target.hasAttribute || !evt.target.hasAttribute("data-inline-manual-score")) {
                return;
            }
            var targetInput = evt.target;
            window.setTimeout(function () {
                var res = sanitizeInlineScoreInput(targetInput);
                syncInlineFinalScore(targetInput, res.warning);
            }, 0);
        });
        gradingScroll.addEventListener("focusout", function (evt) {
            if (!evt.target || !evt.target.hasAttribute || !evt.target.hasAttribute("data-inline-manual-score")) {
                return;
            }
            var res = sanitizeInlineScoreInput(evt.target, { isBlur: true });
            syncInlineFinalScore(evt.target, res.warning);
        });
    }

    function renderPendingUnnamedDraftNotice() {
        var raw = null;
        try {
            ["loyolaCreatorBrowserReloadNotice", "loyolaCreatorReloadNotice", "creatorReloadNotice"].forEach(function (k) {
                window.sessionStorage.removeItem(k);
                window.localStorage.removeItem(k);
            });
            raw = window.sessionStorage.getItem("loyolaCreatorUnnamedDraftNotice");
            if (raw) {
                window.sessionStorage.removeItem("loyolaCreatorUnnamedDraftNotice");
            }
        } catch (_) {
            return;
        }
        if (!raw) return;
        var parsed = null;
        try {
            parsed = JSON.parse(raw);
        } catch (_) {
            return;
        }
        if (!parsed || (parsed.savedAt && Date.now() - Number(parsed.savedAt) > 180000)) {
            return;
        }
        var container = byId("educator-views-container");
        if (!container || !container.parentNode) return;
        var existing = byId("unnamed-draft-saved-banner");
        if (existing && existing.parentNode) {
            existing.parentNode.removeChild(existing);
        }
        var banner = document.createElement("div");
        banner.id = "unnamed-draft-saved-banner";
        banner.setAttribute("data-unnamed-draft-saved-banner", "true");
        banner.setAttribute("role", "status");
        banner.setAttribute("aria-live", "polite");
        banner.className = "mx-6 lg:mx-8 mt-4 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950 flex flex-wrap items-center justify-between gap-3 shadow-2xs";
        var copy = document.createElement("div");
        copy.className = "flex items-start gap-2.5 min-w-0 flex-1";
        var icon = document.createElement("i");
        icon.className = "fa-solid fa-floppy-disk text-amber-700 mt-0.5 shrink-0";
        icon.setAttribute("aria-hidden", "true");
        var textWrap = document.createElement("p");
        textWrap.className = "m-0 leading-relaxed font-medium";
        var strong = document.createElement("strong");
        strong.className = "font-black";
        strong.textContent = "Borrador guardado como «sin nombre»: ";
        textWrap.appendChild(strong);
        textWrap.appendChild(
            document.createTextNode(
                parsed.mode === "reload"
                    ? "Tu avance quedó resguardado como borrador «sin nombre»."
                    : "Tu borrador quedó guardado como «sin nombre» en Evaluaciones."
            )
        );
        copy.appendChild(icon);
        copy.appendChild(textWrap);
        banner.appendChild(copy);

        var actions = document.createElement("div");
        actions.className = "flex items-center gap-2 shrink-0";
        if (parsed.examId && currentTopView !== "evaluations") {
            var openLink = document.createElement("a");
            openLink.href = getDashboardBasePath() + "?vista=evaluaciones&subvista=monitoreo&borrador=" + encodeURIComponent(String(parsed.examId));
            openLink.className = "text-[11px] font-bold px-2.5 py-1 rounded-lg bg-white border border-amber-300 text-amber-950 hover:bg-amber-100 transition-colors";
            openLink.textContent = "Ver en Evaluaciones";
            actions.appendChild(openLink);
        }
        var closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "text-amber-800 hover:text-amber-950 text-xs font-bold px-2 py-1 rounded-lg";
        closeBtn.setAttribute("aria-label", "Cerrar aviso");
        closeBtn.textContent = "Entendido";
        closeBtn.addEventListener("click", function () {
            if (banner.parentNode) banner.parentNode.removeChild(banner);
        });
        actions.appendChild(closeBtn);
        banner.appendChild(actions);

        container.parentNode.insertBefore(banner, container);
        if (typeof window.loyolaScheduleAutoDismiss === "function") {
            window.loyolaScheduleAutoDismiss(banner, 9000, function (el) {
                if (el && el.parentNode) el.parentNode.removeChild(el);
            });
        }
    }

    function init() {
        if (window._educatorInitDone) return;
        bindInlineGradingListeners();
        var initEl = byId("portal-init-data");
        var params = new URLSearchParams(window.location.search);
        var rawView = params.get("vista") || params.get("view") || (initEl && initEl.getAttribute("data-active-view")) || "home";
        var view = normalizeTopViewName(rawView);
        switchTopView(view);
        var rawSubview = params.get("subvista") || params.get("subview") || (initEl && initEl.getAttribute("data-active-subview")) || "monitoreo";
        switchEvalSubtab(normalizeEvalSubtab(rawSubview), { skipHistoryPush: true });
        applySummaryFilter(null);
        var initialStatsExam = params.get("examen") || params.get("exam") || "";
        var statsSelect = byId("stats-exam-select");
        if (statsSelect && initialStatsExam) {
            setFilterValue("stats-exam-select", initialStatsExam);
        }
        try { updateStatsByExam(); } catch (err) { console.error(err); }
        try { initCreatorSelectors(); } catch (err) { console.error(err); }
        try { initCalendarInteractions(); } catch (err) { console.error(err); }
        try { initHomeGreeting(); } catch (err) { console.error(err); }
        var urlGrade = params.get("grado") || params.get("grade") || "";
        var urlSection = params.get("seccion") || params.get("section") || "";
        var urlDate = params.get("fecha") || params.get("date") || "";
        var urlSubject = params.get("materia") || params.get("subject") || "";
        var isEditingUrl = Boolean(
            params.get("editar") ||
            params.get("edit") ||
            (view !== "stats" && (params.get("examen") || params.get("exam"))) ||
            byId("creator-edit-exam-data") ||
            isExamEditPathname()
        );
        if (view === "evaluations" && (urlGrade || urlSection)) {
            applyEvaluationsScope(urlGrade || "ALL", urlSection || "ALL", false);
        } else {
            applyEvaluationsScope("ALL", "ALL", false);
        }
        if (
            isEducatorDashboardPath(window.location.pathname) &&
            window.history &&
            typeof window.history.replaceState === "function" &&
            (params.has("view") || params.has("subview") || params.has("grade") || params.has("section") || params.has("draft") || params.has("edit") || params.has("exam"))
        ) {
            var normalizedParams = new URLSearchParams();
            normalizedParams.set("vista", toSpanishTopView(view));
            if (view === "evaluations") {
                normalizedParams.set("subvista", toSpanishEvalSubtab(currentEvalSubtab));
                if (urlGrade && urlGrade !== "ALL") normalizedParams.set("grado", urlGrade);
                if (urlSection && urlSection !== "ALL") normalizedParams.set("seccion", urlSection);
                var draftParam = params.get("borrador") || params.get("draft") || "";
                if (draftParam) normalizedParams.set("borrador", draftParam);
            } else if (view === "stats") {
                if (initialStatsExam) normalizedParams.set("examen", initialStatsExam);
            } else if (view === "creator") {
                var editParam = params.get("editar") || params.get("edit") || params.get("examen") || params.get("exam") || "";
                if (editParam) normalizedParams.set("editar", editParam);
            }
            try {
                window.history.replaceState(
                    window.history.state || { educatorView: view },
                    "",
                    getDashboardBasePath() + "?" + normalizedParams.toString()
                );
            } catch (_) {}
        }
        if (
            view === "evaluations" &&
            currentEvalSubtab === "trash" &&
            window.history &&
            typeof window.history.replaceState === "function" &&
            typeof window.history.pushState === "function"
        ) {
            var existingHistState = (window.history.state && typeof window.history.state === "object")
                ? window.history.state
                : {};
            if (!existingHistState.papeleraArmed) {
                var evalMonitorHref = buildEvaluationsUrl("monitor", historyState.grade, historyState.section);
                var evalTrashHref = buildEvaluationsUrl("trash", historyState.grade, historyState.section);
                try {
                    window.history.replaceState(
                        { educatorView: "evaluations", educatorSubview: "monitor", fromPapeleraBack: true },
                        "",
                        evalMonitorHref
                    );
                    window.history.pushState(
                        { educatorView: "evaluations", educatorSubview: "trash", papeleraArmed: true },
                        "",
                        evalTrashHref
                    );
                } catch (_) {}
            }
        }
        function readStoredCreatorRecovery() {
            try {
                var builderRoot = byId("view-creator") || byId("creator-builder");
                var userKey = (builderRoot && builderRoot.dataset.userKey) || "anon";
                var raw = window.localStorage.getItem("loyolaCreatorRecoveryDraft:" + userKey);
                if (!raw) return null;
                var parsed = JSON.parse(raw);
                return (parsed && parsed.payload) ? parsed : null;
            } catch (_) {
                return null;
            }
        }
        function hasStoredCreatorRecovery() {
            if (typeof window.creatorHasRecovery === "function") {
                try {
                    return Boolean(window.creatorHasRecovery());
                } catch (_) {}
            }
            return Boolean(readStoredCreatorRecovery());
        }
        if (view !== "evaluations" && !isEditingUrl && (urlGrade || urlSection || urlDate || urlSubject)) {
            if (hasStoredCreatorRecovery()) {
                var storedSnap = readStoredCreatorRecovery();
                switchTopView("creator", true);
                if (window.history && typeof window.history.replaceState === "function") {
                    try {
                        var recHref = getDashboardBasePath() + "?vista=creador" +
                            (storedSnap && storedSnap.editingExamId ? ("&editar=" + encodeURIComponent(String(storedSnap.editingExamId))) : "");
                        window.history.replaceState({ educatorView: "creator" }, "", recHref);
                    } catch (_) {}
                }
            } else {
                openCreatorWithContext({
                    subject: urlSubject,
                    grade: urlGrade,
                    section: urlSection,
                    date: urlDate
                });
            }
        }
        try { renderPendingUnnamedDraftNotice(); } catch (err) { console.error(err); }
        window._educatorInitDone = true;
    }

    window.addEventListener("popstate", function (event) {
        if (!window._educatorInitDone) return;
        if (typeof window.creatorHandlePopstate === "function" && window.creatorHandlePopstate(event)) {
            return;
        }
        try {
            var nowUrl = new URL(window.location.href);
            if (isEducatorDashboardPath(nowUrl.pathname)) {
                var targetView = normalizeTopViewName(nowUrl.searchParams.get("vista") || nowUrl.searchParams.get("view") || "home");
                var targetSub = normalizeEvalSubtab(nowUrl.searchParams.get("subvista") || nowUrl.searchParams.get("subview") || "monitoreo");
                if (
                    currentTopView === "evaluations" &&
                    currentEvalSubtab === "trash" &&
                    (targetView === "home" || (targetView === "evaluations" && targetSub === "trash"))
                ) {
                    var evalHref = buildEvaluationsUrl("monitor", historyState.grade, historyState.section);
                    if (window.history && typeof window.history.replaceState === "function") {
                        window.history.replaceState(
                            { educatorView: "evaluations", educatorSubview: "monitor" },
                            "",
                            evalHref
                        );
                    }
                    if (typeof window.portalLeaveTrashToEvaluations === "function") {
                        window.portalLeaveTrashToEvaluations(evalHref);
                    } else if (typeof window.portalPushNavUrl === "function") {
                        window.portalPushNavUrl(evalHref, true);
                    }
                    applyEducatorUrlState(new URL(evalHref, window.location.origin));
                    return;
                }
                applyEducatorUrlState(nowUrl);
            }
        } catch (_) {}
    });

    window.addEventListener("pageshow", function (event) {
        if (!event || !event.persisted || !window._educatorInitDone) return;
        try {
            var nowUrl = new URL(window.location.href);
            if (isEducatorDashboardPath(nowUrl.pathname)) {
                applyEducatorUrlState(nowUrl);
            }
        } catch (_) {}
    });

    function cleanupEducatorTimers() {
        stopDashboardMonitorPolling();
        if (gradingFeedbackTimer !== null) {
            window.clearTimeout(gradingFeedbackTimer);
            gradingFeedbackTimer = null;
        }
        if (creatorPastDateFeedbackTimer !== null) {
            window.clearTimeout(creatorPastDateFeedbackTimer);
            creatorPastDateFeedbackTimer = null;
        }
    }

    document.addEventListener("visibilitychange", syncDashboardMonitorLifecycle);
    window.addEventListener("focus", function () {
        if (isDashboardMonitorActive()) {
            fetchDashboardMonitor();
        }
    });
    try {
        if (typeof BroadcastChannel === "function") {
            var dashboardActivityChannel = new BroadcastChannel("loyola_exam_activity");
            dashboardActivityChannel.addEventListener("message", function () {
                if (isDashboardMonitorActive()) {
                    fetchDashboardMonitor();
                }
            });
            window.addEventListener("pagehide", function () {
                try { dashboardActivityChannel.close(); } catch (_) {}
            });
        }
    } catch (_) {}
    window.addEventListener("pagehide", cleanupEducatorTimers);
    window.addEventListener("beforeunload", cleanupEducatorTimers);

    document.addEventListener("click", function (event) {
        if (!event.target || !event.target.closest) return;
        var link = event.target.closest('a[href^="#"]');
        if (!link) return;
        var id = (link.getAttribute("href") || "").slice(1);
        if (id && byId(id) && byId(id).classList.contains("educator-modal")) {
            event.preventDefault();
            openEducatorModal(id);
        }
    });
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }

    var api = {
        switchTopView: switchTopView,
        toggleElement: toggleElement,
        toggleAcademicYearAccordion: toggleAcademicYearAccordion,
        setAllSectionsCollapsed: setAllSectionsCollapsed,
        openEducatorModal: openEducatorModal,
        closeEducatorModal: closeEducatorModal,
        closeStudentsModal: function () { closeModalById("students-modal"); },
        closeCalendarModal: function () { closeModalById("calendar-modal"); },
        closeSummaryBadgeModal: function () { closeModalById("summary-badge-modal"); },
        closeConfirmCreateModal: function () { closeModalById("confirm-create-modal"); },
        openCreatorWithContext: openCreatorWithContext,
        openGeneralCreateModal: openGeneralCreateModal,
        openCreateFromEvaluationsView: openCreateFromEvaluationsView,
        handleSummaryBadgeClick: handleSummaryBadgeClick,
        openSectionStudents: openSectionStudents,
        goFromStudentsToEvaluations: goFromStudentsToEvaluations,
        openSectionEvaluations: openSectionEvaluations,
        openAllEvaluations: openAllEvaluations,
        openExamRowInGrading: openExamRowInGrading,
        handleHistoryYearChange: handleHistoryYearChange,
        handleHistoryFilterChange: handleHistoryFilterChange,
        resetHistoryFilters: resetHistoryFilters,
        switchEvalSubtab: switchEvalSubtab,
        leaveTrashToEvaluations: leaveTrashToEvaluations,
        openCalendarDayModal: openCalendarDayModal,
        openMonthCalendarModal: openMonthCalendarModal,
        educatorApplyInPageUrl: educatorApplyInPageUrl,
        handleGradingYearChange: handleGradingYearChange,
        handleGradingSectionChange: handleGradingSectionChange,
        handleGradingFilterChange: handleGradingFilterChange,
        changeGradingSubmissionsPage: changeGradingSubmissionsPage,
        selectGradingSubmissionById: selectGradingSubmissionById,
        changeQuestionsPerPage: changeQuestionsPerPage,
        changeQuestionsPage: changeQuestionsPage,
        saveInlineGradingSubmission: saveInlineGradingSubmission,
        openSectionInGrading: openSectionInGrading,
        resetGradingFiltersToAllAndOpen: resetGradingFiltersToAllAndOpen,
        updateStatsByExam: updateStatsByExam,
        openStatsInGrading: openStatsInGrading,
        openExamDetailModal: openExamDetailModal,
        openExamEditFromDetail: openExamEditFromDetail,
        closeExamEditInline: closeExamEditInline,
        saveExamScheduleFromDetail: saveExamScheduleFromDetail,
        refreshCalendarUI: refreshCalendarUI
    };
    Object.keys(api).forEach(function (name) {
        window[name] = api[name];
    });
})();
