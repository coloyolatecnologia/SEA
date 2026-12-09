from datetime import timedelta
from decimal import Decimal

from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assessments.domain.student_ids import (
    format_id_number,
    id_number_matches,
    normalize_id_number,
)
from assessments.models import (
    Exam,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    Question,
    QuestionType,
    Student,
    Submission,
    SubmissionStatus,
    User,
    UserRole,
)
from assessments.use_cases.attempts import close_attempt
from assessments.use_cases.authoring import create_exam
from assessments.use_cases.exceptions import OperationNotAllowed
from assessments.use_cases.grading import grade_submission
from assessments.use_cases.students import save_student


def make_question(prompt="¿La tierra es redonda?"):
    return {
        "question_type": QuestionType.TRUE_FALSE,
        "prompt_content": prompt,
        "max_points": Decimal("1.00"),
        "correct_answer_payload": {"answer": "true"},
    }


class StudentIdTests(TestCase):
    def test_normalizes_and_formats_ids_without_eating_names(self):
        self.assertEqual(normalize_id_number("V-30.184.232"), "30184232")
        self.assertEqual(normalize_id_number("E 1234567"), "1234567")
        self.assertEqual(normalize_id_number("Elena"), "ELENA")
        self.assertTrue(id_number_matches("V-30.184.232", "30184232"))
        self.assertEqual(format_id_number("30184232"), "30.184.232")

    def test_student_save_normalizes_formatted_id(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        student = save_student(
            actor=educator,
            id_number="V-30.184.232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        self.assertEqual(student.id_number, "30184232")
        self.assertEqual(student.id_number_display, "30.184.232")

    def test_changing_roster_id_removes_unused_entries(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        student = Student.objects.create(
            id_number="30184232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        exam = Exam.objects.create(
            creator=educator,
            title="Beta",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(hours=1),
            duration_minutes=30,
        )
        ExamList.objects.create(exam=exam, cedula=student)

        save_student(
            actor=educator,
            student=student,
            id_number="V-30.999.111",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )

        student.refresh_from_db()
        self.assertEqual(student.id_number, "30999111")
        self.assertFalse(ExamList.objects.exists())

    def test_used_roster_id_cannot_be_changed(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        student = Student.objects.create(
            id_number="30184232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        exam = Exam.objects.create(
            creator=educator,
            title="Beta",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(hours=1),
            duration_minutes=30,
        )
        ExamList.objects.create(exam=exam, cedula=student, is_used=True)

        with self.assertRaises(OperationNotAllowed):
            save_student(
                actor=educator,
                student=student,
                id_number="30999111",
                first_name="Frank",
                last_name="Chacón",
                grade="Beta",
                section="A",
            )


class BetaRosterCommandTests(TestCase):
    def test_seed_is_idempotent_and_keeps_existing_ids(self):
        call_command("seed_beta_roster", verbosity=0)
        call_command("seed_beta_roster", verbosity=0)

        self.assertEqual(Student.objects.count(), 4)
        frank = Student.objects.get(first_name="Frank")
        self.assertEqual(frank.id_number, "30184232")
        self.assertEqual(frank.id_number_display, "30.184.232")
        self.assertEqual(frank.grade, "5to Año")
        self.assertEqual(frank.section, "A")
        tyron = Student.objects.get(first_name="Tyron")
        self.assertEqual(tyron.grade, "5to Año")
        self.assertEqual(tyron.section, "A")
        self.assertEqual(
            Student.objects.filter(grade="5to Año", section="A").count(),
            2,
        )
        self.assertEqual(
            Student.objects.filter(grade="5to Año", section="B").count(),
            1,
        )
        self.assertEqual(
            Student.objects.filter(grade="5to Año", section="C").count(),
            1,
        )
        self.assertEqual(
            Student.objects.exclude(first_name="Frank")
            .filter(id_number__isnull=False)
            .count(),
            0,
        )

    def test_seed_can_authorize_frank(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        exam = Exam.objects.create(
            creator=educator,
            title="Beta",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(hours=1),
            duration_minutes=30,
        )
        call_command("seed_beta_roster", exam_id=exam.pk, verbosity=0)
        call_command("seed_beta_roster", exam_id=exam.pk, verbosity=0)

        frank = Student.objects.get(first_name="Frank")
        self.assertEqual(ExamList.objects.filter(exam=exam, cedula=frank).count(), 1)


class EducatorCrudTests(TestCase):
    def setUp(self):
        self.educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        self.exam = create_exam(
            creator=self.educator,
            title="Beta exam",
            start_window=timezone.now() - timedelta(minutes=5),
            end_window=timezone.now() + timedelta(hours=1),
            duration_minutes=30,
            allow_late_submissions=True,
            questions=[make_question()],
        )
        self.client.force_login(self.educator)

    def test_exam_detail_renders_management_ui(self):
        response = self.client.get(
            reverse("assessments:exam_detail", args=[self.exam.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Copiar enlace")
        self.assertContains(response, "Material multimedia")
        self.assertContains(response, "Estudiantes autorizados")
        self.assertContains(response, "Entrega tardía permitida")

    def test_classic_create_form_creates_exam(self):
        call_command("seed_portal_data", verbosity=0)
        create_url = reverse("assessments:exam_create")
        response = self.client.get(create_url, {"classic": 1})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Permitir entrega tardía")

        start = timezone.now() + timedelta(hours=1)
        end = start + timedelta(hours=2)
        response = self.client.post(
            create_url,
            {
                "classic": 1,
                "title": "Nueva evaluación",
                "subject": "Programación",
                "grade": "4to Año",
                "section": "A",
                "start_window": start.strftime("%Y-%m-%dT%H:%M"),
                "end_window": end.strftime("%Y-%m-%dT%H:%M"),
                "duration_minutes": "30",
                "allow_late_submissions": "on",
                "questions-TOTAL_FORMS": "1",
                "questions-INITIAL_FORMS": "0",
                "questions-MIN_NUM_FORMS": "0",
                "questions-MAX_NUM_FORMS": "1000",
                "questions-0-section": "",
                "questions-0-question_type": QuestionType.TRUE_FALSE,
                "questions-0-prompt_content": "¿Preparado?",
                "questions-0-max_points": "1.00",
                "questions-0-options_text": "",
                "questions-0-correct_answer": "Verdadero",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = Exam.objects.get(title="Nueva evaluación")
        self.assertEqual(created.creator, self.educator)
        self.assertEqual(created.subject, "Programación")
        self.assertEqual(created.grade, "4to Año")
        self.assertEqual(created.section, "A")
        self.assertTrue(created.allow_late_submissions)
        self.assertEqual(created.questions.count(), 1)
        self.assertEqual(created.sections.count(), 1)

    def test_edit_page_renders_and_delete_removes_exam(self):
        edit_url = reverse("assessments:exam_edit", args=[self.exam.pk])
        response = self.client.get(edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Editar Evaluación")
        self.assertContains(response, "creator-edit-exam-data")
        self.assertContains(response, self.exam.title)

        response = self.client.post(
            reverse("assessments:exam_delete", args=[self.exam.pk])
        )
        self.assertRedirects(
            response,
            reverse("assessments:educator_dashboard"),
            fetch_redirect_response=False,
        )
        self.assertFalse(Exam.objects.filter(pk=self.exam.pk).exists())

    def test_section_question_and_media_crud_endpoints(self):
        response = self.client.post(
            reverse("assessments:section_create", args=[self.exam.pk]),
            {"title": "Introducción", "description": "Conceptos básicos"},
        )
        self.assertEqual(response.status_code, 302)
        section = ExamSection.objects.get(exam=self.exam, title="Introducción")

        response = self.client.post(
            reverse("assessments:section_update", args=[section.pk]),
            {
                f"section-{section.pk}-section_id": str(section.pk),
                f"section-{section.pk}-title": "Introducción actualizada",
                f"section-{section.pk}-description": "Texto nuevo",
            },
        )
        self.assertEqual(response.status_code, 302)
        section.refresh_from_db()
        self.assertEqual(section.title, "Introducción actualizada")

        response = self.client.post(
            reverse("assessments:question_create", args=[self.exam.pk]),
            {
                "section": str(section.pk),
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": "¿El agua hierve a 100 °C?",
                "max_points": "2.00",
                "options_text": "",
                "correct_answer": "Verdadero",
            },
        )
        self.assertEqual(response.status_code, 302)
        question = Question.objects.get(
            exam=self.exam, prompt_content="¿El agua hierve a 100 °C?"
        )
        self.assertEqual(question.section_id, section.pk)

        response = self.client.post(
            reverse("assessments:question_update", args=[question.pk]),
            {
                f"question-{question.pk}-section": str(section.pk),
                f"question-{question.pk}-question_type": QuestionType.TRUE_FALSE,
                f"question-{question.pk}-prompt_content": "¿El agua hierve a 90 °C?",
                f"question-{question.pk}-max_points": "3.00",
                f"question-{question.pk}-options_text": "",
                f"question-{question.pk}-correct_answer": "Falso",
            },
        )
        self.assertEqual(response.status_code, 302)
        question.refresh_from_db()
        self.assertEqual(question.prompt_content, "¿El agua hierve a 90 °C?")
        self.assertEqual(question.max_points, Decimal("3.00"))

        response = self.client.post(
            reverse("assessments:media_create", args=[self.exam.pk]),
            {
                "section": str(section.pk),
                "question": "",
                "media_type": "document",
                "title": "Guía",
                "url": "https://example.com/guia.pdf",
            },
        )
        self.assertEqual(response.status_code, 302)
        media = ExamMedia.objects.get(exam=self.exam, title="Guía")

        response = self.client.post(
            reverse("assessments:media_update", args=[media.pk]),
            {
                f"media-{media.pk}-media_type": "document",
                f"media-{media.pk}-section": str(section.pk),
                f"media-{media.pk}-question": "",
                f"media-{media.pk}-title": "Guía actualizada",
                f"media-{media.pk}-url": "https://example.com/guia2.pdf",
            },
        )
        self.assertEqual(response.status_code, 302)
        media.refresh_from_db()
        self.assertEqual(media.title, "Guía actualizada")

        detail = self.client.get(
            reverse("assessments:exam_detail", args=[self.exam.pk])
        )
        self.assertContains(detail, "Introducción actualizada")
        self.assertContains(detail, "Guía actualizada")

        self.assertEqual(
            self.client.post(
                reverse("assessments:media_delete", args=[media.pk])
            ).status_code,
            302,
        )
        self.assertEqual(
            self.client.post(
                reverse("assessments:question_delete", args=[question.pk])
            ).status_code,
            302,
        )
        self.assertEqual(
            self.client.post(
                reverse("assessments:section_delete", args=[section.pk])
            ).status_code,
            302,
        )
        self.assertFalse(ExamMedia.objects.filter(pk=media.pk).exists())
        self.assertFalse(Question.objects.filter(pk=question.pk).exists())
        self.assertFalse(ExamSection.objects.filter(pk=section.pk).exists())

    def test_media_create_rejects_disallowed_file_type(self):
        uploaded = SimpleUploadedFile(
            "inseguro.exe",
            b"binary",
            content_type="application/octet-stream",
        )
        response = self.client.post(
            reverse("assessments:media_create", args=[self.exam.pk]),
            {
                "section": "",
                "question": "",
                "media_type": "document",
                "title": "Archivo rechazado",
                "file": uploaded,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ExamMedia.objects.filter(exam=self.exam).exists())

    def test_monitor_api_reports_late_submission(self):
        student = Student.objects.create(
            id_number="30184232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        submission = Submission.objects.create(
            exam=self.exam,
            student=student,
            status=SubmissionStatus.SUBMITTED,
            submitted_at=timezone.now(),
            is_late=True,
            last_activity_at=timezone.now(),
        )
        response = self.client.get(
            reverse("assessments:exam_monitor_api", args=[self.exam.pk])
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["counts"]["submitted"], 1)
        self.assertTrue(payload["submissions"][0]["is_late"])
        self.assertTrue(payload["submissions"][0]["ready_to_grade"])
        self.assertEqual(payload["submissions"][0]["id"], submission.pk)

    def test_roster_view_and_student_save_endpoint(self):
        student = Student.objects.create(
            first_name="Miguel",
            last_name="Nuñez",
            grade="Beta",
            section="B",
        )
        roster_url = reverse("assessments:roster")
        response = self.client.get(
            roster_url, {"grade": "Beta", "section": "B"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Miguel Nuñez")

        response = self.client.post(
            reverse("assessments:student_save"),
            {
                f"student-{student.pk}-student_id": str(student.pk),
                f"student-{student.pk}-id_number": "V-30.184.232",
                f"student-{student.pk}-first_name": "Miguel",
                f"student-{student.pk}-last_name": "Nuñez",
                f"student-{student.pk}-grade": "Beta",
                f"student-{student.pk}-section": "B",
            },
        )
        self.assertEqual(response.status_code, 302)
        student.refresh_from_db()
        self.assertEqual(student.id_number, "30184232")


class LateGradingTests(TestCase):
    def test_late_submission_and_feedback_are_persisted(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        exam = create_exam(
            creator=educator,
            title="Late exam",
            start_window=timezone.now() - timedelta(hours=2),
            end_window=timezone.now() - timedelta(hours=1),
            duration_minutes=120,
            allow_late_submissions=True,
            questions=[make_question()],
        )
        student = Student.objects.create(
            id_number="30184232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        submission = Submission.objects.create(exam=exam, student=student)

        close_attempt(submission)
        graded = grade_submission(
            submission=submission,
            educator=educator,
            score=Decimal("1.00"),
            feedback="Revisa la pregunta 2.",
        )
        self.assertTrue(graded.is_late)
        self.assertEqual(graded.status, SubmissionStatus.GRADED)
        self.assertEqual(graded.feedback, "Revisa la pregunta 2.")


class AdminRegistrationTests(TestCase):
    def test_models_are_registered_in_admin(self):
        for model in (User, Student, Exam, ExamSection, Question, ExamMedia, ExamList, Submission):
            self.assertIn(model, admin.site._registry)


class StudentMediaTests(TestCase):
    def test_take_page_renders_section_and_question_media(self):
        educator = User.objects.create_user(
            email="teacher@example.com",
            password="password123",
            first_name="Edu",
            role=UserRole.EDUCATOR,
        )
        exam = create_exam(
            creator=educator,
            title="Media exam",
            start_window=timezone.now() - timedelta(minutes=5),
            end_window=timezone.now() + timedelta(hours=1),
            duration_minutes=30,
            questions=[make_question("Lee el documento y responde.")],
        )
        Exam.objects.filter(pk=exam.pk).update(state=ExamState.DEPLOYED)
        student = Student.objects.create(
            id_number="30184232",
            first_name="Frank",
            last_name="Chacón",
            grade="Beta",
            section="A",
        )
        ExamList.objects.create(exam=exam, cedula=student)
        question = Question.objects.get(exam=exam)
        ExamMedia.objects.create(
            exam=exam,
            question=question,
            media_type="document",
            title="Documento de apoyo",
            url="https://example.com/apoyo.pdf",
            order_index=1,
        )

        client = self.client_class()
        response = client.post(
            reverse("assessments:student_entry", args=[exam.link_token]),
            {"cedula": student.id_number},
        )
        self.assertRedirects(
            response,
            reverse("assessments:student_take", args=[exam.link_token]),
            fetch_redirect_response=False,
        )
        response = client.get(
            reverse("assessments:student_take", args=[exam.link_token])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Documento de apoyo")
        self.assertContains(response, "Abrir Documento")
