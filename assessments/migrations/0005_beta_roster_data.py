from django.db import migrations, transaction

from assessments.domain.student_ids import normalize_id_number


def canonicalize_student_ids(apps, schema_editor):
    Student = apps.get_model("assessments", "Student")
    Exam = apps.get_model("assessments", "Exam")
    ExamList = apps.get_model("assessments", "ExamList")
    ExamSection = apps.get_model("assessments", "ExamSection")
    Question = apps.get_model("assessments", "Question")

    students = list(Student.objects.all().order_by("pk"))
    planned = []
    seen = set()
    for student in students:
        normalized = normalize_id_number(student.id_number)
        if normalized and normalized in seen:
            normalized = None
        if normalized:
            seen.add(normalized)
        planned.append((student, normalized))

    with transaction.atomic():
        for student, normalized in planned:
            old_id_number = student.id_number
            if normalized is not None or normalized == old_id_number:
                continue
            ExamList.objects.filter(cedula_id=old_id_number).delete()
            student.id_number = None
            student.save(update_fields=["id_number"])

        for student, normalized in planned:
            old_id_number = student.id_number
            if not normalized or normalized == old_id_number:
                continue
            student.id_number = normalized
            student.save(update_fields=["id_number"])
            ExamList.objects.filter(cedula_id=old_id_number).update(
                cedula_id=normalized
            )

        for exam in Exam.objects.all().order_by("pk"):
            section = ExamSection.objects.filter(exam=exam).order_by(
                "order_index", "pk"
            ).first()
            if section is None:
                section = ExamSection.objects.create(
                    exam=exam,
                    title="General",
                    description="",
                    order_index=1,
                )
            Question.objects.filter(exam=exam, section__isnull=True).update(
                section=section
            )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0004_exammedia_examsection_exam_allow_late_submissions_and_more"),
    ]

    operations = [
        migrations.RunPython(canonicalize_student_ids, noop),
    ]
