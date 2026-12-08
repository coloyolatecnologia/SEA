from django.test import TestCase

from assessments.forms import CedulaForm, StudentForm
from assessments.models import Student


class StudentCedulaValidationTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(
            id_number="12345678",
            first_name="Ana",
            last_name="Torres",
            grade="4to Año",
            section="A",
        )

    def test_entry_accepts_seven_or_eight_digits(self):
        self.assertTrue(CedulaForm({"cedula": "12345678"}).is_valid())

    def test_entry_rejects_short_legacy_format(self):
        form = CedulaForm({"cedula": "4001"})
        self.assertFalse(form.is_valid())
        self.assertIn("cedula", form.errors)

    def test_new_student_rejects_short_cedula(self):
        form = StudentForm(
            {
                "id_number": "4001",
                "first_name": "Ana",
                "last_name": "Torres",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("id_number", form.errors)

    def test_new_student_accepts_eight_digit_cedula(self):
        form = StudentForm(
            {
                "id_number": "12345679",
                "first_name": "Luis",
                "last_name": "Mendoza",
            }
        )
        self.assertTrue(form.is_valid())


class SectionCapacityTests(TestCase):
    def test_student_model_enforces_36_per_section_for_any_grade(self):
        from django.core.exceptions import ValidationError
        from assessments.models import MAX_STUDENTS_PER_SECTION, Student

        for i in range(MAX_STUDENTS_PER_SECTION):
            Student.objects.create(
                id_number=f"31000{i:03d}",
                first_name=f"Student{i}",
                last_name="Test",
                grade="6to Grado",
                section="A",
            )

        with self.assertRaises(ValidationError):
            Student.objects.create(
                id_number="31000999",
                first_name="Extra",
                last_name="Student",
                grade="6to Grado",
                section="A",
            )

    def test_save_student_use_case_rejects_37th_student(self):
        from assessments.models import MAX_STUDENTS_PER_SECTION, Student, User, UserRole
        from assessments.use_cases.exceptions import InvalidExam
        from assessments.use_cases.students import save_student

        educator = User.objects.create_user(
            email="edu_cap@example.com",
            password="pass",
            role=UserRole.EDUCATOR,
        )
        for i in range(MAX_STUDENTS_PER_SECTION):
            Student.objects.create(
                id_number=f"32000{i:03d}",
                first_name=f"Student{i}",
                last_name="Test",
                grade="6to Grado",
                section="B",
            )

        with self.assertRaises(InvalidExam):
            save_student(
                actor=educator,
                id_number="32000999",
                first_name="Extra",
                last_name="Student",
                grade="6to Grado",
                section="B",
            )

    def test_seed_section_students_is_idempotent_at_36(self):
        from django.core.management import call_command
        from assessments.models import MAX_STUDENTS_PER_SECTION, Student

        call_command("seed_section_students")
        self.assertEqual(
            Student.objects.filter(grade="6to Grado", section="A").count(),
            MAX_STUDENTS_PER_SECTION,
        )
        call_command("seed_section_students")
        self.assertEqual(
            Student.objects.filter(grade="6to Grado", section="A").count(),
            MAX_STUDENTS_PER_SECTION,
        )
