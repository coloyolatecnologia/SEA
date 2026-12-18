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
        "max_points": Decimal("20.00"),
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
        self.assertContains(response, 'data-readonly-preview="true"')
        self.assertContains(response, ">Estudiantes</h3>")
        self.assertNotContains(response, "Nómina de estudiantes")
        self.assertNotContains(response, "autorizados")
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
                "questions-0-max_points": "20.00",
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
        self.assertNotContains(response, "Volver a la evaluación")

        response = self.client.post(
            reverse("assessments:exam_delete", args=[self.exam.pk])
        )
        self.assertRedirects(
            response,
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=monitor",
            fetch_redirect_response=False,
        )
        self.assertFalse(Exam.objects.active().filter(pk=self.exam.pk).exists())
        self.assertTrue(Exam.objects.in_trash().filter(pk=self.exam.pk).exists())

    def test_past_date_is_rejected_on_save_and_schedule_apis(self):
        import json

        call_command("seed_portal_data", verbosity=0)
        yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
        save_url = reverse("assessments:exam_save_api")
        resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Fecha pasada",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": yesterday,
                    "duration": 45,
                    "questions": [{"type": "truefalse", "prompt": "Test", "points": 2, "answer": True}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("anterior a hoy", resp.json().get("error", ""))

        sched_url = reverse("assessments:exam_update_schedule_api", args=[self.exam.pk])
        sched_resp = self.client.post(
            sched_url,
            data=json.dumps(
                {
                    "start_window": f"{yesterday}T09:00",
                    "end_window": f"{yesterday}T10:00",
                    "duration_minutes": 30,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(sched_resp.status_code, 400)
        self.assertIn("anterior a hoy", sched_resp.json().get("error", ""))

    def test_draft_fallbacks_for_missing_enunciado_future_date_and_autosave(self):
        import json

        call_command("seed_portal_data", verbosity=0)
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()
        tomorrow_iso = (timezone.localdate() + timedelta(days=1)).isoformat()

        # 1) Missing enunciado on Guardar y publicar -> saved as Borrador (draft)
        resp_missing = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Sin enunciado",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 40,
                    "max_score": "5,00",
                    "publish": True,
                    "questions": [{"type": "short", "prompt": "", "points": 5}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_missing.status_code, 200)
        body_missing = resp_missing.json()
        self.assertTrue(body_missing["ok"])
        self.assertFalse(body_missing["published"])
        self.assertTrue(body_missing["saved_as_draft"])
        self.assertEqual(Exam.objects.get(pk=body_missing["exam_id"]).state, ExamState.DRAFT)

        # 2) Scheduled future date mismatch on Guardar y publicar -> saved as Borrador
        resp_future = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Fecha futura",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": tomorrow_iso,
                    "duration": 40,
                    "max_score": "5,00",
                    "publish": True,
                    "questions": [{"type": "truefalse", "prompt": "¿Válido?", "points": 5, "answer": True}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_future.status_code, 200)
        body_future = resp_future.json()
        self.assertTrue(body_future["ok"])
        self.assertFalse(body_future["published"])
        self.assertTrue(body_future["saved_as_draft"])
        self.assertEqual(Exam.objects.get(pk=body_future["exam_id"]).state, ExamState.DRAFT)

        # 3) Power/internet drop autosave with blank title/metadata -> preserved as Borrador
        resp_auto = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "",
                    "subject": "",
                    "grade": "",
                    "section": "",
                    "autosave": True,
                    "questions": [{"type": "short", "prompt": "Avance parcial", "points": 3}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_auto.status_code, 200)
        body_auto = resp_auto.json()
        self.assertTrue(body_auto["ok"])
        self.assertTrue(body_auto["autosaved"])
        auto_exam = Exam.objects.get(pk=body_auto["exam_id"])
        self.assertEqual(auto_exam.state, ExamState.DRAFT)
        self.assertTrue(auto_exam.title.startswith("Borrador_temporal_"))
        self.assertTrue(body_auto.get("is_temp_title"))

        # 4) Complete exam scheduled for today with publish=True -> published immediately
        resp_pub = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Publicación hoy",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 40,
                    "max_score": "5,00",
                    "publish": True,
                    "questions": [{"type": "truefalse", "prompt": "¿Listo hoy?", "points": 5, "answer": True}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_pub.status_code, 200)
        body_pub = resp_pub.json()
        self.assertTrue(body_pub["published"])
        self.assertEqual(Exam.objects.get(pk=body_pub["exam_id"]).state, ExamState.DEPLOYED)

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
            feedback="Revisa la pregunta 2",
        )
        self.assertTrue(graded.is_late)
        self.assertEqual(graded.status, SubmissionStatus.GRADED)
        self.assertEqual(graded.feedback, "Revisa la pregunta 2")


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
        self.assertContains(response, "question-media-frame is-pdf")
        self.assertContains(response, "Abrir PDF en nueva pestaña")


class BuilderPopupAndHistoryIsolationTests(TestCase):
    def setUp(self):
        self.educator = User.objects.create_user(
            email="docente.uno@loyola.edu",
            password="password123",
            first_name="Germán",
            last_name="Damas",
            role=UserRole.EDUCATOR,
        )
        self.other_educator = User.objects.create_user(
            email="docente.dos@loyola.edu",
            password="password123",
            first_name="Laura",
            last_name="Rivas",
            role=UserRole.EDUCATOR,
        )
        now = timezone.now()
        self.exam_4a = create_exam(
            creator=self.educator,
            title="Examen Exclusivo 4to A",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            questions=[make_question("Pregunta 4to A")],
        )
        Exam.objects.filter(pk=self.exam_4a.pk).update(
            state=ExamState.DEPLOYED,
            deployed_at=now,
        )
        self.exam_5a = create_exam(
            creator=self.educator,
            title="Examen Exclusivo 5to A",
            grade="5to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            questions=[make_question("Pregunta 5to A")],
        )
        self.exam_4b = create_exam(
            creator=self.educator,
            title="Examen Exclusivo 4to B",
            grade="4to Año",
            section="B",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            questions=[make_question("Pregunta 4to B")],
        )
        self.other_exam_4a = create_exam(
            creator=self.other_educator,
            title="Examen Otro Docente 4to A",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            questions=[make_question("Pregunta ajena")],
        )

    def test_creator_add_menu_uses_new_label_and_viewport_safe_modal(self):
        self.client.force_login(self.educator)
        resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=creator"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Selección del tipo de pregunta")
        self.assertContains(
            resp,
            'id="creator-add-menu-title" class="w-full text-center',
        )
        self.assertNotContains(resp, "Tipo de bloque")
        self.assertContains(resp, 'id="creator-add-menu"')
        self.assertContains(resp, "max-h-[calc(100dvh-2rem)]")
        self.assertNotContains(resp, "bottom-full mb-2 z-30")
        self.assertNotContains(resp, "grading-prev-sub-btn")
        self.assertContains(resp, "loyola-roster-scroll")
        self.assertContains(resp, "portal-nav-arrow")
        self.assertContains(resp, "img/logo-loyola.png")
        self.assertContains(resp, 'id="loyola-page-loader"')
        self.assertContains(resp, "loyola-half-left")
        self.assertContains(resp, "loyola-half-right")
        self.assertNotContains(resp, "loyola-piece-tl")

        login_resp = self.client_class().get(reverse("assessments:login"))
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, "img/logo-loyola.png")
        self.assertContains(login_resp, 'id="loyola-page-loader"')
        self.assertContains(login_resp, "loyola-half-left")
        self.assertContains(login_resp, "loyola-half-right")
        self.assertNotContains(login_resp, "loyola-piece-tl")
        self.assertNotContains(login_resp, ">LG<")

    def test_exam_detail_uses_top_arrows_and_two_column_scrollable_roster(self):
        self.client.force_login(self.educator)
        student = Student.objects.create(
            id_number="30999111",
            first_name="Ana",
            last_name="Bolívar",
            grade="4to Año",
            section="A",
        )
        ExamList.objects.create(exam=self.exam_4a, cedula=student)
        detail_resp = self.client.get(
            reverse("assessments:exam_detail", args=[self.exam_4a.pk])
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertNotContains(detail_resp, "Volver a Evaluaciones")
        self.assertNotContains(detail_resp, "Volver a la evaluación")
        self.assertContains(detail_resp, 'id="portal-nav-back"')
        self.assertContains(detail_resp, 'id="portal-nav-forward"')
        self.assertContains(detail_resp, "portal-nav-arrow")
        self.assertContains(detail_resp, "data-roster-scroll-container")
        self.assertContains(detail_resp, "grid-cols-1 md:grid-cols-2 gap-3")
        self.assertNotContains(detail_resp, "Sin nómina registrada.")

    def test_exam_history_strictly_isolates_year_section_and_educator(self):
        self.client.force_login(self.educator)

        # 1) Dashboard history filtered to 4to Año - Sección A
        resp_4a = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&grade=4to+A%C3%B1o&section=A"
        )
        self.assertEqual(resp_4a.status_code, 200)
        history_4a = resp_4a.context["history_exams"]
        self.assertEqual([e.title for e in history_4a], ["Examen Exclusivo 4to A"])
        self.assertNotIn(self.exam_5a, history_4a)
        self.assertNotIn(self.exam_4b, history_4a)
        self.assertNotIn(self.other_exam_4a, history_4a)

        # 2) Dashboard history filtered to 5to Año - Sección A
        resp_5a = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&grade=5to+A%C3%B1o&section=A"
        )
        self.assertEqual(resp_5a.status_code, 200)
        history_5a = resp_5a.context["history_exams"]
        self.assertEqual([e.title for e in history_5a], ["Examen Exclusivo 5to A"])
        self.assertNotIn(self.exam_4a, history_5a)
        self.assertNotIn(self.exam_4b, history_5a)

        # 3) Classic evaluations view strictly filters by Exam.grade + Exam.section + creator
        classic_5a = self.client.get(
            f"{reverse('assessments:educator_evaluations')}?classic=1&grade=5to+A%C3%B1o&section=A"
        )
        self.assertEqual(classic_5a.status_code, 200)
        self.assertContains(classic_5a, "Examen Exclusivo 5to A")
        self.assertNotContains(classic_5a, "Examen Exclusivo 4to A")
        self.assertNotContains(classic_5a, "Examen Exclusivo 4to B")
        self.assertNotContains(classic_5a, "Examen Otro Docente 4to A")

        # 4) Active exam badge on Home does not leak from 4to Año - A onto 5to Año - A
        home_resp = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(home_resp.status_code, 200)
        sec_map = {
            (sec["grade"], sec["section"]): sec
            for grp in home_resp.context["programming_by_grade"]
            for sec in grp["sections"]
        }
        if ("4to Año", "A") in sec_map and ("5to Año", "A") in sec_map:
            self.assertEqual(sec_map[("4to Año", "A")]["active_exam_count"], 1)
            self.assertEqual(sec_map[("5to Año", "A")]["active_exam_count"], 0)

    def test_monitoring_views_and_apis_support_live_30s_updates_and_clean_lifecycle(self):
        from django.conf import settings

        self.client.force_login(self.educator)

        # Initial exam_detail and dashboard monitor render 30s auto-refresh hooks
        detail_resp = self.client.get(
            reverse("assessments:exam_detail", args=[self.exam_4a.pk])
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, 'data-merged-monitor-roster="true"')
        self.assertNotContains(detail_resp, "data-monitor-updated")
        self.assertContains(detail_resp, reverse("assessments:exam_monitor_api", args=[self.exam_4a.pk]))
        self.assertNotContains(detail_resp, 'data-monitor-count="in_progress"')
        self.assertNotContains(detail_resp, 'data-monitor-count="submitted"')

        dash_resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=monitor"
        )
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, reverse("assessments:educator_monitor_api"))
        self.assertContains(dash_resp, 'id="history-exams-tbody"')
        self.assertNotContains(dash_resp, 'id="monitor-submissions-tbody"')
        self.assertNotContains(dash_resp, "Actividad y entregas")
        self.assertNotContains(dash_resp, 'data-dashboard-monitor-count="in_progress"')
        self.assertNotContains(dash_resp, 'data-dashboard-monitor-count="submitted"')

        # Student starts attempt -> both monitor APIs immediately reflect newly started exam
        student = Student.objects.create(
            id_number="30888777",
            first_name="Carlos",
            last_name="Pérez",
            grade="4to Año",
            section="A",
        )
        ExamList.objects.create(exam=self.exam_4a, cedula=student)
        sub = Submission.objects.create(
            exam=self.exam_4a,
            student=student,
            status=SubmissionStatus.IN_PROGRESS,
            last_activity_at=timezone.now(),
        )

        exam_api_url = reverse("assessments:exam_monitor_api", args=[self.exam_4a.pk])
        dash_api_url = reverse("assessments:educator_monitor_api")

        r1 = self.client.get(exam_api_url)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1["Cache-Control"], "no-store")
        d1 = r1.json()
        self.assertEqual(d1["counts"]["in_progress"], 1)
        self.assertEqual(d1["counts"]["submitted"], 0)
        self.assertEqual(d1["counts"]["roster"], 1)
        self.assertEqual(len(d1["submissions"]), 1)
        self.assertEqual(d1["submissions"][0]["id"], sub.pk)

        dr1 = self.client.get(dash_api_url, {"grade": "4to Año", "section": "A"})
        self.assertEqual(dr1.status_code, 200)
        self.assertEqual(dr1["Cache-Control"], "no-store")
        dd1 = dr1.json()
        self.assertEqual(dd1["counts"]["in_progress"], 1)
        self.assertEqual(dd1["counts"]["submitted"], 0)
        self.assertEqual(dd1["submissions"][0]["status"], SubmissionStatus.IN_PROGRESS)

        # Student submits exam -> both monitor APIs immediately reflect updated counts & status
        sub.status = SubmissionStatus.SUBMITTED
        sub.submitted_at = timezone.now()
        sub.save(update_fields=["status", "submitted_at"])

        r2 = self.client.get(exam_api_url)
        d2 = r2.json()
        self.assertEqual(d2["counts"]["in_progress"], 0)
        self.assertEqual(d2["counts"]["submitted"], 1)
        self.assertTrue(d2["submissions"][0]["ready_to_grade"])

        dr2 = self.client.get(dash_api_url, {"grade": "4to Año", "section": "A"})
        dd2 = dr2.json()
        self.assertEqual(dd2["counts"]["in_progress"], 0)
        self.assertEqual(dd2["counts"]["submitted"], 1)
        self.assertEqual(dd2["submissions"][0]["status"], SubmissionStatus.SUBMITTED)

        # Other section filter excludes 4to A submission
        dr_other = self.client.get(dash_api_url, {"grade": "5to Año", "section": "A"})
        self.assertEqual(dr_other.json()["counts"]["submitted"], 0)
        self.assertEqual(dr_other.json()["submissions"], [])

        # Verify 30000 ms polling interval and lifecycle cleanup hooks in JS assets
        eval_js = (settings.BASE_DIR / "static" / "js" / "educator_evaluations.js").read_text(encoding="utf-8")
        portal_js = (settings.BASE_DIR / "static" / "js" / "educator_portal.js").read_text(encoding="utf-8")
        self.assertIn("MONITOR_POLL_INTERVAL_MS = 30000", eval_js)
        self.assertNotIn("setInterval(loadMonitor, 5000)", eval_js)
        self.assertIn("stopMonitorPolling", eval_js)
        self.assertIn("window.clearInterval", eval_js)
        self.assertIn("pagehide", eval_js)
        self.assertIn("beforeunload", eval_js)
        self.assertIn("DASHBOARD_MONITOR_POLL_MS = 30000", portal_js)
        self.assertIn("stopDashboardMonitorPolling", portal_js)
        self.assertIn("window.clearInterval", portal_js)
        self.assertIn("pagehide", portal_js)
        self.assertIn("beforeunload", portal_js)

