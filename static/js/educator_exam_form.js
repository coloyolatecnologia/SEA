(function () {
    "use strict";

    const formset = document.querySelector("[data-question-formset]");
    const template = document.getElementById("empty-question-template");
    const totalForms = document.getElementById("id_questions-TOTAL_FORMS");
    if (!formset || !template || !totalForms) {
        return;
    }

    const hints = {
        multiple_choice: "Selección múltiple: agrega una opción por línea e indica la letra correcta.",
        true_false: "Verdadero o falso: escribe Verdadero o Falso como respuesta correcta.",
        short_answer: "Respuesta corta: la respuesta se comparará con el texto ingresado.",
        essay: "Ensayo: se califica manualmente desde la revisión de entregas."
    };

    function forms() {
        return Array.from(formset.querySelectorAll("[data-question-form]"));
    }

    function updateNumbers() {
        forms().forEach((form, index) => {
            form.querySelectorAll("[data-question-number], [data-question-number-text]").forEach((node) => {
                node.textContent = String(index + 1);
            });
        });
    }

    function toggleQuestion(form) {
        const select = form.querySelector("[data-question-type]");
        if (!select) {
            return;
        }
        const type = select.value;
        form.querySelectorAll("[data-question-group]").forEach((group) => {
            const types = (group.dataset.questionGroup || "").split(" ");
            group.classList.toggle("hidden", !types.includes(type));
        });
        const hint = form.querySelector("[data-question-hint]");
        if (hint) {
            hint.textContent = hints[type] || "";
        }
    }

    function reindex() {
        const items = forms();
        items.forEach((form, index) => {
            form.querySelectorAll("[name], [id], [for]").forEach((element) => {
                ["name", "id", "for"].forEach((attribute) => {
                    if (!element.hasAttribute(attribute)) {
                        return;
                    }
                    const value = element.getAttribute(attribute)
                        .replace(/questions-\d+-/g, `questions-${index}-`)
                        .replace(/questions-__prefix__-/g, `questions-${index}-`);
                    element.setAttribute(attribute, value);
                });
            });
            toggleQuestion(form);
        });
        totalForms.value = String(items.length);
        updateNumbers();
    }

    function addQuestion() {
        const index = forms().length;
        const wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, String(index)).trim();
        const form = wrapper.firstElementChild;
        formset.appendChild(form);
        totalForms.value = String(index + 1);
        toggleQuestion(form);
        updateNumbers();
        form.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    document.querySelectorAll("[data-add-question]").forEach((button) => {
        button.addEventListener("click", addQuestion);
    });

    formset.addEventListener("change", (event) => {
        if (event.target.matches("[data-question-type]")) {
            toggleQuestion(event.target.closest("[data-question-form]"));
        }
    });

    formset.addEventListener("click", (event) => {
        const remove = event.target.closest("[data-remove-question]");
        if (!remove) {
            return;
        }
        const formCard = remove.closest("[data-question-form]");
        if (!formCard) {
            return;
        }
        const numberEl = formCard.querySelector("[data-question-number]");
        const numberText = numberEl ? ` ${numberEl.textContent.trim()}` : "";
        const confirmFn = typeof window.loyolaConfirm === "function"
            ? window.loyolaConfirm
            : (opts) => Promise.resolve(window.confirm(opts.message));
        confirmFn({
            title: "Eliminar pregunta",
            message: `Se eliminará la pregunta${numberText} del formulario de evaluación.`,
            confirmLabel: "Eliminar",
            cancelLabel: "Cancelar",
            danger: true,
        }).then((confirmed) => {
            if (!confirmed) {
                return;
            }
            formCard.remove();
            reindex();
        });
    });

    forms().forEach(toggleQuestion);
    updateNumbers();
})();

(function () {
    "use strict";

    var catalogNode = document.getElementById("exam-sections-by-grade");
    var gradeSelect = document.getElementById("id_grade");
    var sectionSelect = document.getElementById("id_section");
    if (!catalogNode || !gradeSelect || !sectionSelect) {
        return;
    }

    var STANDARD_SECTIONS = ["A", "B", "C"];
    var ALL_SENTINEL = "TODAS";
    var sectionsByGrade = {};
    try {
        sectionsByGrade = JSON.parse(catalogNode.textContent || "{}") || {};
    } catch (error) {
        return;
    }

    var initialSelection = sectionSelect.value;

    function sectionsForGrade(grade) {
        var merged = STANDARD_SECTIONS.slice();
        var configured = Array.isArray(sectionsByGrade[grade]) ? sectionsByGrade[grade] : [];
        configured.forEach(function (sec) {
            if (sec && merged.indexOf(sec) < 0) merged.push(sec);
        });
        return merged;
    }

    function expandTodasIfSelected() {
        var val = String(sectionSelect.value || "").trim();
        if (val.toUpperCase() !== ALL_SENTINEL) {
            return;
        }
        var pool = sectionsForGrade(gradeSelect.value);
        var canonical = pool.join(",");
        var display = pool.join(", ");
        var existing = sectionSelect.querySelector('option[data-expanded-sections="1"]');
        if (!existing) {
            existing = document.createElement("option");
            existing.setAttribute("data-expanded-sections", "1");
            var todasOpt = sectionSelect.querySelector('option[value="' + ALL_SENTINEL + '"]');
            if (todasOpt) {
                sectionSelect.insertBefore(existing, todasOpt);
            } else {
                sectionSelect.appendChild(existing);
            }
        }
        existing.value = canonical;
        existing.textContent = display;
        existing.hidden = false;
        existing.disabled = false;
        sectionSelect.value = canonical;
    }

    function refresh(preserveLegacy) {
        var visible = sectionsForGrade(gradeSelect.value);
        if (preserveLegacy && initialSelection && visible.indexOf(initialSelection) < 0) {
            visible.push(initialSelection);
        }
        Array.prototype.forEach.call(sectionSelect.options, function (option) {
            if (!option.value || option.value === ALL_SENTINEL || option.getAttribute("data-expanded-sections") === "1") {
                option.hidden = false;
                option.disabled = false;
                return;
            }
            var show = visible.indexOf(option.value) >= 0;
            option.hidden = !show;
            option.disabled = !show;
        });
        var cur = String(sectionSelect.value || "").trim();
        if (cur && cur !== ALL_SENTINEL && cur.indexOf(",") < 0 && visible.indexOf(cur) < 0) {
            sectionSelect.value = "";
        }
        expandTodasIfSelected();
    }

    gradeSelect.addEventListener("change", function () {
        refresh(false);
    });
    sectionSelect.addEventListener("change", expandTodasIfSelected);
    refresh(true);
})();

(function () {
    "use strict";

    var titleInput = document.getElementById("id_title");
    if (!titleInput) {
        return;
    }
    var ALLOWED_RE = /^[\p{L}\p{Nd} _.]+$/u;
    var DISALLOWED_RE = /[^\p{L}\p{Nd} _.]/gu;
    var MSG = "El título del examen solo permite letras (incluyendo tildes y ñ), números, espacios, guion bajo (_) y punto (.).";

    var errorEl = document.getElementById("id-title-client-error");
    if (!errorEl && titleInput.parentNode) {
        errorEl = document.createElement("p");
        errorEl.id = "id-title-client-error";
        errorEl.className = "hidden text-[11px] font-semibold text-red-700 mt-1";
        errorEl.setAttribute("role", "alert");
        titleInput.parentNode.appendChild(errorEl);
    }

    function showError(msg) {
        if (!errorEl) return;
        errorEl.textContent = msg || "";
        errorEl.classList.toggle("hidden", !msg);
    }

    titleInput.addEventListener("keydown", function (event) {
        if (event.ctrlKey || event.metaKey || event.altKey) {
            return;
        }
        if (event.key && event.key.length === 1 && !ALLOWED_RE.test(event.key)) {
            event.preventDefault();
            showError(MSG);
        }
    });

    function sanitize() {
        var raw = String(titleInput.value || "");
        var cleaned = raw.replace(DISALLOWED_RE, "");
        if (cleaned !== raw) {
            titleInput.value = cleaned;
            showError(MSG);
        } else {
            showError("");
        }
    }

    titleInput.addEventListener("input", sanitize);
    titleInput.addEventListener("blur", sanitize);
})();
