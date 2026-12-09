from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assessments.domain.question_payloads import (
    choice_is_multi,
    correct_answer_display,
    evaluate_question_answer,
    response_display,
    response_value,
)
from assessments.models import (
    Exam,
    QuestionType,
    StudentAnswer,
    Submission,
    SubmissionStatus,
    UserRole,
)
from assessments.use_cases.exceptions import (
    InvalidGrade,
    OperationNotAllowed,
)


def _question_type_label(question):
    payload = question.correct_answer_payload if isinstance(question.correct_answer_payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()
    if question.question_type == QuestionType.MULTIPLE_CHOICE:
        return "Selección múltiple" if choice_is_multi(payload) else "Selección simple"
    if question.question_type == QuestionType.SHORT_ANSWER and ui_type == "fill":
        return "Rellenar espacios"
    if question.question_type == QuestionType.ESSAY and ui_type == "dragdrop":
        return "Arrastrar y soltar"
    if question.question_type == QuestionType.ESSAY and ui_type == "matching":
        return "Emparejamiento"
    return question.get_question_type_display()


def _parse_saved_manual_score(response_payload, max_points):
    if not isinstance(response_payload, dict) or "manual_score" not in response_payload:
        return None
    raw = response_payload.get("manual_score")
    if raw in (None, ""):
        return None
    try:
        val = Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if val < 0:
        val = Decimal("0.00")
    if max_points is not None and val > max_points:
        val = Decimal(str(max_points))
    return val.quantize(Decimal("0.01"))


def compute_submission_breakdown(submission, *, backfill=True):
    """Compute auto-evaluated points, saved per-question short-answer points, and overall score."""
    questions = sorted(
        submission.exam.questions.all(),
        key=lambda q: (q.order_index, q.pk),
    )
    answers_by_qid = {
        ans.question_id: ans
        for ans in submission.answers.all()
    }

    total_points = Decimal("0.00")
    auto_earned_total = Decimal("0.00")
    auto_max_total = Decimal("0.00")
    manual_earned_total = Decimal("0.00")
    manual_max_total = Decimal("0.00")
    manual_question_count = 0
    ungraded_manual_count = 0
    any_explicit_manual = False

    rows = []
    for index, question in enumerate(questions, start=1):
        max_pts = Decimal(str(question.max_points or 0)).quantize(Decimal("0.01"))
        total_points += max_pts
        answer = answers_by_qid.get(question.pk)
        response_payload = (
            answer.student_response_payload
            if answer is not None and isinstance(answer.student_response_payload, dict)
            else {}
        )
        eval_result = evaluate_question_answer(
            question.question_type,
            question.correct_answer_payload,
            response_payload,
            max_pts,
        )
        disp_response = response_display(
            question.question_type,
            question.correct_answer_payload,
            response_payload,
        )
        has_resp = bool(disp_response or response_value(response_payload))

        saved_manual = None
        if eval_result["auto_graded"]:
            earned = (eval_result["earned_points"] or Decimal("0.00")).quantize(Decimal("0.01"))
            auto_earned_total += earned
            auto_max_total += max_pts
        else:
            manual_question_count += 1
            manual_max_total += max_pts
            saved_manual = _parse_saved_manual_score(response_payload, max_pts)
            if saved_manual is not None:
                any_explicit_manual = True
                manual_earned_total += saved_manual
            else:
                ungraded_manual_count += 1

        rows.append(
            {
                "number": index,
                "question": question,
                "type_display": _question_type_label(question),
                "response": disp_response,
                "has_response": has_resp,
                "correct_answer": correct_answer_display(
                    question.question_type,
                    question.correct_answer_payload,
                ),
                "auto_graded": eval_result["auto_graded"],
                "is_correct": eval_result["is_correct"],
                "earned_points": eval_result["earned_points"],
                "needs_manual": not eval_result["auto_graded"],
                "manual_score": saved_manual,
                "display_manual_score": saved_manual if saved_manual is not None else Decimal("0.00"),
            }
        )

    # Legacy graded submission fallback: if submission was already GRADED with a final_score
    # before per-question manual_score existed, preserve the awarded manual delta proportionally.
    if (
        submission.status == SubmissionStatus.GRADED
        and submission.final_score is not None
        and manual_question_count > 0
        and not any_explicit_manual
    ):
        remaining_manual = max(
            Decimal("0.00"),
            Decimal(str(submission.final_score)) - auto_earned_total,
        )
        manual_earned_total = Decimal("0.00")
        for row in rows:
            if row["needs_manual"]:
                q_max = Decimal(str(row["question"].max_points)).quantize(Decimal("0.01"))
                alloc = min(q_max, remaining_manual).quantize(Decimal("0.01"))
                row["display_manual_score"] = alloc
                manual_earned_total += alloc
                remaining_manual = max(Decimal("0.00"), remaining_manual - alloc)

    computed_total = min(
        total_points,
        max(Decimal("0.00"), (auto_earned_total + manual_earned_total).quantize(Decimal("0.01"))),
    )

    if backfill and submission.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED):
        updates = []
        if submission.final_score is None or (
            submission.status == SubmissionStatus.SUBMITTED and submission.final_score != computed_total
        ):
            submission.final_score = computed_total
            updates.append("final_score")
        if manual_question_count == 0 and submission.status == SubmissionStatus.SUBMITTED and questions:
            submission.status = SubmissionStatus.GRADED
            submission.graded_at = submission.graded_at or timezone.now()
            updates.extend(["status", "graded_at"])
        if updates:
            Submission.objects.filter(pk=submission.pk).update(
                **{field: getattr(submission, field) for field in updates}
            )

    display_final_score = (
        Decimal(str(submission.final_score)).quantize(Decimal("0.01"))
        if (
            submission.status == SubmissionStatus.GRADED
            and submission.final_score is not None
            and not any_explicit_manual
        )
        else computed_total
    )

    return {
        "rows": rows,
        "total_points": total_points,
        "auto_earned_total": auto_earned_total,
        "auto_max_total": auto_max_total,
        "manual_earned_total": manual_earned_total,
        "manual_max_total": manual_max_total,
        "manual_question_count": manual_question_count,
        "ungraded_manual_count": ungraded_manual_count,
        "computed_total_score": display_final_score,
    }


def grade_submission(*, submission, educator, score=None, feedback=None, manual_scores=None):
    if educator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("Solo los docentes pueden calificar entregas.")

    with transaction.atomic():
        locked_submission = Submission.objects.select_for_update().get(
            pk=submission.pk
        )
        exam = Exam.objects.get(pk=locked_submission.exam_id)
        locked_submission.exam = exam

        if exam.creator_id != educator.pk:
            raise OperationNotAllowed("No puedes calificar esta entrega.")
        if locked_submission.status == SubmissionStatus.IN_PROGRESS:
            raise InvalidGrade("Esta entrega aún está en curso.")

        questions = list(exam.questions.all().order_by("order_index", "pk"))
        total_points = (
            sum((Decimal(str(q.max_points or 0)) for q in questions), Decimal("0.00")).quantize(Decimal("0.01"))
        )

        if manual_scores is not None and isinstance(manual_scores, dict):
            existing_answers = {
                ans.question_id: ans
                for ans in StudentAnswer.objects.select_for_update().filter(
                    submission=locked_submission
                )
            }
            for question in questions:
                qid_str = str(question.pk)
                if qid_str not in manual_scores and question.pk not in manual_scores:
                    continue
                raw_pts = manual_scores.get(qid_str, manual_scores.get(question.pk))
                if raw_pts in (None, ""):
                    pts = Decimal("0.00")
                else:
                    try:
                        pts = Decimal(str(raw_pts)).quantize(Decimal("0.01"))
                    except (InvalidOperation, TypeError, ValueError) as exc:
                        raise InvalidGrade("Puntaje manual inválido.") from exc
                q_max = Decimal(str(question.max_points)).quantize(Decimal("0.01"))
                if pts < 0 or pts > q_max:
                    raise InvalidGrade(
                        f"El puntaje de la pregunta debe estar entre 0 y {q_max}."
                    )
                current_ans = existing_answers.get(question.pk)
                if current_ans is not None:
                    payload = (
                        dict(current_ans.student_response_payload)
                        if isinstance(current_ans.student_response_payload, dict)
                        else {}
                    )
                    payload["manual_score"] = str(pts)
                    current_ans.student_response_payload = payload
                    current_ans.save(update_fields=["student_response_payload", "last_saved_at"])
                else:
                    StudentAnswer.objects.create(
                        submission=locked_submission,
                        question=question,
                        student_response_payload={"value": "", "manual_score": str(pts)},
                    )

            breakdown = compute_submission_breakdown(locked_submission, backfill=False)
            final_score = breakdown["computed_total_score"]
        else:
            if score is None:
                breakdown = compute_submission_breakdown(locked_submission, backfill=False)
                final_score = breakdown["computed_total_score"]
            else:
                final_score = Decimal(str(score)).quantize(Decimal("0.01"))

        if final_score < 0 or final_score > total_points:
            raise InvalidGrade(
                f"La calificación debe estar entre 0 y {total_points}."
            )

        locked_submission.status = SubmissionStatus.GRADED
        locked_submission.final_score = final_score
        if feedback is not None:
            locked_submission.feedback = feedback or ""
        locked_submission.graded_at = timezone.now()
        locked_submission.graded_by = educator
        locked_submission.save(
            update_fields=[
                "status",
                "final_score",
                "feedback",
                "graded_at",
                "graded_by",
            ]
        )

    return locked_submission
