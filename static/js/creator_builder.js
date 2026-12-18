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
    const POINT_STEP = 0.5;
    const POINT_STEP_CENTS = 50;
    const MIN_POINTS = 0.5;
    const MIN_POINTS_CENTS = 50;
    const HALF_STEP_ERROR_MSG = "Solo se permiten enteros o incrementos de 0,50 (0,50, 1,00, 1,50, 2,00...).";
    const ALLOWED_MAX_SCORES = [5, 10, 15, 20];
    const DEFAULT_MAX_SCORE = 20;
    const MAX_TARGET_SCORE = 20;
    const MAX_QUESTION_WEIGHT = 20;
    const RAW_DRAFT_PLACEHOLDER_TITLE = "borrador sin título";
    const UNNAMED_DRAFT_TITLE = "sin nombre";
    const UNNAMED_DRAFT_NOTICE_KEY = "loyolaCreatorUnnamedDraftNotice";
    const LEGACY_BROWSER_RELOAD_NOTICE_KEY = "loyolaCreatorBrowserReloadNotice";
    const LEGACY_RELOAD_NOTICE_KEYS = [
        LEGACY_BROWSER_RELOAD_NOTICE_KEY,
        "loyolaCreatorReloadNotice",
        "creatorReloadNotice",
    ];
    const CREATOR_ASSET_CACHE_KEY = "loyolaCreatorAssetCacheVersion";
    const CREATOR_ASSET_CACHE_VERSION = "20261218e";
    const TEMP_DRAFT_TITLE_PREFIX = "borrador_temporal_";
    const EXAM_TITLE_ALLOWED_RE = /^[\p{L}\p{Nd} _.]+$/u;
    const EXAM_TITLE_DISALLOWED_RE = /[^\p{L}\p{Nd} _.]/gu;
    const EXAM_TITLE_INVALID_MSG =
        "El título del examen solo permite letras (incluyendo tildes y ñ), números, espacios, guion bajo (_) y punto (.).";

    function isTemporaryDraftTitle(raw) {
        const text = String(raw || "").trim().toLowerCase();
        return (
            !text ||
            text === RAW_DRAFT_PLACEHOLDER_TITLE ||
            text === UNNAMED_DRAFT_TITLE ||
            text.indexOf(TEMP_DRAFT_TITLE_PREFIX) === 0
        );
    }

    function generateTemporaryDraftTitle() {
        return UNNAMED_DRAFT_TITLE;
    }

    function isValidExamTitle(raw) {
        const text = String(raw || "").trim();
        if (!text) return false;
        return EXAM_TITLE_ALLOWED_RE.test(text);
    }

    function normalizeSectionMergeKey(title) {
        const raw = String(title || "");
        const stripped = typeof raw.normalize === "function"
            ? raw.normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
            : raw;
        return stripped
            .toLowerCase()
            .replace(/[^\p{L}\p{Nd}]+/gu, " ")
            .trim()
            .replace(/\s+/g, " ");
    }

    function setCreatorTitleError(message) {
        const errEl = document.getElementById("creator-title-error");
        const titleEl = document.getElementById("creator-title");
        if (errEl) {
            errEl.textContent = message || "";
            errEl.classList.toggle("hidden", !message);
        }
        if (titleEl) {
            titleEl.classList.toggle("border-loyola", Boolean(message));
            titleEl.classList.toggle("border-neutral-300", !message);
        }
    }

    function sanitizeCreatorTitleInput(input, opts) {
        if (!input) return true;
        const raw = String(input.value || "");
        const cleaned = raw.replace(EXAM_TITLE_DISALLOWED_RE, "");
        if (cleaned !== raw) {
            const start = input.selectionStart != null ? input.selectionStart : cleaned.length;
            const cleanedBefore = raw.slice(0, start).replace(EXAM_TITLE_DISALLOWED_RE, "");
            input.value = cleaned;
            const nextPos = Math.max(0, Math.min(cleaned.length, cleanedBefore.length));
            try {
                input.setSelectionRange(nextPos, nextPos);
            } catch (_) {}
            setCreatorTitleError(EXAM_TITLE_INVALID_MSG);
            return false;
        }
        if (!opts || !opts.preserveError) {
            setCreatorTitleError("");
        }
        return true;
    }
    const DEFAULT_MEDIA_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024;
    const DEFAULT_MEDIA_CHUNK_BYTES = 8 * 1024 * 1024;
    const MEDIA_ACCEPT_ATTR =
        ".jpg,.jpeg,.jfif,.png,.webp,.gif,.bmp,.mp3,.wav,.ogg,.m4a,.aac,.mp4,.webm,.mov,.pdf,.txt," +
        "image/jpeg,image/png,image/webp,image/gif,image/bmp,audio/*,video/*,application/pdf,text/plain";
    const MEDIA_ALLOWED_EXTENSIONS = [
        ".jpg",
        ".jpeg",
        ".jfif",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".mp3",
        ".wav",
        ".ogg",
        ".m4a",
        ".aac",
        ".mp4",
        ".webm",
        ".mov",
        ".pdf",
        ".txt",
    ];
    const MEDIA_DISALLOWED_MIME_TYPES = [
        "application/javascript",
        "application/x-httpd-php",
        "application/x-javascript",
        "application/x-msdownload",
        "application/x-sh",
        "image/svg+xml",
        "text/html",
        "text/javascript",
    ];
    const FEEDBACK_AUTO_DISMISS_MS = 5000;
    const state = {
        generated: 0,
        simulationSubmitted: null,
        editingExamId: null,
        loadedExistingExamId: null,
        draftToken: "",
        editingLinkToken: "",
        editingOriginalDate: "",
        tempTitle: "",
        addMenuTargetSection: null,
        autosaveTimer: null,
        feedbackTimer: null,
        autosaving: false,
        inFlightAutosavePromise: null,
        savingExplicit: false,
        dirty: false,
        hasUserModifiedSinceLoad: false,
        suppressDirty: false,
        allowLeaveBypass: false,
        historyGuardArmed: false,
        leaveModalOpen: false,
        leaveModalBusy: false,
        pendingLeaveAction: null,
        lastServerSavedSig: "",
        lastUnloadSaveAt: 0,
        lastUnloadSaveSig: "",
        activeUploads: 0,
    };

    let root = null;
    let sectionsContainer = null;
    let feedback = null;
    let autosaveBadge = null;
    let addMenu = null;
    let totalQuestions = null;
    let totalPoints = null;
    let totalPointsCard = null;
    let publishBtn = null;
    let publishHint = null;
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
        const base = SECTION_HINTS[type] || "Tema del Docente";
        if (!sectionsContainer) {
            return base;
        }
        const existingKeys = new Set();
        sectionsContainer.querySelectorAll("[data-section-title]").forEach(function (input) {
            const key = normalizeSectionMergeKey(input.value);
            if (key) existingKeys.add(key);
        });
        if (!existingKeys.has(normalizeSectionMergeKey(base))) {
            return base;
        }
        let suffix = 2;
        while (existingKeys.has(normalizeSectionMergeKey(base + " " + suffix))) {
            suffix += 1;
        }
        return base + " " + suffix;
    }

    function reindexSectionQuestionLabels(section) {
        if (!section) return;
        section.querySelectorAll("[data-question]").forEach(function (card, idx) {
            const labelEl = card.querySelector("[data-question-ordinal-label]");
            if (labelEl) {
                labelEl.textContent = questionOrdinalLabel(idx);
            }
        });
    }

    function mergeDuplicateSectionsInDom(opts) {
        if (!sectionsContainer) return 0;
        const announce = Boolean(opts && opts.announce);
        const sections = Array.prototype.slice.call(
            sectionsContainer.querySelectorAll("[data-section]")
        );
        const seenByKey = new Map();
        const mergedTitles = [];
        let mergedCount = 0;

        sections.forEach(function (section) {
            const titleEl = section.querySelector("[data-section-title]");
            const titleText = titleEl ? titleEl.value.trim() : "";
            const key = normalizeSectionMergeKey(titleText);
            if (!key) {
                return;
            }
            if (!seenByKey.has(key)) {
                seenByKey.set(key, section);
                return;
            }
            const target = seenByKey.get(key);
            const targetQuestionList = target.querySelector("[data-question-list]");
            if (targetQuestionList) {
                Array.prototype.slice
                    .call(section.querySelectorAll("[data-question]"))
                    .forEach(function (card) {
                        targetQuestionList.appendChild(card);
                    });
            }
            const dupMediaRows = Array.prototype.slice.call(
                section.querySelectorAll("[data-section-media-row]")
            );
            if (dupMediaRows.length) {
                let targetMediaList = target.querySelector("[data-section-media-list]");
                if (!targetMediaList) {
                    const targetBody = target.querySelector("[data-section-body]");
                    if (targetBody) {
                        const mediaBox = elementFromHtml(sectionMediaMarkup());
                        targetBody.insertBefore(mediaBox, targetBody.firstChild);
                        targetMediaList = target.querySelector("[data-section-media-list]");
                    }
                }
                if (targetMediaList) {
                    dupMediaRows.forEach(function (row) {
                        targetMediaList.appendChild(row);
                    });
                }
            }
            const targetTitleEl = target.querySelector("[data-section-title]");
            const primaryName = (targetTitleEl && targetTitleEl.value.trim()) || titleText;
            if (mergedTitles.indexOf(primaryName) < 0) {
                mergedTitles.push(primaryName);
            }
            section.remove();
            reindexSectionQuestionLabels(target);
            mergedCount += 1;
        });

        if (mergedCount > 0) {
            updateTotals();
            syncStudentMeta();
            syncPublishButtonState();
            if (announce) {
                const targetLabel = mergedTitles.length === 1
                    ? "«" + mergedTitles[0] + "»"
                    : mergedTitles.map(function (t) { return "«" + t + "»"; }).join(", ");
                showFeedback(
                    "Se detectaron secciones con nombres similares y se unificaron sus preguntas en " + targetLabel + ".",
                    "info"
                );
            }
        }
        return mergedCount;
    }

    function mergeSectionSpecsForPayload(rawSections) {
        const merged = [];
        const byKey = new Map();
        (rawSections || []).forEach(function (sec) {
            const key = normalizeSectionMergeKey(sec.title);
            if (key && byKey.has(key)) {
                const target = byKey.get(key);
                target.media = (target.media || []).concat(sec.media || []);
                target.questions = (target.questions || []).concat(sec.questions || []);
                return;
            }
            const copy = {
                title: sec.title,
                type: sec.type,
                media: (sec.media || []).slice(),
                questions: (sec.questions || []).slice(),
            };
            if (key) {
                byKey.set(key, copy);
            }
            merged.push(copy);
        });
        return merged;
    }

    function isMultimediaSection(section) {
        if (!section) return false;
        const mode = (section.getAttribute("data-section-mode") || "").trim().toLowerCase();
        if (mode === "multimedia") return true;
        const secType = (section.getAttribute("data-section-type") || "").trim().toLowerCase();
        if (secType === "multimedia") return true;
        return Boolean(section.querySelector("[data-section-media-list]"));
    }

    function getSectionInitialQuestionType(section) {
        if (!section || isMultimediaSection(section)) {
            return null;
        }
        const initial = (
            section.getAttribute("data-initial-question-type") ||
            section.getAttribute("data-section-type") ||
            ""
        )
            .trim()
            .toLowerCase();
        if (initial && initial !== "multimedia" && LABELS[initial]) {
            return initial;
        }
        const firstCard = section.querySelector("[data-question]");
        const firstType = firstCard
            ? (firstCard.getAttribute("data-item-type") || "").trim().toLowerCase()
            : "";
        if (firstType && firstType !== "multimedia" && LABELS[firstType]) {
            return firstType;
        }
        return "simple";
    }

    function parsePointsValue(raw) {
        if (raw === null || raw === undefined) return NaN;
        const cleaned = String(raw).trim().replace(",", ".");
        if (!cleaned) return NaN;
        const num = Number(cleaned);
        return Number.isFinite(num) ? num : NaN;
    }

    function roundHalfUp2(value) {
        const n = Number(value) || 0;
        if (!Number.isFinite(n) || n <= 0) return 0;
        return Math.floor(n * 100 + 0.5 + 1e-9) / 100;
    }

    function toCents(value) {
        const n = Number(value);
        if (!Number.isFinite(n) || n <= 0) return 0;
        return Math.floor(n * 100 + 0.5 + 1e-9);
    }

    function fromCents(cents) {
        const safe = Math.max(0, Math.round(Number(cents) || 0));
        return safe / 100;
    }

    function formatNumber(value) {
        return roundHalfUp2(value).toFixed(2).replace(".", ",");
    }

    function formatCents(cents) {
        return fromCents(cents).toFixed(2).replace(".", ",");
    }

    function formatSpanishCompact(value) {
        return formatNumber(value);
    }

    function isAllowedThresholdScore(value) {
        const cents = toCents(value);
        return ALLOWED_MAX_SCORES.some(function (t) {
            return t * 100 === cents;
        });
    }

    function normalizeThresholdScore(raw) {
        const parsed = parsePointsValue(raw);
        if (Number.isNaN(parsed) || parsed <= 0) {
            return DEFAULT_MAX_SCORE;
        }
        const cents = toCents(parsed);
        for (let i = 0; i < ALLOWED_MAX_SCORES.length; i += 1) {
            if (ALLOWED_MAX_SCORES[i] * 100 === cents) {
                return ALLOWED_MAX_SCORES[i];
            }
        }
        let nearest = DEFAULT_MAX_SCORE;
        let bestDiff = Infinity;
        ALLOWED_MAX_SCORES.forEach(function (t) {
            const diff = Math.abs(t * 100 - cents);
            if (diff < bestDiff || (diff === bestDiff && t > nearest)) {
                bestDiff = diff;
                nearest = t;
            }
        });
        return nearest;
    }

    function isValidHalfStepCents(cents) {
        if (!Number.isFinite(cents) || cents < 0) return false;
        return Math.round(cents) % POINT_STEP_CENTS === 0;
    }

    function snapCentsToHalfStep(cents, options) {
        const opts = options || {};
        const allowZero = Boolean(opts.allowZero);
        const minCents = allowZero ? 0 : MIN_POINTS_CENTS;
        const rawMax = typeof opts.maxCents === "number" ? opts.maxCents : toCents(MAX_TARGET_SCORE);
        const maxCents = Math.floor(Math.max(0, rawMax) / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        if (maxCents < minCents) {
            return allowZero ? 0 : maxCents;
        }
        const raw = Math.max(0, Math.round(Number(cents) || 0));
        let snapped = Math.round(raw / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        if (snapped < minCents) snapped = minCents;
        if (snapped > maxCents) snapped = maxCents;
        return snapped;
    }

    function allocateCentsProportionally(weightsCents, targetCents) {
        const count = weightsCents.length;
        if (count === 0) return [];
        const targetUnits = Math.floor(Math.max(0, Math.round(Number(targetCents) || 0)) / POINT_STEP_CENTS);
        if (count === 1) return [targetUnits * POINT_STEP_CENTS];

        const cleanWeights = weightsCents.map(function (w) {
            return Math.max(0, Math.round(Number(w) || 0));
        });
        const totalWeight = cleanWeights.reduce(function (acc, w) { return acc + w; }, 0);
        const allocatedUnits = new Array(count).fill(0);
        let running = 0;

        for (let i = 0; i < count - 1; i += 1) {
            const rawShare = totalWeight > 0
                ? (targetUnits * cleanWeights[i]) / totalWeight
                : (targetUnits / count);
            const share = Math.max(0, Math.min(Math.round(rawShare), targetUnits - running));
            allocatedUnits[i] = share;
            running += share;
        }
        allocatedUnits[count - 1] = Math.max(0, targetUnits - running);
        return allocatedUnits.map(function (u) { return u * POINT_STEP_CENTS; });
    }

    function syncThresholdSelectorUI(thresholdValue) {
        const threshold = normalizeThresholdScore(thresholdValue);
        const field = document.getElementById("creator-max-score");
        if (field) {
            field.value = formatNumber(threshold);
        }
        const container = document.getElementById("creator-max-score-options");
        if (container) {
            container.querySelectorAll("[data-max-score-option]").forEach(function (btn) {
                const btnVal = normalizeThresholdScore(btn.getAttribute("data-max-score-option"));
                const selected = btnVal === threshold;
                btn.setAttribute("aria-checked", selected ? "true" : "false");
                btn.classList.toggle("is-selected", selected);
                btn.classList.toggle("bg-charcoal", selected);
                btn.classList.toggle("border-charcoal", selected);
                btn.classList.toggle("text-white", selected);
                btn.classList.toggle("bg-white", !selected);
                btn.classList.toggle("border-neutral-300", !selected);
                btn.classList.toggle("text-neutral-700", !selected);
            });
        }
        setCreatorMaxScoreError("");
        return threshold;
    }

    function sanitizeDecimalPointsInput(input, maxLimit, isBlur, options) {
        if (!input) return NaN;
        const allowZero = Boolean(options && options.allowZero);
        const maxCents = Math.floor(Math.max(0, toCents(maxLimit)) / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        const raw = String(input.value || "");
        let text = raw.replace(/\./g, ",").replace(/[^0-9,]/g, "");
        const firstComma = text.indexOf(",");
        let intPart = firstComma >= 0 ? text.slice(0, firstComma) : text;
        let decPart = firstComma >= 0 ? text.slice(firstComma + 1).replace(/,/g, "") : "";
        intPart = intPart.slice(0, 3);
        decPart = decPart.slice(0, 2);
        if (firstComma === 0 && !intPart) intPart = "0";
        let nextVal = firstComma >= 0 ? (intPart + "," + decPart) : intPart;
        if (isBlur && nextVal.endsWith(",")) {
            nextVal = nextVal.slice(0, -1);
        }
        let parsed = parsePointsValue(nextVal);
        const invalidDecimalTyping =
            firstComma >= 0 &&
            (
                (decPart.length === 1 && decPart !== "0" && decPart !== "5") ||
                (decPart.length === 2 && decPart !== "00" && decPart !== "50")
            );
        if (!Number.isNaN(parsed) && maxLimit >= 0 && toCents(parsed) > maxCents) {
            parsed = fromCents(maxCents);
            nextVal = formatCents(maxCents);
        } else if (isBlur) {
            if (!nextVal.trim() || Number.isNaN(parsed) || parsed < 0) {
                const fallbackCents = allowZero ? 0 : Math.min(maxCents, MIN_POINTS_CENTS);
                parsed = fromCents(fallbackCents);
                nextVal = formatCents(fallbackCents);
            } else {
                const snappedCents = snapCentsToHalfStep(toCents(parsed), {
                    allowZero: allowZero,
                    maxCents: maxCents,
                });
                parsed = fromCents(snappedCents);
                nextVal = formatCents(snappedCents);
            }
        } else if (invalidDecimalTyping && !Number.isNaN(parsed)) {
            const snappedTypingCents = snapCentsToHalfStep(toCents(parsed), {
                allowZero: allowZero,
                maxCents: maxCents,
            });
            parsed = fromCents(snappedTypingCents);
            nextVal = formatCents(snappedTypingCents);
        }
        if (input.value !== nextVal) {
            input.value = nextVal;
        }
        return parsed;
    }

    function getTargetMaxScore() {
        const field = document.getElementById("creator-max-score");
        if (!field) return DEFAULT_MAX_SCORE;
        const raw = String(field.value || "").trim();
        if (!raw) return DEFAULT_MAX_SCORE;
        return normalizeThresholdScore(raw);
    }

    function isCardPointsManual(card) {
        return Boolean(card && card.getAttribute("data-points-manual") === "true");
    }

    function setCardPointsManual(card, manual) {
        if (!card) return;
        const flag = Boolean(manual);
        card.setAttribute("data-points-manual", flag ? "true" : "false");
        card.classList.toggle("creator-points-manual", flag);
        const pill = card.querySelector("[data-points-pill]");
        if (pill) {
            pill.classList.toggle("creator-points-manual", flag);
        }
    }

    function setCardPointsCents(card, cents) {
        if (!card) return;
        const safeCents = Math.max(0, Math.round(Number(cents) || 0));
        const input = card.querySelector("[data-points]");
        if (input) {
            input.value = formatCents(safeCents);
        }
        if (safeCents >= MIN_POINTS_CENTS) {
            card.dataset.lastValidPointsCents = String(safeCents);
            card.classList.remove("creator-question-zero-alert");
        }
    }

    function getCardPointsCents(card) {
        if (!card) return 0;
        const input = card.querySelector("[data-points]");
        const parsed = input ? parsePointsValue(input.value) : NaN;
        return Number.isNaN(parsed) ? 0 : toCents(parsed);
    }

    function getMaxAllowedCentsForCard(editedCard) {
        const targetCents = toCents(getTargetMaxScore());
        if (!root) return targetCents;
        let otherManualTotal = 0;
        root.querySelectorAll("[data-question]").forEach(function (card) {
            if (card === editedCard || !isCardPointsManual(card)) return;
            otherManualTotal += getCardPointsCents(card);
        });
        return Math.max(0, targetCents - otherManualTotal);
    }

    function distributeEvenCents(count, poolCents) {
        const n = Math.max(0, Math.floor(Number(count) || 0));
        if (n === 0) return [];
        const totalUnits = Math.floor(Math.max(0, Math.round(Number(poolCents) || 0)) / POINT_STEP_CENTS);
        if (totalUnits <= 0) {
            return new Array(n).fill(0);
        }
        if (totalUnits < n) {
            const result = new Array(n).fill(0);
            for (let i = 0; i < totalUnits; i += 1) {
                result[i] = POINT_STEP_CENTS;
            }
            return result;
        }
        const baseUnits = Math.floor(totalUnits / n);
        const remUnits = totalUnits - baseUnits * n;
        const result = new Array(n);
        for (let i = 0; i < n; i += 1) {
            result[i] = (baseUnits + (i < remUnits ? 1 : 0)) * POINT_STEP_CENTS;
        }
        return result;
    }

    function allocateWithMinFloor(weightsCents, targetCents) {
        const n = weightsCents.length;
        if (n === 0) return [];
        const cleanTarget = Math.floor(Math.max(0, Math.round(Number(targetCents) || 0)) / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        if (cleanTarget < n * MIN_POINTS_CENTS) {
            return distributeEvenCents(n, cleanTarget);
        }
        const rawAlloc = allocateCentsProportionally(weightsCents, cleanTarget);
        let deficit = 0;
        for (let i = 0; i < n; i += 1) {
            if (rawAlloc[i] < MIN_POINTS_CENTS) {
                deficit += MIN_POINTS_CENTS - rawAlloc[i];
                rawAlloc[i] = MIN_POINTS_CENTS;
            }
        }
        if (deficit > 0) {
            const indices = rawAlloc
                .map(function (v, idx) { return { v: v, idx: idx }; })
                .sort(function (a, b) { return b.v - a.v; });
            for (let k = 0; k < indices.length && deficit > 0; k += 1) {
                const idx = indices[k].idx;
                const spare = rawAlloc[idx] - MIN_POINTS_CENTS;
                if (spare > 0) {
                    const take = Math.min(spare, deficit);
                    rawAlloc[idx] -= take;
                    deficit -= take;
                }
            }
        }
        return rawAlloc;
    }

    function findFirstZeroPointQuestionCard() {
        if (!root) return null;
        const cards = Array.prototype.slice.call(root.querySelectorAll("[data-question]"));
        for (let i = 0; i < cards.length; i += 1) {
            const card = cards[i];
            const input = card.querySelector("[data-points]");
            const parsed = input ? parsePointsValue(input.value) : NaN;
            if (Number.isNaN(parsed) || toCents(parsed) < MIN_POINTS_CENTS) {
                return card;
            }
        }
        return null;
    }

    function clearZeroPointCardHighlights() {
        if (!root) return;
        root.querySelectorAll(".creator-question-zero-alert").forEach(function (el) {
            el.classList.remove("creator-question-zero-alert");
        });
    }

    function focusZeroPointQuestionCard(card) {
        if (!card) return;
        clearZeroPointCardHighlights();

        const parentSection = card.closest("[data-section]");
        if (parentSection) {
            const secBody = parentSection.querySelector("[data-section-body]");
            if (secBody && secBody.classList.contains("collapsed-body")) {
                secBody.classList.remove("collapsed-body");
                const secToggle = parentSection.querySelector('[data-action="toggle-section-collapse"] [data-toggle-icon]');
                if (secToggle) {
                    secToggle.classList.remove("fa-chevron-right");
                    secToggle.classList.add("fa-chevron-down");
                }
            }
        }
        const qBody = card.querySelector("[data-question-body]");
        if (qBody && qBody.classList.contains("collapsed-body")) {
            qBody.classList.remove("collapsed-body");
            const qToggle = card.querySelector('[data-action="toggle-question-collapse"] [data-toggle-icon]');
            if (qToggle) {
                qToggle.classList.remove("fa-chevron-right");
                qToggle.classList.add("fa-chevron-down");
            }
        }

        card.classList.add("creator-question-zero-alert");
        const pill = card.querySelector("[data-points-pill]");
        if (pill) {
            pill.classList.add("creator-points-invalid");
        }
        if (typeof card.scrollIntoView === "function") {
            card.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        const input = card.querySelector("[data-points]");
        if (input) {
            const focusInput = function () {
                try {
                    input.focus({ preventScroll: true });
                } catch (_) {
                    try { input.focus(); } catch (__) {}
                }
                try { input.select(); } catch (_) {}
            };
            window.requestAnimationFrame(focusInput);
            window.setTimeout(focusInput, 160);
        }
    }

    function syncSectionPointsDisplays(skipSectionInput) {
        if (!root) return;
        root.querySelectorAll("[data-section]").forEach(function (sec) {
            const secInput = sec.querySelector("[data-section-points]");
            const secPill = sec.querySelector("[data-section-points-pill]");
            const cards = Array.prototype.slice.call(sec.querySelectorAll("[data-question]"));
            const secCents = cards.reduce(function (acc, c) {
                return acc + getCardPointsCents(c);
            }, 0);
            if (secInput) {
                const disabled = cards.length === 0;
                secInput.disabled = disabled;
                sec.querySelectorAll('[data-action="section-points-up"], [data-action="section-points-down"]').forEach(function (btn) {
                    btn.disabled = disabled;
                    btn.classList.toggle("opacity-40", disabled);
                    btn.classList.toggle("cursor-not-allowed", disabled);
                });
                if (secPill) {
                    secPill.classList.toggle("opacity-60", disabled);
                }
                if (!skipSectionInput || secInput !== skipSectionInput) {
                    secInput.value = formatCents(secCents);
                }
            }
        });
    }

    function rebalanceAllToExamMax(options) {
        if (!root) return;
        const opts = options || {};
        const targetCents = toCents(getTargetMaxScore());
        const allCards = Array.prototype.slice.call(root.querySelectorAll("[data-question]"));
        if (!allCards.length) {
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }

        if (opts.newlyAddedCard && allCards.indexOf(opts.newlyAddedCard) >= 0) {
            setCardPointsManual(opts.newlyAddedCard, false);
            const manualCards = allCards.filter(isCardPointsManual);
            const autoCards = allCards.filter(function (c) { return !isCardPointsManual(c); });
            const manualTotal = manualCards.reduce(function (acc, c) { return acc + getCardPointsCents(c); }, 0);
            const remainingPool = Math.max(0, targetCents - manualTotal);
            if (remainingPool === 0) {
                // Max scale budget already allocated to interacted questions -> initialize new untouched question at 0,00
                setCardPointsCents(opts.newlyAddedCard, 0);
            } else {
                const alloc = distributeEvenCents(autoCards.length, remainingPool);
                autoCards.forEach(function (c, idx) {
                    setCardPointsCents(c, alloc[idx]);
                });
            }
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }

        const manualCards = allCards.filter(isCardPointsManual);
        const autoCards = allCards.filter(function (c) { return !isCardPointsManual(c); });
        const manualTotal = manualCards.reduce(function (acc, c) { return acc + getCardPointsCents(c); }, 0);

        if (manualCards.length > 0 && !opts.ignoreManual) {
            if (manualTotal > targetCents) {
                // Scale ceiling lowered below locked sum -> proportionally fit manual cards within ceiling
                const fitted = allocateWithMinFloor(manualCards.map(getCardPointsCents), targetCents);
                manualCards.forEach(function (c, idx) {
                    setCardPointsCents(c, fitted[idx]);
                });
                autoCards.forEach(function (c) {
                    setCardPointsCents(c, 0);
                });
            } else if (autoCards.length > 0) {
                const remainingPool = Math.max(0, targetCents - manualTotal);
                const alloc = distributeEvenCents(autoCards.length, remainingPool);
                autoCards.forEach(function (c, idx) {
                    setCardPointsCents(c, alloc[idx]);
                });
            }
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }

        const evenAlloc = distributeEvenCents(allCards.length, targetCents);
        allCards.forEach(function (c, idx) {
            setCardPointsCents(c, evenAlloc[idx]);
        });
        syncSectionPointsDisplays();
        updateTotals();
    }

    function rebalanceAfterQuestionDelete() {
        if (!root) return;
        const targetCents = toCents(getTargetMaxScore());
        const allCards = Array.prototype.slice.call(root.querySelectorAll("[data-question]"));
        if (!allCards.length) {
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }
        const manualCards = allCards.filter(isCardPointsManual);
        const autoCards = allCards.filter(function (c) { return !isCardPointsManual(c); });
        const manualTotal = manualCards.reduce(function (acc, c) { return acc + getCardPointsCents(c); }, 0);

        if (autoCards.length > 0) {
            if (manualTotal > targetCents) {
                const fitted = allocateWithMinFloor(manualCards.map(getCardPointsCents), targetCents);
                manualCards.forEach(function (c, idx) {
                    setCardPointsCents(c, fitted[idx]);
                });
                autoCards.forEach(function (c) {
                    setCardPointsCents(c, 0);
                });
            } else {
                const remainingPool = Math.max(0, targetCents - manualTotal);
                const alloc = distributeEvenCents(autoCards.length, remainingPool);
                autoCards.forEach(function (c, idx) {
                    setCardPointsCents(c, alloc[idx]);
                });
            }
        } else {
            // All remaining questions were interacted -> redistribute freed budget proportionally across them
            const redistributed = allocateWithMinFloor(manualCards.map(getCardPointsCents), targetCents);
            manualCards.forEach(function (c, idx) {
                setCardPointsCents(c, redistributed[idx]);
            });
        }
        syncSectionPointsDisplays();
        updateTotals();
    }

    function rebalanceAfterQuestionEdit(editedCard, desiredValue, isBlur) {
        if (!root || !editedCard) return;
        const targetCents = toCents(getTargetMaxScore());
        const allCards = Array.prototype.slice.call(root.querySelectorAll("[data-question]"));
        if (!allCards.length) return;

        const input = editedCard.querySelector("[data-points]");
        const otherManualCards = allCards.filter(function (c) {
            return c !== editedCard && isCardPointsManual(c);
        });
        const otherAutoCards = allCards.filter(function (c) {
            return c !== editedCard && !isCardPointsManual(c);
        });
        const otherManualTotal = otherManualCards.reduce(function (acc, c) {
            return acc + getCardPointsCents(c);
        }, 0);
        const maxAllowedCents = Math.max(0, targetCents - otherManualTotal);

        if (maxAllowedCents < MIN_POINTS_CENTS) {
            // Remaining budget is 0 because other interacted questions already consume the exam scale
            if (input) {
                input.value = formatCents(0);
            }
            setCardPointsManual(editedCard, false);
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }

        const rawStr = input ? String(input.value || "").trim() : "";
        const rawCents = Number.isNaN(desiredValue) ? 0 : toCents(desiredValue);

        if (!isBlur) {
            // Allow transient typing ("", "0", "0,", "0,0") so educator can type "0,50" without fighting the cursor,
            // while strictly blocking manual "0,00" and strictly clamping over-cap inputs on the client.
            if (rawStr === "" || /^0,?$/.test(rawStr) || /^0,0$/.test(rawStr)) {
                syncSectionPointsDisplays();
                updateTotals();
                return;
            }
            if (/^0+,00$/.test(rawStr) || rawCents < MIN_POINTS_CENTS) {
                const floorCents = Math.min(maxAllowedCents, MIN_POINTS_CENTS);
                if (input) input.value = formatCents(floorCents);
                setCardPointsManual(editedCard, true);
                editedCard.dataset.lastValidPointsCents = String(floorCents);
                editedCard.classList.remove("creator-question-zero-alert");
                if (otherAutoCards.length > 0) {
                    const allocFloor = distributeEvenCents(otherAutoCards.length, Math.max(0, targetCents - otherManualTotal - floorCents));
                    otherAutoCards.forEach(function (c, idx) { setCardPointsCents(c, allocFloor[idx]); });
                }
                syncSectionPointsDisplays();
                updateTotals();
                return;
            }
            const clampedTypingCents = Math.min(maxAllowedCents, rawCents);
            if (input && rawCents > maxAllowedCents) {
                input.value = formatCents(clampedTypingCents);
            }
            setCardPointsManual(editedCard, true);
            editedCard.dataset.lastValidPointsCents = String(clampedTypingCents);
            editedCard.classList.remove("creator-question-zero-alert");
            if (otherAutoCards.length > 0) {
                const remTyping = Math.max(0, targetCents - otherManualTotal - clampedTypingCents);
                const allocTyping = distributeEvenCents(otherAutoCards.length, remTyping);
                otherAutoCards.forEach(function (c, idx) {
                    setCardPointsCents(c, allocTyping[idx]);
                });
            }
            syncSectionPointsDisplays();
            updateTotals();
            return;
        }

        // Blur / Change / +/- step: educator can NEVER manually leave 0,00 or non-0,50 decimals
        const maxSnappedCents = Math.floor(maxAllowedCents / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        let finalCents = Number.isNaN(desiredValue)
            ? Math.min(maxSnappedCents, MIN_POINTS_CENTS)
            : snapCentsToHalfStep(rawCents, { allowZero: false, maxCents: maxSnappedCents });
        setCardPointsManual(editedCard, true);
        setCardPointsCents(editedCard, finalCents);

        if (otherAutoCards.length > 0) {
            const remainingForAuto = Math.max(0, targetCents - otherManualTotal - finalCents);
            const otherAlloc = distributeEvenCents(otherAutoCards.length, remainingForAuto);
            otherAutoCards.forEach(function (c, idx) {
                setCardPointsCents(c, otherAlloc[idx]);
            });
        }
        syncSectionPointsDisplays();
        updateTotals();
    }

    function rebalanceAfterSectionEdit(editedSection, desiredValue, isBlur) {
        if (!root || !editedSection) return;
        const targetCents = toCents(getTargetMaxScore());
        const editedCards = Array.prototype.slice.call(editedSection.querySelectorAll("[data-question]"));
        const secInput = editedSection.querySelector("[data-section-points]");
        if (!editedCards.length) {
            if (secInput) secInput.value = formatCents(0);
            updateTotals();
            return;
        }

        const otherCards = Array.prototype.slice
            .call(root.querySelectorAll("[data-question]"))
            .filter(function (c) { return !editedSection.contains(c); });
        const otherManualCards = otherCards.filter(isCardPointsManual);
        const otherAutoCards = otherCards.filter(function (c) { return !isCardPointsManual(c); });
        const otherManualTotal = otherManualCards.reduce(function (acc, c) { return acc + getCardPointsCents(c); }, 0);
        const maxAllowedSecCents = Math.max(0, targetCents - otherManualTotal);

        const rawCents = Number.isNaN(desiredValue) ? 0 : toCents(desiredValue);
        const maxSnappedSecCents = Math.floor(maxAllowedSecCents / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        let clampedSecCents = isBlur
            ? snapCentsToHalfStep(rawCents, { allowZero: true, maxCents: maxSnappedSecCents })
            : Math.max(0, Math.min(maxSnappedSecCents, rawCents));
        if (isBlur && maxSnappedSecCents >= MIN_POINTS_CENTS && clampedSecCents < MIN_POINTS_CENTS) {
            clampedSecCents = Math.min(maxSnappedSecCents, editedCards.length * MIN_POINTS_CENTS);
        }
        if (secInput && (isBlur || rawCents > maxAllowedSecCents)) {
            secInput.value = formatCents(clampedSecCents);
        }

        const editedQAlloc = allocateWithMinFloor(editedCards.map(getCardPointsCents), clampedSecCents);
        editedCards.forEach(function (c, idx) {
            setCardPointsCents(c, editedQAlloc[idx]);
            if (editedQAlloc[idx] >= MIN_POINTS_CENTS) {
                setCardPointsManual(c, true);
            }
        });

        if (otherAutoCards.length > 0) {
            const remainingForAuto = Math.max(0, targetCents - otherManualTotal - clampedSecCents);
            const autoAlloc = distributeEvenCents(otherAutoCards.length, remainingForAuto);
            otherAutoCards.forEach(function (c, idx) {
                setCardPointsCents(c, autoAlloc[idx]);
            });
        }

        syncSectionPointsDisplays(isBlur ? null : secInput);
        updateTotals();
    }

    function setExamMaxScoreThreshold(newThreshold, options) {
        const opts = options || {};
        const resolved = syncThresholdSelectorUI(newThreshold);
        rebalanceAllToExamMax();
        syncStudentMeta();
        if (!opts.silent && !state.suppressDirty) {
            markDirtyAndPersist();
        }
        return resolved;
    }

    function setCreatorMaxScoreError(message) {
        const errEl = document.getElementById("creator-max-score-error");
        const field = document.getElementById("creator-max-score");
        if (errEl) {
            errEl.textContent = message || "";
            errEl.classList.toggle("hidden", !message);
        }
        if (field) {
            field.classList.toggle("border-loyola", Boolean(message));
            field.classList.toggle("border-neutral-300", !message);
        }
    }

    function getAllocatedPoints(excludeCard) {
        if (!root) return 0;
        let sum = 0;
        root.querySelectorAll("[data-question]").forEach(function (card) {
            if (excludeCard && card === excludeCard) return;
            const input = card.querySelector("[data-points]");
            const val = input ? parsePointsValue(input.value) : NaN;
            if (!Number.isNaN(val) && val >= MIN_POINTS) {
                sum += val;
            }
        });
        return roundHalfUp2(sum);
    }

    function nextDefaultQuestionPoints() {
        return 5;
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

    function getCsrfToken() {
        const fromCookie = getCookie("csrftoken");
        if (fromCookie) return fromCookie;
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta && meta.content) return meta.content;
        const hidden = document.querySelector('input[name="csrfmiddlewaretoken"]');
        return (hidden && hidden.value) || "";
    }

    function initialize() {
        root = document.getElementById("view-creator");
        if (!root || root.dataset.creatorReady === "true") {
            return;
        }
        root.dataset.creatorReady = "true";

        sectionsContainer = root.querySelector("#creator-sections");
        feedback = root.querySelector("#creator-feedback");
        autosaveBadge = root.querySelector("#creator-autosave-status");
        addMenu = root.querySelector("#creator-add-menu");
        totalQuestions = root.querySelector("#creator-total-questions");
        totalPoints = root.querySelector("#creator-total-points");
        totalPointsCard = root.querySelector("#creator-total-points-card");
        publishBtn = root.querySelector("#creator-publish-btn");
        publishHint = root.querySelector("#creator-publish-hint");
        studentTitle = root.querySelector("#student-exam-title");
        studentMeta = root.querySelector("#student-exam-meta");
        studentProgress = root.querySelector("#student-answer-progress");
        studentResult = root.querySelector("#student-simulation-result");

        enforceDateMinConstraint();
        bindEvents();

        const editDataEl = document.getElementById("creator-edit-exam-data");
        let loadedEditExam = false;
        let editExamId = null;
        if (editDataEl) {
            try {
                const editExamData = JSON.parse(editDataEl.textContent || "null");
                if (editExamData && editExamData.id) {
                    editExamId = editExamData.id;
                    const localEditSnap = readRecoverySnapshot();
                    const snapMatchesEdit = Boolean(
                        localEditSnap &&
                        localEditSnap.payload &&
                        (
                            (localEditSnap.editingExamId && String(localEditSnap.editingExamId) === String(editExamData.id)) ||
                            (editExamData.draft_token && localEditSnap.draftToken && String(localEditSnap.draftToken) === String(editExamData.draft_token))
                        )
                    );
                    if (
                        snapMatchesEdit &&
                        localEditSnap.synced !== true &&
                        (localEditSnap.editingExamId || hasMeaningfulDraftContent(localEditSnap.payload))
                    ) {
                        restoreFromParsedSnapshot(Object.assign({}, localEditSnap, {
                            editingExamId: editExamData.id,
                            draftToken: editExamData.draft_token || localEditSnap.draftToken || generateDraftToken(),
                        }));
                    } else {
                        if (
                            snapMatchesEdit &&
                            localEditSnap.payload &&
                            Array.isArray(localEditSnap.payload.sections) &&
                            Array.isArray(editExamData.sections)
                        ) {
                            editExamData.sections.forEach(function (sec, sIdx) {
                                const snapSec = localEditSnap.payload.sections[sIdx];
                                if (!snapSec || !Array.isArray(snapSec.questions) || !Array.isArray(sec.questions)) return;
                                sec.questions.forEach(function (q, qIdx) {
                                    const snapQ = snapSec.questions[qIdx];
                                    if (snapQ && snapQ.points_manual !== undefined) {
                                        q.points_manual = Boolean(snapQ.points_manual);
                                    }
                                });
                            });
                        }
                        loadExamIntoCreator(editExamData);
                    }
                    loadedEditExam = true;
                }
            } catch (_) {
                loadedEditExam = false;
            }
        }
        if (!loadedEditExam) {
            const recovered = tryRestoreRecoverySnapshot();
            if (!recovered) {
                state.suppressDirty = true;
                state.draftToken = generateDraftToken();
                syncThresholdSelectorUI(DEFAULT_MAX_SCORE);
                addSection("simple", false);
                rebalanceAllToExamMax();
                state.suppressDirty = false;
            }
        }
        updateTotals();
        syncStudentMeta();
        purgeStaleCreatorCachesAndNotices();
        bindPersistenceLifecycle();
        bindLeaveConfirmationModal();
        if (hasActiveExamCreationProgress()) {
            armCreatorHistoryGuard();
        }
        window.creatorSetAllCollapsed = setAllCollapsed;
        window.creatorLoadExam = loadExamIntoCreator;
        window.creatorResetForNew = resetCreatorForNew;
        window.creatorClearRecovery = clearRecoverySnapshot;
        window.creatorHasRecovery = hasRecoverySnapshot;
        window.creatorWriteRecovery = writeRecoverySnapshot;
        window.creatorSyncMeta = syncStudentMeta;
        window.creatorHasActiveCreationProgress = hasActiveExamCreationProgress;
        window.creatorShouldGuardReload = shouldGuardCreatorReload;
        window.creatorGuardNavigation = guardCreatorNavigation;
        window.creatorGuardReload = guardCreatorReload;
        window.creatorHandlePopstate = handleCreatorPopstate;
        window.creatorIsPopstateGuarded = function () {
            return Boolean(state.leaveModalOpen || hasActiveExamCreationProgress());
        };
        window.creatorArmHistoryGuard = armCreatorHistoryGuard;
        window.creatorSetMaxScoreThreshold = setExamMaxScoreThreshold;
        window.creatorRebalancePoints = rebalanceAllToExamMax;
        window.creatorRebalanceAfterDelete = rebalanceAfterQuestionDelete;
        window.creatorFindFirstZeroPointQuestion = findFirstZeroPointQuestionCard;
        window.creatorFocusZeroPointQuestion = focusZeroPointQuestionCard;
        window.creatorIsCardPointsManual = isCardPointsManual;
        window.creatorPurgeStaleCaches = purgeStaleCreatorCachesAndNotices;
        window.creatorGetEditingExamId = function () {
            return state.editingExamId || null;
        };
        window.creatorGetDraftToken = function () {
            return ensureDraftToken();
        };
        window.creatorCancelPendingSavesForExam = cancelPendingSavesForExam;
    }

    function getLocalTodayIso() {
        const now = new Date();
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, "0");
        const d = String(now.getDate()).padStart(2, "0");
        return y + "-" + m + "-" + d;
    }

    function getActiveTodayIso() {
        const localToday = getLocalTodayIso();
        const serverToday = (root && root.dataset.today) || "";
        if (!serverToday) return localToday;
        return serverToday > localToday ? serverToday : localToday;
    }

    function enforceDateMinConstraint() {
        const dateField = document.getElementById("creator-date");
        const activeToday = getActiveTodayIso();
        if (!dateField || !activeToday) return;
        dateField.setAttribute("min", activeToday);
        if (dateField.value && dateField.value < activeToday) {
            dateField.value = activeToday;
        }
    }

    function recoveryStorageKey() {
        const userKey = (root && root.dataset.userKey) || "anon";
        return "loyolaCreatorRecoveryDraft:" + userKey;
    }

    function generateDraftToken() {
        try {
            if (window.crypto && typeof window.crypto.randomUUID === "function") {
                return "dt_" + window.crypto.randomUUID().replace(/-/g, "");
            }
        } catch (_) {}
        const randPart = Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
        return ("dt_" + Date.now().toString(36) + "_" + randPart).slice(0, 48);
    }

    function ensureDraftToken() {
        if (!state.draftToken) {
            state.draftToken = generateDraftToken();
        }
        return state.draftToken;
    }

    function getDashboardBasePath() {
        const initEl = document.getElementById("portal-init-data");
        return (initEl && initEl.getAttribute("data-dashboard-url")) || "/docente/";
    }

    function isExamEditPath(pathname) {
        const p = String(pathname || window.location.pathname || "");
        return /^\/docente\/evaluaciones\/\d+\/editar\/?$/.test(p) || /^\/educator\/exams\/\d+\/edit\/?$/.test(p);
    }

    function matchExamEditPathId(pathname) {
        const p = String(pathname || window.location.pathname || "");
        return p.match(/^\/docente\/evaluaciones\/(\d+)\/editar\/?$/) || p.match(/^\/educator\/exams\/(\d+)\/edit\/?$/);
    }

    function getCurrentCreatorHref(explicitExamId) {
        const draftId = explicitExamId !== undefined ? explicitExamId : state.editingExamId;
        const editPathMatch = matchExamEditPathId(window.location.pathname);
        if (editPathMatch && (!draftId || String(editPathMatch[1]) === String(draftId))) {
            return window.location.pathname;
        }
        const base = getDashboardBasePath();
        return draftId
            ? (base + "?vista=creador&editar=" + encodeURIComponent(String(draftId)))
            : (base + "?vista=creador");
    }

    function syncCreatorUrlWithDraftId(examId) {
        const draftId = examId || state.editingExamId;
        if (!draftId) return;
        const onEditPath = isExamEditPath(window.location.pathname);
        if (!isCreatorViewVisible() && !onEditPath) return;
        if (!window.history || typeof window.history.replaceState !== "function") return;
        try {
            const targetHref = getCurrentCreatorHref(draftId);
            const currentPathAndSearch = window.location.pathname + window.location.search;
            if (currentPathAndSearch !== targetHref) {
                const nextState = (window.history.state && typeof window.history.state === "object")
                    ? Object.assign({}, window.history.state, { educatorView: "creator", editingExamId: draftId })
                    : { educatorView: "creator", editingExamId: draftId };
                window.history.replaceState(nextState, "", targetHref);
                if (typeof window.portalPushNavUrl === "function") {
                    window.portalPushNavUrl(targetHref, true);
                }
            }
        } catch (_) {
            /* history API may be restricted */
        }
    }

    function computeDraftPayloadSignature(payload) {
        if (!payload || typeof payload !== "object") return "";
        try {
            const stable = {
                exam_id: payload.exam_id || null,
                title: String(payload.title || "").trim(),
                subject: String(payload.subject || "").trim(),
                grade: String(payload.grade || "").trim(),
                section: String(payload.section || "").trim(),
                date: String(payload.date || "").trim(),
                duration: Number(payload.duration) || 45,
                max_score: Number(payload.max_score) || DEFAULT_MAX_SCORE,
                allow_late: Boolean(payload.allow_late),
                sections: Array.isArray(payload.sections) ? payload.sections : [],
            };
            return JSON.stringify(stable);
        } catch (_) {
            return "";
        }
    }

    function setAutosaveStatus(text, tone) {
        if (!autosaveBadge) return;
        autosaveBadge.textContent = text;
        autosaveBadge.className = "text-[10px] font-bold px-2 py-0.5 rounded-full whitespace-nowrap border " + (
            tone === "error"
                ? "loyola-institutional-pill loyola-status-pill-pending bg-loyola border-loyola text-white"
                : tone === "saved"
                    ? "loyola-success-pill bg-[#14532d] border-[#0f3f22] text-white"
                    : "bg-neutral-100 border-neutral-200 text-neutral-600"
        );
    }

    function hasMeaningfulDraftContent(payload) {
        if (!payload) return false;
        if ((payload.title || "").trim()) return true;
        if ((payload.grade || "").trim() || (payload.section || "").trim()) return true;
        if (payload.date && payload.date !== getActiveTodayIso()) return true;
        if (payload.duration && Number(payload.duration) !== 45) return true;
        if (payload.max_score && Math.abs(Number(payload.max_score) - DEFAULT_MAX_SCORE) > 0.001) return true;
        const secs = Array.isArray(payload.sections) ? payload.sections : [];
        if (secs.length > 1) return true;
        return secs.some(function (sec) {
            const secTitle = (sec.title || "").trim();
            if (secTitle && secTitle !== "Tema del Docente" && secTitle !== "Recursos y preguntas") return true;
            if (sec.type && sec.type !== "simple") return true;
            if ((sec.media || []).length > 0) return true;
            const qs = Array.isArray(sec.questions) ? sec.questions : [];
            if (qs.length > 1) return true;
            return qs.some(function (q) {
                if ((q.prompt || "").trim()) return true;
                if (typeof q.answer === "string" && q.answer.trim()) return true;
                if (q.media && (q.media.url || q.media.file_path)) return true;
                if (q.points !== undefined && Math.abs(Number(q.points) - 5) > 0.001) return true;
                if ((q.options || []).some(function (o) { return (o.text || "").trim(); })) return true;
                if ((q.pairs || []).some(function (p) { return (p.left || "").trim() || (p.right || "").trim(); })) return true;
                return false;
            });
        });
    }

    function readRecoverySnapshot() {
        try {
            const raw = window.localStorage.getItem(recoveryStorageKey());
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            if (!parsed || !parsed.payload) return null;
            return parsed;
        } catch (_) {
            return null;
        }
    }

    function hasRecoverySnapshot() {
        const parsed = readRecoverySnapshot();
        return Boolean(
            parsed &&
            parsed.payload &&
            (parsed.editingExamId || hasMeaningfulDraftContent(parsed.payload))
        );
    }

    function ensureTempTitleOnPayload(payload, assignTempTitle) {
        if (!payload) return payload;
        const currentTitle = String(payload.title || "").trim();
        if (currentTitle && !isTemporaryDraftTitle(currentTitle)) {
            state.tempTitle = "";
            payload.is_temp_title = false;
            return payload;
        }
        if (assignTempTitle) {
            state.tempTitle = UNNAMED_DRAFT_TITLE;
            payload.title = UNNAMED_DRAFT_TITLE;
            payload.is_temp_title = true;
            payload.use_unnamed_title = true;
        } else if (currentTitle) {
            payload.is_temp_title = true;
        }
        return payload;
    }

    function recordUnnamedDraftNotice(mode, examId) {
        try {
            window.sessionStorage.setItem(
                UNNAMED_DRAFT_NOTICE_KEY,
                JSON.stringify({
                    title: UNNAMED_DRAFT_TITLE,
                    mode: mode || "leave",
                    examId: examId || state.editingExamId || null,
                    savedAt: Date.now(),
                })
            );
        } catch (_) {
            /* sessionStorage may be restricted */
        }
    }

    function purgeStaleCreatorCachesAndNotices() {
        LEGACY_RELOAD_NOTICE_KEYS.forEach(function (legacyKey) {
            try {
                window.sessionStorage.removeItem(legacyKey);
            } catch (_) {}
            try {
                window.localStorage.removeItem(legacyKey);
            } catch (_) {}
        });
        try {
            const rawRecovery = window.localStorage.getItem(recoveryStorageKey());
            if (rawRecovery) {
                const parsedRecovery = JSON.parse(rawRecovery);
                if (!parsedRecovery || typeof parsedRecovery !== "object" || !parsedRecovery.payload) {
                    window.localStorage.removeItem(recoveryStorageKey());
                }
            }
        } catch (_) {
            try { window.localStorage.removeItem(recoveryStorageKey()); } catch (__) {}
        }
        try {
            const storedVersion = window.localStorage.getItem(CREATOR_ASSET_CACHE_KEY);
            if (storedVersion !== CREATOR_ASSET_CACHE_VERSION) {
                window.localStorage.setItem(CREATOR_ASSET_CACHE_KEY, CREATOR_ASSET_CACHE_VERSION);
                if (typeof window.caches !== "undefined" && typeof window.caches.keys === "function") {
                    window.caches.keys().then(function (keys) {
                        keys.forEach(function (key) {
                            window.caches.delete(key).catch(function () {});
                        });
                    }).catch(function () {});
                }
                if (navigator.serviceWorker && typeof navigator.serviceWorker.getRegistrations === "function") {
                    navigator.serviceWorker.getRegistrations().then(function (regs) {
                        regs.forEach(function (reg) {
                            reg.unregister().catch(function () {});
                        });
                    }).catch(function () {});
                }
            }
        } catch (_) {
            /* storage or cache API may be restricted */
        }
    }

    function writeRecoverySnapshot(options) {
        if (!root || state.suppressDirty || state.savingExplicit) return null;
        const assignTempTitle = Boolean(options && options.assignTempTitle);
        const allowEmpty = Boolean(options && options.allowEmpty) || Boolean(state.editingExamId);
        const isSynced = Boolean(options && options.synced);
        try {
            const payload = collectPayload({ keepEmptySections: true });
            if (!allowEmpty && !hasMeaningfulDraftContent(payload)) return null;
            ensureTempTitleOnPayload(payload, assignTempTitle);
            const token = ensureDraftToken();
            payload.draft_token = token;
            const snapshot = {
                payload: payload,
                editingExamId: state.editingExamId || null,
                draftToken: token,
                synced: isSynced,
                savedAt: Date.now(),
            };
            window.localStorage.setItem(recoveryStorageKey(), JSON.stringify(snapshot));
            return snapshot;
        } catch (_) {
            /* localStorage may be restricted */
            return null;
        }
    }

    function clearRecoverySnapshot(options) {
        state.tempTitle = "";
        if (options && options.resetToken) {
            state.draftToken = "";
        }
        try {
            window.localStorage.removeItem(recoveryStorageKey());
        } catch (_) {
            /* ignore */
        }
    }

    function restoreFromParsedSnapshot(parsed) {
        if (
            !parsed ||
            !parsed.payload ||
            (!parsed.editingExamId && !parsed.draftToken && !hasMeaningfulDraftContent(parsed.payload))
        ) {
            return false;
        }
        const p = parsed.payload;
        const activeToday = getActiveTodayIso();
        const restoredTitle = String(p.title || "").trim();
        const restoredToken = String(parsed.draftToken || p.draft_token || "").trim() || generateDraftToken();
        state.draftToken = restoredToken;
        if (restoredTitle && isTemporaryDraftTitle(restoredTitle)) {
            state.tempTitle = restoredTitle;
        }
        loadExamIntoCreator({
            id: parsed.editingExamId || null,
            draft_token: restoredToken,
            title: restoredTitle,
            subject: p.subject || "",
            grade: p.grade || "",
            section: p.section || "",
            date: (p.date && p.date >= activeToday) ? p.date : activeToday,
            duration: p.duration || 45,
            max_score: p.max_score || DEFAULT_MAX_SCORE,
            allow_late: Boolean(p.allow_late),
            sections: Array.isArray(p.sections) ? p.sections : [],
            _fromLocalSnapshot: true,
        });
        if (!parsed.editingExamId) {
            const heading = document.getElementById("creator-page-heading");
            if (heading) heading.textContent = "Creador de Exámenes";
            state.loadedExistingExamId = null;
        } else {
            syncCreatorUrlWithDraftId(parsed.editingExamId);
        }
        setAutosaveStatus("Borrador recuperado", "saved");
        showFeedback(
            restoredTitle && isTemporaryDraftTitle(restoredTitle)
                ? "Borrador «" + restoredTitle + "» recuperado."
                : "Borrador recuperado.",
            "info"
        );
        if (parsed.synced === true && parsed.editingExamId) {
            state.dirty = false;
            state.hasUserModifiedSinceLoad = false;
            state.lastServerSavedSig = computeDraftPayloadSignature(collectPayload({ keepEmptySections: true }));
        } else {
            state.dirty = true;
            state.hasUserModifiedSinceLoad = true;
            armCreatorHistoryGuard();
            if (isCreatorViewVisible()) {
                scheduleAutosave(600);
            }
        }
        return true;
    }

    function tryRestoreRecoverySnapshot() {
        try {
            const parsed = readRecoverySnapshot();
            return restoreFromParsedSnapshot(parsed);
        } catch (_) {
            return false;
        }
    }

    function markDirtyAndPersist() {
        if (state.suppressDirty || state.savingExplicit) return;
        state.dirty = true;
        state.hasUserModifiedSinceLoad = true;
        state.allowLeaveBypass = false;
        armCreatorHistoryGuard();
        writeRecoverySnapshot({ assignTempTitle: false });
        if (!navigator.onLine) {
            writeRecoverySnapshot({ assignTempTitle: true });
            setAutosaveStatus("Sin conexión · Guardado local", "error");
            return;
        }
        setAutosaveStatus("Cambios pendientes...", "neutral");
        scheduleAutosave(2600);
    }

    function scheduleAutosave(delayMs) {
        if (state.savingExplicit) return;
        window.clearTimeout(state.autosaveTimer);
        state.autosaveTimer = window.setTimeout(function () {
            autosaveDraft(false);
        }, typeof delayMs === "number" ? delayMs : 2600);
    }

    async function autosaveDraft(useKeepalive, opts) {
        const forceSave = Boolean(opts && opts.force);
        const allowWhenEmpty = Boolean(opts && opts.allowEmpty) || Boolean(state.editingExamId);
        if (!root || state.savingExplicit) return { ok: false };

        if (!useKeepalive && state.inFlightAutosavePromise) {
            if (!forceSave) {
                return state.inFlightAutosavePromise;
            }
            try {
                await state.inFlightAutosavePromise;
            } catch (_) {
                /* continue with forced save using latest state */
            }
            if (!root || state.savingExplicit) return { ok: false };
        }

        if (!state.dirty && !forceSave) return { ok: false };
        const payload = collectPayload({ keepEmptySections: true });
        if (!allowWhenEmpty && !hasMeaningfulDraftContent(payload)) return { ok: false };
        ensureTempTitleOnPayload(payload, true);
        if (opts && opts.forceTitle) {
            payload.title = opts.forceTitle;
            payload.is_temp_title = isTemporaryDraftTitle(opts.forceTitle);
        }
        payload.use_unnamed_title = true;
        payload.draft_token = ensureDraftToken();
        if (state.editingExamId) {
            payload.exam_id = state.editingExamId;
        }
        const payloadSig = computeDraftPayloadSignature(payload);

        if (
            !useKeepalive &&
            state.editingExamId &&
            !state.dirty &&
            state.lastServerSavedSig &&
            state.lastServerSavedSig === payloadSig
        ) {
            if (!opts || !opts.skipRecoveryWrite) {
                writeRecoverySnapshot({
                    assignTempTitle: Boolean(payload.is_temp_title),
                    allowEmpty: true,
                    synced: true,
                });
            }
            return {
                ok: true,
                exam_id: state.editingExamId,
                draft_token: state.draftToken,
                title: payload.title,
                is_temp_title: Boolean(payload.is_temp_title),
                alreadySynced: true,
            };
        }

        if (!opts || !opts.skipRecoveryWrite) {
            writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: allowWhenEmpty, synced: false });
        }

        const csrfToken = getCsrfToken();
        if (!csrfToken) return { ok: false };

        payload.autosave = true;
        payload.publish = false;
        payload.client_today = getActiveTodayIso();

        if (!navigator.onLine) {
            setAutosaveStatus("Sin conexión · Guardado local", "error");
            return { ok: false, offline: true, title: payload.title };
        }

        const runRequest = async function () {
            state.autosaving = true;
            setAutosaveStatus("Guardando borrador...", "neutral");
            try {
                const response = await fetch(root.dataset.saveUrl, {
                    method: "POST",
                    credentials: "same-origin",
                    keepalive: Boolean(useKeepalive),
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken,
                    },
                    body: JSON.stringify(payload),
                });
                const result = await response.json().catch(function () { return null; });
                if (response.ok && result && result.ok && result.exam_id) {
                    state.editingExamId = result.exam_id;
                    state.loadedExistingExamId = result.exam_id;
                    if (result.draft_token) {
                        state.draftToken = result.draft_token;
                    }
                    state.dirty = false;
                    if (result.link_token) {
                        state.editingLinkToken = result.link_token;
                    }
                    if (result.is_temp_title && result.title) {
                        state.tempTitle = result.title;
                    }
                    const syncedPayload = Object.assign({}, payload, { exam_id: result.exam_id });
                    state.lastServerSavedSig = computeDraftPayloadSignature(syncedPayload);
                    syncCreatorUrlWithDraftId(result.exam_id);
                    if (!opts || !opts.skipRecoveryWrite) {
                        writeRecoverySnapshot({
                            assignTempTitle: Boolean(result.is_temp_title),
                            allowEmpty: true,
                            synced: true,
                        });
                    }
                    const nowStr = new Date().toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
                    setAutosaveStatus("Borrador guardado · " + nowStr, "saved");
                    return result;
                }
                if (response.status === 404 && (state.editingExamId || state.draftToken)) {
                    state.editingExamId = null;
                    state.loadedExistingExamId = null;
                    state.lastServerSavedSig = "";
                    state.dirty = false;
                    state.hasUserModifiedSinceLoad = false;
                    clearRecoverySnapshot({ resetToken: true });
                    state.draftToken = generateDraftToken();
                    setAutosaveStatus("Autoguardado activo", "neutral");
                    return { ok: false, notFound: true, error: (result && result.error) || "" };
                }
                setAutosaveStatus("Resguardado localmente", "neutral");
                return { ok: false, error: (result && result.error) || "" };
            } catch (_) {
                writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: allowWhenEmpty, synced: false });
                setAutosaveStatus("Sin red · Resguardado local", "error");
                return { ok: false, offline: true, title: payload.title };
            } finally {
                state.autosaving = false;
            }
        };

        if (useKeepalive) {
            return runRequest();
        }
        const promise = runRequest();
        state.inFlightAutosavePromise = promise;
        try {
            return await promise;
        } finally {
            if (state.inFlightAutosavePromise === promise) {
                state.inFlightAutosavePromise = null;
            }
        }
    }

    function isCreatorViewVisible() {
        return Boolean(root && root.classList.contains("active"));
    }

    function hasActiveExamCreationProgress() {
        if (!isCreatorViewVisible() || state.savingExplicit || state.allowLeaveBypass) {
            return false;
        }
        if (state.activeUploads > 0 || state.editingExamId || state.loadedExistingExamId) {
            return true;
        }
        const payload = collectPayload({ keepEmptySections: true });
        return Boolean(
            state.hasUserModifiedSinceLoad ||
            state.dirty ||
            hasMeaningfulDraftContent(payload)
        );
    }

    function shouldGuardCreatorReload() {
        if (!isCreatorViewVisible() || state.savingExplicit || state.allowLeaveBypass) {
            return false;
        }
        return true;
    }

    function armCreatorHistoryGuard() {
        if (state.historyGuardArmed || !hasActiveExamCreationProgress()) {
            return;
        }
        if (!window.history || typeof window.history.pushState !== "function") {
            return;
        }
        try {
            const currentHref = window.location.href;
            const existingState = (window.history.state && typeof window.history.state === "object")
                ? Object.assign({}, window.history.state)
                : {};
            if (!existingState.creatorGuardSentinel) {
                window.history.replaceState(
                    Object.assign({}, existingState, { educatorView: "creator", creatorGuardBase: true }),
                    "",
                    currentHref
                );
                window.history.pushState(
                    { educatorView: "creator", creatorGuardSentinel: true },
                    "",
                    currentHref
                );
            }
            state.historyGuardArmed = true;
        } catch (_) {
            /* history API may be restricted */
        }
    }

    function resolveCurrentDraftDisplayTitle() {
        const titleEl = document.getElementById("creator-title");
        const raw = titleEl ? String(titleEl.value || "").trim() : "";
        if (!raw || isTemporaryDraftTitle(raw)) {
            return { isUntitled: true, label: UNNAMED_DRAFT_TITLE };
        }
        return { isUntitled: false, label: raw };
    }

    function closeCreatorLeaveModal() {
        const modal = document.getElementById("creator-leave-confirm-modal");
        if (modal) {
            modal.hidden = true;
            modal.classList.add("hidden");
            modal.classList.remove("flex", "is-open");
        }
        const saveBtn = document.getElementById("creator-leave-save-btn");
        const stayBtn = document.getElementById("creator-leave-stay-btn");
        const iconEl = document.getElementById("creator-leave-modal-icon");
        if (iconEl) {
            iconEl.className = "fa-solid fa-floppy-disk";
        }
        if (saveBtn) {
            saveBtn.classList.remove("hidden");
            saveBtn.disabled = false;
        }
        if (stayBtn) {
            stayBtn.textContent = "Continuar creando";
            stayBtn.disabled = false;
            stayBtn.classList.add("loyola-confirm-btn-cancel");
            stayBtn.classList.remove("loyola-confirm-btn-primary", "loyola-confirm-btn-danger");
        }
        const statusEl = document.getElementById("creator-leave-modal-status");
        if (statusEl) {
            statusEl.textContent = "";
            statusEl.classList.add("hidden");
        }
        state.leaveModalOpen = false;
        state.leaveModalBusy = false;
        state.pendingLeaveAction = null;
    }

    function openCreatorLeaveModal(options) {
        const opts = options || {};
        const mode = opts.mode || "navigate";
        const proceed = typeof opts.proceed === "function" ? opts.proceed : null;
        const modal = document.getElementById("creator-leave-confirm-modal");
        if (!modal) {
            if (proceed) proceed(null);
            return;
        }
        if (state.leaveModalOpen) {
            return;
        }

        const titleEl = document.getElementById("creator-leave-modal-title");
        const messageEl = document.getElementById("creator-leave-modal-message");
        const iconEl = document.getElementById("creator-leave-modal-icon");
        const saveBtn = document.getElementById("creator-leave-save-btn");
        const saveLabel = document.getElementById("creator-leave-save-label");
        const stayBtn = document.getElementById("creator-leave-stay-btn");
        const statusEl = document.getElementById("creator-leave-modal-status");

        const titleInfo = opts.titleInfo || resolveCurrentDraftDisplayTitle();
        const isReload = mode === "reload";

        if (iconEl) {
            iconEl.className = isReload ? "fa-solid fa-rotate-right" : "fa-solid fa-floppy-disk";
        }
        if (titleEl) {
            titleEl.textContent = isReload
                ? "¿Seguro que deseas recargar la página?"
                : "¿Seguro que deseas salir del creador?";
        }
        if (messageEl) {
            if (isReload) {
                messageEl.textContent = titleInfo.isUntitled
                    ? "Si recargas ahora, esta evaluación sin título se guardará en borradores como «sin nombre» para no perder tu progreso."
                    : "Si recargas ahora, «" + titleInfo.label + "» se guardará en borradores para no perder tu progreso.";
            } else {
                messageEl.textContent = titleInfo.isUntitled
                    ? "Si sales ahora, esta evaluación sin título se guardará en borradores como «sin nombre» para no perder tu progreso."
                    : "Si sales ahora, «" + titleInfo.label + "» se guardará en borradores para no perder tu progreso.";
            }
        }
        if (saveLabel) {
            saveLabel.textContent = isReload
                ? "Guardar borrador y recargar"
                : "Guardar borrador y salir";
        }
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.classList.remove("hidden");
        }
        if (stayBtn) {
            stayBtn.disabled = false;
            stayBtn.textContent = state.loadedExistingExamId
                ? "Continuar editando"
                : "Continuar creando";
            stayBtn.classList.add("loyola-confirm-btn-cancel");
            stayBtn.classList.remove("loyola-confirm-btn-primary", "loyola-confirm-btn-danger");
        }
        if (statusEl) {
            statusEl.textContent = "";
            statusEl.classList.add("hidden");
        }

        if (typeof window.mountModalInCurrentContext === "function") {
            window.mountModalInCurrentContext(modal);
        }
        state.pendingLeaveAction = { mode: mode, proceed: proceed };
        state.leaveModalOpen = true;
        modal.hidden = false;
        modal.style.display = "";
        modal.classList.remove("hidden");
        modal.classList.add("flex", "is-open");
        if (stayBtn) {
            window.requestAnimationFrame(function () {
                try { stayBtn.focus(); } catch (_) {}
            });
        }
    }

    async function confirmCreatorLeaveAndSave() {
        if (state.leaveModalBusy || !state.pendingLeaveAction) {
            return;
        }
        const pending = state.pendingLeaveAction;
        const isReload = pending.mode === "reload";
        const saveBtn = document.getElementById("creator-leave-save-btn");
        const saveLabel = document.getElementById("creator-leave-save-label");
        const stayBtn = document.getElementById("creator-leave-stay-btn");
        const statusEl = document.getElementById("creator-leave-modal-status");
        const titleInfo = resolveCurrentDraftDisplayTitle();

        state.leaveModalBusy = true;
        if (saveBtn) saveBtn.disabled = true;
        if (stayBtn) stayBtn.disabled = true;
        if (saveLabel) {
            saveLabel.textContent = "Guardando borrador...";
        }
        if (statusEl) {
            statusEl.textContent = "";
            statusEl.classList.add("hidden");
        }

        window.clearTimeout(state.autosaveTimer);
        const saveResult = await autosaveDraft(false, {
            force: true,
            allowEmpty: true,
            forceTitle: titleInfo.isUntitled ? UNNAMED_DRAFT_TITLE : titleInfo.label,
            skipRecoveryWrite: !isReload,
        });

        if (isReload) {
            if (saveResult && saveResult.ok && saveResult.exam_id) {
                syncCreatorUrlWithDraftId(saveResult.exam_id);
            }
            writeRecoverySnapshot({
                assignTempTitle: true,
                allowEmpty: true,
                synced: Boolean(saveResult && saveResult.ok),
            });
        } else {
            if (saveResult && saveResult.ok) {
                clearRecoverySnapshot();
            } else {
                writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: true, synced: false });
            }
            state.dirty = false;
            state.hasUserModifiedSinceLoad = false;
            state.historyGuardArmed = false;
        }

        if (titleInfo.isUntitled) {
            recordUnnamedDraftNotice(
                isReload ? "reload" : "leave",
                (saveResult && saveResult.exam_id) || state.editingExamId || null
            );
        }

        const proceedFn = pending.proceed;
        closeCreatorLeaveModal();
        state.allowLeaveBypass = true;
        if (typeof proceedFn === "function") {
            proceedFn(saveResult);
        }
    }

    function bindLeaveConfirmationModal() {
        const modal = document.getElementById("creator-leave-confirm-modal");
        if (!modal || modal.dataset.leaveModalBound === "1") {
            return;
        }
        modal.dataset.leaveModalBound = "1";
        const stayBtn = document.getElementById("creator-leave-stay-btn");
        const saveBtn = document.getElementById("creator-leave-save-btn");

        if (stayBtn) {
            stayBtn.addEventListener("click", function () {
                if (!state.leaveModalBusy) {
                    closeCreatorLeaveModal();
                }
            });
        }
        if (saveBtn) {
            saveBtn.addEventListener("click", function () {
                confirmCreatorLeaveAndSave();
            });
        }
        modal.addEventListener("click", function (event) {
            if (event.target === modal && !state.leaveModalBusy) {
                closeCreatorLeaveModal();
            }
        });
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && state.leaveModalOpen && !state.leaveModalBusy) {
                event.preventDefault();
                closeCreatorLeaveModal();
            }
        });
    }

    function guardCreatorNavigation(proceedFn, options) {
        const opts = options || {};
        if (!hasActiveExamCreationProgress()) {
            if (typeof proceedFn === "function") {
                proceedFn(null);
            }
            return false;
        }
        openCreatorLeaveModal({
            mode: opts.mode || "navigate",
            proceed: function (saveResult) {
                if (typeof proceedFn === "function") {
                    proceedFn(saveResult);
                }
            },
        });
        return true;
    }

    function resolveExitDestinationAfterBack(saveResult, steppedUrl) {
        const candidateUrl = steppedUrl || (typeof window.portalGetPreviousUrl === "function" ? window.portalGetPreviousUrl() : "");
        if (candidateUrl) {
            try {
                const parsed = new URL(candidateUrl, window.location.origin);
                const isSameCreator =
                    isExamEditPath(parsed.pathname) ||
                    ((parsed.pathname === "/docente/" || parsed.pathname === "/docente" || parsed.pathname === "/educator/" || parsed.pathname === "/educator") &&
                        ((parsed.searchParams.get("vista") || parsed.searchParams.get("view") || "home") === "creator" || (parsed.searchParams.get("vista") || "") === "creador"));
                if (!isSameCreator) {
                    return parsed.href;
                }
            } catch (_) {}
        }
        if (saveResult && saveResult.evaluations_url) {
            return saveResult.evaluations_url;
        }
        const dashBase = getDashboardBasePath();
        if (saveResult && saveResult.exam_id) {
            return dashBase + "?vista=evaluaciones&subvista=monitoreo&borrador=" + encodeURIComponent(saveResult.exam_id);
        }
        return dashBase + "?vista=evaluaciones&subvista=monitoreo";
    }

    function handleCreatorPopstate() {
        if (state.allowLeaveBypass || !hasActiveExamCreationProgress()) {
            return false;
        }
        try {
            const creatorHref = getCurrentCreatorHref();
            window.history.pushState(
                { educatorView: "creator", creatorGuardSentinel: true, editingExamId: state.editingExamId || null },
                "",
                creatorHref
            );
            state.historyGuardArmed = true;
        } catch (_) {}
        openCreatorLeaveModal({
            mode: "back",
            proceed: function (saveResult) {
                const steppedUrl = typeof window.portalStepBackHistory === "function"
                    ? window.portalStepBackHistory()
                    : "";
                const targetUrl = resolveExitDestinationAfterBack(saveResult, steppedUrl);
                window.location.assign(targetUrl);
            },
        });
        return true;
    }

    function guardCreatorReload(reloadFn) {
        const proceedReload = typeof reloadFn === "function"
            ? reloadFn
            : function (saveResult) {
                const targetHref = (saveResult && saveResult.ok && saveResult.exam_id)
                    ? getCurrentCreatorHref(saveResult.exam_id)
                    : "";
                if (targetHref && (window.location.pathname + window.location.search) !== targetHref) {
                    window.location.replace(targetHref);
                    return;
                }
                window.location.reload();
            };
        if (!shouldGuardCreatorReload()) {
            proceedReload(null);
            return false;
        }
        openCreatorLeaveModal({
            mode: "reload",
            proceed: function (saveResult) {
                proceedReload(saveResult);
            },
        });
        return true;
    }

    function cancelPendingSavesForExam(deletedExamId) {
        window.clearTimeout(state.autosaveTimer);
        state.allowLeaveBypass = true;
        const targetId = deletedExamId !== undefined && deletedExamId !== null ? String(deletedExamId).trim() : "";
        const matchesCurrent = !targetId || (state.editingExamId && String(state.editingExamId) === targetId);
        if (matchesCurrent) {
            state.editingExamId = null;
            state.loadedExistingExamId = null;
            state.dirty = false;
            state.hasUserModifiedSinceLoad = false;
            state.lastServerSavedSig = "";
            state.historyGuardArmed = false;
        }
        const snap = readRecoverySnapshot();
        if (snap && (!targetId || (snap.editingExamId && String(snap.editingExamId) === targetId))) {
            clearRecoverySnapshot({ resetToken: matchesCurrent });
        }
    }

    function persistEmergencyDraftOnUnload(opts) {
        if (!isCreatorViewVisible()) {
            return false;
        }
        const recordNotice = Boolean(opts && opts.recordNotice);
        const activeProgress = hasActiveExamCreationProgress();
        const allowEmpty = Boolean(activeProgress || state.editingExamId);
        const snap = writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: allowEmpty, synced: false });
        if (recordNotice && activeProgress && resolveCurrentDraftDisplayTitle().isUntitled) {
            recordUnnamedDraftNotice("reload", state.editingExamId || null);
        }
        if (!snap || !(state.dirty || !state.editingExamId || activeProgress)) {
            return activeProgress;
        }
        const now = Date.now();
        const sig = computeDraftPayloadSignature(snap.payload || {});
        if (state.editingExamId && !state.dirty && state.lastServerSavedSig && state.lastServerSavedSig === sig) {
            writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: allowEmpty, synced: true });
            return activeProgress;
        }
        if (now - state.lastUnloadSaveAt < 10000 && state.lastUnloadSaveSig === sig) {
            return activeProgress;
        }
        state.lastUnloadSaveAt = now;
        state.lastUnloadSaveSig = sig;
        const titleInfo = resolveCurrentDraftDisplayTitle();
        autosaveDraft(true, {
            force: true,
            allowEmpty: allowEmpty,
            forceTitle: titleInfo.isUntitled ? UNNAMED_DRAFT_TITLE : titleInfo.label,
            skipRecoveryWrite: true,
        });
        return activeProgress;
    }

    function bindPersistenceLifecycle() {
        window.addEventListener("offline", function () {
            const activeProgress = hasActiveExamCreationProgress();
            writeRecoverySnapshot({ assignTempTitle: true, allowEmpty: activeProgress, synced: false });
            setAutosaveStatus("Sin conexión · Guardado local", "error");
        });
        window.addEventListener("online", function () {
            if (isCreatorViewVisible() && (state.dirty || hasRecoverySnapshot())) {
                setAutosaveStatus("Reconectado · Sincronizando...", "neutral");
                autosaveDraft(false, { force: true });
            }
        });
        document.addEventListener("visibilitychange", function () {
            if (document.visibilityState === "hidden" && !state.allowLeaveBypass && !state.savingExplicit) {
                persistEmergencyDraftOnUnload({ recordNotice: false });
            }
        });
        window.addEventListener("pageshow", function (event) {
            if (event && event.persisted) {
                state.allowLeaveBypass = false;
                state.savingExplicit = false;
                if (state.leaveModalOpen) {
                    closeCreatorLeaveModal();
                }
            }
        });
        window.addEventListener("pagehide", function () {
            if (state.allowLeaveBypass || state.savingExplicit) {
                return;
            }
            try {
                window.sessionStorage.removeItem(LEGACY_BROWSER_RELOAD_NOTICE_KEY);
            } catch (_) {}
            try {
                persistEmergencyDraftOnUnload({ recordNotice: false });
            } catch (_) {
                /* keep emergency draft persistence resilient */
            }
        });
        window.addEventListener("beforeunload", function () {
            if (state.allowLeaveBypass || state.savingExplicit) {
                return;
            }
            // Silently persist draft progress on hard unload without invoking the native
            // browser leave dialog; all interceptable reload triggers show
            // #creator-leave-confirm-modal BEFORE reloading.
            try {
                persistEmergencyDraftOnUnload({ recordNotice: false });
            } catch (_) {
                /* keep unload resilient if storage is unavailable */
            }
        });
        function isReloadKeyEvent(event) {
            const key = String(event.key || "").toLowerCase();
            const code = String(event.code || "");
            const keyCode = Number(event.keyCode || event.which || 0);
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
        function handleReloadShortcutKeydown(event) {
            if (!event || event.defaultPrevented || !isReloadKeyEvent(event)) {
                return;
            }
            if (!shouldGuardCreatorReload()) {
                return;
            }
            event.preventDefault();
            if (typeof event.stopImmediatePropagation === "function") {
                event.stopImmediatePropagation();
            } else {
                event.stopPropagation();
            }
            if (state.leaveModalOpen) {
                return;
            }
            guardCreatorReload();
        }
        window.addEventListener("keydown", handleReloadShortcutKeydown, true);
        document.addEventListener("keydown", handleReloadShortcutKeydown, true);
        document.addEventListener("click", function (event) {
            if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
                return;
            }
            if (state.leaveModalOpen) {
                return;
            }
            const reloadTrigger = event.target && event.target.closest
                ? event.target.closest('[data-reload-page], [data-action="reload"]')
                : null;
            if (reloadTrigger && shouldGuardCreatorReload()) {
                event.preventDefault();
                event.stopPropagation();
                guardCreatorReload();
                return;
            }
            const anchor = event.target && event.target.closest ? event.target.closest("a[href]") : null;
            if (!anchor) return;
            if (anchor.hasAttribute("download") || (anchor.target && anchor.target !== "_self")) {
                return;
            }
            const rawHref = (anchor.getAttribute("href") || "").trim();
            if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("javascript:") || rawHref.startsWith("mailto:") || rawHref.startsWith("tel:")) {
                return;
            }
            let isSameCreatorReload = false;
            try {
                const parsedAnchor = new URL(anchor.href, window.location.origin);
                isSameCreatorReload =
                    parsedAnchor.origin === window.location.origin &&
                    parsedAnchor.pathname === window.location.pathname &&
                    parsedAnchor.search === window.location.search;
            } catch (_) {}
            if (isSameCreatorReload && shouldGuardCreatorReload()) {
                event.preventDefault();
                event.stopPropagation();
                guardCreatorReload();
                return;
            }
            if (!hasActiveExamCreationProgress()) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            const targetHref = anchor.href;
            openCreatorLeaveModal({
                mode: "navigate",
                proceed: function () {
                    window.location.assign(targetHref);
                },
            });
        }, true);
        document.addEventListener("submit", function (event) {
            if (event.defaultPrevented || !hasActiveExamCreationProgress() || state.leaveModalOpen) {
                return;
            }
            const form = event.target;
            if (!(form instanceof HTMLFormElement) || (root && root.contains(form))) {
                return;
            }
            if (form.dataset.creatorLeaveConfirmed === "1") {
                delete form.dataset.creatorLeaveConfirmed;
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            openCreatorLeaveModal({
                mode: "navigate",
                proceed: function () {
                    form.dataset.creatorLeaveConfirmed = "1";
                    form.submit();
                },
            });
        }, true);
    }

    function bindEvents() {
        root.addEventListener("pointerdown", handlePointerDown);
        root.addEventListener("click", handleClick);
        root.addEventListener("change", handleChange);
        root.addEventListener("input", handleInput);
        root.addEventListener("focusin", function (event) {
            if (event.target && event.target.matches && event.target.matches("[data-points], [data-section-points]")) {
                event.target.dataset.focusInitialValue = String(event.target.value || "");
                event.target.dataset.userEditedPoints = "0";
            }
        });
        root.addEventListener("focusout", handleFocusOut);
        root.addEventListener("keydown", function (event) {
            if (!event.target || !event.target.matches || !event.target.matches("[data-points], [data-section-points]")) {
                return;
            }
            if (event.key === "Enter") {
                event.preventDefault();
                event.target.blur();
                return;
            }
            if (event.ctrlKey || event.metaKey || event.altKey) {
                return;
            }
            const allowedKeys = ["Backspace", "Delete", "Tab", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "Escape"];
            if (allowedKeys.indexOf(event.key) >= 0) {
                return;
            }
            if (!/^[0-9.,]$/.test(String(event.key || ""))) {
                event.preventDefault();
            }
        });
        root.addEventListener("beforeinput", function (event) {
            if (!event.target || !event.target.matches || !event.target.matches("[data-points], [data-section-points]")) {
                return;
            }
            if (event.inputType && (event.inputType.indexOf("delete") === 0 || event.inputType === "historyUndo" || event.inputType === "historyRedo")) {
                return;
            }
            const input = event.target;
            const isSectionField = input.matches("[data-section-points]");
            const qCard = isSectionField ? null : input.closest("[data-question]");
            if (!isSectionField && !qCard) return;
            const incoming = typeof event.data === "string" ? event.data : "";
            if (incoming && !/^[0-9.,]+$/.test(incoming)) {
                event.preventDefault();
                return;
            }
            const start = input.selectionStart != null ? input.selectionStart : input.value.length;
            const end = input.selectionEnd != null ? input.selectionEnd : input.value.length;
            const proposed = (input.value.slice(0, start) + incoming + input.value.slice(end)).replace(/\./g, ",");
            const commaIdx = proposed.indexOf(",");
            if (commaIdx >= 0) {
                if (proposed.indexOf(",", commaIdx + 1) >= 0) {
                    event.preventDefault();
                    return;
                }
                const decPart = proposed.slice(commaIdx + 1);
                if (decPart.length > 2) {
                    event.preventDefault();
                    return;
                }
                if (decPart.length === 1 && decPart !== "0" && decPart !== "5") {
                    event.preventDefault();
                    return;
                }
                if (decPart.length === 2 && decPart !== "00" && decPart !== "50") {
                    event.preventDefault();
                    return;
                }
            }
            if (isSectionField) {
                const maxSecCents = toCents(getTargetMaxScore());
                const parsedSec = parsePointsValue(proposed);
                if (!Number.isNaN(parsedSec) && toCents(parsedSec) > maxSecCents) {
                    event.preventDefault();
                }
                return;
            }
            const maxAllowedCents = Math.floor(getMaxAllowedCentsForCard(qCard) / POINT_STEP_CENTS) * POINT_STEP_CENTS;
            if (maxAllowedCents < MIN_POINTS_CENTS) {
                event.preventDefault();
                input.value = formatCents(0);
                setCardPointsManual(qCard, false);
                updateTotals();
                return;
            }
            if (/^0+,00$/.test(proposed.trim())) {
                event.preventDefault();
                input.dataset.userEditedPoints = "1";
                const floorCents = Math.min(maxAllowedCents, MIN_POINTS_CENTS);
                rebalanceAfterQuestionEdit(qCard, fromCents(floorCents), false);
                return;
            }
            const parsedProposed = parsePointsValue(proposed);
            if (!Number.isNaN(parsedProposed) && toCents(parsedProposed) > maxAllowedCents) {
                event.preventDefault();
                input.dataset.userEditedPoints = "1";
                rebalanceAfterQuestionEdit(qCard, fromCents(maxAllowedCents), false);
            }
        });
        root.addEventListener("paste", function (event) {
            if (!event.target || !event.target.matches || !event.target.matches("[data-points]")) {
                return;
            }
            event.preventDefault();
            const input = event.target;
            const qCard = input.closest("[data-question]");
            if (!qCard) return;
            const clip = (event.clipboardData || window.clipboardData);
            const pasted = clip ? String(clip.getData("text") || "") : "";
            const maxAllowedCents = getMaxAllowedCentsForCard(qCard);
            if (maxAllowedCents < MIN_POINTS_CENTS) {
                input.value = formatCents(0);
                setCardPointsManual(qCard, false);
                updateTotals();
                return;
            }
            input.value = pasted;
            const parsed = sanitizeDecimalPointsInput(input, fromCents(maxAllowedCents), true, { allowZero: false });
            rebalanceAfterQuestionEdit(qCard, parsed, true);
            markDirtyAndPersist();
        });
        root.addEventListener("drop", function (event) {
            if (event.target && event.target.matches && event.target.matches("[data-points], [data-section-points]")) {
                event.preventDefault();
            }
        }, true);
        root.addEventListener("dragenter", handleDragOver);
        root.addEventListener("dragover", handleDragOver);
        root.addEventListener("dragleave", handleDragLeave);
        root.addEventListener("drop", handleDrop);
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && addMenu && !addMenu.classList.contains("hidden")) {
                closeAddMenu();
            }
        });

        ["creator-subject", "creator-title", "creator-grade", "creator-section", "creator-date", "creator-duration", "creator-max-score"].forEach(function (id) {
            const field = document.getElementById(id);
            if (!field) {
                return;
            }
            field.addEventListener("change", syncStudentMeta);
            field.addEventListener("input", syncStudentMeta);
        });

        const maxScoreOptions = document.getElementById("creator-max-score-options");
        if (maxScoreOptions) {
            maxScoreOptions.addEventListener("click", function (event) {
                const btn = event.target && event.target.closest ? event.target.closest("[data-max-score-option]") : null;
                if (!btn) return;
                event.preventDefault();
                setExamMaxScoreThreshold(btn.getAttribute("data-max-score-option"));
            });
        }
        const maxScoreInput = document.getElementById("creator-max-score");
        if (maxScoreInput) {
            syncThresholdSelectorUI(maxScoreInput.value || DEFAULT_MAX_SCORE);
        }

        const creatorTitleInput = document.getElementById("creator-title");
        if (creatorTitleInput) {
            creatorTitleInput.addEventListener("keydown", function (event) {
                if (event.ctrlKey || event.metaKey || event.altKey) {
                    return;
                }
                if (event.key && event.key.length === 1 && !EXAM_TITLE_ALLOWED_RE.test(event.key)) {
                    event.preventDefault();
                    setCreatorTitleError(EXAM_TITLE_INVALID_MSG);
                }
            });
            creatorTitleInput.addEventListener("input", function () {
                sanitizeCreatorTitleInput(creatorTitleInput);
            });
            creatorTitleInput.addEventListener("blur", function () {
                sanitizeCreatorTitleInput(creatorTitleInput);
            });
        }

        const dateInput = document.getElementById("creator-date");
        if (dateInput) {
            const checkPastDate = function () {
                const activeToday = getActiveTodayIso();
                dateInput.setAttribute("min", activeToday);
                if (dateInput.value && activeToday && dateInput.value < activeToday) {
                    showFeedback("No puedes programar una evaluación en una fecha pasada (" + formatDate(dateInput.value) + "). Elige hoy o una fecha futura.", "error");
                    dateInput.value = activeToday;
                    syncStudentMeta();
                }
            };
            dateInput.addEventListener("change", checkPastDate);
            dateInput.addEventListener("blur", checkPastDate);
        }

        const STANDARD_SECTIONS = ["A", "B", "C"];
        const gradeSelect = document.getElementById("creator-grade");
        const sectionSelect = document.getElementById("creator-section");
        const sectionsChipsEl = document.getElementById("creator-sections-chips");
        const sectionsDataEl = document.getElementById("creator-sections-by-grade");
        const ALL_SECTIONS_VALUE = STANDARD_SECTIONS.join(",");
        const ALL_SECTIONS_LABEL = STANDARD_SECTIONS.join(", ");
        let sectionsByGrade = {};
        if (sectionsDataEl) {
            try {
                sectionsByGrade = JSON.parse(sectionsDataEl.textContent || "{}") || {};
            } catch (_) {
                sectionsByGrade = {};
            }
        }

        function isTodasToken(val) {
            const lc = String(val || "").trim().toLowerCase();
            return (
                lc === "todas" ||
                lc === "all" ||
                lc === "todas las secciones" ||
                lc === "todas (a, b, c)" ||
                lc === "a, b y c"
            );
        }

        function getAvailableSectionsForGrade(grade) {
            const g = String(grade || "").trim();
            if (!g) return [];
            return STANDARD_SECTIONS.slice();
        }

        function expandSectionsInput(rawValue, grade) {
            const available = getAvailableSectionsForGrade(grade);
            const pool = available.length ? available : STANDARD_SECTIONS.slice();
            const text = String(rawValue || "").trim();
            if (!text) return [];
            if (isTodasToken(text)) {
                return pool.slice();
            }
            const out = [];
            text.split(/[,;]+/).forEach(function (part) {
                let cleaned = String(part || "").trim();
                if (!cleaned) return;
                if (isTodasToken(cleaned)) {
                    pool.forEach(function (sec) {
                        if (out.indexOf(sec) < 0) out.push(sec);
                    });
                    return;
                }
                if (cleaned.length === 1 && /^[a-z]$/i.test(cleaned)) {
                    cleaned = cleaned.toUpperCase();
                }
                if (out.indexOf(cleaned) < 0) {
                    out.push(cleaned);
                }
            });
            out.sort(function (a, b) {
                const ia = pool.indexOf(a);
                const ib = pool.indexOf(b);
                const pa = ia >= 0 ? ia : pool.length;
                const pb = ib >= 0 ? ib : pool.length;
                return pa !== pb ? pa - pb : a.localeCompare(b);
            });
            return out;
        }

        function renderSelectedSectionChips(sectionList) {
            if (!sectionsChipsEl) return;
            sectionsChipsEl.innerHTML = "";
            const normalized = Array.isArray(sectionList) ? sectionList : [];
            if (normalized.length <= 1 || normalized.join(",") === ALL_SECTIONS_VALUE) {
                sectionsChipsEl.classList.add("hidden");
                sectionsChipsEl.dataset.selectedSections = normalized.join(",");
                return;
            }
            sectionsChipsEl.classList.remove("hidden");
            sectionsChipsEl.dataset.selectedSections = normalized.join(",");
            const label = document.createElement("span");
            label.className = "text-[10px] font-bold text-neutral-500 uppercase tracking-wider mr-0.5";
            label.textContent = "Secciones:";
            sectionsChipsEl.appendChild(label);
            sectionList.forEach(function (sec) {
                const chip = document.createElement("span");
                chip.className = "inline-flex items-center gap-1 rounded-full bg-charcoal text-white px-2.5 py-0.5 text-[10px] font-bold";
                chip.dataset.sectionChip = sec;
                const textSpan = document.createElement("span");
                textSpan.textContent = "Sección " + sec;
                const removeBtn = document.createElement("button");
                removeBtn.type = "button";
                removeBtn.className = "ml-0.5 text-neutral-300 hover:text-white leading-none font-black";
                removeBtn.setAttribute("aria-label", "Quitar sección " + sec);
                removeBtn.textContent = "×";
                removeBtn.addEventListener("click", function () {
                    const remaining = sectionList.filter(function (item) { return item !== sec; });
                    applyExpandedSectionValue(remaining.join(","), true);
                });
                chip.append(textSpan, removeBtn);
                sectionsChipsEl.appendChild(chip);
            });
        }

        const customDropdownControllers = [];

        function closeAllCreatorDropdowns(exceptController) {
            customDropdownControllers.forEach(function (ctrl) {
                if (ctrl && ctrl !== exceptController) {
                    ctrl.close(false);
                }
            });
        }

        function syncAllCreatorDropdowns() {
            customDropdownControllers.forEach(function (ctrl) {
                if (ctrl) ctrl.sync();
            });
        }

        function createCreatorCustomDropdown(selectEl, kind) {
            if (!selectEl || selectEl.dataset.customDropdownBound === "1") {
                return null;
            }
            const fieldHost = selectEl.closest("[data-creator-select-field]") || selectEl.parentElement;
            if (!fieldHost) {
                return null;
            }
            selectEl.dataset.customDropdownBound = "1";
            selectEl.classList.add("is-enhanced");
            selectEl.setAttribute("tabindex", "-1");
            selectEl.setAttribute("aria-hidden", "true");

            const menuId = selectEl.id + "-listbox";
            const wrapper = document.createElement("div");
            wrapper.className = "creator-dropdown" + (kind === "section" ? " align-right" : "");
            wrapper.setAttribute("data-creator-dropdown", kind);

            const trigger = document.createElement("button");
            trigger.type = "button";
            trigger.className = "creator-dropdown-trigger";
            trigger.setAttribute("role", "combobox");
            trigger.setAttribute("aria-haspopup", "listbox");
            trigger.setAttribute("aria-expanded", "false");
            trigger.setAttribute("aria-controls", menuId);
            trigger.setAttribute("data-creator-dropdown-trigger", kind);

            const labelEl = fieldHost.querySelector('label[for="' + selectEl.id + '"]');
            if (labelEl) {
                if (!labelEl.id) {
                    labelEl.id = selectEl.id + "-label";
                }
                trigger.setAttribute("aria-labelledby", labelEl.id);
                labelEl.addEventListener("click", function (ev) {
                    ev.preventDefault();
                    if (!trigger.disabled) {
                        trigger.focus();
                        controller.toggle();
                    }
                });
            }

            const triggerLabel = document.createElement("span");
            triggerLabel.className = "creator-dropdown-trigger-label";
            const chevron = document.createElement("i");
            chevron.className = "fa-solid fa-chevron-down creator-dropdown-chevron";
            chevron.setAttribute("aria-hidden", "true");
            trigger.append(triggerLabel, chevron);

            const menu = document.createElement("div");
            menu.id = menuId;
            menu.className = "creator-dropdown-menu hidden";
            menu.setAttribute("role", "listbox");
            menu.setAttribute("data-dropdown-kind", kind);
            menu.setAttribute("data-creator-dropdown-menu", kind);

            wrapper.append(trigger, menu);
            selectEl.insertAdjacentElement("afterend", wrapper);

            const controller = {
                isOpen: false,
                sync: function () {
                    const isDisabled = Boolean(selectEl.disabled);
                    trigger.disabled = isDisabled;
                    trigger.setAttribute("aria-disabled", isDisabled ? "true" : "false");
                    if (isDisabled && this.isOpen) {
                        this.close(false);
                    }

                    const options = Array.prototype.slice.call(selectEl.options || []);
                    const selectedOption = options.find(function (opt) { return opt.selected; }) || options[0];
                    const selectedValue = String(selectEl.value || "").trim();
                    const placeholderOpt = options.find(function (opt) { return !String(opt.value || "").trim(); });
                    const displayText = selectedValue
                        ? ((selectedOption && selectedOption.textContent) || selectedValue)
                        : ((placeholderOpt && placeholderOpt.textContent) || (kind === "grade" ? "Seleccione un año" : "Seleccione una sección"));

                    triggerLabel.textContent = displayText;
                    trigger.classList.toggle("is-placeholder", !selectedValue);

                    menu.innerHTML = "";
                    const seenValues = new Set();
                    const selectable = options.filter(function (opt) {
                        const val = String(opt.value || "").trim();
                        if (!val || opt.hidden || opt.disabled) return false;
                        if (opt.getAttribute("data-expanded-sections") === "1") return false;
                        if (kind === "section") {
                            const isAllStandardOption = val === ALL_SECTIONS_VALUE;
                            if (!isAllStandardOption && (isTodasToken(val) || isTodasToken(opt.textContent))) {
                                return false;
                            }
                            if (!isAllStandardOption && STANDARD_SECTIONS.indexOf(val) < 0) {
                                return false;
                            }
                        }
                        if (seenValues.has(val)) return false;
                        seenValues.add(val);
                        return true;
                    });

                    if (!selectable.length) {
                        const empty = document.createElement("div");
                        empty.className = "creator-dropdown-empty";
                        empty.textContent = kind === "grade" ? "Sin años registrados" : "Sin secciones disponibles";
                        menu.appendChild(empty);
                        return;
                    }

                    selectable.forEach(function (opt) {
                        const optVal = String(opt.value || "").trim();
                        const optLabel = String(opt.textContent || optVal).trim();
                        const isSelected = optVal === selectedValue;

                        const btn = document.createElement("button");
                        btn.type = "button";
                        const isAllSectionsOpt = kind === "section" && optVal === ALL_SECTIONS_VALUE;
                        btn.className = "creator-dropdown-option" +
                            (isAllSectionsOpt ? " creator-dropdown-option-all" : "") +
                            (isSelected ? " is-selected" : "");
                        btn.setAttribute("role", "option");
                        btn.setAttribute("data-option-value", optVal);
                        if (isAllSectionsOpt) {
                            btn.setAttribute("data-all-sections-option", "1");
                        }
                        btn.setAttribute("aria-selected", isSelected ? "true" : "false");

                        const textSpan = document.createElement("span");
                        textSpan.className = "creator-dropdown-option-text";
                        textSpan.textContent = optLabel;

                        const checkSpan = document.createElement("span");
                        checkSpan.className = "creator-dropdown-option-check";
                        checkSpan.setAttribute("aria-hidden", "true");
                        checkSpan.innerHTML = '<i class="fa-solid fa-check"></i>';

                        btn.append(textSpan, checkSpan);
                        btn.addEventListener("click", function () {
                            const changed = selectEl.value !== optVal;
                            selectEl.value = optVal;
                            controller.close(true);
                            controller.sync();
                            if (changed) {
                                selectEl.dispatchEvent(new Event("change", { bubbles: true }));
                            }
                        });
                        menu.appendChild(btn);
                    });
                },
                open: function () {
                    if (selectEl.disabled) return;
                    closeAllCreatorDropdowns(this);
                    this.sync();
                    this.isOpen = true;
                    wrapper.classList.add("is-open");
                    menu.classList.remove("hidden");
                    trigger.setAttribute("aria-expanded", "true");

                    const rect = trigger.getBoundingClientRect();
                    const spaceBelow = window.innerHeight - rect.bottom;
                    const spaceAbove = rect.top;
                    wrapper.classList.toggle("open-up", spaceBelow < 220 && spaceAbove > spaceBelow);

                    const selectedBtn = menu.querySelector(".creator-dropdown-option.is-selected");
                    if (selectedBtn && typeof selectedBtn.scrollIntoView === "function") {
                        try { selectedBtn.scrollIntoView({ block: "nearest" }); } catch (_) {}
                    }
                },
                close: function (restoreFocus) {
                    if (!this.isOpen) return;
                    this.isOpen = false;
                    wrapper.classList.remove("is-open", "open-up");
                    menu.classList.add("hidden");
                    trigger.setAttribute("aria-expanded", "false");
                    if (restoreFocus) {
                        try { trigger.focus(); } catch (_) {}
                    }
                },
                toggle: function () {
                    if (this.isOpen) {
                        this.close(true);
                    } else {
                        this.open();
                    }
                },
                contains: function (node) {
                    return wrapper.contains(node);
                },
            };

            trigger.addEventListener("click", function (ev) {
                ev.preventDefault();
                controller.toggle();
            });

            trigger.addEventListener("keydown", function (ev) {
                if (ev.key === "ArrowDown" || ev.key === "ArrowUp" || ev.key === "Enter" || ev.key === " ") {
                    ev.preventDefault();
                    if (!controller.isOpen) {
                        controller.open();
                    }
                    const items = Array.prototype.slice.call(menu.querySelectorAll(".creator-dropdown-option"));
                    if (!items.length) return;
                    const activeIdx = items.findIndex(function (el) { return el.classList.contains("is-selected"); });
                    const targetIdx = activeIdx >= 0 ? activeIdx : (ev.key === "ArrowUp" ? items.length - 1 : 0);
                    try { items[targetIdx].focus(); } catch (_) {}
                } else if (ev.key === "Escape" && controller.isOpen) {
                    ev.preventDefault();
                    controller.close(true);
                }
            });

            menu.addEventListener("keydown", function (ev) {
                const items = Array.prototype.slice.call(menu.querySelectorAll(".creator-dropdown-option"));
                if (!items.length) return;
                const currentIdx = items.indexOf(document.activeElement);
                if (ev.key === "ArrowDown") {
                    ev.preventDefault();
                    const next = items[(currentIdx + 1 + items.length) % items.length];
                    if (next) next.focus();
                } else if (ev.key === "ArrowUp") {
                    ev.preventDefault();
                    const prev = items[(currentIdx - 1 + items.length) % items.length];
                    if (prev) prev.focus();
                } else if (ev.key === "Home") {
                    ev.preventDefault();
                    items[0].focus();
                } else if (ev.key === "End") {
                    ev.preventDefault();
                    items[items.length - 1].focus();
                } else if (ev.key === "Escape") {
                    ev.preventDefault();
                    controller.close(true);
                } else if (ev.key === "Tab") {
                    controller.close(false);
                }
            });

            customDropdownControllers.push(controller);
            controller.sync();
            return controller;
        }

        document.addEventListener("pointerdown", function (event) {
            const insideAny = customDropdownControllers.some(function (ctrl) {
                return ctrl && ctrl.contains(event.target);
            });
            if (!insideAny) {
                closeAllCreatorDropdowns(null);
            }
        });

        function applyExpandedSectionValue(rawValue, triggerChange) {
            if (!sectionSelect) return [];
            const selectedGrade = gradeSelect ? (gradeSelect.value || "").trim() : "";
            const expanded = expandSectionsInput(rawValue, selectedGrade);

            Array.prototype.slice
                .call(sectionSelect.querySelectorAll('option[data-expanded-sections="1"]'))
                .forEach(function (node) { node.remove(); });

            if (!expanded.length) {
                sectionSelect.value = "";
            } else if (expanded.length === 1) {
                const single = expanded[0];
                const exists = Array.prototype.some.call(sectionSelect.options, function (opt) {
                    return opt.value === single;
                });
                if (!exists && STANDARD_SECTIONS.indexOf(single) >= 0) {
                    const extraOpt = document.createElement("option");
                    extraOpt.value = single;
                    extraOpt.textContent = single;
                    sectionSelect.appendChild(extraOpt);
                }
                sectionSelect.value = STANDARD_SECTIONS.indexOf(single) >= 0 ? single : "";
            } else if (expanded.join(",") === ALL_SECTIONS_VALUE) {
                const hasAllOption = Array.prototype.some.call(sectionSelect.options, function (opt) {
                    return opt.value === ALL_SECTIONS_VALUE && opt.getAttribute("data-expanded-sections") !== "1";
                });
                if (!hasAllOption) {
                    const allOpt = document.createElement("option");
                    allOpt.value = ALL_SECTIONS_VALUE;
                    allOpt.textContent = ALL_SECTIONS_LABEL;
                    allOpt.setAttribute("data-all-sections-option", "1");
                    sectionSelect.appendChild(allOpt);
                }
                sectionSelect.value = ALL_SECTIONS_VALUE;
            } else {
                const canonical = expanded.join(",");
                const display = expanded.join(", ");
                const resolvedOpt = document.createElement("option");
                resolvedOpt.value = canonical;
                resolvedOpt.textContent = display;
                resolvedOpt.setAttribute("data-expanded-sections", "1");
                sectionSelect.appendChild(resolvedOpt);
                sectionSelect.value = canonical;
            }

            renderSelectedSectionChips(expanded);
            syncAllCreatorDropdowns();
            if (triggerChange) {
                syncStudentMeta();
                syncPublishButtonState();
                markDirtyAndPersist();
            }
            return expanded;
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
                renderSelectedSectionChips([]);
                syncAllCreatorDropdowns();
                syncStudentMeta();
                syncPublishButtonState();
                return;
            }
            const allowed = getAvailableSectionsForGrade(selectedGrade);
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
            if (allowed.length >= STANDARD_SECTIONS.length) {
                const allOpt = document.createElement("option");
                allOpt.value = ALL_SECTIONS_VALUE;
                allOpt.textContent = ALL_SECTIONS_LABEL;
                allOpt.setAttribute("data-all-sections-option", "1");
                sectionSelect.appendChild(allOpt);
            }
            const prevExpanded = expandSectionsInput(previousSection, selectedGrade).filter(function (s) {
                return allowed.indexOf(s) >= 0;
            });
            applyExpandedSectionValue(prevExpanded.join(","), false);
            syncAllCreatorDropdowns();
            syncStudentMeta();
            syncPublishButtonState();
        }
        if (gradeSelect) {
            createCreatorCustomDropdown(gradeSelect, "grade");
        }
        if (sectionSelect) {
            createCreatorCustomDropdown(sectionSelect, "section");
            sectionSelect.addEventListener("change", function () {
                const rawVal = (sectionSelect.value || "").trim();
                applyExpandedSectionValue(rawVal, false);
                syncStudentMeta();
                syncPublishButtonState();
            });
        }
        if (gradeSelect) {
            gradeSelect.addEventListener("change", syncSectionsForGrade);
            syncSectionsForGrade();
        }
        window.creatorSyncSectionsForGrade = syncSectionsForGrade;
        window.creatorSyncCustomSelects = syncAllCreatorDropdowns;
        window.creatorSetSectionValue = function (val) {
            return applyExpandedSectionValue(val, false);
        };
        window.creatorExpandSectionValue = function (val, grade) {
            return expandSectionsInput(val, grade || (gradeSelect ? gradeSelect.value : ""));
        };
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
        if (!root) return;
        state.suppressDirty = true;
        state.editingExamId = null;
        state.loadedExistingExamId = null;
        state.draftToken = generateDraftToken();
        state.editingLinkToken = "";
        state.editingOriginalDate = "";
        state.tempTitle = "";
        state.dirty = false;
        state.hasUserModifiedSinceLoad = false;
        state.allowLeaveBypass = false;
        state.historyGuardArmed = false;
        state.lastServerSavedSig = "";
        state.lastUnloadSaveAt = 0;
        state.lastUnloadSaveSig = "";
        window.clearTimeout(state.autosaveTimer);
        clearFeedbackBanner();
        const heading = document.getElementById("creator-page-heading");
        const subtitle = document.getElementById("creator-page-subtitle");
        if (heading) heading.textContent = "Creador de Exámenes";
        if (subtitle) subtitle.textContent = "Diseña la evaluación por secciones, con ocho tipos de pregunta y simulación del estudiante.";
        const titleField = document.getElementById("creator-title");
        const maxScoreField = document.getElementById("creator-max-score");
        if (titleField) titleField.value = "";
        syncThresholdSelectorUI(DEFAULT_MAX_SCORE);
        if (typeof window.creatorSetSectionValue === "function") {
            window.creatorSetSectionValue("");
        }
        if (typeof window.creatorSyncCustomSelects === "function") {
            window.creatorSyncCustomSelects();
        }
        setAutosaveStatus("Autoguardado activo", "neutral");
        enforceDateMinConstraint();
        if (sectionsContainer) {
            sectionsContainer.innerHTML = "";
            addSection("simple", false);
            rebalanceAllToExamMax();
        }
        state.suppressDirty = false;
        updateTotals();
        syncStudentMeta();
    }

    function loadExamIntoCreator(examData) {
        if (!root || !examData) return;
        if (examData.state && examData.state !== "draft") {
            showFeedback(
                "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                "error"
            );
            return;
        }
        state.suppressDirty = true;
        state.editingExamId = examData.id || null;
        state.loadedExistingExamId = examData.id || null;
        state.draftToken = String(examData.draft_token || "").trim() ||
            (examData.id ? (state.draftToken || generateDraftToken()) : generateDraftToken());
        state.tempTitle = isTemporaryDraftTitle(examData.title) ? String(examData.title || "").trim() : "";
        state.hasUserModifiedSinceLoad = false;
        state.dirty = false;
        state.allowLeaveBypass = false;
        state.editingOriginalDate = examData.date || "";
        state.lastUnloadSaveAt = 0;
        state.lastUnloadSaveSig = "";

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
        const maxScoreEl = document.getElementById("creator-max-score");

        state.editingLinkToken = examData.link_token || "";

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
            if (typeof window.creatorSetSectionValue === "function") {
                window.creatorSetSectionValue(examData.section);
            } else {
                setSelectValueWithFallback(sectionEl, examData.section);
            }
        }
        if (typeof window.creatorSyncCustomSelects === "function") {
            window.creatorSyncCustomSelects();
        }
        if (dateEl && examData.date) {
            const activeToday = getActiveTodayIso();
            dateEl.setAttribute("min", activeToday);
            dateEl.value = (activeToday && examData.date < activeToday) ? activeToday : examData.date;
        }
        if (durationEl && examData.duration) durationEl.value = String(examData.duration);
        if (maxScoreEl) {
            const loadedMax = normalizeThresholdScore(
                examData.max_score_es || examData.max_score || DEFAULT_MAX_SCORE
            );
            syncThresholdSelectorUI(loadedMax);
        }

        if (sectionsContainer) {
            sectionsContainer.innerHTML = "";
        }
        const sections = Array.isArray(examData.sections) ? examData.sections : [];
        if (!sections.length) {
            addSection("simple", false);
        } else {
            sections.forEach(function (secData) {
                const rawMedia = Array.isArray(secData.media) ? secData.media : [];
                const rawQuestions = Array.isArray(secData.questions) ? secData.questions : [];
                let inferredType = secData.type;
                if (!LABELS[inferredType]) {
                    if (rawMedia.length > 0) {
                        inferredType = "multimedia";
                    } else if (rawQuestions.length > 0 && LABELS[rawQuestions[0].type]) {
                        inferredType = rawQuestions[0].type;
                    } else {
                        inferredType = "simple";
                    }
                }
                const secType = LABELS[inferredType] ? inferredType : "simple";
                addSection(secType, false);
                const sectionElNode = sectionsContainer.lastElementChild;
                if (!sectionElNode) return;
                const secTitleInput = sectionElNode.querySelector("[data-section-title]");
                if (secTitleInput && secData.title) {
                    secTitleInput.value = secData.title;
                }
                const mediaList = Array.isArray(secData.media) ? secData.media : [];
                mediaList.forEach(function (m) {
                    addSectionMediaRow(
                        sectionElNode,
                        m.kind || "imagen",
                        m.url || "",
                        m.title || "",
                        m.file_path || ""
                    );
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
                    if (pointsEl && qData.points !== undefined && qData.points !== null) {
                        const loadedPts = parsePointsValue(qData.points_es || qData.points);
                        if (!Number.isNaN(loadedPts) && loadedPts >= 0) {
                            pointsEl.value = formatNumber(loadedPts);
                            if (toCents(loadedPts) >= MIN_POINTS_CENTS) {
                                card.dataset.lastValidPointsCents = String(toCents(loadedPts));
                            }
                        } else {
                            pointsEl.value = formatNumber(nextDefaultQuestionPoints());
                        }
                    }
                    setCardPointsManual(
                        card,
                        qData.points_manual !== undefined ? Boolean(qData.points_manual) : false
                    );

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

                    if (qData.media && (qData.media.url || qData.media.file_path)) {
                        const mk = card.querySelector("[data-media-kind]");
                        const mu = card.querySelector("[data-media-url]");
                        const mt = card.querySelector("[data-media-title]");
                        const mfp = card.querySelector("[data-media-file-path]");
                        if (mk && qData.media.kind) mk.value = qData.media.kind;
                        if (mu) mu.value = qData.media.url || "";
                        if (mt) mt.value = qData.media.title || "";
                        if (mfp) mfp.value = qData.media.file_path || "";
                        setQuestionMediaExpanded(card, true);
                        updateQuestionMediaVisual(card);
                    }
                });
            });
        }
        const loadedTotalCents = Array.prototype.slice
            .call(root.querySelectorAll("[data-question]"))
            .reduce(function (acc, c) { return acc + getCardPointsCents(c); }, 0);
        const expectedTargetCents = toCents(getTargetMaxScore());
        const hasAnyManualLoaded = Array.prototype.slice
            .call(root.querySelectorAll("[data-question]"))
            .some(isCardPointsManual);
        if (
            root.querySelectorAll("[data-question]").length > 0 &&
            loadedTotalCents !== expectedTargetCents &&
            !hasAnyManualLoaded &&
            !examData._fromLocalSnapshot
        ) {
            rebalanceAllToExamMax();
        } else {
            syncSectionPointsDisplays();
        }
        state.suppressDirty = false;
        updateTotals();
        syncStudentMeta();
        if (examData.id && !examData._fromLocalSnapshot) {
            const existingSnap = readRecoverySnapshot();
            if (
                existingSnap &&
                (
                    existingSnap.synced === true ||
                    (existingSnap.editingExamId && String(existingSnap.editingExamId) !== String(examData.id)) ||
                    (!existingSnap.editingExamId && (!existingSnap.draftToken || existingSnap.draftToken !== state.draftToken))
                )
            ) {
                clearRecoverySnapshot();
            }
            state.lastServerSavedSig = computeDraftPayloadSignature(collectPayload({ keepEmptySections: true }));
            syncCreatorUrlWithDraftId(examData.id);
        }
    }

    function handlePointerDown(event) {
        const input = event.target.closest("[data-select-correct]");
        if (!input || input.type !== "radio") {
            return;
        }
        input.dataset.wasChecked = input.checked ? "true" : "false";
    }

    function openAddMenu(targetSection) {
        if (!addMenu) return;
        if (targetSection && !isMultimediaSection(targetSection)) {
            const initialType = getSectionInitialQuestionType(targetSection);
            addQuestionItem(targetSection, initialType, true);
            markDirtyAndPersist();
            return;
        }
        state.addMenuTargetSection = targetSection || null;
        const isInSection = Boolean(state.addMenuTargetSection);
        const multimediaBtn = addMenu.querySelector("[data-multimedia-option]");
        if (multimediaBtn) {
            multimediaBtn.classList.toggle("hidden", isInSection);
            multimediaBtn.disabled = isInSection;
        }
        addMenu.setAttribute("data-menu-mode", isInSection ? "question" : "section");
        addMenu.classList.remove("hidden");
    }

    function closeAddMenu() {
        if (!addMenu) return;
        addMenu.classList.add("hidden");
        state.addMenuTargetSection = null;
    }

    function setQuestionMediaExpanded(card, expanded) {
        if (!card) return;
        const panel = card.querySelector("[data-question-media-panel]");
        const toggleBtn = card.querySelector('[data-action="toggle-question-media"]');
        const label = card.querySelector("[data-question-media-toggle-label]");
        if (panel) {
            panel.classList.toggle("hidden", !expanded);
        }
        if (toggleBtn) {
            toggleBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
        }
        if (label) {
            label.textContent = expanded ? "Ocultar multimedia" : "Adjuntar multimedia (opcional)";
        }
    }

    function renderMediaPreviewInto(previewEl, rawUrl, rawKind, rawTitle) {
        if (!previewEl) return;
        const url = String(rawUrl || "").trim();
        previewEl.innerHTML = "";
        if (!url) {
            previewEl.classList.add("hidden");
            return;
        }
        const lower = url.toLowerCase().split("?")[0].split("#")[0];
        const kind = String(rawKind || "").toLowerCase();
        const isImg = kind === "imagen" || /\.(jpg|jpeg|jfif|png|gif|webp|bmp)$/.test(lower);
        const isPdf = /\.pdf$/.test(lower);
        const isAudio = kind === "audio" || /\.(mp3|wav|ogg|m4a|aac)$/.test(lower);
        const isVideo = kind === "video" || /\.(mp4|webm|mov)$/.test(lower);

        previewEl.classList.remove("hidden");
        if (isImg) {
            const img = document.createElement("img");
            img.src = url;
            img.alt = rawTitle || "Vista previa de imagen";
            img.className = "max-h-36 rounded-lg border border-neutral-200 bg-neutral-50 object-contain";
            img.loading = "lazy";
            const openLink = document.createElement("a");
            openLink.href = url;
            openLink.target = "_blank";
            openLink.rel = "noopener";
            openLink.className = "inline-flex items-center gap-1 text-[10px] font-bold text-loyola hover:underline mt-1";
            openLink.innerHTML = '<i class="fa-solid fa-arrow-up-right-from-square text-[9px]" aria-hidden="true"></i> Abrir imagen';
            previewEl.append(img, openLink);
        } else if (isPdf) {
            const bar = document.createElement("div");
            bar.className = "flex items-center justify-between gap-2 rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 text-[11px]";
            const info = document.createElement("div");
            info.className = "flex items-center gap-2 min-w-0";
            info.innerHTML = '<i class="fa-solid fa-file-pdf text-loyola text-sm shrink-0" aria-hidden="true"></i>';
            const nameSpan = document.createElement("span");
            nameSpan.className = "font-bold text-neutral-800 truncate";
            nameSpan.textContent = rawTitle || url.split("/").pop() || "Documento PDF";
            info.appendChild(nameSpan);
            const openLink = document.createElement("a");
            openLink.href = url;
            openLink.target = "_blank";
            openLink.rel = "noopener";
            openLink.className = "shrink-0 inline-flex items-center gap-1 text-[10px] font-bold text-loyola hover:underline";
            openLink.innerHTML = '<i class="fa-solid fa-arrow-up-right-from-square text-[9px]" aria-hidden="true"></i> Ver PDF';
            bar.append(info, openLink);
            previewEl.appendChild(bar);
        } else if (isAudio) {
            const audio = document.createElement("audio");
            audio.controls = true;
            audio.preload = "metadata";
            audio.src = url;
            audio.className = "w-full max-w-sm";
            previewEl.appendChild(audio);
        } else if (isVideo) {
            const video = document.createElement("video");
            video.controls = true;
            video.preload = "metadata";
            video.src = url;
            video.className = "max-h-40 rounded-lg border border-neutral-200 bg-black";
            previewEl.appendChild(video);
        } else {
            const link = document.createElement("a");
            link.href = url;
            link.target = "_blank";
            link.rel = "noopener";
            link.className = "inline-flex items-center gap-1.5 text-[11px] font-bold text-loyola hover:underline";
            link.innerHTML = '<i class="fa-solid fa-paperclip text-[10px]" aria-hidden="true"></i>';
            const label = document.createElement("span");
            label.textContent = rawTitle || "Abrir recurso adjunto";
            link.appendChild(label);
            previewEl.appendChild(link);
        }
    }

    function updateQuestionMediaVisual(card) {
        if (!card) return;
        const urlInput = card.querySelector("[data-media-url]");
        const fpInput = card.querySelector("[data-media-file-path]");
        const kindInput = card.querySelector("[data-media-kind]");
        const titleInput = card.querySelector("[data-media-title]");
        const chip = card.querySelector("[data-media-file-chip]");
        const nameEl = card.querySelector("[data-media-file-name]");
        const badge = card.querySelector("[data-question-media-badge]");
        const previewEl = card.querySelector("[data-media-preview]");
        const rawUrl = urlInput ? urlInput.value.trim() : "";
        const hasUrl = Boolean(rawUrl);
        const filePath = fpInput ? fpInput.value.trim() : "";
        const hasLocal = Boolean(filePath);
        if (chip && nameEl) {
            chip.classList.toggle("hidden", !hasLocal);
            if (hasLocal) {
                const displayName = (titleInput && titleInput.value.trim()) || filePath.split("/").pop() || "Archivo cargado";
                nameEl.textContent = displayName;
            }
        }
        if (badge) {
            badge.classList.toggle("hidden", !(hasUrl || hasLocal));
        }
        const effectiveUrl = rawUrl || (filePath ? ("/media/" + filePath.replace(/^\/+/, "")) : "");
        renderMediaPreviewInto(
            previewEl,
            effectiveUrl,
            kindInput ? kindInput.value : "",
            titleInput ? titleInput.value.trim() : ""
        );
    }

    function getMediaMaxUploadBytes() {
        const raw = root && root.dataset ? root.dataset.mediaMaxBytes : "";
        if (raw !== "" && raw != null) {
            const parsed = Number(raw);
            if (Number.isFinite(parsed) && parsed >= 0) {
                return Math.floor(parsed);
            }
        }
        return DEFAULT_MEDIA_MAX_UPLOAD_BYTES;
    }

    function getMediaChunkBytes() {
        const raw = root && root.dataset ? root.dataset.mediaChunkBytes : "";
        if (raw !== "" && raw != null) {
            const parsed = Number(raw);
            if (Number.isFinite(parsed) && parsed >= 65536) {
                return Math.floor(parsed);
            }
        }
        return DEFAULT_MEDIA_CHUNK_BYTES;
    }

    function formatBytes(bytes) {
        const value = Math.max(0, Number(bytes) || 0);
        const gb = 1024 * 1024 * 1024;
        const mb = 1024 * 1024;
        const kb = 1024;
        if (value >= gb) {
            return (value / gb).toFixed(2).replace(/\.?0+$/, "") + " GB";
        }
        if (value >= mb) {
            return (value / mb).toFixed(1).replace(/\.0$/, "") + " MB";
        }
        if (value >= kb) {
            return Math.round(value / kb) + " KB";
        }
        return value + " B";
    }

    function formatUploadLimit(bytes) {
        const gb = 1024 * 1024 * 1024;
        const mb = 1024 * 1024;
        if (bytes >= gb) {
            const val = bytes / gb;
            return (Math.abs(val - Math.round(val)) < 0.01 ? String(Math.round(val)) : val.toFixed(1)) + " GB";
        }
        if (bytes >= mb) {
            return Math.max(1, Math.round(bytes / mb)) + " MB";
        }
        return formatBytes(bytes);
    }

    function mediaUploadHintText() {
        const maxBytes = getMediaMaxUploadBytes();
        const limitPart =
            maxBytes > 0
                ? " (admite archivos > 1 GB, máx. " + formatUploadLimit(maxBytes) + ")"
                : " (sin límite de tamaño)";
        return "JPG, JPEG, PNG, WEBP, GIF, MP3, WAV, OGG, M4A, MP4, WEBM, PDF o TXT" + limitPart;
    }

    function getFileExtension(filename) {
        const name = String(filename || "").trim().toLowerCase();
        const dotIdx = name.lastIndexOf(".");
        return dotIdx >= 0 ? name.slice(dotIdx) : "";
    }

    function validateMediaFile(file) {
        if (!file || !file.name) {
            return "Selecciona o arrastra un archivo multimedia válido.";
        }
        const ext = getFileExtension(file.name);
        if (MEDIA_ALLOWED_EXTENSIONS.indexOf(ext) === -1) {
            return (
                "Tipo de archivo no permitido. Usa imágenes (JPG, JPEG, PNG, WEBP, GIF, BMP), " +
                "audio (MP3, WAV, OGG, M4A, AAC), video (MP4, WEBM, MOV), PDF o TXT."
            );
        }
        const normType = String(file.type || "").split(";")[0].trim().toLowerCase();
        if (normType && MEDIA_DISALLOWED_MIME_TYPES.indexOf(normType) !== -1) {
            return "Formato MIME no permitido (" + normType + ").";
        }
        if (typeof file.size === "number" && file.size <= 0) {
            return "El archivo está vacío.";
        }
        const maxBytes = getMediaMaxUploadBytes();
        if (maxBytes > 0 && typeof file.size === "number" && file.size > maxBytes) {
            return "El archivo supera el límite permitido (" + formatUploadLimit(maxBytes) + ").";
        }
        return null;
    }

    function setUploadStatus(container, message, tone) {
        const statusEl = container && container.querySelector("[data-media-upload-status]");
        if (!statusEl) return;
        statusEl.innerHTML = "";
        statusEl._progressRefs = null;
        if (!message) {
            statusEl.textContent = "";
            statusEl.className = "hidden text-[10px] font-bold";
            return;
        }
        statusEl.textContent = message;
        statusEl.className = "text-[10px] font-bold " + (
            tone === "error"
                ? "text-red-700"
                : tone === "success"
                    ? "text-emerald-700"
                    : "text-neutral-600"
        );
    }

    function setUploadProgress(container, opts) {
        const statusEl = container && container.querySelector("[data-media-upload-status]");
        if (!statusEl) return;
        const filename = (opts && opts.filename) || "Archivo";
        const loaded = Math.max(0, Number(opts && opts.loaded) || 0);
        const total = Math.max(0, Number(opts && opts.total) || 0);
        const rawPercent = total > 0 ? (loaded / total) * 100 : (Number(opts && opts.percent) || 0);
        const percent = Math.max(0, Math.min(100, Math.round(rawPercent)));
        const phase = (opts && opts.phase) || "uploading";
        const fileIndex = Number(opts && opts.fileIndex) || 1;
        const fileTotal = Number(opts && opts.fileTotal) || 1;
        const chunked = Boolean(opts && opts.chunked);
        const onCancel = opts && typeof opts.onCancel === "function" ? opts.onCancel : null;

        let refs = statusEl._progressRefs;
        if (!refs || !statusEl.contains(refs.wrap)) {
            statusEl.innerHTML = "";
            statusEl.className = "text-[10px] font-bold text-neutral-700";

            const wrap = document.createElement("div");
            wrap.className = "rounded-lg border border-neutral-200 bg-neutral-50 px-3 py-2 space-y-1.5";

            const topRow = document.createElement("div");
            topRow.className = "flex items-center justify-between gap-2";

            const titleWrap = document.createElement("div");
            titleWrap.className = "flex items-center gap-1.5 min-w-0";

            const spinner = document.createElement("i");
            spinner.className = "fa-solid fa-spinner fa-spin text-loyola shrink-0";

            const labelEl = document.createElement("span");
            labelEl.className = "truncate text-neutral-800";

            titleWrap.appendChild(spinner);
            titleWrap.appendChild(labelEl);

            const cancelBtn = document.createElement("button");
            cancelBtn.type = "button";
            cancelBtn.className = "text-[10px] font-bold text-red-700 hover:underline shrink-0";
            cancelBtn.textContent = "Cancelar";

            topRow.appendChild(titleWrap);
            topRow.appendChild(cancelBtn);

            const barTrack = document.createElement("div");
            barTrack.className = "w-full h-1.5 bg-neutral-200 rounded-full overflow-hidden";

            const barFill = document.createElement("div");
            barFill.className = "h-full bg-loyola rounded-full transition-all duration-150";
            barFill.style.width = "0%";
            barTrack.appendChild(barFill);

            const bottomRow = document.createElement("div");
            bottomRow.className = "flex items-center justify-between gap-2 text-[10px] font-medium text-neutral-500";

            const detailEl = document.createElement("span");
            const percentEl = document.createElement("span");
            percentEl.className = "font-bold text-neutral-700 tabular-nums";

            bottomRow.appendChild(detailEl);
            bottomRow.appendChild(percentEl);

            wrap.appendChild(topRow);
            wrap.appendChild(barTrack);
            wrap.appendChild(bottomRow);
            statusEl.appendChild(wrap);

            refs = {
                wrap: wrap,
                labelEl: labelEl,
                cancelBtn: cancelBtn,
                barFill: barFill,
                detailEl: detailEl,
                percentEl: percentEl,
                onCancel: null,
            };
            cancelBtn.addEventListener("click", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                if (typeof refs.onCancel === "function") {
                    cancelBtn.disabled = true;
                    cancelBtn.textContent = "Cancelando...";
                    refs.onCancel();
                }
            });
            statusEl._progressRefs = refs;
        }

        refs.onCancel = onCancel;
        const prefix = fileTotal > 1 ? "(" + fileIndex + "/" + fileTotal + ") " : "";
        const phaseText =
            phase === "finalizing"
                ? "Ensamblando archivo en el servidor..."
                : "Subiendo " + filename;
        refs.labelEl.textContent = prefix + phaseText;
        refs.barFill.style.width = percent + "%";
        const modeTag = chunked ? " · Carga por fragmentos" : "";
        refs.detailEl.textContent =
            (total > 0 ? formatBytes(loaded) + " / " + formatBytes(total) : formatBytes(loaded)) + modeTag;
        refs.percentEl.textContent = percent + "%";
        if (phase === "finalizing" || !onCancel) {
            refs.cancelBtn.classList.add("hidden");
        } else {
            refs.cancelBtn.classList.remove("hidden");
            refs.cancelBtn.disabled = false;
            refs.cancelBtn.textContent = "Cancelar";
        }
    }

    function createUploadController() {
        return {
            aborted: false,
            activeXhr: null,
            uploadId: null,
            abort: function () {
                this.aborted = true;
                if (this.activeXhr) {
                    try {
                        this.activeXhr.abort();
                    } catch (_) {
                        // Ignore abort errors on already-settled XHR
                    }
                }
            },
        };
    }

    function makeAbortError() {
        const err = new Error("Carga cancelada.");
        err.isAbort = true;
        return err;
    }

    function xhrPost(url, options) {
        const opts = options || {};
        const controller = opts.controller || null;
        return new Promise(function (resolve, reject) {
            if (controller && controller.aborted) {
                reject(makeAbortError());
                return;
            }
            const xhr = new XMLHttpRequest();
            xhr.open("POST", url, true);
            xhr.withCredentials = true;
            const csrfToken = getCsrfToken();
            if (csrfToken) {
                xhr.setRequestHeader("X-CSRFToken", csrfToken);
            }
            const headers = opts.headers || {};
            Object.keys(headers).forEach(function (key) {
                xhr.setRequestHeader(key, headers[key]);
            });
            if (controller) {
                controller.activeXhr = xhr;
            }
            if (typeof opts.onUploadProgress === "function" && xhr.upload) {
                xhr.upload.addEventListener("progress", function (event) {
                    if (event.lengthComputable) {
                        opts.onUploadProgress(event.loaded, event.total);
                    }
                });
            }
            xhr.addEventListener("load", function () {
                if (controller && controller.activeXhr === xhr) {
                    controller.activeXhr = null;
                }
                let data = null;
                try {
                    data = JSON.parse(xhr.responseText || "null");
                } catch (_) {
                    data = null;
                }
                resolve({
                    ok: xhr.status >= 200 && xhr.status < 300,
                    status: xhr.status,
                    data: data,
                });
            });
            xhr.addEventListener("error", function () {
                if (controller && controller.activeXhr === xhr) {
                    controller.activeXhr = null;
                }
                reject(new Error("Error de conexión al subir el archivo multimedia."));
            });
            xhr.addEventListener("abort", function () {
                if (controller && controller.activeXhr === xhr) {
                    controller.activeXhr = null;
                }
                reject(makeAbortError());
            });
            xhr.send(opts.body || null);
        });
    }

    function sendChunkAbort(chunkUploadUrl, uploadId) {
        if (!chunkUploadUrl || !uploadId) return;
        const csrfToken = getCsrfToken();
        const headers = { "Content-Type": "application/json" };
        if (csrfToken) {
            headers["X-CSRFToken"] = csrfToken;
        }
        try {
            fetch(chunkUploadUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: headers,
                body: JSON.stringify({ action: "abort", upload_id: uploadId }),
            }).catch(function () {});
        } catch (_) {
            // Best-effort cleanup
        }
    }

    function waitMs(ms) {
        return new Promise(function (resolve) {
            window.setTimeout(resolve, ms);
        });
    }

    async function uploadLocalMediaFile(file, options) {
        const opts = options || {};
        const onProgress = typeof opts.onProgress === "function" ? opts.onProgress : null;
        const controller = opts.controller || createUploadController();

        const validationError = validateMediaFile(file);
        if (validationError) {
            throw new Error(validationError);
        }

        const uploadUrl = root && root.dataset.mediaUploadUrl;
        const chunkUploadUrl = root && root.dataset.mediaChunkUploadUrl;
        if (!uploadUrl && !chunkUploadUrl) {
            throw new Error("El endpoint de carga multimedia no está configurado.");
        }

        const chunkBytes = getMediaChunkBytes();
        const useChunked = Boolean(chunkUploadUrl) && (file.size > chunkBytes || !uploadUrl);
        state.activeUploads += 1;
        let activeUploadId = null;

        try {
            if (!useChunked) {
                if (onProgress) {
                    onProgress({
                        loaded: 0,
                        total: file.size,
                        percent: 0,
                        phase: "uploading",
                        chunked: false,
                    });
                }
                const formData = new FormData();
                formData.append("file", file);
                const res = await xhrPost(uploadUrl, {
                    body: formData,
                    controller: controller,
                    onUploadProgress: function (loaded, total) {
                        if (onProgress) {
                            const effectiveTotal = file.size || total || 1;
                            const cappedLoaded = Math.min(effectiveTotal, loaded);
                            onProgress({
                                loaded: cappedLoaded,
                                total: effectiveTotal,
                                percent: (cappedLoaded / effectiveTotal) * 100,
                                phase: "uploading",
                                chunked: false,
                            });
                        }
                    },
                });
                if (!res.ok || !res.data || !res.data.ok) {
                    throw new Error(
                        (res.data && res.data.error) ||
                            (res.status === 413
                                ? "El servidor rechazó el tamaño del archivo (HTTP 413)."
                                : "No se pudo subir el archivo multimedia.")
                    );
                }
                return res.data;
            }

            const totalChunks = Math.max(1, Math.ceil(file.size / chunkBytes));
            if (onProgress) {
                onProgress({
                    loaded: 0,
                    total: file.size,
                    percent: 0,
                    phase: "uploading",
                    chunked: true,
                });
            }

            const initRes = await xhrPost(chunkUploadUrl, {
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    action: "init",
                    filename: file.name,
                    size: file.size,
                    content_type: file.type || "",
                    total_chunks: totalChunks,
                }),
                controller: controller,
            });
            if (!initRes.ok || !initRes.data || !initRes.data.ok || !initRes.data.upload_id) {
                throw new Error(
                    (initRes.data && initRes.data.error) ||
                        "No se pudo iniciar la carga por fragmentos."
                );
            }
            activeUploadId = initRes.data.upload_id;
            controller.uploadId = activeUploadId;

            for (let chunkIndex = 0; chunkIndex < totalChunks; chunkIndex += 1) {
                if (controller.aborted) {
                    throw makeAbortError();
                }
                const start = chunkIndex * chunkBytes;
                const end = Math.min(file.size, start + chunkBytes);
                const chunkLen = end - start;
                const blobSlice = file.slice(start, end);

                let attempt = 0;
                let uploadedChunk = false;
                let lastError = null;
                while (attempt < 3 && !uploadedChunk) {
                    attempt += 1;
                    if (controller.aborted) {
                        throw makeAbortError();
                    }
                    const chunkForm = new FormData();
                    chunkForm.append("action", "chunk");
                    chunkForm.append("upload_id", activeUploadId);
                    chunkForm.append("chunk_index", String(chunkIndex));
                    chunkForm.append("chunk", blobSlice, file.name);

                    try {
                        const chunkRes = await xhrPost(chunkUploadUrl, {
                            body: chunkForm,
                            controller: controller,
                            onUploadProgress: function (loaded) {
                                if (onProgress) {
                                    const overallLoaded = Math.min(file.size, start + Math.min(chunkLen, loaded));
                                    onProgress({
                                        loaded: overallLoaded,
                                        total: file.size,
                                        percent: (overallLoaded / file.size) * 100,
                                        phase: "uploading",
                                        chunked: true,
                                    });
                                }
                            },
                        });
                        if (chunkRes.ok && chunkRes.data && chunkRes.data.ok) {
                            uploadedChunk = true;
                            if (onProgress) {
                                onProgress({
                                    loaded: end,
                                    total: file.size,
                                    percent: (end / file.size) * 100,
                                    phase: "uploading",
                                    chunked: true,
                                });
                            }
                        } else {
                            lastError = new Error(
                                (chunkRes.data && chunkRes.data.error) ||
                                    "Error al subir un fragmento del archivo."
                            );
                            if (chunkRes.status >= 400 && chunkRes.status < 500) {
                                throw lastError;
                            }
                        }
                    } catch (err) {
                        if (err && err.isAbort) {
                            throw err;
                        }
                        lastError = err;
                        if (attempt >= 3) {
                            throw lastError;
                        }
                    }
                    if (!uploadedChunk && attempt < 3) {
                        await waitMs(attempt * 800);
                    }
                }
                if (!uploadedChunk) {
                    throw lastError || new Error("Error al subir un fragmento del archivo.");
                }
            }

            if (onProgress) {
                onProgress({
                    loaded: file.size,
                    total: file.size,
                    percent: 100,
                    phase: "finalizing",
                    chunked: true,
                });
            }

            const completeRes = await xhrPost(chunkUploadUrl, {
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    action: "complete",
                    upload_id: activeUploadId,
                }),
                controller: controller,
            });
            if (!completeRes.ok || !completeRes.data || !completeRes.data.ok) {
                throw new Error(
                    (completeRes.data && completeRes.data.error) ||
                        "No se pudo completar el ensamblaje del archivo."
                );
            }
            activeUploadId = null;
            return completeRes.data;
        } catch (err) {
            if (activeUploadId) {
                sendChunkAbort(chunkUploadUrl, activeUploadId);
            }
            throw err;
        } finally {
            state.activeUploads = Math.max(0, state.activeUploads - 1);
        }
    }

    async function handleMediaFilesForTarget(files, dropzone) {
        if (!files || !files.length || !dropzone) return;
        const scope = dropzone.getAttribute("data-dropzone-scope") || "question";
        const fileList = Array.prototype.slice.call(files);

        if (scope === "section") {
            const section = dropzone.closest("[data-section]");
            if (!section) return;
            if (section._activeUploadController) {
                section._activeUploadController.abort();
            }
            const controller = createUploadController();
            section._activeUploadController = controller;
            let uploadedCount = 0;
            try {
                for (let i = 0; i < fileList.length; i += 1) {
                    const currentFile = fileList[i];
                    const data = await uploadLocalMediaFile(currentFile, {
                        controller: controller,
                        onProgress: function (info) {
                            setUploadProgress(section, {
                                filename: currentFile.name,
                                loaded: info.loaded,
                                total: info.total,
                                percent: info.percent,
                                phase: info.phase,
                                chunked: info.chunked,
                                fileIndex: i + 1,
                                fileTotal: fileList.length,
                                onCancel: function () {
                                    controller.abort();
                                },
                            });
                        },
                    });
                    addSectionMediaRow(
                        section,
                        data.kind || "document",
                        data.url || "",
                        data.title || currentFile.name,
                        data.file_path || ""
                    );
                    uploadedCount += 1;
                }
                setUploadStatus(
                    section,
                    uploadedCount === 1
                        ? "Archivo multimedia cargado correctamente."
                        : uploadedCount + " archivos multimedia cargados correctamente.",
                    "success"
                );
                markDirtyAndPersist();
            } catch (err) {
                if (err && err.isAbort) {
                    setUploadStatus(section, "Carga cancelada.", "info");
                } else {
                    setUploadStatus(section, (err && err.message) || "Error al subir el archivo.", "error");
                }
            } finally {
                if (section._activeUploadController === controller) {
                    section._activeUploadController = null;
                }
            }
            return;
        }

        if (scope === "section-row") {
            const row = dropzone.closest("[data-section-media-row]");
            const section = dropzone.closest("[data-section]");
            if (!row) return;
            if (section && section._activeUploadController) {
                section._activeUploadController.abort();
            }
            const controller = createUploadController();
            if (section) {
                section._activeUploadController = controller;
            }
            const currentFile = fileList[0];
            try {
                const data = await uploadLocalMediaFile(currentFile, {
                    controller: controller,
                    onProgress: function (info) {
                        setUploadProgress(section, {
                            filename: currentFile.name,
                            loaded: info.loaded,
                            total: info.total,
                            percent: info.percent,
                            phase: info.phase,
                            chunked: info.chunked,
                            onCancel: function () {
                                controller.abort();
                            },
                        });
                    },
                });
                const kindEl = row.querySelector("[data-media-kind]");
                const urlEl = row.querySelector("[data-media-url]");
                const titleEl = row.querySelector("[data-media-title]");
                const fpEl = row.querySelector("[data-media-file-path]");
                if (kindEl && data.kind) kindEl.value = data.kind;
                if (urlEl) urlEl.value = data.url || "";
                if (titleEl && !titleEl.value.trim()) titleEl.value = data.title || currentFile.name;
                if (fpEl) fpEl.value = data.file_path || "";
                updateSectionMediaRowVisual(row);
                setUploadStatus(section, "Archivo cargado: " + (data.filename || currentFile.name), "success");
                markDirtyAndPersist();
            } catch (err) {
                if (err && err.isAbort) {
                    setUploadStatus(section, "Carga cancelada.", "info");
                } else {
                    setUploadStatus(section, (err && err.message) || "Error al subir el archivo.", "error");
                }
            } finally {
                if (section && section._activeUploadController === controller) {
                    section._activeUploadController = null;
                }
            }
            return;
        }

        const card = dropzone.closest("[data-question]");
        if (!card) return;
        setQuestionMediaExpanded(card, true);
        if (card._activeUploadController) {
            card._activeUploadController.abort();
        }
        const controller = createUploadController();
        card._activeUploadController = controller;
        const currentFile = fileList[0];
        try {
            const data = await uploadLocalMediaFile(currentFile, {
                controller: controller,
                onProgress: function (info) {
                    setUploadProgress(card, {
                        filename: currentFile.name,
                        loaded: info.loaded,
                        total: info.total,
                        percent: info.percent,
                        phase: info.phase,
                        chunked: info.chunked,
                        onCancel: function () {
                            controller.abort();
                        },
                    });
                },
            });
            const kindEl = card.querySelector("[data-media-kind]");
            const urlEl = card.querySelector("[data-media-url]");
            const titleEl = card.querySelector("[data-media-title]");
            const fpEl = card.querySelector("[data-media-file-path]");
            if (kindEl && data.kind) kindEl.value = data.kind;
            if (urlEl) urlEl.value = data.url || "";
            if (titleEl && !titleEl.value.trim()) titleEl.value = data.title || currentFile.name;
            if (fpEl) fpEl.value = data.file_path || "";
            updateQuestionMediaVisual(card);
            setUploadStatus(card, "Archivo cargado: " + (data.filename || currentFile.name), "success");
            markDirtyAndPersist();
        } catch (err) {
            if (err && err.isAbort) {
                setUploadStatus(card, "Carga cancelada.", "info");
            } else {
                setUploadStatus(card, (err && err.message) || "Error al subir el archivo.", "error");
            }
        } finally {
            if (card._activeUploadController === controller) {
                card._activeUploadController = null;
            }
        }
    }

    function handleDragOver(event) {
        const dropzone = event.target && event.target.closest ? event.target.closest("[data-media-dropzone]") : null;
        if (!dropzone || !root.contains(dropzone)) return;
        event.preventDefault();
        if (event.dataTransfer) {
            event.dataTransfer.dropEffect = "copy";
        }
        dropzone.classList.add("is-dragover");
    }

    function handleDragLeave(event) {
        const dropzone = event.target && event.target.closest ? event.target.closest("[data-media-dropzone]") : null;
        if (!dropzone || !root.contains(dropzone)) return;
        if (!dropzone.contains(event.relatedTarget)) {
            dropzone.classList.remove("is-dragover");
        }
    }

    function handleDrop(event) {
        const dropzone = event.target && event.target.closest ? event.target.closest("[data-media-dropzone]") : null;
        if (!dropzone || !root.contains(dropzone)) return;
        event.preventDefault();
        dropzone.classList.remove("is-dragover");
        const files = event.dataTransfer && event.dataTransfer.files;
        if (files && files.length) {
            handleMediaFilesForTarget(files, dropzone);
        }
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
                syncPublishButtonState();
            }
            clickedRadio.dataset.wasChecked = "false";
        }

        if (event.target && event.target.hasAttribute && event.target.hasAttribute("data-add-menu-backdrop")) {
            closeAddMenu();
            return;
        }

        const dropzoneClick = event.target.closest("[data-media-dropzone]");
        if (
            dropzoneClick &&
            dropzoneClick.getAttribute("data-dropzone-scope") !== "section-row" &&
            root.contains(dropzoneClick) &&
            !event.target.closest("[data-action]") &&
            !event.target.closest("input, select, textarea, button, a, label")
        ) {
            const fileInput = dropzoneClick.querySelector("[data-media-file-input]");
            if (fileInput) {
                fileInput.click();
            }
            return;
        }

        const trigger = event.target.closest("[data-action]");
        if (!trigger || !root.contains(trigger)) {
            return;
        }
        const action = trigger.getAttribute("data-action");

        if (action === "toggle-add-menu") {
            event.preventDefault();
            if (addMenu && !addMenu.classList.contains("hidden")) {
                closeAddMenu();
            } else {
                openAddMenu(null);
            }
            return;
        }
        if (action === "pick-type" || action === "add-section") {
            event.preventDefault();
            const chosenType = trigger.getAttribute("data-type") || "simple";
            const targetSection = state.addMenuTargetSection;
            closeAddMenu();
            if (targetSection && chosenType !== "multimedia") {
                addQuestionItem(targetSection, chosenType, true);
                markDirtyAndPersist();
            } else {
                addSection(chosenType, true);
                markDirtyAndPersist();
            }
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

        if (action === "toggle-question-media" && card) {
            event.preventDefault();
            const panel = card.querySelector("[data-question-media-panel]");
            const currentlyHidden = !panel || panel.classList.contains("hidden");
            setQuestionMediaExpanded(card, currentlyHidden);
            return;
        }
        if (action === "clear-question-media-file" && card) {
            event.preventDefault();
            const fpEl = card.querySelector("[data-media-file-path]");
            const urlEl = card.querySelector("[data-media-url]");
            const kindEl = card.querySelector("[data-media-kind]");
            const fileInput = card.querySelector("[data-media-file-input]");
            if (fpEl) fpEl.value = "";
            if (urlEl && (urlEl.value.indexOf("/media/") === 0 || urlEl.value.indexOf("exam-media/") >= 0)) {
                urlEl.value = "";
            }
            if (kindEl && (!urlEl || !urlEl.value.trim())) kindEl.value = "";
            if (fileInput) fileInput.value = "";
            setUploadStatus(card, "", "info");
            updateQuestionMediaVisual(card);
            markDirtyAndPersist();
            return;
        }
        if (action === "upload-section-media-row") {
            event.preventDefault();
            const row = trigger.closest("[data-section-media-row]");
            const fileInput = row && row.querySelector("[data-media-file-input]");
            if (fileInput) fileInput.click();
            return;
        }

        if (action === "focus-section-title" && section) {
            event.preventDefault();
            const titleInput = section.querySelector("[data-section-title]");
            if (titleInput) {
                titleInput.focus();
                titleInput.select();
            }
            return;
        }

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
                : function () { return Promise.resolve(false); };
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
                rebalanceAfterQuestionDelete();
                syncStudentMeta();
                markDirtyAndPersist();
            });
            return;
        }
        if (action === "section-points-up" && section) {
            event.preventDefault();
            stepSectionPoints(section, 0.5);
            return;
        }
        if (action === "section-points-down" && section) {
            event.preventDefault();
            stepSectionPoints(section, -0.5);
            return;
        }
        if (action === "add-question" && section) {
            event.preventDefault();
            if (isMultimediaSection(section)) {
                openAddMenu(section);
            } else {
                closeAddMenu();
                const initialType = getSectionInitialQuestionType(section);
                addQuestionItem(section, initialType, true);
                markDirtyAndPersist();
            }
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
                : function () { return Promise.resolve(false); };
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
                rebalanceAfterQuestionDelete();
                markDirtyAndPersist();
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
            syncPublishButtonState();
            return;
        }
        if (action === "remove-option") {
            event.preventDefault();
            const row = trigger.closest("[data-option-row]");
            if (row) {
                row.remove();
                syncPublishButtonState();
                markDirtyAndPersist();
            }
            return;
        }
        if (action === "set-tf" && card) {
            event.preventDefault();
            card.setAttribute("data-answer", trigger.getAttribute("data-value"));
            syncTruthButtons(card);
            syncPublishButtonState();
            markDirtyAndPersist();
            return;
        }
        if (action === "add-pair" && card) {
            event.preventDefault();
            addPairRow(card, "", "");
            syncPublishButtonState();
            return;
        }
        if (action === "remove-pair") {
            event.preventDefault();
            const row = trigger.closest("[data-pair-row]");
            if (row) {
                row.remove();
                syncPublishButtonState();
                markDirtyAndPersist();
            }
            return;
        }
        if (action === "add-section-media" && section) {
            event.preventDefault();
            const newRow = addSectionMediaRow(section, "imagen", "", "", "");
            if (newRow) {
                const titleInput = newRow.querySelector("[data-media-title]");
                if (titleInput) {
                    titleInput.focus();
                }
            }
            markDirtyAndPersist();
            return;
        }
        if (action === "remove-section-media") {
            event.preventDefault();
            const row = trigger.closest("[data-section-media-row]");
            if (row) {
                const titleInput = row.querySelector("[data-media-title]");
                const mediaName = titleInput && titleInput.value.trim() ? ' "' + titleInput.value.trim() + '"' : "";
                if (typeof window.loyolaConfirm !== "function") {
                    return;
                }
                window.loyolaConfirm({
                    title: "Eliminar recurso multimedia",
                    message: "Se eliminará el recurso multimedia" + mediaName + " de esta sección.",
                    confirmLabel: "Eliminar",
                    cancelLabel: "Cancelar",
                    danger: true,
                }).then(function (confirmed) {
                    if (confirmed) {
                        row.remove();
                        markDirtyAndPersist();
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

        if (event.target.matches("[data-media-file-input]")) {
            const dropzone = event.target.closest("[data-media-dropzone]") || event.target.closest("[data-section-media-row]");
            const selectedFiles = event.target.files ? Array.prototype.slice.call(event.target.files) : [];
            event.target.value = "";
            if (selectedFiles.length && dropzone) {
                handleMediaFilesForTarget(selectedFiles, dropzone);
            }
            return;
        }
        if (event.target.matches("[data-media-url], [data-media-title], [data-media-kind]")) {
            const qCard = event.target.closest("[data-question]");
            if (qCard) updateQuestionMediaVisual(qCard);
        }

        if (event.target.matches("[data-points]")) {
            const qCard = event.target.closest("[data-question]");
            const maxAllowed = qCard ? fromCents(getMaxAllowedCentsForCard(qCard)) : getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, maxAllowed, true, { allowZero: false });
            if (qCard) {
                rebalanceAfterQuestionEdit(qCard, parsed, true);
            } else {
                updateTotals();
            }
        }
        if (event.target.matches("[data-section-points]")) {
            const targetMax = getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, targetMax, true, { allowZero: true });
            const secNode = event.target.closest("[data-section]");
            if (secNode) {
                rebalanceAfterSectionEdit(secNode, parsed, true);
            } else {
                updateTotals();
            }
        }
        if (event.target.matches("[data-section-title]")) {
            if (!isStudentMode) {
                mergeDuplicateSectionsInDom({ announce: true });
            }
            syncStudentMeta();
        }
        if (event.target.matches("[data-tf-student]") || event.target.matches("[data-answer-key]")) {
            updateAnsweredCount();
        }
        if (event.target.matches(".student-answer-field")) {
            updateAnsweredCount();
        }
        if (!isStudentMode) {
            syncPublishButtonState();
            markDirtyAndPersist();
        }
    }

    function handleFocusOut(event) {
        if (event.target && event.target.matches && event.target.matches("[data-points]")) {
            const wasEdited =
                event.target.dataset.userEditedPoints === "1" ||
                String(event.target.value || "") !== String(event.target.dataset.focusInitialValue || "");
            event.target.dataset.userEditedPoints = "0";
            if (!wasEdited) {
                return;
            }
            const qCard = event.target.closest("[data-question]");
            const maxAllowed = qCard ? fromCents(getMaxAllowedCentsForCard(qCard)) : getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, maxAllowed, true, { allowZero: false });
            if (qCard) {
                rebalanceAfterQuestionEdit(qCard, parsed, true);
            } else {
                updateTotals();
            }
            if (!document.body.classList.contains("student-mode")) {
                syncPublishButtonState();
                markDirtyAndPersist();
            }
        } else if (event.target && event.target.matches && event.target.matches("[data-section-points]")) {
            const wasEdited =
                event.target.dataset.userEditedPoints === "1" ||
                String(event.target.value || "") !== String(event.target.dataset.focusInitialValue || "");
            event.target.dataset.userEditedPoints = "0";
            if (!wasEdited) {
                return;
            }
            const targetMax = getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, targetMax, true, { allowZero: true });
            const secNode = event.target.closest("[data-section]");
            if (secNode) {
                rebalanceAfterSectionEdit(secNode, parsed, true);
            } else {
                updateTotals();
            }
            if (!document.body.classList.contains("student-mode")) {
                syncPublishButtonState();
                markDirtyAndPersist();
            }
        }
    }

    function handleInput(event) {
        const isPointsField = Boolean(
            event.target && event.target.matches && event.target.matches("[data-points], [data-section-points]")
        );
        if (isPointsField) {
            event.target.dataset.userEditedPoints = "1";
        }
        if (event.target.matches("[data-points]")) {
            const qCard = event.target.closest("[data-question]");
            const maxAllowed = qCard ? fromCents(getMaxAllowedCentsForCard(qCard)) : getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, maxAllowed, false, { allowZero: true });
            if (qCard) {
                rebalanceAfterQuestionEdit(qCard, parsed, false);
            } else {
                updateTotals();
            }
        } else if (event.target.matches("[data-section-points]")) {
            const targetMax = getTargetMaxScore();
            const parsed = sanitizeDecimalPointsInput(event.target, targetMax, false, { allowZero: true });
            const secNode = event.target.closest("[data-section]");
            if (secNode) {
                rebalanceAfterSectionEdit(secNode, parsed, false);
            } else {
                updateTotals();
            }
        }
        if (event.target.matches("[data-media-url], [data-media-title]")) {
            if (event.target.matches("[data-media-url]")) {
                const mediaContainer =
                    event.target.closest("[data-section-media-row]") ||
                    event.target.closest("[data-question]");
                const fpEl = mediaContainer ? mediaContainer.querySelector("[data-media-file-path]") : null;
                if (fpEl && fpEl.value.trim()) {
                    const currentUrl = event.target.value.trim();
                    const expectedSuffix = fpEl.value.trim().replace(/^\/+/, "");
                    if (!currentUrl || currentUrl.indexOf(expectedSuffix) === -1) {
                        fpEl.value = "";
                    }
                }
                const secRow = event.target.closest("[data-section-media-row]");
                if (secRow) {
                    inferSectionMediaKindFromUrl(secRow, event.target.value);
                    updateSectionMediaRowVisual(secRow);
                }
            }
            const qCard = event.target.closest("[data-question]");
            if (qCard) updateQuestionMediaVisual(qCard);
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
        if (!document.body.classList.contains("student-mode")) {
            syncPublishButtonState();
            if (isPointsField) {
                // Client-only update while typing points — zero DB requests on keystrokes
                state.dirty = true;
                state.hasUserModifiedSinceLoad = true;
                writeRecoverySnapshot({ assignTempTitle: false });
            } else {
                markDirtyAndPersist();
            }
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
        const isMultimedia = type === "multimedia";
        const sectionMode = isMultimedia ? "multimedia" : "question";
        const initialQuestionType = isMultimedia ? "" : type;
        const addBtnMode = isMultimedia ? "picker" : "direct";
        const addBtnTitle = isMultimedia
            ? "Elegir tipo de pregunta para añadir a esta sección"
            : "Añadir nueva pregunta de " + LABELS[type];
        const section = elementFromHtml(
            '<div class="creator-section bg-white border border-neutral-200 rounded-2xl overflow-hidden max-w-full" data-section data-section-type="' +
                type +
                '" data-section-mode="' +
                sectionMode +
                '" data-initial-question-type="' +
                initialQuestionType +
                '">' +
                '<div class="px-5 py-3.5 bg-neutral-50 border-b border-neutral-200 flex flex-wrap items-center justify-between gap-2 min-w-0">' +
                '<div class="flex items-center gap-2 flex-1 min-w-0">' +
                '<button type="button" data-action="toggle-section-collapse" class="w-7 h-7 rounded-lg bg-white border border-neutral-300 hover:bg-neutral-100 text-neutral-700 flex items-center justify-center shrink-0" title="Colapsar / Expandir sección">' +
                '<i data-toggle-icon class="fa-solid fa-chevron-down text-xs transition-transform duration-200"></i>' +
                "</button>" +
                '<div class="inline-flex items-center gap-1.5 shrink-0" data-section-type-controls>' +
                '<i data-section-type-icon class="' +
                ICONS[type] +
                ' text-loyola text-xs shrink-0" aria-hidden="true"></i>' +
                '<button type="button" data-action="focus-section-title" class="teacher-only w-6 h-6 rounded-md text-neutral-500 hover:text-loyola hover:bg-red-50 flex items-center justify-center shrink-0 transition-colors" title="Editar título de la sección" aria-label="Editar título de la sección">' +
                '<i class="fa-solid fa-pen text-[10px]" aria-hidden="true"></i>' +
                "</button>" +
                "</div>" +
                '<div class="flex items-center flex-1 min-w-0 group rounded-lg px-1.5 py-0.5 hover:bg-white/90 focus-within:bg-white focus-within:ring-1 focus-within:ring-neutral-300 transition-colors">' +
                '<input data-section-title type="text" aria-label="Título de la sección" value="' +
                escapeHtml(defaultSectionTitle(type)) +
                '" class="min-w-0 flex-1 bg-transparent border-0 text-sm font-black text-neutral-900 focus:outline-none focus:ring-0 p-0 teacher-editable-field">' +
                "</div>" +
                "</div>" +
                '<div class="flex items-center gap-1.5 shrink-0">' +
                '<div class="teacher-only flex items-center bg-white border border-neutral-300 rounded-lg overflow-hidden text-neutral-800" data-section-points-pill title="Puntos de la sección">' +
                '<button type="button" data-action="section-points-down" class="w-6 h-7 text-neutral-500 hover:bg-neutral-100 hover:text-neutral-900 transition-colors" title="Restar puntos a la sección"><i class="fa-solid fa-minus text-[9px]"></i></button>' +
                '<input data-section-points type="text" inputmode="decimal" autocomplete="off" maxlength="6" value="0,00" aria-label="Puntos de la sección" class="no-number-spinner w-12 text-[11px] font-bold text-center tabular-nums border-0 focus:outline-none focus:ring-0 p-0 bg-white text-neutral-900">' +
                '<button type="button" data-action="section-points-up" class="w-6 h-7 text-neutral-500 hover:bg-neutral-100 hover:text-neutral-900 transition-colors" title="Sumar puntos a la sección"><i class="fa-solid fa-plus text-[9px]"></i></button>' +
                "</div>" +
                '<span class="teacher-only text-[10px] font-bold text-neutral-400">pts</span>' +
                '<button type="button" data-action="remove-section" class="w-7 h-7 rounded-lg text-loyola hover:text-red-800 hover:bg-red-50 flex items-center justify-center transition-colors" title="Eliminar sección">' +
                '<i class="fa-solid fa-trash-can text-xs"></i>' +
                "</button>" +
                "</div>" +
                "</div>" +
                '<div data-section-body class="p-5 space-y-4 section-collapsible-body min-w-0">' +
                (isMultimedia ? sectionMediaMarkup() : "") +
                '<div data-question-list class="space-y-3"></div>' +
                '<button type="button" data-action="add-question" data-add-mode="' +
                addBtnMode +
                '" title="' +
                escapeHtml(addBtnTitle) +
                '" class="w-full py-2.5 border border-dashed border-neutral-300 hover:border-neutral-900 rounded-lg text-[11px] font-bold text-neutral-700 hover:text-neutral-900 transition-colors flex items-center justify-center gap-2 teacher-only">' +
                '<i class="fa-solid fa-plus text-[10px]"></i> Añadir pregunta a esta sección' +
                "</button>" +
                "</div>" +
                "</div>"
        );

        sectionsContainer.appendChild(section);
        if (!isMultimedia) {
            addQuestionItem(section, type, false);
        }
        if (focus) {
            if (typeof section.scrollIntoView === "function") {
                section.scrollIntoView({ behavior: "smooth", block: "nearest" });
            }
            const titleInput = section.querySelector("[data-section-title]");
            if (titleInput) {
                titleInput.focus({ preventScroll: true });
                titleInput.select();
            }
        }
        updateTotals();
        syncStudentMeta();
    }

    function inferSectionMediaKindFromUrl(row, rawUrl) {
        if (!row) return;
        const kindEl = row.querySelector("[data-media-kind]");
        if (!kindEl) return;
        const url = String(rawUrl || "").trim().toLowerCase();
        if (!url) return;
        if (url.indexOf("drive.google.com") >= 0) {
            kindEl.value = "drive";
        } else if (
            url.indexOf("youtube.com") >= 0 ||
            url.indexOf("youtu.be") >= 0 ||
            url.indexOf("vimeo.com") >= 0 ||
            /\.(mp4|webm|mov|m4v)(\?|$)/.test(url)
        ) {
            kindEl.value = "video";
        } else if (/\.(mp3|wav|ogg|m4a)(\?|$)/.test(url)) {
            kindEl.value = "audio";
        } else if (/\.(pdf|txt|doc|docx|ppt|pptx)(\?|$)/.test(url)) {
            kindEl.value = "document";
        } else if (/\.(jpg|jpeg|png|gif|webp|svg)(\?|$)/.test(url)) {
            kindEl.value = "imagen";
        }
    }

    function sectionMediaMarkup() {
        return (
            '<div class="teacher-only bg-neutral-50/70 border border-neutral-200 rounded-xl p-4 space-y-3" data-section-media-box>' +
            '<div class="flex flex-wrap items-center justify-between gap-2">' +
            '<div>' +
            '<p class="text-[11px] font-black uppercase tracking-wider text-neutral-800"><i class="fa-solid fa-photo-film text-loyola mr-1.5" aria-hidden="true"></i>Recursos multimedia</p>' +
            '<p class="text-[10px] text-neutral-500 mt-0.5">' + escapeHtml(mediaUploadHintText()) + '</p>' +
            '</div>' +
            '</div>' +
            '<div data-media-upload-status class="hidden text-[10px] font-bold"></div>' +
            '<div data-section-media-list class="space-y-2.5"></div>' +
            '<button type="button" data-action="add-section-media" class="w-full py-2.5 px-4 rounded-xl bg-loyola hover:bg-red-800 text-white text-xs font-bold shadow-xs transition-colors flex items-center justify-center gap-2">' +
            '<i class="fa-solid fa-plus text-[11px]" aria-hidden="true"></i> Añadir recurso</button>' +
            "</div>"
        );
    }

    function updateSectionMediaRowVisual(row) {
        if (!row) return;
        const fpEl = row.querySelector("[data-media-file-path]");
        const urlEl = row.querySelector("[data-media-url]");
        const kindEl = row.querySelector("[data-media-kind]");
        const titleEl = row.querySelector("[data-media-title]");
        const badge = row.querySelector("[data-row-file-badge]");
        const previewEl = row.querySelector("[data-media-preview]");
        const fp = fpEl ? fpEl.value.trim() : "";
        if (badge) {
            badge.classList.toggle("hidden", !fp);
        }
        const rawUrl = urlEl ? urlEl.value.trim() : "";
        const effectiveUrl = rawUrl || (fp ? ("/media/" + fp.replace(/^\/+/, "")) : "");
        renderMediaPreviewInto(
            previewEl,
            effectiveUrl,
            kindEl ? kindEl.value : "",
            titleEl ? titleEl.value.trim() : ""
        );
    }

    function addSectionMediaRow(section, kind, url, title, filePath) {
        const list = section.querySelector("[data-section-media-list]");
        if (!list) {
            return null;
        }
        const safeFilePath = filePath || "";
        const safeKind = kind || "document";
        const row = elementFromHtml(
            '<div class="bg-white border border-neutral-200 rounded-xl p-3 space-y-2.5 shadow-2xs" data-section-media-row data-media-dropzone data-dropzone-scope="section-row">' +
            '<input type="file" data-media-file-input accept="' + MEDIA_ACCEPT_ATTR + '" class="hidden">' +
            '<input data-media-file-path type="hidden" value="' + escapeHtml(safeFilePath) + '">' +
            '<input data-media-kind type="hidden" value="' + escapeHtml(safeKind) + '">' +
            '<div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">' +
            '<div>' +
            '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Título del recurso</label>' +
            '<input data-media-title type="text" value="' +
            escapeHtml(title) +
            '" placeholder="Ej. Infografía de apoyo, Video guía..." class="w-full text-xs border border-neutral-300 rounded-lg px-3 py-2 bg-white focus:outline-none focus:border-neutral-900">' +
            '</div>' +
            '<div>' +
            '<label class="block text-[10px] font-bold text-neutral-500 uppercase tracking-wider mb-1">Enlace o archivo multimedia</label>' +
            '<input data-media-url type="text" value="' +
            escapeHtml(url) +
            '" placeholder="https://... o selecciona un archivo" class="w-full text-xs border border-neutral-300 rounded-lg px-3 py-2 bg-white focus:outline-none focus:border-neutral-900">' +
            '</div>' +
            '</div>' +
            '<div data-media-preview class="hidden pt-1 flex flex-col items-start gap-1"></div>' +
            '<div class="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-neutral-100">' +
            '<div class="flex items-center gap-2">' +
            '<button type="button" data-action="upload-section-media-row" class="inline-flex items-center gap-1.5 text-[11px] font-bold bg-neutral-900 hover:bg-neutral-800 text-white px-3 py-1.5 rounded-lg transition-colors" title="Abrir explorador de archivos">' +
            '<i class="fa-solid fa-folder-open text-[11px]" aria-hidden="true"></i> Explorar archivo</button>' +
            '<span data-row-file-badge class="' + (safeFilePath ? "" : "hidden ") + 'loyola-success-pill inline-flex items-center gap-1 text-[10px] font-bold bg-[#14532d] text-white border border-[#0f3f22] px-2 py-0.5 rounded-full"><i class="fa-solid fa-check text-[9px]" aria-hidden="true"></i> Archivo adjunto</span>' +
            '</div>' +
            '<button type="button" data-action="remove-section-media" class="inline-flex items-center gap-1 text-[11px] font-bold text-neutral-500 hover:text-red-700 hover:bg-red-50 px-2 py-1 rounded-lg transition-colors" title="Eliminar recurso">' +
            '<i class="fa-solid fa-trash-can text-[10px]" aria-hidden="true"></i> Quitar</button>' +
            "</div>" +
            "</div>"
        );
        list.appendChild(row);
        updateSectionMediaRowVisual(row);
        return row;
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
            '<div class="creator-question-card bg-neutral-50/60 border border-neutral-200 rounded-xl p-4 space-y-3" data-question data-points-manual="false" data-item-type="' +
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
                '<span data-question-ordinal-label class="text-[11px] font-bold uppercase tracking-wider text-neutral-700 truncate">' +
                questionOrdinalLabel(questionIndex) +
                "</span>" +
                "</div>" +
                '<div class="flex items-center gap-1.5 shrink-0">' +
                '<div class="flex items-center bg-neutral-900 border border-neutral-900 rounded-lg overflow-hidden text-white" data-points-pill>' +
                '<button type="button" data-action="points-down" class="w-7 h-7 text-neutral-200 hover:bg-neutral-800 hover:text-white transition-colors" title="Restar puntos"><i class="fa-solid fa-minus text-[9px]"></i></button>' +
                '<input data-points type="text" inputmode="decimal" autocomplete="off" maxlength="6" value="' +
                formatNumber(nextDefaultQuestionPoints()) +
                '" class="no-number-spinner w-14 text-[11px] font-bold text-center tabular-nums border-0 focus:outline-none focus:ring-0 p-0 bg-neutral-900 text-white">' +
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
            if (typeof card.scrollIntoView === "function") {
                card.scrollIntoView({ behavior: "smooth", block: "nearest" });
            }
            const prompt = card.querySelector("[data-prompt]");
            if (prompt) {
                prompt.focus();
            }
        }
        if (!state.suppressDirty) {
            rebalanceAllToExamMax({ newlyAddedCard: card });
        } else {
            syncSectionPointsDisplays();
            updateTotals();
        }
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
            '<div class="teacher-only pt-1 space-y-2" data-question-media-wrap>' +
            '<div class="flex items-center justify-between gap-2">' +
            '<button type="button" data-action="toggle-question-media" aria-expanded="false" class="inline-flex items-center gap-1.5 text-[11px] font-bold text-neutral-600 hover:text-loyola transition-colors">' +
            '<i class="fa-solid fa-paperclip text-[10px]"></i>' +
            '<span data-question-media-toggle-label>Adjuntar multimedia (opcional)</span>' +
            "</button>" +
            '<span data-question-media-badge class="hidden loyola-success-pill text-[10px] font-bold text-white bg-[#14532d] border border-[#0f3f22] px-2 py-0.5 rounded-full">Recurso adjunto</span>' +
            "</div>" +
            '<div data-question-media-panel class="hidden space-y-2 bg-white border border-neutral-200 rounded-xl p-3">' +
            '<div data-media-dropzone data-dropzone-scope="question" tabindex="0" role="button" class="creator-dropzone rounded-lg px-3 py-3 text-center cursor-pointer">' +
            '<input type="file" data-media-file-input accept="' + MEDIA_ACCEPT_ATTR + '" class="hidden">' +
            '<p class="text-[11px] font-bold text-neutral-700"><i class="fa-solid fa-cloud-arrow-up text-loyola mr-1.5"></i>Arrastra y suelta un archivo multimedia aquí o <span class="text-loyola underline">selecciona desde tu equipo</span></p>' +
            '<p class="text-[10px] text-neutral-400 mt-0.5">' + escapeHtml(mediaUploadHintText()) + '</p>' +
            "</div>" +
            '<div data-media-upload-status class="hidden text-[10px] font-bold"></div>' +
            '<div data-media-file-chip class="hidden flex items-center justify-between gap-2 bg-neutral-50 border border-neutral-200 rounded-lg px-2.5 py-1.5 text-[11px]">' +
            '<div class="flex items-center gap-2 min-w-0">' +
            '<i class="fa-solid fa-file-circle-check text-emerald-600 shrink-0"></i>' +
            '<span data-media-file-name class="font-bold text-neutral-800 truncate"></span>' +
            "</div>" +
            '<button type="button" data-action="clear-question-media-file" class="text-[10px] font-bold text-red-700 hover:underline shrink-0">Quitar archivo</button>' +
            "</div>" +
            '<div class="grid grid-cols-1 sm:grid-cols-12 gap-2">' +
            '<select data-media-kind class="sm:col-span-3 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5 bg-white">' +
            '<option value="">Sin multimedia</option>' +
            '<option value="imagen">Imagen</option>' +
            '<option value="audio">Audio</option>' +
            '<option value="video">Video</option>' +
            '<option value="document">Documento</option>' +
            '<option value="drive">Drive</option>' +
            "</select>" +
            '<input data-media-url type="text" placeholder="URL del recurso (opcional)" class="sm:col-span-5 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<input data-media-title type="text" placeholder="Título del recurso" class="sm:col-span-4 text-[11px] border border-neutral-300 rounded-lg px-2 py-1.5">' +
            '<input data-media-file-path type="hidden" value="">' +
            "</div>" +
            '<div data-media-preview class="hidden pt-1 flex flex-col items-start gap-1"></div>' +
            "</div>" +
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
            '<span class="creator-option-correct-badge answer-key-indicator loyola-success-pill text-[9px] font-black uppercase tracking-wider text-white bg-[#14532d] border border-[#0f3f22] px-1.5 py-0.5 rounded">Correcta</span>' +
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
        const rawMaxAllowed = getMaxAllowedCentsForCard(card);
        const maxAllowedCents = Math.floor(Math.max(0, rawMaxAllowed) / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        if (maxAllowedCents < MIN_POINTS_CENTS) {
            input.value = formatCents(0);
            setCardPointsManual(card, false);
            updateTotals();
            return;
        }
        const parsed = parsePointsValue(input.value);
        const currentCents = Number.isNaN(parsed) ? 0 : toCents(parsed);
        // Automatically snap/round any existing value to the nearest valid 0,50 half-point before applying the delta
        const snappedCurrentCents = Math.round(currentCents / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        const deltaCents = Number(delta || 0) >= 0 ? POINT_STEP_CENTS : -POINT_STEP_CENTS;
        if (deltaCents < 0 && snappedCurrentCents <= MIN_POINTS_CENTS) {
            if (currentCents === 0) {
                return;
            }
            rebalanceAfterQuestionEdit(card, fromCents(MIN_POINTS_CENTS), true);
            markDirtyAndPersist();
            return;
        }
        const rawNextCents = snappedCurrentCents + deltaCents;
        const nextCents = Math.max(MIN_POINTS_CENTS, Math.min(maxAllowedCents, rawNextCents));
        rebalanceAfterQuestionEdit(card, fromCents(nextCents), true);
        markDirtyAndPersist();
    }

    function stepSectionPoints(section, delta) {
        const input = section ? section.querySelector("[data-section-points]") : null;
        if (!input || input.disabled) {
            return;
        }
        const targetMaxCents = toCents(getTargetMaxScore());
        const parsed = parsePointsValue(input.value);
        const currentCents = Number.isNaN(parsed) ? 0 : toCents(parsed);
        const snappedCurrentCents = Math.round(currentCents / POINT_STEP_CENTS) * POINT_STEP_CENTS;
        const deltaCents = Number(delta || 0) >= 0 ? POINT_STEP_CENTS : -POINT_STEP_CENTS;
        const nextCents = Math.max(0, Math.min(targetMaxCents, snappedCurrentCents + deltaCents));
        rebalanceAfterSectionEdit(section, fromCents(nextCents), true);
        markDirtyAndPersist();
    }

    function evaluatePublishReadiness() {
        if (!root) return { ready: false, reason: "Creador no inicializado." };

        const zeroCard = findFirstZeroPointQuestionCard();
        if (zeroCard) {
            return {
                ready: false,
                zeroPointCard: zeroCard,
                reason: "",
            };
        }

        const titleEl = document.getElementById("creator-title");
        const subjectEl = document.getElementById("creator-subject");
        const gradeEl = document.getElementById("creator-grade");
        const sectionEl = document.getElementById("creator-section");
        const dateEl = document.getElementById("creator-date");
        const durationEl = document.getElementById("creator-duration");

        const titleVal = titleEl ? titleEl.value.trim() : "";
        if (isTemporaryDraftTitle(titleVal)) {
            return {
                ready: false,
                reason: "Asigna un título al examen.",
            };
        }
        if (!isValidExamTitle(titleVal)) {
            return {
                ready: false,
                reason: EXAM_TITLE_INVALID_MSG,
            };
        }
        if (subjectEl && !String(subjectEl.value || "").trim()) {
            return {
                ready: false,
                reason: "Selecciona una materia.",
            };
        }
        if (gradeEl && !String(gradeEl.value || "").trim()) {
            return {
                ready: false,
                reason: "Selecciona el año.",
            };
        }
        if (sectionEl && !String(sectionEl.value || "").trim()) {
            return {
                ready: false,
                reason: "Selecciona la sección.",
            };
        }
        const dateVal = dateEl ? String(dateEl.value || "").trim() : "";
        const activeToday = getActiveTodayIso();
        if (!dateVal) {
            return {
                ready: false,
                reason: "Selecciona la fecha.",
            };
        }
        if (activeToday && dateVal < activeToday) {
            return {
                ready: false,
                reason: "La fecha no puede ser anterior a hoy.",
            };
        }
        if (activeToday && dateVal > activeToday) {
            return {
                ready: false,
                reason: "Fecha futura: se guarda como borrador.",
            };
        }
        const durVal = durationEl ? parseInt(durationEl.value, 10) : 0;
        if (!durVal || durVal <= 0) {
            return {
                ready: false,
                reason: "Define una duración mayor a 0 min.",
            };
        }
        const targetMax = getTargetMaxScore();
        if (Number.isNaN(targetMax) || !isAllowedThresholdScore(targetMax)) {
            return {
                ready: false,
                reason: "Selecciona una nota máxima (5,00, 10,00, 15,00 o 20,00).",
            };
        }

        const sectionNodes = Array.prototype.slice.call(root.querySelectorAll("[data-section]"));
        if (!sectionNodes.length) {
            return { ready: false, reason: "Agrega al menos una pregunta." };
        }
        let totalPts = 0;
        let totalQ = 0;
        for (let sIdx = 0; sIdx < sectionNodes.length; sIdx += 1) {
            const sec = sectionNodes[sIdx];
            const secTitleEl = sec.querySelector("[data-section-title]");
            const secName = (secTitleEl && secTitleEl.value.trim()) || ("Sección " + (sIdx + 1));
            const cards = Array.prototype.slice.call(sec.querySelectorAll("[data-question]"));
            if (!cards.length) {
                return {
                    ready: false,
                    reason: 'Agrega una pregunta en "' + secName + '".',
                };
            }
            for (let qIdx = 0; qIdx < cards.length; qIdx += 1) {
                const card = cards[qIdx];
                totalQ += 1;
                const type = card.getAttribute("data-item-type") || "short";
                const promptEl = card.querySelector("[data-prompt]");
                const prompt = promptEl ? promptEl.value.trim() : "";
                if (!prompt) {
                    return {
                        ready: false,
                        reason: "Completa el enunciado de todas las preguntas.",
                    };
                }
                const ptsEl = card.querySelector("[data-points]");
                const pts = ptsEl ? parsePointsValue(ptsEl.value) : NaN;
                if (Number.isNaN(pts) || toCents(pts) < MIN_POINTS_CENTS) {
                    return {
                        ready: false,
                        zeroPointCard: card,
                        reason: "",
                    };
                }
                if (!isValidHalfStepCents(toCents(pts))) {
                    return {
                        ready: false,
                        reason: HALF_STEP_ERROR_MSG,
                    };
                }
                if (pts > targetMax) {
                    return {
                        ready: false,
                        reason: "Máximo " + formatNumber(targetMax) + " pts por pregunta.",
                    };
                }
                totalPts += pts;

                if (type === "simple" || type === "multiple") {
                    const opts = collectOptions(card);
                    const hasCorrect = opts.some(function (o) { return o.correct; });
                    if (opts.length < 2 || !hasCorrect) {
                        return {
                            ready: false,
                            reason: "Completa 2 opciones y marca la correcta.",
                        };
                    }
                } else if (type === "fill") {
                    const opts = collectOptions(card);
                    const hasCorrect = opts.some(function (o) { return o.correct; });
                    if (!hasCorrect) {
                        return {
                            ready: false,
                            reason: "Marca al menos una respuesta correcta.",
                        };
                    }
                } else if (type === "truefalse") {
                    const ans = card.getAttribute("data-answer");
                    if (ans !== "true" && ans !== "false") {
                        return {
                            ready: false,
                            reason: "Selecciona Verdadero o Falso.",
                        };
                    }
                } else if (type === "short" || type === "multimedia") {
                    const refEl = card.querySelector("[data-reference]");
                    const refText = refEl ? refEl.value.trim() : "";
                    if (!refText) {
                        return {
                            ready: false,
                            reason: "Indica la respuesta esperada.",
                        };
                    }
                } else if (type === "dragdrop" || type === "matching") {
                    const pairs = collectPairs(card);
                    const completePairs = pairs.filter(function (p) { return p.left && p.right; });
                    if (!completePairs.length) {
                        return {
                            ready: false,
                            reason: "Completa al menos un par.",
                        };
                    }
                }
            }
        }
        if (!totalQ || totalPts < MIN_POINTS) {
            return {
                ready: false,
                reason: "Total mínimo: 0,50 pts.",
            };
        }
        if (toCents(totalPts) !== toCents(targetMax)) {
            return {
                ready: false,
                reason: "Total: " + formatNumber(totalPts) + " / " + formatNumber(targetMax) + " pts.",
            };
        }
        return { ready: true, reason: "" };
    }

    function syncPublishButtonState() {
        if (!publishBtn || state.savingExplicit) return;
        const status = evaluatePublishReadiness();
        if (status.ready) {
            publishBtn.disabled = false;
            publishBtn.removeAttribute("aria-disabled");
            publishBtn.removeAttribute("data-zero-point-blocked");
            publishBtn.classList.remove("creator-publish-disabled", "bg-neutral-300", "text-neutral-500", "cursor-not-allowed");
            publishBtn.classList.add("bg-loyola", "hover:bg-red-800", "text-white");
            publishBtn.title = "";
            if (publishHint) {
                publishHint.textContent = "";
                publishHint.classList.add("hidden");
            }
        } else if (status.zeroPointCard) {
            // Keep clickable so clicking "Guardar y publicar" scrolls directly to & focuses the 0,00 question
            publishBtn.disabled = false;
            publishBtn.setAttribute("aria-disabled", "true");
            publishBtn.setAttribute("data-zero-point-blocked", "true");
            publishBtn.classList.remove("bg-loyola", "hover:bg-red-800", "text-white");
            publishBtn.classList.add("creator-publish-disabled", "bg-neutral-300", "text-neutral-500");
            publishBtn.classList.remove("cursor-not-allowed");
            publishBtn.title = "";
            if (publishHint) {
                publishHint.textContent = "";
                publishHint.classList.add("hidden");
            }
        } else {
            publishBtn.disabled = true;
            publishBtn.setAttribute("aria-disabled", "true");
            publishBtn.removeAttribute("data-zero-point-blocked");
            publishBtn.classList.remove("bg-loyola", "hover:bg-red-800", "text-white");
            publishBtn.classList.add("creator-publish-disabled", "bg-neutral-300", "text-neutral-500", "cursor-not-allowed");
            publishBtn.title = status.reason;
            if (publishHint) {
                publishHint.textContent = status.reason;
                publishHint.classList.remove("hidden");
            }
        }
    }

    function updateTotals() {
        if (!root) {
            return;
        }
        const targetMax = getTargetMaxScore();
        const targetCents = toCents(targetMax);
        const cards = root.querySelectorAll("[data-question]");
        let pointsCents = 0;
        cards.forEach(function (card) {
            const input = card.querySelector("[data-points]");
            const pill = card.querySelector("[data-points-pill]");
            const value = input ? parsePointsValue(input.value) : NaN;
            const valueCents = Number.isNaN(value) ? NaN : toCents(value);
            const invalid =
                Number.isNaN(value) ||
                valueCents < MIN_POINTS_CENTS ||
                valueCents > targetCents ||
                !isValidHalfStepCents(valueCents);
            if (pill) {
                pill.classList.toggle("creator-points-invalid", invalid);
            }
            if (!invalid) {
                card.classList.remove("creator-question-zero-alert");
            }
            if (!Number.isNaN(value) && value >= 0) {
                pointsCents += toCents(value);
            }
        });
        totalQuestions.textContent = String(cards.length);
        totalPoints.textContent = formatCents(pointsCents);
        if (totalPointsCard) {
            const invalidTotal = cards.length === 0 || pointsCents !== targetCents;
            totalPointsCard.classList.toggle("border-red-300", invalidTotal);
            totalPointsCard.classList.toggle("bg-red-50/60", invalidTotal);
            totalPointsCard.classList.toggle("border-neutral-200", !invalidTotal);
            totalPointsCard.classList.toggle("bg-neutral-50", !invalidTotal);
        }
        syncSectionPointsDisplays(
            document.activeElement && document.activeElement.matches && document.activeElement.matches("[data-section-points]")
                ? document.activeElement
                : null
        );
        updateAnsweredCount();
        syncPublishButtonState();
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
        const rawSection = sectionField ? sectionField.value : "";
        const expandedSections = typeof window.creatorExpandSectionValue === "function"
            ? window.creatorExpandSectionValue(rawSection, grade)
            : (rawSection ? [rawSection] : []);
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
            if (expandedSections.length > 1) {
                pieces.push("Secciones " + expandedSections.join(", "));
            } else if (expandedSections.length === 1) {
                pieces.push("Sección " + expandedSections[0]);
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
        const parsedPts = pointsField ? parsePointsValue(pointsField.value) : NaN;
        const question = {
            type: type,
            prompt: promptField ? promptField.value.trim() : "",
            points: Number.isNaN(parsedPts) ? 0 : Number(parsedPts.toFixed(2)),
            points_manual: isCardPointsManual(card),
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
        const filePath = card.querySelector("[data-media-file-path]");
        const urlVal = url ? url.value.trim() : "";
        const fpVal = filePath ? filePath.value.trim() : "";
        if (!urlVal && !fpVal) {
            return null;
        }
        return {
            kind: (kind && kind.value) ? kind.value : "document",
            url: urlVal,
            file_path: fpVal,
            title: title ? title.value.trim() : "",
        };
    }

    function collectSectionMedia(section) {
        return Array.prototype.map
            .call(section.querySelectorAll("[data-section-media-row]"), function (row) {
                const kind = row.querySelector("[data-media-kind]");
                const url = row.querySelector("[data-media-url]");
                const title = row.querySelector("[data-media-title]");
                const filePath = row.querySelector("[data-media-file-path]");
                return {
                    kind: (kind && kind.value) ? kind.value : "document",
                    url: url ? url.value.trim() : "",
                    file_path: filePath ? filePath.value.trim() : "",
                    title: title ? title.value.trim() : "",
                };
            })
            .filter(function (item) {
                return item.url || item.file_path;
            });
    }

    function collectPayload(options) {
        const keepEmptySections = Boolean(options && options.keepEmptySections);
        const rawSections = Array.prototype.map
            .call(root.querySelectorAll("[data-section]"), function (section) {
                const titleField = section.querySelector("[data-section-title]");
                const questions = Array.prototype.map
                    .call(section.querySelectorAll("[data-question]"), collectQuestion)
                    .filter(Boolean);
                return {
                    title: titleField ? titleField.value.trim() : "",
                    type: isMultimediaSection(section)
                        ? "multimedia"
                        : getSectionInitialQuestionType(section),
                    media: collectSectionMedia(section),
                    questions: questions,
                };
            })
            .filter(function (section) {
                return keepEmptySections || section.questions.length > 0 || section.media.length > 0;
            });
        const sections = keepEmptySections ? rawSections : mergeSectionSpecsForPayload(rawSections);

        const titleField = document.getElementById("creator-title");
        const subjectField = document.getElementById("creator-subject");
        const gradeField = document.getElementById("creator-grade");
        const sectionField = document.getElementById("creator-section");
        const dateField = document.getElementById("creator-date");
        const durationField = document.getElementById("creator-duration");
        const parsedMaxScore = getTargetMaxScore();

        const rawGradeVal = gradeField ? gradeField.value : "";
        const rawSectionVal = sectionField ? sectionField.value : "";
        const expandedSections = typeof window.creatorExpandSectionValue === "function"
            ? window.creatorExpandSectionValue(rawSectionVal, rawGradeVal)
            : (rawSectionVal ? rawSectionVal.split(",").map(function (s) { return s.trim(); }).filter(Boolean) : []);

        const payload = {
            title: titleField ? titleField.value.trim() : "",
            subject: subjectField ? subjectField.value : "",
            grade: rawGradeVal,
            section: expandedSections.join(","),
            sections_selected: expandedSections,
            date: dateField ? dateField.value : "",
            duration: durationField ? parseInt(durationField.value, 10) : 45,
            max_score: Number.isNaN(parsedMaxScore) ? DEFAULT_MAX_SCORE : roundHalfUp2(parsedMaxScore),
            allow_late: false,
            sections: sections,
            draft_token: ensureDraftToken(),
        };
        if (state.editingExamId) {
            payload.exam_id = state.editingExamId;
        }
        return payload;
    }

    function validatePayload(payload, publish) {
        const errors = [];
        const activeToday = getActiveTodayIso();
        if (!payload.subject) {
            errors.push("Selecciona una materia.");
        }
        if (!payload.title) {
            errors.push("El título del examen es obligatorio.");
        } else if (!isValidExamTitle(payload.title)) {
            errors.push(EXAM_TITLE_INVALID_MSG);
        }
        if (!payload.grade) {
            errors.push("Selecciona el año.");
        }
        if (!payload.section) {
            errors.push("Selecciona la sección.");
        }
        if (!payload.date) {
            errors.push("Selecciona la fecha.");
        } else if (activeToday && payload.date < activeToday) {
            errors.push("La fecha de la evaluación no puede ser anterior a hoy.");
        }
        if (!payload.duration || payload.duration <= 0) {
            errors.push("La duración debe ser mayor que cero.");
        }
        const parsedTargetMax = parsePointsValue(payload.max_score);
        if (Number.isNaN(parsedTargetMax) || !isAllowedThresholdScore(parsedTargetMax)) {
            errors.push("La nota máxima debe ser uno de los umbrales permitidos: 5,00, 10,00, 15,00 o 20,00 puntos.");
        }

        let questionCount = 0;
        let totalPtsCents = 0;
        let hasLowPointQuestion = false;
        let hasHighPointQuestion = false;
        let hasNonHalfStepQuestion = false;
        const targetCents = isAllowedThresholdScore(parsedTargetMax) ? toCents(parsedTargetMax) : toCents(DEFAULT_MAX_SCORE);
        (payload.sections || []).forEach(function (sec) {
            (sec.questions || []).forEach(function (q) {
                questionCount += 1;
                const pts = parsePointsValue(q.points);
                const ptsCents = Number.isNaN(pts) ? NaN : toCents(pts);
                if (Number.isNaN(pts) || ptsCents < MIN_POINTS_CENTS) {
                    hasLowPointQuestion = true;
                } else if (!isValidHalfStepCents(ptsCents)) {
                    hasNonHalfStepQuestion = true;
                } else if (ptsCents > targetCents) {
                    hasHighPointQuestion = true;
                } else {
                    totalPtsCents += ptsCents;
                }
            });
        });
        if (hasLowPointQuestion) {
            errors.push("Cada pregunta debe tener una puntuación mínima de 0,50 puntos (no se permiten preguntas de 0 puntos).");
        }
        if (hasNonHalfStepQuestion) {
            errors.push(HALF_STEP_ERROR_MSG);
        }
        if (hasHighPointQuestion) {
            errors.push("La puntuación de cada pregunta no puede superar la nota máxima seleccionada (" + formatCents(targetCents) + " puntos).");
        }
        if (questionCount === 0 || totalPtsCents < MIN_POINTS_CENTS) {
            errors.push("No se puede guardar una evaluación con 0 puntos totales. Agrega al menos una pregunta con mínimo 0,50 puntos.");
        } else if (totalPtsCents !== targetCents) {
            errors.push("La suma de las preguntas (" + formatCents(totalPtsCents) + " pts) debe coincidir exactamente con la nota máxima seleccionada (" + formatCents(targetCents) + " pts).");
        }
        if (publish) {
            const readiness = evaluatePublishReadiness();
            if (!readiness.ready && errors.indexOf(readiness.reason) < 0) {
                errors.push(readiness.reason);
            }
        }
        return errors;
    }

    function clearFeedbackBanner() {
        if (state.feedbackTimer !== null) {
            window.clearTimeout(state.feedbackTimer);
            state.feedbackTimer = null;
        }
        if (feedback && typeof window.loyolaCancelAutoDismiss === "function") {
            window.loyolaCancelAutoDismiss(feedback);
        }
        if (feedback) {
            feedback.classList.add("hidden");
            feedback.classList.remove("loyola-alert-dismissing");
        }
    }

    function showFeedback(message, kind) {
        if (!feedback) {
            return;
        }
        if (state.feedbackTimer !== null) {
            window.clearTimeout(state.feedbackTimer);
            state.feedbackTimer = null;
        }
        if (typeof window.loyolaCancelAutoDismiss === "function") {
            window.loyolaCancelAutoDismiss(feedback);
        }
        feedback.textContent = message;
        feedback.classList.remove(
            "hidden",
            "loyola-alert-dismissing",
            "bg-red-50",
            "border-red-200",
            "text-red-700",
            "loyola-success-banner",
            "bg-[#14532d]",
            "border-[#0f3f22]",
            "text-white",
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
            feedback.classList.add("loyola-success-banner", "bg-[#14532d]", "border-[#0f3f22]", "text-white");
        } else {
            feedback.classList.add("bg-neutral-50", "border-neutral-200", "text-neutral-700");
        }
        if (typeof window.loyolaScheduleAutoDismiss === "function") {
            window.loyolaScheduleAutoDismiss(feedback, FEEDBACK_AUTO_DISMISS_MS, function (el) {
                el.classList.add("hidden");
                el.classList.remove("loyola-alert-dismissing");
            });
        } else {
            state.feedbackTimer = window.setTimeout(function () {
                state.feedbackTimer = null;
                if (feedback) feedback.classList.add("hidden");
            }, FEEDBACK_AUTO_DISMISS_MS);
        }
    }

    window.addEventListener("pagehide", function () {
        if (state.feedbackTimer !== null) {
            window.clearTimeout(state.feedbackTimer);
            state.feedbackTimer = null;
        }
    });
    window.addEventListener("beforeunload", function () {
        if (state.feedbackTimer !== null) {
            window.clearTimeout(state.feedbackTimer);
            state.feedbackTimer = null;
        }
    });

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
                    '<img src="/static/img/logo-loyola.png" alt="" class="loyola-inline-loader" aria-hidden="true"> Guardando...';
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
        syncPublishButtonState();
    }

    async function saveExam(publish, trigger) {
        if (state.savingExplicit) {
            return;
        }
        window.clearTimeout(state.autosaveTimer);
        if (state.inFlightAutosavePromise) {
            try {
                await state.inFlightAutosavePromise;
            } catch (_) {
                /* proceed with latest state */
            }
        }
        mergeDuplicateSectionsInDom({ announce: true });
        const zeroPointCard = findFirstZeroPointQuestionCard();
        if (zeroPointCard) {
            clearFeedbackBanner();
            focusZeroPointQuestionCard(zeroPointCard);
            return;
        }
        const payload = collectPayload();
        const errors = validatePayload(payload, publish);
        if (errors.length) {
            showFeedback(errors.join(" "), "error");
            return;
        }

        if (publish && typeof window.loyolaConfirm === "function") {
            const publishTitle = payload.title ? "«" + payload.title + "»" : "esta evaluación";
            const confirmedPublish = await window.loyolaConfirm({
                title: "Publicar evaluación",
                message: "¿Confirmas que deseas publicar " + publishTitle + "? Una vez publicada no podrá editarse y el enlace quedará disponible para los estudiantes.",
                confirmLabel: "Publicar",
                cancelLabel: "Cancelar",
                danger: false,
                icon: "fa-solid fa-paper-plane",
            });
            if (!confirmedPublish) {
                return;
            }
        }

        const csrfToken = getCsrfToken();
        if (!csrfToken) {
            showFeedback("No se encontró el token CSRF. Recarga la página.", "error");
            return;
        }

        payload.publish = Boolean(publish);
        payload.autosave = false;
        payload.client_today = getActiveTodayIso();
        payload.draft_token = ensureDraftToken();
        if (state.editingExamId) {
            payload.exam_id = state.editingExamId;
        }

        window.clearTimeout(state.autosaveTimer);
        state.savingExplicit = true;
        setSaveBusy(true, trigger);
        showFeedback(
            publish ? "Verificando y procesando la evaluación..." : "Guardando borrador...",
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

            state.dirty = false;
            state.hasUserModifiedSinceLoad = false;
            state.allowLeaveBypass = true;
            state.historyGuardArmed = false;
            if (result.published || result.state !== "draft") {
                state.editingExamId = null;
                state.loadedExistingExamId = null;
            } else if (result.exam_id) {
                state.editingExamId = result.exam_id;
                state.loadedExistingExamId = result.exam_id;
                if (result.draft_token) {
                    state.draftToken = result.draft_token;
                }
            }
            clearRecoverySnapshot({ resetToken: Boolean(result.published || result.state !== "draft") });

            const isPublished = Boolean(result.published) || (result.state && result.state !== "draft");
            const fallbackDetail =
                result.detail_url ||
                root.dataset.detailUrl.replace("/0/", "/" + result.exam_id + "/");
            const fallbackDraftList =
                result.evaluations_url ||
                (getDashboardBasePath() + "?vista=evaluaciones&subvista=monitoreo&borrador=" + encodeURIComponent(result.exam_id));
            const target =
                result.redirect_url ||
                (isPublished ? fallbackDetail : fallbackDraftList);
            window.location.assign(target);
        } catch (error) {
            state.savingExplicit = false;
            writeRecoverySnapshot();
            restoreSaveButtons();
            showFeedback(error.message || "No fue posible guardar la evaluación. Tu avance quedó resguardado localmente.", "error");
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initialize);
    } else {
        initialize();
    }
})();
