(function () {
    "use strict";

    const directory = window.readJsonScript("educator-directory-data") || [];
    const calendarData = window.readJsonScript("calendar-evaluations") || {};
    let activeSummaryFilter = null;

    function findSection(grade, section) {
        return directory.find(
            (entry) => entry.grade === grade && entry.section === section
        );
    }

    document.querySelectorAll("[data-section-students]").forEach((button) => {
        button.addEventListener("click", () => {
            const grade = button.dataset.grade;
            const section = button.dataset.section;
            const entry = findSection(grade, section);
            if (!entry) {
                return;
            }
            document.getElementById("students-modal-title").textContent = `Estudiantes · ${grade} - Sección ${section}`;
            document.getElementById("students-modal-subtitle").textContent = `${entry.student_count} estudiantes inscritos`;
            document.getElementById("students-modal-tbody").innerHTML = entry.students
                .map(
                    (student, index) => `
                    <tr>
                        <td class="px-4 py-2.5 text-neutral-400 font-bold">${String(index + 1).padStart(2, "0")}</td>
                        <td class="px-4 py-2.5 font-bold text-neutral-900">${student.name}</td>
                        <td class="px-4 py-2.5 text-neutral-500">${student.id_number}</td>
                    </tr>`
                )
                .join("");
            window.openPortalModal("students-modal");
        });
    });

    function setSummaryFilter(filter) {
        activeSummaryFilter = activeSummaryFilter === filter ? null : filter;
        document.querySelectorAll("[data-summary-group]").forEach((group) => {
            const visible = !activeSummaryFilter || group.dataset.summaryGroup === activeSummaryFilter;
            group.classList.toggle("hidden", !visible);
        });
        document.querySelectorAll("[data-summary-filter]").forEach((button) => {
            const selected = button.dataset.summaryFilter === activeSummaryFilter;
            button.className = selected
                ? "px-3 py-1.5 bg-charcoal text-white rounded-lg text-xs font-bold transition-colors cursor-pointer ring-2 ring-neutral-900"
                : "px-3 py-1.5 bg-neutral-100 hover:bg-neutral-200 text-neutral-800 rounded-lg text-xs font-bold transition-colors cursor-pointer";
        });
    }

    document.querySelectorAll("[data-summary-filter]").forEach((button) => {
        button.addEventListener("click", () => setSummaryFilter(button.dataset.summaryFilter));
    });

    const monthNames = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
    const today = new Date();
    const year = today.getFullYear();
    const month = today.getMonth();
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const firstWeekday = (new Date(year, month, 1).getDay() + 6) % 7;
    const grid = document.getElementById("calendar-days-grid");

    if (grid) {
        const iso = (day) => `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
        for (let i = 0; i < firstWeekday; i++) {
            const spacer = document.createElement("span");
            spacer.className = "p-2 text-neutral-300 select-none";
            grid.appendChild(spacer);
        }
        for (let day = 1; day <= daysInMonth; day++) {
            const events = calendarData[iso(day)] || [];
            const isToday = day === today.getDate();
            const button = document.createElement("button");
            button.type = "button";
            button.className = `p-2 rounded-xl font-semibold relative transition-colors ${isToday ? "bg-charcoal text-white font-bold hover:bg-neutral-800" : "text-neutral-800 hover:bg-neutral-100"}`;
            button.innerHTML = `${day}${events.length ? '<span class="block w-1 h-1 rounded-full mx-auto mt-0.5 bg-loyola"></span>' : ""}`;
            if (events.length) {
                button.addEventListener("click", () => {
                    document.getElementById("cal-modal-title").textContent = `${day} de ${monthNames[month]}, ${year}`;
                    document.getElementById("cal-modal-subtitle").textContent = `${events.length} evaluación(es) programada(s)`;
                    document.getElementById("cal-modal-list").innerHTML = events
                        .map((title) => `<div class="p-3 rounded-xl bg-neutral-50 border border-neutral-200 text-xs font-bold text-neutral-900">${title}</div>`)
                        .join("");
                    window.openPortalModal("calendar-modal");
                });
            }
            grid.appendChild(button);
        }
    }
})();
