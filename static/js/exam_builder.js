(() => {
    const formset = document.querySelector("[data-question-formset]");
    const totalFormsInput = document.querySelector("#id_questions-TOTAL_FORMS");
    const template = document.querySelector("#empty-question-template");
    if (!formset || !totalFormsInput || !template) {
        return;
    }

    const addButtons = document.querySelectorAll("[data-add-question]");
    const hints = {
        multiple_choice: "Enter two or more options and provide the correct option letter.",
        true_false: "Enter True or False as the answer key.",
        short_answer: "The reference answer is optional and appears during grading.",
        essay: "Essays are graded manually; no answer key is needed.",
    };
    const placeholders = {
        multiple_choice: "A, B, C...",
        true_false: "True or False",
        short_answer: "Reference answer (optional)",
        essay: "",
    };

    const syncNumbers = () => {
        let visibleIndex = 0;
        formset.querySelectorAll("[data-question-form]").forEach((form) => {
            if (form.hidden) {
                return;
            }
            visibleIndex += 1;
            const number = form.querySelector("[data-question-number]");
            if (number) {
                number.textContent = String(visibleIndex);
            }
        });
    };

    const syncForm = (form) => {
        const typeSelect = form.querySelector("[data-question-type]");
        if (!typeSelect) {
            return;
        }

        const type = typeSelect.value;
        form.querySelectorAll("[data-question-group]").forEach((group) => {
            const supportedTypes = (group.dataset.questionGroup || "").split(/\s+/);
            const visible = supportedTypes.includes(type);
            group.hidden = !visible;
            group.querySelectorAll("input, textarea, select").forEach((field) => {
                field.disabled = !visible;
            });
        });

        const hint = form.querySelector("[data-question-hint]");
        if (hint) {
            hint.textContent = hints[type] || "";
        }

        const answerInput = form.querySelector("[data-question-answer]");
        if (answerInput) {
            answerInput.placeholder = placeholders[type] || "";
        }
    };

    const bindForm = (form) => {
        const typeSelect = form.querySelector("[data-question-type]");
        if (typeSelect) {
            typeSelect.addEventListener("change", () => syncForm(form));
        }

        const deleteInput = form.querySelector('input[name$="-DELETE"]');
        if (deleteInput && deleteInput.checked) {
            form.hidden = true;
        }

        const removeButton = form.querySelector("[data-remove-question]");
        if (removeButton) {
            removeButton.addEventListener("click", () => {
                if (!deleteInput) {
                    return;
                }
                const numberEl = form.querySelector("[data-question-number]");
                const numberText = numberEl ? ` ${numberEl.textContent.trim()}` : "";
                const confirmFn = typeof window.loyolaConfirm === "function"
                    ? window.loyolaConfirm
                    : (opts) => Promise.resolve(window.confirm(opts.message));
                confirmFn({
                    title: "Eliminar pregunta",
                    message: `Se eliminará la pregunta${numberText} de esta evaluación al guardar los cambios.`,
                    confirmLabel: "Eliminar",
                    cancelLabel: "Cancelar",
                    danger: true,
                }).then((confirmed) => {
                    if (!confirmed) {
                        return;
                    }
                    deleteInput.checked = true;
                    form.hidden = true;
                    syncNumbers();
                });
            });
        }

        syncForm(form);
    };

    formset.querySelectorAll("[data-question-form]").forEach(bindForm);
    syncNumbers();

    addButtons.forEach((button) => {
        button.addEventListener("click", () => {
            const index = Number.parseInt(totalFormsInput.value, 10);
            if (Number.isNaN(index)) {
                return;
            }

            const markup = template.innerHTML.replaceAll("__prefix__", String(index));
            const container = document.createElement("div");
            container.innerHTML = markup;
            const form = container.querySelector("[data-question-form]");
            if (!form) {
                return;
            }

            formset.appendChild(form);
            totalFormsInput.value = String(index + 1);
            bindForm(form);
            syncNumbers();
            const firstInput = form.querySelector("select, input, textarea");
            if (firstInput) {
                firstInput.focus();
            }
        });
    });
})();
