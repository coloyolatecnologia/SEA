import json
import re
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from assessments.forms import QuestionForm
from assessments.models import (
    Exam,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    Question,
    QuestionType,
    Student,
    StudentAnswer,
    Submission,
    SubmissionStatus,
    User,
    UserRole,
)
from assessments.use_cases.authoring import create_exam, deploy_exam, update_exam
from assessments.use_cases.content import create_media, create_question, create_section
from assessments.use_cases.exceptions import InvalidExam, InvalidGrade, OperationNotAllowed
from assessments.use_cases.grading import (
    build_fill_blank_prompt_segments,
    grade_submission,
)


class GradingAndPublishedLockTests(TestCase):
    def setUp(self):
        self.educator = User.objects.create_user(
            email="docente.grading@loyola.edu",
            password="password123",
            first_name="Germán",
            last_name="Damas",
            role=UserRole.EDUCATOR,
        )
        self.student_1 = Student.objects.create(
            id_number="30111222",
            first_name="Ana",
            last_name="Acosta",
            grade="4to Año",
            section="A",
        )
        self.student_2 = Student.objects.create(
            id_number="30333444",
            first_name="Bruno",
            last_name="Brito",
            grade="4to Año",
            section="A",
        )
        now = timezone.now()
        self.exam = create_exam(
            creator=self.educator,
            title="Evaluación Integral",
            subject="Programación",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("15.00"),
            questions=[
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": "¿Qué protocolo cifra HTTP?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "simple",
                        "options": [
                            {"key": "A", "text": "FTP"},
                            {"key": "B", "text": "HTTPS"},
                        ],
                        "answer": "B",
                    },
                },
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "La __________ tecnológica optimiza los __________ locales.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "fill",
                        "answer": "innovación / recursos",
                        "options": [
                            {"text": "innovación / recursos", "correct": True},
                            {"text": "rutina / residuos", "correct": False},
                        ],
                    },
                },
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Explica qué es un algoritmo.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "short",
                        "answer": "Secuencia finita y ordenada de pasos.",
                    },
                },
            ],
        )
        self.q_mc, self.q_fill, self.q_short = list(
            self.exam.questions.order_by("order_index", "pk")
        )
        self.exam = deploy_exam(exam=self.exam, educator=self.educator)

        self.sub_1 = Submission.objects.create(
            exam=self.exam,
            student=self.student_1,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=20),
            submitted_at=now - timedelta(minutes=5),
        )
        StudentAnswer.objects.create(
            submission=self.sub_1,
            question=self.q_mc,
            student_response_payload={"value": "B"},
        )
        StudentAnswer.objects.create(
            submission=self.sub_1,
            question=self.q_fill,
            student_response_payload={"value": "innovación recursos"},
        )
        StudentAnswer.objects.create(
            submission=self.sub_1,
            question=self.q_short,
            student_response_payload={"value": "Pasos ordenados para resolver un problema"},
        )

        self.sub_2 = Submission.objects.create(
            exam=self.exam,
            student=self.student_2,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=18),
            submitted_at=now - timedelta(minutes=3),
        )
        StudentAnswer.objects.create(
            submission=self.sub_2,
            question=self.q_mc,
            student_response_payload={"value": "A"},
        )
        self.client.force_login(self.educator)

    def test_puntos_label_black_styling_and_inline_fill_blanks(self):
        # Detailed grading view
        detail_grade_url = reverse(
            "assessments:submission_grade", args=[self.exam.pk, self.sub_1.pk]
        )
        resp = self.client.get(detail_grade_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Puntos:")
        self.assertNotContains(resp, "Puntos otorgados")
        self.assertNotContains(resp, "PUNTOS OTORGADOS")
        self.assertContains(resp, "grading-score-pill")
        self.assertContains(resp, "grading-score-input")
        detail_html = resp.content.decode("utf-8")
        pill_match = re.search(r'<label[^>]+class="[^"]*grading-score-pill[^"]*"[^>]*>', detail_html)
        self.assertIsNotNone(pill_match)
        self.assertIn("bg-[#111111]", pill_match.group(0))
        self.assertIn("text-white", pill_match.group(0))
        self.assertContains(resp, "bg-[#09090b] text-white")
        self.assertContains(resp, "data-fill-inline-prompt")
        self.assertContains(resp, ">innovación<")
        self.assertContains(resp, ">recursos<")

        # Legacy inline grading URL redirects straight to detailed submission_grade view
        dash_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=evaluations&subview=grading",
            follow=True,
        )
        self.assertEqual(dash_resp.status_code, 200)
        self.assertEqual(dash_resp.request["PATH_INFO"], detail_grade_url)
        self.assertContains(dash_resp, "Puntos:")
        self.assertNotContains(dash_resp, "Puntos otorgados")
        self.assertContains(dash_resp, "data-fill-inline-prompt")
        self.assertContains(dash_resp, ">innovación<")
        self.assertContains(dash_resp, ">recursos<")
        self.assertContains(dash_resp, 'id="grade-submit-btn"')
        self.assertContains(dash_resp, "bg-loyola")

        # Direct helper test for slash and space-separated multi-blanks
        segs_slash = build_fill_blank_prompt_segments(
            'Meeting is ______ Friday ______ 9am.',
            "on / at",
            has_response=True,
        )
        self.assertEqual(
            [s["value"] for s in segs_slash if s["kind"] == "blank"],
            ["on", "at"],
        )
        segs_space = build_fill_blank_prompt_segments(
            'Meeting is ______ Friday ______ 9am.',
            "on at",
            has_response=True,
            correct_payload={"answer": "on / at"},
        )
        self.assertEqual(
            [s["value"] for s in segs_space if s["kind"] == "blank"],
            ["on", "at"],
        )

    def test_strict_score_validation_and_advance_to_next_submission(self):
        api_url = reverse("assessments:submission_grade_api", args=[self.sub_1.pk])
        # Reject underscore, dash, >2 int digits, >2 decimals, > question max_points (incl. 77777), and bare zeros (0, 0,00, 0,05, blank)
        for bad_val in ("3_5", "-2", "100", "77777", "3,123", "6", "5,01", "0", "0,00", "0.00", "0,05", ""):
            bad_resp = self.client.post(
                api_url,
                data=json.dumps({"manual_scores": {str(self.q_short.pk): bad_val}}),
                content_type="application/json",
            )
            self.assertEqual(bad_resp.status_code, 400, f"Should reject {bad_val!r}")

        # Reject bare 0 on direct score API and on submission_grade form POST
        zero_direct_resp = self.client.post(
            api_url,
            data=json.dumps({"score": "0,00"}),
            content_type="application/json",
        )
        self.assertEqual(zero_direct_resp.status_code, 400)

        grade_url = reverse(
            "assessments:submission_grade", args=[self.exam.pk, self.sub_1.pk]
        )
        zero_form_resp = self.client.post(
            grade_url,
            {
                f"manual_score_{self.q_short.pk}": "0,00",
                "final_score": "10,00",
                "feedback": "Intento con cero",
            },
        )
        self.assertEqual(zero_form_resp.status_code, 200)
        self.assertContains(zero_form_resp, "0,1")
        self.sub_1.refresh_from_db()
        self.assertEqual(self.sub_1.status, SubmissionStatus.SUBMITTED)

        # Accept positive decimal >= 0,10 (5 auto MC + 5 auto Fill + 0,2 manual = 10,20 / 15,00)
        min_pos_resp = self.client.post(
            api_url,
            data=json.dumps({"manual_scores": {str(self.q_short.pk): "0,2"}}),
            content_type="application/json",
        )
        self.assertEqual(min_pos_resp.status_code, 200)
        self.assertEqual(min_pos_resp.json()["score"], "10.20")
        self.assertEqual(min_pos_resp.json()["score_es"], "10,20")
        self.assertEqual(min_pos_resp.json()["raw_earned"], "10.20")
        self.assertEqual(min_pos_resp.json()["raw_max"], "15.00")
        self.assertEqual(min_pos_resp.json()["max_score"], "15.00")

        # Accept Spanish comma decimal within max_points (5 auto MC + 5 auto Fill + 3,5 manual = 13,50 / 15,00)
        ok_resp = self.client.post(
            api_url,
            data=json.dumps({"manual_scores": {str(self.q_short.pk): "3,5"}}),
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["score"], "13.50")
        self.assertEqual(body["score_es"], "13,50")
        self.assertEqual(body["raw_earned"], "13.50")

        # Reset sub_1 to SUBMITTED and test submission_grade form advances to sub_2 while keeping sub_1 accessible
        self.sub_1.status = SubmissionStatus.SUBMITTED
        self.sub_1.save(update_fields=["status"])

        post_resp = self.client.post(
            grade_url,
            {
                f"manual_score_{self.q_short.pk}": "4,25",
                "final_score": "14,25",
                "feedback": "Excelente explicación",
            },
        )
        self.assertRedirects(
            post_resp,
            reverse("assessments:submission_grade", args=[self.exam.pk, self.sub_2.pk]),
            fetch_redirect_response=False,
        )
        self.sub_1.refresh_from_db()
        self.assertEqual(self.sub_1.status, SubmissionStatus.GRADED)
        self.assertEqual(self.sub_1.final_score, Decimal("14.25"))
        self.assertEqual(self.sub_1.raw_earned_points, Decimal("14.25"))
        self.assertEqual(self.sub_1.raw_max_points, Decimal("15.00"))
        self.assertEqual(self.sub_1.target_max_score, Decimal("15.00"))

        # Previous submission remains accessible to re-open and edit
        revisit_resp = self.client.get(grade_url)
        self.assertEqual(revisit_resp.status_code, 200)
        self.assertContains(revisit_resp, self.student_1.full_name)
        self.assertContains(revisit_resp, self.student_2.full_name)

    def test_published_exam_cannot_be_edited_in_ui_or_backend(self):
        detail_resp = self.client.get(
            reverse("assessments:exam_detail", args=[self.exam.pk])
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "data-published-edit-lock")
        self.assertContains(detail_resp, "En curso")
        self.assertNotContains(detail_resp, "Edición bloqueada")
        self.assertNotContains(
            detail_resp, reverse("assessments:exam_edit", args=[self.exam.pk])
        )
        self.assertNotContains(
            detail_resp, reverse("assessments:question_create", args=[self.exam.pk])
        )

        # Redundant post-publish section-deploying panel is retired (multi-section NÓMINA populates on publish)
        detail_html = detail_resp.content.decode("utf-8")
        self.assertIn('id="exam-header-actions"', detail_html)
        self.assertIn('id="exam-link"', detail_html)
        self.assertNotIn('id="exam-deploy-sections-panel"', detail_html)
        self.assertNotIn('id="exam-deploy-sections-submit"', detail_html)

        # GET exam_edit redirects with lock error
        edit_resp = self.client.get(
            reverse("assessments:exam_edit", args=[self.exam.pk])
        )
        self.assertRedirects(
            edit_resp,
            reverse("assessments:exam_detail", args=[self.exam.pk]),
            fetch_redirect_response=False,
        )

        # POST exam_save_api rejects with 403 EXAM_PUBLISHED_LOCKED
        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "exam_id": self.exam.pk,
                    "title": "Intento de editar publicada",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": timezone.localdate().isoformat(),
                    "duration": 45,
                    "questions": [
                        {"type": "truefalse", "prompt": "P", "points": 2, "answer": True}
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(save_resp.status_code, 403)
        self.assertEqual(save_resp.json().get("code"), "EXAM_PUBLISHED_LOCKED")

        # POST exam_update_schedule_api rejects with 403 EXAM_PUBLISHED_LOCKED
        sched_resp = self.client.post(
            reverse("assessments:exam_update_schedule_api", args=[self.exam.pk]),
            data=json.dumps(
                {
                    "start_window": (timezone.now() + timedelta(hours=1)).isoformat(),
                    "end_window": (timezone.now() + timedelta(hours=2)).isoformat(),
                    "duration_minutes": 60,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(sched_resp.status_code, 403)
        self.assertEqual(sched_resp.json().get("code"), "EXAM_PUBLISHED_LOCKED")

        # Use-case guards block structural edits
        with self.assertRaises(OperationNotAllowed):
            update_exam(
                exam=self.exam,
                educator=self.educator,
                title="Nuevo",
                start_window=self.exam.start_window,
                end_window=self.exam.end_window,
                duration_minutes=45,
            )
        with self.assertRaises(OperationNotAllowed):
            create_section(exam=self.exam, educator=self.educator, title="Nueva")
        with self.assertRaises(OperationNotAllowed):
            create_question(
                exam=self.exam,
                educator=self.educator,
                section=self.exam.sections.first().pk,
                question_data={
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Nueva",
                    "max_points": Decimal("1.00"),
                    "correct_answer_payload": {"answer": "true"},
                },
            )
        with self.assertRaises(OperationNotAllowed):
            create_media(
                exam=self.exam,
                educator=self.educator,
                media_type="document",
                title="Doc",
                url="https://example.com/a.pdf",
            )


class ExamBuilderLayoutMediaRosterAndMinPointsTests(TestCase):
    def setUp(self):
        call_command("seed_portal_data", verbosity=0)
        self.educator = User.objects.create_user(
            email="docente.builder@loyola.edu",
            password="password123",
            first_name="Laura",
            last_name="Rivas",
            role=UserRole.EDUCATOR,
        )
        self.temp_media_dir = tempfile.mkdtemp(prefix="sea_test_media_")
        self.client.force_login(self.educator)

    def tearDown(self):
        shutil.rmtree(self.temp_media_dir, ignore_errors=True)

    def test_creator_layout_removes_collapse_buttons_reorders_fields_and_relocates_totals(self):
        resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=creator"
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        # No Colapsar Todo / Expandir Todo buttons
        self.assertNotIn("Colapsar Todo", html)
        self.assertNotIn("Expandir Todo", html)

        # Field order: Título -> Materia -> Año -> Sección -> Fecha -> Duración -> Totals -> Guardar y publicar
        idx_title = html.index('id="creator-title"')
        idx_subject = html.index('id="creator-subject"')
        idx_grade = html.index('id="creator-grade"')
        idx_section = html.index('id="creator-section"')
        idx_date = html.index('id="creator-date"')
        idx_duration = html.index('id="creator-duration"')
        idx_totals = html.index('id="creator-totals-summary"')
        idx_publish = html.index('id="creator-publish-btn"')

        self.assertTrue(
            idx_title < idx_subject < idx_grade < idx_section < idx_date < idx_duration < idx_totals < idx_publish,
            "Creator configuration fields and totals summary are not in the expected order.",
        )

        # Media upload endpoint exposed on #view-creator & Multimedia option tagged for trimming
        self.assertIn("data-media-upload-url=", html)
        self.assertIn("data-multimedia-option", html)

    def test_serialize_exam_for_creator_preserves_multimedia_vs_non_multimedia_section_types(self):
        from assessments.views import _serialize_exam_for_creator

        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Borrador secciones mixtas",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": timezone.localdate().isoformat(),
                    "duration": 45,
                    "max_score": "5,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "Sección Múltiple",
                            "type": "multiple",
                            "media": [],
                            "questions": [
                                {
                                    "type": "multiple",
                                    "prompt": "Selecciona las válidas",
                                    "points": 2,
                                    "options": [
                                        {"text": "Op 1", "correct": True},
                                        {"text": "Op 2", "correct": False},
                                    ],
                                }
                            ],
                        },
                        {
                            "title": "Sección Multimedia",
                            "type": "multimedia",
                            "media": [],
                            "questions": [
                                {
                                    "type": "truefalse",
                                    "prompt": "Afirmación",
                                    "points": 1,
                                    "answer": True,
                                },
                                {
                                    "type": "short",
                                    "prompt": "Explica",
                                    "points": 2,
                                    "answer": "Criterio",
                                },
                            ],
                        },
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(save_resp.status_code, 200)
        exam = Exam.objects.get(pk=save_resp.json()["exam_id"])
        serialized = _serialize_exam_for_creator(exam)
        sec_types = {s["title"]: s["type"] for s in serialized["sections"]}
        self.assertEqual(sec_types["Sección Múltiple"], "multiple")
        self.assertEqual(sec_types["Sección Multimedia"], "multimedia")

    def test_local_multimedia_upload_and_save_persistence(self):
        with override_settings(MEDIA_ROOT=self.temp_media_dir):
            upload_url = reverse("assessments:media_upload_api")

            # Reject unsupported extension
            bad_file = SimpleUploadedFile(
                "malware.exe", b"MZ...", content_type="application/octet-stream"
            )
            bad_resp = self.client.post(upload_url, {"file": bad_file})
            self.assertEqual(bad_resp.status_code, 400)

            # Accept valid local image file
            png_bytes = (
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
                b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
            )
            img_file = SimpleUploadedFile("esquema.png", png_bytes, content_type="image/png")
            ok_resp = self.client.post(upload_url, {"file": img_file})
            self.assertEqual(ok_resp.status_code, 200)
            upload_data = ok_resp.json()
            self.assertTrue(upload_data["ok"])
            self.assertEqual(upload_data["kind"], "imagen")
            self.assertTrue(upload_data["file_path"].startswith("exam-media/"))

            # Save exam referencing uploaded local file in both section and question media
            save_resp = self.client.post(
                reverse("assessments:exam_save_api"),
                data=json.dumps(
                    {
                        "title": "Examen con Multimedia Local",
                        "subject": "Programación",
                        "grade": "4to Año",
                        "section": "A",
                        "date": timezone.localdate().isoformat(),
                        "duration": 30,
                        "sections": [
                            {
                                "title": "Recursos",
                                "media": [
                                    {
                                        "kind": "imagen",
                                        "url": upload_data["url"],
                                        "file_path": upload_data["file_path"],
                                        "title": "Esquema Local",
                                    }
                                ],
                                "questions": [
                                    {
                                        "type": "simple",
                                        "prompt": "Observa el esquema.",
                                        "points": 20,
                                        "options": [
                                            {"text": "Correcta", "correct": True},
                                            {"text": "Incorrecta", "correct": False},
                                        ],
                                        "media": {
                                            "kind": "imagen",
                                            "url": upload_data["url"],
                                            "file_path": upload_data["file_path"],
                                            "title": "Adjunto pregunta",
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(save_resp.status_code, 200)
            exam = Exam.objects.get(pk=save_resp.json()["exam_id"])
            media_items = list(ExamMedia.objects.filter(exam=exam))
            self.assertEqual(len(media_items), 2)
            self.assertTrue(all(m.file.name == upload_data["file_path"] for m in media_items))

    def test_jpeg_upload_api_and_form_explicitly_supported(self):
        from assessments.forms import ExamMediaForm

        with override_settings(MEDIA_ROOT=self.temp_media_dir):
            upload_url = reverse("assessments:media_upload_api")
            jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"

            for mime_type in ("image/jpeg", "image/pjpeg", "image/jpg"):
                jpeg_file = SimpleUploadedFile(
                    "diagrama_clase.jpeg", jpeg_bytes, content_type=mime_type
                )
                resp = self.client.post(upload_url, {"file": jpeg_file})
                self.assertEqual(resp.status_code, 200, f"Failed for MIME {mime_type}")
                payload = resp.json()
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["kind"], "imagen")
                self.assertTrue(payload["file_path"].endswith(".jpeg"))

                served = self.client.get(payload["url"])
                self.assertEqual(served.status_code, 200)
                self.assertEqual(served["Content-Type"], "image/jpeg")
                served.close()

            # ExamMediaForm explicitly exposes .jpeg & image/jpeg and accepts .jpeg files
            form = ExamMediaForm(
                data={"media_type": "image", "title": "Foto JPEG"},
                files={
                    "file": SimpleUploadedFile(
                        "foto_laboratorio.jpeg", jpeg_bytes, content_type="image/jpeg"
                    )
                },
            )
            accept_attr = form.fields["file"].widget.attrs.get("accept", "")
            self.assertIn(".jpeg", accept_attr)
            self.assertIn("image/jpeg", accept_attr)
            self.assertTrue(form.is_valid(), form.errors)

    def test_large_file_over_1gb_limit_and_chunked_upload_flow(self):
        from pathlib import Path
        from assessments.views import _validate_media_upload_meta

        with override_settings(MEDIA_ROOT=self.temp_media_dir):
            # > 1 GB metadata validation succeeds (up to default 2 GiB), > 2 GiB rejected
            over_1gb = 1_500_000_000
            ext, norm_ct, err = _validate_media_upload_meta(
                "clase_grabada.mp4", over_1gb, "video/mp4"
            )
            self.assertIsNone(err)
            self.assertEqual(ext, ".mp4")
            self.assertEqual(norm_ct, "video/mp4")

            ext_j, norm_ct_j, err_j = _validate_media_upload_meta(
                "mapa_alta_res.jpeg", over_1gb, "image/jpeg"
            )
            self.assertIsNone(err_j)
            self.assertEqual(ext_j, ".jpeg")
            self.assertEqual(norm_ct_j, "image/jpeg")

            _, _, too_big_err = _validate_media_upload_meta(
                "enorme.mp4", (2 * 1024 * 1024 * 1024) + 1, "video/mp4"
            )
            self.assertIsNotNone(too_big_err)
            self.assertIn("2 GB", too_big_err)

            chunk_url = reverse("assessments:media_upload_chunk_api")

            # Chunk init accepts > 1 GB file and abort cleans up temp session dir
            big_init = self.client.post(
                chunk_url,
                data=json.dumps(
                    {
                        "action": "init",
                        "filename": "video_1_5gb.mp4",
                        "size": over_1gb,
                        "content_type": "video/mp4",
                        "total_chunks": 180,
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(big_init.status_code, 200)
            big_id = big_init.json()["upload_id"]
            big_dir = Path(self.temp_media_dir) / ".chunks" / big_id
            self.assertTrue(big_dir.is_dir())

            # Internal .chunks path is never publicly served
            self.assertEqual(
                self.client.get(f"/media/.chunks/{big_id}/meta.json").status_code, 404
            )

            abort_resp = self.client.post(
                chunk_url,
                data=json.dumps({"action": "abort", "upload_id": big_id}),
                content_type="application/json",
            )
            self.assertEqual(abort_resp.status_code, 200)
            self.assertFalse(big_dir.exists())

            # Full multi-chunk upload & reassembly for a .jpeg file
            chunks_data = [
                b"\xff\xd8\xff\xe0CHUNK0-HEADER-",
                b"CHUNK1-MIDDLE-DATA-" * 100,
                b"CHUNK2-TRAILER-\xff\xd9",
            ]
            expected_bytes = b"".join(chunks_data)
            init_resp = self.client.post(
                chunk_url,
                data=json.dumps(
                    {
                        "action": "init",
                        "filename": "lamina_grande.jpeg",
                        "size": len(expected_bytes),
                        "content_type": "image/jpeg",
                        "total_chunks": len(chunks_data),
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(init_resp.status_code, 200)
            upload_id = init_resp.json()["upload_id"]

            # Another educator cannot hijack the upload session
            other_educator = User.objects.create_user(
                email="otro.docente@loyola.edu",
                password="password123",
                first_name="Otro",
                last_name="Docente",
                role=UserRole.EDUCATOR,
                is_active=True,
            )
            other_client = self.client_class()
            other_client.force_login(other_educator)
            hijack_resp = other_client.post(
                chunk_url,
                data=json.dumps({"action": "complete", "upload_id": upload_id}),
                content_type="application/json",
            )
            self.assertEqual(hijack_resp.status_code, 404)

            for idx, part_bytes in enumerate(chunks_data):
                part_resp = self.client.post(
                    chunk_url,
                    {
                        "action": "chunk",
                        "upload_id": upload_id,
                        "chunk_index": str(idx),
                        "chunk": SimpleUploadedFile(
                            "lamina_grande.jpeg",
                            part_bytes,
                            content_type="application/octet-stream",
                        ),
                    },
                )
                self.assertEqual(part_resp.status_code, 200)
                self.assertTrue(part_resp.json()["ok"])

            complete_resp = self.client.post(
                chunk_url,
                data=json.dumps({"action": "complete", "upload_id": upload_id}),
                content_type="application/json",
            )
            self.assertEqual(complete_resp.status_code, 200)
            result = complete_resp.json()
            self.assertTrue(result["ok"])
            self.assertEqual(result["kind"], "imagen")
            self.assertEqual(result["size"], len(expected_bytes))
            self.assertTrue(result["file_path"].endswith(".jpeg"))
            self.assertFalse((Path(self.temp_media_dir) / ".chunks" / upload_id).exists())

            final_file = Path(self.temp_media_dir) / result["file_path"]
            self.assertTrue(final_file.is_file())
            self.assertEqual(final_file.read_bytes(), expected_bytes)

            # Creator dashboard exposes chunk upload endpoint and > 1 GB max-bytes dataset
            dash_resp = self.client.get(reverse("assessments:educator_dashboard"))
            self.assertEqual(dash_resp.status_code, 200)
            dash_html = dash_resp.content.decode("utf-8")
            self.assertIn('data-media-chunk-upload-url="/educator/api/media/upload/chunk/"', dash_html)
            self.assertIn('data-media-max-bytes="2147483648"', dash_html)

    def test_seed_all_question_types_draft_command_is_idempotent(self):
        from assessments.views import _serialize_exam_for_creator

        with override_settings(MEDIA_ROOT=self.temp_media_dir):
            call_command(
                "seed_all_question_types_draft",
                educator_email=self.educator.email,
            )
            exam = Exam.objects.get(
                creator=self.educator,
                title="Evaluación Integral de Tipos de Pregunta (ITP)",
            )
            self.assertEqual(exam.state, ExamState.DRAFT)
            self.assertEqual(exam.sections.count(), 8)
            self.assertEqual(exam.questions.count(), 8)
            self.assertEqual(exam.media.count(), 1)
            self.assertEqual(
                sum((q.max_points for q in exam.questions.all()), Decimal("0.00")),
                Decimal("20.00"),
            )

            serialized = _serialize_exam_for_creator(exam)
            section_types = [s["type"] for s in serialized["sections"]]
            self.assertEqual(
                section_types,
                [
                    "simple",
                    "multiple",
                    "truefalse",
                    "short",
                    "fill",
                    "dragdrop",
                    "matching",
                    "multimedia",
                ],
            )
            self.assertTrue(serialized["sections"][-1]["media"][0]["file_path"].endswith(".jpeg"))

            # Running a second time is idempotent and does not duplicate the draft exam
            call_command(
                "seed_all_question_types_draft",
                educator_email=self.educator.email,
            )
            self.assertEqual(
                Exam.objects.filter(
                    creator=self.educator,
                    title="Evaluación Integral de Tipos de Pregunta (ITP)",
                ).count(),
                1,
            )

    def test_empty_section_and_missing_criteria_prevent_publishing(self):
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()

        # Section without any question -> cannot publish, stays Borrador
        resp_empty_sec = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Sección vacía",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "publish": True,
                    "sections": [
                        {
                            "title": "Con pregunta",
                            "questions": [
                                {
                                    "type": "truefalse",
                                    "prompt": "¿Verdadero?",
                                    "points": 20,
                                    "answer": True,
                                }
                            ],
                        },
                        {
                            "title": "Multimedia sin preguntas",
                            "media": [
                                {"kind": "imagen", "url": "https://example.com/a.png", "title": "Img"}
                            ],
                            "questions": [],
                        },
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_empty_sec.status_code, 200)
        body = resp_empty_sec.json()
        self.assertFalse(body["published"])
        self.assertTrue(body["saved_as_draft"])

        # Short answer missing expected answer / criteria -> cannot publish, stays Borrador
        resp_no_criteria = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Sin criterio",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "max_score": "5,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "Desarrollo",
                            "questions": [
                                {
                                    "type": "short",
                                    "prompt": "Define compilador.",
                                    "points": 5,
                                    "answer": "",
                                }
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_no_criteria.status_code, 200)
        body_nc = resp_no_criteria.json()
        self.assertFalse(body_nc["published"])
        self.assertTrue(body_nc["saved_as_draft"])

    def test_draft_and_published_exams_show_section_student_rosters(self):
        stu_a1 = Student.objects.create(
            id_number="31000001",
            first_name="Carlos",
            last_name="Castro",
            grade="3er Año",
            section="B",
        )
        stu_a2 = Student.objects.create(
            id_number="31000002",
            first_name="Diana",
            last_name="Díaz",
            grade="3er Año",
            section="B",
        )

        # Save as Borrador via API -> students must immediately appear in ExamList & exam_detail
        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Borrador 3er Año B",
                    "subject": "Programación",
                    "grade": "3er Año",
                    "section": "B",
                    "date": (timezone.localdate() + timedelta(days=2)).isoformat(),
                    "duration": 45,
                    "max_score": "5,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {
                                    "type": "truefalse",
                                    "prompt": "Pregunta borrador",
                                    "points": 5,
                                    "answer": True,
                                }
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(save_resp.status_code, 200)
        exam = Exam.objects.get(pk=save_resp.json()["exam_id"])
        self.assertEqual(exam.state, ExamState.DRAFT)

        rostered_ids = set(ExamList.objects.filter(exam=exam).values_list("cedula_id", flat=True))
        self.assertIn(stu_a1.id_number, rostered_ids)
        self.assertIn(stu_a2.id_number, rostered_ids)

        detail_resp = self.client.get(reverse("assessments:exam_detail", args=[exam.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, stu_a1.full_name)
        self.assertContains(detail_resp, stu_a2.full_name)
        self.assertGreaterEqual(detail_resp.context["roster_count"], 2)

    def test_minimum_0_1_points_enforced_across_saving_and_grading(self):
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()

        # 0-point question rejected
        resp_zero_q = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Pregunta 0 pts",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 0, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_zero_q.status_code, 400)
        self.assertIn("0,50", resp_zero_q.json().get("error", ""))

        # 0.05-point question rejected
        resp_below_min = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Pregunta 0.05 pts",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 0.05, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_below_min.status_code, 400)

        # 0-total-point exam (no questions) rejected on explicit save
        resp_zero_total = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Sin preguntas",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "sections": [
                        {
                            "title": "Solo multimedia",
                            "media": [{"kind": "imagen", "url": "https://example.com/x.png", "title": "X"}],
                            "questions": [],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_zero_total.status_code, 400)
        self.assertIn("0 puntos totales", resp_zero_total.json().get("error", ""))

        # Non-0,50 decimals (0.10, 1.67, 1.85) are rejected; 0.50-step questions succeed (0.50 + 4.50 = 5.00)
        resp_invalid_dec = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Pregunta 1.67 pts",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "max_score": "5,00",
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 1.67, "answer": True},
                                {"type": "truefalse", "prompt": "P2", "points": 3.33, "answer": False},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_invalid_dec.status_code, 400)
        self.assertIn("0,50", resp_invalid_dec.json().get("error", ""))

        resp_min_ok = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Pregunta 0.50 pts",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "max_score": "5,00",
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "Mínimo", "points": 0.5, "answer": True},
                                {"type": "truefalse", "prompt": "Resto", "points": 4.5, "answer": False},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_min_ok.status_code, 200)
        saved_exam = Exam.objects.get(pk=resp_min_ok.json()["exam_id"])
        self.assertEqual(
            saved_exam.questions.order_by("order_index").first().max_points,
            Decimal("0.50"),
        )

        # QuestionForm enforces >= 0.50 and strict 0.50 half-steps
        bad_form = QuestionForm(
            data={
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": "Prueba",
                "max_points": "1.67",
                "correct_answer": "Verdadero",
            }
        )
        self.assertFalse(bad_form.is_valid())
        self.assertIn("max_points", bad_form.errors)

        # Grading rejects 0-point exam (no questions) and <0.1 question points
        now = timezone.now()
        stu = Student.objects.create(
            id_number="32000001",
            first_name="Elena",
            last_name="Estévez",
            grade="4to Año",
            section="A",
        )
        zero_exam = Exam.objects.create(
            creator=self.educator,
            title="Examen 0 pts",
            start_window=now - timedelta(hours=1),
            end_window=now + timedelta(hours=1),
            duration_minutes=30,
            state=ExamState.DEPLOYED,
        )
        zero_sub = Submission.objects.create(
            exam=zero_exam,
            student=stu,
            status=SubmissionStatus.SUBMITTED,
            submitted_at=now,
        )
        with self.assertRaises(InvalidGrade):
            grade_submission(submission=zero_sub, educator=self.educator, score=Decimal("0"))

        Question.objects.create(
            exam=zero_exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Sub-min",
            max_points=Decimal("0.05"),
            order_index=1,
        )
        with self.assertRaises(InvalidGrade):
            grade_submission(submission=zero_sub, educator=self.educator, score=Decimal("0.05"))

    def test_twenty_point_maximum_scale_enforced_and_displayed_across_views(self):
        from assessments.forms import QuestionFormSet

        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()

        # Creator HTML exposes clean Nota máxima (default 20,00) without scale/late clutter
        creator_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=creator"
        )
        self.assertEqual(creator_resp.status_code, 200)
        self.assertContains(creator_resp, 'id="creator-max-score"')
        self.assertContains(creator_resp, 'value="20,00"')
        self.assertContains(creator_resp, ">Nota máxima</label>")
        self.assertNotContains(creator_resp, "Nota máxima (escala)")
        self.assertNotContains(creator_resp, "Por defecto 20,00")
        self.assertNotContains(creator_resp, 'id="creator-max-score-display"')
        self.assertNotContains(creator_resp, "Permitir entregas después de la fecha")
        self.assertNotContains(creator_resp, 'id="creator-allow-late"')
        self.assertContains(creator_resp, 'id="creator-publish-btn"')
        self.assertContains(creator_resp, "creator-publish-disabled")

        # Single question > 20 pts (25 pts) rejected under fixed-threshold system
        resp_single_over = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Pregunta_peso_25",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "max_score": "20,00",
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "Peso alto", "points": 25, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_single_over.status_code, 400)

        # Unbalanced sum (12 + 10 = 22 != 20.00) is rejected on explicit save/publish
        resp_sum_over = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Suma_sobre_20",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 30,
                    "max_score": "20,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 12, "answer": True},
                                {"type": "truefalse", "prompt": "P2", "points": 10, "answer": False},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_sum_over.status_code, 400)

        # Non-standard max_score threshold (e.g. 12,00 or 50,00) is rejected
        for bad_threshold in ("12,00", "25,00", "50,00", "100,00"):
            resp_bad_t = self.client.post(
                save_url,
                data=json.dumps(
                    {
                        "title": "Umbral_invalido",
                        "subject": "Programación",
                        "grade": "4to Año",
                        "section": "A",
                        "date": today_iso,
                        "duration": 30,
                        "max_score": bad_threshold,
                        "sections": [
                            {
                                "title": "General",
                                "questions": [
                                    {"type": "truefalse", "prompt": "P1", "points": 5, "answer": True}
                                ],
                            }
                        ],
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(resp_bad_t.status_code, 400, f"Should reject threshold {bad_threshold}")

        # Accept exact 20,00-point exam (10 + 10)
        resp_ok_20 = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Evaluación Escala 20",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 45,
                    "max_score": "20,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "Bloque 1",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 10, "answer": True},
                                {"type": "short", "prompt": "P2", "points": 10, "answer": "Criterio"},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp_ok_20.status_code, 200)
        exam_20 = Exam.objects.get(pk=resp_ok_20.json()["exam_id"])
        self.assertEqual(exam_20.state, ExamState.DEPLOYED)

        # Header & summary display standardized two-decimal format (20,00 pts · Escala 20,00)
        detail_resp = self.client.get(reverse("assessments:exam_detail", args=[exam_20.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "20,00 pts · Escala 20,00")

        # QuestionForm enforces <= 20.00 ceiling and >= 0.10 floor
        high_q_form = QuestionForm(
            data={
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": "Peso 25",
                "max_points": "25.00",
                "correct_answer": "Verdadero",
            }
        )
        self.assertFalse(high_q_form.is_valid())

        valid_formset = QuestionFormSet(
            data={
                "form-TOTAL_FORMS": "2",
                "form-INITIAL_FORMS": "0",
                "form-MIN_NUM_FORMS": "0",
                "form-MAX_NUM_FORMS": "1000",
                "form-0-question_type": QuestionType.TRUE_FALSE,
                "form-0-prompt_content": "P1",
                "form-0-max_points": "10.00",
                "form-0-correct_answer": "Verdadero",
                "form-1-question_type": QuestionType.TRUE_FALSE,
                "form-1-prompt_content": "P2",
                "form-1-max_points": "10.00",
                "form-1-correct_answer": "Falso",
            }
        )
        self.assertTrue(valid_formset.is_valid())

        # Balanced draft on 15.00 threshold publishes cleanly
        now = timezone.now()
        draft_15 = create_exam(
            creator=self.educator,
            title="Borrador 15 pts",
            subject="Programación",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("15.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "P1",
                    "max_points": Decimal("15.00"),
                    "correct_answer_payload": {"answer": "true"},
                }
            ],
        )
        self.assertEqual(draft_15.max_score, Decimal("15.00"))

    def test_raw_or_incomplete_draft_cannot_be_published_in_ui_or_backend(self):
        save_url = reverse("assessments:exam_save_api")
        # 1) Raw autosaved draft ("Borrador sin título")
        auto_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "",
                    "subject": "",
                    "grade": "",
                    "section": "",
                    "autosave": True,
                    "questions": [{"type": "short", "prompt": "Avance", "points": 5}],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(auto_resp.status_code, 200)
        raw_draft = Exam.objects.get(pk=auto_resp.json()["exam_id"])
        self.assertEqual(raw_draft.state, ExamState.DRAFT)

        # UI disables Publicar button and displays draft completion notice
        detail_resp = self.client.get(reverse("assessments:exam_detail", args=[raw_draft.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode("utf-8")
        pub_btn = re.search(r'<button[^>]+id="exam-publish-btn"[^>]*>', detail_html)
        self.assertIsNotNone(pub_btn)
        self.assertIn("disabled", pub_btn.group(0))
        self.assertIn("creator-publish-disabled", pub_btn.group(0))
        self.assertIn("data-draft-publish-blocked", detail_html)

        # Direct POST to exam_deploy refuses to publish raw draft
        deploy_resp = self.client.post(reverse("assessments:exam_deploy", args=[raw_draft.pk]))
        self.assertEqual(deploy_resp.status_code, 302)
        raw_draft.refresh_from_db()
        self.assertEqual(raw_draft.state, ExamState.DRAFT)

        # 2) Draft with empty section is also blocked from publishing
        now = timezone.now()
        empty_sec_draft = create_exam(
            creator=self.educator,
            title="Borrador sección vacía",
            subject="Programación",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("10.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "P1",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {"answer": "true"},
                }
            ],
        )
        create_section(exam=empty_sec_draft, educator=self.educator, title="Sección sin preguntas")
        empty_detail = self.client.get(reverse("assessments:exam_detail", args=[empty_sec_draft.pk]))
        self.assertEqual(empty_detail.status_code, 200)
        self.assertIn("data-draft-publish-blocked", empty_detail.content.decode("utf-8"))
        with self.assertRaises(InvalidExam):
            deploy_exam(exam=empty_sec_draft, educator=self.educator)

        # 3) Draft with missing criteria on short-answer question is blocked
        no_criteria_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Borrador sin criterio",
                    "subject": "Programación",
                    "grade": "4to Año",
                    "section": "A",
                    "date": timezone.localdate().isoformat(),
                    "duration": 45,
                    "max_score": "5,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "General",
                            "questions": [
                                {"type": "short", "prompt": "Explica", "points": 5, "answer": ""}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(no_criteria_resp.status_code, 200)
        no_criteria_exam = Exam.objects.get(pk=no_criteria_resp.json()["exam_id"])
        with self.assertRaises(InvalidExam):
            deploy_exam(exam=no_criteria_exam, educator=self.educator)
