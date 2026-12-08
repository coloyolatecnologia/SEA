(() => {
    const app = document.querySelector("[data-exam-app]");
    if (!app) {
        return;
    }

    const LETTERS_ONLY_RE = /[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s]/g;
    const hasDisallowedChars = (value) => /[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s]/.test(String(value || ""));
    const sanitizeLettersOnly = (value) => String(value || "").replace(/[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s]/g, "").replace(/\s{2,}/g, " ");

    const bindLettersOnlyInput = (field) => {
        if (!field || field.dataset.lettersOnlyBound === "1") return;
        field.dataset.lettersOnlyBound = "1";

        const apply = () => {
            const old = field.value;
            const next = sanitizeLettersOnly(old);
            if (old !== next) {
                const start = typeof field.selectionStart === "number" ? field.selectionStart : next.length;
                let kept = 0;
                for (let i = 0; i < Math.min(start, old.length); i += 1) {
                    if (!hasDisallowedChars(old[i])) kept += 1;
                }
                field.value = next;
                const pos = Math.max(0, Math.min(next.length, kept));
                try { field.setSelectionRange(pos, pos); } catch (_) { /* noop */ }
            }
        };

        field.addEventListener("beforeinput", (event) => {
            if (event.inputType === "insertText" && typeof event.data === "string") {
                if (hasDisallowedChars(event.data)) event.preventDefault();
            }
        });

        field.addEventListener("paste", (event) => {
            event.preventDefault();
            const text = (event.clipboardData || window.clipboardData)?.getData("text") || "";
            const clean = sanitizeLettersOnly(text);
            const start = field.selectionStart ?? field.value.length;
            const end = field.selectionEnd ?? field.value.length;
            const before = field.value.slice(0, start);
            const after = field.value.slice(end);
            field.value = sanitizeLettersOnly(before + clean + after);
            const pos = Math.min(field.value.length, sanitizeLettersOnly(before + clean).length);
            try { field.setSelectionRange(pos, pos); } catch (_) { /* noop */ }
            field.dispatchEvent(new Event("input", { bubbles: true }));
        });

        field.addEventListener("input", apply);
        field.addEventListener("blur", () => {
            const trimmed = sanitizeLettersOnly(field.value).trim();
            if (field.value !== trimmed) field.value = trimmed;
        });
        apply();
    };

    const initLettersOnlyInputs = () => {
        app.querySelectorAll(".answer-input:not(.dragdrop-answer):not(.matching-answer):not(.fill-answer)").forEach(bindLettersOnlyInput);
    };

    const initRadioDeselect = () => {
        app.querySelectorAll(".choice-list input[type='radio']").forEach((input) => {
            if (input.dataset.deselectBound === "1") return;
            input.dataset.deselectBound = "1";
            let wasChecked = false;
            const remember = () => { wasChecked = input.checked; };
            input.addEventListener("pointerdown", remember);
            input.addEventListener("keydown", remember);
            input.closest("label")?.addEventListener("pointerdown", remember);
            const toggle = (event) => {
                if (wasChecked) {
                    event.preventDefault();
                    input.checked = false;
                    wasChecked = false;
                    input.dispatchEvent(new Event("change", { bubbles: true }));
                } else {
                    wasChecked = input.checked;
                }
            };
            input.addEventListener("click", toggle);
        });
    };

    const storageKey = app.dataset.localStorageKey || "";
    const serverSavedAt = Date.parse(app.dataset.serverSavedAt || "") || 0;

    const readLocalDraft = () => {
        if (!storageKey) return null;
        try {
            const raw = window.localStorage.getItem(storageKey);
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            if (!parsed || typeof parsed !== "object" || !parsed.answers) return null;
            return parsed;
        } catch (_) {
            return null;
        }
    };

    const restoreLocalDraft = () => {
        const draft = readLocalDraft();
        if (!draft || !draft.answers) return false;
        const localSavedAt = Number(draft.savedAt) || 0;
        if (serverSavedAt && localSavedAt <= serverSavedAt) return false;

        Object.entries(draft.answers).forEach(([questionId, value]) => {
            const question = app.querySelector(`[data-question-id="${questionId}"]`);
            if (!question) return;
            const type = question.dataset.questionType;
            const uiType = question.dataset.uiType || "";
            if (type === "multiple_choice" && uiType === "multiple") {
                const values = Array.isArray(value) ? value : [];
                question.querySelectorAll('input[type="checkbox"]').forEach((input) => {
                    input.checked = values.includes(input.value);
                });
            } else if (type === "multiple_choice" || type === "true_false") {
                question.querySelectorAll('input[type="radio"]').forEach((input) => {
                    input.checked = String(input.value) === String(value || "");
                });
            } else if (type === "essay" && uiType === "dragdrop") {
                const input = question.querySelector(".dragdrop-answer");
                if (input) input.value = value || "";
            } else if (type === "essay" && uiType === "matching") {
                const input = question.querySelector(".matching-answer");
                if (input) input.value = value || "";
            } else if (type === "short_answer" && uiType === "fill") {
                const input = question.querySelector(".fill-answer");
                if (input) input.value = value || "";
            } else {
                const input = question.querySelector(".answer-input");
                if (input) input.value = value || "";
            }
        });
        return true;
    };

    const form = app.querySelector("#exam-form");
    const timerElements = app.querySelectorAll("[data-timer]");
    const saveStatus = app.querySelector("[data-save-status]");
    const answeredCountElement = app.querySelector("[data-answered-count]");
    const progressBar = app.querySelector("[data-progress-bar]");
    const progressTrack = app.querySelector(".progress-track");
    const submitButtons = app.querySelectorAll("[data-submit-exam]");
    const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
    const heartbeatUrl = app.dataset.heartbeatUrl;
    const submitUrl = app.dataset.submitUrl;
    const completeUrl = app.dataset.completeUrl;
    const questionCount = Number.parseInt(app.dataset.questionCount || "0", 10);

    let remainingSeconds = Number.parseInt(app.dataset.remainingSeconds || "0", 10);
    let localDeadline = Date.now() + remainingSeconds * 1000;
    let saveTimer = null;
    let saving = false;
    let saveQueued = false;
    let dirty = false;
    let submitted = false;
    let submitting = false;
    let timeExpired = false;

    const formatTime = (seconds) => {
        const total = Math.max(0, Math.ceil(seconds));
        const hours = Math.floor(total / 3600);
        const minutes = Math.floor((total % 3600) / 60);
        const secs = total % 60;
        const paddedMinutes = String(minutes).padStart(2, "0");
        const paddedSeconds = String(secs).padStart(2, "0");
        if (hours > 0) {
            return `${hours}:${paddedMinutes}:${paddedSeconds}`;
        }
        return `${paddedMinutes}:${paddedSeconds}`;
    };

    const setStatus = (text, state) => {
        if (!saveStatus) {
            return;
        }
        saveStatus.textContent = text;
        if (state) {
            saveStatus.dataset.state = state;
        } else {
            delete saveStatus.dataset.state;
        }
    };

    const collectAnswers = () => {
        const answers = {};
        app.querySelectorAll("[data-question-id]").forEach((question) => {
            const questionId = question.dataset.questionId;
            const type = question.dataset.questionType;
            const uiType = question.dataset.uiType || "";
            if (type === "multiple_choice") {
                if (uiType === "multiple") {
                    const checked = question.querySelectorAll('input[type="checkbox"]:checked');
                    answers[questionId] = Array.from(checked).map((input) => input.value);
                } else {
                    const checked = question.querySelector('input[type="radio"]:checked');
                    answers[questionId] = checked ? checked.value : "";
                }
            } else if (type === "true_false") {
                const checked = question.querySelector('input[type="radio"]:checked');
                answers[questionId] = checked ? checked.value : "";
            } else if (type === "essay" && uiType === "dragdrop") {
                const answerInput = question.querySelector(".dragdrop-answer");
                answers[questionId] = answerInput ? answerInput.value : "";
            } else if (type === "essay" && uiType === "matching") {
                const answerInput = question.querySelector(".matching-answer");
                answers[questionId] = answerInput ? answerInput.value : "";
            } else if (type === "short_answer" && uiType === "fill") {
                const answerInput = question.querySelector(".fill-answer");
                answers[questionId] = answerInput ? answerInput.value : "";
            } else {
                const input = question.querySelector(".answer-input");
                answers[questionId] = input ? input.value : "";
            }
        });
        return answers;
    };

    const hasAnswerValue = (value) => {
        if (!value) return false;
        const str = String(value).trim();
        if (str.length === 0) return false;
        try {
            const parsed = JSON.parse(str);
            if (typeof parsed === "object" && parsed !== null) {
                return Object.keys(parsed).length > 0;
            }
        } catch (_) {
            // Not JSON, treat as regular string.
        }
        return true;
    };

    const countAnswered = (answers) => (
        Object.values(answers).filter(hasAnswerValue).length
    );

    const writeLocalDraft = () => {
        if (!storageKey) return;
        try {
            window.localStorage.setItem(storageKey, JSON.stringify({
                answers: collectAnswers(),
                savedAt: Date.now(),
            }));
        } catch (_) {
            // Storage may be unavailable/private; server autosave still works.
        }
    };

    const clearLocalDraft = () => {
        if (!storageKey) return;
        try {
            window.localStorage.removeItem(storageKey);
        } catch (_) {
            // ignore
        }
    };

    const updateProgress = () => {
        const answers = collectAnswers();
        const answered = countAnswered(answers);
        if (answeredCountElement) {
            answeredCountElement.textContent = String(answered);
        }
        if (progressBar) {
            const percent = questionCount > 0 ? (answered / questionCount) * 100 : 0;
            progressBar.style.width = `${percent}%`;
        }
        if (progressTrack) {
            progressTrack.setAttribute("aria-valuenow", String(answered));
        }
        return answered;
    };

    const setFormDisabled = (disabled) => {
        app.querySelectorAll("[data-question-id] input, [data-question-id] textarea").forEach((field) => {
            field.disabled = disabled;
        });
        submitButtons.forEach((button) => {
            button.disabled = disabled;
        });
    };

    const postJson = async (url, answers) => {
        const response = await fetch(url, {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-CSRFToken": csrfToken,
            },
            body: JSON.stringify({ answers }),
        });

        let data = {};
        try {
            data = await response.json();
        } catch (error) {
            data = {};
        }
        return { response, data };
    };

    const redirectToComplete = (data) => {
        submitted = true;
        clearLocalDraft();
        window.location.assign(data.redirect || completeUrl);
    };

    const save = async (quiet = false) => {
        if (submitted || submitting) {
            return;
        }
        if (saving) {
            saveQueued = true;
            return;
        }

        saving = true;
        const hadChanges = dirty;
        dirty = false;
        if (!quiet || hadChanges) {
            setStatus("Guardando...", "saving");
        }

        try {
            const { response, data } = await postJson(heartbeatUrl, collectAnswers());
            if (data.closed || (data.status && data.status !== "in_progress")) {
                setStatus("Intento cerrado. Abriendo tu entrega...", "saving");
                redirectToComplete(data);
                return;
            }
            if (!response.ok) {
                throw new Error(data.error || "No se pudo guardar.");
            }

            if (typeof data.remaining_seconds === "number") {
                localDeadline = Date.now() + data.remaining_seconds * 1000;
                updateTimer();
            }
            clearLocalDraft();
            if (!quiet || hadChanges) {
                setStatus("Todos los cambios guardados", "saved");
            }
        } catch (error) {
            dirty = true;
            setStatus("No se pudo guardar. Reintentando...", "error");
        } finally {
            saving = false;
            if (saveQueued) {
                saveQueued = false;
                if (dirty) {
                    scheduleSave(0);
                }
            }
        }
    };

    function scheduleSave(delay = 1200) {
        if (submitted || submitting) {
            return;
        }
        window.clearTimeout(saveTimer);
        saveTimer = window.setTimeout(() => save(false), delay);
    }

    const handleChange = () => {
        if (submitted || submitting) {
            return;
        }
        dirty = true;
        writeLocalDraft();
        setStatus("Cambios sin guardar", "saving");
        updateProgress();
        scheduleSave();
    };

    const updateTimer = () => {
        const seconds = Math.max(0, Math.ceil((localDeadline - Date.now()) / 1000));
        timerElements.forEach((element) => {
            element.textContent = formatTime(seconds);
        });
        app.dataset.timerWarning = seconds <= 60 ? "true" : "false";

        if (seconds <= 0 && !timeExpired && !submitted) {
            timeExpired = true;
            setStatus("Se agotó el tiempo. Enviando tus respuestas...", "saving");
            submitExam(false);
        }
    };

    async function submitExam(askForConfirmation = true) {
        if (countAnswered(collectAnswers()) === 0) {
            setStatus("Debes responder al menos una pregunta antes de enviar.", "error");
            window.alert("Debes responder al menos una pregunta antes de enviar la evaluación.");
            return;
        }
        if (submitted || submitting) {
            return;
        }
        if (askForConfirmation && !window.confirm("¿Enviar la evaluación ahora? No podrás cambiar tus respuestas.")) {
            return;
        }

        submitting = true;
        const answers = collectAnswers();
        setFormDisabled(true);
        setStatus("Enviando...", "saving");

        try {
            const { response, data } = await postJson(submitUrl, answers);
            if (!response.ok) {
                throw new Error(data.error || "No se pudo enviar la evaluación.");
            }
            redirectToComplete(data);
        } catch (error) {
            submitting = false;
            setFormDisabled(false);
            writeLocalDraft();
            setStatus("No se pudo enviar. Intenta de nuevo.", "error");
        }
    }

    if (form) {
        form.addEventListener("input", handleChange);
        form.addEventListener("change", handleChange);
        form.addEventListener("submit", (event) => {
            event.preventDefault();
        });
    }

    submitButtons.forEach((button) => {
        button.addEventListener("click", () => submitExam(true));
    });

    window.addEventListener("beforeunload", (event) => {
        if (!submitted && (dirty || submitting)) {
            event.preventDefault();
            event.returnValue = "";
        }
    });

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            updateTimer();
            if (dirty) {
                save(false);
            }
        }
    });
    const restoredLocalDraft = restoreLocalDraft();
    initLettersOnlyInputs();
    initRadioDeselect();
    if (restoredLocalDraft) {
        setStatus("Respuestas recuperadas del almacenamiento local", "saved");
    }


    let timerIntervalId = null;
    let heartbeatIntervalId = null;

    const stopHeartbeat = () => {
        if (timerIntervalId !== null) {
            window.clearInterval(timerIntervalId);
            timerIntervalId = null;
        }
        if (heartbeatIntervalId !== null) {
            window.clearInterval(heartbeatIntervalId);
            heartbeatIntervalId = null;
        }
        window.clearTimeout(saveTimer);
    };

    updateProgress();
    updateTimer();
    timerIntervalId = window.setInterval(updateTimer, 1000);
    heartbeatIntervalId = window.setInterval(() => {
        if (document.visibilityState === "hidden" || submitted || submitting) {
            return;
        }
        save(true);
    }, 30000);

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible" && !submitted && !submitting) {
            updateTimer();
        }
    });
    window.addEventListener("pagehide", stopHeartbeat);
    window.addEventListener("beforeunload", stopHeartbeat);

    // Initialize drag-and-drop for dragdrop questions
    initDragDropQuestions();
    // Initialize matching connectors
    initMatchingQuestions();
    // Initialize fill-in-the-blank questions
    initFillQuestions();
})();

// Drag-and-drop functionality for "Arrastrar y soltar" questions
function initDragDropQuestions() {
    document.querySelectorAll(".dragdrop-question").forEach((question) => {
        const sources = question.querySelector("[data-dragdrop-sources]");
        const targets = question.querySelector("[data-dragdrop-targets]");
        const answerInput = question.querySelector(".dragdrop-answer");

        if (!sources || !targets || !answerInput) return;

        let draggedItem = null;
        let selectedSource = null;

        const clearSelected = () => {
            if (selectedSource) {
                selectedSource.classList.remove("selected");
                selectedSource = null;
            }
        };

        const bindSourceItem = (item) => {
            item.addEventListener("dragstart", (e) => {
                draggedItem = item;
                item.classList.add("dragging");
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", item.dataset.itemId || "");
            });
            item.addEventListener("dragend", () => {
                item.classList.remove("dragging");
                draggedItem = null;
            });
            item.addEventListener("click", () => {
                if (item.closest("[data-dropzone]")) return;
                if (selectedSource === item) {
                    clearSelected();
                    return;
                }
                clearSelected();
                selectedSource = item;
                item.classList.add("selected");
            });
        };

        const placeInZone = (dropzone, itemId, itemText) => {
            const existing = dropzone.querySelector("[data-dragdrop-item]");
            if (existing) {
                returnSourceItem(sources, existing.dataset.itemId, existing.dataset.itemText, bindSourceItem);
            }
            const placedItem = document.createElement("div");
            placedItem.className = "dragdrop-item placed";
            placedItem.dataset.dragdropItem = "";
            placedItem.dataset.itemId = itemId;
            placedItem.dataset.itemText = itemText;
            placedItem.innerHTML = `
                <i class="fa-solid fa-grip-vertical drag-handle"></i>
                <span>${escapeHtml(itemText)}</span>
                <button type="button" class="remove-item" data-remove-item>&times;</button>
            `;
            dropzone.innerHTML = "";
            dropzone.appendChild(placedItem);
            placedItem.querySelector("[data-remove-item]").addEventListener("click", () => {
                removeDragDropItem(placedItem, sources, itemId, itemText, bindSourceItem);
            });
            updateDragDropAnswer(answerInput, targets);
        };

        sources.querySelectorAll("[data-dragdrop-item]").forEach(bindSourceItem);

        targets.querySelectorAll("[data-dropzone]").forEach((dropzone) => {
            dropzone.addEventListener("dragover", (e) => {
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                dropzone.classList.add("drag-over");
            });
            dropzone.addEventListener("dragleave", () => {
                dropzone.classList.remove("drag-over");
            });
            dropzone.addEventListener("drop", (e) => {
                e.preventDefault();
                dropzone.classList.remove("drag-over");
                if (!draggedItem) return;
                const itemId = draggedItem.dataset.itemId;
                const itemText = draggedItem.dataset.itemText;
                draggedItem.remove();
                clearSelected();
                placeInZone(dropzone, itemId, itemText);
            });
            dropzone.addEventListener("click", (e) => {
                if (e.target.closest("[data-remove-item]")) return;
                if (!selectedSource) return;
                const itemId = selectedSource.dataset.itemId;
                const itemText = selectedSource.dataset.itemText;
                selectedSource.remove();
                clearSelected();
                placeInZone(dropzone, itemId, itemText);
            });
        });

        targets.querySelectorAll("[data-remove-item]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const placedItem = btn.closest("[data-dragdrop-item]");
                if (!placedItem) return;
                removeDragDropItem(placedItem, sources, placedItem.dataset.itemId, placedItem.dataset.itemText, bindSourceItem);
            });
        });

        // Reconcile prefilled state: remove used items from source bank.
        try {
            const saved = JSON.parse(answerInput.value || "{}");
            const used = new Set(Object.values(saved || {}));
            sources.querySelectorAll("[data-dragdrop-item]").forEach((item) => {
                if (used.has(item.dataset.itemId)) item.remove();
            });
        } catch (e) {
            // ignore invalid saved state
        }
    });
}

function returnSourceItem(sources, itemId, itemText, bindSourceItem) {
    if (!itemId) return;
    const sourceItem = document.createElement("div");
    sourceItem.className = "dragdrop-item";
    sourceItem.draggable = true;
    sourceItem.dataset.dragdropItem = "";
    sourceItem.dataset.itemId = itemId;
    sourceItem.dataset.itemText = itemText || "";
    sourceItem.innerHTML = `
        <i class="fa-solid fa-grip-vertical drag-handle"></i>
        <span>${escapeHtml(itemText || "")}</span>
    `;
    sources.appendChild(sourceItem);
    if (typeof bindSourceItem === "function") bindSourceItem(sourceItem);
}

function removeDragDropItem(placedItem, sources, itemId, itemText, bindSourceItem) {
    const dropzone = placedItem.closest("[data-dropzone]");
    const question = placedItem.closest(".dragdrop-question");
    const answerInput = question ? question.querySelector(".dragdrop-answer") : null;
    const targets = placedItem.closest("[data-dragdrop-targets]");
    returnSourceItem(sources, itemId, itemText, bindSourceItem);
    if (dropzone) dropzone.innerHTML = '<span class="drop-placeholder">Suelta aquí</span>';
    if (answerInput && targets) updateDragDropAnswer(answerInput, targets);
}

function updateDragDropAnswer(answerInput, targets) {
    const mapping = {};
    targets.querySelectorAll("[data-dragdrop-target]").forEach((target) => {
        const targetId = target.dataset.targetId;
        const placedItem = target.querySelector("[data-dragdrop-item]");
        if (placedItem) {
            mapping[targetId] = placedItem.dataset.itemId;
        }
    });
    answerInput.value = JSON.stringify(mapping);
    
    // Trigger change event for auto-save
    const event = new Event("change", { bubbles: true });
    answerInput.dispatchEvent(event);
}

// Matching question functionality with visual connectors
function initMatchingQuestions() {
    document.querySelectorAll(".matching-question").forEach((question) => {
        const columnA = question.querySelector('[data-matching-column="a"]');
        const columnB = question.querySelector('[data-matching-column="b"]');
        const answerInput = question.querySelector(".matching-answer");
        
        if (!columnA || !columnB || !answerInput) return;
        
        let selectedItemA = null;
        let selectedItemB = null;
        const connections = new Map(); // itemA_id -> itemB_id
        
        // Initialize from saved answer
        if (answerInput.value) {
            try {
                const saved = JSON.parse(answerInput.value);
                Object.entries(saved).forEach(([aId, bId]) => {
                    connections.set(aId, bId);
                });
                renderConnections(columnA, columnB, connections);
            } catch (e) {
                console.warn("Could not parse saved matching answer");
            }
        }
        
        // Handle item clicks
        question.querySelectorAll("[data-matching-item]").forEach((item) => {
            item.addEventListener("click", () => {
                const column = item.dataset.itemColumn;
                const itemId = item.dataset.itemId;
                
                if (column === "a") {
                    // Toggle selection for column A
                    if (selectedItemA === item) {
                        selectedItemA.classList.remove("selected");
                        selectedItemA = null;
                    } else {
                        if (selectedItemA) selectedItemA.classList.remove("selected");
                        selectedItemA = item;
                        item.classList.add("selected");
                    }
                } else {
                    // Toggle selection for column B
                    if (selectedItemB === item) {
                        selectedItemB.classList.remove("selected");
                        selectedItemB = null;
                    } else {
                        if (selectedItemB) selectedItemB.classList.remove("selected");
                        selectedItemB = item;
                        item.classList.add("selected");
                    }
                }
                
                // If both selected, create connection
                if (selectedItemA && selectedItemB) {
                    const aId = selectedItemA.dataset.itemId;
                    const bId = selectedItemB.dataset.itemId;
                    
                    // Check if connection already exists (either direction)
                    if (connections.get(aId) === bId) {
                        // Remove existing connection
                        connections.delete(aId);
                    } else {
                        // Remove any existing connections for these items
                        connections.forEach((val, key) => {
                            if (val === bId) connections.delete(key);
                            if (key === aId) connections.delete(key);
                        });
                        // Add new connection
                        connections.set(aId, bId);
                    }
                    
                    // Update visual
                    renderConnections(columnA, columnB, connections);
                    updateMatchingAnswer(answerInput, connections);
                    
                    // Clear selection
                    selectedItemA.classList.remove("selected");
                    selectedItemB.classList.remove("selected");
                    selectedItemA = null;
                    selectedItemB = null;
                }
            });
        });
    });
}

function renderConnections(columnA, columnB, connections) {
    columnA.querySelectorAll(".connector-line").forEach((svg) => { svg.innerHTML = ""; });
    columnB.querySelectorAll(".connector-line").forEach((svg) => { svg.innerHTML = ""; });
    columnA.querySelectorAll("[data-matching-item]").forEach((item) => item.classList.remove("connected"));
    columnB.querySelectorAll("[data-matching-item]").forEach((item) => item.classList.remove("connected"));

    const container = columnA.closest(".matching-container");
    if (!container) return;
    const overlayId = "matching-overlay";
    let overlay = container.querySelector("." + overlayId);
    if (!overlay) {
        overlay = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        overlay.classList.add(overlayId);
        overlay.setAttribute("aria-hidden", "true");
        container.appendChild(overlay);
    }
    const rect = container.getBoundingClientRect();
    overlay.setAttribute("width", String(rect.width));
    overlay.setAttribute("height", String(rect.height));
    overlay.setAttribute("viewBox", `0 0 ${rect.width} ${rect.height}`);
    overlay.innerHTML = "";

    connections.forEach((bId, aId) => {
        const itemA = columnA.querySelector(`[data-item-id="${CSS.escape(String(aId))}"]`);
        const itemB = columnB.querySelector(`[data-item-id="${CSS.escape(String(bId))}"]`);
        if (!itemA || !itemB) return;
        itemA.classList.add("connected");
        itemB.classList.add("connected");
        const rectA = itemA.getBoundingClientRect();
        const rectB = itemB.getBoundingClientRect();
        const x1 = rectA.right - rect.left;
        const y1 = rectA.top + rectA.height / 2 - rect.top;
        const x2 = rectB.left - rect.left;
        const y2 = rectB.top + rectB.height / 2 - rect.top;
        const midX = (x1 + x2) / 2;
        const d = `M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`;
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", d);
        path.setAttribute("class", "connector-path");
        overlay.appendChild(path);
    });
}

function updateMatchingAnswer(answerInput, connections) {
    const mapping = {};
    connections.forEach((bId, aId) => {
        mapping[aId] = bId;
    });
    answerInput.value = JSON.stringify(mapping);
    
    // Trigger change event for auto-save
    const event = new Event("change", { bubbles: true });
    answerInput.dispatchEvent(event);
}

// Utility function for HTML escaping
function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
}

// Re-render connectors on resize
let matchingResizeTimer = null;
window.addEventListener("resize", () => {
    window.clearTimeout(matchingResizeTimer);
    matchingResizeTimer = window.setTimeout(() => {
        document.querySelectorAll(".matching-question").forEach((question) => {
            const columnA = question.querySelector('[data-matching-column="a"]');
            const columnB = question.querySelector('[data-matching-column="b"]');
            const answerInput = question.querySelector(".matching-answer");

            if (!columnA || !columnB || !answerInput) return;

            try {
                const connections = new Map(Object.entries(JSON.parse(answerInput.value || "{}")));
                renderConnections(columnA, columnB, connections);
            } catch (e) {
                // Ignore
            }
        });
    }, 150);
});

function initFillQuestions() {
    document.querySelectorAll("[data-fill-question]").forEach((question) => {
        const answerInput = question.querySelector(".fill-answer");
        const slot = question.querySelector("[data-fill-slot]");
        const clearBtn = question.querySelector("[data-fill-clear]");
        if (!answerInput || !slot) return;

        const render = (value) => {
            const clean = sanitizeFillText(value || "");
            answerInput.value = clean;
            slot.innerHTML = "";
            if (clean) {
                const span = document.createElement("span");
                span.className = "fill-placed";
                span.textContent = clean;
                slot.appendChild(span);
                if (clearBtn) clearBtn.hidden = false;
            } else {
                const blank = document.createElement("span");
                blank.className = "fill-blank-text";
                blank.textContent = "_____";
                slot.appendChild(blank);
                if (clearBtn) clearBtn.hidden = true;
            }
            question.querySelectorAll("[data-fill-word]").forEach((btn) => {
                btn.classList.toggle("selected", sanitizeFillText(btn.dataset.word || "") === clean && clean !== "");
            });
        };

        question.querySelectorAll("[data-fill-word]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const word = sanitizeFillText(btn.dataset.word || btn.textContent || "");
                render(word);
                answerInput.dispatchEvent(new Event("change", { bubbles: true }));
            });
        });

        if (clearBtn) {
            clearBtn.addEventListener("click", () => {
                render("");
                answerInput.dispatchEvent(new Event("change", { bubbles: true }));
            });
        }

        render(answerInput.value);
    });
}

function sanitizeFillText(value) {
    return String(value || "")
        .normalize("NFC")
        .replace(/[^\p{L}\p{N}\s]/gu, "")
        .replace(/\s+/g, " ")
        .trim();
}


