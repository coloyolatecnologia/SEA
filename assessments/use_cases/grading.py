from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assessments.models import (
    Exam,
    Submission,
    SubmissionStatus,
    UserRole,
)
from assessments.use_cases.exceptions import (
    InvalidGrade,
    OperationNotAllowed,
)


def grade_submission(*, submission, educator, score, feedback=""):
    if educator.role != UserRole.EDUCATOR:
        raise OperationNotAllowed("Solo los docentes pueden calificar entregas.")

    with transaction.atomic():
        locked_submission = Submission.objects.select_for_update().get(
            pk=submission.pk
        )
        exam = Exam.objects.get(pk=locked_submission.exam_id)

        if exam.creator_id != educator.pk:
            raise OperationNotAllowed("No puedes calificar esta entrega.")
        if locked_submission.status == SubmissionStatus.IN_PROGRESS:
            raise InvalidGrade("Esta entrega aún está en curso.")

        total_points = (
            exam.questions.aggregate(total=Sum("max_points"))["total"]
            or Decimal("0")
        )
        if score < 0 or score > total_points:
            raise InvalidGrade(
                f"La calificación debe estar entre 0 y {total_points}."
            )

        locked_submission.status = SubmissionStatus.GRADED
        locked_submission.final_score = score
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
