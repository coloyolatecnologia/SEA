import json
import re
from datetime import timedelta
from decimal import Decimal

from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from assessments.forms import ExamForm
from assessments.models import (
    TRASH_RETENTION_DAYS,
    AcademicGroup,
    Exam,
    ExamAuditAction,
    ExamAuditLog,
    ExamList,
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
from assessments.use_cases.authoring import (
    create_exam,
    delete_exam,
    deploy_exam,
    expire_stale_trashed_exams,
)
from assessments.use_cases.content import create_section, update_section
from assessments.use_cases.exceptions import InvalidExam, InvalidGrade
from assessments.use_cases.grading import grade_submission


class EducatorUIRefinementsAndTrashAuditTests(TestCase):
    def setUp(self):
        self.educator = User.objects.create_user(
            email="docente.ui@loyola.edu",
            password="Password123!",
            first_name="Germán",
            last_name="Damas",
            role=UserRole.EDUCATOR,
        )
        self.other_educator = User.objects.create_user(
            email="otro.docente@loyola.edu",
            password="Password123!",
            first_name="María",
            last_name="Rodríguez",
            role=UserRole.EDUCATOR,
        )
        self.student = Student.objects.create(
            id_number="30555666",
            first_name="Carlos",
            last_name="Méndez",
            grade="4to Año",
            section="A",
        )
        now = timezone.now()
        self.draft_exam = create_exam(
            creator=self.educator,
            title="Evaluación Integral Borrador",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timedelta(hours=3),
            duration_minutes=45,
            questions=[
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": "¿Cuál es la primera fase de un proyecto?",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {
                        "ui_type": "simple",
                        "options": [
                            {"key": "A", "text": "Diagnóstico"},
                            {"key": "B", "text": "Cierre"},
                        ],
                        "answer": "A",
                    },
                },
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Un prototipo permite validar hipótesis.",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {
                        "ui_type": "truefalse",
                        "answer": "true",
                    },
                },
            ],
        )
        self.client.force_login(self.educator)

    def test_exam_detail_decluttered_header_polished_link_monitoreo_and_readonly_content(self):
        resp = self.client.get(reverse("assessments:exam_detail", args=[self.draft_exam.pk]))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        # 1. Polished student link card hides raw URL, removes "Se activa al publicar", and groups copy & open actions cleanly
        self.assertIn('id="student-link-card"', html)
        self.assertIn('id="exam-link" class="hidden"', html)
        self.assertIn('data-copy-target="exam-link"', html)
        self.assertIn("data-student-link-actions", html)
        self.assertNotIn("Se activa al publicar", html)
        self.assertNotIn('<code id="exam-link"', html)

        # 2. Historial consolidated into Monitoreo (no separate Historial tab/panel)
        self.assertNotIn('data-eval-tab="list"', html)
        self.assertNotIn('id="eval-subview-list"', html)
        self.assertIn('data-eval-tab="monitor"', html)
        self.assertIn('data-monitor-history-body', html)
        # Monitoreo panel is visible by default (not hidden)
        monitor_tag = re.search(r'<div[^>]+id="eval-subview-monitor"[^>]*>', html)
        self.assertIsNotNone(monitor_tag)
        self.assertNotIn("hidden", monitor_tag.group(0))

        # 3. Action buttons relocated out of <header> into dedicated #exam-header-actions toolbar
        header_end = html.index("</header>")
        actions_pos = html.index('id="exam-header-actions"')
        self.assertGreater(actions_pos, header_end)

        # 4. Contenido is strictly read-only even for draft exams (zero edit forms inside panel)
        content_start = html.index('id="eval-subview-content"')
        roster_start = html.index('id="eval-subview-roster"')
        content_block = html[content_start:roster_start]
        self.assertIn('data-readonly-preview="true"', content_block)
        self.assertIn("¿Cuál es la primera fase de un proyecto?", content_block)
        self.assertIn("Diagnóstico", content_block)
        self.assertNotIn("<form", content_block)
        self.assertNotIn("Editar pregunta", content_block)
        self.assertNotIn("Agregar pregunta", content_block)
        self.assertNotIn("Editar sección", content_block)

    def test_dashboard_consolidates_historial_into_monitoreo_and_hides_creator_token(self):
        resp = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")

        # 2. Dashboard Evaluaciones removes separate Historial tab and exposes Monitoreo + Papelera
        self.assertNotIn('id="subtab-btn-list"', html)
        self.assertNotIn('id="eval-subview-list"', html)
        self.assertIn('id="subtab-btn-monitor"', html)
        self.assertIn('id="subtab-btn-trash"', html)
        self.assertIn('id="eval-subview-trash"', html)
        # Both evaluations table and live submissions table live inside eval-subview-monitor
        # and the obsolete inline eval-subview-grading panel has been completely removed
        self.assertNotIn('id="eval-subview-grading"', html)
        monitor_start = html.index('id="eval-subview-monitor"')
        trash_start = html.index('id="eval-subview-trash"')
        monitor_block = html[monitor_start:trash_start]
        self.assertIn('id="history-exams-tbody"', monitor_block)
        self.assertIn('id="monitor-submissions-tbody"', monitor_block)

        # 7. Internal TOKEN field is completely hidden on main exam creation form
        self.assertNotIn('id="creator-token"', html)
        self.assertNotIn('for="creator-token"', html)

        # Creating a draft via API still generates an internal link_token behind the scenes
        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Prueba con Token Interno",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": timezone.localdate().isoformat(),
                    "duration": 30,
                    "max_score": "5,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "Sección 1",
                            "questions": [
                                {
                                    "type": "truefalse",
                                    "prompt": "Token gestionado internamente.",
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
        created = Exam.objects.get(pk=save_resp.json()["exam_id"])
        self.assertTrue(bool(created.link_token))
        self.assertGreaterEqual(len(created.link_token), 20)

    def test_auto_dismiss_5000ms_banners_on_educator_and_student_exam_start(self):
        # Educator action produces auto-dismissing 5000ms green notification banner
        deploy_resp = self.client.post(
            reverse("assessments:exam_deploy", args=[self.draft_exam.pk]),
            follow=True,
        )
        self.assertEqual(deploy_resp.status_code, 200)
        self.assertContains(deploy_resp, 'data-auto-dismiss="5000"')
        self.assertContains(deploy_resp, "loyola-success-banner")

        # Student starts exam -> green status banner has data-auto-dismiss="5000"
        self.draft_exam.refresh_from_db()
        student_client = self.client_class()
        start_resp = student_client.post(
            reverse("assessments:student_entry", args=[self.draft_exam.link_token]),
            {"cedula": self.student.id_number},
            follow=True,
        )
        self.assertEqual(start_resp.status_code, 200)
        self.assertContains(start_resp, "Tu intento ha comenzado")
        self.assertContains(start_resp, 'data-auto-dismiss="5000"')
        self.assertContains(start_resp, "loyola-success-banner")

    def test_14_day_trash_bin_restore_and_post_expiry_database_audit_retention(self):
        exam = deploy_exam(exam=self.draft_exam, educator=self.educator)
        sub = Submission.objects.create(
            exam=exam,
            student=self.student,
            status=SubmissionStatus.IN_PROGRESS,
        )
        question_ids = list(exam.questions.values_list("pk", flat=True))

        # 1. Delete moves exam to Trash for 14 days (does NOT hard-delete)
        del_resp = self.client.post(
            reverse("assessments:exam_delete", args=[exam.pk]),
            follow=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertContains(del_resp, "papelera")
        self.assertContains(del_resp, 'data-auto-dismiss="5000"')

        exam.refresh_from_db()
        sub.refresh_from_db()
        self.assertIsNotNone(exam.deleted_at)
        self.assertEqual(exam.deleted_by_id, self.educator.pk)
        self.assertIsNotNone(exam.trash_expires_at)
        self.assertAlmostEqual(
            (exam.trash_expires_at - exam.deleted_at).total_seconds(),
            TRASH_RETENTION_DAYS * 86400,
            delta=5,
        )
        self.assertTrue(exam.is_in_trash)
        self.assertFalse(exam.is_active)
        # Active in-progress attempt is cleanly closed when exam is trashed
        self.assertNotEqual(sub.status, SubmissionStatus.IN_PROGRESS)
        # Audit log created
        self.assertTrue(
            ExamAuditLog.objects.filter(
                exam=exam, action=ExamAuditAction.TRASHED, actor=self.educator
            ).exists()
        )

        # Hidden from active queries, detail view (404), and student link (404)
        self.assertFalse(Exam.objects.active().filter(pk=exam.pk).exists())
        self.assertTrue(Exam.objects.in_trash().filter(pk=exam.pk).exists())
        self.assertEqual(
            self.client.get(reverse("assessments:exam_detail", args=[exam.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("assessments:student_entry", args=[exam.link_token])
            ).status_code,
            404,
        )

        # Visible in Educator Papelera UI with Restore form
        dash_resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        )
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, f'data-trashed-exam-id="{exam.pk}"')
        self.assertContains(
            dash_resp, reverse("assessments:exam_restore", args=[exam.pk])
        )

        # Other educator cannot restore someone else's trashed exam
        other_client = self.client_class()
        other_client.force_login(self.other_educator)
        self.assertEqual(
            other_client.post(
                reverse("assessments:exam_restore", args=[exam.pk])
            ).status_code,
            404,
        )

        # 2. Restore within 14 days brings exam back cleanly with all data intact
        restore_resp = self.client.post(
            reverse("assessments:exam_restore", args=[exam.pk]),
            follow=True,
        )
        self.assertEqual(restore_resp.status_code, 200)
        exam.refresh_from_db()
        self.assertIsNone(exam.deleted_at)
        self.assertIsNone(exam.trash_expires_at)
        self.assertEqual(exam.restored_by_id, self.educator.pk)
        self.assertIsNotNone(exam.restored_at)
        self.assertTrue(Exam.objects.active().filter(pk=exam.pk).exists())
        self.assertEqual(
            list(exam.questions.values_list("pk", flat=True)), question_ids
        )
        self.assertTrue(
            ExamAuditLog.objects.filter(
                exam=exam, action=ExamAuditAction.RESTORED, actor=self.educator
            ).exists()
        )

        # 3. Delete again and advance beyond 14-day window -> disappears from Trash & Active,
        #    cannot be restored, yet ALL records stay preserved in DB for auditing
        self.client.post(reverse("assessments:exam_delete", args=[exam.pk]))
        past_deleted = timezone.now() - timedelta(days=TRASH_RETENTION_DAYS + 1)
        past_expiry = past_deleted + timedelta(days=TRASH_RETENTION_DAYS)
        Exam.objects.filter(pk=exam.pk).update(
            deleted_at=past_deleted,
            trash_expires_at=past_expiry,
        )

        expired_cnt = expire_stale_trashed_exams()
        self.assertEqual(expired_cnt, 1)

        exam.refresh_from_db()
        self.assertIsNotNone(exam.purged_at)
        self.assertTrue(exam.is_trash_expired)
        self.assertFalse(Exam.objects.active().filter(pk=exam.pk).exists())
        self.assertFalse(Exam.objects.in_trash().filter(pk=exam.pk).exists())
        self.assertTrue(Exam.objects.expired_trash().filter(pk=exam.pk).exists())

        # Not shown in Trash UI anymore
        dash_after = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        )
        self.assertNotContains(dash_after, f'data-trashed-exam-id="{exam.pk}"')

        # Restore attempt after 14 days is rejected cleanly
        late_restore = self.client.post(
            reverse("assessments:exam_restore", args=[exam.pk]),
            follow=True,
        )
        self.assertEqual(late_restore.status_code, 200)
        self.assertContains(late_restore, "expiró")
        exam.refresh_from_db()
        self.assertIsNotNone(exam.deleted_at)

        # Full database records & audit trail remain intact forever
        self.assertTrue(Exam.objects.filter(pk=exam.pk).exists())
        self.assertEqual(Question.objects.filter(exam_id=exam.pk).count(), len(question_ids))
        self.assertEqual(Submission.objects.filter(exam_id=exam.pk).count(), 1)
        self.assertTrue(
            ExamAuditLog.objects.filter(
                exam=exam, action=ExamAuditAction.TRASH_EXPIRED
            ).exists()
        )

    def test_section_selector_todas_expansion_and_multisection_nomina_on_publish(self):
        # Register high school and elementary catalog groups (A, B, C)
        g_hs_a = AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="A")
        AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="B")
        AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="C")
        g_el_a = AcademicGroup.objects.create(level="Educación Primaria", grade="5to Grado", section="A")
        AcademicGroup.objects.create(level="Educación Primaria", grade="5to Grado", section="B")
        AcademicGroup.objects.create(level="Educación Primaria", grade="5to Grado", section="C")

        # Even if educator is assigned one section in a grade, creator exposes A, B, C (and Todas) for that assigned grade
        self.educator.academic_groups.add(g_hs_a, g_el_a)

        # Create students in sections A, B, and C of 4to Año (plus one in 5to Grado B/C)
        stu_a = self.student  # already in 4to Año A
        stu_b = Student.objects.create(
            id_number="30666777",
            first_name="Lucía",
            last_name="Paredes",
            grade="4to Año",
            section="B",
        )
        stu_c = Student.objects.create(
            id_number="30777888",
            first_name="Mateo",
            last_name="Rojas",
            grade="4to Año",
            section="C",
        )
        stu_other = Student.objects.create(
            id_number="30888999",
            first_name="Sofía",
            last_name="Silva",
            grade="5to Grado",
            section="B",
        )

        # Creator dashboard exposes A, B, C for both assigned high school year and elementary grade
        dash_resp = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        creator_map = dash_resp.context["creator_sections_by_year"]
        self.assertEqual(creator_map["4to Año"][:3], ["A", "B", "C"])
        self.assertEqual(creator_map["5to Grado"][:3], ["A", "B", "C"])
        self.assertContains(dash_resp, 'id="creator-sections-chips"')

        # Classic ExamForm exposes A, B, C without "Todas"
        classic_resp = self.client.get(f"{reverse('assessments:exam_create')}?classic=1")
        self.assertEqual(classic_resp.status_code, 200)
        sec_choices = dict(classic_resp.context["exam_form"].fields["section"].choices)
        self.assertIn("A", sec_choices)
        self.assertIn("B", sec_choices)
        self.assertIn("C", sec_choices)
        self.assertNotIn("TODAS", sec_choices)
        self.assertNotIn("Todas", sec_choices.values())

        # Save & publish exam with section="Todas" -> expands to "A,B,C" (never stored as "Todas")
        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Evaluación General Todas las Secciones",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "Todas",
                    "date": timezone.localdate().isoformat(),
                    "duration": 45,
                    "publish": True,
                    "sections": [
                        {
                            "title": "Sección 1",
                            "questions": [
                                {
                                    "type": "truefalse",
                                    "prompt": "Aplica a las tres secciones.",
                                    "points": 20,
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
        body = save_resp.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["published"])
        self.assertEqual(body["section"], "A,B,C")
        self.assertEqual(body["section_list"], ["A", "B", "C"])
        self.assertEqual(body["roster_count"], 3)

        published_exam = Exam.objects.get(pk=body["exam_id"])
        self.assertEqual(published_exam.state, ExamState.DEPLOYED)
        self.assertEqual(published_exam.section, "A,B,C")
        self.assertNotIn("Todas", published_exam.section)

        # NÓMINA is populated with all students from sections A, B, and C (and excludes 5to Grado)
        rostered_ids = set(
            ExamList.objects.filter(exam=published_exam).values_list("cedula_id", flat=True)
        )
        self.assertEqual(rostered_ids, {stu_a.id_number, stu_b.id_number, stu_c.id_number})
        self.assertNotIn(stu_other.id_number, rostered_ids)

        # Detail page displays "Secciones A, B, C", lists all 3 students in NÓMINA,
        # and has NO redundant post-publish deploying panel
        detail_resp = self.client.get(
            reverse("assessments:exam_detail", args=[published_exam.pk])
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "Secciones A, B, C")
        self.assertContains(detail_resp, stu_a.full_name)
        self.assertContains(detail_resp, stu_b.full_name)
        self.assertContains(detail_resp, stu_c.full_name)
        self.assertContains(detail_resp, "data-roster-section-filter")
        self.assertNotContains(detail_resp, 'id="exam-deploy-sections-panel"')
        self.assertNotContains(detail_resp, "Desplegar a otras secciones")

        # Students from A, B, and C can all enter using the published link
        for stu in (stu_a, stu_b, stu_c):
            stu_client = self.client_class()
            entry_resp = stu_client.post(
                reverse("assessments:student_entry", args=[published_exam.link_token]),
                {"cedula": stu.id_number},
            )
            self.assertEqual(entry_resp.status_code, 302)

    def test_student_take_view_framed_title_sidebar_meta_and_right_aligned_points(self):
        deployed = deploy_exam(exam=self.draft_exam, educator=self.educator)
        stu_client = self.client_class()
        entry_resp = stu_client.post(
            reverse("assessments:student_entry", args=[deployed.link_token]),
            {"cedula": self.student.id_number},
        )
        self.assertEqual(entry_resp.status_code, 302)

        take_resp = stu_client.get(
            reverse("assessments:student_take", args=[deployed.link_token])
        )
        self.assertEqual(take_resp.status_code, 200)
        html = take_resp.content.decode("utf-8")

        # 1) Exam title lives inside its own dedicated framed container at the bottom of .exam-header
        header_match = re.search(
            r'<div class="exam-header">(.*?)<div class="exam-content">',
            html,
            re.S,
        )
        self.assertIsNotNone(header_match)
        header_html = header_match.group(1)
        self.assertIn("data-exam-title-frame", header_html)
        self.assertIn("exam-title-heading", header_html)
        self.assertIn(deployed.title, header_html)
        # Secondary metadata (question count / total points) was moved OUT of the header
        self.assertNotIn("pregunta", header_html)
        self.assertNotIn("puntos", header_html)

        # 2) Secondary metadata sits at the top of .sidebar-card directly above .timer-block
        sidebar_idx = html.index('class="card sidebar-card"')
        meta_idx = html.index("data-exam-sidebar-meta", sidebar_idx)
        timer_idx = html.index('class="timer-block"', sidebar_idx)
        self.assertLess(meta_idx, timer_idx)
        meta_slice = html[meta_idx:timer_idx]
        self.assertIn("2 preguntas", meta_slice)
        self.assertIn("puntos", meta_slice)

        # 3) Question card header places number + type badge on left and points-pill aligned on right
        head_match = re.search(
            r'<div class="question-card-head">(.*?)</div>\s*(?:<h2|<div class="question-prompt"|<div class="attached-media-inline")',
            html,
            re.S,
        )
        self.assertIsNotNone(head_match)
        head_html = head_match.group(1)
        self.assertIn('class="question-card-head-main"', head_html)
        self.assertLess(
            head_html.index('class="question-number"'),
            head_html.index('class="question-type-badge"'),
        )
        self.assertLess(
            head_html.index('class="question-type-badge"'),
            head_html.index('class="points-pill"'),
        )

    def test_creator_merges_duplicate_or_similar_section_names(self):
        AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="A")
        save_resp = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Prueba Secciones Unificadas",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": timezone.localdate().isoformat(),
                    "duration": 45,
                    "sections": [
                        {
                            "title": "Comprensión Lectora",
                            "media": [
                                {"kind": "imagen", "url": "https://example.com/a.png", "title": "Img A"}
                            ],
                            "questions": [
                                {"type": "truefalse", "prompt": "Pregunta 1", "points": 5, "answer": True}
                            ],
                        },
                        {
                            "title": "  comprension-lectora!  ",
                            "media": [
                                {"kind": "imagen", "url": "https://example.com/b.png", "title": "Img B"}
                            ],
                            "questions": [
                                {"type": "truefalse", "prompt": "Pregunta 2", "points": 5, "answer": False}
                            ],
                        },
                        {
                            "title": "COMPRENSIÓN_LECTORA.",
                            "questions": [
                                {"type": "short", "prompt": "Pregunta 3", "points": 5, "answer": "Texto"}
                            ],
                        },
                        {
                            "title": "Parte 2",
                            "questions": [
                                {"type": "truefalse", "prompt": "Pregunta 4", "points": 5, "answer": True}
                            ],
                        },
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(save_resp.status_code, 200)
        body = save_resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["merged_sections"], 2)
        self.assertEqual(body["sections"], ["Comprensión Lectora", "Parte 2"])

        exam = Exam.objects.get(pk=body["exam_id"])
        sections = list(exam.sections.order_by("order_index", "pk"))
        self.assertEqual(len(sections), 2)
        self.assertEqual(sections[0].questions.count(), 3)
        self.assertEqual(sections[0].media.count(), 2)
        self.assertEqual(sections[1].questions.count(), 1)

        # Direct use cases (create_section / update_section) also unify similar section names
        reused = create_section(
            exam=exam,
            educator=self.educator,
            title="  COMPRENSION   LECTORA? ",
        )
        self.assertEqual(reused.pk, sections[0].pk)
        self.assertEqual(exam.sections.count(), 2)

        merged_on_rename = update_section(
            section=sections[1],
            educator=self.educator,
            title="comprension_lectora",
        )
        self.assertEqual(merged_on_rename.pk, sections[0].pk)
        self.assertEqual(exam.sections.count(), 1)
        self.assertEqual(sections[0].questions.count(), 4)

    def test_exam_title_allows_only_letters_accents_digits_spaces_underscore_period(self):
        AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="A")
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()
        valid_title = "Evaluación_Unidad_4.2 Ñandú 2026"

        # Valid title with accents, ñ, digits, spaces, underscore, period succeeds
        ok_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": valid_title,
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 45,
                    "max_score": "5,00",
                    "sections": [
                        {
                            "title": "Bloque 1",
                            "questions": [
                                {"type": "truefalse", "prompt": "Enunciado", "points": 5, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["title"], valid_title)

        # Invalid special characters are rejected across API, use case, and ExamForm
        for bad_title in (
            "Examen - Unidad 1",
            "Evaluación (ITP)",
            "Prueba #1!",
            "Tema: Redes / Web",
            "Examen @2026 & más",
        ):
            bad_resp = self.client.post(
                save_url,
                data=json.dumps(
                    {
                        "title": bad_title,
                        "subject": "ITP",
                        "grade": "4to Año",
                        "section": "A",
                        "date": today_iso,
                        "duration": 45,
                        "max_score": "5,00",
                        "sections": [
                            {
                                "title": "Bloque 1",
                                "questions": [
                                    {"type": "truefalse", "prompt": "Enunciado", "points": 5, "answer": True}
                                ],
                            }
                        ],
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(bad_resp.status_code, 400, f"Should reject {bad_title!r}")
            self.assertIn("guion bajo (_)", bad_resp.json().get("error", ""))

            with self.assertRaises(InvalidExam):
                create_exam(
                    creator=self.educator,
                    title=bad_title,
                    subject="ITP",
                    grade="4to Año",
                    section="A",
                    start_window=timezone.now(),
                    end_window=timezone.now() + timedelta(hours=2),
                    duration_minutes=30,
                    max_score=Decimal("5.00"),
                    questions=[
                        {
                            "question_type": QuestionType.TRUE_FALSE,
                            "prompt_content": "P1",
                            "max_points": Decimal("5.00"),
                            "correct_answer_payload": {"answer": "true"},
                        }
                    ],
                )

            form = ExamForm(
                data={
                    "title": bad_title,
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "start_window": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M"),
                    "end_window": timezone.localtime(timezone.now() + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
                    "duration_minutes": "45",
                }
            )
            self.assertFalse(form.is_valid())
            self.assertIn("title", form.errors)

        # Autosave sanitizes disallowed chars cleanly rather than returning 400
        auto_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "autosave": True,
                    "title": "Borrador (Prueba) #1!",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 45,
                    "sections": [],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(auto_resp.status_code, 200)
        self.assertEqual(auto_resp.json()["title"], "Borrador Prueba 1")

    def test_question_points_spinners_hidden_in_css_and_creator_markup(self):
        base_css = (Path(settings.BASE_DIR) / "static" / "css" / "base.css").read_text(encoding="utf-8")
        self.assertIn("input[type=\"number\"][data-points]::-webkit-inner-spin-button", base_css)
        self.assertIn("input[type=\"number\"][data-points]::-webkit-outer-spin-button", base_css)
        self.assertIn("appearance: textfield;", base_css)

        builder_js = (Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js").read_text(encoding="utf-8")
        self.assertIn("no-number-spinner", builder_js)

        dash_resp = self.client.get(reverse("assessments:educator_dashboard") + "?view=creator")
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, "-webkit-inner-spin-button")
        self.assertContains(dash_resp, "appearance: textfield")

    def test_auto_graded_questions_locked_and_dynamic_point_ceiling_below_20(self):
        now = timezone.now()
        # 3 questions x 5 pts = 15 pts total (below 20-pt cap)
        exam_15 = create_exam(
            creator=self.educator,
            title="Evaluacion_15_Puntos.1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=40,
            max_score=Decimal("15.00"),
            questions=[
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": "Selección simple 5 pts",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "simple",
                        "options": [
                            {"key": "A", "text": "HTTP"},
                            {"key": "B", "text": "HTTPS"},
                        ],
                        "answer": "B",
                    },
                },
                {
                    "question_type": QuestionType.ESSAY,
                    "prompt_content": "Emparejamiento 5 pts",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "matching",
                        "pairs": [
                            {"left": "CPU", "right": "Procesador"},
                            {"left": "RAM", "right": "Memoria"},
                        ],
                    },
                },
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Respuesta corta abierta 5 pts",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "short",
                        "answer": "Explicación esperada",
                    },
                },
            ],
        )
        q_mc, q_matching, q_short = list(exam_15.questions.order_by("order_index", "pk"))
        exam_15 = deploy_exam(exam=exam_15, educator=self.educator)

        sub = Submission.objects.create(
            exam=exam_15,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=15),
            submitted_at=now - timedelta(minutes=2),
        )
        # Student gets MC right (+5), Matching wrong (+0), Short answer pending manual
        StudentAnswer.objects.create(
            submission=sub,
            question=q_mc,
            student_response_payload={"value": "B"},
        )
        StudentAnswer.objects.create(
            submission=sub,
            question=q_matching,
            student_response_payload={"value": json.dumps({"a1": "b2", "a2": "b1"})},
        )
        StudentAnswer.objects.create(
            submission=sub,
            question=q_short,
            student_response_payload={"value": "Respuesta abierta del estudiante"},
        )

        # Detailed grading screen keeps auto-graded questions non-editable without developer lock labels,
        # shows Calificación Final EXACTLY ONCE above the score box (no duplicate heading), and renames Retroalimentación to Nota
        grade_url = reverse("assessments:submission_grade", args=[exam_15.pk, sub.pk])
        grade_resp = self.client.get(grade_url)
        self.assertEqual(grade_resp.status_code, 200)
        grade_html = grade_resp.content.decode("utf-8")
        aside_match = re.search(r'<aside[^>]*lg:sticky[^>]*>(.*?)</aside>', grade_html, re.S)
        self.assertIsNotNone(aside_match)
        self.assertEqual(aside_match.group(1).lower().count("calificación final"), 1)
        self.assertContains(grade_resp, ">Calificación Final</label>")
        self.assertNotContains(grade_resp, ">Calificación Final</h3>")
        self.assertNotContains(grade_resp, "Calificación Final (/20)")
        self.assertNotContains(grade_resp, "Calificación Final (/15)")
        self.assertNotContains(grade_resp, "Auto-calificada · Bloqueada")
        self.assertNotContains(grade_resp, "Auto-calificado (bloqueado)")
        self.assertNotContains(grade_resp, "Preguntas manuales")
        self.assertNotContains(grade_resp, "Puntaje máximo de esta evaluación")
        self.assertNotContains(grade_resp, "Máximo de esta evaluación")
        self.assertNotContains(grade_resp, "Calculada automáticamente")
        self.assertNotContains(grade_resp, "Retroalimentación")
        self.assertContains(grade_resp, ">Nota</label>")
        self.assertContains(grade_resp, 'data-autograded-question="true"')
        self.assertContains(grade_resp, 'data-locked-final-score="true"')
        self.assertContains(grade_resp, 'readonly="readonly"')
        self.assertContains(grade_resp, f'name="manual_score_{q_short.pk}"')
        self.assertNotContains(grade_resp, f'name="manual_score_{q_mc.pk}"')
        self.assertNotContains(grade_resp, f'name="manual_score_{q_matching.pk}"')

        # Attempting to manually override an auto-graded question via use case or API is rejected
        for auto_q in (q_mc, q_matching):
            with self.assertRaises(InvalidGrade):
                grade_submission(
                    submission=sub,
                    educator=self.educator,
                    manual_scores={str(auto_q.pk): "5.00", str(q_short.pk): "4.00"},
                )
            bad_api = self.client.post(
                reverse("assessments:submission_grade_api", args=[sub.pk]),
                data=json.dumps({"manual_scores": {str(auto_q.pk): "5.00", str(q_short.pk): "4.00"}}),
                content_type="application/json",
            )
            self.assertEqual(bad_api.status_code, 400)
            self.assertIn("bloqueadas", bad_api.json().get("error", ""))

        # Cannot exceed actual 15-pt ceiling or undercut locked 5 auto-graded pts
        with self.assertRaises(InvalidGrade):
            grade_submission(submission=sub, educator=self.educator, score=Decimal("16.00"))
        with self.assertRaises(InvalidGrade):
            grade_submission(submission=sub, educator=self.educator, score=Decimal("3.00"))

        # Valid manual grading of the open-ended question (5 auto + 4.5 manual = 9.50 / 15,00)
        ok_api = self.client.post(
            reverse("assessments:submission_grade_api", args=[sub.pk]),
            data=json.dumps({"manual_scores": {str(q_short.pk): "4,50"}}),
            content_type="application/json",
        )
        self.assertEqual(ok_api.status_code, 200)
        ok_body = ok_api.json()
        self.assertTrue(ok_body["ok"])
        self.assertEqual(ok_body["score"], "9.50")
        self.assertEqual(ok_body["effective_max_points_es"], "15,00")

        # Detail, dashboard (Monitor/Grading/Stats), and classic Stats all display standardized two-decimal 15,00
        detail_resp = self.client.get(reverse("assessments:exam_detail", args=[exam_15.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, "15,00 pts · Escala 15,00")
        self.assertContains(detail_resp, "9,50 / 15,00")
        self.assertNotContains(detail_resp, "Edición bloqueada")
        self.assertNotContains(detail_resp, "Se activa al publicar")
        # Calificar Exámenes on exam_detail links directly to detailed submission_grade view (short/summary tab removed)
        self.assertContains(detail_resp, f'href="{grade_url}"')
        self.assertContains(detail_resp, 'data-direct-grade-link="true"')
        self.assertNotContains(detail_resp, 'id="eval-subview-grading"')

        # Direct exam_grade_direct route redirects straight to detailed submission_grade view
        direct_resp = self.client.get(reverse("assessments:exam_grade_direct", args=[exam_15.pk]))
        self.assertRedirects(direct_resp, grade_url, fetch_redirect_response=False)

        # Already-graded detailed view omits the old "Esta entrega fue calificada con..." clutter box
        graded_detail_resp = self.client.get(grade_url)
        self.assertEqual(graded_detail_resp.status_code, 200)
        self.assertNotContains(graded_detail_resp, "Esta entrega fue calificada con")
        self.assertNotContains(graded_detail_resp, "Guardar de nuevo actualiza")

        # Evaluaciones "Calificar Exámenes" links directly to detailed submission_grade view (no inline subview)
        eval_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=evaluations"
        )
        self.assertEqual(eval_resp.status_code, 200)
        eval_html = eval_resp.content.decode("utf-8")
        self.assertNotIn('id="eval-subview-grading"', eval_html)
        grading_btn_match = re.search(r'<a[^>]+id="subtab-btn-grading"[^>]*>', eval_html)
        self.assertIsNotNone(grading_btn_match)
        self.assertIn(f'href="{grade_url}"', grading_btn_match.group(0))
        self.assertIn('data-direct-grade-link="true"', grading_btn_match.group(0))
        self.assertNotIn("switchEvalSubtab('grading')", eval_html)

        # Direct educator_grade_direct route and legacy ?subview=grading redirect straight to detailed submission_grade
        direct_eval_resp = self.client.get(reverse("assessments:educator_grade_direct"))
        self.assertRedirects(direct_eval_resp, grade_url, fetch_redirect_response=False)
        legacy_grading_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=evaluations&subview=grading",
            follow=True,
        )
        self.assertEqual(legacy_grading_resp.status_code, 200)
        self.assertEqual(legacy_grading_resp.request["PATH_INFO"], grade_url)

        stats_resp = self.client.get(
            f"{reverse('assessments:educator_stats')}?classic=1&exam={exam_15.pk}"
        )
        self.assertEqual(stats_resp.status_code, 200)
        self.assertContains(stats_resp, "/ 15,00")

        # 100% auto-graded 15-pt exam on fixed 15,00 threshold: rejects manual score override
        # 2 correct (+10,00) out of 15,00 -> 10,00 / 15,00 locked
        exam_auto = create_exam(
            creator=self.educator,
            title="Auto_15_Puntos",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("15.00"),
            questions=[
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": "Selección múltiple",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "multiple",
                        "options": [
                            {"key": "A", "text": "Uno", "correct": True},
                            {"key": "B", "text": "Dos", "correct": True},
                            {"key": "C", "text": "Tres", "correct": False},
                        ],
                        "correct_keys": ["A", "B"],
                        "answer": "A",
                    },
                },
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Verdadero o falso",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "La __________ es clave.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {
                        "ui_type": "fill",
                        "answer": "práctica",
                        "options": [
                            {"text": "práctica", "correct": True},
                            {"text": "duda", "correct": False},
                        ],
                    },
                },
            ],
        )
        qa1, qa2, qa3 = list(exam_auto.questions.order_by("order_index", "pk"))
        exam_auto = deploy_exam(exam=exam_auto, educator=self.educator)
        sub_auto = Submission.objects.create(
            exam=exam_auto,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=10),
            submitted_at=now - timedelta(minutes=1),
        )
        # 2 correct (+10,00) and 1 wrong (+0,00) out of 15,00 raw -> 13,33 / 20,00 locked
        StudentAnswer.objects.create(submission=sub_auto, question=qa1, student_response_payload={"value": ["A", "B"]})
        StudentAnswer.objects.create(submission=sub_auto, question=qa2, student_response_payload={"value": "true"})
        StudentAnswer.objects.create(submission=sub_auto, question=qa3, student_response_payload={"value": "duda"})

        tamper_resp = self.client.post(
            reverse("assessments:submission_grade_api", args=[sub_auto.pk]),
            data=json.dumps({"score": "15.00"}),
            content_type="application/json",
        )
        self.assertEqual(tamper_resp.status_code, 400)
        self.assertIn("bloqueado", tamper_resp.json().get("error", ""))

        # Feedback-only save preserves locked auto-graded 10,00 / 15,00 score and valid NOTA characters
        fb_resp = self.client.post(
            reverse("assessments:submission_grade", args=[exam_auto.pk, sub_auto.pk]),
            {"final_score": "15,00", "feedback": "Buen trabajo en selección múltiple, niño_1"},
        )
        self.assertEqual(fb_resp.status_code, 302)
        sub_auto.refresh_from_db()
        self.assertEqual(sub_auto.status, SubmissionStatus.GRADED)
        self.assertEqual(sub_auto.final_score, Decimal("10.00"))
        self.assertEqual(sub_auto.raw_earned_points, Decimal("10.00"))
        self.assertEqual(sub_auto.raw_max_points, Decimal("15.00"))
        self.assertEqual(sub_auto.target_max_score, Decimal("15.00"))
        self.assertEqual(sub_auto.feedback, "Buen trabajo en selección múltiple, niño_1")

    def test_multimedia_section_has_prominent_add_resource_two_inputs_file_explorer_and_no_redundant_dropzone(self):
        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        # Section-level multimedia box does NOT render the duplicate large dropzone alongside "+ Añadir recurso"
        sec_markup_match = re.search(
            r"function sectionMediaMarkup\(\)\s*\{(.*?)\n    \}",
            builder_js,
            re.S,
        )
        self.assertIsNotNone(sec_markup_match)
        sec_markup = sec_markup_match.group(1)
        self.assertIn('data-action="add-section-media"', sec_markup)
        self.assertIn("Añadir recurso", sec_markup)
        self.assertNotIn('data-dropzone-scope="section"', sec_markup)
        self.assertNotIn("Arrastra y suelta archivos multimedia aquí", sec_markup)

        # Clicking "+ Añadir recurso" builds a resource entry with two visible inputs + file explorer button
        row_fn_match = re.search(
            r"function addSectionMediaRow\([^\)]*\)\s*\{(.*?)\n    \}",
            builder_js,
            re.S,
        )
        self.assertIsNotNone(row_fn_match)
        row_markup = row_fn_match.group(1)
        self.assertIn("data-media-title", row_markup)
        self.assertIn("data-media-url", row_markup)
        self.assertIn('data-action="upload-section-media-row"', row_markup)
        self.assertIn("Explorar archivo", row_markup)
        self.assertIn("fa-folder-open", row_markup)
        # No third visible select cluttering the two-field entry
        self.assertNotIn("<select", row_markup)

    def test_roster_removes_autorizados_and_dashboard_relocates_tabs_with_animated_papelera(self):
        # 1) Roster view removes "autorizados" / "Estudiantes autorizados" labels
        detail_resp = self.client.get(
            reverse("assessments:exam_detail", args=[self.draft_exam.pk])
        )
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode("utf-8")
        self.assertIn("Nómina de estudiantes", detail_html)
        self.assertNotIn("Estudiantes autorizados", detail_html)
        self.assertNotIn("autorizados", detail_html.lower())

        evals_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_evaluations.js"
        ).read_text(encoding="utf-8")
        self.assertNotIn("autorizados", evals_js.lower())

        # 2) Dashboard Evaluaciones removes Catálogo académico completely, keeps ONLY
        #    "Crear nueva evaluación" at top, and relocates Monitoreo, Calificar Exámenes,
        #    and animated Papelera graphic into #eval-subnav-bar
        dash_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=evaluations"
        )
        self.assertEqual(dash_resp.status_code, 200)
        html = dash_resp.content.decode("utf-8")

        self.assertNotIn("Catálogo académico", html)
        self.assertNotIn('id="subtab-btn-sections"', html)
        self.assertNotIn('id="eval-subview-sections"', html)

        top_actions_match = re.search(
            r'<div id="eval-top-actions"[^>]*>(.*?)</div>',
            html,
            re.S,
        )
        self.assertIsNotNone(top_actions_match)
        top_actions_html = top_actions_match.group(1)
        self.assertIn("Crear nueva evaluación", top_actions_html)
        self.assertEqual(len(re.findall(r"<button\b", top_actions_html)), 1)
        self.assertNotIn("Monitoreo", top_actions_html)
        self.assertNotIn("Calificar Exámenes", top_actions_html)
        self.assertNotIn("Papelera", top_actions_html)

        subnav_match = re.search(
            r'<div id="eval-subnav-bar"[^>]*>(.*?)<div id="eval-subview-monitor"',
            html,
            re.S,
        )
        self.assertIsNotNone(subnav_match)
        subnav_html = subnav_match.group(1)
        self.assertIn('id="subtab-btn-monitor"', subnav_html)
        self.assertIn('id="subtab-btn-grading"', subnav_html)
        self.assertIn('id="subtab-btn-trash"', subnav_html)
        self.assertIn('data-animated-trash-bin="true"', subnav_html)
        self.assertIn("trash-bin-svg", subnav_html)
        self.assertIn("trash-bin-lid", subnav_html)

        # Legacy subview=sections safely maps to monitor
        legacy_sec_resp = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=evaluations&subview=sections"
        )
        self.assertEqual(legacy_sec_resp.status_code, 200)
        self.assertEqual(legacy_sec_resp.context["active_subview"], "monitor")

    def test_save_as_draft_goes_to_top_of_evaluations_list_and_publish_goes_to_detail(self):
        AcademicGroup.objects.create(level="Educación Secundaria", grade="4to Año", section="A")
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()

        # 1) Save as draft -> redirect_url points to evaluations list view with ?draft=<id>
        draft_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Borrador_Prioritario_Top",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 35,
                    "max_score": "10,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "Bloque 1",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 10, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(draft_resp.status_code, 200)
        draft_data = draft_resp.json()
        self.assertTrue(draft_data["ok"])
        self.assertFalse(draft_data["published"])
        self.assertTrue(draft_data["saved_as_draft"])
        self.assertIn("view=evaluations", draft_data["redirect_url"])
        self.assertIn(f"draft={draft_data['exam_id']}", draft_data["redirect_url"])

        # Create a newer published exam so an edited older draft must still appear at top via ?draft=<id>
        pub_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Evaluacion_Publicada_Detalle",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 35,
                    "max_score": "10,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "Bloque 1",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1", "points": 10, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(pub_resp.status_code, 200)
        pub_data = pub_resp.json()
        self.assertTrue(pub_data["ok"])
        self.assertTrue(pub_data["published"])
        self.assertEqual(pub_data["redirect_url"], pub_data["detail_url"])

        # Re-saving the older draft redirects to evaluations list with that draft pinned at row #1
        edit_draft_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "exam_id": draft_data["exam_id"],
                    "title": "Borrador_Prioritario_Top_Editado",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 40,
                    "max_score": "10,00",
                    "publish": False,
                    "sections": [
                        {
                            "title": "Bloque 1",
                            "questions": [
                                {"type": "truefalse", "prompt": "P1 actualizada", "points": 10, "answer": True}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(edit_draft_resp.status_code, 200)
        edit_data = edit_draft_resp.json()
        self.assertIn("view=evaluations", edit_data["redirect_url"])

        list_resp = self.client.get(edit_data["redirect_url"])
        self.assertEqual(list_resp.status_code, 200)
        history_exams = list_resp.context["history_exams"]
        self.assertGreaterEqual(len(history_exams), 2)
        self.assertEqual(history_exams[0].pk, draft_data["exam_id"])
        self.assertEqual(history_exams[0].state, ExamState.DRAFT)
        list_html = list_resp.content.decode("utf-8")
        first_row_match = re.search(
            r'<tbody id="history-exams-tbody"[^>]*>\s*<tr([^>]*)>(.*?)</tr>',
            list_html,
            re.S,
        )
        self.assertIsNotNone(first_row_match)
        self.assertIn(f'data-exam-id="{draft_data["exam_id"]}"', first_row_match.group(1))
        self.assertIn('data-highlighted-draft="true"', first_row_match.group(1))
        self.assertIn("Borrador", first_row_match.group(2))

    def test_grading_view_selected_student_card_has_green_outline_styles(self):
        portal_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_portal.js"
        ).read_text(encoding="utf-8")
        self.assertIn("grading-row-selected", portal_js)
        self.assertIn("border-emerald-600", portal_js)
        self.assertIn("data-selected-student", portal_js)

        base_css = (
            Path(settings.BASE_DIR) / "static" / "css" / "base.css"
        ).read_text(encoding="utf-8")
        self.assertIn(".grading-submission-row.grading-row-selected", base_css)
        self.assertIn("#16a34a", base_css)
        self.assertIn(".animated-trash-bin", base_css)
        self.assertIn("border: 0 !important;", base_css)
        self.assertIn("background: transparent !important;", base_css)
        self.assertIn("color: #b42318;", base_css)
        self.assertIn("loyolaTrashWiggle", base_css)
        self.assertIn(".grading-score-pill", base_css)
        self.assertIn("flex-shrink: 0;", base_css)

    def test_proportional_normalization_engine_exact_decimal_high_and_low_weights(self):
        from assessments.use_cases.attempts import close_attempt
        from assessments.use_cases.grading import (
            calculate_proportional_grade,
            calculate_submission_grade,
        )

        # Exact Decimal ROUND_HALF_UP edge cases
        self.assertEqual(
            calculate_proportional_grade(Decimal("240.00"), Decimal("300.00"), Decimal("20.00")),
            Decimal("16.00"),
        )
        self.assertEqual(
            calculate_proportional_grade(Decimal("12.00"), Decimal("15.00"), Decimal("20.00")),
            Decimal("16.00"),
        )
        self.assertEqual(
            calculate_proportional_grade(Decimal("1.00"), Decimal("3.00"), Decimal("20.00")),
            Decimal("6.67"),
        )
        # Midpoint 0.005 rounds UP to 0.01 (ROUND_HALF_UP)
        self.assertEqual(
            calculate_proportional_grade(Decimal("1.00"), Decimal("200.00"), Decimal("1.00")),
            Decimal("0.01"),
        )
        # Zero raw_max guard
        self.assertEqual(
            calculate_proportional_grade(Decimal("5.00"), Decimal("0.00"), Decimal("20.00")),
            Decimal("0.00"),
        )
        # Identity when raw_max == max_score
        self.assertEqual(
            calculate_proportional_grade(Decimal("14.75"), Decimal("20.00"), Decimal("20.00")),
            Decimal("14.75"),
        )

        # Scalable 50-question balanced exam at 0,40 pts each (50 * 0,40 = 20,00 exact threshold)
        now = timezone.now()
        questions_50 = [
            {
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": f"Pregunta multimedia {idx}",
                "max_points": Decimal("0.40"),
                "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
            }
            for idx in range(1, 51)
        ]
        exam_300 = create_exam(
            creator=self.educator,
            title="Examen_50_Preguntas.1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=60,
            max_score=Decimal("20.00"),
            questions=questions_50,
        )
        self.assertEqual(exam_300.max_score, Decimal("20.00"))
        exam_300 = deploy_exam(exam=exam_300, educator=self.educator)

        sub_300 = Submission.objects.create(
            exam=exam_300,
            student=self.student,
            status=SubmissionStatus.IN_PROGRESS,
            started_at=now - timedelta(minutes=5),
        )
        ordered_qs = list(exam_300.questions.order_by("order_index", "pk"))
        # Answer 40 of 50 correctly -> 16,00 / 20,00 exact
        StudentAnswer.objects.bulk_create(
            [
                StudentAnswer(
                    submission=sub_300,
                    question=q,
                    student_response_payload={"value": "true" if i < 40 else "false"},
                )
                for i, q in enumerate(ordered_qs)
            ]
        )
        close_attempt(sub_300, moment=now)
        sub_300.refresh_from_db()
        self.assertEqual(sub_300.status, SubmissionStatus.GRADED)
        self.assertEqual(sub_300.raw_earned_points, Decimal("16.00"))
        self.assertEqual(sub_300.raw_max_points, Decimal("20.00"))
        self.assertEqual(sub_300.target_max_score, Decimal("20.00"))
        self.assertEqual(sub_300.final_score, Decimal("16.00"))

        # Historical audit immutability: changing exam.max_score later does not alter historical submission
        Exam.objects.filter(pk=exam_300.pk).update(max_score=Decimal("15.00"))
        sub_300.refresh_from_db()
        sub_300.exam.refresh_from_db()
        historical = calculate_submission_grade(sub_300, persist=False)
        self.assertEqual(historical["max_score"], Decimal("20.00"))
        self.assertEqual(historical["raw_earned"], Decimal("16.00"))
        self.assertEqual(historical["raw_max"], Decimal("20.00"))
        self.assertEqual(historical["final_grade"], Decimal("16.00"))

    def test_configurable_exam_max_score_via_api_and_form(self):
        from assessments.forms import ExamForm
        from assessments.use_cases.authoring import (
            ALLOWED_EXAM_MAX_SCORES,
            rebalance_points_to_threshold,
            update_exam,
        )

        today_iso = timezone.localdate().isoformat()
        save_url = reverse("assessments:exam_save_api")

        # 1) Non-standard thresholds (100,00 / 50,00 / 12,00) are rejected on API and ExamForm
        for bad_max in ("100,00", "50,00", "12,00"):
            bad_resp = self.client.post(
                save_url,
                data=json.dumps(
                    {
                        "title": "Escala_Invalida",
                        "subject": "ITP",
                        "grade": "4to Año",
                        "section": "A",
                        "date": today_iso,
                        "duration": 45,
                        "max_score": bad_max,
                        "publish": True,
                        "sections": [
                            {
                                "title": "Bloque Único",
                                "questions": [
                                    {"type": "truefalse", "prompt": "Q1", "points": "10,00", "answer": True},
                                ],
                            }
                        ],
                    }
                ),
                content_type="application/json",
            )
            self.assertEqual(bad_resp.status_code, 400, f"Should reject max_score={bad_max!r}")

        # 2) Unbalanced question sum != selected threshold is rejected on explicit save
        unbalanced_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Suma_Desbalanceada",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 45,
                    "max_score": "15,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "Bloque Único",
                            "questions": [
                                {"type": "truefalse", "prompt": "Auto 10 pts", "points": "10,00", "answer": True},
                                {"type": "short", "prompt": "Manual 10 pts", "points": "10,00", "answer": "Criterio"},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(unbalanced_resp.status_code, 400)
        self.assertIn("coincidir exactamente", unbalanced_resp.json().get("error", ""))

        # 3) Exact fixed threshold (15,00) with matching question sum (10,00 + 5,00 = 15,00) saves & grades cleanly
        resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "Escala_15_Estandarizada",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "date": today_iso,
                    "duration": 45,
                    "max_score": "15,00",
                    "publish": True,
                    "sections": [
                        {
                            "title": "Bloque Único",
                            "questions": [
                                {"type": "truefalse", "prompt": "Auto 10 pts", "points": "10,00", "answer": True},
                                {"type": "short", "prompt": "Manual 5 pts", "points": "5,00", "answer": "Criterio"},
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["max_score"], "15.00")
        self.assertEqual(body["max_score_es"], "15,00")
        self.assertEqual(body["raw_total_points_es"], "15,00")

        exam_15 = Exam.objects.get(pk=body["exam_id"])
        self.assertEqual(exam_15.max_score, Decimal("15.00"))
        q_auto, q_manual = list(exam_15.questions.order_by("order_index", "pk"))
        now = timezone.now()
        sub = Submission.objects.create(
            exam=exam_15,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=10),
            submitted_at=now - timedelta(minutes=1),
        )
        StudentAnswer.objects.create(submission=sub, question=q_auto, student_response_payload={"value": "true"})
        StudentAnswer.objects.create(submission=sub, question=q_manual, student_response_payload={"value": "Explicacion"})

        # 10,00 auto + 3,50 manual = 13,50 / 15,00 exact
        grade_api_resp = self.client.post(
            reverse("assessments:submission_grade_api", args=[sub.pk]),
            data=json.dumps({"manual_scores": {str(q_manual.pk): "3,50"}}),
            content_type="application/json",
        )
        self.assertEqual(grade_api_resp.status_code, 200)
        g_body = grade_api_resp.json()
        self.assertEqual(g_body["score"], "13.50")
        self.assertEqual(g_body["score_es"], "13,50")
        self.assertEqual(g_body["raw_earned_es"], "13,50")
        self.assertEqual(g_body["raw_max_es"], "15,00")
        self.assertEqual(g_body["max_score_es"], "15,00")

        # 4) ExamForm accepts ONLY 5,00 / 10,00 / 15,00 / 20,00 and rejects arbitrary values
        for valid_choice, expected_dec in (
            ("5,00", Decimal("5.00")),
            ("10,00", Decimal("10.00")),
            ("15,00", Decimal("15.00")),
            ("20,00", Decimal("20.00")),
        ):
            form_ok = ExamForm(
                data={
                    "title": f"Formulario_Umbral_{int(expected_dec)}",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "start_window": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                    "end_window": (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
                    "duration_minutes": 45,
                    "max_score": valid_choice,
                },
                allowed_subjects=["ITP"],
            )
            self.assertTrue(form_ok.is_valid(), form_ok.errors)
            self.assertEqual(form_ok.cleaned_data["max_score"], expected_dec)

        form_invalid = ExamForm(
            data={
                "title": "Formulario_Escala_50",
                "subject": "ITP",
                "grade": "4to Año",
                "section": "A",
                "start_window": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                "end_window": (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
                "duration_minutes": 45,
                "max_score": "50,00",
            },
            allowed_subjects=["ITP"],
        )
        self.assertFalse(form_invalid.is_valid())
        self.assertIn("max_score", form_invalid.errors)

        # 5) Exact-Decimal rebalancing math: proportional rescaling, 0,01 remainder absorption, & clamping
        self.assertEqual(
            ALLOWED_EXAM_MAX_SCORES,
            (Decimal("5.00"), Decimal("10.00"), Decimal("15.00"), Decimal("20.00")),
        )
        for target in ALLOWED_EXAM_MAX_SCORES:
            rescaled = rebalance_points_to_threshold(
                [Decimal("5.00"), Decimal("5.00"), Decimal("10.00")],
                target,
            )
            self.assertEqual(sum(rescaled, Decimal("0.00")), target)

        # 3 equal items on 20,00 -> exact 20,00 with 0,01 remainder absorbed on final item
        three_on_20 = rebalance_points_to_threshold(
            [Decimal("1.00"), Decimal("1.00"), Decimal("1.00")],
            Decimal("20.00"),
        )
        self.assertEqual(sum(three_on_20, Decimal("0.00")), Decimal("20.00"))
        self.assertEqual(three_on_20, [Decimal("6.67"), Decimal("6.67"), Decimal("6.66")])

        # Increase item 0 to 12,00 on 20,00 -> remaining 2 equal items drop to 4,00 + 4,00
        inc_rebalanced = rebalance_points_to_threshold(
            [Decimal("12.00"), Decimal("5.00"), Decimal("5.00")],
            Decimal("20.00"),
            locked_index=0,
        )
        self.assertEqual(inc_rebalanced, [Decimal("12.00"), Decimal("4.00"), Decimal("4.00")])
        self.assertEqual(sum(inc_rebalanced, Decimal("0.00")), Decimal("20.00"))

        # Decrease item 0 to 2,00 on 20,00 -> remaining items grow proportionally to fill 18,00
        dec_rebalanced = rebalance_points_to_threshold(
            [Decimal("2.00"), Decimal("4.00"), Decimal("8.00")],
            Decimal("20.00"),
            locked_index=0,
        )
        self.assertEqual(dec_rebalanced, [Decimal("2.00"), Decimal("6.00"), Decimal("12.00")])
        self.assertEqual(sum(dec_rebalanced, Decimal("0.00")), Decimal("20.00"))

        # Clamping edited item within [0,00, exam_max]
        clamped_high = rebalance_points_to_threshold(
            [Decimal("99.00"), Decimal("5.00")],
            Decimal("10.00"),
            locked_index=0,
        )
        self.assertEqual(clamped_high, [Decimal("10.00"), Decimal("0.00")])

        # update_exam rescaling max_score without explicit questions auto-rebalances stored questions
        draft_rescale = create_exam(
            creator=self.educator,
            title="Borrador_Reescalado_Auto",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=40,
            max_score=Decimal("20.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "P1",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "P2",
                    "max_points": Decimal("15.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "false"},
                },
            ],
        )
        update_exam(
            exam=draft_rescale,
            educator=self.educator,
            title=draft_rescale.title,
            start_window=draft_rescale.start_window,
            end_window=draft_rescale.end_window,
            duration_minutes=draft_rescale.duration_minutes,
            max_score=Decimal("10.00"),
        )
        rescaled_qs = list(draft_rescale.questions.order_by("order_index", "pk").values_list("max_points", flat=True))
        self.assertEqual(rescaled_qs, [Decimal("2.50"), Decimal("7.50")])
        self.assertEqual(sum(rescaled_qs, Decimal("0.00")), Decimal("10.00"))

        # 6) Frontend Formulario Principal threshold selector & self-balancing engine hooks
        dash_creator = self.client.get(reverse("assessments:educator_dashboard") + "?view=creator")
        self.assertEqual(dash_creator.status_code, 200)
        creator_html = dash_creator.content.decode("utf-8")
        self.assertIn('data-max-score-selector="true"', creator_html)
        for data_val, label in (
            ("5.00", "5,00"),
            ("10.00", "10,00"),
            ("15.00", "15,00"),
            ("20.00", "20,00"),
        ):
            self.assertIn(f'data-max-score-option="{data_val}"', creator_html)
            self.assertIn(f">{label}</button>", creator_html)

        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        for symbol in (
            "ALLOWED_MAX_SCORES",
            "allocateCentsProportionally",
            "rebalanceAllToExamMax",
            "rebalanceAfterQuestionEdit",
            "rebalanceAfterSectionEdit",
            "setExamMaxScoreThreshold",
            "data-section-points",
        ):
            self.assertIn(symbol, builder_js)

    def test_grading_note_special_character_restriction_frontend_and_backend(self):
        from assessments.forms import GradeSubmissionForm

        now = timezone.now()
        exam = create_exam(
            creator=self.educator,
            title="Validacion_Nota_1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("20.00"),
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Explica el proceso",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"ui_type": "short", "answer": "Criterio"},
                },
            ],
        )
        q_short = exam.questions.first()
        exam = deploy_exam(exam=exam, educator=self.educator)
        sub = Submission.objects.create(
            exam=exam,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=10),
            submitted_at=now - timedelta(minutes=1),
        )
        StudentAnswer.objects.create(submission=sub, question=q_short, student_response_payload={"value": "Respuesta"})

        # Disallowed special characters rejected in form, use case, view POST, and API
        for bad_note in (
            "Bien hecho*",
            "Nota - baja",
            "Punto + extra",
            "Con punto final.",
            "Excelente!",
            "correo@ejemplo",
            "Nota #1",
            "10/20",
        ):
            form_bad = GradeSubmissionForm(
                data={"final_score": "16.00", "feedback": bad_note},
                max_score=Decimal("20.00"),
            )
            self.assertFalse(form_bad.is_valid(), f"Form should reject {bad_note!r}")
            self.assertIn("feedback", form_bad.errors)

            with self.assertRaises(InvalidGrade, msg=f"Use case should reject {bad_note!r}"):
                grade_submission(
                    submission=sub,
                    educator=self.educator,
                    manual_scores={str(q_short.pk): "4,00"},
                    feedback=bad_note,
                )

            api_bad = self.client.post(
                reverse("assessments:submission_grade_api", args=[sub.pk]),
                data=json.dumps(
                    {"manual_scores": {str(q_short.pk): "4,00"}, "feedback": bad_note}
                ),
                content_type="application/json",
            )
            self.assertEqual(api_bad.status_code, 400, f"API should reject {bad_note!r}")

        # Allowed characters: letters (including accents/ñ), numbers, spaces, newlines, underscore (_), comma (,)
        valid_note = "Excelente_análisis, niño_1, muy bien\nNota_2, aprobado"
        grade_url = reverse("assessments:submission_grade", args=[exam.pk, sub.pk])
        get_resp = self.client.get(grade_url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'id="feedback-note-error"')
        self.assertContains(get_resp, "NOTE_ALLOWED_CHAR_RE")
        self.assertContains(get_resp, "NOTE_DISALLOWED_RE")

        ok_post = self.client.post(
            grade_url,
            {
                f"manual_score_{q_short.pk}": "16,00",
                "final_score": "16,00",
                "feedback": valid_note,
            },
        )
        self.assertEqual(ok_post.status_code, 302)
        sub.refresh_from_db()
        self.assertEqual(sub.feedback, valid_note)
        self.assertEqual(sub.final_score, Decimal("16.00"))

    def test_standardized_two_decimal_formatting_across_authoring_student_and_grading(self):
        from assessments.use_cases.attempts import close_attempt

        now = timezone.now()
        exam = create_exam(
            creator=self.educator,
            title="Formato_Decimal_1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=40,
            max_score=Decimal("15.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Auto 5 puntos",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Abierta 5 puntos",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "short", "answer": "Criterio"},
                },
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Auto 5 puntos extra",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "false"},
                },
            ],
        )
        q1, q2, q3 = list(exam.questions.order_by("order_index", "pk"))
        exam = deploy_exam(exam=exam, educator=self.educator)

        # Student take page shows two-decimal Spanish formatting (5,00 pts and 15,00 puntos)
        student_client = self.client_class()
        entry_resp = student_client.post(
            reverse("assessments:student_entry", args=[exam.link_token]),
            {"cedula": self.student.id_number},
        )
        self.assertEqual(entry_resp.status_code, 302)
        take_resp = student_client.get(reverse("assessments:student_take", args=[exam.link_token]))
        self.assertEqual(take_resp.status_code, 200)
        self.assertContains(take_resp, "5,00 pts")
        self.assertContains(take_resp, "15,00 puntos")

        sub = Submission.objects.get(exam=exam, student=self.student)
        StudentAnswer.objects.create(submission=sub, question=q1, student_response_payload={"value": "true"})
        StudentAnswer.objects.create(submission=sub, question=q2, student_response_payload={"value": "Desarrollo"})
        StudentAnswer.objects.create(submission=sub, question=q3, student_response_payload={"value": "true"})
        close_attempt(sub, moment=now)

        # Detailed grading view formats all points uniformly as two-decimal comma strings (5,00 / 5,00, 0,00 / 5,00, / 5,00)
        grade_url = reverse("assessments:submission_grade", args=[exam.pk, sub.pk])
        grade_resp = self.client.get(grade_url)
        self.assertEqual(grade_resp.status_code, 200)
        self.assertContains(grade_resp, "+5,00 / 5,00 pts")
        self.assertContains(grade_resp, "0,00 / 5,00 pts")
        self.assertContains(grade_resp, "Máx 5,00 pts")
        self.assertContains(grade_resp, "/ 5,00</span>")
        self.assertContains(grade_resp, 'data-raw-max-points="15.00"')
        self.assertContains(grade_resp, 'data-max-score="15.00"')
        self.assertContains(grade_resp, "calculateProportionalGrade")
        self.assertNotContains(grade_resp, "formatCompactComma")

        # Save manual 4,00 on q2 (max 5,00): 5,00 auto + 4,00 manual = 9,00 / 15,00
        self.client.post(
            grade_url,
            {f"manual_score_{q2.pk}": "4", "final_score": "9,00", "feedback": "Muy_bien, sigue así"},
        )
        sub.refresh_from_db()
        self.assertEqual(sub.final_score, Decimal("9.00"))
        complete_resp = student_client.get(reverse("assessments:student_complete", args=[exam.link_token]))
        self.assertEqual(complete_resp.status_code, 200)
        self.assertContains(complete_resp, "9,00")
        self.assertContains(complete_resp, "de 15,00")

        # Authoring creator_builder.js uses standardized two-decimal text inputs for [data-points]
        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        self.assertIn('data-points type="text" inputmode="decimal"', builder_js)
        self.assertIn("toFixed(2).replace(\".\", \",\")", builder_js)
        self.assertIn("creator-max-score", builder_js)

    def test_student_portal_header_removed_and_post_submission_back_guard(self):
        from assessments.use_cases.attempts import close_attempt

        now = timezone.now()
        exam = create_exam(
            creator=self.educator,
            title="Examen_Sin_Header.1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=40,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "¿Pregunta de control?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                }
            ],
        )
        exam = deploy_exam(exam=exam, educator=self.educator)
        entry_url = reverse("assessments:student_entry", args=[exam.link_token])
        take_url = reverse("assessments:student_take", args=[exam.link_token])
        complete_url = reverse("assessments:student_complete", args=[exam.link_token])

        student_client = self.client_class()
        entry_resp = student_client.get(entry_url)
        self.assertEqual(entry_resp.status_code, 200)
        self.assertNotContains(entry_resp, '<header class="site-header">')
        self.assertIn("no-store", entry_resp.get("Cache-Control", ""))
        self.assertEqual(entry_resp.get("Pragma"), "no-cache")
        self.assertEqual(entry_resp.get("Expires"), "0")

        post_resp = student_client.post(entry_url, {"cedula": self.student.id_number})
        self.assertRedirects(post_resp, take_url, fetch_redirect_response=False)

        take_resp = student_client.get(take_url)
        self.assertEqual(take_resp.status_code, 200)
        self.assertNotContains(take_resp, '<header class="site-header">')
        self.assertIn("no-store", take_resp.get("Cache-Control", ""))
        self.assertContains(take_resp, f'data-exam-token="{exam.link_token}"')

        sub = Submission.objects.get(exam=exam, student=self.student)
        close_attempt(sub, moment=now)

        # Revisiting entry or take after submission redirects immediately to complete
        revisit_entry = student_client.get(entry_url)
        self.assertRedirects(revisit_entry, complete_url, fetch_redirect_response=False)
        revisit_take = student_client.get(take_url)
        self.assertRedirects(revisit_take, complete_url, fetch_redirect_response=False)

        complete_resp = student_client.get(complete_url)
        self.assertEqual(complete_resp.status_code, 200)
        self.assertNotContains(complete_resp, '<header class="site-header">')
        self.assertIn("no-store", complete_resp.get("Cache-Control", ""))
        self.assertContains(complete_resp, 'id="back-blocked-notice"')
        self.assertContains(complete_resp, "window.history.replaceState")
        self.assertContains(complete_resp, "window.history.pushState")
        self.assertContains(complete_resp, "popstate")

        student_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "student_exam.js"
        ).read_text(encoding="utf-8")
        self.assertIn("window.location.replace(", student_js)
        self.assertIn("examSubmitted:", student_js)
        self.assertIn("pageshow", student_js)

    def test_multimedia_pdf_and_image_upload_serving_and_rendering(self):
        from django.core.files.storage import default_storage
        from django.core.files.uploadedfile import SimpleUploadedFile

        from assessments.models import ExamMedia

        upload_url = reverse("assessments:media_upload_api")
        saved_paths = []
        try:
            # 1) Reject unsafe MIME type even when filename has .pdf extension
            bad_file = SimpleUploadedFile(
                "malicious.pdf",
                b"<html><script>alert(1)</script></html>",
                content_type="text/html",
            )
            bad_resp = self.client.post(upload_url, {"file": bad_file})
            self.assertEqual(bad_resp.status_code, 400)

            # 2) Accept PDF with Windows/browser MIME variant (application/x-pdf)
            pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
            pdf_file = SimpleUploadedFile(
                "Guia Examen 1.pdf",
                pdf_bytes,
                content_type="application/x-pdf",
            )
            pdf_resp = self.client.post(upload_url, {"file": pdf_file})
            self.assertEqual(pdf_resp.status_code, 200)
            pdf_body = pdf_resp.json()
            self.assertTrue(pdf_body["ok"])
            self.assertEqual(pdf_body["kind"], "document")
            saved_paths.append(pdf_body["file_path"])

            # 3) Accept PNG with browser MIME variant (image/x-png)
            png_bytes = (
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
                b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
            )
            png_file = SimpleUploadedFile(
                "Diagrama_1.png",
                png_bytes,
                content_type="image/x-png",
            )
            png_resp = self.client.post(upload_url, {"file": png_file})
            self.assertEqual(png_resp.status_code, 200)
            png_body = png_resp.json()
            self.assertTrue(png_body["ok"])
            self.assertEqual(png_body["kind"], "imagen")
            saved_paths.append(png_body["file_path"])

            # 4) Serve uploaded files with reliable MIME types and SAMEORIGIN framing
            pdf_serve = self.client.get(pdf_body["url"])
            self.assertEqual(pdf_serve.status_code, 200)
            self.assertEqual(pdf_serve["Content-Type"], "application/pdf")
            self.assertEqual(pdf_serve.get("X-Frame-Options"), "SAMEORIGIN")
            pdf_serve.close()

            png_serve = self.client.get(png_body["url"])
            self.assertEqual(png_serve.status_code, 200)
            self.assertEqual(png_serve["Content-Type"], "image/png")
            self.assertEqual(png_serve.get("X-Frame-Options"), "SAMEORIGIN")
            png_serve.close()

            # 5) Save and publish exam attaching PDF (section) + PNG (question)
            today_iso = timezone.localdate().isoformat()
            save_resp = self.client.post(
                reverse("assessments:exam_save_api"),
                data=json.dumps(
                    {
                        "title": "Examen_Multimedia_PDF_IMG",
                        "subject": "ITP",
                        "grade": "4to Año",
                        "section": "A",
                        "date": today_iso,
                        "duration": 45,
                        "max_score": "5,00",
                        "publish": True,
                        "sections": [
                            {
                                "title": "Sección Multimedia",
                                "type": "multimedia",
                                "media": [
                                    {
                                        "kind": "document",
                                        "url": pdf_body["url"],
                                        "file_path": pdf_body["file_path"],
                                        "title": "Guía de estudio PDF",
                                    }
                                ],
                                "questions": [
                                    {
                                        "type": "short",
                                        "prompt": "Analiza el diagrama y el PDF.",
                                        "points": "5,00",
                                        "answer": "Respuesta esperada",
                                        "media": {
                                            "kind": "imagen",
                                            "url": png_body["url"],
                                            "file_path": png_body["file_path"],
                                            "title": "Diagrama adjunto",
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
            media_items = list(ExamMedia.objects.filter(exam=exam).order_by("order_index", "pk"))
            self.assertEqual(len(media_items), 2)
            pdf_media = [m for m in media_items if m.is_pdf][0]
            img_media = [m for m in media_items if not m.is_pdf][0]
            self.assertEqual(pdf_media.render_mode, "iframe")
            self.assertEqual(img_media.render_mode, "image")

            # Educator Contenido renders inline PDF iframe and PNG image
            detail_resp = self.client.get(reverse("assessments:exam_detail", args=[exam.pk]))
            self.assertEqual(detail_resp.status_code, 200)
            self.assertContains(detail_resp, "<iframe")
            self.assertContains(detail_resp, pdf_media.source)
            self.assertContains(detail_resp, img_media.source)

            # Student exam view renders inline PDF iframe + PNG image
            student_client = self.client_class()
            student_client.post(
                reverse("assessments:student_entry", args=[exam.link_token]),
                {"cedula": self.student.id_number},
            )
            take_resp = student_client.get(reverse("assessments:student_take", args=[exam.link_token]))
            self.assertEqual(take_resp.status_code, 200)
            self.assertContains(take_resp, "question-media-frame is-pdf")
            self.assertContains(take_resp, "Abrir PDF en nueva pestaña")
            self.assertContains(take_resp, img_media.source)

            builder_js = (
                Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
            ).read_text(encoding="utf-8")
            self.assertIn("getCsrfToken()", builder_js)
            self.assertIn("xhr.withCredentials = true;", builder_js)
            self.assertIn("renderMediaPreviewInto(", builder_js)
            self.assertNotIn('data-media-url type="url"', builder_js)
        finally:
            for stored in saved_paths:
                if stored and default_storage.exists(stored):
                    default_storage.delete(stored)

    def test_exam_title_placeholder_removed_and_outage_temp_title_recovery(self):
        from assessments.forms import ExamForm
        from assessments.use_cases.authoring import (
            get_exam_publish_blocker,
            is_temporary_draft_title,
            is_valid_exam_title,
        )

        # 1) Placeholder text below TÍTULO DEL EXAMEN is completely removed
        form = ExamForm()
        self.assertNotIn("placeholder", form.fields["title"].widget.attrs)
        creator_tpl = (
            Path(settings.BASE_DIR) / "templates" / "educator" / "_view_creator.html"
        ).read_text(encoding="utf-8")
        title_input_match = re.search(r'<input[^>]*id="creator-title"[^>]*>', creator_tpl, re.S)
        self.assertIsNotNone(title_input_match)
        self.assertNotIn("placeholder=", title_input_match.group(0))

        # 2) Explicit educator save without title still fails validation
        save_url = reverse("assessments:exam_save_api")
        explicit_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "max_score": "5,00",
                    "autosave": False,
                    "publish": False,
                    "sections": [
                        {
                            "title": "Tema 1",
                            "questions": [{"type": "short", "prompt": "Pregunta 1", "points": "5,00"}],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(explicit_resp.status_code, 400)
        self.assertIn("título", explicit_resp.json()["error"].lower())

        # 3) Outage/background autosave without title assigns a valid temporary draft title
        autosave_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "max_score": "5,00",
                    "autosave": True,
                    "publish": False,
                    "sections": [
                        {
                            "title": "Tema 1",
                            "questions": [{"type": "short", "prompt": "Avance antes de corte", "points": "5,00"}],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(autosave_resp.status_code, 200)
        auto_body = autosave_resp.json()
        self.assertTrue(auto_body["ok"])
        self.assertTrue(auto_body["is_temp_title"])
        temp_exam = Exam.objects.get(pk=auto_body["exam_id"])
        self.assertTrue(is_temporary_draft_title(temp_exam.title))
        self.assertTrue(is_valid_exam_title(temp_exam.title))
        self.assertEqual(temp_exam.state, ExamState.DRAFT)
        self.assertIsNotNone(get_exam_publish_blocker(temp_exam))

        # 4) Once educator provides a real title, draft updates cleanly and clears temp flag
        rename_resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "exam_id": temp_exam.pk,
                    "title": "Examen_Recuperado_Unidad_2",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "max_score": "5,00",
                    "autosave": False,
                    "publish": False,
                    "sections": [
                        {
                            "title": "Tema 1",
                            "questions": [{"type": "short", "prompt": "Avance antes de corte", "points": "5,00"}],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(rename_resp.status_code, 200)
        self.assertFalse(rename_resp.json()["is_temp_title"])
        temp_exam.refresh_from_db()
        self.assertEqual(temp_exam.title, "Examen_Recuperado_Unidad_2")
        self.assertFalse(is_temporary_draft_title(temp_exam.title))

        # 5) Frontend recovery hooks & reload-preservation guard exist in creator_builder.js & educator_portal.js
        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        portal_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_portal.js"
        ).read_text(encoding="utf-8")
        self.assertIn("generateTemporaryDraftTitle", builder_js)
        self.assertIn("keepEmptySections", builder_js)
        self.assertIn('window.addEventListener("offline"', builder_js)
        self.assertIn('window.addEventListener("online"', builder_js)
        self.assertIn('window.addEventListener("beforeunload"', builder_js)
        self.assertIn('window.addEventListener("pagehide"', builder_js)
        self.assertIn("hasStoredCreatorRecovery", portal_js)
        self.assertIn("window.creatorWriteRecovery", portal_js)

    def test_expired_exam_cannot_be_unlocked_and_row_buttons_stay_aligned_and_publish_is_red(self):
        from assessments.use_cases.authoring import set_exam_lock
        from assessments.use_cases.exceptions import OperationNotAllowed

        now = timezone.now()
        # 1) Publishable draft -> Publicar button on exam_detail uses institutional red (bg-loyola)
        draft_exam = create_exam(
            creator=self.educator,
            title="Borrador_Publicar_Rojo",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "¿Pregunta válida?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                }
            ],
        )
        draft_detail = self.client.get(reverse("assessments:exam_detail", args=[draft_exam.pk]))
        self.assertEqual(draft_detail.status_code, 200)
        draft_html = draft_detail.content.decode("utf-8")
        pub_btn = re.search(r'<button[^>]+id="exam-publish-btn"[^>]*>', draft_html)
        self.assertIsNotNone(pub_btn)
        self.assertIn("bg-loyola", pub_btn.group(0))
        self.assertIn("hover:bg-red-800", pub_btn.group(0))
        self.assertIn("text-white", pub_btn.group(0))
        self.assertNotIn("bg-charcoal", pub_btn.group(0))

        # 2) Expired locked exam CANNOT be unlocked (use-case, HTML POST, and AJAX JSON POST)
        expired_exam = create_exam(
            creator=self.educator,
            title="Examen_Vencido_Bloqueado",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(hours=3),
            end_window=now - timedelta(minutes=15),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "¿Pregunta expirada?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                }
            ],
        )
        expired_exam.state = ExamState.DEPLOYED
        expired_exam.is_manually_locked = True
        expired_exam.save(update_fields=["state", "is_manually_locked"])
        self.assertTrue(expired_exam.is_expired)
        self.assertFalse(expired_exam.can_unlock)

        with self.assertRaises(OperationNotAllowed):
            set_exam_lock(exam=expired_exam, actor=self.educator, locked=False)

        toggle_url = reverse("assessments:exam_toggle_lock", args=[expired_exam.pk])
        post_resp = self.client.post(toggle_url, follow=True)
        self.assertEqual(post_resp.status_code, 200)
        expired_exam.refresh_from_db()
        self.assertTrue(expired_exam.is_manually_locked)
        self.assertContains(post_resp, "su tiempo ya venció")

        ajax_resp = self.client.post(
            toggle_url,
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(ajax_resp.status_code, 400)
        self.assertFalse(ajax_resp.json()["ok"])
        expired_exam.refresh_from_db()
        self.assertTrue(expired_exam.is_manually_locked)

        # 3) Active (unexpired) locked exam CAN still be unlocked and keeps aligned single-line slot
        unexpired_locked = create_exam(
            creator=self.educator,
            title="Examen_Vigente_Bloqueado",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "¿Pregunta vigente?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                }
            ],
        )
        unexpired_locked = deploy_exam(exam=unexpired_locked, educator=self.educator)
        unexpired_locked.is_manually_locked = True
        unexpired_locked.save(update_fields=["is_manually_locked"])
        self.assertFalse(unexpired_locked.is_expired)
        self.assertTrue(unexpired_locked.can_unlock)

        # Evaluaciones table keeps flex-nowrap single-line actions and fixed w-[6.5rem] slot across all rows
        eval_resp = self.client.get(reverse("assessments:educator_dashboard") + "?view=evaluations")
        self.assertEqual(eval_resp.status_code, 200)
        eval_html = eval_resp.content.decode("utf-8")
        self.assertIn("flex flex-nowrap items-center justify-end gap-1.5 whitespace-nowrap", eval_html)
        self.assertIn('data-lock-action-btn="lock"', eval_html)
        self.assertIn('data-lock-action-btn="unlock"', eval_html)
        self.assertIn('data-lock-action-btn="expired"', eval_html)
        self.assertIn("w-[6.5rem]", eval_html)

        # Exam detail also disables Desbloquear when expired and shows red "Cerrada" pill (replacing "Acceso bloqueado")
        exp_detail = self.client.get(reverse("assessments:exam_detail", args=[expired_exam.pk]))
        self.assertEqual(exp_detail.status_code, 200)
        self.assertContains(exp_detail, 'data-lock-action-btn="expired"')
        self.assertContains(exp_detail, "disabled")
        self.assertContains(exp_detail, 'data-student-link-status="closed"')
        self.assertContains(exp_detail, "loyola-institutional-pill inline-flex items-center gap-1 rounded-full bg-loyola text-white px-2 py-0.5 text-[10px] font-bold")
        self.assertContains(exp_detail, '<span class="w-1.5 h-1.5 rounded-full bg-red-300"></span> Cerrada')
        self.assertNotContains(exp_detail, "Acceso bloqueado")

        # Unlocking unexpired exam still works cleanly
        unlock_ok = self.client.post(reverse("assessments:exam_toggle_lock", args=[unexpired_locked.pk]))
        self.assertEqual(unlock_ok.status_code, 302)
        unexpired_locked.refresh_from_db()
        self.assertFalse(unexpired_locked.is_manually_locked)

    def test_student_portal_hierarchy_sidebar_course_details_dragdrop_fit_and_completion_footer(self):
        from assessments.models import ExamSection
        from assessments.use_cases.attempts import close_attempt

        now = timezone.now()
        exam = create_exam(
            creator=self.educator,
            title="Examen_Jerarquia_Estudiante",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "¿La jerarquía visual destaca primero la sección y luego la pregunta?",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                }
            ],
        )
        exam.sections.update(title="Unidad 1 · Fundamentos")
        exam = deploy_exam(exam=exam, educator=self.educator)
        entry_url = reverse("assessments:student_entry", args=[exam.link_token])
        take_url = reverse("assessments:student_take", args=[exam.link_token])
        complete_url = reverse("assessments:student_complete", args=[exam.link_token])

        student_client = self.client_class()

        # 1) Entry page moves "«Dios está en los detalles»" out of intro header to quiet bottom footer
        entry_resp = student_client.get(entry_url)
        self.assertEqual(entry_resp.status_code, 200)
        entry_html = entry_resp.content.decode("utf-8")
        intro_match = re.search(r'<div class="exam-intro-header">(.*?)</div>', entry_html, re.S)
        self.assertIsNotNone(intro_match)
        self.assertNotIn("«Dios está en los detalles»", intro_match.group(1))
        self.assertIn("student-bottom-quote-bar", entry_html)
        self.assertIn("student-footer-quote", entry_html)
        self.assertGreater(
            entry_html.index("«Dios está en los detalles»"),
            entry_html.index("Comenzar evaluación"),
        )

        # 2) Take page: uncluttered title header, course/evaluation details in timer panel,
        #    section-first -> prominent question order, quote moved to bottom
        student_client.post(entry_url, {"cedula": self.student.id_number})
        take_resp = student_client.get(take_url)
        self.assertEqual(take_resp.status_code, 200)
        take_html = take_resp.content.decode("utf-8")

        header_match = re.search(r'<div class="exam-header">(.*?)<div class="exam-content">', take_html, re.S)
        self.assertIsNotNone(header_match)
        self.assertIn(exam.title, header_match.group(1))
        self.assertNotIn("Evaluación en curso", header_match.group(1))
        self.assertNotIn("«Dios está en los detalles»", header_match.group(1))

        sidebar_idx = take_html.index('class="card sidebar-card"')
        timer_idx = take_html.index('class="timer-block"', sidebar_idx)
        sidebar_meta_slice = take_html[sidebar_idx:timer_idx]
        self.assertIn("Evaluación en curso", sidebar_meta_slice)
        self.assertIn("ITP", sidebar_meta_slice)
        self.assertIn("4to Año", sidebar_meta_slice)
        self.assertIn("Sección A", sidebar_meta_slice)

        card_match = re.search(r'<article class="question-card[^"]*"[^>]*>(.*?)</article>', take_html, re.S)
        self.assertIsNotNone(card_match)
        card_html = card_match.group(1)
        sec_pos = card_html.index('data-question-section')
        head_pos = card_html.index('class="question-card-head"')
        prompt_pos = card_html.index('class="question-prompt"')
        self.assertLess(sec_pos, head_pos)
        self.assertLess(head_pos, prompt_pos)

        self.assertGreater(
            take_html.index("«Dios está en los detalles»"),
            take_html.index("Enviar evaluación"),
        )

        # 3) Complete page: combined single-line closing sentence + quiet bottom quote after card
        sub = Submission.objects.get(exam=exam, student=self.student)
        close_attempt(sub, moment=now)
        comp_resp = student_client.get(complete_url)
        self.assertEqual(comp_resp.status_code, 200)
        comp_html = comp_resp.content.decode("utf-8")
        self.assertIn(
            "Contacta a tu profesor si tienes alguna duda. Ya puedes cerrar esta ventana.",
            comp_html,
        )
        self.assertNotIn('class="completion-closing-notes"', comp_html)
        self.assertGreater(
            comp_html.index("«Dios está en los detalles»"),
            comp_html.index("Ya puedes cerrar esta ventana."),
        )

        # 4) Drag-and-drop full-fit CSS & non-shrinking flight animation
        base_css = (Path(settings.BASE_DIR) / "static" / "css" / "base.css").read_text(encoding="utf-8")
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", base_css)
        self.assertIn("flex: 1 1 100%;", base_css)
        self.assertIn("transform: none !important;", base_css)
        self.assertIn(".student-footer-quote", base_css)
        student_js = (Path(settings.BASE_DIR) / "static" / "js" / "student_exam.js").read_text(encoding="utf-8")
        self.assertNotIn("scale(0.94)", student_js)

        # 5) Published active exam detail view shows harmonious live time tracker with duration + close countdown
        detail_resp = self.client.get(reverse("assessments:exam_detail", args=[exam.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode("utf-8")
        self.assertIn('id="exam-live-time-tracker"', detail_html)
        self.assertIn('data-exam-time-tracker', detail_html)
        self.assertIn('data-duration-minutes="45"', detail_html)
        self.assertIn("Duración:", detail_html)
        self.assertIn("45 min", detail_html)
        self.assertIn("Cierre en:", detail_html)
        self.assertIn("data-exam-close-countdown", detail_html)
        self.assertIsNotNone(detail_resp.context["closing_deadline"])
        self.assertIsNotNone(detail_resp.context["closing_remaining_seconds"])
        eval_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_evaluations.js"
        ).read_text(encoding="utf-8")
        self.assertIn("initExamTimeTracker", eval_js)
        self.assertIn("Sin cierre programado", eval_js)
        self.assertIn("Tiempo finalizado", eval_js)

    def test_restore_working_exams_command_restores_all_exams_idempotently(self):
        from io import StringIO
        from unittest.mock import patch
        from django.core.management import call_command
        from django.db import connection
        from assessments.schema_guard import ensure_runtime_schema, reset_schema_guard_cache

        out1 = StringIO()
        call_command("restore_working_exams", "--refresh-windows", stdout=out1)
        self.assertIn("12 creados, 0 ya presentes, 12 entregas restauradas", out1.getvalue())
        self.assertTrue(
            Exam.objects.filter(title="Bases de la ITP en Venezuela").exists()
        )
        self.assertTrue(
            Exam.objects.filter(
                title="Everyday Communication & Reading Comprehension Assessment"
            ).exists()
        )
        self.assertTrue(
            Exam.objects.filter(
                title="Evaluación Completa · Todos los Tipos de Pregunta (ITP)"
            ).exists()
        )
        new_test_exam = Exam.objects.filter(
            title="Simulacro de Verificación · Diseño y Prototipado (ITP)"
        ).first()
        self.assertIsNotNone(new_test_exam)
        self.assertEqual(new_test_exam.state, ExamState.CLOSED)
        self.assertEqual(new_test_exam.questions.count(), 6)
        self.assertTrue(new_test_exam.can_launch_test_mode)

        # Verify both new all-question-types sample exams cover all 8 types + media + 20.00 pts
        expected_ui_types = [
            "simple",
            "multiple",
            "truefalse",
            "short",
            "fill",
            "dragdrop",
            "matching",
            "essay",
        ]
        sample_exam_1 = Exam.objects.filter(
            title="Evaluación Completa de Prueba 1 · Todos los Tipos de Pregunta"
        ).first()
        sample_exam_2 = Exam.objects.filter(
            title="Evaluación Completa de Prueba 2 · Simulacro Vencido (Todos los Tipos)"
        ).first()
        self.assertIsNotNone(sample_exam_1)
        self.assertIsNotNone(sample_exam_2)
        self.assertEqual(sample_exam_1.state, ExamState.CLOSED)
        self.assertTrue(sample_exam_1.can_launch_test_mode)
        self.assertEqual(sample_exam_2.state, ExamState.DEPLOYED)
        self.assertTrue(sample_exam_2.is_expired)
        self.assertFalse(sample_exam_2.can_unlock)
        self.assertTrue(sample_exam_2.can_launch_test_mode)

        for sample_ex in (sample_exam_1, sample_exam_2):
            qs = list(sample_ex.questions.order_by("order_index"))
            self.assertEqual(len(qs), 8)
            self.assertEqual(
                [(q.correct_answer_payload or {}).get("ui_type") for q in qs],
                expected_ui_types,
            )
            self.assertEqual(
                sum((q.max_points for q in qs), Decimal("0.00")),
                Decimal("20.00"),
            )
            self.assertEqual(sample_ex.media.count(), 2)

        sample_exam_3 = Exam.objects.filter(
            title="Evaluación de Prueba 3. Prototipos y Electrónica Aplicada"
        ).first()
        sample_exam_4 = Exam.objects.filter(
            title="Evaluación de Prueba 4. Gestión de Proyectos Productivos"
        ).first()
        self.assertIsNotNone(sample_exam_3)
        self.assertIsNotNone(sample_exam_4)
        self.assertEqual(sample_exam_3.state, ExamState.CLOSED)
        self.assertEqual(sample_exam_3.section, "A,B,C")
        self.assertEqual(sample_exam_3.max_score, Decimal("15.00"))
        self.assertTrue(sample_exam_3.can_launch_test_mode)
        self.assertEqual(sample_exam_4.state, ExamState.DEPLOYED)
        self.assertEqual(sample_exam_4.section, "A,B,C")
        self.assertEqual(sample_exam_4.max_score, Decimal("10.00"))
        self.assertTrue(sample_exam_4.is_expired)
        self.assertTrue(sample_exam_4.can_launch_test_mode)
        for extra_ex, expected_max in (
            (sample_exam_3, Decimal("15.00")),
            (sample_exam_4, Decimal("10.00")),
        ):
            extra_qs = list(extra_ex.questions.order_by("order_index"))
            self.assertEqual(len(extra_qs), 8)
            self.assertEqual(
                [(q.correct_answer_payload or {}).get("ui_type") for q in extra_qs],
                expected_ui_types,
            )
            self.assertEqual(
                sum((q.max_points for q in extra_qs), Decimal("0.00")),
                expected_max,
            )
            self.assertEqual(extra_ex.media.count(), 2)

        # End-to-end dry-run test attempt across all 8 question types on Sample Exam 1
        boss_client = self.client_class()
        boss_client.force_login(sample_exam_1.creator)
        self.assertRedirects(
            boss_client.post(reverse("assessments:exam_test_start", args=[sample_exam_1.pk])),
            reverse("assessments:exam_test_take", args=[sample_exam_1.pk]),
        )
        qs1 = {
            (q.correct_answer_payload or {}).get("ui_type"): q
            for q in sample_exam_1.questions.order_by("order_index")
        }
        submit_all_resp = boss_client.post(
            reverse("assessments:exam_test_submit", args=[sample_exam_1.pk]),
            data=json.dumps(
                {
                    "answers": {
                        str(qs1["simple"].pk): "A",
                        str(qs1["multiple"].pk): ["A", "C"],
                        str(qs1["truefalse"].pk): "true",
                        str(qs1["short"].pk): "Producto inicial funcional",
                        str(qs1["fill"].pk): "prototipo",
                        str(qs1["dragdrop"].pk): json.dumps(
                            {"t1": "i1", "t2": "i2", "t3": "i3", "t4": "i4"}
                        ),
                        str(qs1["matching"].pk): json.dumps(
                            {"a1": "b1", "a2": "b2", "a3": "b3", "a4": "b4"}
                        ),
                        str(qs1["essay"].pk): "Propuesta tecnologica escolar completa",
                    }
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(submit_all_resp.status_code, 200)
        self.assertEqual(submit_all_resp.json()["status"], SubmissionStatus.SUBMITTED)
        boss_test_sub = Submission.objects.get(exam=sample_exam_1, is_test=True)
        # Grade both manual questions (short + essay) -> full 20.00/20.00
        grade_resp = boss_client.post(
            reverse("assessments:submission_grade", args=[sample_exam_1.pk, boss_test_sub.pk]),
            {
                f"manual_score_{qs1['short'].pk}": "2,50",
                f"manual_score_{qs1['essay'].pk}": "3,50",
                "final_score": "20,00",
                "feedback": "Prueba completa verificada",
            },
        )
        self.assertEqual(grade_resp.status_code, 302)
        boss_test_sub.refresh_from_db()
        self.assertEqual(boss_test_sub.status, SubmissionStatus.GRADED)
        self.assertEqual(boss_test_sub.final_score, Decimal("20.00"))
        self.assertEqual(Submission.objects.filter(exam=sample_exam_1, is_test=False).count(), 0)

        # Second invocation is strictly idempotent (0 duplicates created)
        out2 = StringIO()
        call_command("restore_working_exams", stdout=out2)
        self.assertIn("0 creados, 12 ya presentes, 0 entregas restauradas", out2.getvalue())

        # Schema guard detects unapplied 0018 on Vercel/prod startup and runs migrate assessments
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM django_migrations WHERE app = %s AND name = %s",
                ["assessments", "0018_exam_fixed_max_score_thresholds"],
            )
        reset_schema_guard_cache()
        with patch("assessments.schema_guard.call_command") as mock_call_cmd:
            self.assertTrue(ensure_runtime_schema(force=True))
            mock_call_cmd.assert_called_once_with(
                "migrate", "assessments", interactive=False, verbosity=0
            )
        # Re-record 0018 cleanly for test DB consistency
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO django_migrations (app, name, applied) VALUES (%s, %s, %s)",
                ["assessments", "0018_exam_fixed_max_score_thresholds", timezone.now()],
            )

    def test_creator_config_cleanup_selectors_and_leave_reload_sin_nombre_guard(self):
        from assessments.use_cases.authoring import (
            UNNAMED_DRAFT_TITLE,
            get_exam_publish_blocker,
            is_temporary_draft_title,
        )

        dash_resp = self.client.get(reverse("assessments:educator_dashboard") + "?view=creator")
        self.assertEqual(dash_resp.status_code, 200)
        html = dash_resp.content.decode("utf-8")

        # 1) Configuración de Evaluación cleanup
        self.assertNotIn("Permitir entregas después de la fecha", html)
        self.assertNotIn('id="creator-allow-late"', html)
        self.assertIn(">Nota máxima</label>", html)
        self.assertNotIn("Nota máxima (escala)", html)
        self.assertNotIn("Por defecto 20,00", html)
        self.assertNotIn("Escala:", html)
        self.assertNotIn('id="creator-max-score-display"', html)

        # 2) Refined AÑO & SECCIÓN selectors (strictly A, B, C; no "Todas" or duplicates; outlined dropdown styling & hooks)
        self.assertIn('data-creator-select-field="grade"', html)
        self.assertIn('data-creator-select-field="section"', html)
        creator_sections_map = dash_resp.context["creator_sections_by_year"]
        for grade_secs in creator_sections_map.values():
            self.assertEqual(grade_secs, ["A", "B", "C"])

        from assessments.forms import ExamForm as _ExamForm
        form_section_choices = list(_ExamForm().fields["section"].choices)
        self.assertEqual(
            form_section_choices,
            [
                ("", "Seleccione una sección"),
                ("A", "A"),
                ("B", "B"),
                ("C", "C"),
                ("A,B,C", "A, B, C"),
            ],
        )

        # Saving via ExamForm or exam_save_api with the 4th option ("A,B,C") applies A, B, and C cleanly
        # while preserving single-section ("A", "B", "C") selection
        save_api_url = reverse("assessments:exam_save_api")
        today_iso_sec = timezone.localdate().isoformat()
        multi_sec_resp = self.client.post(
            save_api_url,
            data=json.dumps(
                {
                    "title": "Examen_Todas_Secciones_ABC",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A,B,C",
                    "sections_selected": ["A", "B", "C"],
                    "date": today_iso_sec,
                    "duration": 45,
                    "max_score": 20,
                    "autosave": False,
                    "publish": False,
                    "draft_token": "dt_all_sections_abc_001",
                    "sections": [
                        {
                            "title": "Sección 1",
                            "questions": [
                                {
                                    "type": "short",
                                    "prompt": "Pregunta para todas las secciones",
                                    "points": 20,
                                    "answer": "Respuesta",
                                }
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(multi_sec_resp.status_code, 200)
        multi_sec_json = multi_sec_resp.json()
        self.assertTrue(multi_sec_json["ok"])
        self.assertEqual(multi_sec_json["section"], "A,B,C")
        self.assertEqual(multi_sec_json["section_list"], ["A", "B", "C"])
        multi_sec_exam = Exam.objects.get(pk=multi_sec_json["exam_id"])
        self.assertEqual(multi_sec_exam.section, "A,B,C")

        single_sec_resp = self.client.post(
            save_api_url,
            data=json.dumps(
                {
                    "exam_id": multi_sec_exam.pk,
                    "title": "Examen_Solo_Seccion_B",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "B",
                    "sections_selected": ["B"],
                    "date": today_iso_sec,
                    "duration": 45,
                    "max_score": 20,
                    "autosave": False,
                    "publish": False,
                    "draft_token": "dt_all_sections_abc_001",
                    "sections": [
                        {
                            "title": "Sección 1",
                            "questions": [
                                {
                                    "type": "short",
                                    "prompt": "Pregunta para sección B",
                                    "points": 20,
                                    "answer": "Respuesta",
                                }
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(single_sec_resp.status_code, 200)
        single_sec_json = single_sec_resp.json()
        self.assertEqual(single_sec_json["section"], "B")
        self.assertEqual(single_sec_json["section_list"], ["B"])

        # Evaluaciones history-section-filter lists A, B, C cleanly once each (no duplicates across years)
        sec_filter_match = re.search(
            r'<select[^>]+id="history-section-filter"[^>]*>(.*?)</select>',
            html,
            re.S,
        )
        self.assertIsNotNone(sec_filter_match)
        sec_filter_values = re.findall(r'<option\s+value="([^"]*)"', sec_filter_match.group(1))
        self.assertEqual(sec_filter_values, ["ALL", "A", "B", "C"])

        # Roster & classic evaluations also expose exactly ["A", "B", "C"]
        roster_resp = self.client.get(reverse("assessments:roster"))
        self.assertEqual(roster_resp.status_code, 200)
        self.assertEqual(roster_resp.context["section_options"], ["A", "B", "C"])
        classic_evals_resp = self.client.get(reverse("assessments:educator_evaluations") + "?classic=1")
        self.assertEqual(classic_evals_resp.status_code, 200)
        self.assertEqual(classic_evals_resp.context["section_options"], ["A", "B", "C"])

        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        portal_edu_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_portal.js"
        ).read_text(encoding="utf-8")
        portal_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "portal.js"
        ).read_text(encoding="utf-8")
        base_css = (
            Path(settings.BASE_DIR) / "static" / "css" / "base.css"
        ).read_text(encoding="utf-8")

        self.assertNotIn('allOpt.textContent = "Todas"', builder_js)
        self.assertNotIn('allOpt.textContent = "Todas"', portal_edu_js)
        self.assertNotIn('"Todas (A, B, C)"', builder_js)
        self.assertNotIn('"Todas (A, B, C)"', portal_edu_js)
        self.assertIn('const ALL_SECTIONS_LABEL = STANDARD_SECTIONS.join(", ");', builder_js)
        self.assertIn('allOpt.textContent = allowed.join(", ");', portal_edu_js)
        self.assertIn('normalized.join(",") === ALL_SECTIONS_VALUE', builder_js)
        self.assertIn('data-all-sections-option', builder_js)
        self.assertIn('opt.getAttribute("data-expanded-sections") === "1"', builder_js)
        self.assertIn("STANDARD_SECTIONS.indexOf(val) < 0", builder_js)
        self.assertIn("createCreatorCustomDropdown", builder_js)
        self.assertIn("creator-dropdown-option", builder_js)
        self.assertIn(".creator-dropdown-option", base_css)
        self.assertIn(".creator-dropdown-menu", base_css)
        self.assertIn("@supports not selector(::-webkit-scrollbar)", base_css)
        self.assertIn(".grading-queue-scroll::-webkit-scrollbar", base_css)
        self.assertIn(".loyola-roster-scroll::-webkit-scrollbar", base_css)

        # 3) Simplified back/reload confirmation modal (no redundant callout or repeated "sin nombre" in button)
        self.assertIn('id="creator-leave-confirm-modal"', html)
        self.assertNotIn('id="creator-leave-unnamed-notice"', html)
        self.assertNotIn('data-unnamed-draft-callout="true"', html)
        self.assertNotIn("Aviso de borrador:", html)
        self.assertIn('id="creator-leave-stay-btn"', html)
        self.assertIn('id="creator-leave-save-btn"', html)
        self.assertIn('>Guardar borrador y salir</span>', html)
        self.assertIn("sin nombre", html)
        self.assertNotIn("Guardar borrador «sin nombre» y salir", builder_js)
        self.assertNotIn("Guardar borrador «sin nombre» y recargar", builder_js)
        self.assertIn('const UNNAMED_DRAFT_TITLE = "sin nombre";', builder_js)
        self.assertIn('const UNNAMED_DRAFT_NOTICE_KEY = "loyolaCreatorUnnamedDraftNotice";', builder_js)
        self.assertIn("recordUnnamedDraftNotice", builder_js)
        self.assertIn('code === "KeyR"', builder_js)
        self.assertIn("BrowserRefresh", builder_js)
        self.assertIn("guardCreatorReload", builder_js)
        self.assertIn("shouldGuardCreatorReload", builder_js)
        self.assertIn("window.creatorShouldGuardReload = shouldGuardCreatorReload;", builder_js)
        self.assertIn("consumeCreatorBrowserReloadNotice", builder_js)
        self.assertIn("recordCreatorBrowserReloadNotice", builder_js)
        self.assertIn("Evaluación resguardada al recargar", builder_js)
        self.assertIn("#creator-leave-confirm-modal.is-open", base_css)
        self.assertIn('id="view-creator" class="view-section active', html)
        self.assertIn("persistEmergencyDraftOnUnload", builder_js)
        self.assertIn("openCreatorLeaveModal", builder_js)
        self.assertIn("armCreatorHistoryGuard", builder_js)
        self.assertIn("handleCreatorPopstate", builder_js)
        self.assertIn("creatorGuardNavigation", portal_js)
        self.assertIn("creatorHandlePopstate", portal_edu_js)
        self.assertIn("creatorGuardNavigation", portal_edu_js)
        self.assertIn("renderPendingUnnamedDraftNotice", portal_edu_js)
        self.assertIn("data-unnamed-draft-saved-banner", portal_edu_js)

        # 4) Backend saves untitled draft as "sin nombre", marks temporary, and blocks publishing until renamed
        save_url = reverse("assessments:exam_save_api")
        resp = self.client.post(
            save_url,
            data=json.dumps(
                {
                    "title": "",
                    "subject": "ITP",
                    "grade": "4to Año",
                    "section": "A",
                    "autosave": True,
                    "use_unnamed_title": True,
                    "sections": [
                        {
                            "title": "Tema del Docente",
                            "questions": [
                                {"type": "short", "prompt": "Pregunta antes de recargar", "points": "5,00"}
                            ],
                        }
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["title"], UNNAMED_DRAFT_TITLE)
        self.assertTrue(body["is_temp_title"])
        unnamed_exam = Exam.objects.get(pk=body["exam_id"])
        self.assertEqual(unnamed_exam.title, "sin nombre")
        self.assertEqual(unnamed_exam.state, ExamState.DRAFT)
        self.assertTrue(is_temporary_draft_title(unnamed_exam.title))
        self.assertIsNotNone(get_exam_publish_blocker(unnamed_exam))

    def test_educator_test_mode_on_closed_and_expired_exams_preserves_locks_and_isolates_metrics(self):
        from assessments.models import ExamList, User, UserRole
        from assessments.use_cases.authoring import close_exam, set_exam_lock
        from assessments.use_cases.exceptions import OperationNotAllowed

        now = timezone.now()

        # 1) Time-expired locked deployed exam (1 auto MC + 1 manual essay, max_score=20)
        expired_exam = create_exam(
            creator=self.educator,
            title="Examen_Vencido_Prueba",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("20.00"),
            questions=[
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": "¿Capital de Venezuela?",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {
                        "ui_type": "simple",
                        "options": [
                            {"key": "A", "text": "Caracas"},
                            {"key": "B", "text": "Valencia"},
                        ],
                        "answer": "A",
                    },
                },
                {
                    "question_type": QuestionType.ESSAY,
                    "prompt_content": "Explica brevemente el proceso.",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {"ui_type": "essay"},
                },
            ],
        )
        expired_exam = deploy_exam(exam=expired_exam, educator=self.educator)
        Exam.objects.filter(pk=expired_exam.pk).update(
            start_window=now - timedelta(hours=3),
            end_window=now - timedelta(hours=1),
            is_manually_locked=True,
        )
        expired_exam.refresh_from_db()
        mc_q = expired_exam.questions.filter(question_type=QuestionType.MULTIPLE_CHOICE).first()
        essay_q = expired_exam.questions.filter(question_type=QuestionType.ESSAY).first()

        # 2) Closed exam (future window, closed by educator) with 1 auto TF question
        closed_exam = create_exam(
            creator=self.educator,
            title="Examen_Cerrado_Prueba",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("20.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "El modo prueba no afecta métricas reales.",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
            ],
        )
        closed_exam = deploy_exam(exam=closed_exam, educator=self.educator)
        closed_exam, _ = close_exam(exam=closed_exam, educator=self.educator)
        tf_q = closed_exam.questions.first()

        # 3) Active unexpired exam & Draft exam (must NOT allow test mode)
        active_exam = create_exam(
            creator=self.educator,
            title="Examen_Activo_Sin_Prueba",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=5),
            end_window=now + timedelta(hours=2),
            duration_minutes=60,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Pregunta activa.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
            ],
        )
        active_exam = deploy_exam(exam=active_exam, educator=self.educator)

        draft_exam = create_exam(
            creator=self.educator,
            title="Borrador_Sin_Prueba",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Pregunta borrador.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
            ],
        )

        self.assertTrue(expired_exam.can_launch_test_mode)
        self.assertTrue(closed_exam.can_launch_test_mode)
        self.assertFalse(active_exam.can_launch_test_mode)
        self.assertFalse(draft_exam.can_launch_test_mode)

        # UI controls: evaluaciones row & exam_detail
        eval_resp = self.client.get(reverse("assessments:educator_dashboard") + "?view=evaluations")
        self.assertEqual(eval_resp.status_code, 200)
        eval_html = eval_resp.content.decode("utf-8")
        self.assertIn("flex flex-nowrap items-center justify-end gap-1.5 whitespace-nowrap", eval_html)
        self.assertIn("w-[6.5rem]", eval_html)
        self.assertEqual(eval_html.count('data-test-mode-btn="true"'), 2)

        exp_detail = self.client.get(reverse("assessments:exam_detail", args=[expired_exam.pk]))
        self.assertContains(exp_detail, 'data-test-mode-launch="true"')
        self.assertContains(exp_detail, 'data-lock-action-btn="expired"')
        self.assertNotContains(exp_detail, 'data-test-submissions-panel="true"')

        act_detail = self.client.get(reverse("assessments:exam_detail", args=[active_exam.pk]))
        self.assertNotContains(act_detail, 'data-test-mode-launch="true"')
        draft_detail = self.client.get(reverse("assessments:exam_detail", args=[draft_exam.pk]))
        self.assertNotContains(draft_detail, 'data-test-mode-launch="true"')

        # Refused on active & draft exams
        self.client.post(reverse("assessments:exam_test_start", args=[active_exam.pk]))
        self.client.post(reverse("assessments:exam_test_start", args=[draft_exam.pk]))
        self.assertEqual(Submission.objects.filter(is_test=True).count(), 0)

        # Launch test mode on expired_exam
        start_resp = self.client.post(reverse("assessments:exam_test_start", args=[expired_exam.pk]))
        self.assertRedirects(
            start_resp,
            reverse("assessments:exam_test_take", args=[expired_exam.pk]),
        )
        test_sub = Submission.objects.get(exam=expired_exam, is_test=True)
        self.assertIsNone(test_sub.student)
        self.assertEqual(test_sub.tested_by_id, self.educator.pk)
        self.assertEqual(test_sub.status, SubmissionStatus.IN_PROGRESS)

        # Regular student access & expired-exam unlocking rules stay 100% intact!
        expired_exam.refresh_from_db()
        self.assertTrue(expired_exam.is_manually_locked)
        self.assertFalse(expired_exam.can_unlock)
        with self.assertRaises(OperationNotAllowed):
            set_exam_lock(exam=expired_exam, actor=self.educator, locked=False)
        self.assertFalse(
            ExamList.objects.filter(exam=expired_exam, is_used=True).exists()
        )
        student_client = self.client_class()
        student_entry_resp = student_client.get(
            reverse("assessments:student_entry", args=[expired_exam.link_token])
        )
        self.assertEqual(student_entry_resp.status_code, 410)
        student_post_resp = student_client.post(
            reverse("assessments:student_entry", args=[expired_exam.link_token]),
            {"cedula": self.student.id_number},
        )
        self.assertEqual(student_post_resp.status_code, 410)

        # Take page renders isolated test tokens & indicator
        take_resp = self.client.get(reverse("assessments:exam_test_take", args=[expired_exam.pk]))
        self.assertEqual(take_resp.status_code, 200)
        self.assertContains(take_resp, 'data-test-mode-indicator="true"')
        self.assertContains(take_resp, f'data-exam-token="test-{test_sub.pk}"')
        self.assertContains(take_resp, f'data-local-storage-key="examTestDraft:{test_sub.pk}"')

        # Heartbeat saves answers while exam is expired & locked
        hb_resp = self.client.post(
            reverse("assessments:exam_test_heartbeat", args=[expired_exam.pk]),
            data=json.dumps(
                {
                    "answers": {
                        str(mc_q.pk): "A",
                        str(essay_q.pk): "Explicacion de prueba docente",
                    }
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(hb_resp.status_code, 200)
        self.assertEqual(hb_resp.json()["saved"], 2)

        # Submit test attempt
        sub_resp = self.client.post(
            reverse("assessments:exam_test_submit", args=[expired_exam.pk]),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(sub_resp.status_code, 200)
        self.assertEqual(sub_resp.json()["status"], SubmissionStatus.SUBMITTED)
        test_sub.refresh_from_db()
        self.assertEqual(test_sub.status, SubmissionStatus.SUBMITTED)
        self.assertFalse(test_sub.is_late)

        # Complete page offers direct grading & return links without locking real token
        comp_resp = self.client.get(reverse("assessments:exam_test_complete", args=[expired_exam.pk]))
        self.assertEqual(comp_resp.status_code, 200)
        self.assertContains(comp_resp, 'data-test-complete-actions="true"')
        self.assertContains(comp_resp, 'data-completion-layout="centered"')
        self.assertContains(comp_resp, 'data-completion-quote-bar="true"')
        self.assertContains(comp_resp, "«Dios está en los detalles»")
        comp_html = comp_resp.content.decode("utf-8")
        closing_idx = comp_html.index("estadísticas reales.")
        quote_idx = comp_html.index("«Dios está en los detalles»")
        section_end_idx = comp_html.index("</section>", closing_idx)
        self.assertGreater(quote_idx, closing_idx)
        self.assertLess(quote_idx, section_end_idx)
        base_css = (Path(settings.BASE_DIR) / "static" / "css" / "base.css").read_text(encoding="utf-8")
        self.assertIn(".completion-card-quote-bar", base_css)
        completion_shell_block = re.search(r"\.completion-shell\s*\{([^}]*)\}", base_css)
        self.assertIsNotNone(completion_shell_block)
        self.assertIn("flex-direction: column;", completion_shell_block.group(1))
        self.assertIn("align-items: center;", completion_shell_block.group(1))
        self.assertIn("margin-inline: auto;", completion_shell_block.group(1))
        self.assertContains(
            comp_resp,
            reverse("assessments:submission_grade", args=[expired_exam.pk, test_sub.pk]),
        )

        # Grade the test submission manually and verify exact score (10 auto + 8 manual = 18,00 / 20,00)
        grade_url = reverse("assessments:submission_grade", args=[expired_exam.pk, test_sub.pk])
        grade_get = self.client.get(grade_url)
        self.assertEqual(grade_get.status_code, 200)
        self.assertContains(grade_get, 'data-test-grade-badge="true"')
        grade_post = self.client.post(
            grade_url,
            {
                f"manual_score_{essay_q.pk}": "8,00",
                "final_score": "18,00",
                "feedback": "Revision de simulacro docente",
            },
        )
        self.assertEqual(grade_post.status_code, 302)
        test_sub.refresh_from_db()
        self.assertEqual(test_sub.status, SubmissionStatus.GRADED)
        self.assertEqual(test_sub.final_score, Decimal("18.00"))
        self.assertEqual(test_sub.feedback, "Revision de simulacro docente")

        # Also test auto-graded closed_exam dry run
        self.client.post(reverse("assessments:exam_test_start", args=[closed_exam.pk]))
        closed_submit = self.client.post(
            reverse("assessments:exam_test_submit", args=[closed_exam.pk]),
            data=json.dumps({"answers": {str(tf_q.pk): "true"}}),
            content_type="application/json",
        )
        self.assertEqual(closed_submit.status_code, 200)
        self.assertEqual(closed_submit.json()["status"], SubmissionStatus.GRADED)
        closed_test_sub = Submission.objects.get(exam=closed_exam, is_test=True)
        self.assertEqual(closed_test_sub.final_score, Decimal("20.00"))

        # Verify COMPLETE isolation from real student metrics, monitor, grading queues & admin supervision
        detail_after = self.client.get(reverse("assessments:exam_detail", args=[expired_exam.pk]))
        self.assertEqual(detail_after.context["submission_count"], 0)
        self.assertEqual(detail_after.context["graded_count"], 0)
        self.assertEqual(detail_after.context["submitted_count"], 0)
        self.assertEqual(detail_after.context["in_progress_count"], 0)
        self.assertEqual(detail_after.context["submissions"], [])
        self.assertEqual(detail_after.context["test_submission_count"], 1)
        self.assertContains(detail_after, 'data-test-submissions-panel="true"')
        self.assertContains(detail_after, f'data-test-submission-row="test-{test_sub.pk}"')

        mon_resp = self.client.get(reverse("assessments:exam_monitor_api", args=[expired_exam.pk]))
        mon_data = mon_resp.json()
        self.assertEqual(mon_data["counts"]["total"], 0)
        self.assertEqual(mon_data["counts"]["graded"], 0)
        self.assertEqual(mon_data["submissions"], [])
        self.assertEqual(mon_data["test_submission_count"], 1)

        edu_mon = self.client.get(reverse("assessments:educator_monitor_api")).json()
        self.assertEqual(edu_mon["submissions"], [])
        self.assertEqual(edu_mon["counts"]["graded"], 0)
        self.assertEqual(edu_mon["counts"]["total"], 0)

        dash_ctx = self.client.get(reverse("assessments:educator_dashboard") + "?view=evaluations").context
        self.assertEqual(dash_ctx["grading_submissions"], [])
        self.assertEqual(dash_ctx["monitor_submissions"], [])
        self.assertEqual(dash_ctx["submission_count"], 0)

        stats_resp = self.client.get(
            reverse("assessments:educator_stats") + f"?classic=1&exam={expired_exam.pk}"
        )
        self.assertEqual(stats_resp.context["stats"]["submission_count"], 0)
        self.assertEqual(stats_resp.context["stats"]["student_rows"], [])

        # Direct grading queues ignore test runs
        direct_resp = self.client.get(reverse("assessments:exam_grade_direct", args=[expired_exam.pk]))
        self.assertRedirects(direct_resp, reverse("assessments:exam_detail", args=[expired_exam.pk]))

        # Admin supervision dashboard counts exclude test runs
        admin_user = User.objects.create_user(
            email="admin_testmode@loyola.edu",
            password="AdminPassword123!",
            role=UserRole.ADMIN,
            first_name="Admin",
            last_name="Supervision",
        )
        admin_client = self.client_class()
        admin_client.force_login(admin_user)
        sup_resp = admin_client.get(reverse("assessments:supervision"))
        self.assertEqual(sup_resp.status_code, 200)
        self.assertEqual(sup_resp.context["submission_count"], 0)
        self.assertEqual(sup_resp.context["graded_count"], 0)

        # Multiple test runs allowed on same exam (partial unique constraint does not block is_test=True)
        self.client.post(reverse("assessments:exam_test_start", args=[expired_exam.pk]))
        self.assertEqual(Submission.objects.filter(exam=expired_exam, is_test=True).count(), 2)
        second_test_sub = (
            Submission.objects.filter(exam=expired_exam, is_test=True)
            .exclude(pk=test_sub.pk)
            .first()
        )

        # Access control: anonymous, admin, and non-owner educator cannot access test routes
        anon_client = self.client_class()
        self.assertEqual(
            anon_client.post(reverse("assessments:exam_test_start", args=[expired_exam.pk])).status_code,
            302,
        )
        self.assertEqual(
            admin_client.post(reverse("assessments:exam_test_start", args=[expired_exam.pk])).status_code,
            403,
        )
        other_edu = User.objects.create_user(
            email="other_edu_testmode@loyola.edu",
            password="OtherPassword123!",
            role=UserRole.EDUCATOR,
            first_name="Otro",
            last_name="Docente",
        )
        other_client = self.client_class()
        other_client.force_login(other_edu)
        self.assertEqual(
            other_client.post(reverse("assessments:exam_test_start", args=[expired_exam.pk])).status_code,
            404,
        )
        self.assertEqual(
            other_client.post(
                reverse("assessments:exam_test_delete", args=[expired_exam.pk, test_sub.pk])
            ).status_code,
            404,
        )

        # Delete a single test run cleanly
        del_resp = self.client.post(
            reverse("assessments:exam_test_delete", args=[expired_exam.pk, second_test_sub.pk])
        )
        self.assertRedirects(del_resp, reverse("assessments:exam_detail", args=[expired_exam.pk]))
        self.assertEqual(Submission.objects.filter(exam=expired_exam, is_test=True).count(), 1)
        self.assertTrue(Submission.objects.filter(pk=test_sub.pk, is_test=True).exists())

    def test_delete_exam_from_evaluations_stays_on_evaluations_and_preserves_filters(self):
        now = timezone.now()
        exam_a = create_exam(
            creator=self.educator,
            title="Examen_Borrar_Evaluaciones_A",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Pregunta para borrar.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
            ],
        )
        exam_b = create_exam(
            creator=self.educator,
            title="Examen_Borrar_Evaluaciones_B",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=[
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": "Segunda pregunta para borrar.",
                    "max_points": Decimal("5.00"),
                    "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
                },
            ],
        )

        # 1) Deleting without filters stays on Evaluaciones (NOT homepage)
        resp_default = self.client.post(reverse("assessments:exam_delete", args=[exam_a.pk]))
        self.assertRedirects(
            resp_default,
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=monitor",
        )
        self.assertTrue(Exam.objects.in_trash().filter(pk=exam_a.pk).exists())

        # 2) Deleting with active grade/section filters keeps educator on Evaluaciones with those filters
        from urllib.parse import urlencode

        resp_filtered = self.client.post(
            reverse("assessments:exam_delete", args=[exam_b.pk]),
            {"grade": "4to Año", "section": "A"},
        )
        expected_qs = urlencode(
            {
                "view": "evaluations",
                "subview": "monitor",
                "grade": "4to Año",
                "section": "A",
            }
        )
        self.assertRedirects(
            resp_filtered,
            f"{reverse('assessments:educator_dashboard')}?{expected_qs}",
        )
        self.assertTrue(Exam.objects.in_trash().filter(pk=exam_b.pk).exists())

    def test_detailed_grading_shows_scoped_exam_queue_with_status_search_and_switcher(self):
        from assessments.models import Student

        now = timezone.now()
        student_pending = Student.objects.create(
            first_name="Ana",
            last_name="Bolívar",
            id_number="30.111.222",
            grade="4to Año",
            section="A",
        )
        student_graded = Student.objects.create(
            first_name="Luis",
            last_name="Castillo",
            id_number="30.333.444",
            grade="4to Año",
            section="A",
        )
        student_other_exam = Student.objects.create(
            first_name="Valeria",
            last_name="Zambrano",
            id_number="30.999.888",
            grade="4to Año",
            section="A",
        )
        student_in_progress = Student.objects.create(
            first_name="Mateo",
            last_name="Rojas",
            id_number="30.777.666",
            grade="4to Año",
            section="A",
        )

        exam_a = create_exam(
            creator=self.educator,
            title="Examen_Cola_Calificacion_A",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=15),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("20.00"),
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Explica la arquitectura.",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"ui_type": "short", "answer": "Criterio A"},
                }
            ],
        )
        exam_a = deploy_exam(exam=exam_a, educator=self.educator)
        q_a = exam_a.questions.first()

        exam_b = create_exam(
            creator=self.educator,
            title="Examen_Cola_Calificacion_B",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("10.00"),
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Pregunta B.",
                    "max_points": Decimal("10.00"),
                    "correct_answer_payload": {"ui_type": "short", "answer": "Criterio B"},
                }
            ],
        )
        exam_b = deploy_exam(exam=exam_b, educator=self.educator)
        q_b = exam_b.questions.first()

        # 1) Single submission still displays the scoped queue & filters (no >1 gate)
        sub_a_pending = Submission.objects.create(
            exam=exam_a,
            student=student_pending,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=10),
            submitted_at=now - timedelta(minutes=2),
        )
        StudentAnswer.objects.create(submission=sub_a_pending, question=q_a, student_response_payload={"value": "Resp Ana"})

        single_resp = self.client.get(reverse("assessments:submission_grade", args=[exam_a.pk, sub_a_pending.pk]))
        self.assertEqual(single_resp.status_code, 200)
        self.assertContains(single_resp, 'id="grading-submissions-queue"')
        self.assertContains(single_resp, 'data-grading-status-filters="true"')
        self.assertContains(single_resp, 'id="grading-queue-search"')
        self.assertContains(single_resp, "Ana Bolívar")
        self.assertContains(single_resp, "30.111.222")
        self.assertNotContains(single_resp, 'id="grading-exam-switcher"')

        # 2) Add a graded submission on Exam A, an in-progress attempt on Exam A,
        #    a test attempt on Exam A, and an unrelated submitted exam on Exam B
        sub_a_graded = Submission.objects.create(
            exam=exam_a,
            student=student_graded,
            status=SubmissionStatus.GRADED,
            started_at=now - timedelta(minutes=12),
            submitted_at=now - timedelta(minutes=4),
            graded_at=now - timedelta(minutes=1),
            graded_by=self.educator,
            final_score=Decimal("16.50"),
            target_max_score=Decimal("20.00"),
        )
        StudentAnswer.objects.create(submission=sub_a_graded, question=q_a, student_response_payload={"value": "Resp Luis"})

        Submission.objects.create(
            exam=exam_a,
            student=student_in_progress,
            status=SubmissionStatus.IN_PROGRESS,
            started_at=now - timedelta(minutes=3),
        )
        Submission.objects.create(
            exam=exam_a,
            student=None,
            tested_by=self.educator,
            is_test=True,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=5),
            submitted_at=now - timedelta(minutes=1),
        )

        sub_b_pending = Submission.objects.create(
            exam=exam_b,
            student=student_other_exam,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timedelta(minutes=8),
            submitted_at=now - timedelta(minutes=1),
        )
        StudentAnswer.objects.create(submission=sub_b_pending, question=q_b, student_response_payload={"value": "Resp Valeria"})

        resp = self.client.get(
            f"{reverse('assessments:submission_grade', args=[exam_a.pk, sub_a_pending.pk])}?status=pending&q=ana"
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["gradable_total_count"], 2)
        self.assertEqual(resp.context["gradable_pending_count"], 1)
        self.assertEqual(resp.context["gradable_graded_count"], 1)
        self.assertEqual(resp.context["queue_status"], "pending")
        self.assertEqual(resp.context["queue_query"], "ana")

        # Scoped strictly to Exam A real submitted/graded submissions (no Exam B, no in-progress, no test run)
        queue_ids = [s.pk for s in resp.context["gradable_submissions"]]
        self.assertEqual(queue_ids, [sub_a_pending.pk, sub_a_graded.pk])

        html = resp.content.decode("utf-8")
        self.assertIn("Ana Bolívar", html)
        self.assertIn("Luis Castillo", html)
        self.assertIn("16,50 / 20,00", html)
        self.assertIn("Calificada", html)
        self.assertIn("Pendiente", html)
        self.assertIn('data-queue-filter="all"', html)
        self.assertIn('data-queue-filter="pending"', html)
        self.assertIn('data-queue-filter="graded"', html)
        self.assertIn('id="grading-exam-switcher"', html)
        self.assertIn(reverse("assessments:exam_grade_direct", args=[exam_b.pk]), html)
        self.assertIn(reverse("assessments:submission_grade", args=[exam_a.pk, sub_a_graded.pk]), html)
        self.assertNotIn("Valeria Zambrano", html)
        self.assertNotIn("Mateo Rojas", html)
        self.assertIn("grading_queue.js", html)

        # Entering via Calificar Exámenes from Evaluaciones routes to a valid scoped detailed grading view
        direct_resp = self.client.get(reverse("assessments:educator_grade_direct"), follow=True)
        self.assertEqual(direct_resp.status_code, 200)
        self.assertContains(direct_resp, 'id="grading-submissions-queue"')
        self.assertContains(direct_resp, "grading-queue-filter-track")
        self.assertContains(direct_resp, "grading-queue-card")
        self.assertContains(direct_resp, "grading-queue-badge-pending")
        self.assertNotContains(direct_resp, "ring-emerald-500/30")

        # Stale/deleted submission ID on educator's own exam redirects cleanly instead of 404
        stale_with_fallback = self.client.get(
            reverse("assessments:submission_grade", args=[exam_a.pk, 999999])
        )
        self.assertRedirects(
            stale_with_fallback,
            reverse("assessments:submission_grade", args=[exam_a.pk, sub_a_pending.pk]),
        )

        # When no gradable submissions remain on that exam, stale submission URL redirects to exam_detail
        sub_b_pending.delete()
        stale_empty_exam = self.client.get(
            reverse("assessments:submission_grade", args=[exam_b.pk, 999999])
        )
        self.assertRedirects(
            stale_empty_exam,
            reverse("assessments:exam_detail", args=[exam_b.pk]),
        )

        # /favicon.ico resolves cleanly without 404
        favicon_resp = self.client.get("/favicon.ico")
        self.assertEqual(favicon_resp.status_code, 302)

        # /educator/exams/<pk>/submissions/ routes cleanly to exam_grade_direct without 404
        subs_direct_resp = self.client.get(
            reverse("assessments:exam_submissions_direct", args=[exam_a.pk])
        )
        self.assertRedirects(
            subs_direct_resp,
            reverse("assessments:submission_grade", args=[exam_a.pk, sub_a_pending.pk]),
        )

        # Moving an exam to trash makes stale grading/edit links redirect gracefully to Papelera
        self.client.post(reverse("assessments:exam_delete", args=[exam_b.pk]))
        trash_url = f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        self.assertRedirects(
            self.client.get(reverse("assessments:exam_grade_direct", args=[exam_b.pk])),
            trash_url,
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.get(reverse("assessments:submission_grade", args=[exam_b.pk, 999999])),
            trash_url,
            fetch_redirect_response=False,
        )

        portal_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "portal.js"
        ).read_text(encoding="utf-8")
        self.assertIn("portalPruneNavUrls", portal_js)

        self.assertIn("grading-queue-filter-track", html)
        self.assertIn("grading-queue-scroll overflow-y-auto", html)
        self.assertNotIn('id="grading-queue-list" data-grading-queue-list="true" class="loyola-roster-scroll', html)
        # Filter track & search stay anchored ABOVE the scrollable submissions list
        self.assertLess(html.index("grading-queue-filter-track"), html.index('id="grading-queue-list"'))
        self.assertLess(html.index('id="grading-queue-search"'), html.index('id="grading-queue-list"'))
        base_css = (Path(settings.BASE_DIR) / "static" / "css" / "base.css").read_text(encoding="utf-8")
        queue_scroll_block = re.search(r"\.grading-queue-scroll\s*\{([^}]*)\}", base_css)
        self.assertIsNotNone(queue_scroll_block)
        self.assertIn("max-height: min(380px, 42vh);", queue_scroll_block.group(1))
        self.assertIn("overflow-y: auto !important;", queue_scroll_block.group(1))
        self.assertIn(".grading-queue-scroll::-webkit-scrollbar-thumb:active", base_css)
        self.assertIn("scrollbar-color: #71717a #eceae6;", base_css)
        active_card_block = re.search(
            r"\.grading-queue-card\.is-active,\s*\.grading-queue-card\[data-selected-student=\"true\"\]\s*\{([^}]*)\}",
            base_css,
        )
        self.assertIsNotNone(active_card_block)
        self.assertIn("border: 2px solid #16a34a;", active_card_block.group(1))
        self.assertIn("background-color: #f0fdf4;", active_card_block.group(1))

        # Verify large batch (40 submissions across sections) renders all rows inside the bounded scroll wrapper
        for idx in range(38):
            sec_code = "B" if idx < 20 else "C"
            batch_student = Student.objects.create(
                id_number=str(31900100 + idx),
                first_name=f"Alumno{idx:02d}",
                last_name=f"Lote{idx:02d}",
                grade="4to Año",
                section=sec_code,
            )
            Submission.objects.create(
                exam=exam_a,
                student=batch_student,
                status=SubmissionStatus.SUBMITTED,
                started_at=now - timedelta(minutes=15),
                submitted_at=now - timedelta(minutes=2),
            )
        large_resp = self.client.get(
            reverse("assessments:submission_grade", args=[exam_a.pk, sub_a_pending.pk])
        )
        self.assertEqual(large_resp.status_code, 200)
        self.assertEqual(large_resp.context["gradable_total_count"], 40)
        large_html = large_resp.content.decode("utf-8")
        self.assertIn("40 entregas", large_html)
        self.assertEqual(large_html.count('data-queue-item="true"'), 40)
        self.assertLess(
            large_html.index('id="grade-submit-btn"'),
            large_html.index('id="grading-queue-list"'),
        )

        queue_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "grading_queue.js"
        ).read_text(encoding="utf-8")
        self.assertIn("initGradingQueue", queue_js)
        self.assertIn("data-queue-filter", queue_js)
        self.assertIn("grading-exam-switcher", queue_js)

    def test_cerrar_evaluacion_hidden_and_rejected_for_expired_closed_or_locked_exams(self):
        from assessments.use_cases.authoring import close_exam
        from assessments.use_cases.exceptions import OperationNotAllowed

        now = timezone.now()
        q_spec = [
            {
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": "Pregunta de control de cierre.",
                "max_points": Decimal("5.00"),
                "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
            }
        ]

        # 1) Genuinely active/open deployed exam -> shows Cerrar evaluación and allows closing
        active_exam = create_exam(
            creator=self.educator,
            title="Examen_Activo_Cerrable",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        active_exam = deploy_exam(exam=active_exam, educator=self.educator)
        self.assertTrue(active_exam.can_close)
        active_detail = self.client.get(reverse("assessments:exam_detail", args=[active_exam.pk]))
        self.assertEqual(active_detail.status_code, 200)
        self.assertContains(active_detail, 'data-close-exam-btn="true"')
        self.assertContains(active_detail, "Cerrar evaluación")

        # 2) Close it once -> succeeds; afterwards Cerrar evaluación is omitted and re-closing is rejected
        close_resp = self.client.post(reverse("assessments:exam_close", args=[active_exam.pk]))
        self.assertRedirects(close_resp, reverse("assessments:exam_detail", args=[active_exam.pk]))
        active_exam.refresh_from_db()
        self.assertEqual(active_exam.state, ExamState.CLOSED)
        self.assertFalse(active_exam.can_close)

        closed_detail = self.client.get(reverse("assessments:exam_detail", args=[active_exam.pk]))
        self.assertNotContains(closed_detail, 'data-close-exam-btn="true"')
        self.assertNotContains(closed_detail, "Cerrar evaluación")

        with self.assertRaises(OperationNotAllowed):
            close_exam(exam=active_exam, educator=self.educator)
        reclose_ajax = self.client.post(
            reverse("assessments:exam_close", args=[active_exam.pk]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(reclose_ajax.status_code, 400)
        self.assertFalse(reclose_ajax.json()["ok"])

        # 3) Time-expired deployed exam (even while state=='deployed') -> omits Cerrar evaluación & rejects close
        expired_exam = create_exam(
            creator=self.educator,
            title="Examen_Expirado_No_Cerrable",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(hours=3),
            end_window=now - timedelta(minutes=10),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        expired_exam.state = ExamState.DEPLOYED
        expired_exam.deployed_at = now - timedelta(hours=3)
        expired_exam.is_manually_locked = False
        expired_exam.save(update_fields=["state", "deployed_at", "is_manually_locked"])
        self.assertTrue(expired_exam.is_time_expired)
        self.assertFalse(expired_exam.can_close)

        exp_detail = self.client.get(reverse("assessments:exam_detail", args=[expired_exam.pk]))
        self.assertEqual(exp_detail.status_code, 200)
        self.assertNotContains(exp_detail, 'data-close-exam-btn="true"')
        self.assertNotContains(exp_detail, "Cerrar evaluación")

        with self.assertRaises(OperationNotAllowed):
            close_exam(exam=expired_exam, educator=self.educator)
        exp_close_ajax = self.client.post(
            reverse("assessments:exam_close", args=[expired_exam.pk]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(exp_close_ajax.status_code, 400)
        self.assertIn("venció", exp_close_ajax.json().get("error", ""))

        # 4) Locked/auto-closed active-window exam -> omits Cerrar evaluación & rejects close
        locked_exam = create_exam(
            creator=self.educator,
            title="Examen_Bloqueado_No_Cerrable",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now - timedelta(minutes=10),
            end_window=now + timedelta(hours=2),
            duration_minutes=45,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        locked_exam = deploy_exam(exam=locked_exam, educator=self.educator)
        locked_exam.is_manually_locked = True
        locked_exam.save(update_fields=["is_manually_locked"])
        self.assertFalse(locked_exam.can_close)

        locked_detail = self.client.get(reverse("assessments:exam_detail", args=[locked_exam.pk]))
        self.assertNotContains(locked_detail, 'data-close-exam-btn="true"')
        self.assertNotContains(locked_detail, "Cerrar evaluación")
        with self.assertRaises(OperationNotAllowed):
            close_exam(exam=locked_exam, educator=self.educator)

        # 5) Live countdown expiration script also hides data-close-exam-form in real time
        evals_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_evaluations.js"
        ).read_text(encoding="utf-8")
        self.assertIn('data-close-exam-form="true"', evals_js)

    def test_empty_trash_clears_educator_trash_with_audit_preservation_and_isolation(self):
        from urllib.parse import urlencode

        from assessments.models import ExamAuditAction, ExamAuditLog
        from assessments.use_cases.authoring import delete_exam, restore_exam
        from assessments.use_cases.exceptions import OperationNotAllowed

        now = timezone.now()
        q_spec = [
            {
                "question_type": QuestionType.TRUE_FALSE,
                "prompt_content": "Pregunta de prueba papelera.",
                "max_points": Decimal("5.00"),
                "correct_answer_payload": {"ui_type": "truefalse", "answer": "true"},
            }
        ]

        # 1) When Trash is empty, Vaciar papelera button is cleanly omitted
        empty_trash_resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        )
        self.assertEqual(empty_trash_resp.status_code, 200)
        self.assertNotContains(empty_trash_resp, 'id="empty-trash-btn"')
        self.assertNotContains(empty_trash_resp, 'data-empty-trash-form="true"')

        # 2) Create 2 trashed exams + 1 active exam for self.educator, and 1 trashed exam for other_educator
        trashed_1 = create_exam(
            creator=self.educator,
            title="Examen_Papelera_Vaciar_1",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        trashed_2 = create_exam(
            creator=self.educator,
            title="Examen_Papelera_Vaciar_2",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        active_keep = create_exam(
            creator=self.educator,
            title="Examen_Activo_Conservar",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )
        other_trashed = create_exam(
            creator=self.other_educator,
            title="Examen_Otro_Docente_Papelera",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=now + timedelta(hours=1),
            end_window=now + timedelta(hours=2),
            duration_minutes=30,
            max_score=Decimal("5.00"),
            questions=q_spec,
        )

        delete_exam(exam=trashed_1, educator=self.educator)
        delete_exam(exam=trashed_2, educator=self.educator)
        delete_exam(exam=other_trashed, educator=self.other_educator)

        # 3) Trash view now renders Vaciar papelera with confirmation modal attributes and accurate count
        filled_resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        )
        self.assertEqual(filled_resp.status_code, 200)
        self.assertContains(filled_resp, 'id="empty-trash-btn"')
        self.assertContains(filled_resp, 'data-empty-trash-form="true"')
        self.assertContains(filled_resp, 'data-confirm-title="Vaciar papelera"')
        self.assertContains(filled_resp, "Vaciar papelera")
        self.assertContains(filled_resp, "2 en papelera")

        # GET on endpoint is rejected (POST only)
        self.assertEqual(
            self.client.get(reverse("assessments:exam_trash_empty")).status_code,
            405,
        )

        # 4) POST empties only self.educator's trash, stays on trash subview preserving filters, and keeps DB audit records
        post_resp = self.client.post(
            reverse("assessments:exam_trash_empty"),
            {"grade": "4to Año", "section": "A"},
        )
        expected_qs = urlencode(
            {
                "view": "evaluations",
                "subview": "trash",
                "grade": "4to Año",
                "section": "A",
            }
        )
        self.assertRedirects(
            post_resp,
            f"{reverse('assessments:educator_dashboard')}?{expected_qs}",
        )

        # Updated trash view shows 0 items and omits Vaciar papelera
        after_resp = self.client.get(
            f"{reverse('assessments:educator_dashboard')}?view=evaluations&subview=trash"
        )
        self.assertContains(after_resp, "0 en papelera")
        self.assertNotContains(after_resp, 'id="empty-trash-btn"')
        self.assertNotContains(after_resp, "Examen_Papelera_Vaciar_1")
        self.assertNotContains(after_resp, "Examen_Papelera_Vaciar_2")

        # Emptied exams remain in DB for audit with purged_at set, audit log recorded, and restore blocked
        for emptied in (trashed_1, trashed_2):
            emptied.refresh_from_db()
            self.assertIsNotNone(emptied.purged_at)
            self.assertTrue(Exam.objects.filter(pk=emptied.pk).exists())
            self.assertFalse(Exam.objects.in_trash().filter(pk=emptied.pk).exists())
            self.assertTrue(
                ExamAuditLog.objects.filter(
                    exam=emptied,
                    action=ExamAuditAction.TRASH_EXPIRED,
                    actor=self.educator,
                ).exists()
            )
            audit_entry = ExamAuditLog.objects.filter(
                exam=emptied,
                action=ExamAuditAction.TRASH_EXPIRED,
                actor=self.educator,
            ).first()
            self.assertTrue(audit_entry.metadata.get("manual_empty_trash"))
            self.assertTrue(audit_entry.metadata.get("retained_for_audit"))
            with self.assertRaises(OperationNotAllowed):
                restore_exam(exam=emptied, educator=self.educator)

        # Current educator's active exam and other educator's trashed exam are completely untouched
        self.assertTrue(Exam.objects.active().filter(pk=active_keep.pk).exists())
        self.assertTrue(Exam.objects.in_trash().filter(pk=other_trashed.pk).exists())

        # Re-posting when already empty is safe and idempotent
        second_resp = self.client.post(
            reverse("assessments:exam_trash_empty"),
            follow=True,
        )
        self.assertEqual(second_resp.status_code, 200)
        self.assertContains(second_resp, "La papelera ya se encontraba vacía.")

    def test_draft_identity_preserved_across_reopen_reload_and_races_without_duplicates(self):
        self.client.force_login(self.educator)
        save_url = reverse("assessments:exam_save_api")
        today_iso = timezone.localdate().isoformat()
        initial_draft_count = Exam.objects.filter(creator=self.educator).count()

        # 1) Initial unnamed autosave with draft_token creates a single "sin nombre" draft
        token_1 = "dt_reload_race_001"
        base_payload = {
            "title": "",
            "subject": "ITP",
            "grade": "4to Año",
            "section": "A",
            "date": today_iso,
            "duration": 45,
            "max_score": 20,
            "autosave": True,
            "publish": False,
            "use_unnamed_title": True,
            "draft_token": token_1,
            "sections": [
                {
                    "title": "Sección 1",
                    "questions": [
                        {
                            "type": "short",
                            "prompt": "Pregunta inicial antes de recargar",
                            "points": 20,
                            "answer": "Respuesta 1",
                        }
                    ],
                }
            ],
        }
        resp_1 = self.client.post(
            save_url,
            data=json.dumps(base_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_1.status_code, 200)
        data_1 = resp_1.json()
        self.assertTrue(data_1["ok"])
        self.assertEqual(data_1["title"], "sin nombre")
        self.assertEqual(data_1["draft_token"], token_1)
        draft_pk = data_1["exam_id"]
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 1,
        )

        # 2) Simulated forced reload / pagehide / concurrent autosave STILL omitting exam_id
        #    but carrying the same draft_token must update the exact same draft in place
        reload_payload = dict(base_payload)
        reload_payload["sections"] = [
            {
                "title": "Sección 1",
                "questions": [
                    {
                        "type": "short",
                        "prompt": "Pregunta actualizada tras recarga forzada",
                        "points": 20,
                        "answer": "Respuesta 2",
                    }
                ],
            }
        ]
        resp_2 = self.client.post(
            save_url,
            data=json.dumps(reload_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_2.status_code, 200)
        data_2 = resp_2.json()
        self.assertTrue(data_2["ok"])
        self.assertEqual(data_2["exam_id"], draft_pk)
        self.assertEqual(data_2["draft_token"], token_1)
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 1,
        )
        reloaded_draft = Exam.objects.get(pk=draft_pk)
        self.assertEqual(
            reloaded_draft.questions.first().prompt_content,
            "Pregunta actualizada tras recarga forzada",
        )

        # 3) Reopening the saved "sin nombre" draft via exam_edit & ?view=creator&edit=<pk>
        #    exposes id and draft_token in creator-edit-exam-data and keeps URL helpers intact
        edit_resp = self.client.get(reverse("assessments:exam_edit", args=[draft_pk]))
        self.assertEqual(edit_resp.status_code, 200)
        edit_html = edit_resp.content.decode("utf-8")
        self.assertIn('data-dashboard-url="/educator/"', edit_html)
        self.assertIn("switchTopView(urlParams.get(\"view\") || activeView, true, true)", edit_html)
        edit_json_match = re.search(
            r'<script id="creator-edit-exam-data"[^>]*>(.*?)</script>',
            edit_html,
            re.S,
        )
        self.assertIsNotNone(edit_json_match)
        serialized_edit = json.loads(edit_json_match.group(1))
        self.assertEqual(serialized_edit["id"], draft_pk)
        self.assertEqual(serialized_edit["draft_token"], token_1)
        self.assertEqual(serialized_edit["title"], "sin nombre")

        # 4) Explicit save (Guardar borrador) with same draft_token/exam_id updates in place
        explicit_payload = dict(reload_payload)
        explicit_payload.update(
            {
                "exam_id": draft_pk,
                "title": "Parcial consolidado",
                "autosave": False,
                "publish": False,
            }
        )
        resp_3 = self.client.post(
            save_url,
            data=json.dumps(explicit_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_3.status_code, 200)
        data_3 = resp_3.json()
        self.assertTrue(data_3["ok"])
        self.assertEqual(data_3["exam_id"], draft_pk)
        self.assertEqual(data_3["title"], "Parcial consolidado")
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 1,
        )

        # 5) Legacy draft (empty draft_token) reopened and saved binds draft_token in place,
        #    so subsequent token-only reloads update that same legacy draft without duplicating
        legacy_draft = create_exam(
            creator=self.educator,
            title="sin nombre",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(days=1),
            duration_minutes=45,
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Pregunta borrador previo",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"answer": "OK"},
                }
            ],
            allow_empty_questions=True,
            allow_incomplete_questions=True,
        )
        self.assertEqual(legacy_draft.draft_token, "")
        legacy_token = "dt_legacy_bound_002"
        legacy_update = dict(base_payload)
        legacy_update["exam_id"] = legacy_draft.pk
        legacy_update["draft_token"] = legacy_token
        resp_legacy_1 = self.client.post(
            save_url,
            data=json.dumps(legacy_update),
            content_type="application/json",
        )
        self.assertEqual(resp_legacy_1.status_code, 200)
        self.assertEqual(resp_legacy_1.json()["exam_id"], legacy_draft.pk)
        legacy_draft.refresh_from_db()
        self.assertEqual(legacy_draft.draft_token, legacy_token)

        legacy_reload_without_id = dict(legacy_update)
        legacy_reload_without_id.pop("exam_id")
        resp_legacy_2 = self.client.post(
            save_url,
            data=json.dumps(legacy_reload_without_id),
            content_type="application/json",
        )
        self.assertEqual(resp_legacy_2.status_code, 200)
        self.assertEqual(resp_legacy_2.json()["exam_id"], legacy_draft.pk)
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 2,
        )

        # 6) Tokenless rapid unnamed autosaves consolidate into one draft instead of duplicating
        tokenless_payload = dict(base_payload)
        tokenless_payload.pop("draft_token")
        tokenless_payload["section"] = "B"
        resp_tl_1 = self.client.post(
            save_url,
            data=json.dumps(tokenless_payload),
            content_type="application/json",
        )
        resp_tl_2 = self.client.post(
            save_url,
            data=json.dumps(tokenless_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_tl_1.status_code, 200)
        self.assertEqual(resp_tl_2.status_code, 200)
        self.assertEqual(resp_tl_1.json()["exam_id"], resp_tl_2.json()["exam_id"])
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 3,
        )

        # 7) Trashed draft token returns 404 (never resurrects or duplicates);
        #    published draft token returns 403 EXAM_PUBLISHED_LOCKED (never duplicates)
        delete_exam(exam=legacy_draft, educator=self.educator)
        trashed_retry = self.client.post(
            save_url,
            data=json.dumps(legacy_reload_without_id),
            content_type="application/json",
        )
        self.assertEqual(trashed_retry.status_code, 404)
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 3,
        )

        deploy_exam(exam=Exam.objects.get(pk=draft_pk), educator=self.educator)
        published_retry = self.client.post(
            save_url,
            data=json.dumps(reload_payload),
            content_type="application/json",
        )
        self.assertEqual(published_retry.status_code, 403)
        self.assertEqual(published_retry.json().get("code"), "EXAM_PUBLISHED_LOCKED")
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 3,
        )

        # 8) A legitimately new exam with a fresh draft_token creates a distinct draft
        fresh_payload = dict(base_payload)
        fresh_payload["draft_token"] = "dt_fresh_new_exam_003"
        resp_fresh = self.client.post(
            save_url,
            data=json.dumps(fresh_payload),
            content_type="application/json",
        )
        self.assertEqual(resp_fresh.status_code, 200)
        self.assertNotEqual(resp_fresh.json()["exam_id"], draft_pk)
        self.assertEqual(
            Exam.objects.filter(creator=self.educator).count(),
            initial_draft_count + 4,
        )

        # 9) Frontend JS contracts for draft identity preservation & race guards
        builder_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js"
        ).read_text(encoding="utf-8")
        portal_edu_js = (
            Path(settings.BASE_DIR) / "static" / "js" / "educator_portal.js"
        ).read_text(encoding="utf-8")
        self.assertIn("inFlightAutosavePromise", builder_js)
        self.assertIn("syncCreatorUrlWithDraftId", builder_js)
        self.assertIn("getCurrentCreatorHref", builder_js)
        self.assertIn("computeDraftPayloadSignature", builder_js)
        self.assertIn("payload.draft_token = ensureDraftToken()", builder_js)
        self.assertIn("getDashboardBasePath", portal_edu_js)
        self.assertIn("isExamEditPathname", portal_edu_js)
        self.assertIn("creatorGetEditingExamId", portal_edu_js)

    def test_exam_delete_idempotent_no_user_row_lock_deadlock_and_frontend_guards(self):
        from unittest.mock import patch
        from django.db import OperationalError

        self.client.force_login(self.educator)
        target_exam = create_exam(
            creator=self.educator,
            title="Examen_Delete_Idempotente",
            subject="ITP",
            grade="4to Año",
            section="A",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(hours=2),
            duration_minutes=45,
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Pregunta de prueba de borrado",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"answer": "OK"},
                }
            ],
            allow_empty_questions=True,
            allow_incomplete_questions=True,
        )
        delete_url = reverse("assessments:exam_delete", args=[target_exam.pk])

        # 1) First POST soft-deletes cleanly and stays on Evaluaciones
        resp_1 = self.client.post(delete_url, {"grade": "4to Año", "section": "A"})
        self.assertEqual(resp_1.status_code, 302)
        self.assertIn("view=evaluations", resp_1["Location"])
        target_exam.refresh_from_db()
        self.assertIsNotNone(target_exam.deleted_at)
        self.assertEqual(
            ExamAuditLog.objects.filter(exam=target_exam, action=ExamAuditAction.TRASHED).count(),
            1,
        )

        # 2) Repeated / concurrent POST for the exact same exam is idempotent (no 404, no 500, no duplicate log)
        resp_2 = self.client.post(delete_url, {"grade": "4to Año", "section": "A"}, follow=True)
        self.assertEqual(resp_2.status_code, 200)
        self.assertContains(resp_2, "ya se encontraba en la papelera")
        self.assertEqual(
            ExamAuditLog.objects.filter(exam=target_exam, action=ExamAuditAction.TRASHED).count(),
            1,
        )

        # 3) delete_exam retries cleanly on a transient PostgreSQL deadlock error
        retry_exam = create_exam(
            creator=self.educator,
            title="Examen_Delete_Deadlock_Retry",
            subject="ITP",
            grade="4to Año",
            section="B",
            start_window=timezone.now(),
            end_window=timezone.now() + timedelta(hours=2),
            duration_minutes=45,
            questions=[
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": "Pregunta de reintento",
                    "max_points": Decimal("20.00"),
                    "correct_answer_payload": {"answer": "OK"},
                }
            ],
            allow_empty_questions=True,
            allow_incomplete_questions=True,
        )
        original_create = ExamAuditLog.objects.create
        calls = {"count": 0}

        def flaky_audit_create(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise OperationalError("deadlock detected")
            return original_create(*args, **kwargs)

        with patch.object(ExamAuditLog.objects, "create", side_effect=flaky_audit_create):
            deleted = delete_exam(exam=retry_exam, educator=self.educator)
        self.assertEqual(calls["count"], 2)
        self.assertIsNotNone(deleted.deleted_at)

        # 4) Backend lock hygiene & frontend double-submit / autosave race guards
        views_src = (Path(settings.BASE_DIR) / "assessments" / "views.py").read_text(encoding="utf-8")
        authoring_src = (Path(settings.BASE_DIR) / "assessments" / "use_cases" / "authoring.py").read_text(encoding="utf-8")
        builder_js = (Path(settings.BASE_DIR) / "static" / "js" / "creator_builder.js").read_text(encoding="utf-8")
        app_js = (Path(settings.BASE_DIR) / "static" / "js" / "app.js").read_text(encoding="utf-8")
        portal_js = (Path(settings.BASE_DIR) / "static" / "js" / "portal.js").read_text(encoding="utf-8")

        self.assertNotIn("User.objects.select_for_update()", views_src)
        self.assertIn("acquire_educator_exam_lock(request.user.pk)", views_src)
        self.assertIn("pg_advisory_xact_lock", authoring_src)
        self.assertIn("select_for_update(no_key=True)", authoring_src)
        self.assertIn("creatorCancelPendingSavesForExam", builder_js)
        self.assertIn("if (!isCreatorViewVisible()) {", builder_js)
        self.assertIn('form.dataset.submitting === "1"', app_js)
        self.assertIn('form.dataset.deleteSubmitted === "1"', portal_js)
        self.assertIn('form.matches("form[data-confirm]") && form.dataset.confirmed !== "1"', portal_js)













