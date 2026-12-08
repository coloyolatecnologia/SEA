from django.db import transaction

from assessments.domain.student_ids import normalize_id_number
from assessments.models import Exam, ExamList, MAX_STUDENTS_PER_SECTION, Student, Submission, UserRole
from assessments.use_cases.exceptions import InvalidExam, OperationNotAllowed


def _can_manage(actor):
    if actor.role not in (UserRole.ADMIN, UserRole.EDUCATOR):
        raise OperationNotAllowed("No puedes administrar el directorio de estudiantes.")


def save_student(*, actor, student=None, id_number="", first_name="", last_name="", grade="", section=""):
    _can_manage(actor)
    normalized_id = normalize_id_number(id_number)
    first_name = (first_name or "").strip()
    last_name = (last_name or "").strip()
    grade = (grade or "").strip()
    section = (section or "").strip()

    if not first_name:
        raise InvalidExam("El nombre del estudiante es obligatorio.")
    if not last_name:
        raise InvalidExam("El apellido del estudiante es obligatorio.")
    if normalized_id:
        taken = Student.objects.filter(id_number=normalized_id)
        if student is not None:
            taken = taken.exclude(pk=student.pk)
        if taken.exists():
            raise InvalidExam("Esa cédula ya está asignada a otro estudiante.")

    if grade and section:
        section_qs = Student.objects.filter(grade=grade, section=section)
        if student is not None:
            section_qs = section_qs.exclude(pk=student.pk)
        if section_qs.count() >= MAX_STUDENTS_PER_SECTION:
            raise InvalidExam(
                f"La sección {grade} {section} ya alcanzó el máximo de {MAX_STUDENTS_PER_SECTION} estudiantes."
            )

    with transaction.atomic():
        target = student or Student()
        if (
            target.pk
            and target.id_number != normalized_id
            and ExamList.objects.filter(cedula=target).exists()
        ):
            if ExamList.objects.filter(cedula=target, is_used=True).exists():
                raise OperationNotAllowed(
                    "No se puede cambiar la cédula de un estudiante que ya fue usada en una evaluación."
                )
            ExamList.objects.filter(cedula=target).delete()
        target.id_number = normalized_id
        target.first_name = first_name
        target.last_name = last_name
        target.grade = grade
        target.section = section
        target.save()
    return target


def delete_student(*, actor, student):
    _can_manage(actor)
    if ExamList.objects.filter(cedula=student).exists():
        raise OperationNotAllowed(
            "El estudiante está en el roster de una evaluación y no se puede eliminar."
        )
    if Submission.objects.filter(student=student).exists():
        raise OperationNotAllowed(
            "El estudiante tiene entregas registradas y no se puede eliminar."
        )
    student.delete()


def assign_roster(*, actor, exam, student):
    _can_manage(actor)
    if not student.id_number:
        raise InvalidExam("Asigna una cédula antes de agregar al estudiante al examen.")
    if exam.grade and exam.section and (student.grade != exam.grade or student.section != exam.section):
        raise InvalidExam(
            f"El estudiante pertenece a {student.grade} {student.section}, pero la evaluación es para {exam.grade} {exam.section}."
        )
    entry, created = ExamList.objects.get_or_create(
        exam=exam,
        cedula=student,
    )
    return entry, created


def remove_roster(*, actor, entry):
    _can_manage(actor)
    if entry.is_used:
        raise OperationNotAllowed(
            "No se puede retirar una cédula que ya fue utilizada."
        )
    entry.delete()
