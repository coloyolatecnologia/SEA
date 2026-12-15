const ADMIN_MOCK_STORAGE_KEY = "loyola-admin-mock-v1";
const ADMIN_CALENDAR_MONTHS = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
let adminCalendarEvents = {};
let adminCalendarCursor = null;
let adminCalendarTodayKey = null;

function readAdminApiConfig() {
    const node = document.getElementById("admin-api-config");
    if (!node) {
        return {};
    }
    return {
        csrf: node.dataset.csrf || "",
        userSaveUrl: node.dataset.userSaveUrl || "",
        userDeleteUrl: node.dataset.userDeleteUrl || "",
        subjectsListUrl: node.dataset.subjectsListUrl || "",
        subjectSaveUrl: node.dataset.subjectSaveUrl || "",
        subjectDeleteUrl: node.dataset.subjectDeleteUrl || "",
        studentsListUrl: node.dataset.studentsListUrl || "",
        studentSaveUrl: node.dataset.studentSaveUrl || "",
        studentDeleteUrl: node.dataset.studentDeleteUrl || ""
    };
}

const adminApiConfig = readAdminApiConfig();

function adminApiDeleteUrl(base, id) {
    return base.replace("/0/delete/", "/" + encodeURIComponent(id) + "/delete/");
}

function normalizeSubjectInputText(value) {
    return String(value === undefined || value === null ? "" : value).replace(/\s+/g, " ").trim();
}

function isValidSubjectNameClient(name) {
    return Boolean(name) && /[0-9A-Za-zÀ-ÖØ-öø-ÿ]/.test(name);
}

function normalizeSubjectRow(subject, index) {
    return {
        id: subject.id || ("s" + (subject.db_id || index + 1)),
        db_id: subject.db_id || null,
        name: subject.name,
        english_name: subject.english_name || "",
        level: subject.level || "Educación Secundaria",
        slug: subject.slug || "",
        order_index: subject.order_index || (index + 1),
        grade: "Todos los grados",
        sections: "A,B,C",
        teacher: subject.teacher || "Equipo docente",
        educator_count: subject.educator_count || 0,
        status: "Activa"
    };
}

function normalizeUserRow(user) {
    const subjectNames = Array.isArray(user.subjects)
        ? user.subjects.join(", ")
        : (user.subjects || "");
    const assignedGroups = Array.isArray(user.assigned_groups) ? user.assigned_groups.slice() : [];
    const grades = Array.isArray(user.grades) ? user.grades.slice() : [];
    return Object.assign({}, user, {
        id: user.id || ("u" + user.db_id),
        subjects: subjectNames,
        subject_ids: Array.isArray(user.subject_ids) ? user.subject_ids.slice() : [],
        academic_group_ids: Array.isArray(user.academic_group_ids) ? user.academic_group_ids.slice() : [],
        assigned_groups: assignedGroups,
        grades: grades,
        grades_sections_label: user.grades_sections_label || ""
    });
}

function updateAdminAcademicLevelsCache(levels) {
    if (!Array.isArray(levels)) {
        return;
    }
    const node = document.getElementById("admin-academic-levels");
    if (node) {
        node.textContent = JSON.stringify(levels);
    }
}

function normalizeStudentRow(student, index) {
    const cedula = student.cedula || "Sin asignar";
    const hasCedula = cedula && cedula !== "Sin asignar";
    return {
        id: student.id || ("st" + (student.db_id || index + 1)),
        db_id: student.db_id || null,
        name: student.name || "",
        first_name: student.first_name || "",
        last_name: student.last_name || "",
        cedula: cedula,
        grade: student.grade || "",
        section: student.section || "",
        status: student.status || "Activo",
        access: student.access || (hasCedula ? "Autorizado" : "Pendiente"),
        hidden_from_view: false
    };
}

async function refreshAdminStudentsFromServer() {
    if (!adminApiConfig.studentsListUrl) {
        return adminMockData.students;
    }
    try {
        const data = await getAdminApi(adminApiConfig.studentsListUrl);
        if (Array.isArray(data.students)) {
            adminMockData.students = data.students.map(normalizeStudentRow);
            persistAdminMockData();
            populateAdminMockFilters();
            renderAdminRoster();
            renderAdminCounts();
        }
    } catch (_) {
    }
    return adminMockData.students;
}

async function refreshAdminSubjectsFromServer() {
    if (!adminApiConfig.subjectsListUrl) {
        return adminMockData.subjects;
    }
    const data = await getAdminApi(adminApiConfig.subjectsListUrl);
    if (Array.isArray(data.subjects)) {
        adminMockData.subjects = data.subjects.map(normalizeSubjectRow);
        persistAdminMockData();
        renderAdminSubjects();
    }
    return adminMockData.subjects;
}

async function postAdminApi(url, payload) {
    const response = await fetch(url, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-CSRFToken": adminApiConfig.csrf
        },
        body: JSON.stringify(payload)
    });
    const data = await response.json().catch(function () { return {}; });
    if (!response.ok || data.ok !== true) {
        throw new Error(data.error || "No se pudo guardar el cambio en la base de datos.");
    }
    return data;
}

async function getAdminApi(url) {
    const response = await fetch(url, {
        method: "GET",
        headers: {
            "Accept": "application/json"
        }
    });
    const data = await response.json().catch(function () { return {}; });
    if (!response.ok || data.ok !== true) {
        throw new Error(data.error || "No se pudo consultar la base de datos.");
    }
    return data;
}

function reloadAfterAdminSave(message) {
    showAdminToast(message);
    window.setTimeout(function () { window.location.reload(); }, 300);
}

function defaultAdminMockData() {
    return {
        users: [
            { id: "u1", name: "Ana Abreu", email: "ana.abreu@loyolagumilla.edu", role: "Docente", subjects: "Matemáticas, Física", status: "Activo" },
            { id: "u2", name: "Carlos Bermúdez", email: "carlos.bermudez@loyolagumilla.edu", role: "Docente", subjects: "Biología, Química", status: "Activo" },
            { id: "u3", name: "Diana Chirinos", email: "diana.chirinos@loyolagumilla.edu", role: "Coordinador", subjects: "Español, Historia", status: "Activo" },
            { id: "u4", name: "Eduardo Fuentes", email: "eduardo.fuentes@loyolagumilla.edu", role: "Docente", subjects: "Programación, Física", status: "Inactivo" }
        ],
        subjects: [
            { id: "s1", name: "Matemáticas", level: "Educación Secundaria", grade: "4to Año", sections: "A,C", teacher: "Ana Abreu", status: "Activa" },
            { id: "s2", name: "Física", level: "Educación Secundaria", grade: "4to Año", sections: "A,C", teacher: "Ana Abreu", status: "Activa" },
            { id: "s3", name: "Química", level: "Educación Secundaria", grade: "5to Año", sections: "B,C", teacher: "Carlos Bermúdez", status: "Activa" },
            { id: "s4", name: "Programación", level: "Educación Secundaria", grade: "5to Año", sections: "A,B,C", teacher: "Elena Educator", status: "Activa" },
            { id: "s5", name: "Historia", level: "Educación Secundaria", grade: "5to Año", sections: "A,B,C", teacher: "Diana Chirinos", status: "Activa" },
            { id: "s6", name: "Geopolítica", level: "Educación Secundaria", grade: "5to Año", sections: "A,B,C", teacher: "Diana Chirinos", status: "Activa" },
            { id: "s7", name: "Pertenencia Ciudadana", level: "Educación Secundaria", grade: "4to Año", sections: "A,B,C", teacher: "Diana Chirinos", status: "Activa" },
            { id: "s8", name: "Lingüística", level: "Educación Secundaria", grade: "6to Grado", sections: "A,B,C", teacher: "Diana Chirinos", status: "Activa" },
            { id: "s9", name: "Inglés", level: "Educación Secundaria", grade: "5to Año", sections: "A,B,C", teacher: "Ana Abreu", status: "Activa" },
            { id: "s10", name: "Biología", level: "Educación Secundaria", grade: "5to Año", sections: "A,B,C", teacher: "Carlos Bermúdez", status: "Activa" },
            { id: "s11", name: "Deportes", level: "Educación Secundaria", grade: "4to Año", sections: "A,B,C", teacher: "Eduardo Fuentes", status: "Activa" },
            { id: "s12", name: "Música", level: "Educación Secundaria", grade: "3er Año", sections: "A,B,C", teacher: "Elena Educator", status: "Activa" },
            { id: "s13", name: "Arte", level: "Educación Secundaria", grade: "3er Año", sections: "A,B,C", teacher: "Elena Educator", status: "Activa" },
            { id: "s14", name: "ITP", level: "Educación Secundaria", grade: "4to Año", sections: "A,B,C", teacher: "Elena Educator", status: "Activa" }
        ],
        periods: [
            { id: "p1", name: "Primer Lapso", code: "Lapso 01", start: "2026-09-14", end: "2026-12-18", status: "Activo", closedGrades: "Ninguno" },
            { id: "p2", name: "Segundo Lapso", code: "Lapso 02", start: "2027-01-11", end: "2027-03-26", status: "Programado", closedGrades: "Ninguno" },
            { id: "p3", name: "Tercer Lapso", code: "Lapso 03", start: "2027-04-12", end: "2027-06-25", status: "Programado", closedGrades: "Ninguno" }
        ],
        students: [
            { id: "st1", name: "Frank Chacón", cedula: "30.184.232", grade: "5to Año", section: "A", status: "Activo", access: "Autorizado" },
            { id: "st2", name: "Tyron Rojas", cedula: "Sin asignar", grade: "5to Año", section: "A", status: "Activo", access: "Pendiente" },
            { id: "st3", name: "Miguel Nuñez", cedula: "Sin asignar", grade: "5to Año", section: "B", status: "Activo", access: "Pendiente" },
            { id: "st4", name: "Miguel Gonzalez", cedula: "Sin asignar", grade: "5to Año", section: "C", status: "Activo", access: "Pendiente" },
            { id: "st5", name: "Valeria Castillo", cedula: "28.456.901", grade: "4to Año", section: "A", status: "Activo", access: "Autorizado" },
            { id: "st6", name: "Sebastián Díaz", cedula: "29.102.774", grade: "4to Año", section: "C", status: "Activo", access: "Autorizado" },
            { id: "st7", name: "Camila Rodríguez", cedula: "31.220.458", grade: "6to Grado", section: "B", status: "Activo", access: "Autorizado" },
            { id: "st8", name: "Andrés Morales", cedula: "27.998.120", grade: "5to Grado", section: "A", status: "Inactivo", access: "Suspendido" },
            { id: "st9", name: "Lucía Pérez", cedula: "30.771.665", grade: "Preescolar", section: "A", status: "Activo", access: "Autorizado" },
            { id: "st10", name: "Jorge Rondón", cedula: "26.540.883", grade: "3er Año", section: "B", status: "Activo", access: "Autorizado" }
        ],
        evaluations: [
            { id: "e1", title: "Examen de Matemáticas", subject: "Matemáticas", grade: "4to Año", sections: "A,C", teacher: "Ana Abreu", date: "2026-11-20", status: "Programada", token: "MAT-4A-1120" },
            { id: "e2", title: "Evaluación de Biología", subject: "Biología", grade: "5to Año", sections: "A,B,C", teacher: "Carlos Bermúdez", date: "2026-11-27", status: "Programada", token: "BIO-5A-1127" },
            { id: "e3", title: "Prueba de Física", subject: "Física", grade: "4to Año", sections: "A,C", teacher: "Ana Abreu", date: "2026-12-04", status: "Activa", token: "FIS-4A-1204" },
            { id: "e4", title: "Evaluación de Programación", subject: "Programación", grade: "5to Año", sections: "A,B,C", teacher: "Elena Educator", date: "2026-12-11", status: "Programada", token: "PRO-5A-1211" },
            { id: "e5", title: "Examen de Inglés", subject: "Inglés", grade: "6to Grado", sections: "A,B,C", teacher: "Ana Abreu", date: "2026-12-16", status: "Programada", token: "ING-6G-1216" },
            { id: "e6", title: "Evaluación de Química", subject: "Química", grade: "5to Año", sections: "B,C", teacher: "Carlos Bermúdez", date: "2026-12-18", status: "Programada", token: "QUI-5A-1218" }
        ]
    };
}

function cloneAdminMockDefaults() {
    return JSON.parse(JSON.stringify(defaultAdminMockData()));
}

function loadAdminMockData() {
    try {
        const raw = localStorage.getItem(ADMIN_MOCK_STORAGE_KEY);
        if (!raw) {
            return cloneAdminMockDefaults();
        }
        const parsed = JSON.parse(raw);
        const defaults = cloneAdminMockDefaults();
        Object.keys(defaults).forEach(function (key) {
            if (!Array.isArray(parsed[key])) {
                parsed[key] = defaults[key];
            }
        });
        return parsed;
    } catch (error) {
        return cloneAdminMockDefaults();
    }
}

function readAdminPortalData() {
    const node = document.getElementById("admin-portal-data");
    if (!node) {
        return null;
    }
    try {
        return JSON.parse(node.textContent);
    } catch (error) {
        return null;
    }
}

function applyAdminPortalData(data) {
    if (!data) {
        return;
    }
    if (Array.isArray(data.users)) {
        adminMockData.users = data.users.map(normalizeUserRow);
    }
    if (Array.isArray(data.subjects)) {
        adminMockData.subjects = data.subjects.map(normalizeSubjectRow);
    }
    if (Array.isArray(data.students)) {
        adminMockData.students = data.students.map(normalizeStudentRow);
    }
    if (Array.isArray(data.evaluations)) {
        adminMockData.evaluations = data.evaluations.map(function (evaluation, index) {
            return {
                id: "e" + (index + 1),
                title: evaluation.title,
                subject: evaluation.subject,
                grade: evaluation.grade,
                sections: evaluation.sections,
                teacher: evaluation.teacher || "Equipo docente",
                date: evaluation.date,
                status: evaluation.status,
                token: evaluation.token,
                submission_count: evaluation.submission_count || 0,
                graded_count: evaluation.graded_count || 0
            };
        });
    }
}

let adminMockData = loadAdminMockData();
applyAdminPortalData(readAdminPortalData());
let evaluationFilter = "all";
let evaluationScope = { grade: "", section: "" };
let rosterFilter = { query: "", grade: "", section: "" };
let mockSubmitHandler = null;
let mockConfirmHandler = null;

function persistAdminMockData() {
    try {
        localStorage.setItem(ADMIN_MOCK_STORAGE_KEY, JSON.stringify(adminMockData));
    } catch (error) {
    }
}

function adminMockUid(prefix) {
    return prefix + "-" + Date.now().toString(36) + "-" + Math.floor(Math.random() * 10000).toString(36);
}

function escapeAdminHtml(value) {
    return String(value === undefined || value === null ? "" : value).replace(/[&<>"']/g, function (character) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character];
    });
}

function adminMockElement(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
        node.className = className;
    }
    if (text !== undefined) {
        node.textContent = text;
    }
    return node;
}

function dataAttributeString(attributes) {
    return Object.keys(attributes || {}).map(function (key) {
        return 'data-' + key + '="' + escapeAdminHtml(attributes[key]) + '"';
    }).join(" ");
}

function adminActionButton(label, action, attributes, className) {
    const classes = className || "text-loyola text-xs font-bold hover:underline";
    return '<button type="button" data-action="' + action + '" ' + dataAttributeString(attributes) + ' class="' + classes + '">' + escapeAdminHtml(label) + "</button>";
}

function adminBadge(text, tone, titleText, extraAttributes) {
    const palette = {
        red: "loyola-institutional-pill loyola-status-pill loyola-status-pill-pending bg-loyola text-white border border-loyola",
        dark: "bg-neutral-800 text-neutral-100 border border-neutral-700",
        green: "loyola-success-pill bg-[#14532d] text-white border border-[#0f3f22]",
        amber: "bg-[#f5efe6] text-[#6e5028] border border-[#e6d8c3]",
        neutral: "bg-neutral-100 text-neutral-700 border border-neutral-200"
    };
    const titleAttr = titleText ? ' title="' + escapeAdminHtml(titleText) + '"' : "";
    const extraAttr = extraAttributes ? " " + dataAttributeString(extraAttributes) : "";
    return '<span' + titleAttr + extraAttr + ' class="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold ' + (palette[tone] || palette.neutral) + '">' + escapeAdminHtml(text) + "</span>";
}

function visibleAdminItems(collection) {
    return (adminMockData[collection] || []).filter(function (item) {
        return !item.hidden_from_view;
    });
}

function adminRowHtml(title, subtitle, badgesHtml, actionsHtml) {
    return '<div class="px-5 py-3 flex flex-col md:flex-row md:items-center justify-between gap-3">' +
        '<div class="min-w-0">' +
        '<p class="text-sm font-bold text-neutral-900 truncate">' + escapeAdminHtml(title) + "</p>" +
        '<p class="text-[11px] text-neutral-500 font-medium mt-0.5">' + escapeAdminHtml(subtitle) + "</p>" +
        '<div class="flex flex-wrap gap-1.5 mt-2">' + (badgesHtml || "") + "</div>" +
        "</div>" +
        '<div class="flex items-center gap-3 shrink-0">' + actionsHtml + "</div>" +
        "</div>";
}

function setAdminText(id, value) {
    const node = document.getElementById(id);
    if (node) {
        node.textContent = value;
    }
}

function focusAdminElement(id) {
    const node = document.getElementById(id);
    if (node) {
        node.scrollIntoView({ behavior: "smooth", block: "center" });
    }
}

const adminToastTimers = new Map();
function clearAdminToastTimers() {
    adminToastTimers.forEach(function (timerId) {
        window.clearTimeout(timerId);
    });
    adminToastTimers.clear();
}
window.addEventListener("pagehide", clearAdminToastTimers);
window.addEventListener("beforeunload", clearAdminToastTimers);

function showAdminToast(message, tone) {
    let host = document.getElementById("admin-mock-toast");
    if (!host) {
        host = adminMockElement("div", "fixed bottom-5 right-5 z-[70] space-y-2");
        host.id = "admin-mock-toast";
        document.body.appendChild(host);
    }
    const palette = tone === "error" ? "bg-charcoal border-l-4 border-loyola" : "bg-charcoal border-l-4 border-white";
    const toast = adminMockElement("div", palette + " text-white text-xs font-bold px-4 py-3 rounded shadow-lg modal-animate", message);
    host.appendChild(toast);
    const timerId = window.setTimeout(function () {
        adminToastTimers.delete(toast);
        toast.remove();
    }, 5000);
    adminToastTimers.set(toast, timerId);
}

function ensureAdminMockModal() {
    if (document.getElementById("admin-mock-modal")) {
        return document.getElementById("admin-mock-modal");
    }
    const overlay = adminMockElement("div", "hidden fixed inset-0 z-[60] items-center justify-center bg-neutral-900/50 p-4");
    overlay.id = "admin-mock-modal";
    overlay.innerHTML =
        '<div class="bg-white border border-neutral-200 rounded-2xl w-full max-w-2xl p-6 shadow-2xl modal-animate space-y-5">' +
        '<div class="flex items-start justify-between gap-4 border-b border-neutral-200 pb-4">' +
        '<div><p id="admin-mock-modal-eyebrow" class="text-[10px] font-black text-loyola uppercase tracking-widest mb-1"></p>' +
        '<h3 id="admin-mock-modal-title" class="text-xl font-black text-neutral-900"></h3>' +
        '<p id="admin-mock-modal-subtitle" class="text-[11px] text-neutral-500 font-medium mt-1"></p></div>' +
        '<button type="button" data-action="mock-modal-close" class="w-8 h-8 rounded-lg border border-neutral-200 text-neutral-500 hover:text-neutral-900 hover:border-neutral-300 flex items-center justify-center transition-colors" aria-label="Cerrar">&times;</button>' +
        "</div>" +
        '<div id="admin-mock-modal-body" class="max-h-[60vh] overflow-y-auto pr-1"></div>' +
        '<div id="admin-mock-modal-footer" class="flex items-center justify-end gap-3 border-t border-neutral-200 pt-4"></div>' +
        "</div>";
    document.body.appendChild(overlay);
    return overlay;
}

function toggleAdminFormAccordion(panelId, chevronId) {
    const panel = document.getElementById(panelId);
    if (!panel) {
        return;
    }
    panel.classList.toggle("hidden");
    const chevron = document.getElementById(chevronId);
    if (chevron) {
        chevron.classList.toggle("rotate-180");
    }
}

function adminSelectedValueSet(value) {
    const raw = Array.isArray(value)
        ? value
        : (value === undefined || value === null || value === "" ? [] : String(value).split(","));
    return new Set(raw.map(function (item) { return String(item).trim(); }).filter(Boolean));
}

function adminAccordionCheckbox(fieldName, value, label, checked, titleText) {
    return '<label class="flex items-start gap-2 text-xs leading-tight" title="' + escapeAdminHtml(titleText || label) + '">' +
        '<input type="checkbox" value="' + escapeAdminHtml(value) + '" data-field="' + escapeAdminHtml(fieldName) + '"' + (checked ? " checked" : "") +
        ' class="mt-0.5 rounded text-loyola focus:ring-loyola"><span>' + escapeAdminHtml(label) + "</span></label>";
}

function adminSubjectAccordionField(fieldName, value) {
    const selected = adminSelectedValueSet(value);
    const levels = [];
    const byLevel = {};
    visibleAdminItems("subjects").forEach(function (subject) {
        const level = subject.level || "Sin nivel";
        if (!byLevel[level]) {
            byLevel[level] = [];
            levels.push(level);
        }
        byLevel[level].push(subject);
    });
    if (!levels.length) {
        return '<p class="text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded-lg p-3">No hay materias registradas en la base de datos.</p>';
    }
    const groups = levels.map(function (level, index) {
        const panelId = "admin-subject-level-" + index;
        const chevronId = "admin-subject-chevron-" + index;
        const items = byLevel[level].map(function (subject) {
            const itemValue = subject.db_id != null ? subject.db_id : subject.id;
            return adminAccordionCheckbox(
                fieldName,
                itemValue,
                subject.name,
                selected.has(String(itemValue)),
                "Materia: " + subject.name
            );
        }).join("");
        return '<div class="border border-neutral-200 rounded-lg overflow-hidden">' +
            '<button type="button" onclick="toggleAdminFormAccordion(\'' + panelId + '\', \'' + chevronId + '\')" class="w-full px-3 py-2.5 bg-neutral-50 hover:bg-neutral-100 flex items-center justify-between text-left transition-colors">' +
            '<span class="text-xs font-bold text-neutral-900">' + escapeAdminHtml(level) + "</span>" +
            '<i id="' + chevronId + '" class="fa-solid fa-chevron-down text-[10px] text-neutral-500 transition-transform duration-200"></i>' +
            "</button>" +
            '<div id="' + panelId + '" class="hidden border-t border-neutral-100 bg-white p-3">' +
            '<div class="grid grid-cols-2 sm:grid-cols-3 gap-2">' + items + "</div></div></div>";
    }).join("");
    return '<div class="space-y-2">' + groups + "</div>";
}

function adminGroupAccordionField(fieldName, value) {
    const selected = adminSelectedValueSet(value);
    const levels = adminAcademicLevelCatalog();
    if (!levels.length) {
        return '<p class="text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded-lg p-3">No hay años ni secciones registrados en la base de datos.</p>';
    }
    let counter = 0;
    const levelHtml = levels.map(function (level) {
        const grades = (level.grades || []).map(function (entry) {
            const grade = typeof entry === "string" ? entry : entry.grade;
            const sections = typeof entry === "string" ? [] : (entry.sections || []);
            if (!grade) {
                return "";
            }
            const sectionItems = sections.map(function (sectionEntry) {
                const section = typeof sectionEntry === "string" ? sectionEntry : sectionEntry.section;
                const dbId = typeof sectionEntry === "string" ? null : sectionEntry.db_id;
                if (!section || dbId === null || dbId === undefined) {
                    return "";
                }
                return adminAccordionCheckbox(
                    fieldName,
                    dbId,
                    "Sección " + section,
                    selected.has(String(dbId)),
                    "Año: " + grade + " · Sección: " + section
                );
            }).filter(Boolean).join("");
            if (!sectionItems) {
                return "";
            }
            counter += 1;
            const panelId = "admin-group-section-" + counter;
            const chevronId = "admin-group-chevron-" + counter;
            return '<div class="border border-neutral-200 rounded-lg overflow-hidden">' +
                '<button type="button" onclick="toggleAdminFormAccordion(\'' + panelId + '\', \'' + chevronId + '\')" class="w-full px-3 py-2 bg-white hover:bg-neutral-50 flex items-center justify-between text-left transition-colors">' +
                '<span class="text-[11px] font-bold text-neutral-800">' + escapeAdminHtml(grade) + "</span>" +
                '<i id="' + chevronId + '" class="fa-solid fa-chevron-down text-[9px] text-neutral-400 transition-transform duration-200"></i>' +
                "</button>" +
                '<div id="' + panelId + '" class="hidden border-t border-neutral-100 bg-neutral-50 p-2">' +
                '<div class="grid grid-cols-2 sm:grid-cols-4 gap-2">' + sectionItems + "</div></div></div>";
        }).filter(Boolean).join("");
        if (!grades) {
            return "";
        }
        counter += 1;
        const panelId = "admin-group-level-" + counter;
        const chevronId = "admin-group-level-chevron-" + counter;
        return '<div class="border border-neutral-200 rounded-lg overflow-hidden bg-neutral-50">' +
            '<button type="button" onclick="toggleAdminFormAccordion(\'' + panelId + '\', \'' + chevronId + '\')" class="w-full px-3 py-2.5 bg-neutral-100 hover:bg-neutral-200/70 flex items-center justify-between text-left transition-colors">' +
            '<span class="text-xs font-black text-neutral-900 uppercase tracking-wide">' + escapeAdminHtml(level.level || "Sin nivel") + "</span>" +
            '<i id="' + chevronId + '" class="fa-solid fa-chevron-down text-[10px] text-neutral-500 transition-transform duration-200"></i>' +
            "</button>" +
            '<div id="' + panelId + '" class="hidden border-t border-neutral-200 p-2 space-y-2">' + grades + "</div></div>";
    }).filter(Boolean).join("");
    if (!levelHtml) {
        return '<p class="text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded-lg p-3">No hay años ni secciones registrados en la base de datos.</p>';
    }
    return '<div class="space-y-2">' + levelHtml + "</div>";
}

function adminFieldControl(field, value) {
    const attributes = 'data-field="' + escapeAdminHtml(field.name) + '" class="w-full text-xs bg-white border border-neutral-300 rounded-xl focus:outline-none focus:border-neutral-900 px-3 py-2.5 font-medium"';
    if (field.type === "subject_accordion") {
        return adminSubjectAccordionField(field.name, value);
    }
    if (field.type === "group_accordion") {
        return adminGroupAccordionField(field.name, value);
    }
    if (field.type === "checkboxes") {
        const items = Array.isArray(field.items) ? field.items : [];
        const selected = Array.isArray(value) ? value : (value ? String(value).split(",").map(function (part) { return part.trim(); }) : []);
        const html = items.map(function (item) {
            const itemValue = item.value !== undefined && item.value !== null ? item.value : item;
            const itemLabel = item.label !== undefined && item.label !== null ? item.label : item;
            const checked = selected.indexOf(String(itemValue)) >= 0 ? " checked" : "";
            return '<label class="flex items-start gap-2 text-xs leading-none"><input type="checkbox" value="' + escapeAdminHtml(itemValue) + '" data-field="' + escapeAdminHtml(field.name) + '"' + checked + ' class="mt-0.5 rounded text-loyola focus:ring-loyola"><span>' + escapeAdminHtml(itemLabel) + "</span></label>";
        }).join("");
        return '<div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2 text-xs">' + html + "</div>";
    }
    if (field.type === "select") {
        const options = (field.options || []).map(function (option) {
            const optionValue = typeof option === "string" ? option : option.value;
            const optionLabel = typeof option === "string" ? option : option.label;
            return '<option value="' + escapeAdminHtml(optionValue) + '"' + (String(value) === String(optionValue) ? " selected" : "") + ">" + escapeAdminHtml(optionLabel) + "</option>";
        }).join("");
        return '<select ' + attributes + ">" + options + "</select>";
    }
    if (field.type === "textarea") {
        return '<textarea ' + attributes + ' rows="' + (field.rows || 3) + '">' + escapeAdminHtml(value) + "</textarea>";
    }
    const inputType = field.type || "text";
    const minLenAttr = field.minLength ? 'minlength="' + Number(field.minLength) + '" ' : "";
    const helpHtml = field.helpText
        ? '<span data-field-help="' + escapeAdminHtml(field.name) + '" class="block text-[11px] text-neutral-500 font-medium mt-1">' + escapeAdminHtml(field.helpText) + "</span>"
        : "";
    const feedbackHtml = '<span data-field-feedback="' + escapeAdminHtml(field.name) + '" class="hidden block text-[11px] text-red-700 font-semibold mt-1"></span>';
    return '<input type="' + escapeAdminHtml(inputType) + '" value="' + escapeAdminHtml(value) + '" placeholder="' + escapeAdminHtml(field.placeholder || "") + '" ' + minLenAttr + (field.required ? "required " : "") + attributes + ">" + helpHtml + feedbackHtml;
}

function collectAdminMockForm() {
    const values = {};
    const checkboxGroups = {};
    document.querySelectorAll("#admin-mock-form [data-field]").forEach(function (control) {
        const name = control.dataset.field;
        if (control.type === "checkbox") {
            if (!checkboxGroups[name]) {
                checkboxGroups[name] = [];
            }
            if (control.checked) {
                checkboxGroups[name].push(control.value);
            }
        } else if (control.type === "password") {
            values[name] = control.value;
        } else {
            values[name] = control.value.trim();
        }
    });
    Object.keys(checkboxGroups).forEach(function (name) {
        values[name] = checkboxGroups[name];
    });
    return values;
}

function closeAdminMockModal() {
    const modal = document.getElementById("admin-mock-modal");
    if (!modal) {
        return;
    }
    modal.classList.add("hidden");
    modal.classList.remove("flex");
    mockSubmitHandler = null;
    mockConfirmHandler = null;
}

function showAdminModalError(message) {
    const box = document.getElementById("admin-mock-modal-error");
    if (!box) {
        showAdminToast(message, "error");
        return;
    }
    if (!message) {
        box.textContent = "";
        box.classList.add("hidden");
        return;
    }
    box.textContent = message;
    box.classList.remove("hidden");
}

function setAdminModalBusy(busy, label) {
    const submitBtn = document.querySelector('#admin-mock-modal-footer button[type="submit"]');
    if (!submitBtn) {
        return;
    }
    if (!submitBtn.dataset.originalLabel) {
        submitBtn.dataset.originalLabel = submitBtn.textContent;
    }
    submitBtn.disabled = Boolean(busy);
    submitBtn.classList.toggle("opacity-60", Boolean(busy));
    submitBtn.classList.toggle("cursor-not-allowed", Boolean(busy));
    submitBtn.textContent = busy ? (label || "Guardando...") : submitBtn.dataset.originalLabel;
}

function openAdminMockModal(options) {
    const modal = ensureAdminMockModal();
    document.getElementById("admin-mock-modal-eyebrow").textContent = options.eyebrow || "Administración · Base de datos";
    document.getElementById("admin-mock-modal-title").textContent = options.title || "";
    document.getElementById("admin-mock-modal-subtitle").textContent = options.subtitle || "";
    const body = document.getElementById("admin-mock-modal-body");
    const footer = document.getElementById("admin-mock-modal-footer");
    const errorHtml = '<div id="admin-mock-modal-error" class="hidden mb-3 bg-red-50 border border-red-200 text-red-700 text-xs font-semibold rounded-lg px-3.5 py-2.5" role="alert"></div>';
    if (options.bodyHtml) {
        body.innerHTML = errorHtml + options.bodyHtml;
    } else {
        const fields = (options.fields || []).map(function (field) {
            const value = (options.values || {})[field.name];
            const wide = field.wide || field.type === "subject_accordion" || field.type === "group_accordion";
            const wrapperTag = wide ? "div" : "label";
            return "<" + wrapperTag + ' class="block space-y-1.5' + (wide ? " md:col-span-2" : "") + '">' +
                '<span class="text-[10px] font-black text-neutral-700 uppercase tracking-wide">' + escapeAdminHtml(field.label) + "</span>" +
                adminFieldControl(field, value === undefined ? "" : value) +
                "</" + wrapperTag + ">";
        }).join("");
        body.innerHTML = errorHtml + '<form id="admin-mock-form" class="grid grid-cols-1 md:grid-cols-2 gap-4">' + fields + (options.extraFormHtml || "") + "</form>";
    }
    footer.innerHTML =
        '<button type="button" data-action="mock-modal-close" class="px-4 py-2 rounded-lg border border-neutral-300 bg-white text-xs font-bold text-neutral-800 hover:bg-neutral-50 transition-colors">Cancelar</button>' +
        (options.submitLabel ? '<button type="submit" form="admin-mock-form" class="px-4 py-2 rounded-lg bg-loyola hover:bg-red-800 text-white text-xs font-bold transition-colors">' + escapeAdminHtml(options.submitLabel) + "</button>" : "");
    mockSubmitHandler = options.onSubmit || null;
    const form = document.getElementById("admin-mock-form");
    if (form) {
        form.addEventListener("submit", function (event) {
            event.preventDefault();
            showAdminModalError("");
            const handler = mockSubmitHandler;
            const values = collectAdminMockForm();
            if (options.asyncSubmit) {
                if (handler) {
                    handler(values, {
                        showError: showAdminModalError,
                        setBusy: setAdminModalBusy,
                        close: closeAdminMockModal
                    });
                }
                return;
            }
            closeAdminMockModal();
            if (handler) {
                handler(values);
            }
        });
    }
    modal.classList.remove("hidden");
    modal.classList.add("flex");
    if (typeof options.onOpen === "function") {
        options.onOpen(modal);
    }
}

function openAdminMockDetails(title, subtitle, rows) {
    const bodyHtml = '<dl class="space-y-2.5">' + rows.map(function (row) {
        return '<div class="bg-neutral-50 border border-neutral-200 rounded-xl px-3.5 py-2.5">' +
            '<dt class="text-[10px] font-bold text-neutral-500 uppercase tracking-wider">' + escapeAdminHtml(row[0]) + "</dt>" +
            '<dd class="text-sm font-bold text-neutral-900 mt-0.5">' + escapeAdminHtml(row[1]) + "</dd>" +
            "</div>";
    }).join("") + "</dl>";
    openAdminMockModal({ title: title, subtitle: subtitle, bodyHtml: bodyHtml });
}

function openAdminMockConfirm(title, message, confirmLabel, onConfirm) {
    openAdminMockModal({
        title: title,
        bodyHtml: '<p class="text-sm text-neutral-600 font-medium leading-relaxed">' + escapeAdminHtml(message) + "</p>",
        submitLabel: null
    });
    const footer = document.getElementById("admin-mock-modal-footer");
    footer.innerHTML += '<button type="button" id="admin-mock-confirm" class="px-4 py-2 rounded-lg bg-loyola hover:bg-red-800 text-white text-xs font-bold transition-colors">' + escapeAdminHtml(confirmLabel) + "</button>";
    mockConfirmHandler = onConfirm;
    document.getElementById("admin-mock-confirm").addEventListener("click", function () {
        const handler = mockConfirmHandler;
        closeAdminMockModal();
        if (handler) {
            handler();
        }
    });
}

function mountAdminMockContainers() {
    if (!document.getElementById("admin-user-list")) {
        const panel = document.querySelector('[data-admin-panel="users"]');
        if (panel) {
            panel.appendChild(adminMockElement("div")).innerHTML =
                '<div class="bg-white rounded-2xl border border-neutral-200 overflow-hidden">' +
                '<div class="px-5 py-4 border-b border-neutral-200 flex items-center justify-between gap-3">' +
                '<div><p class="text-[10px] font-black text-loyola uppercase tracking-widest">Directorio de acceso</p>' +
                '<p class="text-xs text-neutral-500 font-medium mt-1">Docentes, coordinadores y asignaciones académicas.</p></div>' +
                adminActionButton("Nuevo usuario", "user-new", {}, "bg-loyola hover:bg-red-800 text-white text-xs font-bold px-3.5 py-2 rounded-lg transition-colors") +
                "</div>" +
                '<div id="admin-user-list" class="divide-y divide-neutral-100"></div></div>';
        }
    }
    if (!document.getElementById("admin-subject-list")) {
        const panel = document.querySelector('[data-admin-panel="subjects"]');
        if (panel) {
            panel.appendChild(adminMockElement("div")).innerHTML =
                '<div class="bg-white rounded-2xl border border-neutral-200 overflow-hidden">' +
                '<div class="px-5 py-4 border-b border-neutral-200 flex items-center justify-between gap-3">' +
                '<div><p class="text-[10px] font-black text-loyola uppercase tracking-widest">Materias evaluables</p>' +
                '<p class="text-xs text-neutral-500 font-medium mt-1">Catálogo institucional de materias sincronizado con la base de datos.</p></div>' +
                adminActionButton("Nueva materia", "subject-new", {}, "bg-loyola hover:bg-red-800 text-white text-xs font-bold px-3.5 py-2 rounded-lg transition-colors") +
                "</div>" +
                '<div id="admin-subject-list" class="divide-y divide-neutral-100"></div></div>';
        }
    }
    if (!document.getElementById("admin-period-list")) {
        const panel = document.querySelector('[data-admin-panel="periods"]');
        if (panel) {
            panel.appendChild(adminMockElement("div")).innerHTML =
                '<div class="bg-white rounded-2xl border border-neutral-200 overflow-hidden">' +
                '<div class="px-5 py-4 border-b border-neutral-200 flex items-center justify-between gap-3">' +
                '<div><p class="text-[10px] font-black text-loyola uppercase tracking-widest">Lapsos registrados</p>' +
                '<p class="text-xs text-neutral-500 font-medium mt-1">Configure fechas, estado y cierre de notas.</p></div>' +
                adminActionButton("Nuevo lapso", "period-new", {}, "bg-loyola hover:bg-red-800 text-white text-xs font-bold px-3.5 py-2 rounded-lg transition-colors") +
                "</div>" +
                '<div id="admin-period-list" class="divide-y divide-neutral-100"></div></div>';
        }
    }
    if (!document.getElementById("admin-roster-list")) {
        const panel = document.querySelector('[data-admin-panel="roster"]');
        if (panel) {
            panel.appendChild(adminMockElement("div")).innerHTML =
                '<div class="bg-white rounded-2xl border border-neutral-200 overflow-hidden">' +
                '<div class="px-5 py-4 border-b border-neutral-200 flex items-center justify-between gap-3">' +
                '<div><p class="text-[10px] font-black text-loyola uppercase tracking-widest">Padrón estudiantil unificado</p>' +
                '<p id="admin-roster-filter-summary" class="text-xs text-neutral-500 font-medium mt-1">Cédulas, grados y secciones sincronizados con las vistas docentes.</p></div>' +
                adminActionButton("Nuevo estudiante", "student-new", {}, "bg-loyola hover:bg-red-800 text-white text-xs font-bold px-3.5 py-2 rounded-lg transition-colors") +
                "</div>" +
                '<div class="p-4 grid grid-cols-1 md:grid-cols-5 gap-3 bg-neutral-50/70 border-b border-neutral-200">' +
                '<input id="admin-roster-search" type="text" placeholder="Buscar nombre o cédula..." class="md:col-span-2 text-xs bg-white border border-neutral-300 rounded-lg focus:outline-none focus:border-neutral-900 px-3 py-2 font-medium">' +
                '<select id="admin-roster-grade-filter" class="text-xs bg-white border border-neutral-300 rounded-lg focus:outline-none focus:border-neutral-900 px-3 py-2 font-bold"><option value="">Todos los grados</option></select>' +
                '<select id="admin-roster-section-filter" class="text-xs bg-white border border-neutral-300 rounded-lg focus:outline-none focus:border-neutral-900 px-3 py-2 font-bold"><option value="">Todas las secciones</option></select>' +
                '<div class="flex gap-2">' +
                adminActionButton("Filtrar", "roster-filter", {}, "flex-1 bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-3 py-2 rounded-lg transition-colors") +
                adminActionButton("Limpiar", "roster-filter-clear", {}, "flex-1 bg-white border border-neutral-300 hover:bg-neutral-100 text-neutral-800 text-xs font-bold px-3 py-2 rounded-lg transition-colors") +
                "</div></div>" +
                '<div id="admin-roster-list" class="loyola-roster-scroll divide-y divide-neutral-100"></div></div>';
        }
    }
    if (!document.getElementById("admin-evaluation-list")) {
        const panel = document.querySelector('[data-admin-panel="evaluations"]');
        if (panel) {
            panel.appendChild(adminMockElement("div")).innerHTML =
                '<div class="bg-white rounded-2xl border border-neutral-200 overflow-hidden">' +
                '<div class="px-5 py-4 border-b border-neutral-200 flex items-center justify-between gap-3">' +
                '<div><p class="text-[10px] font-black text-loyola uppercase tracking-widest">Programación local</p>' +
                '<p class="text-xs text-neutral-500 font-medium mt-1">Seguimiento de evaluaciones creadas por docentes.</p></div>' +
                "</div>" +
                '<div class="p-4 grid grid-cols-1 md:grid-cols-4 gap-3 bg-neutral-50/70 border-b border-neutral-200">' +
                '<input id="admin-evaluation-search" type="text" placeholder="Buscar evaluación..." class="md:col-span-2 text-xs bg-white border border-neutral-300 rounded-lg focus:outline-none focus:border-neutral-900 px-3 py-2 font-medium">' +
                '<select id="admin-evaluation-grade-filter" class="text-xs bg-white border border-neutral-300 rounded-lg focus:outline-none focus:border-neutral-900 px-3 py-2 font-bold"><option value="">Todos los grados</option></select>' +
                '<div class="flex gap-2">' +
                adminActionButton("Todas", "evaluation-filter-all", {}, "flex-1 bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-3 py-2 rounded-lg transition-colors") +
                adminActionButton("Vigentes", "evaluation-filter-active", {}, "flex-1 bg-white border border-neutral-300 hover:bg-neutral-100 text-neutral-800 text-xs font-bold px-3 py-2 rounded-lg transition-colors") +
                "</div></div>" +
                '<div id="admin-evaluation-list" class="divide-y divide-neutral-100"></div></div>';
        }
    }
}

function adminAcademicLevelCatalog() {
    const node = document.getElementById("admin-academic-levels");
    if (!node) {
        return [];
    }
    try {
        return JSON.parse(node.textContent || "[]") || [];
    } catch (error) {
        return [];
    }
}

function adminCatalogGrades() {
    const levels = adminAcademicLevelCatalog();
    const grades = [];
    levels.forEach(function (level) {
        (level.grades || []).forEach(function (entry) {
            const grade = typeof entry === "string" ? entry : entry.grade;
            if (grade && grades.indexOf(grade) < 0) {
                grades.push(grade);
            }
        });
    });
    return grades;
}

function adminCatalogSections() {
    const levels = adminAcademicLevelCatalog();
    const sections = [];
    levels.forEach(function (level) {
        (level.grades || []).forEach(function (entry) {
            const details = typeof entry === "string" ? null : entry;
            (details && details.sections ? details.sections : []).forEach(function (sectionEntry) {
                const section = typeof sectionEntry === "string" ? sectionEntry : sectionEntry.section;
                if (section && sections.indexOf(section) < 0) {
                    sections.push(section);
                }
            });
        });
    });
    return sections;
}

function adminCatalogGroups() {
    const levels = adminAcademicLevelCatalog();
    const groups = [];
    levels.forEach(function (level) {
        (level.grades || []).forEach(function (entry) {
            const details = typeof entry === "string" ? null : entry;
            (details && details.sections ? details.sections : []).forEach(function (sectionEntry) {
                const section = typeof sectionEntry === "string" ? sectionEntry : sectionEntry.section;
                const db_id = typeof sectionEntry === "string" ? null : sectionEntry.db_id;
                const grade = typeof entry === "string" ? entry : entry.grade;
                const exists = groups.findIndex(function (g) { return g.grade === grade && g.section === section; }) >= 0;
                if (section && !exists) {
                    groups.push({ grade: grade, section: section, db_id: db_id });
                }
            });
        });
    });
    return groups;
}

function adminGradeOptionsHtml(grades) {
    const levels = adminAcademicLevelCatalog();
    const available = new Set(grades);
    const used = new Set();
    const gradeOption = function (grade) {
        used.add(grade);
        return '<option value="' + escapeAdminHtml(grade) + '">' + escapeAdminHtml(grade) + "</option>";
    };
    let html = "";
    levels.forEach(function (level) {
        const options = (level.grades || []).map(function (entry) {
            return typeof entry === "string" ? entry : entry.grade;
        }).filter(function (grade) {
            return grade && available.has(grade);
        }).map(gradeOption);
        if (options.length) {
            html += '<optgroup label="' + escapeAdminHtml(level.level || "Otros años") + '">' + options.join("") + "</optgroup>";
        }
    });
    const leftovers = grades.filter(function (grade) { return !used.has(grade); });
    if (leftovers.length) {
        html += '<optgroup label="Otros años">' + leftovers.map(gradeOption).join("") + "</optgroup>";
    }
    return html;
}

function populateAdminMockFilters() {
    const grades = Array.from(new Set(adminCatalogGrades().concat(adminMockData.students.map(function (student) { return student.grade; })))).sort();
    const sections = Array.from(new Set(adminCatalogSections().concat(adminMockData.students.map(function (student) { return student.section; })))).sort();
    const rosterGrade = document.getElementById("admin-roster-grade-filter");
    const evaluationGrade = document.getElementById("admin-evaluation-grade-filter");
    [rosterGrade, evaluationGrade].forEach(function (select) {
        if (!select) {
            return;
        }
        const current = select.value;
        select.innerHTML = '<option value="">Todos los grados</option>' + adminGradeOptionsHtml(grades);
        select.value = current;
    });
    const rosterSection = document.getElementById("admin-roster-section-filter");
    if (rosterSection) {
        const currentSection = rosterSection.value;
        rosterSection.innerHTML = '<option value="">Todas las secciones</option>' + sections.map(function (section) {
            return '<option value="' + escapeAdminHtml(section) + '">' + escapeAdminHtml(section) + "</option>";
        }).join("");
        rosterSection.value = currentSection;
    }
}

function renderAdminUsers() {
    const list = document.getElementById("admin-user-list");
    if (!list) {
        return;
    }
    list.innerHTML = visibleAdminItems("users").map(function (user) {
        const tone = user.status === "Activo" ? "green" : "neutral";
        const actions =
            adminActionButton("Ver", "user-view", { id: user.id }, "bg-white border border-neutral-300 hover:bg-neutral-50 text-neutral-800 text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Editar", "user-edit", { id: user.id }, "bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Eliminar", "user-delete", { id: user.id }, "text-loyola text-xs font-bold hover:underline px-1");
        const subjectBadge = adminBadge(
            user.subjects || "Sin materia",
            "neutral",
            "Materias asignadas: " + (user.subjects || "Ninguna")
        );
        const groupsBadge = adminBadge(
            user.grades_sections_label || "Sin años/secciones",
            "neutral",
            "Años y secciones asignados: " + (user.grades_sections_label || "Ninguno")
        );
        return adminRowHtml(user.name, user.email + " · " + user.role, adminBadge(user.status, tone) + subjectBadge + groupsBadge, actions);
    }).join("") || '<div class="px-5 py-8 text-center text-xs text-neutral-500">No hay usuarios registrados.</div>';
}

function renderAdminSubjects() {
    const list = document.getElementById("admin-subject-list");
    if (!list) {
        return;
    }
    list.innerHTML = visibleAdminItems("subjects").map(function (subject) {
        const tone = subject.status === "Activa" ? "green" : "amber";
        const actions =
            adminActionButton("Ver", "subject-view", { id: subject.id }, "bg-white border border-neutral-300 hover:bg-neutral-50 text-neutral-800 text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Editar", "subject-edit", { id: subject.id }, "bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Eliminar", "subject-delete", { id: subject.id }, "text-loyola text-xs font-bold hover:underline px-1");
        return adminRowHtml(subject.name, subject.level + " · " + subject.grade + " · Secciones " + subject.sections, adminBadge(subject.status, tone) + adminBadge(subject.teacher, "neutral"), actions);
    }).join("") || '<div class="px-5 py-8 text-center text-xs text-neutral-500">No hay materias registradas.</div>';
}

function renderAdminPeriods() {
    const list = document.getElementById("admin-period-list");
    if (!list) {
        return;
    }
    list.innerHTML = visibleAdminItems("periods").map(function (period) {
        const tone = period.status === "Activo" ? "green" : period.status === "Programado" ? "amber" : "neutral";
        const actions =
            adminActionButton("Ver", "period-view", { id: period.id }, "bg-white border border-neutral-300 hover:bg-neutral-50 text-neutral-800 text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Editar", "period-edit", { id: period.id }, "bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Eliminar", "period-delete", { id: period.id }, "text-loyola text-xs font-bold hover:underline px-1");
        return adminRowHtml(period.name, period.code + " · " + period.start + " al " + period.end, adminBadge(period.status, tone) + adminBadge("Cierre: " + period.closedGrades, "neutral"), actions);
    }).join("") || '<div class="px-5 py-8 text-center text-xs text-neutral-500">No hay lapsos registrados.</div>';
}

function filteredAdminStudents() {
    const query = rosterFilter.query.toLowerCase();
    return visibleAdminItems("students").filter(function (student) {
        const matchesQuery = !query || student.name.toLowerCase().indexOf(query) >= 0 || student.cedula.toLowerCase().indexOf(query) >= 0;
        const matchesGrade = !rosterFilter.grade || student.grade === rosterFilter.grade;
        const matchesSection = !rosterFilter.section || student.section === rosterFilter.section;
        return matchesQuery && matchesGrade && matchesSection;
    });
}

function syncAdminRosterFilterFromInputs() {
    const search = document.getElementById("admin-roster-search");
    const grade = document.getElementById("admin-roster-grade-filter");
    const section = document.getElementById("admin-roster-section-filter");
    rosterFilter = {
        query: search ? search.value : "",
        grade: grade ? grade.value : "",
        section: section ? section.value : ""
    };
}

function renderAdminRoster() {
    const list = document.getElementById("admin-roster-list");
    if (!list) {
        return;
    }
    const allVisible = visibleAdminItems("students");
    const students = filteredAdminStudents();
    const summaryEl = document.getElementById("admin-roster-filter-summary");
    if (summaryEl) {
        const scopeParts = [];
        if (rosterFilter.grade) scopeParts.push(rosterFilter.grade);
        if (rosterFilter.section) scopeParts.push("Sección " + rosterFilter.section);
        if (scopeParts.length || rosterFilter.query) {
            summaryEl.textContent = "Mostrando " + students.length + " de " + allVisible.length + " estudiantes" + (scopeParts.length ? " · " + scopeParts.join(" · ") : "");
        } else {
            summaryEl.textContent = allVisible.length + " estudiantes registrados en nómina unificada · Desplázate o filtra por año y sección.";
        }
    }
    list.innerHTML = students.map(function (student, index) {
        const tone = student.access === "Autorizado" ? "green" : "red";
        const actions =
            adminActionButton("Ver", "student-view", { id: student.id }, "bg-white border border-neutral-300 hover:bg-neutral-50 text-neutral-800 text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Editar", "student-edit", { id: student.id }, "bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-2.5 py-1.5 rounded-lg transition-colors") +
            adminActionButton("Eliminar", "student-delete", { id: student.id }, "text-loyola text-xs font-bold hover:underline px-1");
        const numPrefix = rosterFilter.grade && rosterFilter.section ? ("#" + String(index + 1).padStart(2, "0") + " · ") : "";
        return adminRowHtml(numPrefix + student.name, student.cedula + " · " + student.grade + " · Sección " + student.section, adminBadge(student.status, student.status === "Activo" ? "neutral" : "amber") + adminBadge(student.access, tone), actions);
    }).join("") || '<div class="px-5 py-8 text-center text-xs text-neutral-500">No hay estudiantes para los filtros actuales.</div>';
}

function filteredAdminEvaluations() {
    const searchNode = document.getElementById("admin-evaluation-search");
    const gradeNode = document.getElementById("admin-evaluation-grade-filter");
    const query = searchNode ? searchNode.value.trim().toLowerCase() : "";
    const grade = gradeNode ? gradeNode.value : "";
    return adminMockData.evaluations.filter(function (evaluation) {
        const active = evaluationFilter !== "active" || ["Programada", "Activa", "En curso"].indexOf(evaluation.status) >= 0;
        const matchesQuery = !query || evaluation.title.toLowerCase().indexOf(query) >= 0 || evaluation.subject.toLowerCase().indexOf(query) >= 0;
        const matchesGrade = !grade || evaluation.grade === grade;
        const matchesScope = (!evaluationScope.grade || evaluation.grade === evaluationScope.grade) && (!evaluationScope.section || evaluation.sections.indexOf(evaluationScope.section) >= 0);
        return active && matchesQuery && matchesGrade && matchesScope;
    }).sort(function (a, b) {
        return a.date.localeCompare(b.date);
    });
}

function renderAdminEvaluations() {
    const list = document.getElementById("admin-evaluation-list");
    if (!list) {
        return;
    }
    const evaluations = filteredAdminEvaluations();
    list.innerHTML = evaluations.map(function (evaluation) {
        const tone = evaluation.status === "Activa" ? "green" : evaluation.status === "Borrador" || evaluation.status === "Finalizada" ? "neutral" : "amber";
        const actions =
            adminActionButton("Ver detalle", "evaluation-view", { id: evaluation.id }, "bg-charcoal hover:bg-neutral-800 text-white text-xs font-bold px-3 py-1.5 rounded-lg transition-colors");
        return adminRowHtml(evaluation.title, evaluation.date + " · " + evaluation.grade + " · " + (evaluation.teacher || "Equipo docente") + " · Secciones " + evaluation.sections + " · Calificadas " + (evaluation.graded_count || 0) + "/" + (evaluation.submission_count || 0),
           adminBadge(evaluation.status, tone) + adminBadge("Token " + evaluation.token, "neutral"), actions);
    }).join("") || '<div class="px-5 py-8 text-center text-xs text-neutral-500">No hay evaluaciones para los filtros actuales.</div>';
}

function renderAdminUpcoming() {
    const upcoming = adminMockData.evaluations.slice().sort(function (a, b) { return a.date.localeCompare(b.date); }).slice(0, 3);
    const html = upcoming.map(function (evaluation) {
        const dateParts = evaluation.date.split("-");
        const shortDate = dateParts[2] + " " + ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"][Number(dateParts[1]) - 1];
        return '<div class="flex items-start justify-between gap-2.5 bg-neutral-50 p-2.5 rounded-xl border border-neutral-200">' +
            '<div class="flex items-start gap-2.5 min-w-0">' +
            '<div class="bg-neutral-200/80 text-neutral-800 text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0">' + escapeAdminHtml(shortDate) + "</div>" +
            '<div class="min-w-0"><p class="text-xs font-bold text-neutral-900 leading-tight truncate">' + escapeAdminHtml(evaluation.title) + "</p>" +
            '<p class="text-[10px] text-neutral-500 font-medium mt-0.5">' + escapeAdminHtml(evaluation.grade) + " · " + escapeAdminHtml(evaluation.teacher || "Equipo docente") + " · Secciones " + escapeAdminHtml(evaluation.sections) + "</p></div></div>" +
            adminActionButton("Abrir", "evaluation-view", { id: evaluation.id }, "text-loyola text-xs font-bold hover:underline shrink-0") +
            "</div>";
    }).join("") || '<div class="text-xs text-neutral-500">No hay exámenes programados.</div>';
    const targets = ["admin-upcoming-list", "admin-evaluation-upcoming-list"];
    targets.forEach(function (id) {
        const node = document.getElementById(id);
        if (node) {
            node.innerHTML = html;
        }
    });
}

function renderAdminCounts() {
    const visiblePeriods = visibleAdminItems("periods");
    const visibleStudents = visibleAdminItems("students");
    const activePeriod = visiblePeriods.find(function (period) { return period.status === "Activo"; });
    setAdminText("admin-roster-students-count", visibleStudents.length);
    setAdminText("admin-roster-groups-count", new Set(visibleStudents.map(function (student) { return student.grade + "-" + student.section; })).size);
    setAdminText("admin-roster-exams-count", adminMockData.evaluations.length);
    setAdminText("admin-period-label", activePeriod ? "2026-2027 · " + activePeriod.name : "2026-2027 · Sin lapso activo");
}

function renderAllAdminMockData() {
    populateAdminMockFilters();
    renderAdminUsers();
    renderAdminSubjects();
    renderAdminPeriods();
    renderAdminRoster();
    renderAdminEvaluations();
    renderAdminUpcoming();
    renderAdminCounts();
}

function findAdminMockItem(collection, id) {
    return adminMockData[collection].find(function (item) { return item.id === id; });
}

const MIN_ADMIN_PASSWORD_LENGTH = 8;

function setAdminPasswordFieldFeedback(message) {
    const input = document.querySelector('#admin-mock-form [data-field="password"]');
    const feedback = document.querySelector('#admin-mock-form [data-field-feedback="password"]');
    if (input) {
        input.classList.toggle("border-red-500", Boolean(message));
    }
    if (feedback) {
        feedback.textContent = message || "";
        feedback.classList.toggle("hidden", !message);
    }
}

function validateAdminPasswordValue(rawPassword, isNewUser) {
    const value = String(rawPassword === undefined || rawPassword === null ? "" : rawPassword);
    if (isNewUser && (!value || !value.trim())) {
        return "La contraseña es obligatoria y debe tener al menos " + MIN_ADMIN_PASSWORD_LENGTH + " caracteres.";
    }
    if (value && (value.length < MIN_ADMIN_PASSWORD_LENGTH || !value.trim())) {
        return "La contraseña debe tener al menos " + MIN_ADMIN_PASSWORD_LENGTH + " caracteres.";
    }
    return "";
}

function openUserModal(id) {
    const user = id ? findAdminMockItem("users", id) : null;
    const isNewUser = !user;
    openAdminMockModal({
        title: user ? "Editar usuario" : "Nuevo usuario",
        subtitle: "Alta de docentes y asignación de materias, años y secciones.",
        submitLabel: user ? "Guardar cambios" : "Crear usuario",
        values: user || {},
        asyncSubmit: true,
        fields: [
            { name: "name", label: "Nombre completo", required: true, placeholder: "Nombre y apellido" },
            { name: "email", label: "Correo institucional", type: "email", required: true, placeholder: "nombre@loyolagumilla.edu" },
            {
                name: "password",
                label: user ? "Nueva contraseña (opcional)" : "Contraseña",
                type: "password",
                required: isNewUser,
                minLength: MIN_ADMIN_PASSWORD_LENGTH,
                placeholder: user ? "Dejar en blanco para mantener actual" : "Mínimo 8 caracteres",
                helpText: user ? "Mínimo 8 caracteres si desea actualizarla." : "Mínimo 8 caracteres."
            },
            { name: "role", label: "Rol", type: "select", options: ["Docente", "Administrador"] },
            { name: "status", label: "Estado", type: "select", options: ["Activo", "Inactivo"] },
            {
                name: "subject_ids",
                type: "subject_accordion",
                label: "Materias asignadas",
                wide: true
            },
            {
                name: "academic_group_ids",
                type: "group_accordion",
                label: "Años y secciones asignados",
                wide: true
            }
        ],
        onOpen: function () {
            const pwInput = document.querySelector('#admin-mock-form [data-field="password"]');
            if (!pwInput) return;
            pwInput.addEventListener("input", function () {
                const val = pwInput.value;
                if (!val) {
                    setAdminPasswordFieldFeedback("");
                    return;
                }
                if (val.length < MIN_ADMIN_PASSWORD_LENGTH || !val.trim()) {
                    setAdminPasswordFieldFeedback("Ingresa al menos " + MIN_ADMIN_PASSWORD_LENGTH + " caracteres (" + val.length + "/" + MIN_ADMIN_PASSWORD_LENGTH + ").");
                } else {
                    setAdminPasswordFieldFeedback("");
                }
            });
        },
        onSubmit: function (values, formApi) {
            const passwordError = validateAdminPasswordValue(values.password, isNewUser);
            if (passwordError) {
                setAdminPasswordFieldFeedback(passwordError);
                formApi.showError(passwordError);
                const pwInput = document.querySelector('#admin-mock-form [data-field="password"]');
                if (pwInput) pwInput.focus();
                return;
            }
            setAdminPasswordFieldFeedback("");
            const selectedSubjectIds = Array.isArray(values.subject_ids) ? values.subject_ids : [];
            const selectedGroupIds = Array.isArray(values.academic_group_ids) ? values.academic_group_ids : [];
            if (adminApiConfig.userSaveUrl) {
                formApi.setBusy(true, "Guardando...");
                postAdminApi(adminApiConfig.userSaveUrl, {
                    user_id: user ? user.db_id : null,
                    name: normalizeSubjectInputText(values.name),
                    email: values.email,
                    password: values.password || "",
                    role: values.role,
                    status: values.status,
                    subject_ids: selectedSubjectIds,
                    academic_group_ids: selectedGroupIds
                }).then(function () {
                    formApi.setBusy(false);
                    reloadAfterAdminSave(user ? "Usuario actualizado." : "Usuario creado.");
                }).catch(function (error) {
                    formApi.setBusy(false);
                    formApi.showError(error.message);
                });
                return;
            }
            var subjectLabels = visibleAdminItems("subjects")
                .filter(function (subject) {
                    return selectedSubjectIds.indexOf(String(subject.db_id != null ? subject.db_id : subject.id)) >= 0;
                })
                .map(function (subject) { return subject.name; })
                .join(", ");
            var groupLabels = adminCatalogGroups()
                .filter(function (group) {
                    return selectedGroupIds.indexOf(String(group.db_id)) >= 0;
                })
                .map(function (group) { return group.grade + " " + group.section; })
                .join(", ");
            if (user) {
                Object.assign(user, values);
                user.hidden_from_view = false;
                user.subjects = subjectLabels;
                user.grades_sections_label = groupLabels;
            } else {
                adminMockData.users.push(Object.assign({ id: adminMockUid("u"), hidden_from_view: false }, values, {
                    subjects: subjectLabels,
                    grades_sections_label: groupLabels
                }));
            }
            persistAdminMockData();
            renderAllAdminMockData();
            formApi.close();
            showAdminToast(user ? "Usuario actualizado." : "Usuario creado.");
        }
    });
}

function showUserDetails(id) {
    const user = findAdminMockItem("users", id);
    if (!user) {
        return;
    }
    openAdminMockDetails(user.name, user.email, [["Correo", user.email], ["Rol", user.role], ["Estado", user.status], ["Materias", user.subjects || "Sin asignar"], ["Años y secciones", user.grades_sections_label || "Sin asignar"]]);
}

function deleteAdminMockItem(collection, id, label) {
    const item = findAdminMockItem(collection, id);
    if (!item) {
        return;
    }
    const apiUrl = item.db_id
        ? (collection === "users"
            ? adminApiDeleteUrl(adminApiConfig.userDeleteUrl, item.db_id)
            : collection === "subjects"
                ? adminApiDeleteUrl(adminApiConfig.subjectDeleteUrl, item.db_id)
                : collection === "students" && adminApiConfig.studentDeleteUrl
                    ? adminApiDeleteUrl(adminApiConfig.studentDeleteUrl, item.db_id)
                    : "")
        : "";
    if (apiUrl) {
        openAdminMockConfirm(
            "Quitar " + label + " de la vista",
            "El registro se ocultará de esta vista sin eliminarse permanentemente de la base de datos.",
            "Quitar de la vista",
            function () {
                postAdminApi(apiUrl, {}).then(function () {
                    reloadAfterAdminSave(label.charAt(0).toUpperCase() + label.slice(1) + " retirado de la vista.");
                }).catch(function (error) {
                    showAdminToast(error.message, "error");
                });
            }
        );
        return;
    }
    openAdminMockConfirm(
        "Quitar " + label + " de la vista",
        "El registro se ocultará de esta vista conservando sus datos.",
        "Quitar de la vista",
        function () {
            item.hidden_from_view = true;
            persistAdminMockData();
            renderAllAdminMockData();
            showAdminToast(label.charAt(0).toUpperCase() + label.slice(1) + " retirado de la vista.");
        }
    );
}

function openSubjectModal(id) {
    const subject = id ? findAdminMockItem("subjects", id) : null;
    openAdminMockModal({
        title: subject ? "Editar materia" : "Nueva materia",
        subtitle: "Catálogo de materias de la base de datos. Los docentes solo podrán asignar materias registradas aquí.",
        submitLabel: subject ? "Guardar cambios" : "Crear materia",
        values: subject || {},
        asyncSubmit: true,
        fields: [
            { name: "name", label: "Materia", required: true, placeholder: "Ej. ITP" },
            { name: "english_name", label: "Nombre en inglés", placeholder: "Opcional" },
            { name: "level", label: "Nivel", type: "select", options: ["Educación Inicial", "Educación Primaria", "Educación Secundaria"] }
        ],
        onSubmit: function (values, formApi) {
            const name = normalizeSubjectInputText(values.name);
            if (!name) {
                formApi.showError("Ingresa el nombre o código de la materia.");
                return;
            }
            if (!isValidSubjectNameClient(name)) {
                formApi.showError("Ingresa un nombre o código de materia válido.");
                return;
            }
            const payload = {
                subject_id: subject ? subject.db_id : null,
                name: name,
                english_name: normalizeSubjectInputText(values.english_name),
                level: normalizeSubjectInputText(values.level)
            };
            if (adminApiConfig.subjectSaveUrl) {
                formApi.setBusy(true, "Guardando...");
                postAdminApi(adminApiConfig.subjectSaveUrl, payload).then(function () {
                    formApi.setBusy(false);
                    reloadAfterAdminSave(subject ? "Materia actualizada." : "Materia creada.");
                }).catch(function (error) {
                    formApi.setBusy(false);
                    formApi.showError(error.message);
                });
                return;
            }
            if (subject) {
                Object.assign(subject, payload);
            } else {
                adminMockData.subjects.push(Object.assign({ id: adminMockUid("s") }, payload));
            }
            persistAdminMockData();
            renderAllAdminMockData();
            formApi.close();
            showAdminToast(subject ? "Materia actualizada." : "Materia creada.");
        }
    });
}

function showSubjectDetails(id) {
    const subject = findAdminMockItem("subjects", id);
    if (!subject) {
        return;
    }
    openAdminMockDetails(subject.name, subject.level + " · " + subject.grade, [["Nivel", subject.level], ["Grado", subject.grade], ["Secciones", subject.sections], ["Docente", subject.teacher], ["Estado", subject.status]]);
}

function openPeriodModal(id) {
    const period = id ? findAdminMockItem("periods", id) : null;
    openAdminMockModal({
        title: period ? "Configurar " + period.name : "Nuevo lapso",
        subtitle: "Fechas, seguimiento y estado del lapso.",
        submitLabel: period ? "Guardar lapso" : "Crear lapso",
        values: period || { status: "Programado" },
        fields: [
            { name: "name", label: "Nombre del lapso", required: true },
            { name: "code", label: "Código", required: true },
            { name: "start", label: "Inicio", type: "date", required: true },
            { name: "end", label: "Fin", type: "date", required: true },
            { name: "status", label: "Estado", type: "select", options: ["Activo", "Programado", "Cerrado"] },
            { name: "closedGrades", label: "Grados con notas cerradas" }
        ],
        onSubmit: function (values) {
            if (period) {
                Object.assign(period, values);
            } else {
                adminMockData.periods.push(Object.assign({ id: adminMockUid("p") }, values));
            }
            if (values.status === "Activo") {
                adminMockData.periods.forEach(function (item) {
                    if (item !== period && item.status === "Activo") {
                        item.status = "Programado";
                    }
                });
            }
            persistAdminMockData();
            renderAllAdminMockData();
            showAdminToast(period ? "Lapso actualizado." : "Lapso creado.");
        }
    });
}

function showPeriodDetails(id) {
    const period = findAdminMockItem("periods", id);
    if (!period) {
        return;
    }
    openAdminMockDetails(period.name, period.code, [["Inicio", period.start], ["Fin", period.end], ["Estado", period.status], ["Cierre de notas", period.closedGrades]]);
}

function openClosureModal() {
    const options = visibleAdminItems("periods").map(function (period) { return { value: period.id, label: period.name }; });
    openAdminMockModal({
        title: "Administrar cierre de notas",
        subtitle: "Bloquee la edición por grado sin modificar la base de datos.",
        submitLabel: "Guardar cierre",
        values: { period: options[0] ? options[0].value : "" },
        fields: [
            { name: "period", label: "Lapso", type: "select", options: options },
            { name: "closedGrades", label: "Grados cerrados", placeholder: "Ej. 4to Año, 5to Año" },
            { name: "status", label: "Estado del lapso", type: "select", options: ["Activo", "Programado", "Cerrado"] }
        ],
        onSubmit: function (values) {
            const period = findAdminMockItem("periods", values.period);
            if (period) {
                period.closedGrades = values.closedGrades || "Ninguno";
                period.status = values.status;
                persistAdminMockData();
                renderAllAdminMockData();
                showAdminToast("Cierre de notas actualizado.");
            }
        }
    });
}

function openWorkloadModal() {
    const visibleUsers = visibleAdminItems("users");
    const options = visibleUsers.map(function (user) { return { value: user.id, label: user.name + " · " + user.role }; });
    openAdminMockModal({
        title: "Cargas académicas",
        subtitle: "Seleccione un docente para asignar materias, años y secciones.",
        submitLabel: "Editar asignación",
        values: { user: visibleUsers[0] ? visibleUsers[0].id : "" },
        fields: [
            { name: "user", label: "Docente", type: "select", options: options, wide: true }
        ],
        onSubmit: function (values) {
            const user = findAdminMockItem("users", values.user);
            if (user) {
                openUserModal(user.id);
            }
        }
    });
}

function openStudentModal(id) {
    const student = id ? findAdminMockItem("students", id) : null;
    openAdminMockModal({
        title: student ? "Editar estudiante" : "Nuevo estudiante",
        subtitle: "Padrón estudiantil sincronizado con las nóminas por sección.",
        submitLabel: student ? "Guardar cambios" : "Crear estudiante",
        values: student || { status: "Activo", access: "Pendiente", section: "A" },
        asyncSubmit: Boolean(adminApiConfig.studentSaveUrl),
        fields: [
            { name: "name", label: "Nombre completo", required: true, placeholder: "Nombre y apellido" },
            { name: "cedula", label: "Cédula", placeholder: "Ej. 30.184.232 o Sin asignar" },
            { name: "grade", label: "Grado", type: "select", options: adminCatalogGrades(), required: true },
            { name: "section", label: "Sección", type: "select", options: adminCatalogSections() },
            { name: "status", label: "Estado", type: "select", options: ["Activo", "Inactivo"] },
            { name: "access", label: "Acceso", type: "select", options: ["Autorizado", "Pendiente", "Suspendido"] }
        ],
        onSubmit: function (values, formApi) {
            if (adminApiConfig.studentSaveUrl && formApi) {
                formApi.setBusy(true, "Guardando...");
                postAdminApi(adminApiConfig.studentSaveUrl, {
                    student_id: student ? student.db_id : null,
                    name: normalizeSubjectInputText(values.name),
                    cedula: values.cedula,
                    grade: values.grade,
                    section: values.section
                }).then(function () {
                    formApi.setBusy(false);
                    reloadAfterAdminSave(student ? "Estudiante actualizado." : "Estudiante registrado.");
                }).catch(function (error) {
                    formApi.setBusy(false);
                    formApi.showError(error.message);
                });
                return;
            }
            if (student) {
                Object.assign(student, values);
            } else {
                adminMockData.students.push(Object.assign({ id: adminMockUid("st") }, values));
            }
            persistAdminMockData();
            renderAllAdminMockData();
            showAdminToast(student ? "Estudiante actualizado." : "Estudiante creado.");
        }
    });
}

function showStudentDetails(id) {
    const student = findAdminMockItem("students", id);
    if (!student) {
        return;
    }
    openAdminMockDetails(student.name, student.grade + " · Sección " + student.section, [["Cédula", student.cedula], ["Grado", student.grade], ["Sección", student.section], ["Estado", student.status], ["Acceso", student.access]]);
}

function showEvaluationDetails(id) {
    const evaluation = findAdminMockItem("evaluations", id);
    if (!evaluation) {
        return;
    }
    openAdminMockDetails(evaluation.title, evaluation.subject + " · " + evaluation.date, [["Título", evaluation.title], ["Materia", evaluation.subject], ["Fecha", evaluation.date], ["Grado", evaluation.grade], ["Secciones", evaluation.sections], ["Estado", evaluation.status], ["Token", evaluation.token], ["Docente", evaluation.teacher || "Equipo docente"], ["Entregas", String(evaluation.submission_count || 0)], ["Calificadas", String(evaluation.graded_count || 0)]]);
}

function openCalendarModal() {
    const items = adminMockData.evaluations.slice().sort(function (a, b) { return a.date.localeCompare(b.date); });
    const bodyHtml = items.map(function (evaluation) {
        return '<div class="flex items-center justify-between gap-3 bg-neutral-50 border border-neutral-200 rounded px-3 py-2">' +
            '<div><p class="text-xs font-bold text-neutral-900">' + escapeAdminHtml(evaluation.title) + "</p>" +
            '<p class="text-[10px] text-neutral-500 font-medium">' + escapeAdminHtml(evaluation.date) + " · " + escapeAdminHtml(evaluation.grade) + "</p></div>" +
            adminBadge(evaluation.status, evaluation.status === "Activa" ? "green" : "amber") +
            "</div>";
    }).join("");
    openAdminMockModal({ eyebrow: "Calendario de ensayo", title: "Calendario general", subtitle: "Todas las evaluaciones programadas en la Fase 1.", bodyHtml: bodyHtml || '<p class="text-xs text-neutral-500">No hay evaluaciones.</p>' });
}

function renderAdminSearch(query) {
    const host = document.getElementById("admin-search-results");
    if (!host) {
        return;
    }
    const term = query.trim().toLowerCase();
    if (!term) {
        host.classList.add("hidden");
        host.innerHTML = "";
        return;
    }
    const results = [];
    visibleAdminItems("users").forEach(function (user) {
        if ((user.name + " " + user.email + " " + user.role).toLowerCase().indexOf(term) >= 0) {
            results.push({ kind: "user", id: user.id, title: user.name, subtitle: "Usuario · " + user.role });
        }
    });
    visibleAdminItems("subjects").forEach(function (subject) {
        if ((subject.name + " " + subject.teacher + " " + subject.grade).toLowerCase().indexOf(term) >= 0) {
            results.push({ kind: "subject", id: subject.id, title: subject.name, subtitle: "Materia · " + subject.grade });
        }
    });
    visibleAdminItems("students").forEach(function (student) {
        if ((student.name + " " + student.cedula + " " + student.grade).toLowerCase().indexOf(term) >= 0) {
            results.push({ kind: "student", id: student.id, title: student.name, subtitle: "Estudiante · " + student.cedula });
        }
    });
    adminMockData.evaluations.forEach(function (evaluation) {
        if ((evaluation.title + " " + evaluation.subject + " " + evaluation.token).toLowerCase().indexOf(term) >= 0) {
            results.push({ kind: "evaluation", id: evaluation.id, title: evaluation.title, subtitle: "Evaluación · " + evaluation.date });
        }
    });
    host.innerHTML = results.slice(0, 8).map(function (result) {
        return adminActionButton('<span class="block text-xs font-bold text-neutral-900">' + escapeAdminHtml(result.title) + '</span><span class="block text-[10px] text-neutral-500 font-medium">' + escapeAdminHtml(result.subtitle) + "</span>", "search-open", { kind: result.kind, id: result.id }, "w-full text-left px-3 py-2 border-b border-neutral-200 last:border-b-0 hover:bg-neutral-50 transition");
    }).join("") || '<div class="px-3 py-2 text-xs text-neutral-500">Sin coincidencias.</div>';
    host.classList.remove("hidden");
}

function handleAdminMockAction(action, attributes) {
    const id = attributes.id;
    if (action === "mock-modal-close") {
        closeAdminMockModal();
        return;
    }
    if (action === "mock-reset") {
        openAdminMockConfirm("Reiniciar datos de ensayo", "Se restaurarán usuarios, materias, lapsos, estudiantes y evaluaciones a su estado inicial de la Fase 1.", "Reiniciar", function () {
            adminMockData = cloneAdminMockDefaults();
            applyAdminPortalData(readAdminPortalData());
            persistAdminMockData();
            evaluationFilter = "all";
            evaluationScope = { grade: "", section: "" };
            rosterFilter = { query: "", grade: "", section: "" };
            renderAllAdminMockData();
            showAdminToast("Datos de ensayo reiniciados.");
        });
        return;
    }
    if (action === "user-new") { openUserModal(); return; }
    if (action === "user-edit") { openUserModal(id); return; }
    if (action === "user-view") { showUserDetails(id); return; }
    if (action === "user-delete") { deleteAdminMockItem("users", id, "usuario"); return; }
    if (action === "user-list") { showAdminView("users", true); window.setTimeout(function () { focusAdminElement("admin-user-list"); }, 120); return; }
    if (action === "workload-open") { openWorkloadModal(); return; }
    if (action === "subject-new") { openSubjectModal(); return; }
    if (action === "subject-edit") { openSubjectModal(id); return; }
    if (action === "subject-view") { showSubjectDetails(id); return; }
    if (action === "subject-delete") { deleteAdminMockItem("subjects", id, "materia"); return; }
    if (action === "subject-list") { showAdminView("subjects", true); window.setTimeout(function () { focusAdminElement("admin-subject-list"); }, 120); return; }
    if (action === "period-new") { openPeriodModal(); return; }
    if (action === "period-edit") { openPeriodModal(id); return; }
    if (action === "period-view") { showPeriodDetails(id); return; }
    if (action === "period-delete") { deleteAdminMockItem("periods", id, "lapso"); return; }
    if (action === "period-close") { openClosureModal(); return; }
    if (action === "student-new") { openStudentModal(); return; }
    if (action === "student-edit") { openStudentModal(id); return; }
    if (action === "student-view") { showStudentDetails(id); return; }
    if (action === "student-delete") { deleteAdminMockItem("students", id, "estudiante"); return; }
    if (action === "roster-open") { showAdminView("roster", true); window.setTimeout(function () { focusAdminElement("admin-roster-list"); }, 120); return; }
    if (action === "roster-filter") {
        syncAdminRosterFilterFromInputs();
        renderAdminRoster();
        return;
    }
    if (action === "roster-filter-clear") {
        const search = document.getElementById("admin-roster-search");
        const grade = document.getElementById("admin-roster-grade-filter");
        const section = document.getElementById("admin-roster-section-filter");
        if (search) { search.value = ""; }
        if (grade) { grade.value = ""; }
        if (section) { section.value = ""; }
        rosterFilter = { query: "", grade: "", section: "" };
        renderAdminRoster();
        return;
    }
    if (action === "roster-section") {
        rosterFilter = { query: "", grade: attributes.grade || "", section: attributes.section || "" };
        const search = document.getElementById("admin-roster-search");
        const grade = document.getElementById("admin-roster-grade-filter");
        const section = document.getElementById("admin-roster-section-filter");
        if (search) { search.value = ""; }
        if (grade) { grade.value = rosterFilter.grade; }
        if (section) { section.value = rosterFilter.section; }
        renderAdminRoster();
        showAdminView("roster", true);
        window.setTimeout(function () { focusAdminElement("admin-roster-list"); }, 120);
        return;
    }
    if (action === "evaluation-view") { showEvaluationDetails(id); return; }
    if (action === "evaluation-open-title") {
        const found = adminMockData.evaluations.find(function (evaluation) { return evaluation.title === attributes.title; });
        if (found) { showEvaluationDetails(found.id); }
        return;
    }
    if (action === "evaluation-filter-all") {
        evaluationFilter = "all";
        evaluationScope = { grade: "", section: "" };
        const grade = document.getElementById("admin-evaluation-grade-filter");
        if (grade) { grade.value = ""; }
        renderAdminEvaluations();
        focusAdminElement("admin-evaluation-list");
        return;
    }
    if (action === "evaluation-filter-active") {
        evaluationFilter = "active";
        evaluationScope = { grade: "", section: "" };
        renderAdminEvaluations();
        focusAdminElement("admin-evaluation-list");
        return;
    }
    if (action === "evaluation-section") {
        evaluationFilter = "all";
        evaluationScope = { grade: attributes.grade || "", section: attributes.section || "" };
        const grade = document.getElementById("admin-evaluation-grade-filter");
        if (grade) { grade.value = evaluationScope.grade; }
        renderAdminEvaluations();
        showAdminView("evaluations", true);
        window.setTimeout(function () { focusAdminElement("admin-evaluation-list"); }, 120);
        return;
    }
    if (action === "calendar-open") { openCalendarModal(); return; }
    if (action === "search-open") {
        const panels = { user: "users", subject: "subjects", student: "roster", evaluation: "evaluations" };
        showAdminView(panels[attributes.kind] || "home", true);
        if (attributes.kind === "user") { showUserDetails(id); }
        if (attributes.kind === "subject") { showSubjectDetails(id); }
        if (attributes.kind === "student") { showStudentDetails(id); }
        if (attributes.kind === "evaluation") { showEvaluationDetails(id); }
        const host = document.getElementById("admin-search-results");
        if (host) { host.classList.add("hidden"); }
    }
}

function readAdminCalendarJson(id, fallback) {
    const node = document.getElementById(id);
    if (!node) {
        return fallback;
    }
    try {
        return JSON.parse(node.textContent || "null") || fallback;
    } catch (error) {
        return fallback;
    }
}

function adminCalendarDateKey(year, month, day) {
    return year + "-" + String(month + 1).padStart(2, "0") + "-" + String(day).padStart(2, "0");
}

function adminCalendarFormatDate(key) {
    const parts = key.split("-").map(Number);
    if (parts.length !== 3 || !ADMIN_CALENDAR_MONTHS[parts[1] - 1]) {
        return key;
    }
    return parts[2] + " de " + ADMIN_CALENDAR_MONTHS[parts[1] - 1] + " de " + parts[0];
}

function adminCalendarTone(status) {
    if (status === "Finalizada") {
        return "neutral";
    }
    if (status === "Activa") {
        return "green";
    }
    return "amber";
}

function shiftAdminCalendarMonth(delta) {
    if (!adminCalendarCursor) {
        return;
    }
    adminCalendarCursor.setMonth(adminCalendarCursor.getMonth() + delta, 1);
    renderAdminCalendar();
}

function renderAdminCalendar() {
    const grid = document.getElementById("admin-calendar-grid");
    if (!grid || !adminCalendarCursor) {
        return;
    }
    const year = adminCalendarCursor.getFullYear();
    const month = adminCalendarCursor.getMonth();
    const monthLabel = document.getElementById("admin-calendar-month");
    if (monthLabel) {
        monthLabel.textContent = ADMIN_CALENDAR_MONTHS[month] + " " + year;
    }
    const firstWeekday = (new Date(year, month, 1).getDay() + 6) % 7;
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const totalCells = Math.ceil((firstWeekday + daysInMonth) / 7) * 7;
    grid.innerHTML = "";
    for (let index = 0; index < totalCells; index += 1) {
        const date = new Date(year, month, index - firstWeekday + 1);
        const key = adminCalendarDateKey(date.getFullYear(), date.getMonth(), date.getDate());
        const inMonth = date.getMonth() === month;
        const events = inMonth ? (adminCalendarEvents[key] || []) : [];
        if (!inMonth) {
            grid.appendChild(adminMockElement("div", "p-2 rounded-xl font-semibold text-neutral-300", String(date.getDate())));
            continue;
        }
        const isToday = key === adminCalendarTodayKey;
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.adminCalendarDate = key;
        button.setAttribute("aria-label", adminCalendarFormatDate(key) + " · " + events.length + " evaluación(es)");
        button.className = "p-2 rounded-xl font-semibold relative transition-colors " + (isToday ? "bg-charcoal text-white font-bold hover:bg-neutral-800" : "text-neutral-800 hover:bg-neutral-100");
        const dayNumber = document.createElement("span");
        dayNumber.className = "block";
        dayNumber.textContent = String(date.getDate());
        button.appendChild(dayNumber);
        if (events.length) {
            const dot = document.createElement("span");
            dot.className = "block w-1 h-1 rounded-full mx-auto mt-0.5 bg-loyola";
            button.appendChild(dot);
        }
        grid.appendChild(button);
    }
}

function openAdminCalendarDay(key) {
    const events = (adminCalendarEvents[key] || []).slice().sort(function (a, b) {
        return String(a.time).localeCompare(String(b.time));
    });
    const bodyHtml = events.length
        ? events.map(function (event) {
            return '<div class="bg-neutral-50 border border-neutral-200 rounded p-3 space-y-1">' +
                '<div class="flex items-start justify-between gap-2">' +
                '<p class="text-xs font-bold text-neutral-900">' + escapeAdminHtml(event.title) + "</p>" +
                adminBadge(event.status, adminCalendarTone(event.status)) +
                "</div>" +
                '<p class="text-[10px] font-bold text-loyola uppercase tracking-wide">' + escapeAdminHtml(event.time) + " · " + escapeAdminHtml(event.subject) + "</p>" +
                '<p class="text-[10px] text-neutral-500 font-medium">' + escapeAdminHtml(event.grade) + " · Secciones " + escapeAdminHtml(event.sections) + " · " + escapeAdminHtml(event.teacher || "Equipo docente") + "</p>" +
                "</div>";
        }).join("")
        : '<p class="text-xs text-neutral-500 bg-neutral-50 border border-neutral-200 rounded p-4 text-center">No hay evaluaciones programadas para esta fecha.</p>';
    openAdminMockModal({
        eyebrow: "Agenda académica",
        title: adminCalendarFormatDate(key),
        subtitle: events.length + " evaluación(es) programada(s)",
        bodyHtml: bodyHtml
    });
    const footer = document.getElementById("admin-mock-modal-footer");
    if (footer) {
        footer.innerHTML = '<button type="button" data-action="mock-modal-close" class="px-4 py-2 rounded border border-neutral-200 text-xs font-bold text-neutral-700 hover:border-loyola hover:text-loyola transition">Cerrar</button>';
    }
}

function initAdminCalendar() {
    const grid = document.getElementById("admin-calendar-grid");
    if (!grid) {
        return;
    }
    adminCalendarEvents = readAdminCalendarJson("admin-calendar-data", {}) || {};
    const storedToday = readAdminCalendarJson("admin-calendar-today", null);
    const today = storedToday ? new Date(storedToday + "T00:00:00") : new Date();
    adminCalendarCursor = new Date(today.getFullYear(), today.getMonth(), 1);
    adminCalendarTodayKey = adminCalendarDateKey(today.getFullYear(), today.getMonth(), today.getDate());
    renderAdminCalendar();
    const previous = document.getElementById("admin-calendar-prev");
    if (previous) {
        previous.addEventListener("click", function () { shiftAdminCalendarMonth(-1); });
    }
    const next = document.getElementById("admin-calendar-next");
    if (next) {
        next.addEventListener("click", function () { shiftAdminCalendarMonth(1); });
    }
    grid.addEventListener("click", function (event) {
        if (!(event.target instanceof Element)) {
            return;
        }
        const trigger = event.target.closest("[data-admin-calendar-date]");
        if (trigger) {
            openAdminCalendarDay(trigger.dataset.adminCalendarDate);
        }
    });
}

function initAdminMockCrud() {
    mountAdminMockContainers();
    renderAllAdminMockData();
    initAdminCalendar();
    refreshAdminStudentsFromServer();
    const search = document.getElementById("admin-search");
    if (search) {
        search.addEventListener("input", function (event) { renderAdminSearch(event.target.value); });
        search.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                const first = document.querySelector("#admin-search-results [data-action='search-open']");
                if (first) { first.click(); }
            }
            if (event.key === "Escape") {
                document.getElementById("admin-search-results").classList.add("hidden");
            }
        });
    }
    const rosterSearch = document.getElementById("admin-roster-search");
    if (rosterSearch) { rosterSearch.addEventListener("input", function () { syncAdminRosterFilterFromInputs(); renderAdminRoster(); }); }
    const rosterGrade = document.getElementById("admin-roster-grade-filter");
    if (rosterGrade) { rosterGrade.addEventListener("change", function () { syncAdminRosterFilterFromInputs(); renderAdminRoster(); }); }
    const rosterSection = document.getElementById("admin-roster-section-filter");
    if (rosterSection) { rosterSection.addEventListener("change", function () { syncAdminRosterFilterFromInputs(); renderAdminRoster(); }); }
    const evaluationSearch = document.getElementById("admin-evaluation-search");
    if (evaluationSearch) { evaluationSearch.addEventListener("input", renderAdminEvaluations); }
    const evaluationGrade = document.getElementById("admin-evaluation-grade-filter");
    if (evaluationGrade) { evaluationGrade.addEventListener("change", renderAdminEvaluations); }
    document.addEventListener("click", function (event) {
        if (!(event.target instanceof Element)) {
            return;
        }
        const trigger = event.target.closest("[data-action]");
        if (!trigger) {
            return;
        }
        event.preventDefault();
        handleAdminMockAction(trigger.dataset.action, trigger.dataset);
    });
    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
            closeAdminMockModal();
        }
    });
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAdminMockCrud);
} else {
    initAdminMockCrud();
}
