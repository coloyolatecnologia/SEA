import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from assessments.models import (
    Exam,
    ExamList,
    ExamState,
    Question,
    QuestionType,
    Student,
    StudentAnswer,
    Submission,
    SubmissionStatus,
)


class AttemptFlowTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.educator = get_user_model().objects.create_user(
            email="educator@example.com",
            password="test-password",
            first_name="Edu",
            role="educator",
        )
        self.exam = Exam.objects.create(
            creator=self.educator,
            title="Unit 4 Assessment",
            start_window=now - timedelta(minutes=5),
            end_window=now + timedelta(hours=1),
            duration_minutes=30,
            state=ExamState.DEPLOYED,
            deployed_at=now,
        )
        self.student = Student.objects.create(
            id_number="10001001",
            first_name="Ana",
            last_name="Torres",
            grade="10",
            section="A",
        )
        self.roster_entry = ExamList.objects.create(
            exam=self.exam,
            cedula=self.student,
        )
        self.question = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Explain the water cycle.",
            max_points=Decimal("5.00"),
            correct_answer_payload={"answer": "SECRET_REFERENCE_ANSWER"},
            order_index=1,
        )
        self.entry_url = reverse(
            "assessments:student_entry",
            args=[self.exam.link_token],
        )
        self.take_url = reverse(
            "assessments:student_take",
            args=[self.exam.link_token],
        )
        self.heartbeat_url = reverse(
            "assessments:student_heartbeat",
            args=[self.exam.link_token],
        )
        self.submit_url = reverse(
            "assessments:student_submit",
            args=[self.exam.link_token],
        )
        self.complete_url = reverse(
            "assessments:student_complete",
            args=[self.exam.link_token],
        )

    def start_attempt(self):
        return self.client.post(
            self.entry_url,
            {"cedula": self.student.id_number},
        )

    def test_exam_pages_do_not_link_back_to_staff_dashboards(self):
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<div class="brand">')
        self.assertNotContains(response, '<a class="brand"')
        self.assertContains(response, "Evaluación del estudiante")

        self.client.force_login(self.educator)
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'href="/educator/"')
        self.assertNotContains(response, 'href="/supervision/"')

    def test_gate_does_not_expose_questions_or_answer_key(self):
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.question.prompt_content)
        self.assertNotContains(response, "SECRET_REFERENCE_ANSWER")

    def test_valid_cedula_creates_attempt_and_marks_roster_used(self):
        response = self.start_attempt()
        self.assertRedirects(
            response,
            self.take_url,
            fetch_redirect_response=False,
        )
        submission = Submission.objects.get(
            exam=self.exam,
            student=self.student,
        )
        self.assertEqual(submission.status, SubmissionStatus.IN_PROGRESS)
        self.roster_entry.refresh_from_db()
        self.assertTrue(self.roster_entry.is_used)

    def test_invalid_cedula_does_not_create_attempt(self):
        response = self.client.post(
            self.entry_url,
            {"cedula": "99999999"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no está registrado")
        self.assertFalse(Submission.objects.exists())
        self.roster_entry.refresh_from_db()
        self.assertFalse(self.roster_entry.is_used)
        self.assertNotContains(response, self.question.prompt_content)
        self.assertNotContains(response, "SECRET_REFERENCE_ANSWER")

    def test_used_cedula_is_rejected_in_a_new_session(self):
        self.start_attempt()
        other_client = Client()
        response = other_client.post(
            self.entry_url,
            {"cedula": self.student.id_number},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no está disponible")
        self.assertEqual(Submission.objects.count(), 1)

    def test_existing_submission_blocks_new_attempt_even_if_roster_is_unused(self):
        Submission.objects.create(exam=self.exam, student=self.student)
        response = self.start_attempt()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no está disponible")
        self.assertEqual(Submission.objects.count(), 1)
        self.roster_entry.refresh_from_db()
        self.assertFalse(self.roster_entry.is_used)

    def test_direct_take_without_verified_session_redirects_to_gate(self):
        response = self.client.get(self.take_url)
        self.assertRedirects(
            response,
            self.entry_url,
            fetch_redirect_response=False,
        )

    def test_take_renders_questions_without_answer_key(self):
        self.start_attempt()
        response = self.client.get(self.take_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.question.prompt_content)
        self.assertNotContains(response, "SECRET_REFERENCE_ANSWER")
        self.assertNotContains(response, "correct_answer_payload")

    def test_heartbeat_saves_answer_and_restores_it_on_reload(self):
        self.start_attempt()
        response = self.client.post(
            self.heartbeat_url,
            data=json.dumps(
                {"answers": {str(self.question.pk): "Water evaporates."}}
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        answer = StudentAnswer.objects.get(
            submission__exam=self.exam,
            question=self.question,
        )
        self.assertEqual(
            answer.student_response_payload,
            {"value": "Water evaporates"},
        )
        self.assertIsNotNone(answer.last_saved_at)

        reloaded = self.client.get(self.take_url)
        self.assertContains(reloaded, "Water evaporates")

    def test_submit_marks_attempt_submitted_with_timestamp(self):
        self.start_attempt()
        response = self.client.post(
            self.submit_url,
            data=json.dumps(
                {"answers": {str(self.question.pk): "Final answer."}}
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        submission = Submission.objects.get(
            exam=self.exam,
            student=self.student,
        )
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)
        self.assertIsNotNone(submission.submitted_at)
        answer = StudentAnswer.objects.get(
            submission=submission,
            question=self.question,
        )
        self.assertEqual(
            answer.student_response_payload,
            {"value": "Final answer"},
        )

    def test_heartbeat_after_submission_returns_redirect(self):
        self.start_attempt()
        self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {str(self.question.pk): "respuesta"}}),
            content_type="application/json",
        )
        response = self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["status"],
            SubmissionStatus.SUBMITTED,
        )
        self.assertEqual(response.json()["redirect"], self.complete_url)

    def test_empty_submission_is_rejected(self):
        self.start_attempt()
        response = self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {}}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("al menos una pregunta", response.json()["error"])

    def test_duplicate_submission_is_rejected_by_database(self):
        Submission.objects.create(exam=self.exam, student=self.student)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Submission.objects.create(
                    exam=self.exam,
                    student=self.student,
                )

    def test_inactive_exam_does_not_render_gate_or_questions(self):
        self.exam.end_window = timezone.now() - timedelta(minutes=1)
        self.exam.save(update_fields=["end_window"])
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 410)
        self.assertNotContains(
            response,
            self.question.prompt_content,
            status_code=410,
        )
        self.assertNotContains(
            response,
            "SECRET_REFERENCE_ANSWER",
            status_code=410,
        )
        self.assertFalse(Submission.objects.exists())

    def test_locked_exam_does_not_render_gate_or_questions(self):
        self.exam.is_manually_locked = True
        self.exam.save(update_fields=["is_manually_locked"])
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 410)
        self.assertContains(
            response,
            "El docente ha bloqueado esta evaluación",
            status_code=410,
        )
        self.assertFalse(Submission.objects.exists())

    def test_exam_without_questions_does_not_render_gate(self):
        self.question.delete()
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 410)
        self.assertContains(
            response,
            "todavía no tiene preguntas",
            status_code=410,
        )
        self.assertFalse(Submission.objects.exists())

    def test_expired_attempt_is_closed_on_take(self):
        self.start_attempt()
        two_hours_ago = timezone.now() - timedelta(hours=2)
        Exam.objects.filter(pk=self.exam.pk).update(
            start_window=two_hours_ago,
            deployed_at=two_hours_ago,
        )
        response = self.client.get(self.take_url)
        self.assertRedirects(
            response,
            self.complete_url,
            fetch_redirect_response=False,
        )
        submission = Submission.objects.get(
            exam=self.exam,
            student=self.student,
        )
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)
        self.assertIsNotNone(submission.submitted_at)

    def test_global_synchronized_exam_clock_for_late_entry(self):
        now = timezone.now()
        Exam.objects.filter(pk=self.exam.pk).update(
            duration_minutes=50,
            start_window=now - timedelta(minutes=20),
            deployed_at=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
        )
        self.exam.refresh_from_db()

        student_two = Student.objects.create(
            id_number="10001002",
            first_name="Luis",
            last_name="Pérez",
            grade="10",
            section="A",
        )
        ExamList.objects.create(exam=self.exam, cedula=student_two)

        self.start_attempt()
        resp_one = self.client.get(self.take_url)
        client_two = Client()
        client_two.post(self.entry_url, {"cedula": student_two.id_number})
        resp_two = client_two.get(self.take_url)

        rem_one = resp_one.context["remaining_seconds"]
        rem_two = resp_two.context["remaining_seconds"]
        self.assertAlmostEqual(rem_one, 40 * 60, delta=15)
        self.assertAlmostEqual(rem_two, 40 * 60, delta=15)
        self.assertEqual(resp_one.context["deadline"], resp_two.context["deadline"])

    def test_submitted_cedula_shows_examen_entregado(self):
        self.start_attempt()
        self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {str(self.question.pk): "Respuesta 123"}}),
            content_type="application/json",
        )
        other_client = Client()
        response = other_client.post(
            self.entry_url,
            {"cedula": self.student.id_number},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Examen entregado")

    def test_short_answer_allows_letters_and_numbers_and_strips_specials(self):
        self.start_attempt()
        response = self.client.post(
            self.heartbeat_url,
            data=json.dumps(
                {"answers": {str(self.question.pk): "Fase 1 año 2026 @#$!"}}
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        answer = StudentAnswer.objects.get(
            submission__exam=self.exam,
            question=self.question,
        )
        self.assertEqual(
            answer.student_response_payload,
            {"value": "Fase 1 año 2026"},
        )

    def test_complete_screen_hides_top_header_and_shows_exact_submission_time(self):
        self.start_attempt()
        self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {str(self.question.pk): "Mi respuesta 2026"}}),
            content_type="application/json",
        )
        response = self.client.get(self.complete_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<header class="site-header">')
        self.assertNotContains(response, "Evaluación del estudiante")
        self.assertContains(response, "Hora exacta de entrega")
        self.assertContains(response, "Entregada")

    def test_auto_grading_scores_objective_questions_and_leaves_short_manual(self):
        q_mc = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.MULTIPLE_CHOICE,
            prompt_content="Capital de Venezuela",
            max_points=Decimal("4.00"),
            correct_answer_payload={
                "ui_type": "simple",
                "options": [
                    {"key": "A", "text": "Caracas"},
                    {"key": "B", "text": "Lima"},
                ],
                "answer": "A",
            },
            order_index=2,
        )
        q_tf = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.TRUE_FALSE,
            prompt_content="El agua hierve a 100 C",
            max_points=Decimal("3.00"),
            correct_answer_payload={"ui_type": "truefalse", "answer": "true"},
            order_index=3,
        )
        q_fill = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="La _____ es clave.",
            max_points=Decimal("3.00"),
            correct_answer_payload={
                "ui_type": "fill",
                "options": [
                    {"text": "innovación", "correct": True},
                    {"text": "rutina", "correct": False},
                ],
                "answer": "innovación",
            },
            order_index=4,
        )
        self.start_attempt()
        response = self.client.post(
            self.submit_url,
            data=json.dumps(
                {
                    "answers": {
                        str(self.question.pk): "Evaporación y condensación 100",
                        str(q_mc.pk): "A",
                        str(q_tf.pk): "false",
                        str(q_fill.pk): "innovación",
                    }
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        submission = Submission.objects.get(exam=self.exam, student=self.student)
        # q_mc (+4) + q_fill (+3) = 7.00; q_tf (0); self.question (short_answer -> manual)
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)
        self.assertEqual(submission.final_score, Decimal("7.00"))

        self.client.force_login(self.educator)
        grade_resp = self.client.get(
            reverse("assessments:submission_grade", args=[self.exam.pk, submission.pk])
        )
        self.assertEqual(grade_resp.status_code, 200)
        self.assertContains(grade_resp, "bg-emerald-50/75")
        self.assertContains(grade_resp, "bg-red-50/75")
        self.assertContains(grade_resp, "Calificación manual")

    def test_heartbeat_rejects_invalid_answer_type(self):
        self.start_attempt()
        response = self.client.post(
            self.heartbeat_url,
            data=json.dumps(
                {"answers": {str(self.question.pk): 123}}
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(StudentAnswer.objects.exists())
