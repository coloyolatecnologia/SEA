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
            : () => Promise.resolve(false);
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
    var sectionsByGrade = {};
    try {
        sectionsByGrade = JSON.parse(catalogNode.textContent || "{}") || {};
    } catch (error) {
        return;
    }

    var initialSelection = sectionSelect.value;

    function isTodasToken(val) {
        var lc = String(val || "").trim().toLowerCase();
        return lc === "todas" || lc === "all" || lc === "todas las secciones";
    }

    function sectionsForGrade(grade) {
        var merged = STANDARD_SECTIONS.slice();
        var configured = Array.isArray(sectionsByGrade[grade]) ? sectionsByGrade[grade] : [];
        configured.forEach(function (sec) {
            var clean = String(sec || "").trim();
            if (clean && !isTodasToken(clean) && merged.indexOf(clean) < 0) merged.push(clean);
        });
        return merged;
    }

    function refresh(preserveLegacy) {
        var visible = sectionsForGrade(gradeSelect.value);
        if (preserveLegacy && initialSelection && !isTodasToken(initialSelection) && visible.indexOf(initialSelection) < 0) {
            visible.push(initialSelection);
        }
        Array.prototype.forEach.call(sectionSelect.options, function (option) {
            if (!option.value) {
                option.hidden = false;
                option.disabled = false;
                return;
            }
            if (isTodasToken(option.value) || isTodasToken(option.textContent)) {
                option.hidden = true;
                option.disabled = true;
                return;
            }
            var show = visible.indexOf(option.value) >= 0;
            option.hidden = !show;
            option.disabled = !show;
        });
        var cur = String(sectionSelect.value || "").trim();
        if (cur && (isTodasToken(cur) || (cur.indexOf(",") < 0 && visible.indexOf(cur) < 0))) {
            sectionSelect.value = "";
        }
    }

    gradeSelect.addEventListener("change", function () {
        refresh(false);
    });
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

(function () {
    "use strict";

    var formEl = document.querySelector("form[novalidate]");
    var titleInput = document.getElementById("id_title");
    if (!formEl || !titleInput) {
        return;
    }

    var reloadConfirmOpen = false;
    var allowReload = false;

    function isReloadShortcut(event) {
        var key = String(event.key || "").toLowerCase();
        var code = String(event.code || "");
        var keyCode = Number(event.keyCode || event.which || 0);
        return (
            key === "f5" ||
            code === "F5" ||
            keyCode === 116 ||
            key === "browserrefresh" ||
            key === "refresh" ||
            code === "BrowserRefresh" ||
            ((event.ctrlKey || event.metaKey) && !event.altKey && (key === "r" || code === "KeyR" || keyCode === 82))
        );
    }

    function requestClassicReloadConfirmation() {
        if (reloadConfirmOpen || allowReload) {
            return;
        }
        var currentTitle = String(titleInput.value || "").trim();
        var isUntitled = !currentTitle || currentTitle.toLowerCase() === "sin nombre";
        var msg = isUntitled
            ? "Si recargas ahora, perderás los cambios no guardados de esta evaluación sin título (recuerda que los borradores sin título se guardan como «sin nombre» en el creador)."
            : "Si recargas ahora, perderás los cambios no guardados en «" + currentTitle + "».";
        if (typeof window.loyolaConfirm !== "function") {
            return;
        }
        reloadConfirmOpen = true;
        window.loyolaConfirm({
            title: "¿Seguro que deseas recargar la página?",
            message: msg,
            confirmLabel: "Recargar",
            cancelLabel: "Continuar editando",
            danger: true,
            icon: "fa-solid fa-rotate-right",
        }).then(function (confirmed) {
            reloadConfirmOpen = false;
            if (confirmed) {
                allowReload = true;
                window.location.reload();
            }
        });
    }

    window.addEventListener("keydown", function (event) {
        if (allowReload || !isReloadShortcut(event)) {
            return;
        }
        event.preventDefault();
        event.returnValue = false;
        if (typeof event.stopImmediatePropagation === "function") {
            event.stopImmediatePropagation();
        } else {
            event.stopPropagation();
        }
        requestClassicReloadConfirmation();
    }, true);
})();
