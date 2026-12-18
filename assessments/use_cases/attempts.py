import json
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from assessments.domain.exam_window import is_exam_active
from assessments.domain.question_payloads import (
    choice_options,
    evaluate_question_answer,
)
from assessments.domain.student_ids import normalize_id_number
from assessments.models import (
    Exam,
    ExamList,
    ExamState,
    QuestionType,
    StudentAnswer,
    Submission,
    SubmissionStatus,
    UserRole,
)
from assessments.use_cases.exceptions import (
    AttemptClosed,
    AttemptNotFound,
    ExamUnavailable,
    InvalidAnswer,
    OperationNotAllowed,
    RosterAccessDenied,
)

SESSION_PREFIX = "assessment_attempt_"
COMPLETED_SESSION_PREFIX = "assessment_completed_"
TEST_SESSION_PREFIX = "assessment_test_attempt_"
MAX_ANSWERS = 1000
MAX_SHORT_ANSWER_LENGTH = 2000
MAX_ESSAY_LENGTH = 20000


def _sanitize_alnum_text(value):
    cleaned = "".join(
        ch for ch in str(value)
        if ch == " "
        or ch.isdigit()
        or (ch.isalpha() and (ch.isascii() or "\u00c0" <= ch <= "\u024f"))
    )
    return " ".join(cleaned.split())


def _sanitize_fill_text(value):
    cleaned = "".join(
        ch for ch in str(value)
        if ch in (" ", "/")
        or ch.isdigit()
        or (ch.isalpha() and (ch.isascii() or "\u00c0" <= ch <= "\u024f"))
    )
    return " ".join(cleaned.split())


def _normalize_answer_value(question, raw_value):
    if raw_value is None:
        return None
    if not isinstance(raw_value, (str, list, tuple, dict)):
        raise InvalidAnswer("Las respuestas deben ser valores de texto o listas.")

    if question.question_type == QuestionType.MULTIPLE_CHOICE:
        if isinstance(raw_value, (list, tuple)):
            values = [v.strip().upper() for v in raw_value if v]
            if not values:
                return None
            allowed_keys = {
                option["key"]
                for option in choice_options(question.correct_answer_payload)
            }
            for value in values:
                if value not in allowed_keys:
                    raise InvalidAnswer("Una de las respuestas seleccionadas no es válida.")
            return values
        else:
            value = raw_value.strip().upper()
            if not value:
                return None
            allowed_keys = {
                option["key"]
                for option in choice_options(question.correct_answer_payload)
            }
            if value not in allowed_keys:
                raise InvalidAnswer("Una de las respuestas seleccionadas no es válida.")
            return value

    if question.question_type == QuestionType.TRUE_FALSE:
        value = str(raw_value).strip().lower()
        if not value:
            return None
        if value not in {"true", "false"}:
            raise InvalidAnswer("Una de las respuestas seleccionadas no es válida.")
        return value

    if question.question_type == QuestionType.SHORT_ANSWER:
        payload = question.correct_answer_payload or {}
        ui_type = str(payload.get("ui_type") or "").strip().lower()
        value = str(raw_value).strip()
        value = _sanitize_fill_text(value) if ui_type == "fill" else _sanitize_alnum_text(value)
        if len(value) > MAX_SHORT_ANSWER_LENGTH:
            raise InvalidAnswer("Una respuesta corta es demasiado larga.")
        return value or None

    payload = question.correct_answer_payload or {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()
    if ui_type in ("dragdrop", "matching"):
        parsed_map = None
        if isinstance(raw_value, dict):
            parsed_map = raw_value
        elif isinstance(raw_value, str):
            text = raw_value.strip()
            if not text:
                return None
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    parsed_map = parsed
            except (TypeError, ValueError):
                parsed_map = None
        if parsed_map is not None:
            clean_map = {
                str(k).strip(): str(v).strip()
                for k, v in parsed_map.items()
                if str(k).strip() and str(v).strip()
            }
            if not clean_map:
                return None
            return json.dumps(clean_map, ensure_ascii=False)

    value = _sanitize_alnum_text(str(raw_value))
    if len(value) > MAX_ESSAY_LENGTH:
        raise InvalidAnswer("Una respuesta de ensayo es demasiado larga.")
    if not value:
        return None
    return value


def attempt_session_key(exam_id):
    return f"{SESSION_PREFIX}{exam_id}"


def completed_attempt_session_key(exam_id):
    return f"{COMPLETED_SESSION_PREFIX}{exam_id}"


def test_attempt_session_key(exam_id):
    return f"{TEST_SESSION_PREFIX}{exam_id}"


def get_session_submission(session, exam, *, include_completed=False):
    submission_id = session.get(attempt_session_key(exam.pk))
    if not submission_id and include_completed:
        submission_id = session.get(completed_attempt_session_key(exam.pk))
    if not submission_id:
        return None

    submission = (
        Submission.objects.select_related("exam", "student")
        .filter(pk=submission_id, exam=exam, is_test=False)
        .first()
    )
    if submission is None:
        session.pop(attempt_session_key(exam.pk), None)
        if include_completed:
            session.pop(completed_attempt_session_key(exam.pk), None)
    return submission


def get_session_test_submission(session, exam, educator):
    submission_id = session.get(test_attempt_session_key(exam.pk))
    if not submission_id:
        return None

    submission = (
        Submission.objects.select_related("exam", "tested_by")
        .filter(
            pk=submission_id,
            exam=exam,
            is_test=True,
            tested_by=educator,
        )
        .first()
    )
    if submission is None:
        session.pop(test_attempt_session_key(exam.pk), None)
    return submission


def start_educator_test_attempt(*, exam, educator, session):
    """Launch an isolated educator dry-run attempt on a closed or time-expired exam."""
    if getattr(educator, "role", None) != UserRole.EDUCATOR:
        raise OperationNotAllowed(
            "Solo los docentes pueden iniciar una prueba de evaluación."
        )

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        if locked_exam.creator_id != educator.pk:
            raise OperationNotAllowed("No tienes permiso para probar esta evaluación.")
        if locked_exam.deleted_at is not None:
            raise ExamUnavailable("Esta evaluación no está disponible.")
        if not locked_exam.can_launch_test_mode:
            raise OperationNotAllowed(
                "El modo prueba solo está disponible para evaluaciones cerradas o con tiempo vencido."
            )
        if not locked_exam.questions.exists():
            raise ExamUnavailable(
                "Esta evaluación todavía no tiene preguntas para probar."
            )

        existing_open = (
            Submission.objects.select_for_update()
            .filter(
                exam=locked_exam,
                is_test=True,
                tested_by=educator,
                status=SubmissionStatus.IN_PROGRESS,
            )
            .order_by("-started_at")
            .first()
        )
        now = timezone.now()
        if existing_open is not None:
            existing_open.exam = locked_exam
            if attempt_is_open(existing_open, now):
                submission = existing_open
            else:
                close_attempt(existing_open, now)
                submission = Submission.objects.create(
                    exam=locked_exam,
                    student=None,
                    is_test=True,
                    tested_by=educator,
                )
        else:
            submission = Submission.objects.create(
                exam=locked_exam,
                student=None,
                is_test=True,
                tested_by=educator,
            )

    session[test_attempt_session_key(locked_exam.pk)] = submission.pk
    return submission


def start_attempt(*, exam, cedula, session):
    cedula = normalize_id_number(cedula) or ""
    if not cedula:
        raise RosterAccessDenied("El número de cédula no está disponible para esta evaluación.")

    with transaction.atomic():
        locked_exam = Exam.objects.select_for_update().get(pk=exam.pk)
        now = timezone.now()

        if locked_exam.deleted_at is not None:
            raise ExamUnavailable("Esta evaluación no está disponible.")

        if locked_exam.state != ExamState.DEPLOYED:
            raise ExamUnavailable(
                "Esta evaluación no ha sido publicada o ya fue cerrada."
            )

        if not is_exam_active(
            start_window=locked_exam.start_window,
            end_window=locked_exam.end_window,
            is_manually_locked=locked_exam.is_manually_locked,
            moment=now,
        ):
            raise ExamUnavailable("Esta evaluación no está disponible en este momento.")

        if now >= exam_global_deadline(locked_exam):
            raise ExamUnavailable("Esta evaluación ha finalizado.")

        if not locked_exam.questions.exists():
            raise ExamUnavailable("Esta evaluación todavía no tiene preguntas.")

        roster_entry = (
            ExamList.objects.select_for_update()
            .select_related("cedula")
            .filter(exam=locked_exam, cedula_id=cedula)
            .first()
        )
        if roster_entry is None:
            raise RosterAccessDenied(
                "El número de cédula no está disponible para esta evaluación."
            )

        existing_submission = Submission.objects.filter(
            exam=locked_exam,
            student=roster_entry.cedula,
            is_test=False,
        ).first()
        if existing_submission is not None:
            if existing_submission.status == SubmissionStatus.IN_PROGRESS and not attempt_is_open(
                existing_submission, now
            ):
                close_attempt(existing_submission, now)
            if existing_submission.status in (
                SubmissionStatus.SUBMITTED,
                SubmissionStatus.GRADED,
            ):
                raise RosterAccessDenied("El examen ya ha sido entregado.")
            raise RosterAccessDenied(
                "El número de cédula no está disponible para esta evaluación."
            )

        if roster_entry.is_used:
            raise RosterAccessDenied("El examen ya ha sido entregado.")

        submission = Submission.objects.create(
            exam=locked_exam,
            student=roster_entry.cedula,
            last_activity_at=now,
        )
        roster_entry.is_used = True
        roster_entry.save(update_fields=["is_used"])

    session.pop(completed_attempt_session_key(locked_exam.pk), None)
    session[attempt_session_key(locked_exam.pk)] = submission.pk
    return submission


def exam_clock_start(exam):
    """Global start timestamp for the synchronized exam clock."""
    if exam.deployed_at is not None:
        if exam.start_window is not None and exam.start_window > exam.deployed_at:
            return exam.start_window
        return exam.deployed_at
    return exam.start_window


def exam_global_deadline(exam):
    """Global deadline derived from deployment/active start time + exam duration."""
    clock_start = exam_clock_start(exam)
    timed_deadline = clock_start + timedelta(minutes=exam.duration_minutes)
    if exam.allow_late_submissions:
        return timed_deadline
    return min(timed_deadline, exam.end_window)


def effective_deadline(submission):
    if submission.is_test:
        duration_minutes = max(1, int(submission.exam.duration_minutes or 1))
        return submission.started_at + timedelta(minutes=duration_minutes)
    return exam_global_deadline(submission.exam)


def seconds_remaining(submission, moment=None):
    moment = moment or timezone.now()
    delta = effective_deadline(submission) - moment
    return max(0, int(delta.total_seconds()))


def attempt_is_open(submission, moment=None):
    if submission.status != SubmissionStatus.IN_PROGRESS:
        return False
    if submission.exam.deleted_at is not None:
        return False
    if not submission.is_test and (
        submission.exam.state != ExamState.DEPLOYED
        or submission.exam.is_manually_locked
    ):
        return False
    moment = moment or timezone.now()
    return moment < effective_deadline(submission)


def _normalize_objective_answer(value):
    return (value or "").strip().lower()


def _auto_grade_submission(submission, moment):
    if not submission.exam.questions.exists():
        return
    from assessments.use_cases.grading import calculate_submission_grade

    result = calculate_submission_grade(
        submission,
        persist=False,
        moment=moment,
        use_snapshot_max_score=False,
    )
    submission.final_score = result["final_grade"]
    submission.raw_earned_points = result["raw_earned"]
    submission.raw_max_points = result["raw_max"]
    submission.target_max_score = result["max_score"]
    if result["manual_question_count"] == 0:
        submission.status = SubmissionStatus.GRADED
        submission.graded_at = moment


def close_attempt(submission, moment=None):
    if submission.status == SubmissionStatus.IN_PROGRESS:
        submitted_at = moment or timezone.now()
        is_late = (
            False
            if submission.is_test
            else bool(
                submission.exam.allow_late_submissions
                and submitted_at > submission.exam.end_window
            )
        )
        submission.status = SubmissionStatus.SUBMITTED
        submission.submitted_at = submitted_at
        submission.is_late = is_late
        submission.last_activity_at = submitted_at
        _auto_grade_submission(submission, submitted_at)
        submission.save(
            update_fields=[
                "status",
                "submitted_at",
                "is_late",
                "last_activity_at",
                "final_score",
                "raw_earned_points",
                "raw_max_points",
                "target_max_score",
                "graded_at",
            ]
        )
    return submission


def ensure_attempt_open_state(submission):
    if submission.status != SubmissionStatus.IN_PROGRESS:
        return False
    if attempt_is_open(submission):
        return True
    close_attempt(submission)
    return False


def close_expired_submissions(*, exam):
    now = timezone.now()
    submissions = Submission.objects.filter(
        exam=exam,
        status=SubmissionStatus.IN_PROGRESS,
    ).select_related("exam")
    closed_count = 0
    for submission in submissions:
        if not attempt_is_open(submission, now):
            close_attempt(submission, now)
            if not submission.is_test:
                closed_count += 1
    return closed_count


def _lock_submission_with_exam(submission_id):
    exam_id = (
        Submission.objects.filter(pk=submission_id)
        .values_list("exam_id", flat=True)
        .first()
    )
    if exam_id is None:
        raise AttemptNotFound("No se pudo encontrar este intento.")

    exam = Exam.objects.select_for_update().get(pk=exam_id)
    submission = (
        Submission.objects.select_for_update()
        .filter(pk=submission_id)
        .first()
    )
    if submission is None:
        raise AttemptNotFound("No se pudo encontrar este intento.")

    submission.exam = exam
    return submission


def _save_answers_locked(*, submission, answers):
    questions = {
        str(question.pk): question
        for question in submission.exam.questions.all()
    }
    existing_answers = {
        answer.question_id: answer
        for answer in submission.answers.all()
    }
    saved_count = 0

    for raw_question_id, raw_value in answers.items():
        question = questions.get(str(raw_question_id))
        if question is None:
            continue

        value = _normalize_answer_value(question, raw_value)
        current_answer = existing_answers.get(question.pk)

        if value is None:
            if current_answer is not None:
                current_answer.delete()
                saved_count += 1
            continue

        payload = {"value": value}
        if current_answer is not None:
            if current_answer.student_response_payload == payload:
                continue
            current_answer.student_response_payload = payload
            current_answer.save(
                update_fields=["student_response_payload", "last_saved_at"]
            )
        else:
            StudentAnswer.objects.create(
                submission=submission,
                question=question,
                student_response_payload=payload,
            )
        saved_count += 1

    return saved_count


def save_answers(*, submission_id, answers):
    if not isinstance(answers, dict):
        raise InvalidAnswer("Las respuestas deben enviarse como un objeto.")
    if len(answers) > MAX_ANSWERS:
        raise InvalidAnswer("Se enviaron demasiadas respuestas.")

    closed = False
    saved_count = 0

    with transaction.atomic():
        submission = _lock_submission_with_exam(submission_id)

        if submission.status != SubmissionStatus.IN_PROGRESS:
            closed = True
        elif not attempt_is_open(submission):
            close_attempt(submission)
            closed = True
        else:
            saved_count = _save_answers_locked(
                submission=submission,
                answers=answers,
            )
            submission.last_activity_at = timezone.now()
            submission.save(update_fields=["last_activity_at"])

    if closed:
        raise AttemptClosed("Este intento está cerrado.")

    return saved_count, submission


def submit_attempt(*, submission_id, answers=None):
    answers = answers or {}
    if not isinstance(answers, dict):
        raise InvalidAnswer("Las respuestas deben enviarse como un objeto.")
    if len(answers) > MAX_ANSWERS:
        raise InvalidAnswer("Se enviaron demasiadas respuestas.")

    with transaction.atomic():
        submission = _lock_submission_with_exam(submission_id)

        if submission.status == SubmissionStatus.IN_PROGRESS:
            if attempt_is_open(submission):
                if answers:
                    _save_answers_locked(
                        submission=submission,
                        answers=answers,
                    )
                if not submission.answers.exists():
                    raise InvalidAnswer(
                        "Debes responder al menos una pregunta antes de enviar la evaluación."
                    )
            close_attempt(submission)

    return submission
