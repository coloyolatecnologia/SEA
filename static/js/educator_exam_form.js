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

    var sectionsByGrade = {};
    try {
        sectionsByGrade = JSON.parse(catalogNode.textContent || "{}");
    } catch (error) {
        return;
    }

    var initialSelection = sectionSelect.value;

    function refresh(preserveLegacy) {
        var allowed = sectionsByGrade[gradeSelect.value];
        if (!allowed) {
            return;
        }
        var visible = allowed.slice();
        if (preserveLegacy && initialSelection && visible.indexOf(initialSelection) < 0) {
            visible.push(initialSelection);
        }
        Array.prototype.forEach.call(sectionSelect.options, function (option) {
            if (!option.value) {
                return;
            }
            var show = visible.indexOf(option.value) >= 0;
            option.hidden = !show;
            option.disabled = !show;
        });
        if (sectionSelect.value && visible.indexOf(sectionSelect.value) < 0) {
            sectionSelect.value = "";
        }
    }

    gradeSelect.addEventListener("change", function () {
        refresh(false);
    });
    refresh(true);
})();
