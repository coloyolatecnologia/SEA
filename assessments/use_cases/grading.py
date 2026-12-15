import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assessments.domain.question_payloads import (
    _normalize_compare_text,
    choice_is_multi,
    correct_answer_display,
    evaluate_question_answer,
    is_manual_grading_question,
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


_FILL_BLANK_RE = re.compile(r"(?:\[\s*_{2,}\s*\]|_{2,})")
_STRICT_MANUAL_SCORE_RE = re.compile(r"^\d{1,3}(?:[.,]\d{1,2})?$")
MIN_QUESTION_POINTS = Decimal("0.10")
MIN_AWARDED_QUESTION_SCORE = Decimal("0.10")
DEFAULT_MAX_SCORE = Decimal("20.00")
MAX_EXAM_POINTS = DEFAULT_MAX_SCORE
MAX_TARGET_SCORE = Decimal("999.99")
MAX_QUESTION_WEIGHT = Decimal("999.99")
GRADING_NOTE_INVALID_ERROR = (
    "La nota solo permite letras (incluyendo tildes y ñ), números, espacios, "
    "guion bajo (_) y coma (,)."
)


def is_valid_grading_note(text):
    value = str(text or "")
    if not value:
        return True
    return all(
        ch.isalpha() or ("0" <= ch <= "9") or ch in (" ", "\n", "\r", "\t", "_", ",")
        for ch in value
    )


def validate_grading_note(text):
    cleaned = str(text if text is not None else "")
    if not is_valid_grading_note(cleaned):
        raise InvalidGrade(GRADING_NOTE_INVALID_ERROR)
    return cleaned


def _parse_strict_score_input(raw_value, *, allow_three_int_digits=True):
    text = str(raw_value if raw_value is not None else "").strip()
    if not text:
        return Decimal("0.00")
    if "_" in text or "-" in text or "+" in text:
        raise InvalidGrade(
            "El puntaje solo admite números y coma decimal (máx. 3 enteros y 2 decimales)."
        )
    pattern = (
        _STRICT_MANUAL_SCORE_RE
        if allow_three_int_digits
        else re.compile(r"^\d{1,2}(?:[.,]\d{1,2})?$")
    )
    if not pattern.match(text):
        raise InvalidGrade(
            "El puntaje solo admite hasta 3 dígitos enteros y 2 decimales (ej. 5,00)."
        )
    try:
        return Decimal(text.replace(",", ".")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidGrade("Puntaje manual inválido.") from exc


def format_spanish_score(value):
    dec = Decimal(str(value if value is not None else "0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return f"{dec:.2f}".replace(".", ",")


def calculate_proportional_grade(raw_earned, raw_max, max_score=DEFAULT_MAX_SCORE):
    """Proportional Normalization Scoring Engine: (raw_earned / raw_max) * max_score with exact Decimal ROUND_HALF_UP."""
    raw_max_dec = Decimal(str(raw_max if raw_max is not None else "0.00"))
    if raw_max_dec <= Decimal("0.00"):
        return Decimal("0.00")
    raw_earned_dec = Decimal(str(raw_earned if raw_earned is not None else "0.00"))
    if raw_earned_dec < Decimal("0.00"):
        raw_earned_dec = Decimal("0.00")
    if raw_earned_dec > raw_max_dec:
        raw_earned_dec = raw_max_dec
    target_max_dec = Decimal(
        str(max_score if max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if target_max_dec <= Decimal("0.00"):
        return Decimal("0.00")
    if raw_max_dec == target_max_dec:
        return raw_earned_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    normalized = (raw_earned_dec * target_max_dec) / raw_max_dec
    return normalized.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _split_fill_answer_pieces(clean_answer, blank_count, correct_payload=None):
    if not clean_answer or blank_count <= 0:
        return []
    if blank_count == 1:
        return [clean_answer]

    slash_parts = [piece.strip() for piece in re.split(r"\s*/\s*", clean_answer) if piece.strip()]
    if len(slash_parts) == blank_count:
        return slash_parts

    if isinstance(correct_payload, dict):
        norm_answer = _normalize_compare_text(clean_answer)
        candidates = []
        raw_ans = str(correct_payload.get("answer") or "").strip()
        if raw_ans:
            candidates.append(raw_ans)
        for opt in (correct_payload.get("options") or []):
            opt_text = (
                str(opt.get("text") or "").strip()
                if isinstance(opt, dict)
                else str(opt or "").strip()
            )
            if opt_text:
                candidates.append(opt_text)
        for cand in candidates:
            if norm_answer and _normalize_compare_text(cand) == norm_answer:
                cand_parts = [p.strip() for p in re.split(r"\s*/\s*", cand) if p.strip()]
                if len(cand_parts) == blank_count:
                    return cand_parts

    words = [tok.strip() for tok in clean_answer.split() if tok.strip()]
    if len(words) == blank_count:
        return words

    return slash_parts


def build_fill_blank_prompt_segments(
    prompt_content, answer_text, *, has_response=False, correct_payload=None
):
    """Split a fill-in-the-blank prompt on blank markers and embed student answers inline."""
    raw_prompt = str(prompt_content or "").strip()
    clean_answer = str(answer_text or "").strip() if has_response else ""
    parts = _FILL_BLANK_RE.split(raw_prompt)
    has_explicit_blanks = len(parts) > 1
    if not has_explicit_blanks:
        parts = [f"{raw_prompt} " if raw_prompt else "", ""]
    blank_count = max(0, len(parts) - 1)
    answer_pieces = _split_fill_answer_pieces(
        clean_answer, blank_count, correct_payload=correct_payload
    )

    segments = []
    for idx, part in enumerate(parts):
        if part:
            segments.append({"kind": "text", "value": part})
        if idx < blank_count:
            if blank_count > 1 and len(answer_pieces) == blank_count:
                piece = answer_pieces[idx]
            elif idx == 0 and clean_answer:
                piece = clean_answer
            else:
                piece = ""
            segments.append(
                {
                    "kind": "blank",
                    "value": piece if piece else "Sin respuesta",
                    "filled": bool(piece),
                }
            )
    return segments


def _is_fill_blank_question(question):
    payload = question.correct_answer_payload if isinstance(question.correct_answer_payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()
    return question.question_type == QuestionType.SHORT_ANSWER and ui_type == "fill"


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


def calculate_submission_grade(
    submission, *, persist=False, moment=None, use_snapshot_max_score=True
):
    """Authoritative Proportional Normalization Scoring Engine for any submission.

    Computes raw_earned (auto + manual), raw_max (sum of question weights),
    and final_grade = (raw_earned / raw_max) * max_score using exact Decimal ROUND_HALF_UP.
    Preserves snapshotted target_max_score for historical graded submissions.
    """
    questions = sorted(
        submission.exam.questions.all(),
        key=lambda q: (q.order_index, q.pk),
    )
    answers_by_qid = {
        ans.question_id: ans
        for ans in submission.answers.all()
    }

    if use_snapshot_max_score and getattr(submission, "target_max_score", None) is not None:
        target_max_score = Decimal(str(submission.target_max_score)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        exam_max = getattr(submission.exam, "max_score", None)
        target_max_score = Decimal(
            str(exam_max if exam_max is not None else DEFAULT_MAX_SCORE)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    raw_max = Decimal("0.00")
    auto_earned_total = Decimal("0.00")
    auto_max_total = Decimal("0.00")
    manual_earned_total = Decimal("0.00")
    manual_max_total = Decimal("0.00")
    manual_question_count = 0
    ungraded_manual_count = 0
    any_explicit_manual = False

    rows = []
    for index, question in enumerate(questions, start=1):
        max_pts = Decimal(str(question.max_points or 0)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        raw_max += max_pts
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
        earned_auto = None
        if eval_result["auto_graded"]:
            earned_auto = (
                eval_result["earned_points"] or Decimal("0.00")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            auto_earned_total += earned_auto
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

        is_fill_blank = _is_fill_blank_question(question)
        fill_segments = (
            build_fill_blank_prompt_segments(
                question.prompt_content,
                disp_response,
                has_response=has_resp,
                correct_payload=question.correct_answer_payload,
            )
            if is_fill_blank
            else []
        )

        display_manual = saved_manual if saved_manual is not None else Decimal("0.00")
        rows.append(
            {
                "number": index,
                "question": question,
                "type_display": _question_type_label(question),
                "is_fill_blank": is_fill_blank,
                "fill_segments": fill_segments,
                "response": disp_response,
                "has_response": has_resp,
                "correct_answer": correct_answer_display(
                    question.question_type,
                    question.correct_answer_payload,
                ),
                "auto_graded": eval_result["auto_graded"],
                "is_correct": eval_result["is_correct"],
                "max_points": max_pts,
                "max_points_es": format_spanish_score(max_pts),
                "earned_points": earned_auto,
                "earned_points_es": format_spanish_score(
                    earned_auto if earned_auto is not None else display_manual
                ),
                "needs_manual": not eval_result["auto_graded"],
                "manual_score": saved_manual,
                "display_manual_score": display_manual,
                "display_manual_score_es": format_spanish_score(display_manual),
            }
        )

    is_legacy_direct_graded = (
        submission.status == SubmissionStatus.GRADED
        and submission.final_score is not None
        and manual_question_count > 0
        and not any_explicit_manual
    )
    if is_legacy_direct_graded:
        if getattr(submission, "raw_earned_points", None) is not None:
            est_raw_total = Decimal(str(submission.raw_earned_points)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        elif target_max_score > Decimal("0.00") and raw_max > Decimal("0.00"):
            est_raw_total = (
                (Decimal(str(submission.final_score)) * raw_max) / target_max_score
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            est_raw_total = Decimal("0.00")
        remaining_manual = max(Decimal("0.00"), est_raw_total - auto_earned_total)
        manual_earned_total = Decimal("0.00")
        for row in rows:
            if row["needs_manual"]:
                q_max = row["max_points"]
                alloc = min(q_max, remaining_manual).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                row["display_manual_score"] = alloc
                row["display_manual_score_es"] = format_spanish_score(alloc)
                row["earned_points_es"] = format_spanish_score(alloc)
                manual_earned_total += alloc
                remaining_manual = max(Decimal("0.00"), remaining_manual - alloc)

    raw_earned = (auto_earned_total + manual_earned_total).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    computed_final = calculate_proportional_grade(raw_earned, raw_max, target_max_score)
    display_final_score = (
        min(
            target_max_score,
            Decimal(str(submission.final_score)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
        )
        if is_legacy_direct_graded
        else computed_final
    )

    if persist and submission.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED):
        updates = []
        if submission.final_score is None or (
            submission.status == SubmissionStatus.SUBMITTED
            and submission.final_score != display_final_score
        ):
            submission.final_score = display_final_score
            updates.append("final_score")
        if submission.raw_earned_points is None or (
            submission.status == SubmissionStatus.SUBMITTED
            and submission.raw_earned_points != raw_earned
        ):
            submission.raw_earned_points = raw_earned
            updates.append("raw_earned_points")
        if submission.raw_max_points is None or (
            submission.status == SubmissionStatus.SUBMITTED
            and submission.raw_max_points != raw_max
        ):
            submission.raw_max_points = raw_max
            updates.append("raw_max_points")
        if submission.target_max_score is None:
            submission.target_max_score = target_max_score
            updates.append("target_max_score")
        if manual_question_count == 0 and submission.status == SubmissionStatus.SUBMITTED and questions:
            submission.status = SubmissionStatus.GRADED
            submission.graded_at = submission.graded_at or moment or timezone.now()
            updates.extend(["status", "graded_at"])
        if updates:
            Submission.objects.filter(pk=submission.pk).update(
                **{field: getattr(submission, field) for field in updates}
            )

    auto_question_count = sum(1 for row in rows if row["auto_graded"])

    return {
        "rows": rows,
        "raw_earned": raw_earned,
        "raw_earned_es": format_spanish_score(raw_earned),
        "raw_max": raw_max,
        "raw_max_es": format_spanish_score(raw_max),
        "max_score": target_max_score,
        "max_score_es": format_spanish_score(target_max_score),
        "final_grade": display_final_score,
        "final_grade_es": format_spanish_score(display_final_score),
        "total_points": raw_max,
        "effective_max_points": target_max_score,
        "effective_max_points_es": format_spanish_score(target_max_score),
        "scale_max_points": target_max_score,
        "auto_earned_total": auto_earned_total,
        "auto_max_total": auto_max_total,
        "auto_question_count": auto_question_count,
        "manual_earned_total": manual_earned_total,
        "manual_max_total": manual_max_total,
        "manual_question_count": manual_question_count,
        "ungraded_manual_count": ungraded_manual_count,
        "computed_total_score": display_final_score,
    }


def compute_submission_breakdown(submission, *, backfill=True):
    """Compute auto-evaluated points, saved per-question manual points, and proportionally normalized final grade."""
    return calculate_submission_grade(
        submission,
        persist=backfill,
        use_snapshot_max_score=True,
    )


def grade_submission(*, submission, educator, score=None, feedback=None, manual_scores=None):
    if educator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("Solo los docentes pueden calificar entregas.")

    cleaned_feedback = None
    if feedback is not None:
        cleaned_feedback = validate_grading_note(feedback)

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
        raw_max_total = sum(
            (Decimal(str(q.max_points or 0)) for q in questions), Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not questions or raw_max_total < MIN_QUESTION_POINTS:
            raise InvalidGrade(
                "No se puede calificar una evaluación con 0 puntos totales (mínimo 0,10 puntos)."
            )
        for question in questions:
            if (
                question.max_points is None
                or Decimal(str(question.max_points)) < MIN_QUESTION_POINTS
            ):
                raise InvalidGrade(
                    "No se puede calificar porque una o más preguntas tienen menos de 0,10 puntos."
                )

        pre_breakdown = calculate_submission_grade(
            locked_submission, persist=False, use_snapshot_max_score=True
        )
        target_max_score = pre_breakdown["max_score"]
        auto_earned_total = pre_breakdown["auto_earned_total"]
        auto_question_count = pre_breakdown["auto_question_count"]
        manual_question_count = pre_breakdown["manual_question_count"]
        manual_max_total = pre_breakdown["manual_max_total"]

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
                if not is_manual_grading_question(
                    question.question_type, question.correct_answer_payload
                ):
                    raise InvalidGrade(
                        "Las preguntas de calificación automática están bloqueadas y no admiten modificación manual."
                    )
                raw_pts = manual_scores.get(qid_str, manual_scores.get(question.pk))
                if raw_pts is None or str(raw_pts).strip() == "":
                    raise InvalidGrade(
                        "No se puede guardar la calificación con 0 o campo vacío en una pregunta. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20)."
                    )
                pts = _parse_strict_score_input(raw_pts, allow_three_int_digits=True)
                q_max = Decimal(str(question.max_points)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if pts < MIN_AWARDED_QUESTION_SCORE:
                    raise InvalidGrade(
                        f"No se puede guardar la calificación con 0 o 0,00 en una pregunta. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20) hasta {format_spanish_score(q_max)}."
                    )
                if pts > q_max:
                    raise InvalidGrade(
                        f"El puntaje de la pregunta no puede superar su máximo de {format_spanish_score(q_max)} puntos."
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
                    current_ans.save(
                        update_fields=["student_response_payload", "last_saved_at"]
                    )
                else:
                    StudentAnswer.objects.create(
                        submission=locked_submission,
                        question=question,
                        student_response_payload={"value": "", "manual_score": str(pts)},
                    )

            breakdown = calculate_submission_grade(
                locked_submission, persist=False, use_snapshot_max_score=True
            )
            for row in breakdown["rows"]:
                if row["needs_manual"]:
                    assigned = row["manual_score"]
                    if assigned is None or assigned < MIN_AWARDED_QUESTION_SCORE:
                        raise InvalidGrade(
                            "No se puede guardar la calificación porque una o más preguntas tienen 0 o 0,00. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20)."
                        )
            final_score = breakdown["final_grade"]
            raw_earned_points = breakdown["raw_earned"]
            raw_max_points = breakdown["raw_max"]
        else:
            raw_max_points = pre_breakdown["raw_max"]
            if manual_question_count == 0:
                # 100% auto-graded exam: lock final score strictly to proportionally normalized auto total
                final_score = pre_breakdown["final_grade"]
                raw_earned_points = pre_breakdown["raw_earned"]
            elif score is None:
                final_score = pre_breakdown["final_grade"]
                raw_earned_points = pre_breakdown["raw_earned"]
            else:
                final_score = _parse_strict_score_input(
                    score, allow_three_int_digits=True
                )
                if auto_question_count > 0:
                    min_achievable = calculate_proportional_grade(
                        auto_earned_total, raw_max_points, target_max_score
                    )
                    max_achievable = calculate_proportional_grade(
                        auto_earned_total + manual_max_total,
                        raw_max_points,
                        target_max_score,
                    )
                    if final_score < min_achievable:
                        raise InvalidGrade(
                            f"La calificación no puede ser menor al puntaje auto-calificado ({format_spanish_score(min_achievable)} pts)."
                        )
                    if final_score > max_achievable:
                        raise InvalidGrade(
                            f"La calificación no puede superar el máximo alcanzable ({format_spanish_score(max_achievable)} pts)."
                        )
                if target_max_score > Decimal("0.00") and raw_max_points > Decimal("0.00"):
                    raw_earned_points = min(
                        raw_max_points,
                        max(
                            Decimal("0.00"),
                            ((final_score * raw_max_points) / target_max_score).quantize(
                                Decimal("0.01"), rounding=ROUND_HALF_UP
                            ),
                        ),
                    )
                else:
                    raw_earned_points = Decimal("0.00")

        if manual_question_count > 0 and final_score < MIN_AWARDED_QUESTION_SCORE:
            raise InvalidGrade(
                "No se puede guardar una calificación con 0 o 0,00. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20)."
            )
        if final_score > target_max_score:
            raise InvalidGrade(
                f"La calificación no puede superar {format_spanish_score(target_max_score)}."
            )

        locked_submission.status = SubmissionStatus.GRADED
        locked_submission.final_score = final_score
        locked_submission.raw_earned_points = raw_earned_points
        locked_submission.raw_max_points = raw_max_points
        locked_submission.target_max_score = target_max_score
        if cleaned_feedback is not None:
            locked_submission.feedback = cleaned_feedback
        locked_submission.graded_at = timezone.now()
        locked_submission.graded_by = educator
        locked_submission.save(
            update_fields=[
                "status",
                "final_score",
                "raw_earned_points",
                "raw_max_points",
                "target_max_score",
                "feedback",
                "graded_at",
                "graded_by",
            ]
        )

    return locked_submission
