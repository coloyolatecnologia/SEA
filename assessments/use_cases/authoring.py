from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from assessments.domain.subjects import SUBJECT_NAMES
from assessments.models import (
    Exam,
    ExamSection,
    ExamState,
    Question,
    QuestionType,
    Subject,
    Submission,
    SubmissionStatus,
    UserRole,
)
from assessments.use_cases.attempts import close_attempt
from assessments.use_cases.exceptions import (
    InvalidExam,
    OperationNotAllowed,
)


def _owned_exam(exam, educator):
    if educator.role != UserRole.EDUCATOR or exam.creator_id != educator.pk:
        raise OperationNotAllowed("No puedes administrar esta evaluación.")
    return exam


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
        max_points = Decimal(question_data.get("max_points"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        if allow_incomplete:
            max_points = Decimal("1.00")
        else:
            raise InvalidExam("Cada pregunta necesita una puntuación válida.") from exc
    if max_points <= 0:
        if allow_incomplete:
            max_points = Decimal("1.00")
        else:
            raise InvalidExam("Cada pregunta necesita una puntuación positiva.")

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
        has_submissions = Submission.objects.filter(exam=locked_exam).exists()
        if questions is not None and has_submissions:
            raise OperationNotAllowed(
                "No se pueden modificar preguntas después de iniciar las entregas."
            )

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
                section = _section_for_question(locked_exam, question_data)
                if section is None:
                    section = ExamSection.objects.create(
                        exam=locked_exam,
                        title="General",
                        order_index=1,
                    )
                question_rows.append(
                    Question(exam=locked_exam, section=section, **fields)
                )
            Question.objects.bulk_create(question_rows)

    return locked_exam


def _validate_exam_for_publish(exam):
    """Ensure an exam has all required fields, valid current-day schedule, questions, enunciates, and options before publishing."""
    if not (exam.title or "").strip():
        raise InvalidExam("El título es obligatorio antes de publicar la evaluación.")
    if exam.duration_minutes <= 0:
        raise InvalidExam("La duración debe ser mayor que cero antes de publicar.")
    if exam.end_window <= exam.start_window:
        raise InvalidExam("La fecha de fin debe ser posterior a la de inicio.")

    now = timezone.now()
    today_local = timezone.localdate()
    start_local_date = timezone.localtime(exam.start_window).date()
    if start_local_date < today_local:
        raise InvalidExam("La fecha de la evaluación no puede ser anterior a hoy.")
    if start_local_date != today_local or exam.start_window > now + timezone.timedelta(minutes=2):
        raise InvalidExam(
            "La fecha u hora programada no coincide con el día y hora actual; la evaluación se mantiene como Borrador."
        )
    if exam.end_window <= now:
        raise InvalidExam("La ventana de la evaluación ya finalizó.")

    questions = list(exam.questions.order_by("order_index", "pk"))
    if not questions:
        raise InvalidExam(
            "Agrega al menos una pregunta antes de publicar la evaluación."
        )

    for idx, question in enumerate(questions, start=1):
        if not (question.prompt_content or "").strip():
            raise InvalidExam(f"La pregunta {idx} no tiene enunciado.")
        if question.max_points is None or question.max_points <= 0:
            raise InvalidExam(f"La pregunta {idx} necesita una puntuación positiva.")

        payload = question.correct_answer_payload or {}
        if question.question_type == QuestionType.MULTIPLE_CHOICE:
            options = [
                str(opt).strip()
                for opt in (payload.get("options") or [])
                if str(opt).strip()
            ]
            if len(options) < 2:
                raise InvalidExam(
                    f"La pregunta {idx} de opción múltiple necesita al menos 2 opciones."
                )
            answer = str(payload.get("answer") or payload.get("correct") or "").strip()
            if not answer:
                raise InvalidExam(
                    f"La pregunta {idx} de opción múltiple necesita una respuesta correcta."
                )
        elif question.question_type == QuestionType.TRUE_FALSE:
            if "answer" not in payload and "correct" not in payload:
                raise InvalidExam(
                    f"La pregunta {idx} de verdadero/falso necesita una respuesta correcta."
                )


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

    created_exams = []
    questions_payload = []
    for q in exam.questions.order_by("order_index", "id"):
        questions_payload.append({
            "question_type": q.question_type,
            "prompt": q.prompt,
            "points": q.points,
            "options": q.options,
            "correct_answer": q.correct_answer,
            "explanation": q.explanation,
        })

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
            _replace_questions(cloned, questions_payload)
            eligible_students = Student.objects.filter(
                grade=norm_grade, section=norm_section, is_archived=False
            ).exclude(id_number__isnull=True).exclude(id_number="")[:36]
            ExamList.objects.bulk_create(
                [ExamList(exam=cloned, cedula=stu) for stu in eligible_students],
                ignore_conflicts=True,
            )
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

    created_exams = []
    questions_payload = []
    for q in exam.questions.order_by("order_index", "id"):
        questions_payload.append({
            "question_type": q.question_type,
            "prompt": q.prompt,
            "points": q.points,
            "options": q.options,
            "correct_answer": q.correct_answer,
            "explanation": q.explanation,
        })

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
            _replace_questions(cloned, questions_payload)
            eligible_students = Student.objects.filter(
                grade=norm_grade, section=norm_section, is_archived=False
            ).exclude(id_number__isnull=True).exclude(id_number="")[:36]
            ExamList.objects.bulk_create(
                [ExamList(exam=cloned, cedula=stu) for stu in eligible_students],
                ignore_conflicts=True,
            )
            created_exams.append(cloned)
    return created_exams
