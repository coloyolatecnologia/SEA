(function () {
    "use strict";

    const LABELS = {
        simple: "Selección simple",
        multiple: "Selección múltiple",
        truefalse: "Verdadero / Falso",
        short: "Respuesta corta",
        fill: "Rellenar espacios",
        dragdrop: "Arrastrar y soltar",
        matching: "Emparejamiento",
        multimedia: "Multimedia",
    };
    const ICONS = {
        simple: "fa-solid fa-list-check",
        multiple: "fa-solid fa-square-check",
        truefalse: "fa-solid fa-toggle-on",
        short: "fa-solid fa-pen-clip",
        fill: "fa-solid fa-pen-to-square",
        dragdrop: "fa-solid fa-arrows-up-down-left-right",
        matching: "fa-solid fa-link",
        multimedia: "fa-solid fa-photo-film",
    };
    const SECTION_HINTS = {
        simple: "Tema del Docente",
        multiple: "Tema del Docente",
        truefalse: "Tema del Docente",
        short: "Tema del Docente",
        fill: "Tema del Docente",
        dragdrop: "Tema del Docente",
        matching: "Tema del Docente",
        multimedia: "Recursos y preguntas",
    };
    const state = {
        generated: 0,
        simulationSubmitted: null,
        editingExamId: null,
        editingOriginalDate: "",
    };

    let root = null;
    let sectionsContainer = null;
    let feedback = null;
    let addMenu = null;
    let totalQuestions = null;
    let totalPoints = null;
    let studentTitle = null;
    let studentMeta = null;
    let studentProgress = null;
    let studentResult = null;

    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }

    function nextId(prefix) {
        state.generated += 1;
        return prefix + "-" + state.generated;
    }

    function elementFromHtml(html) {
        const template = document.createElement("template");
        template.innerHTML = html.trim();
        return template.content.firstElementChild;
    }

    function defaultSectionTitle(type) {
        return SECTION_HINTS[type] || "Tema del Docente";
    }

    function formatNumber(value) {
        const number = Number(value) || 0;
        return Number.isInteger(number)
            ? String(number)
            : number.toFixed(1).replace(/\.0$/, "");
    }

    function formatDate(value) {
        if (!value) {
            return "";
        }
        const parts = String(value).split("-");
        if (parts.length === 3) {
            return parts[2] + "/" + parts[1] + "/" + parts[0];
        }
        return value;
    }

    function getCookie(name) {
        const prefix = name + "=";
        const parts = document.cookie ? document.cookie.split(";") : [];
        for (let index = 0; index < parts.length; index += 1) {
            const part = parts[index].trim();
            if (part.indexOf(prefix) === 0) {
                return decodeURIComponent(part.slice(prefix.length));
            }
        }
        return "";
    }

    function initialize() {
        root = document.getElementById("view-creator");
        if (!root || root.dataset.creatorReady === "true") {
            return;
        }
        root.dataset.creatorReady = "true";

        sectionsContainer = root.querySelector("#creator-sections");
        feedback = root.querySelector("#creator-feedback");
        addMenu = root.querySelector("#creator-add-menu");
        totalQuestions = root.querySelector("#creator-total-questions");
        totalPoints = root.querySelector("#creator-total-points");
        studentTitle = root.querySelector("#student-exam-title");
        studentMeta = root.querySelector("#student-exam-meta");
        studentProgress = root.querySelector("#student-answer-progress");
        studentResult = root.querySelector("#student-simulation-result");

        bindEvents();

        const editDataEl = document.getElementById("creator-edit-exam-data");
        let loadedEditExam = false;
        if (editDataEl) {
            try {
                const editExamData = JSON.parse(editDataEl.textContent || "null");
                if (editExamData && editExamData.id) {
                    loadExamIntoCreator(editExamData);
                    loadedEditExam = true;
                }
            } catch (_) {
                loadedEditExam = false;
            }
        }
        if (!loadedEditExam) {
            addSection("simple", false);
        }
        updateTotals();
        syncStudentMeta();
        window.creatorSetAllCollapsed = setAllCollapsed;
        window.creatorLoadExam = loadExamIntoCreator;
        window.creatorResetForNew = resetCreatorForNew;
    }

    function bindEvents() {
        root.addEventListener("pointerdown", handlePointerDown);
        root.addEventListener("click", handleClick);
        root.addEventListener("change", handleChange);
        root.addEventListener("input", handleInput);

        ["creator-subject", "creator-title", "creator-grade", "creator-section", "creator-date", "creator-duration"].forEach(function (id) {
            const field = document.getElementById(id);
            if (!field) {
                return;
            }
            field.addEventListener("change", syncStudentMeta);
            field.addEventListener("input", syncStudentMeta);
        });

        const gradeSelect = document.getElementById("creator-grade");
        const sectionSelect = document.getElementById("creator-section");
        const sectionsDataEl = document.getElementById("creator-sections-by-grade");
        let sectionsByGrade = {};
        if (sectionsDataEl) {
            try {
                sectionsByGrade = JSON.parse(sectionsDataEl.textContent || "{}") || {};
            } catch (_) {
                sectionsByGrade = {};
            }
        }
        function syncSectionsForGrade() {
            if (!gradeSelect || !sectionSelect) return;
            const selectedGrade = (gradeSelect.value || "").trim();
            const previousSection = (sectionSelect.value || "").trim();
            sectionSelect.innerHTML = "";
            if (!selectedGrade) {
                sectionSelect.disabled = true;
                const opt = document.createElement("option");
                opt.value = "";
                opt.textContent = "Seleccione un año primero";
                sectionSelect.appendChild(opt);
                sectionSelect.value = "";
                syncStudentMeta();
                return;
            }
            const allowed = Array.isArray(sectionsByGrade[selectedGrade]) ? sectionsByGrade[selectedGrade] : [];
            sectionSelect.disabled = allowed.length === 0;
            const placeholder = document.createElement("option");
            placeholder.value = "";
            placeholder.textContent = allowed.length ? "Seleccione una sección" : "Sin secciones registradas";
            sectionSelect.appendChild(placeholder);
            allowed.forEach(function (sec) {
                const opt = document.createElement("option");
                opt.value = sec;
                opt.textContent = sec;
                sectionSelect.appendChild(opt);
            });
            sectionSelect.value = allowed.includes(previousSection) ? previousSection : "";
            syncStudentMeta();
        }
        if (gradeSelect) {
            gradeSelect.addEventListener("change", syncSectionsForGrade);
            syncSectionsForGrade();
        }
        window.creatorSyncSectionsForGrade = syncSectionsForGrade;
    }

    function setSelectValueWithFallback(selectEl, value, labelPrefix) {
        if (!selectEl || !value) return;
        const target = String(value).trim();
        const exists = Array.prototype.some.call(selectEl.options, function (opt) {
            return opt.value === target;
        });
        if (!exists) {
            const opt = document.createElement("option");
            opt.value = target;
            opt.textContent = labelPrefix ? (labelPrefix + target) : target;
            selectEl.appendChild(opt);
        }
        selectEl.value = target;
    }

    function resetCreatorForNew() {
        if (!root || !state.editingExamId) return;
        state.editingExamId = null;
        state.editingOriginalDate = "";
        const heading = document.getElementById("creator-page-heading");
        const subtitle = document.getElementById("creator-page-subtitle");
        if (heading) heading.textContent = "Creador de Exámenes";
        if (subtitle) subtitle.textContent = "Diseña la evaluación por secciones, con ocho tipos de pregunta y simulación del estudiante.";
        const titleField = document.getElementById("creator-title");
        const tokenField = document.getElementById("creator-token");
        const lateField = document.getElementById("creator-allow-late");
        if (titleField) titleField.value = "";
        if (tokenField) tokenField.value = "Se genera al guardar";
        if (lateField) lateField.checked = false;
        if (sectionsContainer) {
            sectionsContainer.innerHTML = "";
            addSection("simple", false);
        }
        updateTotals();
        syncStudentMeta();
    }

    function loadExamIntoCreator(examData) {
        if (!root || !examData) return;
        state.editingExamId = examData.id || null;
        state.editingOriginalDate = examData.date || "";

        const heading = document.getElementById("creator-page-heading");
        const subtitle = document.getElementById("creator-page-subtitle");
        if (heading) heading.textContent = "Editar Evaluación";
        if (subtitle) {
            subtitle.textContent = examData.has_submissions
                ? "Esta evaluación ya tiene entregas: puedes ajustar metadatos y horario, pero las preguntas existentes permanecen protegidas."
                : "Modifica la configuración, secciones y preguntas de esta evaluación en el creador integrado.";
        }

        const subjectEl = document.getElementById("creator-subject");
        const titleEl = document.getElementById("creator-title");
        const gradeEl = document.getElementById("creator-grade");
        const sectionEl = document.getElementById("creator-section");
        const dateEl = document.getElementById("creator-date");
        const durationEl = document.getElementById("creator-duration");
        const tokenEl = document.getElementById("creator-token");
        const lateEl = document.getElementById("creator-allow-late");

        if (subjectEl && examData.subject) setSelectValueWithFallback(subjectEl, examData.subject);
        if (titleEl) titleEl.value = examData.title || "";
        if (gradeEl && examData.grade) {
            setSelectValueWithFallback(gradeEl, examData.grade);
            if (typeof window.creatorSyncSectionsForGrade === "function") {
                window.creatorSyncSectionsForGrade();
            }
        }
        if (sectionEl && examData.section) {
            sectionEl.disabled = false;
            setSelectValueWithFallback(sectionEl, examData.section);
        }
        if (dateEl && examData.date) {
            dateEl.value = examData.date;
        }
        if (durationEl && examData.duration) durationEl.value = String(examData.duration);
        if (tokenEl && examData.link_token) tokenEl.value = examData.link_token;
        if (lateEl) lateEl.checked = Boolean(examData.allow_late);

        if (sectionsContainer) {
            sectionsContainer.innerHTML = "";
        }
        const sections = Array.isArray(examData.sections) ? examData.sections : [];
        if (!sections.length) {
            addSection("simple", false);
        } else {
            sections.forEach(function (secData) {
                const secType = LABELS[secData.type] ? secData.type : "simple";
                addSection(secType, false);
                const sectionElNode = sectionsContainer.lastElementChild;
                if (!sectionElNode) return;
                const secTitleInput = sectionElNode.querySelector("[data-section-title]");
                if (secTitleInput && secData.title) {
                    secTitleInput.value = secData.title;
                }
                const mediaList = Array.isArray(secData.media) ? secData.media : [];
                mediaList.forEach(function (m) {
                    addSectionMediaRow(sectionElNode, m.kind || "imagen", m.url || "", m.title || "");
                });
                const qList = sectionElNode.querySelector("[data-question-list]");
                if (qList) qList.innerHTML = "";
                const questions = Array.isArray(secData.questions) ? secData.questions : [];
                questions.forEach(function (qData) {
                    const qType = LABELS[qData.type] ? qData.type : "short";
                    addQuestionItem(sectionElNode, qType, false);
                    const card = qList ? qList.lastElementChild : null;
                    if (!card) return;
                    const promptEl = card.querySelector("[data-prompt]");
                    const pointsEl = card.querySelector("[data-points]");
                    if (promptEl) promptEl.value = qData.prompt || "";
                    if (pointsEl && qData.points) pointsEl.value = String(qData.points);

                    if (qType === "simple" || qType === "multiple" || qType === "fill") {
                        const optList = card.querySelector("[data-options]");
                        if (optList) optList.innerHTML = "";
                        const opts = Array.isArray(qData.options) ? qData.options : [];
                        opts.forEach(function (opt) {
                            addOption(card, card.getAttribute("data-choice-mode"), opt.text || "", Boolean(opt.correct));
                        });
                    } else if (qType === "truefalse") {
                        card.setAttribute("data-answer", qData.answer === false ? "false" : "true");
                        syncTruthButtons(card);
                    } else if (qType === "short" || qType === "multimedia") {
                        const refEl = card.querySelector("[data-reference]");
                        if (refEl) refEl.value = qData.answer || "";
                    } else if (qType === "dragdrop" || qType === "matching") {
                        const pairsList = card.querySelector("[data-pairs]");
                        if (pairsList) pairsList.innerHTML = "";
                        const pairs = Array.isArray(qData.pairs) ? qData.pairs : [];
                        pairs.forEach(function (pair) {
                            addPairRow(card, pair.left || "", pair.right || "");
                        });
                    }

                    if (qData.media && qData.media.url) {
                        const mk = card.querySelector("[data-media-kind]");
                        const mu = card.querySelector("[data-media-url]");
                        const mt = card.querySelector("[data-media-title]");
                        if (mk && qData.media.kind) mk.value = qData.media.kind;
                        if (mu) mu.value = qData.media.url || "";
                        if (mt) mt.value = qData.media.title || "";
                    }
                });
            });
        }
        updateTotals();
        syncStudentMeta();
    }

    function handlePointerDown(event) {
        const input = event.target.closest("[data-select-correct]");
        if (!input || input.type !== "radio") {
            return;
        }
        input.dataset.wasChecked = input.checked ? "true" : "false";
    }

    function handleClick(event) {
        const clickedRadio = event.target.closest("[data-select-correct]");
        if (clickedRadio && clickedRadio.type === "radio") {
            const card = clickedRadio.closest("[data-question]");
            const isStudentMode = document.body.classList.contains("student-mode");
            if (
                !isStudentMode &&
                card &&
                card.getAttribute("data-choice-mode") === "single" &&
                clickedRadio.dataset.wasChecked === "true"
            ) {
                clickedRadio.checked = false;
                const row = clickedRadio.closest("[data-option-row]");
                if (row) {
                    row.setAttribute("data-correct", "false");
                    row.classList.remove("is-correct");
                }
            }
            clickedRadio.dataset.wasChecked = "false";
        }

        const trigger = event.target.closest("[data-action]");
        if (!trigger || !root.contains(trigger)) {
            return;
        }
        const action = trigger.getAttribute("data-action");

        if (action === "toggle-add-menu") {
            event.preventDefault();
            addMenu.classList.toggle("hidden");
            return;
        }
        if (action === "add-section") {
            event.preventDefault();
            addMenu.classList.add("hidden");
            addSection(trigger.getAttribute("data-type") || "simple", true);
            return;
        }
        if (action === "toggle-simulation") {
            event.preventDefault();
            toggleSimulation();
            return;
        }
        if (action === "save-draft" || action === "save-publish") {
            event.preventDefault();
            saveExam(action === "save-publish", trigger);
            return;
        }
        if (action === "student-submit") {
            event.preventDefault();
            submitSimulation();
            return;
        }

        const section = trigger.closest("[data-section]");
        const card = trigger.closest("[data-question]");

        if (action === "toggle-section-collapse" && section) {
            event.preventDefault();
            toggleCollapsed(
                section.querySelector("[data-section-body]"),
                trigger.querySelector("[data-toggle-icon]")
            );
            return;
        }
        if (action === "toggle-question-collapse" && card) {
            event.preventDefault();
            toggleCollapsed(
                card.querySelector("[data-question-body]"),
                trigger.querySelector("[data-toggle-icon]")
            );
            return;
        }
        if (action === "remove-section" && section) {
            event.preventDefault();
            const titleEl = section.querySelector("[data-section-title]");
            const sectionName = (titleEl && titleEl.value.trim()) || "esta sección";
            const questionCount = section.querySelectorAll("[data-question]").length;
            const confirmFn = typeof window.loyolaConfirm === "function"
                ? window.loyolaConfirm
                : function (opts) { return Promise.resolve(window.confirm(opts.message)); };
            confirmFn({
                title: "Eliminar sección",
                message: 'Se eliminará la sección "' + sectionName + '" junto con ' + questionCount + (questionCount === 1 ? " pregunta." : " preguntas.") + " Esta acción no se puede deshacer.",
                confirmLabel: "Eliminar",
                cancelLabel: "Cancelar",
                danger: true,
            }).then(function (confirmed) {
                if (!confirmed) {
                    return;
                }
                section.remove();
                updateTotals();
                syncStudentMeta();
            });
            return;
        }
        if (action === "add-question" && section) {
            event.preventDefault();
            addQuestionItem(
                section,
                trigger.getAttribute("data-type") || section.getAttribute("data-section-type"),
                true
            );
            return;
        }
        if (action === "remove-question" && card) {
            event.preventDefault();
            const promptEl = card.querySelector("[data-prompt]");
            const promptText = promptEl ? promptEl.value.trim() : "";
            const preview = promptText
                ? ' ("' + (promptText.length > 70 ? promptText.slice(0, 70) + "…" : promptText) + '")'
                : "";
            const confirmFn = typeof window.loyolaConfirm === "function"
                ? window.loyolaConfirm
                : function (opts) { return Promise.resolve(window.confirm(opts.message)); };
            confirmFn({
                title: "Eliminar pregunta",
                message: "Se eliminará esta pregunta" + preview + " de la evaluación. Esta acción no se puede deshacer.",
                confirmLabel: "Eliminar",
                cancelLabel: "Cancelar",
                danger: true,
            }).then(function (confirmed) {
                if (!confirmed) {
                    return;
                }
                card.remove();
                updateTotals();
            });
            return;
        }
        if (action === "points-up" && card) {
            event.preventDefault();
            stepPoints(card, 0.5);
            return;
        }
        if (action === "points-down" && card) {
            event.preventDefault();
            stepPoints(card, -0.5);
            return;
        }
        if (action === "add-option" && card) {
            event.preventDefault();
            addOption(card, card.getAttribute("data-choice-mode"), "", false);
            return;
        }
        if (action === "remove-option") {
            event.preventDefault();
            const row = trigger.closest("[data-option-row]");
            if (row) {
                row.remove();
            }
            return;
        }
        if (action === "set-tf" && card) {
            event.preventDefault();
            card.setAttribute("data-answer", trigger.getAttribute("data-value"));
            syncTruthButtons(card);
            return;
        }
        if (action === "add-pair" && card) {
            event.preventDefault();
            addPairRow(card, "", "");
            return;
        }
        if (action === "remove-pair") {
            event.preventDefault();
            const row = trigger.closest("[data-pair-row]");
            if (row) {
                row.remove();
            }
            return;
        }
        if (action === "add-section-media" && section) {
            event.preventDefault();
            addSectionMediaRow(section, "", "", "");
            return;
        }
        if (action === "remove-section-media") {
            event.preventDefault();
            const row = trigger.closest("[data-section-media-row]");
            if (row) {
                const titleInput = row.querySelector("[data-media-title]");
                const mediaName = titleInput && titleInput.value.trim() ? ' "' + titleInput.value.trim() + '"' : "";
                const confirmFn = typeof window.loyolaConfirm === "function"
                    ? window.loyolaConfirm
                    : function (opts) { return Promise.resolve(window.confirm(opts.message)); };
                confirmFn({
                    title: "Eliminar recurso multimedia",
                    message: "Se eliminará el recurso multimedia" + mediaName + " de esta sección.",
                    confirmLabel: "Eliminar",
                    cancelLabel: "Cancelar",
                    danger: true,
                }).then(function (confirmed) {
                    if (confirmed) {
                        row.remove();
                    }
                });
            }
        }
    }

    function handleChange(event) {
        const isStudentMode = document.body.classList.contains("student-mode");

        const correctInput = event.target.closest("[data-select-correct]");
        if (correctInput && !isStudentMode) {
            const row = correctInput.closest("[data-option-row]");
            const card = correctInput.closest("[data-question]");
            if (row && card) {
                const mode = card.getAttribute("data-choice-mode");
                if (mode === "single" && correctInput.checked) {
                    card.querySelectorAll("[data-option-row]").forEach(function (other) {
                        other.setAttribute("data-correct", "false");
                        other.classList.remove("is-correct");
                        const otherInput = other.querySelector("[data-select-correct]");
                        if (otherInput && other !== row) {
                            otherInput.checked = false;
                        }
                    });
                }
                row.setAttribute("data-correct", correctInput.checked ? "true" : "false");
                row.classList.toggle("is-correct", correctInput.checked);
            }
        }

        const fillInput = event.target.closest("[data-fill-correct]");
        if (fillInput && !isStudentMode) {
            const row = fillInput.closest("[data-option-row]");
            if (row) {
                row.setAttribute("data-correct", fillInput.checked ? "true" : "false");
                row.classList.toggle("is-correct", fillInput.checked);
            }
        }

        if (event.target.matches("[data-points]")) {
            updateTotals();
        }
        if (event.target.matches("[data-section-title]")) {
            syncStudentMeta();
        }
        if (event.target.matches("[data-tf-student]") || event.target.matches("[data-answer-key]")) {
            updateAnsweredCount();
        }
        if (event.target.matches(".student-answer-field")) {
            updateAnsweredCount();
        }
    }

    function handleInput(event) {
        if (event.target.matches("[data-points]")) {
            updateTotals();
        }
        if (event.target.matches(".student-answer-field")) {
            updateAnsweredCount();
        }
        if (
            event.target.id === "creator-subject" ||
            event.target.id === "creator-title" ||
            event.target.id === "creator-duration" ||
            event.target.id === "creator-date"
        ) {
            syncStudentMeta();
        }
    }

    function toggleCollapsed(body, icon) {
        if (!body) {
            return;
        }
        const collapsed = body.classList.toggle("collapsed-body");
        if (icon) {
            icon.classList.toggle("fa-chevron-right", collapsed);
            icon.classList.toggle("fa-chevron-down", !collapsed);
        }
    }

    function setAllCollapsed(collapsed) {
        if (!root) {
            return;
        }
        root.querySelectorAll("[data-section-body]").forEach(function (body) {
            body.classList.toggle("collapsed-body", collapsed);
            const icon = body.parentElement.querySelector("[data-toggle-icon]");
            if (icon) {
                icon.classList.toggle("fa-chevron-right", collapsed);
                icon.classList.toggle("fa-chevron-down", !collapsed);
            }
        });
        root.querySelectorAll("[data-question-body]").forEach(function (body) {
            body.classList.toggle("collapsed-body", collapsed);
            const icon = body.parentElement.querySelector("[data-toggle-icon]");
            if (icon) {
                icon.classList.toggle("fa-chevron-right", collapsed);
                icon.classList.toggle("fa-chevron-down", !collapsed);
            }
        });
    }

    function addSection(type, focus) {
        if (!LABELS[type]) {
            type = "simple";
        }
        const section = elementFromHtml(
            '<div class="creator-section bg-white border border-neutral-200 rounded-2xl overflow-hidden max-w-full" data-section data-section-type="' +
                type +
                '">' +
                '<div class="px-5 py-3.5 bg-neutral-50 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-2 min-w-0">' +
                '<div class="flex items-center gap-2.5 flex-1 min-w-0">' +
                '<button type="button" data-action="toggle-section-collapse" class="w-7 h-7 rounded-lg bg-white border border-neutral-300 hover:bg-neutral-100 text-neutral-700 flex items-center justify-center shrink-0" title="Colapsar / Expandir sección">' +
                '<i data-toggle-icon class="fa-solid fa-chevron-down text-xs transition-transform duration-200"></i>' +
                "</button>" +
                '<i class="' +
                ICONS[type] +
                ' text-loyola text-xs shrink-0"></i>' +
                '<input data-section-title type="text" value="' +
                escapeHtml(defaultSectionTitle(type)) +
                '" class="min-w-0 flex-1 bg-transparent border-0 text-sm font-black text-neutral-900 focus:outline-none focus:ring-0 p-0 teacher-editable-field">' +
                "</div>" +
                '<div class="flex items-center gap-2 shrink-0">' +
                '<button type="button" data-action="remove-section" class="w-7 h-7 rounded-lg text-loyola hover:text-red-800 hover:bg-red-50 flex items-center justify-center transition-colors" title="Eliminar sección">' +
                '<i class="fa-solid fa-trash-can text-xs"></i>' +
                "</button>" +
                "</div>" +
                "</div>" +
                '<div data-section-body class="p-5 space-y-4 section-collapsible-body min-w-0">' +
                (type === "multimedia" ? sectionMediaMarkup() : "") +
                '<div data-question-list class="space-y-3"></div>' +
                '<button type="button" data-action="add-question" data-type="' +
                (type === "multimedia" ? "short" : type) +
                '" class="w-full py-2.5 border border-dashed border-neutral-300 hover:border-neutral-900 rounded-lg text-[11px] font-bold text-neutral-700 hover:text-neutral-900 transition-colors flex items-center justify-center gap-2 teacher-only">' +
                '<i class="fa-solid fa-plus text-[10px]"></i> Añadir pregunta a esta sección' +
                "</button>" +
                "</div>" +
                "</div>"
        );

        sectionsContainer.appendChild(section);
        addQuestionItem(section, type === "multimedia" ? "short" : type, false);
        if (focus) {
            const titleInput = section.querySelector("[data-section-title]");
            if (titleInput) {
                titleInput.focus();
                titleInput.select();
            }
        }
        updateTotals();
        syncStudentMeta();
    }

    function sectionMediaMarkup() {
        return (
            '<div class="teacher-only bg-white border border-neutral-200 rounded-xl p-3 space-y-2">' +
            '<div class="flex items-center justify-between gap-2">' +
            '<div><p class="text-[10px] font-black uppercase tracking-wider text-neutral-500">Recursos multimedia</p>' +
            '<p class="text-[10px] text-neutral-400">Enlaces de imágenes, audio, video o documentos.</p></div>' +
            '<button type="button" data-action="add-section-media" class="text-[10px] font-bold bg-neutral-900 text-white px-2.5 py-1.5 rounded-md hover:bg-neutral-800">' +
            '<i class="fa-solid fa-plus mr-1"></i> Añadir recurso</button>' +
            "</div>" +
            '<div data-section-media-list class="space-y-2"></div>' +
            "</div>"
        );
    }

    function addSectionMediaRow(section, kind, url, title) {
        const list = section.querySelector("[data-section-media-list]");
        if (!list) {
            return;
        }
        const row = elementFromHtml(
            '<div class="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center" data-section-media-row>' +
            '<select data-media-kind class="sm:col-span-2 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5 bg-white">' +
            '<option value="imagen">Imagen</option>' +
            '<option value="audio">Audio</option>' +
            '<option value="video">Video</option>' +
            '<option value="document">Documento</option>' +
            '<option value="drive">Drive</option>' +
            "</select>" +
            '<input data-media-url type="url" value="' +
            escapeHtml(url) +
            '" placeholder="https://..." class="sm:col-span-7 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<input data-media-title type="text" value="' +
            escapeHtml(title) +
            '" placeholder="Título" class="sm:col-span-2 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<button type="button" data-action="remove-section-media" class="sm:col-span-1 w-7 h-7 rounded-md text-neutral-400 hover:text-red-700 hover:bg-red-50 flex items-center justify-center"><i class="fa-solid fa-xmark text-xs"></i></button>' +
            "</div>"
        );
        const select = row.querySelector("[data-media-kind]");
        if (select) {
            select.value = kind || "imagen";
        }
        list.appendChild(row);
    }

    function questionOrdinalLabel(index) {
        const ordinals = [
            "Primera pregunta",
            "Segunda pregunta",
            "Tercera pregunta",
            "Cuarta pregunta",
            "Quinta pregunta",
            "Sexta pregunta",
            "Séptima pregunta",
            "Octava pregunta",
            "Novena pregunta",
            "Décima pregunta",
        ];
        return ordinals[index] || ("Pregunta " + (index + 1));
    }

    function addQuestionItem(section, type, focus) {
        if (!LABELS[type]) {
            type = "short";
        }
        const itemId = nextId("creator-item");
        const questionIndex = section.querySelectorAll("[data-question]").length;
        const card = elementFromHtml(
            '<div class="creator-question-card bg-neutral-50/60 border border-neutral-200 rounded-xl p-4 space-y-3" data-question data-item-type="' +
                type +
                '" data-item-id="' +
                itemId +
                '" data-choice-mode="' +
                (type === "simple" ? "single" : type === "multiple" ? "multi" : type === "fill" ? "fill" : "none") +
                '">' +
                '<div class="flex flex-wrap items-start justify-between gap-2">' +
                '<div class="flex items-center gap-2 flex-1 min-w-0">' +
                '<button type="button" data-action="toggle-question-collapse" class="w-6 h-6 rounded-md bg-white border border-neutral-300 hover:bg-neutral-100 text-neutral-700 flex items-center justify-center shrink-0" title="Colapsar / Expandir pregunta">' +
                '<i data-toggle-icon class="fa-solid fa-chevron-down text-[10px] transition-transform duration-200"></i>' +
                "</button>" +
                '<i class="' +
                ICONS[type] +
                ' text-loyola text-[11px] shrink-0"></i>' +
                '<span class="text-[11px] font-bold uppercase tracking-wider text-neutral-700 truncate">' +
                questionOrdinalLabel(questionIndex) +
                "</span>" +
                "</div>" +
                '<div class="flex items-center gap-1.5 shrink-0">' +
                '<div class="flex items-center bg-neutral-900 border border-neutral-900 rounded-lg overflow-hidden text-white">' +
                '<button type="button" data-action="points-down" class="w-7 h-7 text-neutral-200 hover:bg-neutral-800 hover:text-white transition-colors" title="Restar puntos"><i class="fa-solid fa-minus text-[9px]"></i></button>' +
                '<input data-points type="number" min="0.01" step="0.5" value="5" class="w-11 text-[11px] font-bold text-center border-0 focus:outline-none focus:ring-0 p-0 bg-neutral-900 text-white">' +
                '<button type="button" data-action="points-up" class="w-7 h-7 text-neutral-200 hover:bg-neutral-800 hover:text-white transition-colors" title="Sumar puntos"><i class="fa-solid fa-plus text-[9px]"></i></button>' +
                "</div>" +
                '<span class="text-[10px] font-bold text-neutral-400">pts</span>' +
                '<button type="button" data-action="remove-question" class="w-7 h-7 rounded-md text-loyola hover:text-red-800 hover:bg-red-50 flex items-center justify-center teacher-only transition-colors" title="Eliminar pregunta">' +
                '<i class="fa-solid fa-trash-can text-[11px]"></i>' +
                "</button>" +
                "</div>" +
                "</div>" +
                '<div data-question-body class="question-collapsible-body space-y-3 min-w-0">' +
                '<div>' +
                '<label class="block text-[11px] font-bold text-neutral-700 uppercase tracking-wider mb-1">ENUNCIADO DE LA PREGUNTA</label>' +
                '<textarea data-prompt rows="2" placeholder="Escribe el enunciado de la pregunta..." class="w-full text-xs border border-neutral-300 rounded-lg px-3 py-2 focus:outline-none focus:border-neutral-900 resize-y teacher-editable-field"></textarea>' +
                '</div>' +
                questionTypeBody(type, itemId) +
                questionMediaMarkup() +
                "</div>" +
                "</div>"
        );

        section.querySelector("[data-question-list]").appendChild(card);
        if (type === "simple" || type === "fill") {
            addOption(card, card.getAttribute("data-choice-mode"), "", true);
            addOption(card, card.getAttribute("data-choice-mode"), "", false);
        } else if (type === "multiple") {
            addOption(card, "multi", "", true);
            addOption(card, "multi", "", false);
        } else if (type === "truefalse") {
            card.setAttribute("data-answer", "true");
            syncTruthButtons(card);
        } else if (type === "dragdrop" || type === "matching") {
            addPairRow(card, "", "");
            addPairRow(card, "", "");
        }

        if (focus) {
            const prompt = card.querySelector("[data-prompt]");
            if (prompt) {
                prompt.focus();
            }
        }
        updateTotals();
    }

    function questionTypeBody(type, itemId) {
        if (type === "simple" || type === "multiple" || type === "fill") {
            const isFill = type === "fill";
            return (
                '<div class="space-y-2">' +
                '<div class="flex items-center justify-between gap-2 ' +
                (isFill ? "teacher-only" : "") +
                '">' +
                '<p class="text-[10px] font-bold text-neutral-500 uppercase tracking-wider">' +
                (isFill ? "Opciones que completan el espacio" : "Opciones") +
                "</p>" +
                '<p class="text-[10px] text-neutral-400">Marca la respuesta correcta</p>' +
                "</div>" +
                '<div data-options class="space-y-2 ' +
                (isFill ? "teacher-only" : "") +
                '"></div>' +
                '<button type="button" data-action="add-option" class="text-[10px] font-bold text-loyola hover:underline teacher-only">' +
                '<i class="fa-solid fa-plus mr-1"></i> Añadir opción</button>' +
                "</div>" +
                (isFill
                    ? '<div class="student-only">' +
                      '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Tu respuesta</label>' +
                      '<input type="text" data-answer-key="text" class="student-answer-field w-full text-xs border border-neutral-300 rounded-lg px-3 py-2" placeholder="Escribe la palabra que falta">' +
                      "</div>"
                    : "")
            );
        }
        if (type === "truefalse") {
            return (
                '<div class="teacher-only space-y-1.5">' +
                '<p class="text-[10px] font-bold text-neutral-500 uppercase tracking-wider">Respuesta correcta</p>' +
                '<div class="flex flex-wrap gap-2">' +
                '<button type="button" data-action="set-tf" data-value="true" class="tf-btn text-[11px] font-bold px-3 py-1.5 rounded-lg border">Verdadero</button>' +
                '<button type="button" data-action="set-tf" data-value="false" class="tf-btn text-[11px] font-bold px-3 py-1.5 rounded-lg border">Falso</button>' +
                "</div>" +
                "</div>" +
                '<div class="student-only flex flex-wrap gap-3">' +
                '<label class="flex items-center gap-2 text-xs font-bold text-neutral-700"><input type="radio" name="' +
                itemId +
                '-tf" value="true" data-tf-student class="h-3.5 w-3.5 border-neutral-300 text-loyola focus:ring-loyola"> Verdadero</label>' +
                '<label class="flex items-center gap-2 text-xs font-bold text-neutral-700"><input type="radio" name="' +
                itemId +
                '-tf" value="false" data-tf-student class="h-3.5 w-3.5 border-neutral-300 text-loyola focus:ring-loyola"> Falso</label>' +
                "</div>"
            );
        }
        if (type === "short" || type === "multimedia") {
            return (
                '<div class="teacher-only">' +
                '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Respuesta de referencia</label>' +
                '<input type="text" data-reference class="w-full text-xs border border-neutral-300 rounded-lg px-3 py-2" placeholder="Respuesta esperada o criterio de corrección">' +
                "</div>" +
                '<div class="student-only">' +
                '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Tu respuesta</label>' +
                '<textarea rows="3" data-answer-key="text" class="student-answer-field w-full text-xs border border-neutral-300 rounded-lg px-3 py-2" placeholder="Escribe tu respuesta"></textarea>' +
                "</div>"
            );
        }
        return (
            '<div class="teacher-only space-y-2">' +
            '<div class="flex items-center justify-between gap-2">' +
            '<p class="text-[10px] font-bold text-neutral-500 uppercase tracking-wider">Pares para relacionar</p>' +
            '<button type="button" data-action="add-pair" class="text-[10px] font-bold text-loyola hover:underline"><i class="fa-solid fa-plus mr-1"></i> Añadir par</button>' +
            "</div>" +
            '<div data-pairs class="space-y-2"></div>' +
            "</div>" +
            '<div class="student-only">' +
            '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Tu respuesta</label>' +
            '<textarea rows="3" data-answer-key="text" class="student-answer-field w-full text-xs border border-neutral-300 rounded-lg px-3 py-2" placeholder="Describe la relación o escribe los pares"></textarea>' +
            "</div>"
        );
    }

    function questionMediaMarkup() {
        return (
            '<div class="teacher-only grid grid-cols-1 sm:grid-cols-12 gap-2 pt-1">' +
            '<select data-media-kind class="sm:col-span-2 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5 bg-white">' +
            '<option value="">Sin multimedia</option>' +
            '<option value="imagen">Imagen</option>' +
            '<option value="audio">Audio</option>' +
            '<option value="video">Video</option>' +
            '<option value="document">Documento</option>' +
            '<option value="drive">Drive</option>' +
            "</select>" +
            '<input data-media-url type="url" placeholder="URL del recurso (opcional)" class="sm:col-span-6 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<input data-media-title type="text" placeholder="Título del recurso" class="sm:col-span-4 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            "</div>"
        );
    }

    function addOption(card, mode, text, correct) {
        if (mode === "none") {
            mode = "single";
        }
        const list = card.querySelector("[data-options]");
        if (!list) {
            return;
        }
        const row = elementFromHtml(optionRowMarkup(card, mode, text, correct));
        list.appendChild(row);
        if (correct) {
            row.classList.add("is-correct");
        }
    }

    function optionRowMarkup(card, mode, text, correct) {
        const isFill = mode === "fill";
        const inputType = mode === "single" || mode === "fill" ? "radio" : "checkbox";
        const name = card.getAttribute("data-item-id") + "-option";
        const correctControl = isFill
            ? 'data-fill-correct class="h-3.5 w-3.5 rounded border-neutral-300 text-loyola focus:ring-loyola"'
            : 'data-select-correct data-answer-key="choice" class="student-trackable-input h-3.5 w-3.5 border-neutral-300 text-loyola focus:ring-loyola"';
        return (
            '<div class="creator-option-row flex items-center gap-2 bg-neutral-100/80 hover:bg-neutral-100 focus-within:bg-white focus-within:ring-2 focus-within:ring-neutral-300 border-0 rounded-lg px-2.5 py-2 transition-colors" data-option-row data-correct="' +
            (correct ? "true" : "false") +
            '">' +
            '<input type="' +
            (isFill ? "checkbox" : inputType) +
            '" ' +
            (isFill ? "" : 'name="' + name + '"') +
            " " +
            correctControl +
            (correct ? " checked" : "") +
            ">" +
            '<input type="text" data-option-text value="' +
            escapeHtml(text) +
            '" placeholder="Escribe una opción" class="flex-1 min-w-0 text-xs border-0 bg-transparent px-1 py-0.5 focus:outline-none focus:ring-0 teacher-editable-field">' +
            '<span class="creator-option-correct-badge answer-key-indicator text-[9px] font-black uppercase tracking-wider text-white bg-emerald-700 px-1.5 py-0.5 rounded">Correcta</span>' +
            '<button type="button" data-action="remove-option" class="teacher-only w-6 h-6 rounded-md text-neutral-400 hover:text-red-700 hover:bg-red-50 flex items-center justify-center" title="Eliminar opción"><i class="fa-solid fa-xmark text-[10px]"></i></button>' +
            "</div>"
        );
    }

    function syncTruthButtons(card) {
        const answer = card.getAttribute("data-answer");
        card.querySelectorAll(".tf-btn").forEach(function (button) {
            const active = button.getAttribute("data-value") === answer;
            button.classList.toggle("bg-neutral-900", active);
            button.classList.toggle("border-neutral-900", active);
            button.classList.toggle("text-white", active);
            button.classList.toggle("bg-white", !active);
            button.classList.toggle("border-neutral-300", !active);
            button.classList.toggle("text-neutral-800", !active);
        });
    }

    function addPairRow(card, left, right) {
        const list = card.querySelector("[data-pairs]");
        if (!list) {
            return;
        }
        const row = elementFromHtml(
            '<div class="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center" data-pair-row>' +
            '<input data-pair-left type="text" value="' +
            escapeHtml(left) +
            '" placeholder="Columna A" class="sm:col-span-5 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<span class="hidden sm:flex sm:col-span-1 items-center justify-center text-neutral-400"><i class="fa-solid fa-arrow-right text-[10px]"></i></span>' +
            '<input data-pair-right type="text" value="' +
            escapeHtml(right) +
            '" placeholder="Columna B" class="sm:col-span-5 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<button type="button" data-action="remove-pair" class="sm:col-span-1 w-7 h-7 rounded-md text-neutral-400 hover:text-red-700 hover:bg-red-50 flex items-center justify-center"><i class="fa-solid fa-xmark text-xs"></i></button>' +
            "</div>"
        );
        list.appendChild(row);
    }

    function stepPoints(card, delta) {
        const input = card.querySelector("[data-points]");
        if (!input) {
            return;
        }
        const current = parseFloat(input.value) || 0;
        const next = Math.max(0.5, Math.round((current + delta) * 2) / 2);
        input.value = next;
        updateTotals();
    }

    function updateTotals() {
        if (!root) {
            return;
        }
        const cards = root.querySelectorAll("[data-question]");
        let points = 0;
        cards.forEach(function (card) {
            const input = card.querySelector("[data-points]");
            const value = input ? parseFloat(input.value) : 0;
            if (value > 0) {
                points += value;
            }
        });
        totalQuestions.textContent = String(cards.length);
        totalPoints.textContent = formatNumber(points);
        updateAnsweredCount();
    }

    function updateAnsweredCount() {
        if (!root || !studentProgress) {
            return;
        }
        const cards = root.querySelectorAll("[data-question]");
        let answered = 0;
        cards.forEach(function (card) {
            const type = card.getAttribute("data-item-type");
            let complete = false;
            if (type === "simple" || type === "multiple") {
                complete = Boolean(card.querySelector('[data-answer-key="choice"]:checked'));
            } else if (type === "truefalse") {
                complete = Boolean(card.querySelector("[data-tf-student]:checked"));
            } else {
                const field = card.querySelector(".student-answer-field");
                complete = Boolean(field && field.value.trim());
            }
            if (complete) {
                answered += 1;
            }
        });
        studentProgress.textContent = answered + " / " + cards.length;
    }

    function syncStudentMeta() {
        if (!root) {
            return;
        }
        const titleField = document.getElementById("creator-title");
        const gradeField = document.getElementById("creator-grade");
        const sectionField = document.getElementById("creator-section");
        const dateField = document.getElementById("creator-date");
        const durationField = document.getElementById("creator-duration");

        const title = titleField && titleField.value.trim();
        const grade = gradeField ? gradeField.value : "";
        const section = sectionField ? sectionField.value : "";
        const date = dateField ? dateField.value : "";
        const duration = durationField ? durationField.value : "";

        if (studentTitle) {
            studentTitle.textContent = title || "Evaluación sin título";
        }
        if (studentMeta) {
            const pieces = [];
            if (grade) {
                pieces.push(grade);
            }
            if (section) {
                pieces.push("Sección " + section);
            }
            if (date) {
                pieces.push(formatDate(date));
            }
            if (duration) {
                pieces.push(duration + " min");
            }
            studentMeta.textContent = pieces.length
                ? pieces.join(" · ")
                : "Configura año, sección y fecha.";
        }
        if (studentResult && !state.simulationSubmitted) {
            studentResult.classList.add("hidden");
        }
    }

    function toggleSimulation() {
        const entering = !document.body.classList.contains("student-mode");
        document.body.classList.toggle("student-mode", entering);
        if (entering) {
            setAllCollapsed(false);
            root.querySelectorAll("[data-answer-key], [data-tf-student]").forEach(function (input) {
                if (input.type === "radio" || input.type === "checkbox") {
                    input.checked = false;
                }
            });
            root.querySelectorAll(".student-answer-field").forEach(function (field) {
                field.value = "";
            });
            syncStudentMeta();
            updateAnsweredCount();
            if (studentResult) {
                studentResult.classList.add("hidden");
            }
        } else {
            root.querySelectorAll("[data-option-row]").forEach(function (row) {
                const correct = row.getAttribute("data-correct") === "true";
                const selectInput = row.querySelector("[data-select-correct]");
                if (selectInput) {
                    selectInput.checked = correct;
                }
                const fillInput = row.querySelector("[data-fill-correct]");
                if (fillInput) {
                    fillInput.checked = correct;
                }
            });
        }
    }

    function submitSimulation() {
        if (!studentResult) {
            return;
        }
        const cards = root.querySelectorAll("[data-question]");
        let answered = 0;
        cards.forEach(function (card) {
            const type = card.getAttribute("data-item-type");
            if (type === "simple" || type === "multiple") {
                answered += card.querySelector('[data-answer-key="choice"]:checked') ? 1 : 0;
            } else if (type === "truefalse") {
                answered += card.querySelector("[data-tf-student]:checked") ? 1 : 0;
            } else {
                const field = card.querySelector(".student-answer-field");
                answered += field && field.value.trim() ? 1 : 0;
            }
        });
        state.simulationSubmitted = true;
        studentResult.textContent =
            "Simulación entregada: " + answered + " de " + cards.length + " preguntas respondidas.";
        studentResult.classList.remove("hidden");
    }

    function collectQuestion(card) {
        const type = card.getAttribute("data-item-type");
        const promptField = card.querySelector("[data-prompt]");
        const pointsField = card.querySelector("[data-points]");
        const question = {
            type: type,
            prompt: promptField ? promptField.value.trim() : "",
            points: pointsField ? parseFloat(pointsField.value) || 0 : 0,
        };

        if (type === "simple" || type === "multiple") {
            question.options = collectOptions(card);
        } else if (type === "truefalse") {
            question.answer = card.getAttribute("data-answer") === "true";
        } else if (type === "short" || type === "multimedia") {
            const reference = card.querySelector("[data-reference]");
            question.answer = reference ? reference.value.trim() : "";
        } else if (type === "fill") {
            const options = collectOptions(card);
            question.options = options;
            const correct = options.filter(function (option) {
                return option.correct;
            })[0];
            question.answer = correct ? correct.text : "";
        } else {
            question.pairs = collectPairs(card);
            question.answer = "";
        }

        const media = collectQuestionMedia(card);
        if (media) {
            question.media = media;
        }
        return question;
    }

    function collectOptions(card) {
        return Array.prototype.map
            .call(card.querySelectorAll("[data-option-row]"), function (row) {
                const text = row.querySelector("[data-option-text]");
                return {
                    text: text ? text.value.trim() : "",
                    correct: row.getAttribute("data-correct") === "true",
                };
            })
            .filter(function (option) {
                return option.text;
            });
    }

    function collectPairs(card) {
        return Array.prototype.map
            .call(card.querySelectorAll("[data-pair-row]"), function (row) {
                const left = row.querySelector("[data-pair-left]");
                const right = row.querySelector("[data-pair-right]");
                return {
                    left: left ? left.value.trim() : "",
                    right: right ? right.value.trim() : "",
                };
            })
            .filter(function (pair) {
                return pair.left || pair.right;
            });
    }

    function collectQuestionMedia(card) {
        const kind = card.querySelector("[data-media-kind]");
        const url = card.querySelector("[data-media-url]");
        const title = card.querySelector("[data-media-title]");
        if (!url || !url.value.trim()) {
            return null;
        }
        return {
            kind: kind ? kind.value : "document",
            url: url.value.trim(),
            title: title ? title.value.trim() : "",
        };
    }

    function collectSectionMedia(section) {
        return Array.prototype.map
            .call(section.querySelectorAll("[data-section-media-row]"), function (row) {
                const kind = row.querySelector("[data-media-kind]");
                const url = row.querySelector("[data-media-url]");
                const title = row.querySelector("[data-media-title]");
                return {
                    kind: kind ? kind.value : "document",
                    url: url ? url.value.trim() : "",
                    title: title ? title.value.trim() : "",
                };
            })
            .filter(function (item) {
                return item.url;
            });
    }

    function collectPayload() {
        const sections = Array.prototype.map
            .call(root.querySelectorAll("[data-section]"), function (section) {
                const titleField = section.querySelector("[data-section-title]");
                const questions = Array.prototype.map
                    .call(section.querySelectorAll("[data-question]"), collectQuestion)
                    .filter(Boolean);
                return {
                    title: titleField ? titleField.value.trim() : "",
                    media: collectSectionMedia(section),
                    questions: questions,
                };
            })
            .filter(function (section) {
                return section.questions.length > 0 || section.media.length > 0;
            });

        const titleField = document.getElementById("creator-title");
        const subjectField = document.getElementById("creator-subject");
        const gradeField = document.getElementById("creator-grade");
        const sectionField = document.getElementById("creator-section");
        const dateField = document.getElementById("creator-date");
        const durationField = document.getElementById("creator-duration");
        const lateField = document.getElementById("creator-allow-late");

        const payload = {
            title: titleField ? titleField.value.trim() : "",
            subject: subjectField ? subjectField.value : "",
            grade: gradeField ? gradeField.value : "",
            section: sectionField ? sectionField.value : "",
            date: dateField ? dateField.value : "",
            duration: durationField ? parseInt(durationField.value, 10) : 45,
            allow_late: Boolean(lateField && lateField.checked),
            sections: sections,
        };
        if (state.editingExamId) {
            payload.exam_id = state.editingExamId;
        }
        return payload;
    }

    function validatePayload(payload) {
        const errors = [];
        if (!payload.subject) {
            errors.push("Selecciona una materia.");
        }
        if (!payload.title) {
            errors.push("El t�tulo del examen es obligatorio.");
        }
        if (!payload.grade) {
            errors.push("Selecciona el año.");
        }
        if (!payload.section) {
            errors.push("Selecciona la sección.");
        }
        const today = (root && root.dataset.today) || "";
        if (!payload.date) {
            errors.push("Selecciona la fecha.");
        } else if (today && payload.date < today && payload.date !== state.editingOriginalDate) {
            errors.push("La fecha de la evaluación no puede ser anterior a hoy.");
        }
        if (!payload.duration || payload.duration <= 0) {
            errors.push("La duración debe ser mayor que cero.");
        }

        let questionCount = 0;
        payload.sections.forEach(function (section, sectionIndex) {
            section.questions.forEach(function (question, questionIndex) {
                questionCount += 1;
                const label =
                    "Sección " +
                    (sectionIndex + 1) +
                    ", pregunta " +
                    (questionIndex + 1);
                if (!question.prompt) {
                    errors.push(label + ": escribe el enunciado.");
                }
                if (!question.points || question.points <= 0) {
                    errors.push(label + ": los puntos deben ser mayores que cero.");
                }
                if (question.type === "simple" || question.type === "multiple") {
                    if (!question.options || question.options.length < 2) {
                        errors.push(label + ": agrega al menos dos opciones.");
                    } else if (
                        !question.options.some(function (option) {
                            return option.correct;
                        })
                    ) {
                        errors.push(label + ": marca una opción correcta.");
                    }
                }
            });
        });

        if (questionCount === 0) {
            errors.push("Agrega al menos una pregunta.");
        }
        return errors;
    }

    function showFeedback(message, kind) {
        if (!feedback) {
            return;
        }
        feedback.textContent = message;
        feedback.classList.remove(
            "hidden",
            "bg-red-50",
            "border-red-200",
            "text-red-700",
            "bg-emerald-50",
            "border-emerald-200",
            "text-emerald-800",
            "bg-neutral-50",
            "border-neutral-200",
            "text-neutral-700"
        );
        if (kind === "error") {
            feedback.classList.add("bg-red-50", "border-red-200", "text-red-700");
        } else if (kind === "success") {
            feedback.classList.add("bg-emerald-50", "border-emerald-200", "text-emerald-800");
        } else {
            feedback.classList.add("bg-neutral-50", "border-neutral-200", "text-neutral-700");
        }
    }

    function setSaveBusy(busy, trigger) {
        root.querySelectorAll('[data-action="save-draft"], [data-action="save-publish"]').forEach(function (button) {
            button.disabled = busy;
            button.classList.toggle("opacity-60", busy);
            button.classList.toggle("cursor-not-allowed", busy);
        });
        if (trigger) {
            trigger.dataset.originalHtml = trigger.innerHTML;
            if (busy) {
                trigger.innerHTML =
                    '<i class="fa-solid fa-spinner fa-spin"></i> Guardando...';
            }
        }
    }

    function restoreSaveButtons() {
        root.querySelectorAll('[data-action="save-draft"], [data-action="save-publish"]').forEach(function (button) {
            button.disabled = false;
            button.classList.remove("opacity-60", "cursor-not-allowed");
            if (button.dataset.originalHtml) {
                button.innerHTML = button.dataset.originalHtml;
                delete button.dataset.originalHtml;
            }
        });
    }

    async function saveExam(publish, trigger) {
        const payload = collectPayload();
        const errors = validatePayload(payload);
        if (errors.length) {
            showFeedback(errors.join(" "), "error");
            return;
        }

        const csrfToken = getCookie("csrftoken");
        if (!csrfToken) {
            showFeedback("No se encontró el token CSRF. Recarga la página.", "error");
            return;
        }

        setSaveBusy(true, trigger);
        showFeedback(
            publish ? "Guardando y publicando la evaluación..." : "Guardando borrador...",
            "info"
        );

        try {
            const response = await fetch(root.dataset.saveUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify(payload),
            });
            let result = null;
            try {
                result = await response.json();
            } catch (parseError) {
                result = null;
            }
            if (!response.ok || !result || !result.ok) {
                const message =
                    result && result.error
                        ? result.error
                        : "No fue posible guardar la evaluación.";
                throw new Error(message);
            }

            if (publish) {
                const deployUrl = root.dataset.deployUrl.replace(
                    "/0/",
                    "/" + result.exam_id + "/"
                );
                await fetch(deployUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    headers: {
                        "X-CSRFToken": csrfToken,
                    },
                });
            }

            const target =
                result.detail_url ||
                root.dataset.detailUrl.replace("/0/", "/" + result.exam_id + "/");
            window.location.assign(target);
        } catch (error) {
            restoreSaveButtons();
            showFeedback(error.message || "No fue posible guardar la evaluación.", "error");
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initialize);
    } else {
        initialize();
    }
})();
