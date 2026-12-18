(() => {
    const app = document.querySelector("[data-exam-app]");
    if (!app) {
        return;
    }

    const hasDisallowedChars = (value) => /[^A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ\s]/.test(String(value || ""));
    const sanitizeAlnumOnly = (value) => String(value || "").replace(/[^A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ\s]/g, "").replace(/\s{2,}/g, " ");

    const showAlnumWarning = (field) => {
        const card = field.closest("[data-question-id]");
        const feedback = card ? card.querySelector("[data-alnum-feedback]") : null;
        if (!feedback) return;
        feedback.hidden = false;
        window.clearTimeout(Number(feedback.dataset.hideTimer || 0));
        feedback.dataset.hideTimer = String(window.setTimeout(() => {
            feedback.hidden = true;
        }, 3200));
    };

    const bindAlnumOnlyInput = (field) => {
        if (!field || field.dataset.alnumOnlyBound === "1") return;
        field.dataset.alnumOnlyBound = "1";

        const apply = (warn) => {
            const old = field.value;
            const next = sanitizeAlnumOnly(old);
            if (old !== next) {
                if (warn) showAlnumWarning(field);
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
                if (hasDisallowedChars(event.data)) {
                    event.preventDefault();
                    showAlnumWarning(field);
                }
            }
        });

        field.addEventListener("paste", (event) => {
            event.preventDefault();
            const text = (event.clipboardData || window.clipboardData)?.getData("text") || "";
            if (hasDisallowedChars(text)) showAlnumWarning(field);
            const clean = sanitizeAlnumOnly(text);
            const start = field.selectionStart ?? field.value.length;
            const end = field.selectionEnd ?? field.value.length;
            const before = field.value.slice(0, start);
            const after = field.value.slice(end);
            field.value = sanitizeAlnumOnly(before + clean + after);
            const pos = Math.min(field.value.length, sanitizeAlnumOnly(before + clean).length);
            try { field.setSelectionRange(pos, pos); } catch (_) { /* noop */ }
            field.dispatchEvent(new Event("input", { bubbles: true }));
        });

        field.addEventListener("input", () => apply(true));
        field.addEventListener("blur", () => {
            const trimmed = sanitizeAlnumOnly(field.value).trim();
            if (field.value !== trimmed) field.value = trimmed;
        });
        apply(false);
    };

    const initLettersOnlyInputs = () => {
        app.querySelectorAll(".answer-input:not(.dragdrop-answer):not(.matching-answer):not(.fill-answer)").forEach(bindAlnumOnlyInput);
    };

    const initRadioDeselect = () => {
        app.querySelectorAll(".choice-list input[type='radio']").forEach((input) => {
            if (input.dataset.deselectBound === "1") return;
            input.dataset.deselectBound = "1";

            const label = input.closest("label");
            const rememberState = () => {
                input.dataset.wasChecked = input.checked ? "1" : "0";
            };
            const clearRadio = () => {
                input.dataset.wasChecked = "0";
                input.checked = false;
                input.dispatchEvent(new Event("change", { bubbles: true }));
            };

            input.addEventListener("pointerdown", rememberState);
            input.addEventListener("mousedown", rememberState);
            if (label) {
                label.addEventListener("pointerdown", rememberState);
                label.addEventListener("mousedown", rememberState);
                label.addEventListener("click", (event) => {
                    if (event.target === input) return;
                    if (input.disabled) return;
                    if (input.dataset.wasChecked === "1") {
                        event.preventDefault();
                        clearRadio();
                    }
                });
            }

            input.addEventListener("click", () => {
                if (input.disabled) return;
                if (input.dataset.wasChecked === "1") {
                    // Do NOT call event.preventDefault() on a radio click:
                    // canceled activation restores pre-click checked=true per HTML spec.
                    clearRadio();
                } else {
                    input.dataset.wasChecked = "0";
                }
            });

            input.addEventListener("keydown", (event) => {
                if (input.disabled) return;
                if ((event.key === " " || event.code === "Space") && input.checked) {
                    event.preventDefault();
                    clearRadio();
                }
            });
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
    const examToken = app.dataset.examToken || "";
    const submissionId = app.dataset.submissionId || "";
    const studentCedula = app.dataset.studentCedula || "";
    const isTestMode = app.dataset.isTestMode === "true";
    // Scope anti-duplicate / submitted tokens strictly to exam + student cedula/attempt
    // (never browser/device-wide) so subsequent students on the same PC are never blocked.
    const attemptScope = [studentCedula, submissionId].filter(Boolean).join(":");
    const submittedKey = (examToken && attemptScope)
        ? `examSubmitted:${examToken}:${attemptScope}`
        : (submissionId ? `examSubmitted:sub:${submissionId}` : (storageKey ? `${storageKey}:submitted` : ""));
    const submittedSubKey = submissionId ? `examSubmitted:sub:${submissionId}` : "";
    const completedTabKey = (!isTestMode && examToken) ? `examCompletedTab:${examToken}` : "";
    const questionCount = Number.parseInt(app.dataset.questionCount || "0", 10);

    try {
        if (examToken) {
            window.sessionStorage.removeItem(`examSubmitted:${examToken}`);
        }
    } catch (_) {}

    const notifyEducatorActivity = (kind) => {
        if (isTestMode || typeof BroadcastChannel !== "function") return;
        try {
            const ch = new BroadcastChannel("loyola_exam_activity");
            ch.postMessage({ type: kind, examToken, submissionId, ts: Date.now() });
            ch.close();
        } catch (_) {}
    };

    const markSubmittedFlag = (targetUrl) => {
        try {
            if (submittedKey) {
                window.sessionStorage.setItem(submittedKey, "1");
            }
            if (submittedSubKey) {
                window.sessionStorage.setItem(submittedSubKey, "1");
            }
            if (completedTabKey && targetUrl) {
                window.sessionStorage.setItem(completedTabKey, targetUrl);
            }
        } catch (_) {
            // ignore storage errors
        }
    };

    const isMarkedSubmitted = () => {
        try {
            if (submittedKey && window.sessionStorage.getItem(submittedKey) === "1") {
                return true;
            }
            if (submittedSubKey && window.sessionStorage.getItem(submittedSubKey) === "1") {
                return true;
            }
        } catch (_) {
            return false;
        }
        return false;
    };

    if (isMarkedSubmitted() && completeUrl) {
        window.location.replace(completeUrl);
        return;
    }

    notifyEducatorActivity("attempt_started");

    const initialDeadlineMs = Date.parse(app.dataset.deadlineIso || "");
    const initialServerNowMs = Date.parse(app.dataset.serverNowIso || "");
    let remainingSeconds = Number.parseInt(app.dataset.remainingSeconds || "0", 10);
    let localDeadline =
        !Number.isNaN(initialDeadlineMs) && !Number.isNaN(initialServerNowMs)
            ? Date.now() + Math.max(0, initialDeadlineMs - initialServerNowMs)
            : Date.now() + remainingSeconds * 1000;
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
        const targetUrl = (data && data.redirect) || completeUrl;
        clearLocalDraft();
        markSubmittedFlag(targetUrl);
        notifyEducatorActivity("attempt_submitted");
        window.location.replace(targetUrl);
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

            const syncedDeadlineMs = Date.parse(data.deadline || "");
            const syncedServerMs = Date.parse(data.server_time || "");
            if (!Number.isNaN(syncedDeadlineMs) && !Number.isNaN(syncedServerMs)) {
                localDeadline = Date.now() + Math.max(0, syncedDeadlineMs - syncedServerMs);
                updateTimer();
            } else if (typeof data.remaining_seconds === "number") {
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

    const showValidationAlert = async (title, message, confirmLabel = "Entendido") => {
        if (typeof window.loyolaAlert === "function") {
            await window.loyolaAlert({
                title,
                message,
                confirmLabel,
                icon: "fa-solid fa-circle-exclamation",
            });
            return;
        }
        await new Promise((resolve) => {
            const backdrop = document.createElement("div");
            backdrop.className = "loyola-confirm-backdrop is-open";
            backdrop.setAttribute("role", "dialog");
            backdrop.setAttribute("aria-modal", "true");
            backdrop.innerHTML =
                '<div class="loyola-confirm-dialog modal-animate" role="document">' +
                    '<div class="loyola-confirm-body">' +
                        '<div class="loyola-confirm-icon" aria-hidden="true">' +
                            '<i class="fa-solid fa-circle-exclamation"></i>' +
                        "</div>" +
                        '<div class="loyola-confirm-copy">' +
                            `<h3 class="loyola-confirm-title">${escapeHtml(title)}</h3>` +
                            `<p class="loyola-confirm-message">${escapeHtml(message)}</p>` +
                        "</div>" +
                    "</div>" +
                    '<div class="loyola-confirm-actions">' +
                        `<button type="button" class="loyola-confirm-btn loyola-confirm-btn-danger" data-modal-ok>${escapeHtml(confirmLabel)}</button>` +
                    "</div>" +
                "</div>";
            const close = () => {
                document.removeEventListener("keydown", onKey);
                backdrop.remove();
                resolve();
            };
            const onKey = (event) => {
                if (event.key === "Escape") {
                    event.preventDefault();
                    close();
                }
            };
            backdrop.addEventListener("click", (event) => {
                if (event.target === backdrop || event.target.closest("[data-modal-ok]")) {
                    close();
                }
            });
            document.addEventListener("keydown", onKey);
            document.body.appendChild(backdrop);
            const okBtn = backdrop.querySelector("[data-modal-ok]");
            if (okBtn) window.requestAnimationFrame(() => okBtn.focus());
        });
    };

    async function submitExam(askForConfirmation = true) {
        if (askForConfirmation && countAnswered(collectAnswers()) === 0) {
            setStatus("Debes responder al menos una pregunta antes de enviar.", "error");
            await showValidationAlert(
                "Sin respuestas registradas",
                "Debes responder al menos una pregunta antes de enviar la evaluación.",
                "Entendido"
            );
            return;
        }
        if (submitted || submitting) {
            return;
        }
        if (askForConfirmation) {
            const confirmed = typeof window.loyolaConfirm === "function"
                ? await window.loyolaConfirm({
                    title: "Enviar evaluación",
                    message: "¿Enviar la evaluación ahora? Una vez enviada no podrás cambiar tus respuestas.",
                    confirmLabel: "Enviar evaluación",
                    cancelLabel: "Seguir revisando",
                    danger: false,
                })
                : window.confirm("¿Enviar la evaluación ahora? No podrás cambiar tus respuestas.");
            if (!confirmed) {
                return;
            }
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
            setStatus(
                error && error.message ? error.message : "No se pudo enviar. Intenta de nuevo.",
                "error"
            );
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
        if (document.visibilityState === "visible" && !submitted && !submitting) {
            updateTimer();
            save(!dirty);
        }
    });
    const restoredLocalDraft = restoreLocalDraft();
    initLettersOnlyInputs();
    initRadioDeselect();
    if (restoredLocalDraft) {
        dirty = true;
        setStatus("Respuestas recuperadas del almacenamiento local", "saved");
        scheduleSave(500);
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
    window.addEventListener("pageshow", (event) => {
        if (isMarkedSubmitted() && completeUrl) {
            submitted = true;
            setFormDisabled(true);
            window.location.replace(completeUrl);
            return;
        }
        if (event.persisted && !submitted && !submitting) {
            updateTimer();
            save(true);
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
    // Initialize resilient multimedia fallbacks & retries
    initStudentMediaFallbacks();
})();

// Smooth FLIP flight helper for Drag-and-Drop and Fill-in-the-Blank animations
function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

function animateElementFlight(fromRect, targetEl) {
    if (!fromRect || !targetEl || prefersReducedMotion() || typeof targetEl.animate !== "function") {
        return;
    }
    const toRect = targetEl.getBoundingClientRect();
    if (!toRect.width || !toRect.height) return;
    const dx = fromRect.left + fromRect.width / 2 - (toRect.left + toRect.width / 2);
    const dy = fromRect.top + fromRect.height / 2 - (toRect.top + toRect.height / 2);
    if (Math.abs(dx) < 3 && Math.abs(dy) < 3) return;

    targetEl.animate(
        [
            {
                transform: `translate(${dx}px, ${dy}px)`,
                opacity: 0.88,
            },
            {
                transform: "translate(0, 0)",
                opacity: 1,
            },
        ],
        {
            duration: 320,
            easing: "cubic-bezier(0.22, 1, 0.36, 1)",
        }
    );
}

function animateFlyingWordToken(fromRect, toEl, labelText) {
    if (!fromRect || !toEl || prefersReducedMotion()) return;
    const toRect = toEl.getBoundingClientRect();
    if (!toRect.width || !toRect.height) return;

    const token = document.createElement("span");
    token.className = "fill-flying-token";
    token.textContent = labelText;
    token.style.left = `${fromRect.left + fromRect.width / 2}px`;
    token.style.top = `${fromRect.top + fromRect.height / 2}px`;
    document.body.appendChild(token);

    const dx = toRect.left + toRect.width / 2 - (fromRect.left + fromRect.width / 2);
    const dy = toRect.top + toRect.height / 2 - (fromRect.top + fromRect.height / 2);
    const arcLift = Math.min(-18, -Math.abs(dx) * 0.08);

    if (typeof token.animate === "function") {
        const anim = token.animate(
            [
                { transform: "translate(-50%, -50%) scale(0.92)", opacity: 0.95 },
                { transform: `translate(calc(-50% + ${dx * 0.52}px), calc(-50% + ${dy * 0.52 + arcLift}px)) scale(1.06)`, opacity: 1, offset: 0.55 },
                { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(0.96)`, opacity: 0.15 },
            ],
            {
                duration: 380,
                easing: "cubic-bezier(0.22, 1, 0.36, 1)",
            }
        );
        anim.onfinish = () => token.remove();
        anim.oncancel = () => token.remove();
    } else {
        window.setTimeout(() => token.remove(), 380);
    }
}

// Drag-and-drop functionality for "Arrastrar y soltar" questions (strict drag-and-drop onto unoccupied slots)
function initDragDropQuestions() {
    document.querySelectorAll(".dragdrop-question").forEach((question) => {
        const sources = question.querySelector("[data-dragdrop-sources]");
        const targets = question.querySelector("[data-dragdrop-targets]");
        const answerInput = question.querySelector(".dragdrop-answer");
        const counterEl = question.querySelector("[data-dragdrop-counter]");
        const emptyNote = question.querySelector("[data-dragdrop-empty]");

        if (!sources || !targets || !answerInput) return;

        const totalZones = targets.querySelectorAll("[data-dragdrop-target]").length;
        let draggedItem = null;
        let draggedFromZone = null;

        const isZoneOccupied = (zone) => Boolean(zone && zone.querySelector("[data-dragdrop-item]"));

        const triggerOccupiedFeedback = (zone) => {
            if (!zone) return;
            zone.classList.remove("is-occupied-shake");
            void zone.offsetWidth;
            zone.classList.add("is-occupied-shake");
            window.setTimeout(() => zone.classList.remove("is-occupied-shake"), 380);
        };

        const syncDragDropUI = () => {
            const placedCount = targets.querySelectorAll("[data-dropzone] [data-dragdrop-item]").length;
            if (counterEl) {
                counterEl.textContent = `${placedCount} / ${totalZones} ubicadas`;
                counterEl.classList.toggle("is-complete", totalZones > 0 && placedCount >= totalZones);
            }
            if (emptyNote) {
                const remaining = sources.querySelectorAll("[data-dragdrop-item]").length;
                emptyNote.hidden = remaining > 0;
            }
            const isDragging = Boolean(draggedItem);
            question.classList.toggle("is-dragging-card", isDragging);
            targets.querySelectorAll("[data-dropzone]").forEach((zone) => {
                const isFilled = isZoneOccupied(zone);
                const canAccept = isDragging && !isFilled;
                zone.classList.toggle("is-filled", isFilled);
                zone.classList.toggle("is-ready", canAccept);
                zone.dataset.occupied = isFilled ? "true" : "false";
                zone.setAttribute("aria-disabled", isFilled ? "true" : "false");
                const targetCard = zone.closest("[data-dragdrop-target]");
                if (targetCard) {
                    targetCard.classList.toggle("is-open-target", canAccept);
                    targetCard.classList.toggle("is-filled-target", isFilled);
                }
            });
        };

        const bindDraggableItem = (item) => {
            item.addEventListener("dragstart", (e) => {
                draggedItem = item;
                draggedFromZone = item.closest("[data-dropzone]");
                item.classList.add("dragging");
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", item.dataset.itemId || "");
                syncDragDropUI();
            });
            item.addEventListener("dragend", () => {
                item.classList.remove("dragging");
                draggedItem = null;
                draggedFromZone = null;
                sources.classList.remove("drag-over-bank");
                targets.querySelectorAll("[data-dropzone]").forEach((zone) => {
                    zone.classList.remove("drag-over", "is-occupied-hover");
                });
                syncDragDropUI();
            });
        };

        const resetDropzonePlaceholder = (zone) => {
            if (!zone) return;
            zone.innerHTML = '<span class="drop-placeholder"><i class="fa-solid fa-arrow-down-to-line drop-arrow-icon" aria-hidden="true"></i> <span class="drop-placeholder-text">Suelta aquí</span></span>';
        };

        const placeInZone = (dropzone, itemId, itemText, fromRect) => {
            if (!dropzone || isZoneOccupied(dropzone)) {
                triggerOccupiedFeedback(dropzone);
                return false;
            }
            const placedItem = document.createElement("div");
            placedItem.className = "dragdrop-item placed is-just-placed";
            placedItem.draggable = true;
            placedItem.dataset.dragdropItem = "";
            placedItem.dataset.itemId = itemId;
            placedItem.dataset.itemText = itemText;
            placedItem.innerHTML = `
                <i class="fa-solid fa-circle-check placed-check" aria-hidden="true"></i>
                <span class="dragdrop-item-label">${escapeHtml(itemText)}</span>
                <button type="button" class="remove-item" data-remove-item aria-label="Quitar bloque" title="Quitar bloque">&times;</button>
            `;
            dropzone.innerHTML = "";
            dropzone.appendChild(placedItem);
            bindDraggableItem(placedItem);
            placedItem.querySelector("[data-remove-item]").addEventListener("click", (ev) => {
                ev.stopPropagation();
                removeDragDropItem(placedItem, sources, itemId, itemText, bindDraggableItem, syncDragDropUI);
            });
            if (fromRect) {
                animateElementFlight(fromRect, placedItem);
            }
            window.setTimeout(() => placedItem.classList.remove("is-just-placed"), 460);
            updateDragDropAnswer(answerInput, targets);
            syncDragDropUI();
            return true;
        };

        sources.querySelectorAll("[data-dragdrop-item]").forEach(bindDraggableItem);
        targets.querySelectorAll("[data-dropzone] [data-dragdrop-item]").forEach(bindDraggableItem);

        // Allow dragging a placed block back into the source bank.
        sources.addEventListener("dragover", (e) => {
            if (!draggedItem || !draggedFromZone) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = "move";
            sources.classList.add("drag-over-bank");
        });
        sources.addEventListener("dragleave", () => {
            sources.classList.remove("drag-over-bank");
        });
        sources.addEventListener("drop", (e) => {
            e.preventDefault();
            sources.classList.remove("drag-over-bank");
            if (!draggedItem || !draggedFromZone) return;
            const placedItem = draggedItem;
            draggedItem = null;
            draggedFromZone = null;
            removeDragDropItem(
                placedItem,
                sources,
                placedItem.dataset.itemId,
                placedItem.dataset.itemText,
                bindDraggableItem,
                syncDragDropUI
            );
        });

        targets.querySelectorAll("[data-dragdrop-target]").forEach((targetCard) => {
            const dropzone = targetCard.querySelector("[data-dropzone]");
            if (!dropzone) return;

            const handleDragOver = (e) => {
                if (!draggedItem) return;
                if (draggedFromZone === dropzone) return;
                if (isZoneOccupied(dropzone)) {
                    e.dataTransfer.dropEffect = "none";
                    dropzone.classList.remove("drag-over");
                    dropzone.classList.add("is-occupied-hover");
                    return;
                }
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                dropzone.classList.remove("is-occupied-hover");
                dropzone.classList.add("drag-over");
            };

            const handleDragLeave = (e) => {
                if (targetCard.contains(e.relatedTarget)) return;
                dropzone.classList.remove("drag-over", "is-occupied-hover");
            };

            const handleDrop = (e) => {
                e.preventDefault();
                dropzone.classList.remove("drag-over", "is-occupied-hover");
                if (!draggedItem) return;
                if (draggedFromZone === dropzone) return;
                if (isZoneOccupied(dropzone)) {
                    triggerOccupiedFeedback(dropzone);
                    return;
                }
                const fromRect = draggedItem.getBoundingClientRect();
                const itemId = draggedItem.dataset.itemId;
                const itemText = draggedItem.dataset.itemText;
                const originZone = draggedFromZone;
                draggedItem.remove();
                if (originZone) {
                    resetDropzonePlaceholder(originZone);
                }
                placeInZone(dropzone, itemId, itemText, fromRect);
            };

            targetCard.addEventListener("dragover", handleDragOver);
            targetCard.addEventListener("dragleave", handleDragLeave);
            targetCard.addEventListener("drop", handleDrop);
        });

        targets.querySelectorAll("[data-remove-item]").forEach((btn) => {
            btn.addEventListener("click", (ev) => {
                ev.stopPropagation();
                const placedItem = btn.closest("[data-dragdrop-item]");
                if (!placedItem) return;
                removeDragDropItem(placedItem, sources, placedItem.dataset.itemId, placedItem.dataset.itemText, bindDraggableItem, syncDragDropUI);
            });
        });

        // Reconcile prefilled or restored state: place saved items & remove used items from source bank.
        try {
            const saved = JSON.parse(answerInput.value || "{}");
            const itemTexts = {};
            sources.querySelectorAll("[data-dragdrop-item]").forEach((item) => {
                itemTexts[item.dataset.itemId] = item.dataset.itemText;
            });
            targets.querySelectorAll("[data-dragdrop-item]").forEach((item) => {
                itemTexts[item.dataset.itemId] = item.dataset.itemText;
            });
            const used = new Set(Object.values(saved || {}));
            Object.entries(saved || {}).forEach(([targetId, itemId]) => {
                const target = targets.querySelector(`[data-target-id="${CSS.escape(String(targetId))}"]`);
                const dropzone = target ? target.querySelector("[data-dropzone]") : null;
                if (dropzone && !dropzone.querySelector(`[data-item-id="${CSS.escape(String(itemId))}"]`) && itemTexts[itemId]) {
                    const placedItem = document.createElement("div");
                    placedItem.className = "dragdrop-item placed";
                    placedItem.draggable = true;
                    placedItem.dataset.dragdropItem = "";
                    placedItem.dataset.itemId = itemId;
                    placedItem.dataset.itemText = itemTexts[itemId];
                    placedItem.innerHTML = `
                        <i class="fa-solid fa-circle-check placed-check" aria-hidden="true"></i>
                        <span class="dragdrop-item-label">${escapeHtml(itemTexts[itemId])}</span>
                        <button type="button" class="remove-item" data-remove-item aria-label="Quitar bloque" title="Quitar bloque">&times;</button>
                    `;
                    dropzone.innerHTML = "";
                    dropzone.appendChild(placedItem);
                    bindDraggableItem(placedItem);
                    placedItem.querySelector("[data-remove-item]").addEventListener("click", (ev) => {
                        ev.stopPropagation();
                        removeDragDropItem(placedItem, sources, itemId, itemTexts[itemId], bindDraggableItem, syncDragDropUI);
                    });
                }
            });
            sources.querySelectorAll("[data-dragdrop-item]").forEach((item) => {
                if (used.has(item.dataset.itemId)) item.remove();
            });
        } catch (e) {
            // ignore invalid saved state
        }

        syncDragDropUI();
    });
}

function returnSourceItem(sources, itemId, itemText, bindDraggableItem) {
    if (!itemId) return null;
    const sourceItem = document.createElement("div");
    sourceItem.className = "dragdrop-item";
    sourceItem.draggable = true;
    sourceItem.dataset.dragdropItem = "";
    sourceItem.dataset.itemId = itemId;
    sourceItem.dataset.itemText = itemText || "";
    sourceItem.innerHTML = `
        <i class="fa-solid fa-grip-vertical drag-handle" aria-hidden="true"></i>
        <span class="dragdrop-item-label">${escapeHtml(itemText || "")}</span>
    `;
    const emptyNote = sources.querySelector("[data-dragdrop-empty]");
    if (emptyNote) {
        sources.insertBefore(sourceItem, emptyNote);
    } else {
        sources.appendChild(sourceItem);
    }
    if (typeof bindDraggableItem === "function") bindDraggableItem(sourceItem);
    return sourceItem;
}

function removeDragDropItem(placedItem, sources, itemId, itemText, bindDraggableItem, onAfter) {
    const fromRect = placedItem.getBoundingClientRect();
    const dropzone = placedItem.closest("[data-dropzone]");
    const question = placedItem.closest(".dragdrop-question");
    const answerInput = question ? question.querySelector(".dragdrop-answer") : null;
    const targets = placedItem.closest("[data-dragdrop-targets]");
    const returned = returnSourceItem(sources, itemId, itemText, bindDraggableItem);
    if (dropzone) {
        dropzone.innerHTML = '<span class="drop-placeholder"><i class="fa-solid fa-arrow-down-to-line drop-arrow-icon" aria-hidden="true"></i> <span class="drop-placeholder-text">Suelta aquí</span></span>';
    }
    if (returned) {
        animateElementFlight(fromRect, returned);
    }
    if (answerInput && targets) updateDragDropAnswer(answerInput, targets);
    if (typeof onAfter === "function") onAfter();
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

function initStudentMediaFallbacks() {
    document.querySelectorAll("[data-student-media]").forEach((wrapper) => {
        const errorBox = wrapper.querySelector("[data-media-error]");
        const retryBtn = wrapper.querySelector("[data-media-retry]");
        const img = wrapper.querySelector("[data-student-media-img]");
        const playable = wrapper.querySelector("[data-student-media-playable]");

        if (img) {
            if (!img.dataset.originalSrc) {
                img.dataset.originalSrc = img.getAttribute("src") || "";
            }
            const showImgFallback = () => {
                const fallbackSrc = img.dataset.fallbackSrc || "";
                if (fallbackSrc && img.dataset.fallbackTried !== "1") {
                    img.dataset.fallbackTried = "1";
                    img.src = fallbackSrc;
                    return;
                }
                img.hidden = true;
                if (errorBox) errorBox.hidden = false;
            };
            img.addEventListener("error", showImgFallback);
            img.addEventListener("load", () => {
                if (img.naturalWidth > 0) {
                    img.hidden = false;
                    if (errorBox) errorBox.hidden = true;
                }
            });
            if (img.complete && img.naturalWidth === 0) {
                showImgFallback();
            }
            if (retryBtn) {
                retryBtn.addEventListener("click", () => {
                    const baseSrc = img.dataset.originalSrc || img.getAttribute("src") || "";
                    if (!baseSrc) return;
                    const sep = baseSrc.includes("?") ? "&" : "?";
                    img.dataset.fallbackTried = "0";
                    if (errorBox) errorBox.hidden = true;
                    img.hidden = false;
                    img.src = `${baseSrc}${sep}_retry=${Date.now()}`;
                });
            }
        } else if (playable) {
            if (!playable.dataset.originalSrc) {
                playable.dataset.originalSrc = playable.getAttribute("src") || "";
            }
            playable.addEventListener("error", () => {
                if (errorBox) errorBox.hidden = false;
            });
            playable.addEventListener("loadedmetadata", () => {
                if (errorBox) errorBox.hidden = true;
            });
            if (retryBtn) {
                retryBtn.addEventListener("click", () => {
                    const baseSrc = playable.dataset.originalSrc || playable.getAttribute("src") || "";
                    if (!baseSrc) return;
                    const sep = baseSrc.includes("?") ? "&" : "?";
                    if (errorBox) errorBox.hidden = true;
                    playable.src = `${baseSrc}${sep}_retry=${Date.now()}`;
                    try {
                        playable.load();
                    } catch (_) {
                        /* noop */
                    }
                });
            }
        }
    });
}

function initFillQuestions() {
    document.querySelectorAll("[data-fill-question]").forEach((question) => {
        const card = question.closest("[data-question-id]");
        const promptEl = card ? card.querySelector("[data-fill-prompt]") : null;
        const sentencePreview = question.querySelector("[data-fill-sentence]");
        const statusEl = question.querySelector("[data-fill-status]");
        const answerInput = question.querySelector(".fill-answer");
        if (!answerInput) return;

        const rawPrompt = (promptEl ? promptEl.textContent || "" : "").trim();
        const blankPattern = /(?:\[\s*_{2,}\s*\]|_{2,})/g;
        const splitParts = rawPrompt.split(blankPattern);
        const hasExplicitBlanks = splitParts.length > 1;
        const promptParts = hasExplicitBlanks ? splitParts : (rawPrompt ? [rawPrompt + " ", ""] : []);
        const blankCount = Math.max(0, promptParts.length - 1);

        const wordButtons = Array.from(question.querySelectorAll("[data-fill-word]"));

        const findMatchingRawWord = (cleanVal) => {
            if (!cleanVal) return "";
            const normTarget = normalizeFillKey(cleanVal);
            for (const btn of wordButtons) {
                const candidate = btn.dataset.word || "";
                if (normalizeFillKey(candidate) === normTarget) {
                    return candidate;
                }
            }
            return cleanVal;
        };

        const renderSentence = (displayWord, animateSettle) => {
            if (!sentencePreview || blankCount === 0) return [];
            sentencePreview.hidden = false;
            if (promptEl) promptEl.classList.add("fill-source-prompt-replaced");
            const segments = displayWord
                ? displayWord.split(/\s*\/\s*/).map((s) => s.trim()).filter(Boolean)
                : [];
            sentencePreview.innerHTML = "";
            const createdPills = [];
            promptParts.forEach((part, idx) => {
                if (part) {
                    sentencePreview.appendChild(document.createTextNode(part));
                }
                if (idx < blankCount) {
                    const fillPiece =
                        segments.length === blankCount
                            ? segments[idx]
                            : (idx === 0 && displayWord ? displayWord : "");
                    if (fillPiece) {
                        const pill = document.createElement("button");
                        pill.type = "button";
                        pill.className = animateSettle
                            ? "fill-inline-slot is-filled is-just-filled"
                            : "fill-inline-slot is-filled";
                        pill.title = "Haz clic para quitar esta respuesta o elige otra opción";
                        pill.setAttribute("aria-label", `Quitar respuesta ${fillPiece}`);
                        const textSpan = document.createElement("span");
                        textSpan.textContent = fillPiece;
                        const removeIcon = document.createElement("span");
                        removeIcon.className = "fill-inline-slot-remove";
                        removeIcon.setAttribute("aria-hidden", "true");
                        removeIcon.innerHTML = "&times;";
                        pill.appendChild(textSpan);
                        pill.appendChild(removeIcon);
                        pill.addEventListener("click", () => {
                            render("", false, null);
                            answerInput.dispatchEvent(new Event("change", { bubbles: true }));
                        });
                        sentencePreview.appendChild(pill);
                        createdPills.push({ el: pill, text: fillPiece });
                    } else {
                        const pill = document.createElement("span");
                        pill.className = "fill-inline-slot";
                        pill.textContent = blankCount > 1 ? `Espacio ${idx + 1}` : "Espacio en blanco";
                        sentencePreview.appendChild(pill);
                        createdPills.push({ el: pill, text: "" });
                    }
                }
            });
            return createdPills;
        };

        const render = (value, animateSettle = false, sourceRect = null) => {
            const clean = sanitizeFillText(value || "");
            const displayWord = findMatchingRawWord(clean);
            answerInput.value = clean;
            if (statusEl) {
                statusEl.textContent = clean ? "Completado" : "Sin completar";
                statusEl.classList.toggle("is-complete", Boolean(clean));
            }
            const activeKey = normalizeFillKey(clean);
            wordButtons.forEach((btn) => {
                const isSelected = Boolean(activeKey) && normalizeFillKey(btn.dataset.word || "") === activeKey;
                btn.classList.toggle("selected", isSelected);
                btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
            });
            const inlinePills = renderSentence(clean ? (displayWord || clean) : "", animateSettle);
            if (animateSettle && sourceRect && clean) {
                const filledPills = inlinePills.filter((p) => Boolean(p.text));
                if (filledPills.length > 0) {
                    filledPills.forEach((p) => animateFlyingWordToken(sourceRect, p.el, p.text));
                }
            }
        };

        wordButtons.forEach((btn) => {
            btn.addEventListener("click", () => {
                const rawWord = btn.dataset.word || btn.textContent || "";
                const word = sanitizeFillText(rawWord);
                const isSame = Boolean(word) && normalizeFillKey(answerInput.value) === normalizeFillKey(word);
                const fromRect = !isSame ? btn.getBoundingClientRect() : null;
                render(isSame ? "" : word, !isSame, fromRect);
                answerInput.dispatchEvent(new Event("change", { bubbles: true }));
            });
        });

        render(answerInput.value, false, null);
    });
}

function normalizeFillKey(value) {
    return String(value || "")
        .normalize("NFC")
        .toLowerCase()
        .replace(/[^\p{L}\p{N}\s]/gu, " ")
        .replace(/\s+/g, " ")
        .trim();
}

function sanitizeFillText(value) {
    return String(value || "")
        .normalize("NFC")
        .replace(/[^\p{L}\p{N}\s/]/gu, "")
        .replace(/\s+/g, " ")
        .trim();
}


