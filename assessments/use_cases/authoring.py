from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from assessments.domain.subjects import SUBJECT_NAMES
from assessments.models import (
    Exam,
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

MIN_QUESTION_POINTS = Decimal("0.10")
MAX_EXAM_POINTS = Decimal("20.00")
RAW_DRAFT_PLACEHOLDER_TITLE = "borrador sin título"
from assessments.use_cases.attempts import close_attempt
from assessments.use_cases.exceptions import (
    InvalidExam,
    OperationNotAllowed,
)


def _owned_exam(exam, educator):
    if educator.role != UserRole.EDUCATOR or exam.creator_id != educator.pk:
        raise OperationNotAllowed("No puedes administrar esta evaluación.")
    return exam


def _ensure_exam_editable(exam):
    if exam.state != ExamState.DRAFT:
        raise OperationNotAllowed(
            "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios."
        )
    return exam


def sync_exam_roster(exam, *, prune_unused_mismatched=False):
    """Ensure ExamList entries exist for all active, id-bearing students in the exam's grade and section(s)."""
    grade = (exam.grade or "").strip()
    section_parts = [
        part.strip()
        for part in (exam.section or "").split(",")
        if part and part.strip()
    ]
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
        .order_by("last_name", "first_name", "pk")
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


def _normalize_question(question_data, order_index, *, allow_incomplete=False):
    question_type = question_data.get("question_type")
    if question_type not in QuestionType.values:
        if allow_incomplete:
            question_type = QuestionType.SHORT_ANSWER
        else:
            raise InvalidExam("Una pregunta tiene un tipo inválido.")

    prompt_content = (question_data.get("prompt_content") or "").strip()
    if not prompt_content and not allow_incomplete:
        raise InvalidExam("Cada pregunta necesita un enunciado.")

    try:
        max_points = Decimal(str(question_data.get("max_points")).replace(",", "."))
    except (InvalidOperation, TypeError, ValueError) as exc:
        if allow_incomplete:
            max_points = Decimal("1.00")
        else:
            raise InvalidExam("Cada pregunta necesita una puntuación válida.") from exc
    if max_points < MIN_QUESTION_POINTS:
        if allow_incomplete:
            max_points = Decimal("1.00")
        else:
            raise InvalidExam(
                "Cada pregunta debe tener una puntuación mínima de 0,1 puntos."
            )
    if max_points > MAX_EXAM_POINTS:
        if allow_incomplete:
            max_points = MAX_EXAM_POINTS
        else:
            raise InvalidExam(
                "La puntuación de cada pregunta no puede superar los 20,00 puntos."
            )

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
    section = (section or "").strip()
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
            if not grade or not section:
                raise InvalidExam(
                    "Selecciona uno de tus años y secciones asignados."
                )
            allowed_sections = {
                grp_section
                for grp_grade, grp_section in assigned_groups
                if grp_grade == grade
            }
            requested_sections = [
                part.strip() for part in section.split(",") if part.strip()
            ]
            if not allowed_sections or not requested_sections or any(
                part not in allowed_sections for part in requested_sections
            ):
                raise InvalidExam(
                    "El año o la sección seleccionados no están asignados a tu perfil."
                )
    return subject, grade, section


def create_exam(*, creator, title, subject="", grade="", section="", start_window, end_window, duration_minutes, questions, allow_late_submissions=False, allow_empty_questions=False, allow_incomplete_questions=False):
    if creator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("Solo los docentes pueden crear evaluaciones.")

    title = (title or "").strip()
    subject, grade, section = _normalize_exam_metadata(
        subject, grade, section, educator=creator
    )
    if not title:
        raise InvalidExam("El título es obligatorio.")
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
            start_window=start_window,
            end_window=end_window,
            duration_minutes=duration_minutes,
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
        )
        if not allow_empty_questions and total_points < MIN_QUESTION_POINTS:
            raise InvalidExam(
                "La evaluación debe tener al menos 0,1 puntos en total."
            )
        if not allow_incomplete_questions and total_points > MAX_EXAM_POINTS:
            raise InvalidExam(
                "La puntuación total de la evaluación no puede superar los 20,00 puntos."
            )
        sync_exam_roster(exam)

    return exam


def update_exam(*, exam, educator, title, subject=None, grade=None, section=None, start_window, end_window, duration_minutes, questions=None, allow_late_submissions=False, allow_empty_questions=False, allow_incomplete_questions=False):
    _owned_exam(exam, educator)

    title = (title or "").strip()
    subject, grade, section = _normalize_exam_metadata(
        exam.subject if subject is None else subject,
        exam.grade if grade is None else grade,
        exam.section if section is None else section,
        educator=educator,
    )
    if not title:
        raise InvalidExam("El título es obligatorio.")
    if timezone.localtime(start_window).date() < timezone.localdate():
        raise InvalidExam("La fecha de la evaluación no puede ser anterior a hoy.")
    if end_window <= start_window:
        raise InvalidExam("La fecha de fin debe ser posterior a la de inicio.")
    if duration_minutes <= 0:
        raise InvalidExam("La duración debe ser mayor que cero.")

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        _ensure_exam_editable(locked_exam)
        has_submissions = Submission.objects.filter(exam=locked_exam).exists()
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
        locked_exam.allow_late_submissions = bool(allow_late_submissions)
        locked_exam.save(
            update_fields=[
                "title",
                "subject",
                "grade",
                "section",
                "start_window",
                "end_window",
                "duration_minutes",
                "allow_late_submissions",
            ]
        )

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
            )
            if not allow_empty_questions and total_points < MIN_QUESTION_POINTS:
                raise InvalidExam(
                    "La evaluación debe tener al menos 0,1 puntos en total."
                )
            if not allow_incomplete_questions and total_points > MAX_EXAM_POINTS:
                raise InvalidExam(
                    "La puntuación total de la evaluación no puede superar los 20,00 puntos."
                )

        scope_changed = (
            prev_grade != (locked_exam.grade or "").strip()
            or prev_section != (locked_exam.section or "").strip()
        )
        sync_exam_roster(locked_exam, prune_unused_mismatched=scope_changed)

    return locked_exam


def get_exam_publish_blocker(exam):
    """Return a Spanish reason string if an exam is still an unfinished/invalid draft, or None when ready to publish."""
    title_clean = (exam.title or "").strip()
    if not title_clean or title_clean.lower() == RAW_DRAFT_PLACEHOLDER_TITLE:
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

    total_points = Decimal("0.00")
    for idx, question in enumerate(questions, start=1):
        if not (question.prompt_content or "").strip():
            return f"La pregunta {idx} no tiene enunciado."
        if question.max_points is None or Decimal(str(question.max_points)) < MIN_QUESTION_POINTS:
            return f"La pregunta {idx} debe tener una puntuación mínima de 0,1 puntos."
        q_pts = Decimal(str(question.max_points))
        if q_pts > MAX_EXAM_POINTS:
            return f"La pregunta {idx} supera el máximo permitido de 20,00 puntos."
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

    if total_points < MIN_QUESTION_POINTS:
        return "La evaluación debe tener al menos 0,1 puntos totales antes de publicar."
    if total_points > MAX_EXAM_POINTS:
        return "La puntuación total de la evaluación no puede superar los 20,00 puntos antes de publicar."
    return None


def _validate_exam_for_publish(exam):
    """Ensure an exam has all required fields, valid current-day schedule, questions, enunciates, criteria, and <= 20 pts before publishing."""
    blocker = get_exam_publish_blocker(exam)
    if blocker:
        raise InvalidExam(blocker)


def deploy_exam(*, exam, educator):
    _owned_exam(exam, educator)

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        _validate_exam_for_publish(locked_exam)

        locked_exam.state = ExamState.DEPLOYED
        locked_exam.deployed_at = locked_exam.deployed_at or timezone.now()
        locked_exam.is_manually_locked = False
        locked_exam.save(
            update_fields=["state", "deployed_at", "is_manually_locked"]
        )
        sync_exam_roster(locked_exam)

    return locked_exam


def close_exam(*, exam, educator):
    _owned_exam(exam, educator)

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        locked_exam.state = ExamState.CLOSED
        locked_exam.is_manually_locked = True
        locked_exam.save(update_fields=["state", "is_manually_locked"])

        now = timezone.now()
        in_progress = list(
            Submission.objects.select_for_update()
            .filter(exam=locked_exam, status=SubmissionStatus.IN_PROGRESS)
        )
        for sub in in_progress:
            sub.exam = locked_exam
            close_attempt(sub, now)
        closed_count = len(in_progress)

    return locked_exam, closed_count


def deploy_exam_to_sections(*, exam, educator, sections):
    """Clone a published exam to one or more additional sections in the same grade."""
    _owned_exam(exam, educator)
    if exam.state != ExamState.DEPLOYED:
        raise InvalidExam("Solo puedes desplegar a otras secciones una evaluación ya publicada.")
    if not exam.grade:
        raise InvalidExam("La evaluación debe tener un año/grado asignado.")

    target_sections = [
        s.strip() for s in (sections or [])
        if s and s.strip() and s.strip() != (exam.section or "").strip()
    ]
    if not target_sections:
        raise InvalidExam("Selecciona al menos una sección adicional diferente.")

    source_sections = list(exam.sections.order_by("order_index", "pk"))
    source_questions = list(exam.questions.order_by("order_index", "pk"))
    source_media = list(exam.media.order_by("order_index", "pk"))

    created_exams = []
    with transaction.atomic():
        for sec in target_sections:
            _subject, norm_grade, norm_section = _normalize_exam_metadata(
                exam.subject, exam.grade, sec, educator=educator
            )
            cloned = Exam.objects.create(
                creator=educator,
                title=exam.title,
                subject=exam.subject,
                grade=norm_grade,
                section=norm_section,
                start_window=exam.start_window,
                end_window=exam.end_window,
                duration_minutes=exam.duration_minutes,
                allow_late_submissions=exam.allow_late_submissions,
                state=ExamState.DEPLOYED,
                deployed_at=timezone.now(),
            )
            section_map = {}
            for src_sec in source_sections:
                section_map[src_sec.pk] = ExamSection.objects.create(
                    exam=cloned,
                    title=src_sec.title,
                    description=src_sec.description,
                    order_index=src_sec.order_index,
                )
            question_map = {}
            for q in source_questions:
                question_map[q.pk] = Question.objects.create(
                    exam=cloned,
                    section=section_map.get(q.section_id),
                    question_type=q.question_type,
                    prompt_content=q.prompt_content,
                    max_points=q.max_points,
                    correct_answer_payload=q.correct_answer_payload,
                    order_index=q.order_index,
                )
            for media in source_media:
                ExamMedia.objects.create(
                    exam=cloned,
                    section=section_map.get(media.section_id),
                    question=question_map.get(media.question_id),
                    media_type=media.media_type,
                    title=media.title,
                    url=media.url,
                    file=media.file.name if media.file else "",
                    order_index=media.order_index,
                )
            sync_exam_roster(cloned)
            created_exams.append(cloned)
    return created_exams


def delete_exam(*, exam, educator):
    _owned_exam(exam, educator)
    with transaction.atomic():
        exam.delete()


def set_exam_lock(*, exam, actor, locked):
    _owned_exam(exam, actor)

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        locked_exam.is_manually_locked = locked
        locked_exam.save(update_fields=["is_manually_locked"])

        closed_count = 0
        if locked:
            now = timezone.now()
            in_progress = list(
                Submission.objects.select_for_update()
                .filter(exam=locked_exam, status=SubmissionStatus.IN_PROGRESS)
            )
            for sub in in_progress:
                sub.exam = locked_exam
                close_attempt(sub, now)
            closed_count = len(in_progress)

    return locked_exam, closed_count
