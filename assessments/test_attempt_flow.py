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
        self.assertNotContains(response, '<header class="site-header">')
        self.assertNotContains(response, '<a class="brand"')
        self.assertNotContains(response, "Evaluación del estudiante")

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

    def test_entry_hides_apertura_cierre_and_centers_lead_copy(self):
        response = self.client.get(self.entry_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        self.assertNotIn(">Apertura<", html)
        self.assertNotIn(">Cierre<", html)
        self.assertIn("Duración", html)
        self.assertIn("exam-intro-header", html)
        self.assertIn("exam-intro-lead", html)
        self.assertIn(
            "Lee atentamente los detalles. Tu intento comienza cuando ingreses tu cédula.",
            html,
        )

    def test_submitted_cedula_keeps_link_accessible_and_shows_already_submitted_message(self):
        self.start_attempt()
        self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {str(self.question.pk): "Respuesta 123"}}),
            content_type="application/json",
        )
        # Re-opening exam link on a shared PC stays accessible (200) for subsequent students,
        # while entry.html enforces the per-tab post-submit return guard (examCompletedTab).
        reopen_same = self.client.get(self.entry_url)
        self.assertEqual(reopen_same.status_code, 200)
        self.assertContains(reopen_same, "examCompletedTab:")

        # Re-entering already-submitted cédula in SAME session shows exact message
        dup_same = self.client.post(
            self.entry_url,
            {"cedula": self.student.id_number},
        )
        self.assertEqual(dup_same.status_code, 200)
        self.assertContains(dup_same, "El examen ya ha sido entregado.")
        self.assertEqual(Submission.objects.count(), 1)

        # Re-entering already-submitted cédula in a NEW session also shows exact message
        other_client = Client()
        response = other_client.post(
            self.entry_url,
            {"cedula": self.student.id_number},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "El examen ya ha sido entregado.")
        self.assertEqual(Submission.objects.count(), 1)

        # Duplicate POST to student_submit rejects cleanly with 409 and exact message
        dup_submit = self.client.post(
            self.submit_url,
            data=json.dumps({"answers": {str(self.question.pk): "Otro intento"}}),
            content_type="application/json",
        )
        self.assertEqual(dup_submit.status_code, 409)
        self.assertEqual(
            dup_submit.json().get("error"),
            "El examen ya ha sido entregado.",
        )

        # Another student on the same shared browser can still enter & start cleanly
        student_two = Student.objects.create(
            id_number="10001009",
            first_name="Sofía",
            last_name="Rojas",
            grade="10",
            section="A",
        )
        ExamList.objects.create(exam=self.exam, cedula=student_two)
        other_start = self.client.post(
            self.entry_url,
            {"cedula": student_two.id_number},
        )
        self.assertRedirects(
            other_start,
            self.take_url,
            fetch_redirect_response=False,
        )
        self.assertEqual(Submission.objects.count(), 2)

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
        submission = Submission.objects.get(exam=self.exam, student=self.student)
        response = self.client.get(self.complete_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        self.assertNotContains(response, '<header class="site-header">')
        self.assertNotContains(response, "Evaluación del estudiante")
        self.assertContains(response, "Hora exacta de entrega")
        self.assertContains(response, "Entregada")
        self.assertIn(submission.submitted_at.isoformat()[:19], html)
        self.assertNotIn("Cierre de la evaluación", html)
        idx_contact = html.index("Contacta a tu profesor si tienes alguna duda.")
        idx_close = html.index("Ya puedes cerrar esta ventana.")
        self.assertLess(idx_contact, idx_close)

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
        # q_mc (+4) + q_fill (+3) = 7.00 raw out of 15.00 raw -> normalized to (7/15)*20 = 9.33 / 20.00
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)
        self.assertEqual(submission.raw_earned_points, Decimal("7.00"))
        self.assertEqual(submission.raw_max_points, Decimal("15.00"))
        self.assertEqual(submission.target_max_score, Decimal("20.00"))
        self.assertEqual(submission.final_score, Decimal("9.33"))

        self.client.force_login(self.educator)
        grade_resp = self.client.get(
            reverse("assessments:submission_grade", args=[self.exam.pk, submission.pk])
        )
        self.assertEqual(grade_resp.status_code, 200)
        self.assertContains(grade_resp, "bg-emerald-50/75")
        self.assertContains(grade_resp, "bg-red-50/75")
        self.assertContains(grade_resp, "Calificación manual")
        self.assertContains(grade_resp, 'value="9,33"')

    def test_all_objective_types_populate_grade_and_short_answer_adds_cleanly(self):
        # self.question is SHORT_ANSWER (manual, 10.00 pts -> resize to 5.00 pts for 20-pt exam)
        self.question.max_points = Decimal("5.00")
        self.question.save(update_fields=["max_points"])

        q_mc_single = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.MULTIPLE_CHOICE,
            prompt_content="Selección simple",
            max_points=Decimal("3.00"),
            correct_answer_payload={
                "ui_type": "simple",
                "options": [
                    {"key": "A", "text": "Caracas"},
                    {"key": "B", "text": "Valencia"},
                ],
                "answer": "A",
            },
            order_index=2,
        )
        q_mc_multi = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.MULTIPLE_CHOICE,
            prompt_content="Selección múltiple",
            max_points=Decimal("3.00"),
            correct_answer_payload={
                "ui_type": "multiple",
                "multi": True,
                "options": [
                    {"key": "A", "text": "Rojo"},
                    {"key": "B", "text": "Verde"},
                    {"key": "C", "text": "Azul"},
                ],
                "answers": ["A", "C"],
            },
            order_index=3,
        )
        q_tf = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.TRUE_FALSE,
            prompt_content="Verdadero o falso",
            max_points=Decimal("2.00"),
            correct_answer_payload={"ui_type": "truefalse", "answer": "true"},
            order_index=4,
        )
        q_fill = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="La _____ convierte luz en energía.",
            max_points=Decimal("2.00"),
            correct_answer_payload={
                "ui_type": "fill",
                "options": [
                    {"text": "fotosíntesis", "correct": True},
                    {"text": "fermentación", "correct": False},
                ],
                "answer": "fotosíntesis",
            },
            order_index=5,
        )
        q_dragdrop = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.ESSAY,
            prompt_content="Arrastra cada concepto",
            max_points=Decimal("2.50"),
            correct_answer_payload={
                "ui_type": "dragdrop",
                "pairs": [
                    {"left": "Átomo", "right": "Unidad básica"},
                    {"left": "Célula", "right": "Unidad viva"},
                ],
            },
            order_index=6,
        )
        q_matching = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.ESSAY,
            prompt_content="Empareja cada lenguaje",
            max_points=Decimal("2.50"),
            correct_answer_payload={
                "ui_type": "matching",
                "pairs": [
                    {"left": "Python", "right": "Interpretado"},
                    {"left": "C", "right": "Compilado"},
                ],
            },
            order_index=7,
        )

        self.start_attempt()
        submit_resp = self.client.post(
            self.submit_url,
            data=json.dumps(
                {
                    "answers": {
                        str(self.question.pk): "Explicacion del ciclo del agua 2026",
                        str(q_mc_single.pk): "A",
                        str(q_mc_multi.pk): ["A", "C"],
                        str(q_tf.pk): "false",
                        str(q_fill.pk): "fotosíntesis",
                        str(q_dragdrop.pk): {"t1": "i1", "t2": "i2"},
                        str(q_matching.pk): {"a1": "b1", "a2": "b2"},
                    }
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(submit_resp.status_code, 200)

        submission = Submission.objects.get(exam=self.exam, student=self.student)
        # Auto points: 3.00 + 3.00 + 0.00 + 2.00 + 2.50 + 2.50 = 13.00; 1 short-answer pending
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)
        self.assertEqual(submission.final_score, Decimal("13.00"))

        self.client.force_login(self.educator)
        grade_url = reverse(
            "assessments:submission_grade", args=[self.exam.pk, submission.pk]
        )
        grade_page = self.client.get(grade_url)
        self.assertEqual(grade_page.status_code, 200)
        self.assertContains(grade_page, 'data-auto-earned="13.00"')
        self.assertContains(grade_page, 'value="13,00"')
        self.assertContains(grade_page, f'name="manual_score_{self.question.pk}"')

        dash_page = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations"
        )
        self.assertEqual(dash_page.status_code, 200)
        self.assertContains(dash_page, f'href="{grade_url}"')
        self.assertNotContains(dash_page, 'id="eval-subview-grading"')

        # 1) Educator awards 3.50 pts to the short-answer question on submission_grade
        post_grade = self.client.post(
            grade_url,
            {
                f"manual_score_{self.question.pk}": "3.50",
                "final_score": "16.50",
                "feedback": "Buen análisis",
            },
        )
        self.assertEqual(post_grade.status_code, 302)
        submission.refresh_from_db()
        self.assertEqual(submission.status, SubmissionStatus.GRADED)
        self.assertEqual(submission.final_score, Decimal("16.50"))
        short_ans = StudentAnswer.objects.get(
            submission=submission, question=self.question
        )
        self.assertEqual(
            short_ans.student_response_payload.get("value"),
            "Explicacion del ciclo del agua 2026",
        )
        self.assertEqual(short_ans.student_response_payload.get("manual_score"), "3.50")

        # 2) Educator edits short-answer grade to 4.25 without resetting auto-graded 13.00
        edit_grade = self.client.post(
            grade_url,
            {
                f"manual_score_{self.question.pk}": "4.25",
                "feedback": "Revisión actualizada",
            },
        )
        self.assertEqual(edit_grade.status_code, 302)
        submission.refresh_from_db()
        self.assertEqual(submission.final_score, Decimal("17.25"))

        # 3) Educator edits short-answer grade inline via submission_grade_api to 4.75
        api_url = reverse("assessments:submission_grade_api", args=[submission.pk])
        api_resp = self.client.post(
            api_url,
            data=json.dumps(
                {"manual_scores": {str(self.question.pk): "4.75"}}
            ),
            content_type="application/json",
        )
        self.assertEqual(api_resp.status_code, 200)
        api_json = api_resp.json()
        self.assertTrue(api_json["ok"])
        self.assertEqual(api_json["score"], "17.75")
        submission.refresh_from_db()
        self.assertEqual(submission.final_score, Decimal("17.75"))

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

    def test_take_ui_has_single_timer_no_header_date_clean_fill_and_dark_green_banner(self):
        Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Un __________ permite probar un __________ antes de escalarlo.",
            max_points=Decimal("3.00"),
            correct_answer_payload={
                "ui_type": "fill",
                "options": [
                    {"text": "prototipo / diseño", "correct": True},
                    {"text": "manual / informe", "correct": False},
                ],
                "answer": "prototipo / diseño",
            },
            order_index=2,
        )
        self.start_attempt()
        response = self.client.get(self.take_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")

        # 1) Start banner uses darkened rich green, not pastel bg-green-50
        self.assertIn("loyola-success-banner bg-[#14532d]", html)
        self.assertNotIn("bg-green-50", html)

        # 2) Only ONE countdown timer element on the screen (no duplicate header timer)
        self.assertEqual(html.count("data-timer"), 1)
        self.assertNotIn('class="timer-card"', html)

        # 3) No extra closing date card clutter in take view
        self.assertNotIn("Cierre de la evaluación", html)
        self.assertNotIn("sidebar-note", html)

        # 4) Fill-in-the-blank renders inline sentence + word bank without redundant selected-answer row
        self.assertIn("data-fill-sentence", html)
        self.assertIn("data-fill-word", html)
        self.assertNotIn("Tu respuesta seleccionada", html)
        self.assertNotIn("data-fill-slot", html)
        self.assertNotIn('class="fill-preview"', html)

    def test_student_media_serving_range_embeds_and_fallbacks(self):
        import shutil
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from assessments.models import ExamMedia, MediaType

        temp_media = tempfile.mkdtemp(prefix="sea_student_media_")
        try:
            rel_dir = Path(temp_media) / "exam-media" / "2026" / "12"
            rel_dir.mkdir(parents=True, exist_ok=True)
            sample_bytes = b"\xff\xd8\xff\xe0" + b"0123456789" * 10
            (rel_dir / "sample.jpg").write_bytes(sample_bytes)

            with override_settings(MEDIA_ROOT=temp_media, DEBUG=False):
                # Local media serves 200 even with DEBUG=False
                resp = self.client.get("/media/exam-media/2026/12/sample.jpg")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp["Content-Type"], "image/jpeg")
                self.assertEqual(resp["Accept-Ranges"], "bytes")
                self.assertEqual(b"".join(resp.streaming_content), sample_bytes)

                # Byte Range request returns 206 Partial Content
                range_resp = self.client.get(
                    "/media/exam-media/2026/12/sample.jpg",
                    HTTP_RANGE="bytes=0-9",
                )
                self.assertEqual(range_resp.status_code, 206)
                self.assertEqual(range_resp.content, sample_bytes[:10])
                self.assertEqual(
                    range_resp["Content-Range"],
                    f"bytes 0-9/{len(sample_bytes)}",
                )

                # Path traversal is blocked with 404
                bad_resp = self.client.get("/media/../../manage.py")
                self.assertEqual(bad_resp.status_code, 404)

                # Local uploaded image, YouTube video, and Google Drive image render properly
                m_local = ExamMedia.objects.create(
                    exam=self.exam,
                    question=self.question,
                    media_type=MediaType.IMAGE,
                    title="Imagen local",
                    file="exam-media/2026/12/sample.jpg",
                    order_index=1,
                )
                m_yt = ExamMedia.objects.create(
                    exam=self.exam,
                    question=self.question,
                    media_type=MediaType.VIDEO,
                    title="Video YouTube",
                    url="https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=12s",
                    order_index=2,
                )
                m_drive = ExamMedia.objects.create(
                    exam=self.exam,
                    question=self.question,
                    media_type=MediaType.IMAGE,
                    title="Imagen Drive",
                    url="https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view?usp=sharing",
                    order_index=3,
                )

                self.assertEqual(m_local.embed_url(), "/media/exam-media/2026/12/sample.jpg")
                self.assertEqual(m_local.render_mode, "image")
                self.assertEqual(m_yt.embed_url(), "https://www.youtube.com/embed/dQw4w9WgXcQ")
                self.assertEqual(m_yt.render_mode, "iframe")
                self.assertEqual(
                    m_drive.embed_url(),
                    "https://drive.google.com/thumbnail?id=1AbCdEfGhIjKlMnOpQrStUvWxYz&sz=w1600",
                )
                self.assertEqual(
                    m_drive.fallback_image_url,
                    "https://lh3.googleusercontent.com/d/1AbCdEfGhIjKlMnOpQrStUvWxYz",
                )

                self.start_attempt()
                take_resp = self.client.get(self.take_url)
                self.assertEqual(take_resp.status_code, 200)
                html = take_resp.content.decode("utf-8")
                self.assertIn('src="/media/exam-media/2026/12/sample.jpg"', html)
                self.assertIn('src="https://www.youtube.com/embed/dQw4w9WgXcQ"', html)
                self.assertIn("<iframe", html)
                self.assertIn("data-media-retry", html)
                self.assertIn("data-fallback-src=", html)
        finally:
            shutil.rmtree(temp_media, ignore_errors=True)

    def test_empty_submit_uses_custom_modal_not_native_alert(self):
        from pathlib import Path
        from django.conf import settings

        student_js = (settings.BASE_DIR / "static" / "js" / "student_exam.js").read_text(encoding="utf-8")
        app_js = (settings.BASE_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("window.alert(", student_js)
        self.assertIn("showValidationAlert(", student_js)
        self.assertIn("window.loyolaAlert", app_js)

    def test_seleccion_simple_unselect_clears_stored_answer_and_answered_count(self):
        from django.conf import settings

        q_simple = Question.objects.create(
            exam=self.exam,
            question_type=QuestionType.MULTIPLE_CHOICE,
            prompt_content="¿Cuál es la capital de Venezuela?",
            max_points=Decimal("4.00"),
            correct_answer_payload={
                "ui_type": "simple",
                "options": [
                    {"key": "A", "text": "Caracas"},
                    {"key": "B", "text": "Valencia"},
                    {"key": "C", "text": "Mérida"},
                ],
                "answer": "A",
            },
            order_index=2,
        )
        self.start_attempt()

        # 1) Select option A -> saved in DB and counted as answered
        resp_a = self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {str(q_simple.pk): "A"}}),
            content_type="application/json",
        )
        self.assertEqual(resp_a.status_code, 200)
        ans = StudentAnswer.objects.get(submission__exam=self.exam, question=q_simple)
        self.assertEqual(ans.student_response_payload, {"value": "A"})
        take_a = self.client.get(self.take_url)
        self.assertEqual(take_a.context["answered_count"], 1)

        # 2) Switch to option B -> updated in DB
        resp_b = self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {str(q_simple.pk): "B"}}),
            content_type="application/json",
        )
        self.assertEqual(resp_b.status_code, 200)
        ans.refresh_from_db()
        self.assertEqual(ans.student_response_payload, {"value": "B"})

        # 3) Clear/unselect option B -> deletes stored answer & resets answered_count to 0
        resp_clear = self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {str(q_simple.pk): ""}}),
            content_type="application/json",
        )
        self.assertEqual(resp_clear.status_code, 200)
        self.assertFalse(
            StudentAnswer.objects.filter(submission__exam=self.exam, question=q_simple).exists()
        )
        take_cleared = self.client.get(self.take_url)
        self.assertEqual(take_cleared.context["answered_count"], 0)
        self.assertNotContains(take_cleared, 'value="B"\n                                            checked')

        # 4) Null payload also clears cleanly without 400 error
        self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {str(q_simple.pk): "C"}}),
            content_type="application/json",
        )
        resp_null = self.client.post(
            self.heartbeat_url,
            data=json.dumps({"answers": {str(q_simple.pk): None}}),
            content_type="application/json",
        )
        self.assertEqual(resp_null.status_code, 200)
        self.assertFalse(
            StudentAnswer.objects.filter(submission__exam=self.exam, question=q_simple).exists()
        )

        # 5) Verify client JS toggle handles label, input, and Space without reverting via preventDefault on input click
        student_js = (settings.BASE_DIR / "static" / "js" / "student_exam.js").read_text(encoding="utf-8")
        self.assertIn("input.dataset.wasChecked", student_js)
        self.assertIn("clearRadio", student_js)
        self.assertIn("Do NOT call event.preventDefault() on a radio click", student_js)
