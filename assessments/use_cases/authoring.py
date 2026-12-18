from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import time
import unicodedata

from django.db import OperationalError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from assessments.domain.subjects import SUBJECT_NAMES
from assessments.models import (
    ALLOWED_EXAM_MAX_SCORES,
    TRASH_RETENTION_DAYS,
    Exam,
    ExamAuditAction,
    ExamAuditLog,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    Question,
    QuestionType,
    Student,
    Subject,
    Submission,
    SubmissionStatus,
    UserRole,
)

POINT_STEP = Decimal("0.50")
POINT_STEP_CENTS = 50
MIN_QUESTION_POINTS = Decimal("0.50")
HALF_STEP_POINTS_ERROR = (
    "La puntuación de cada pregunta solo admite enteros o incrementos de 0,50 "
    "(ej. 0,50, 1,00, 1,50, 2,00)."
)
DEFAULT_MAX_SCORE = Decimal("20.00")
MAX_EXAM_POINTS = DEFAULT_MAX_SCORE
MAX_TARGET_SCORE = Decimal("20.00")
MAX_QUESTION_WEIGHT = Decimal("20.00")
ALLOWED_MAX_SCORES_LABEL = "5,00, 10,00, 15,00 o 20,00"
RAW_DRAFT_PLACEHOLDER_TITLE = "borrador sin título"
UNNAMED_DRAFT_TITLE = "sin nombre"
TEMP_DRAFT_TITLE_PREFIX = "borrador_temporal_"
STANDARD_SECTIONS = ("A", "B", "C")
ALL_SECTIONS_SENTINEL = "TODAS"
_ALL_SECTIONS_TOKENS = {"todas", "all", "todas las secciones"}
EXAM_TITLE_INVALID_ERROR = (
    "El título del examen solo permite letras (incluyendo tildes y ñ), "
    "números, espacios, guion bajo (_) y punto (.)."
)


def is_temporary_draft_title(title):
    clean = str(title or "").strip().lower()
    return (
        not clean
        or clean == RAW_DRAFT_PLACEHOLDER_TITLE
        or clean == UNNAMED_DRAFT_TITLE
        or clean.startswith(TEMP_DRAFT_TITLE_PREFIX)
    )


def normalize_draft_token(raw_token):
    token = str(raw_token or "").strip()
    if len(token) < 8 or len(token) > 64:
        return ""
    if not all(ch.isalnum() or ch in ("_", "-") for ch in token):
        return ""
    return token


def generate_temporary_draft_title(moment=None):
    local_now = timezone.localtime(moment or timezone.now())
    return f"Borrador_temporal_{local_now:%Y%m%d_%H%M}"


def is_valid_exam_title(title):
    text = str(title or "").strip()
    if not text:
        return False
    return all(
        ch.isalpha() or ch.isdigit() or ch in (" ", "_", ".")
        for ch in text
    )


def sanitize_exam_title(title):
    cleaned = "".join(
        ch for ch in str(title or "")
        if ch.isalpha() or ch.isdigit() or ch in (" ", "_", ".")
    )
    return " ".join(cleaned.split()).strip()


def validate_exam_title(title):
    cleaned = (title or "").strip()
    if not cleaned:
        raise InvalidExam("El título es obligatorio.")
    if not is_valid_exam_title(cleaned):
        raise InvalidExam(EXAM_TITLE_INVALID_ERROR)
    return cleaned


def normalize_section_merge_key(title):
    """Normalize a section title for duplicate/near-duplicate detection (case, accents, punctuation, whitespace)."""
    text = unicodedata.normalize("NFKD", str(title or ""))
    without_marks = "".join(ch for ch in text if not unicodedata.combining(ch))
    alnum_spaced = "".join(ch.lower() if ch.isalnum() else " " for ch in without_marks)
    return " ".join(alnum_spaced.split())


def expand_exam_sections(raw_section, *, available_sections=None):
    """Resolve section input (including 'Todas') into deduplicated individual section codes (e.g. ['A', 'B', 'C'])."""
    pool = list(dict.fromkeys(list(STANDARD_SECTIONS) + [
        str(s).strip() for s in (available_sections or []) if str(s).strip()
    ]))
    if raw_section is None:
        return []
    if isinstance(raw_section, (list, tuple, set)):
        raw_tokens = [str(item or "").strip() for item in raw_section]
    else:
        text = str(raw_section or "").strip()
        if not text:
            return []
        if text.lower() in _ALL_SECTIONS_TOKENS:
            return list(pool)
        raw_tokens = [part.strip() for part in text.replace(";", ",").split(",")]

    expanded = []
    for token in raw_tokens:
        if not token:
            continue
        cleaned = token.strip()
        lower = cleaned.lower()
        if lower.startswith("sección "):
            cleaned = cleaned[8:].strip()
            lower = cleaned.lower()
        elif lower.startswith("seccion "):
            cleaned = cleaned[8:].strip()
            lower = cleaned.lower()
        if lower in _ALL_SECTIONS_TOKENS:
            return list(pool)
        if len(cleaned) == 1 and cleaned.isalpha():
            cleaned = cleaned.upper()
        if cleaned and cleaned not in expanded:
            expanded.append(cleaned)

    order_index = {sec: idx for idx, sec in enumerate(pool)}
    expanded.sort(key=lambda sec: (order_index.get(sec, len(order_index)), sec))
    return expanded


def format_exam_sections(raw_section, *, available_sections=None):
    """Return canonical comma-joined individual sections ('A' or 'A,B,C'), never 'Todas'."""
    parts = expand_exam_sections(raw_section, available_sections=available_sections)
    return ",".join(parts)


def display_exam_sections(raw_section, *, available_sections=None):
    """Return human-readable individual sections ('A' or 'A, B, C'), never 'Todas'."""
    parts = expand_exam_sections(raw_section, available_sections=available_sections)
    return ", ".join(parts)
from assessments.use_cases.attempts import close_attempt
from assessments.use_cases.exceptions import (
    InvalidExam,
    OperationNotAllowed,
)


EDUCATOR_EXAM_LOCK_NAMESPACE = 742019


def acquire_educator_exam_lock(educator_id):
    """Serialize per-educator exam writes via PG advisory xact lock without row-locking assessments_user."""
    if not educator_id or connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s, %s)",
            [EDUCATOR_EXAM_LOCK_NAMESPACE, int(educator_id)],
        )


def _is_deadlock_error(exc):
    cause = getattr(exc, "__cause__", None)
    pgcode = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
    if pgcode == "40P01":
        return True
    return "deadlock detected" in str(exc).lower()


def _owned_exam(exam, educator):
    if educator.role != UserRole.EDUCATOR or exam.creator_id != educator.pk:
        raise OperationNotAllowed("No puedes administrar esta evaluación.")
    return exam


def _ensure_exam_editable(exam):
    if exam.deleted_at is not None:
        raise OperationNotAllowed(
            "Esta evaluación se encuentra en la papelera. Restáurala antes de editarla."
        )
    if exam.state != ExamState.DRAFT:
        raise OperationNotAllowed(
            "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios."
        )
    return exam


def _ensure_exam_active_record(exam):
    if exam.deleted_at is not None:
        raise OperationNotAllowed(
            "Esta evaluación se encuentra en la papelera. Restáurala antes de administrarla."
        )
    return exam


def sync_exam_roster(exam, *, prune_unused_mismatched=False):
    """Ensure ExamList entries exist for all active, id-bearing students in all selected section(s) of the exam."""
    grade = (exam.grade or "").strip()
    section_parts = expand_exam_sections(exam.section)
    if not grade or not section_parts:
        return 0

    eligible_students = list(
        Student.objects.filter(
            grade=grade,
            section__in=section_parts,
            is_archived=False,
        )
        .exclude(id_number__isnull=True)
        .exclude(id_number="")
        .order_by("section", "last_name", "first_name", "pk")
    )

    if prune_unused_mismatched:
        eligible_ids = {stu.id_number for stu in eligible_students}
        ExamList.objects.filter(exam=exam, is_used=False).exclude(
            cedula_id__in=eligible_ids
        ).delete()

    if not eligible_students:
        return 0

    existing_ids = set(
        ExamList.objects.filter(exam=exam).values_list("cedula_id", flat=True)
    )
    to_create = [
        ExamList(exam=exam, cedula=stu)
        for stu in eligible_students
        if stu.id_number not in existing_ids
    ]
    if to_create:
        ExamList.objects.bulk_create(to_create, ignore_conflicts=True)
    return len(to_create)


def _fmt_points_es(value):
    dec = Decimal(str(value if value is not None else "0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return f"{dec:.2f}".replace(".", ",")


def _to_cents(value):
    dec = Decimal(str(value if value is not None else "0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return max(0, int((dec * 100).to_integral_value(rounding=ROUND_HALF_UP)))


def _from_cents(cents):
    return (Decimal(int(cents)) / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def is_valid_half_point(value):
    try:
        dec = Decimal(str(value).strip().replace(",", ".")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError):
        return False
    if dec < Decimal("0.00"):
        return False
    cents = int((dec * 100).to_integral_value(rounding=ROUND_HALF_UP))
    return cents % POINT_STEP_CENTS == 0


def snap_to_half_point(value, *, min_value=Decimal("0.00"), max_value=MAX_QUESTION_WEIGHT):
    try:
        dec = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, TypeError, ValueError):
        dec = Decimal(str(min_value))
    min_cents = _to_cents(min_value)
    max_cents = (_to_cents(max_value) // POINT_STEP_CENTS) * POINT_STEP_CENTS
    if min_cents % POINT_STEP_CENTS != 0:
        min_cents = ((min_cents + POINT_STEP_CENTS - 1) // POINT_STEP_CENTS) * POINT_STEP_CENTS
    if max_cents < min_cents:
        return _from_cents(max_cents)
    raw_units = (dec * Decimal("2")).to_integral_value(rounding=ROUND_HALF_UP)
    snapped_cents = max(min_cents, min(max_cents, int(raw_units) * POINT_STEP_CENTS))
    return _from_cents(snapped_cents)


def _allocate_cents_proportionally(weights_cents, target_cents, *, min_item_cents=0):
    """Allocate integer cents proportionally in strict 0,50 (50-cent) increments."""
    count = len(weights_cents)
    if count == 0:
        return []
    target_cents = max(0, int(target_cents))
    target_units = target_cents // POINT_STEP_CENTS
    if count == 1:
        return [target_units * POINT_STEP_CENTS]

    clean_weights = [max(0, int(w)) for w in weights_cents]

    def _pure_proportional_units(w_list, total_units):
        n = len(w_list)
        if n == 0:
            return []
        if n == 1:
            return [total_units]
        total_w = sum(w_list)
        out = [0] * n
        running = 0
        for i in range(n - 1):
            if total_w > 0:
                raw_share = (Decimal(total_units) * Decimal(w_list[i])) / Decimal(total_w)
            else:
                raw_share = Decimal(total_units) / Decimal(n)
            share = int(raw_share.to_integral_value(rounding=ROUND_HALF_UP))
            share = max(0, min(share, total_units - running))
            out[i] = share
            running += share
        out[-1] = max(0, total_units - running)
        return out

    allocated_units = _pure_proportional_units(clean_weights, target_units)

    raw_floor = max(0, int(min_item_cents))
    floor_units = (raw_floor + POINT_STEP_CENTS - 1) // POINT_STEP_CENTS if raw_floor > 0 else 0
    if floor_units > 0 and floor_units * count <= target_units:
        pinned = {}
        while True:
            below = [i for i, val in enumerate(allocated_units) if i not in pinned and val < floor_units]
            if not below:
                break
            for i in below:
                pinned[i] = floor_units
            free_indices = [i for i in range(count) if i not in pinned]
            remaining = target_units - sum(pinned.values())
            if not free_indices:
                allocated_units = [pinned[i] for i in range(count)]
                allocated_units[-1] += target_units - sum(allocated_units)
                break
            free_alloc = _pure_proportional_units([clean_weights[i] for i in free_indices], remaining)
            next_alloc = [0] * count
            for i, val in pinned.items():
                next_alloc[i] = val
            for idx_pos, orig_i in enumerate(free_indices):
                next_alloc[orig_i] = free_alloc[idx_pos]
            allocated_units = next_alloc

    return [u * POINT_STEP_CENTS for u in allocated_units]


def rebalance_points_to_threshold(
    weights,
    target_max_score,
    *,
    locked_index=None,
    locked_value=None,
    min_item_points=Decimal("0.00"),
):
    """Proportionally rebalance Decimal weights in exact cents so sum(result) == target_max_score."""
    target_dec = _normalize_max_score(target_max_score)
    target_cents = _to_cents(target_dec)
    min_cents = _to_cents(min_item_points)
    weights_list = list(weights or [])
    count = len(weights_list)
    if count == 0:
        return []
    if count == 1:
        return [target_dec]

    weights_cents = [_to_cents(w) for w in weights_list]
    if locked_index is not None and 0 <= locked_index < count:
        raw_locked = weights_list[locked_index] if locked_value is None else locked_value
        clamped_locked = max(0, min(target_cents, _to_cents(raw_locked)))
        remaining_cents = target_cents - clamped_locked
        other_indices = [idx for idx in range(count) if idx != locked_index]
        other_weights = [weights_cents[idx] for idx in other_indices]
        other_alloc = _allocate_cents_proportionally(
            other_weights, remaining_cents, min_item_cents=min_cents
        )
        result_cents = [0] * count
        result_cents[locked_index] = clamped_locked
        for idx, alloc in zip(other_indices, other_alloc):
            result_cents[idx] = alloc
        return [_from_cents(c) for c in result_cents]

    alloc = _allocate_cents_proportionally(
        weights_cents, target_cents, min_item_cents=min_cents
    )
    return [_from_cents(c) for c in alloc]


def _normalize_max_score(raw_max_score, *, default=DEFAULT_MAX_SCORE):
    if raw_max_score in (None, ""):
        val = Decimal(str(default)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        try:
            text = str(raw_max_score).strip().replace(",", ".")
            val = Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise InvalidExam(
                f"La nota máxima debe ser uno de los umbrales permitidos: {ALLOWED_MAX_SCORES_LABEL} puntos."
            ) from exc
    if val not in ALLOWED_EXAM_MAX_SCORES:
        raise InvalidExam(
            f"La nota máxima debe ser uno de los umbrales permitidos: {ALLOWED_MAX_SCORES_LABEL} puntos."
        )
    return val


def _normalize_question(
    question_data,
    order_index,
    *,
    allow_incomplete=False,
    max_allowed_points=MAX_QUESTION_WEIGHT,
):
    question_type = question_data.get("question_type")
    if question_type not in QuestionType.values:
        if allow_incomplete:
            question_type = QuestionType.SHORT_ANSWER
        else:
            raise InvalidExam("Una pregunta tiene un tipo inválido.")

    prompt_content = (question_data.get("prompt_content") or "").strip()
    if not prompt_content and not allow_incomplete:
        raise InvalidExam("Cada pregunta necesita un enunciado.")

    upper_limit = Decimal(str(max_allowed_points)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    try:
        max_points = Decimal(str(question_data.get("max_points")).replace(",", ".")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        if allow_incomplete:
            max_points = Decimal("1.00")
        else:
            raise InvalidExam("Cada pregunta necesita una puntuación válida.") from exc
    if max_points < MIN_QUESTION_POINTS:
        if allow_incomplete:
            max_points = MIN_QUESTION_POINTS
        else:
            raise InvalidExam(
                "Cada pregunta debe tener una puntuación mínima de 0,50 puntos."
            )
    if max_points > upper_limit:
        if allow_incomplete:
            max_points = upper_limit
        else:
            raise InvalidExam(
                f"La puntuación de cada pregunta no puede superar el máximo de la evaluación ({_fmt_points_es(upper_limit)} puntos)."
            )
    if not is_valid_half_point(max_points):
        if allow_incomplete:
            max_points = snap_to_half_point(
                max_points,
                min_value=MIN_QUESTION_POINTS,
                max_value=upper_limit,
            )
        else:
            raise InvalidExam(HALF_STEP_POINTS_ERROR)

    payload = question_data.get("correct_answer_payload") or {}
    if not isinstance(payload, dict):
        if allow_incomplete:
            payload = {}
        else:
            raise InvalidExam("Una pregunta tiene una respuesta correcta inválida.")

    return {
        "question_type": question_type,
        "prompt_content": prompt_content,
        "max_points": max_points,
        "correct_answer_payload": payload,
        "order_index": order_index,
    }


def _section_for_question(exam, question_data):
    section_id = question_data.get("section_id")
    if section_id in (None, "", "none"):
        return exam.sections.order_by("order_index", "pk").first()
    return ExamSection.objects.filter(exam=exam, pk=section_id).first()


def _subject_catalog():
    names = set(Subject.objects.filter(is_archived=False).values_list("name", flat=True))
    return names or set(SUBJECT_NAMES)


def _normalize_exam_metadata(subject, grade, section, educator=None):
    subject = (subject or "").strip()
    grade = (grade or "").strip()
    raw_section = (section or "").strip()
    expanded_sections = expand_exam_sections(raw_section)
    section = ",".join(expanded_sections)
    if subject and subject not in _subject_catalog():
        raise InvalidExam("La materia seleccionada no es parte del catálogo.")
    if subject and educator is not None:
        assigned = educator.subjects.values_list("name", flat=True)
        if assigned.exists() and subject not in assigned:
            raise InvalidExam(
                "La materia seleccionada no está asignada a tu perfil."
            )
    if educator is not None:
        assigned_groups = list(
            educator.academic_groups.values_list("grade", "section")
        )
        if assigned_groups:
            if not grade or not expanded_sections:
                raise InvalidExam(
                    "Selecciona uno de tus años y secciones asignados."
                )
            assigned_grades = {
                grp_grade for grp_grade, _grp_section in assigned_groups if grp_grade
            }
            if grade not in assigned_grades:
                raise InvalidExam(
                    "El año o la sección seleccionados no están asignados a tu perfil."
                )
            allowed_sections = set(STANDARD_SECTIONS) | {
                grp_section
                for grp_grade, grp_section in assigned_groups
                if grp_grade == grade and grp_section
            }
            if any(part not in allowed_sections for part in expanded_sections):
                raise InvalidExam(
                    "El año o la sección seleccionados no están asignados a tu perfil."
                )
    return subject, grade, section


def create_exam(*, creator, title, subject="", grade="", section="", start_window, end_window, duration_minutes, questions, max_score=None, allow_late_submissions=False, allow_empty_questions=False, allow_incomplete_questions=False, draft_token=""):
    if creator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("Solo los docentes pueden crear evaluaciones.")

    title = validate_exam_title(title)
    subject, grade, section = _normalize_exam_metadata(
        subject, grade, section, educator=creator
    )
    resolved_max_score = _normalize_max_score(max_score, default=DEFAULT_MAX_SCORE)
    normalized_draft_token = normalize_draft_token(draft_token)
    if timezone.localtime(start_window).date() < timezone.localdate():
        raise InvalidExam("La fecha de la evaluación no puede ser anterior a hoy.")
    if end_window <= start_window:
        raise InvalidExam("La fecha de fin debe ser posterior a la de inicio.")
    if duration_minutes <= 0:
        raise InvalidExam("La duración debe ser mayor que cero.")
    if not questions and not allow_empty_questions:
        raise InvalidExam("Se requiere al menos una pregunta.")

    with transaction.atomic():
        exam = Exam.objects.create(
            creator=creator,
            title=title,
            subject=subject,
            grade=grade,
            section=section,
            draft_token=normalized_draft_token,
            start_window=start_window,
            end_window=end_window,
            duration_minutes=duration_minutes,
            max_score=resolved_max_score,
            allow_late_submissions=bool(allow_late_submissions),
        )
        default_section = ExamSection.objects.create(
            exam=exam,
            title="General",
            order_index=1,
        )

        question_rows = []
        for order_index, question_data in enumerate(questions, start=1):
            fields = _normalize_question(
                question_data,
                order_index,
                allow_incomplete=allow_incomplete_questions,
                max_allowed_points=resolved_max_score,
            )
            section = _section_for_question(exam, question_data) or default_section
            question_rows.append(
                Question(
                    exam=exam,
                    section=section,
                    **fields,
                )
            )

        Question.objects.bulk_create(question_rows)
        total_points = sum(
            (row.max_points for row in question_rows), Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not allow_empty_questions and total_points < MIN_QUESTION_POINTS:
            raise InvalidExam(
                "La evaluación debe tener al menos 0,50 puntos en total."
            )
        if (
            not allow_empty_questions
            and not allow_incomplete_questions
            and question_rows
            and total_points != resolved_max_score
        ):
            raise InvalidExam(
                f"La suma de los puntos de las preguntas ({_fmt_points_es(total_points)} pts) "
                f"debe coincidir exactamente con la nota máxima seleccionada ({_fmt_points_es(resolved_max_score)} pts)."
            )
        sync_exam_roster(exam)

    return exam


def update_exam(*, exam, educator, title, subject=None, grade=None, section=None, start_window, end_window, duration_minutes, questions=None, max_score=None, allow_late_submissions=False, allow_empty_questions=False, allow_incomplete_questions=False, draft_token=None):
    _owned_exam(exam, educator)

    title = validate_exam_title(title)
    subject, grade, section = _normalize_exam_metadata(
        exam.subject if subject is None else subject,
        exam.grade if grade is None else grade,
        exam.section if section is None else section,
        educator=educator,
    )
    resolved_max_score = (
        _normalize_max_score(max_score, default=exam.max_score or DEFAULT_MAX_SCORE)
        if max_score is not None
        else (exam.max_score or DEFAULT_MAX_SCORE)
    )
    normalized_draft_token = normalize_draft_token(draft_token)
    if timezone.localtime(start_window).date() < timezone.localdate():
        raise InvalidExam("La fecha de la evaluación no puede ser anterior a hoy.")
    if end_window <= start_window:
        raise InvalidExam("La fecha de fin debe ser posterior a la de inicio.")
    if duration_minutes <= 0:
        raise InvalidExam("La duración debe ser mayor que cero.")

    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
        _ensure_exam_editable(locked_exam)
        has_submissions = Submission.objects.filter(exam=locked_exam, is_test=False).exists()
        if questions is not None and has_submissions:
            raise OperationNotAllowed(
                "No se pueden modificar preguntas después de iniciar las entregas."
            )

        prev_grade = (locked_exam.grade or "").strip()
        prev_section = (locked_exam.section or "").strip()

        locked_exam.title = title
        locked_exam.subject = subject
        locked_exam.grade = grade
        locked_exam.section = section
        locked_exam.start_window = start_window
        locked_exam.end_window = end_window
        locked_exam.duration_minutes = duration_minutes
        locked_exam.max_score = resolved_max_score
        locked_exam.allow_late_submissions = bool(allow_late_submissions)
        update_fields = [
            "title",
            "subject",
            "grade",
            "section",
            "start_window",
            "end_window",
            "duration_minutes",
            "max_score",
            "allow_late_submissions",
        ]
        if (
            normalized_draft_token
            and not locked_exam.draft_token
            and not Exam.objects.filter(
                creator=educator, draft_token=normalized_draft_token
            )
            .exclude(pk=locked_exam.pk)
            .exists()
        ):
            locked_exam.draft_token = normalized_draft_token
            update_fields.append("draft_token")
        locked_exam.save(update_fields=update_fields)

        if questions is not None:
            if not questions and not allow_empty_questions:
                raise InvalidExam("Se requiere al menos una pregunta.")
            Question.objects.filter(exam=locked_exam).delete()
            question_rows = []
            for order_index, question_data in enumerate(questions, start=1):
                fields = _normalize_question(
                    question_data,
                    order_index,
                    allow_incomplete=allow_incomplete_questions,
                    max_allowed_points=resolved_max_score,
                )
                section_obj = _section_for_question(locked_exam, question_data)
                if section_obj is None:
                    section_obj = ExamSection.objects.create(
                        exam=locked_exam,
                        title="General",
                        order_index=1,
                    )
                question_rows.append(
                    Question(exam=locked_exam, section=section_obj, **fields)
                )
            Question.objects.bulk_create(question_rows)
            total_points = sum(
                (row.max_points for row in question_rows), Decimal("0.00")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if not allow_empty_questions and total_points < MIN_QUESTION_POINTS:
                raise InvalidExam(
                    "La evaluación debe tener al menos 0,50 puntos en total."
                )
            if (
                not allow_empty_questions
                and not allow_incomplete_questions
                and question_rows
                and total_points != resolved_max_score
            ):
                raise InvalidExam(
                    f"La suma de los puntos de las preguntas ({_fmt_points_es(total_points)} pts) "
                    f"debe coincidir exactamente con la nota máxima seleccionada ({_fmt_points_es(resolved_max_score)} pts)."
                )
        elif not has_submissions:
            existing_qs = list(
                Question.objects.filter(exam=locked_exam).order_by("order_index", "pk")
            )
            if existing_qs:
                current_sum = sum(
                    (q.max_points for q in existing_qs), Decimal("0.00")
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if current_sum != resolved_max_score:
                    rebalanced = rebalance_points_to_threshold(
                        [q.max_points for q in existing_qs],
                        resolved_max_score,
                        min_item_points=MIN_QUESTION_POINTS,
                    )
                    for q_obj, new_pts in zip(existing_qs, rebalanced):
                        if q_obj.max_points != new_pts:
                            q_obj.max_points = new_pts
                            q_obj.save(update_fields=["max_points"])

        scope_changed = (
            prev_grade != (locked_exam.grade or "").strip()
            or prev_section != (locked_exam.section or "").strip()
        )
        sync_exam_roster(locked_exam, prune_unused_mismatched=scope_changed)

    return locked_exam


def get_exam_publish_blocker(exam):
    """Return a Spanish reason string if an exam is still an unfinished/invalid draft, or None when ready to publish."""
    title_clean = (exam.title or "").strip()
    if is_temporary_draft_title(title_clean):
        return "Completa y guarda un título definitivo en el editor antes de publicar este borrador."
    if not (exam.subject or "").strip():
        return "Selecciona una materia y guarda la evaluación antes de publicar."
    if not (exam.grade or "").strip() or not (exam.section or "").strip():
        return "Selecciona el año y la sección de la evaluación antes de publicar."
    if exam.duration_minutes <= 0:
        return "La duración debe ser mayor que cero antes de publicar."
    if exam.end_window <= exam.start_window:
        return "La fecha de fin debe ser posterior a la de inicio."

    now = timezone.now()
    today_local = timezone.localdate()
    start_local_date = timezone.localtime(exam.start_window).date()
    if start_local_date < today_local:
        return "La fecha de la evaluación no puede ser anterior a hoy."
    if start_local_date != today_local or exam.start_window > now + timezone.timedelta(minutes=2):
        return "La fecha u hora programada no coincide con el día y hora actual; la evaluación se mantiene como Borrador."
    if exam.end_window <= now:
        return "La ventana de la evaluación ya finalizó."

    questions = list(exam.questions.order_by("order_index", "pk"))
    if not questions:
        return "Agrega al menos una pregunta antes de publicar la evaluación."

    sections = list(exam.sections.order_by("order_index", "pk"))
    if sections:
        question_section_ids = {q.section_id for q in questions if q.section_id is not None}
        for sec in sections:
            if sec.pk not in question_section_ids:
                sec_name = (sec.title or "Sección").strip()
                return f'La sección "{sec_name}" aún no tiene preguntas. Edita y guarda el borrador antes de publicar.'

    if exam.max_score is None:
        return f"La nota máxima debe ser uno de los umbrales permitidos: {ALLOWED_MAX_SCORES_LABEL} puntos."
    exam_max_dec = Decimal(str(exam.max_score)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if exam_max_dec not in ALLOWED_EXAM_MAX_SCORES:
        return f"La nota máxima debe ser uno de los umbrales permitidos: {ALLOWED_MAX_SCORES_LABEL} puntos."

    total_points = Decimal("0.00")
    for idx, question in enumerate(questions, start=1):
        if not (question.prompt_content or "").strip():
            return f"La pregunta {idx} no tiene enunciado."
        if question.max_points is None or Decimal(str(question.max_points)) < MIN_QUESTION_POINTS:
            return f"La pregunta {idx} debe tener una puntuación mínima de 0,50 puntos."
        q_pts = Decimal(str(question.max_points)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if not is_valid_half_point(q_pts):
            return f"La pregunta {idx} debe usar enteros o incrementos de 0,50 puntos."
        if q_pts > exam_max_dec:
            return (
                f"La pregunta {idx} supera la nota máxima de la evaluación "
                f"({_fmt_points_es(exam_max_dec)} puntos)."
            )
        total_points += q_pts

        payload = question.correct_answer_payload or {}
        ui_type = str(payload.get("ui_type") or "").strip().lower()
        if question.question_type == QuestionType.MULTIPLE_CHOICE:
            options = [
                str(opt).strip()
                for opt in (payload.get("options") or [])
                if str(opt).strip()
            ]
            if len(options) < 2:
                return f"La pregunta {idx} de opción múltiple necesita al menos 2 opciones."
            answer = str(payload.get("answer") or payload.get("correct") or "").strip()
            answers_list = payload.get("answers") or []
            if not answer and not answers_list:
                return f"La pregunta {idx} de opción múltiple necesita una respuesta correcta."
        elif question.question_type == QuestionType.TRUE_FALSE:
            if "answer" not in payload and "correct" not in payload:
                return f"La pregunta {idx} de verdadero/falso necesita una respuesta correcta."
        elif ui_type == "fill":
            answer = str(payload.get("answer") or "").strip()
            raw_opts = payload.get("options") or []
            has_correct_opt = any(
                isinstance(opt, dict) and opt.get("correct") and str(opt.get("text") or "").strip()
                for opt in raw_opts
            )
            if not answer and not has_correct_opt:
                return f"La pregunta {idx} de rellenar espacios necesita al menos una respuesta correcta."
        elif ui_type in ("short", "multimedia"):
            if not str(payload.get("answer") or "").strip():
                return f"La pregunta {idx} necesita una respuesta esperada o criterio de corrección antes de publicar."
        elif ui_type in ("dragdrop", "matching"):
            pairs = payload.get("pairs") or []
            complete_pairs = [
                p for p in pairs
                if isinstance(p, dict)
                and str(p.get("left") or "").strip()
                and str(p.get("right") or "").strip()
            ]
            if not complete_pairs:
                return f"La pregunta {idx} necesita al menos un par completo antes de publicar."

    total_points = total_points.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if total_points < MIN_QUESTION_POINTS:
        return "La evaluación debe tener al menos 0,10 puntos totales antes de publicar."
    if total_points != exam_max_dec:
        return (
            f"La suma de las preguntas ({_fmt_points_es(total_points)} pts) debe coincidir "
            f"exactamente con la nota máxima seleccionada ({_fmt_points_es(exam_max_dec)} pts)."
        )
    return None


def _validate_exam_for_publish(exam):
    """Ensure an exam has all required fields, valid current-day schedule, questions, enunciates, and valid weights before publishing."""
    blocker = get_exam_publish_blocker(exam)
    if blocker:
        raise InvalidExam(blocker)


def deploy_exam(*, exam, educator):
    _owned_exam(exam, educator)

    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
        _ensure_exam_active_record(locked_exam)
        _validate_exam_for_publish(locked_exam)

        locked_exam.state = ExamState.DEPLOYED
        locked_exam.deployed_at = locked_exam.deployed_at or timezone.now()
        locked_exam.is_manually_locked = False
        locked_exam.save(
            update_fields=["state", "deployed_at", "is_manually_locked"]
        )
        sync_exam_roster(locked_exam, prune_unused_mismatched=True)

    return locked_exam


def close_exam(*, exam, educator):
    _owned_exam(exam, educator)

    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
        _ensure_exam_active_record(locked_exam)
        if locked_exam.state == ExamState.CLOSED:
            raise OperationNotAllowed("Esta evaluación ya fue cerrada previamente.")
        if locked_exam.state != ExamState.DEPLOYED:
            raise OperationNotAllowed(
                "Solo se pueden cerrar evaluaciones activas y publicadas."
            )
        if locked_exam.is_time_expired:
            raise OperationNotAllowed(
                "No se puede cerrar manualmente: el tiempo de esta evaluación ya venció."
            )
        if locked_exam.is_manually_locked:
            raise OperationNotAllowed(
                "Esta evaluación ya se encuentra bloqueada o cerrada automáticamente."
            )
        if not locked_exam.is_active:
            raise OperationNotAllowed(
                "Esta evaluación no se encuentra activa en este momento."
            )
        locked_exam.state = ExamState.CLOSED
        locked_exam.is_manually_locked = True
        locked_exam.save(update_fields=["state", "is_manually_locked"])

        now = timezone.now()
        in_progress = list(
            Submission.objects.select_for_update(no_key=True)
            .filter(exam=locked_exam, is_test=False, status=SubmissionStatus.IN_PROGRESS)
            .order_by("pk")
        )
        for sub in in_progress:
            sub.exam = locked_exam
            close_attempt(sub, now)
        closed_count = len(in_progress)

    return locked_exam, closed_count


def delete_exam(*, exam, educator):
    """Soft-delete an exam or draft into the 14-day Trash Bin while preserving full DB audit records."""
    _owned_exam(exam, educator)
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            with transaction.atomic():
                acquire_educator_exam_lock(educator.pk)
                locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
                if locked_exam.deleted_at is not None:
                    return locked_exam

                now = timezone.now()
                expires_at = now + timedelta(days=TRASH_RETENTION_DAYS)
                previous_locked = bool(locked_exam.is_manually_locked)
                previous_state = locked_exam.state

                in_progress = list(
                    Submission.objects.select_for_update(no_key=True)
                    .filter(exam=locked_exam, status=SubmissionStatus.IN_PROGRESS)
                    .order_by("pk")
                )
                for sub in in_progress:
                    sub.exam = locked_exam
                    close_attempt(sub, now)

                locked_exam.deleted_at = now
                locked_exam.deleted_by = educator
                locked_exam.trash_expires_at = expires_at
                locked_exam.purged_at = None
                locked_exam.is_manually_locked = True
                locked_exam.save(
                    update_fields=[
                        "deleted_at",
                        "deleted_by",
                        "trash_expires_at",
                        "purged_at",
                        "is_manually_locked",
                    ]
                )

                ExamAuditLog.objects.create(
                    exam=locked_exam,
                    action=ExamAuditAction.TRASHED,
                    actor=educator,
                    occurred_at=now,
                    metadata={
                        "title": locked_exam.title,
                        "previous_state": previous_state,
                        "previous_locked": previous_locked,
                        "trash_expires_at": expires_at.isoformat(),
                        "retention_days": TRASH_RETENTION_DAYS,
                        "closed_in_progress": sum(
                            1 for sub in in_progress if not sub.is_test
                        ),
                    },
                )
                return locked_exam
        except OperationalError as exc:
            if (
                attempt < max_attempts
                and _is_deadlock_error(exc)
                and not connection.needs_rollback
            ):
                time.sleep(0.05 * attempt)
                continue
            raise


def expire_stale_trashed_exams(*, moment=None):
    """Mark exams past their 14-day Trash window as expired/archived while retaining all DB rows for auditing."""
    now = moment or timezone.now()
    cutoff = now - timedelta(days=TRASH_RETENTION_DAYS)
    expired_count = 0
    with transaction.atomic():
        stale_exams = list(
            Exam.objects.select_for_update()
            .filter(deleted_at__isnull=False, purged_at__isnull=True)
            .filter(
                Q(trash_expires_at__lte=now)
                | Q(trash_expires_at__isnull=True, deleted_at__lte=cutoff)
            )
        )
        for stale in stale_exams:
            stale.purged_at = now
            stale.save(update_fields=["purged_at"])
            ExamAuditLog.objects.create(
                exam=stale,
                action=ExamAuditAction.TRASH_EXPIRED,
                actor=None,
                occurred_at=now,
                metadata={
                    "title": stale.title,
                    "deleted_at": stale.deleted_at.isoformat() if stale.deleted_at else None,
                    "trash_expires_at": (
                        stale.trash_expires_at.isoformat()
                        if stale.trash_expires_at
                        else None
                    ),
                    "retained_for_audit": True,
                },
            )
            expired_count += 1
    return expired_count


def empty_exam_trash(*, educator, moment=None):
    """Clear all currently trashed exams/drafts for an educator while retaining all DB rows for auditing."""
    if educator is None or educator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("No puedes vaciar la papelera de evaluaciones.")
    now = moment or timezone.now()
    emptied_count = 0
    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        trashed_items = list(
            Exam.objects.in_trash(moment=now)
            .filter(creator=educator)
            .select_for_update(no_key=True)
            .order_by("pk")
        )
        for item in trashed_items:
            item.purged_at = now
            item.save(update_fields=["purged_at"])
            ExamAuditLog.objects.create(
                exam=item,
                action=ExamAuditAction.TRASH_EXPIRED,
                actor=educator,
                occurred_at=now,
                metadata={
                    "title": item.title,
                    "deleted_at": item.deleted_at.isoformat() if item.deleted_at else None,
                    "trash_expires_at": (
                        item.trash_expires_at.isoformat()
                        if item.trash_expires_at
                        else None
                    ),
                    "manual_empty_trash": True,
                    "retained_for_audit": True,
                },
            )
            emptied_count += 1
    return emptied_count


def purge_trashed_exam(*, exam, educator, moment=None):
    """Permanently remove a single trashed exam from Papelera while retaining DB rows for auditing."""
    _owned_exam(exam, educator)
    now = moment or timezone.now()
    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
        if locked_exam.deleted_at is None:
            raise OperationNotAllowed("Esta evaluación no está en la papelera.")
        if locked_exam.purged_at is not None:
            return locked_exam
        locked_exam.purged_at = now
        locked_exam.save(update_fields=["purged_at"])
        ExamAuditLog.objects.create(
            exam=locked_exam,
            action=ExamAuditAction.TRASH_EXPIRED,
            actor=educator,
            occurred_at=now,
            metadata={
                "title": locked_exam.title,
                "deleted_at": locked_exam.deleted_at.isoformat() if locked_exam.deleted_at else None,
                "trash_expires_at": (
                    locked_exam.trash_expires_at.isoformat()
                    if locked_exam.trash_expires_at
                    else None
                ),
                "manual_purge_from_trash": True,
                "retained_for_audit": True,
            },
        )
        return locked_exam


def _restore_locked_exam_instance(locked_exam, educator, now, extra_metadata=None):
    last_trash_log = (
        ExamAuditLog.objects.filter(
            exam=locked_exam, action=ExamAuditAction.TRASHED
        )
        .order_by("-occurred_at", "-pk")
        .first()
    )
    restored_locked = False
    if last_trash_log and isinstance(last_trash_log.metadata, dict):
        restored_locked = bool(last_trash_log.metadata.get("previous_locked", False))
    elif locked_exam.state == ExamState.CLOSED:
        restored_locked = True

    locked_exam.deleted_at = None
    locked_exam.trash_expires_at = None
    locked_exam.purged_at = None
    locked_exam.restored_at = now
    locked_exam.restored_by = educator
    locked_exam.is_manually_locked = restored_locked
    locked_exam.save(
        update_fields=[
            "deleted_at",
            "trash_expires_at",
            "purged_at",
            "restored_at",
            "restored_by",
            "is_manually_locked",
        ]
    )

    metadata = {
        "title": locked_exam.title,
        "state": locked_exam.state,
        "is_manually_locked": restored_locked,
    }
    if extra_metadata:
        metadata.update(extra_metadata)
    ExamAuditLog.objects.create(
        exam=locked_exam,
        action=ExamAuditAction.RESTORED,
        actor=educator,
        occurred_at=now,
        metadata=metadata,
    )
    sync_exam_roster(locked_exam)
    return locked_exam


def restore_exam(*, exam, educator):
    """Restore an exam or draft from the Trash Bin if still within its 14-day retention window."""
    _owned_exam(exam, educator)
    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
        if locked_exam.deleted_at is None:
            raise OperationNotAllowed("Esta evaluación no está en la papelera.")

        now = timezone.now()
        expires_at = locked_exam.effective_trash_expires_at
        if locked_exam.purged_at is not None or (expires_at and expires_at <= now):
            if locked_exam.purged_at is None:
                locked_exam.purged_at = now
                locked_exam.save(update_fields=["purged_at"])
                ExamAuditLog.objects.create(
                    exam=locked_exam,
                    action=ExamAuditAction.TRASH_EXPIRED,
                    actor=None,
                    occurred_at=now,
                    metadata={
                        "title": locked_exam.title,
                        "retained_for_audit": True,
                    },
                )
            raise OperationNotAllowed(
                f"El período de {TRASH_RETENTION_DAYS} días en la papelera expiró. "
                "La evaluación se conserva únicamente como registro histórico de auditoría."
            )

        return _restore_locked_exam_instance(locked_exam, educator, now)


def restore_all_exam_trash(*, educator, moment=None):
    """Restore all currently trashed exams/drafts for an educator within their 14-day retention window."""
    if educator is None or educator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("No puedes restaurar la papelera de evaluaciones.")
    now = moment or timezone.now()
    restored_count = 0
    with transaction.atomic():
        acquire_educator_exam_lock(educator.pk)
        trashed_items = list(
            Exam.objects.in_trash(moment=now)
            .filter(creator=educator)
            .select_for_update(no_key=True)
            .order_by("pk")
        )
        for item in trashed_items:
            _restore_locked_exam_instance(
                item,
                educator,
                now,
                extra_metadata={"bulk_restore_all": True},
            )
            restored_count += 1
    return restored_count
