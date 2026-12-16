import json
import tempfile
from decimal import Decimal
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from assessments.admin import StaffUserCreationForm
from assessments.domain.subjects import SUBJECT_NAMES
from assessments.forms import StudentForm
from assessments.models import (
    AcademicGroup,
    Exam,
    ExamList,
    ExamMedia,
    ExamState,
    Question,
    QuestionType,
    Student,
    Subject,
    Submission,
    SubmissionStatus,
    User,
    UserRole,
)
from assessments.use_cases.authoring import create_exam
from assessments.use_cases.exceptions import InvalidExam


def flatten_choices(choices):
    flattened = []
    for value, label in choices:
        if isinstance(label, (list, tuple)):
            flattened.extend(flatten_choices(label))
        else:
            flattened.append((value, label))
    return flattened


def choice_group_labels(choices):
    return [
        name
        for name, options in choices
        if isinstance(options, (list, tuple))
    ]


class PortalsIntegrationTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_user(
            email="admin@test.com",
            password="adminpassword123",
            first_name="Admin",
            last_name="Loyola",
            role=UserRole.ADMIN,
        )
        self.educator_user = User.objects.create_user(
            email="german.damas@loyola.edu",
            password="teacherpassword123",
            first_name="Germán",
            last_name="Damas",
            role=UserRole.EDUCATOR,
        )
        self.student = Student.objects.create(
            id_number="V-28.123.456",
            first_name="Andrés",
            last_name="Bello",
            grade="4to Año",
            section="A",
        )

    def test_admin_supervision_homepage(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("assessments:supervision"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h2 class="text-2xl font-black text-neutral-900 tracking-tight">Inicio</h2>')
        self.assertNotContains(response, "Supervisión Institucional")
        self.assertNotContains(response, "Panel de Control")
        self.assertNotContains(response, "#faeae8")
        self.assertContains(response, "loyola-institutional-pill")
        html = response.content.decode("utf-8")
        self.assertLess(html.index('id="admin-home-hero"'), html.index('id="admin-calendar-panel"'))
        self.assertLess(html.index('id="admin-calendar-panel"'), html.index('id="admin-institutional-vision"'))
        self.assertLess(html.index('id="admin-calendar-panel"'), html.index("Ad Majorem Dei Gloriam"))
        login_response = self.client_class().get(reverse("assessments:login"))
        self.assertEqual(login_response.status_code, 200)
        self.assertNotContains(login_response, "Sólo acceso institucional")
        self.assertContains(response, "Directorio Académico")
        self.assertContains(response, "Calendario de Evaluaciones")
        self.assertContains(response, "Próximos Exámenes")
        self.assertContains(response, "Educación Inicial")
        self.assertContains(response, 'id="admin-academic-levels"')
        self.assertContains(response, "Kinder 1")
        self.assertContains(response, "6to Grado")
        self.assertContains(response, "3er Año")
        self.assertContains(response, "Examen de Matemáticas")
        self.assertContains(response, 'id="master-levels" data-accordion-panel="master-levels"')
        self.assertContains(response, 'data-accordion-chevron="master-chevron" class="hidden')
        self.assertContains(response, "bg-canvas")
        self.assertContains(response, 'data-admin-panel="users" class="hidden')
        self.assertContains(response, 'data-admin-panel="subjects" class="hidden')
        self.assertContains(response, 'data-admin-panel="periods" class="hidden')
        self.assertContains(response, 'data-admin-panel="roster" class="hidden')
        self.assertContains(response, 'data-admin-panel="evaluations" class="hidden')
        self.assertContains(response, 'data-admin-view="directory"')
        self.assertContains(response, 'id="portal-nav-back"')
        self.assertContains(response, 'id="portal-nav-forward"')
        self.assertContains(response, "portal-nav-arrow")
        self.assertNotContains(response, "Volver al panel")
        self.assertNotContains(response, "Solo lectura")
        self.assertNotContains(response, "navigateAdminHistory")
        self.assertNotContains(response, 'title="Retroceder"')
        self.assertNotContains(response, 'title="Avanzar"')
        self.assertContains(response, 'data-accordion-group="directory-levels"')
        self.assertContains(response, 'data-accordion-group="directory-grades"')
        for view in ("users", "subjects", "periods", "roster"):
            self.assertGreaterEqual(
                response.content.count(f'data-admin-view="{view}"'.encode()),
                2,
            )
        self.assertContains(response, "admin_mock_crud.js")
        self.assertContains(response, 'id="admin-portal-data"')
        self.assertContains(response, "Elena Educator")
        self.assertContains(response, 'id="admin-search"')
        self.assertContains(response, 'id="admin-search-results"')
        for action in (
            "mock-reset",
            "user-new",
            "user-list",
            "workload-open",
            "subject-list",
            "period-edit",
            "period-close",
            "roster-open",
            "roster-section",
            "evaluation-section",
            "calendar-open",
        ):
            self.assertContains(response, f'data-action="{action}"')
        self.assertContains(response, 'id="admin-upcoming-list"')
        self.assertContains(response, 'id="admin-evaluation-upcoming-list"')
        self.assertContains(response, 'id="admin-calendar-panel"')
        self.assertContains(response, 'id="admin-calendar-grid"')
        self.assertContains(response, 'id="admin-calendar-month"')
        self.assertContains(response, 'id="admin-calendar-data"')
        self.assertContains(response, 'id="admin-calendar-prev"')
        self.assertContains(response, 'id="admin-calendar-next"')
        self.assertNotContains(response, "Crear Nueva Prueba")
        self.assertNotContains(response, reverse("assessments:exam_create"))
        calendar_data = response.context["admin_calendar_events"]
        self.assertTrue(calendar_data)
        exam = Exam.objects.get(title="Examen de Matemáticas")
        exam_key = timezone.localtime(exam.start_window).strftime("%Y-%m-%d")
        self.assertIn(exam_key, calendar_data)
        titles = [event["title"] for event in calendar_data[exam_key]]
        self.assertIn("Examen de Matemáticas", titles)
        for submission in Submission.objects.filter(submitted_at__isnull=False):
            self.assertLessEqual(submission.started_at, submission.submitted_at)
            self.assertLessEqual(submission.submitted_at, timezone.now())
        self.assertContains(response, "Salir")
        logout_url = reverse("assessments:logout")
        self.assertContains(response, f'action="{logout_url}"')
        html = response.content.decode()
        header_start = html.index("<header")
        header_end = html.index("</header>", header_start)
        logout_pos = html.index(f'action="{logout_url}"', header_start)
        self.assertLess(logout_pos, header_end)
        self.assertNotIn(f'action="{logout_url}"', html[:header_start])
        self.assertContains(response, "<span>Loyola Gumilla</span>")
        self.assertNotContains(response, "/admin/assessments/")
        self.assertNotContains(response, "admin-students-modal")
        self.assertNotContains(response, 'data-action="evaluation-new"')

    def test_student_form_grade_choices_have_no_duplicates(self):
        form = StudentForm()
        values = [value for value, _label in form.fields["grade"].choices]
        self.assertEqual(len(values), len(set(values)))

    def test_import_students_rejects_out_of_catalog_grade(self):
        call_command("seed_portal_data", verbosity=0)
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "students.csv"
            csv_path.write_text(
                "id_number,first_name,last_name,grade,section\n"
                "9001,Fuera,De Catalogo,11,A\n",
                encoding="utf-8",
            )
            with self.assertRaises(CommandError):
                call_command("import_students", file=str(csv_path), verbosity=0)
        self.assertFalse(Student.objects.filter(id_number="9001").exists())

    def test_educator_portal_all_views_and_modals(self):
        self.client.force_login(self.educator_user)
        response = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="view-home"')
        self.assertContains(response, 'id="view-creator"')
        self.assertContains(response, 'id="view-evaluations"')
        self.assertContains(response, 'id="view-stats"')
        self.assertContains(response, 'id="summary-badge-modal"')
        self.assertContains(response, 'id="students-modal"')
        self.assertContains(response, 'id="calendar-modal"')
        self.assertContains(response, 'id="confirm-create-modal"')
        self.assertContains(response, 'id="portal-init-data"')
        self.assertContains(response, 'id="subtab-btn-grading"')
        self.assertContains(response, 'data-direct-grade-link="true"')
        self.assertNotContains(response, 'id="eval-subview-grading"')
        self.assertContains(response, 'id="stats-rows-data"')
        self.assertContains(response, "Crear evaluación")
        self.assertNotContains(response, 'id="student-answered-count"')
        self.assertNotContains(response, "submitSimulatedStudentExam")
        self.assertContains(response, "educator_portal.js")

    def test_login_requires_password_and_matching_role(self):
        login_url = reverse("assessments:login")
        response = self.client.post(
            login_url,
            {
                "username": "admin@test.com",
                "password": "",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            login_url,
            {
                "username": "german.damas@loyola.edu",
                "password": "teacherpassword123",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Correo o contraseña incorrectos")
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            login_url,
            {
                "username": "german.damas@loyola.edu",
                "password": "teacherpassword123",
                "role": "educator",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session["_auth_user_id"], str(self.educator_user.pk))

    def test_admin_login_redirects_to_supervision(self):
        response = self.client.post(
            reverse("assessments:login"),
            {
                "username": "admin@test.com",
                "password": "adminpassword123",
                "role": "admin",
            },
        )
        self.assertRedirects(
            response,
            reverse("assessments:supervision"),
            fetch_redirect_response=False,
        )

    def test_role_mismatched_next_redirect_falls_back_to_role_home(self):
        login_url = reverse("assessments:login")
        response = self.client.post(
            login_url + "?next=/supervision/",
            {
                "username": "german.damas@loyola.edu",
                "password": "teacherpassword123",
                "role": "educator",
            },
        )
        self.assertRedirects(
            response,
            reverse("assessments:educator_dashboard"),
            fetch_redirect_response=False,
        )

        self.client.logout()
        response = self.client.post(
            login_url + "?next=/educator/",
            {
                "username": "admin@test.com",
                "password": "adminpassword123",
                "role": "admin",
            },
        )
        self.assertRedirects(
            response,
            reverse("assessments:supervision"),
            fetch_redirect_response=False,
        )

    def test_unrelated_internal_next_redirect_falls_back_to_role_home(self):
        response = self.client.post(
            reverse("assessments:login") + "?next=/admin/",
            {
                "username": "admin@test.com",
                "password": "adminpassword123",
                "role": "admin",
            },
        )
        self.assertRedirects(
            response,
            reverse("assessments:supervision"),
            fetch_redirect_response=False,
        )

    def test_staff_role_matrix_denies_cross_role_views(self):
        self.client.force_login(self.educator_user)
        self.assertEqual(
            self.client.get(reverse("assessments:supervision")).status_code, 403
        )
        self.assertEqual(self.client.get(reverse("assessments:roster")).status_code, 200)

        self.client.force_login(self.admin_user)
        self.assertEqual(
            self.client.get(reverse("assessments:educator_dashboard")).status_code, 403
        )
        self.assertEqual(self.client.get(reverse("assessments:roster")).status_code, 200)

    def test_security_settings_do_not_trust_request_host_for_csrf(self):
        self.assertNotIn(
            "assessments.middleware.DynamicOriginMiddleware", settings.MIDDLEWARE
        )
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertFalse(settings.CSRF_COOKIE_HTTPONLY)
        self.assertIn("http://127.0.0.1:8000", settings.CSRF_TRUSTED_ORIGINS)

    def test_login_failure_is_generic_and_does_not_reveal_role(self):
        login_url = reverse("assessments:login")
        client = Client()

        for credentials in (
            {
                "username": "admin@test.com",
                "password": "teacherpassword123",
                "role": "admin",
            },
            {
                "username": "german.damas@loyola.edu",
                "password": "wrong-password",
                "role": "admin",
            },
            {
                "username": "german.damas@loyola.edu",
                "password": "teacherpassword123",
                "role": "admin",
            },
        ):
            client.logout()
            response = client.post(login_url, credentials)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Correo o contraseña incorrectos")
            self.assertNotContains(response, "corresponde al acceso Profesor")
            self.assertNotContains(response, "corresponde al acceso Administrador")
            self.assertNotIn("_auth_user_id", client.session)

    def test_login_role_selection_cannot_escalate_privileges(self):
        response = self.client.post(
            reverse("assessments:login"),
            {
                "username": "german.damas@loyola.edu",
                "password": "teacherpassword123",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_allows_shared_password_when_role_matches(self):
        User.objects.create_user(
            email="shared@test.com",
            password="teacherpassword123",
            first_name="Shared",
            role=UserRole.ADMIN,
        )
        response = self.client.post(
            reverse("assessments:login"),
            {
                "username": "shared@test.com",
                "password": "teacherpassword123",
                "role": "admin",
            },
        )
        self.assertRedirects(
            response,
            reverse("assessments:supervision"),
            fetch_redirect_response=False,
        )
        self.assertIn("_auth_user_id", self.client.session)

    def test_staff_creation_allows_password_used_by_other_role(self):
        form = StaffUserCreationForm(
            data={
                "email": "new.educator@test.com",
                "first_name": "New",
                "last_name": "Educator",
                "role": UserRole.EDUCATOR,
                "password1": "adminpassword123",
                "password2": "adminpassword123",
                "is_active": True,
            }
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_staff_creation_rejects_weak_password(self):
        form = StaffUserCreationForm(
            data={
                "email": "weak.educator@test.com",
                "first_name": "Weak",
                "last_name": "Educator",
                "role": UserRole.EDUCATOR,
                "password1": "123456",
                "password2": "123456",
                "is_active": True,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("password2", form.errors)

    def test_login_role_selector_is_semantic_and_explanatory(self):
        response = self.client.get(reverse("assessments:login"))
        self.assertContains(response, 'id="login-role-hint"')
        self.assertContains(response, 'data-role-tab="admin"')
        self.assertContains(response, 'data-role-tab="educator"')
        self.assertContains(response, 'aria-pressed="true"')
        self.assertContains(response, "cada rol usa una clave distinta")

    def test_seed_demo_uses_distinct_role_passwords(self):
        call_command("seed_demo", password="beta2026", verbosity=0)
        admin = User.objects.get(email="admin@example.com")
        educator = User.objects.get(email="educator@example.com")
        self.assertTrue(admin.check_password("beta2026"))
        self.assertTrue(educator.check_password("beta2026-docente"))
        self.assertFalse(admin.check_password("beta2026-docente"))
        self.assertFalse(educator.check_password("beta2026"))

        with self.assertRaises(CommandError):
            call_command(
                "seed_demo",
                password="beta2026",
                educator_password="beta2026",
                verbosity=0,
            )

    def test_seed_demo_updates_legacy_educator_password(self):
        User.objects.create_user(
            email="educator@example.com",
            password="beta2026",
            first_name="Elena",
            last_name="Educator",
            role=UserRole.EDUCATOR,
        )
        call_command("seed_demo", password="beta2026", verbosity=0)
        educator = User.objects.get(email="educator@example.com")
        self.assertTrue(educator.check_password("beta2026-docente"))
        self.assertFalse(educator.check_password("beta2026"))

    def test_role_views_render_without_mock_data(self):
        self.client.force_login(self.admin_user)
        for name in ("supervision", "roster"):
            response = self.client.get(reverse(f"assessments:{name}"))
            self.assertEqual(response.status_code, 200, name)

        self.client.force_login(self.educator_user)
        urls = [
            reverse("assessments:educator_dashboard"),
            reverse("assessments:educator_evaluations") + "?classic=1",
            reverse("assessments:educator_stats") + "?classic=1",
            reverse("assessments:exam_create") + "?classic=1",
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

    def test_exam_form_uses_academic_catalog_selectors(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        response = self.client.get(
            reverse("assessments:exam_create")
            + "?classic=1&grade=4to+A%C3%B1o&section=B"
        )
        self.assertEqual(response.status_code, 200)
        exam_form = response.context["exam_form"]
        self.assertIsInstance(exam_form.fields["grade"], forms.ChoiceField)
        self.assertIsInstance(exam_form.fields["section"], forms.ChoiceField)
        self.assertIn(
            ("4to Año", "4to Año"),
            flatten_choices(exam_form.fields["grade"].choices),
        )
        self.assertIn(
            ("B", "B"),
            flatten_choices(exam_form.fields["section"].choices),
        )
        self.assertEqual(
            choice_group_labels(exam_form.fields["grade"].choices),
            [
                "Educación Inicial",
                "Educación Primaria",
                "Educación Secundaria",
            ],
        )
        self.assertEqual(exam_form.initial["grade"], "4to Año")
        self.assertEqual(exam_form.initial["section"], "B")
        self.assertContains(response, 'id="id_grade"')
        self.assertContains(response, 'id="id_section"')

    def test_educator_roster_uses_educator_workspace(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        response = self.client.get(reverse("assessments:roster"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Portal Docente")
        self.assertContains(response, 'id="portal-nav-back"')
        self.assertContains(response, 'data-fallback-url="/educator/"')
        self.assertNotContains(response, "Volver al panel")
        self.assertNotContains(response, 'href="/supervision/"')
        self.assertContains(response, "Seleccione un año")
        self.assertContains(response, "Seleccione una sección")
        self.assertContains(response, '<optgroup label="Educación Inicial">')
        self.assertContains(response, '<optgroup label="Educación Secundaria">')

    def test_admin_roster_uses_admin_workspace(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("assessments:roster"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Administración")
        self.assertContains(response, 'href="/supervision/"')
        self.assertContains(response, "Nómina estudiantil")

    def test_educator_home_programming_uses_academic_catalog(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        response = self.client.get(reverse("assessments:educator_dashboard"))
        grades = [
            group["grade"]
            for group in response.context["programming_by_grade"]
        ]
        self.assertIn("Maternal", grades)
        self.assertIn("5to Año", grades)
        self.assertNotIn("11", grades)
        self.assertEqual(response.context["section_count"], 45)
        self.assertContains(response, "year-maternal-panel")
        self.assertContains(response, "5to Año")
        self.assertContains(response, '<optgroup label="Educación Inicial">')

    def test_evaluator_filters_use_academic_catalog(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        response = self.client.get(
            reverse("assessments:educator_evaluations") + "?classic=1"
        )
        grade_values = [
            value
            for value, _label in flatten_choices(
                response.context["grade_options"]
            )
        ]
        self.assertIn("Maternal", grade_values)
        self.assertNotIn("11", grade_values)
        self.assertEqual(
            choice_group_labels(response.context["grade_options"]),
            [
                "Educación Inicial",
                "Educación Primaria",
                "Educación Secundaria",
            ],
        )
        self.assertEqual(
            set(response.context["section_options"]), {"A", "B", "C"}
        )

    def test_seeded_demo_students_use_catalog_grades(self):
        call_command("seed_demo", verbosity=0)
        self.assertFalse(Student.objects.filter(grade="11").exists())
        self.assertEqual(
            set(
                Student.objects.filter(
                    id_number__in=[
                        "10001001",
                        "10001002",
                        "10001003",
                        "10001004",
                        "10001005",
                    ]
                ).values_list("grade", flat=True)
            ),
            {"4to Año"},
        )

    def test_seed_portal_data_uses_full_subject_catalog_and_educator_owned_exams(self):
        call_command("seed_portal_data", verbosity=0)
        self.assertEqual(Subject.objects.count(), len(SUBJECT_NAMES))
        self.assertEqual(
            set(Subject.objects.values_list("name", flat=True)),
            set(SUBJECT_NAMES),
        )
        exams = list(Exam.objects.all())
        self.assertEqual(len(exams), len(SUBJECT_NAMES))
        for exam in exams:
            self.assertEqual(exam.creator.role, UserRole.EDUCATOR)
            self.assertIn(exam.subject, SUBJECT_NAMES)
        group = AcademicGroup.objects.filter(
            level="Educación Secundaria",
            grade="4to Año",
            section="A",
        ).get()
        self.assertIn("Pertenencia Ciudadana", group.subjects)

    def test_exam_model_rejects_admin_creator(self):
        now = timezone.now()
        with self.assertRaises(ValidationError):
            Exam.objects.create(
                creator=self.admin_user,
                title="Evaluación no docente",
                subject="Matemáticas",
                grade="4to Año",
                section="A",
                start_window=now,
                end_window=now + timezone.timedelta(hours=1),
                duration_minutes=30,
            )
        self.assertFalse(Exam.objects.filter(title="Evaluación no docente").exists())

    def test_admin_cannot_add_exams_in_django_admin(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse("admin:assessments_exam_add"))
        self.assertEqual(response.status_code, 403)

    def test_exam_lifecycle_and_admin_privacy(self):
        now = timezone.now()
        exam = Exam.objects.create(
            creator=self.educator_user,
            title="Ciclo completo de evaluación",
            subject="Matemáticas",
            grade="4to Año",
            section="A",
            start_window=now - timezone.timedelta(minutes=5),
            end_window=now + timezone.timedelta(hours=1),
            duration_minutes=30,
        )
        question = Question.objects.create(
            exam=exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Explica el teorema de Pitágoras.",
            max_points=Decimal("20.00"),
            order_index=1,
        )
        ExamList.objects.create(exam=exam, cedula=self.student)

        entry_url = reverse(
            "assessments:student_entry", args=[exam.link_token]
        )
        draft_response = self.client.post(
            entry_url, {"cedula": self.student.id_number}
        )
        self.assertEqual(draft_response.status_code, 410)
        self.assertFalse(Submission.objects.filter(exam=exam).exists())

        self.client.force_login(self.educator_user)
        deploy_response = self.client.post(
            reverse("assessments:exam_deploy", args=[exam.pk])
        )
        self.assertEqual(deploy_response.status_code, 302)
        exam.refresh_from_db()
        self.assertEqual(exam.state, ExamState.DEPLOYED)
        self.assertIsNotNone(exam.deployed_at)

        self.client.logout()
        start_response = self.client.post(
            entry_url, {"cedula": self.student.id_number}
        )
        self.assertRedirects(
            start_response,
            reverse("assessments:student_take", args=[exam.link_token]),
            fetch_redirect_response=False,
        )
        submission = Submission.objects.get(exam=exam)
        self.assertEqual(submission.status, SubmissionStatus.IN_PROGRESS)

        submit_response = self.client.post(
            reverse("assessments:student_submit", args=[exam.link_token]),
            data=json.dumps(
                {"answers": {str(question.pk): "a² + b² = c²"}}
            ),
            content_type="application/json",
        )
        self.assertEqual(submit_response.status_code, 200)
        submission.refresh_from_db()
        self.assertEqual(submission.status, SubmissionStatus.SUBMITTED)

        self.client.force_login(self.admin_user)
        admin_response = self.client.get(
            reverse("assessments:supervision")
        )
        self.assertEqual(admin_response.status_code, 200)
        self.assertContains(admin_response, "Ciclo completo de evaluación")
        self.assertNotContains(admin_response, self.student.full_name)
        self.assertNotContains(admin_response, self.student.id_number_display)
        self.assertNotContains(admin_response, "recent_submissions")

        self.client.force_login(self.educator_user)
        grade_response = self.client.post(
            reverse(
                "assessments:submission_grade_api",
                args=[submission.pk],
            ),
            data=json.dumps({"score": "18.50", "feedback": "Buen trabajo"}),
            content_type="application/json",
        )
        self.assertEqual(grade_response.status_code, 200)
        submission.refresh_from_db()
        self.assertEqual(submission.status, SubmissionStatus.GRADED)
        self.assertEqual(submission.final_score, Decimal("18.50"))
        self.assertIsNotNone(submission.graded_at)
        self.assertEqual(submission.graded_by, self.educator_user)

        self.client.force_login(self.admin_user)
        admin_after_grade = self.client.get(
            reverse("assessments:supervision")
        )
        self.assertContains(admin_after_grade, '"graded_count": 1')
        self.assertNotContains(admin_after_grade, self.student.full_name)

    def test_exam_save_api(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        payload = {
            "title": "Evaluación de Algoritmos",
            "subject": "Programación",
            "grade": "5to Año",
            "section": "B",
            "duration": 60,
            "max_score": "10,00",
            "questions": [
                {
                    "type": "simple",
                    "prompt": "¿Cuál es la complejidad de búsqueda binaria?",
                    "points": 5,
                    "options": ["O(1)", "O(log n)", "O(n)"],
                    "correct_index": 1,
                },
                {
                    "type": "truefalse",
                    "prompt": "Un árbol binario completo tiene todos sus niveles llenos.",
                    "points": 5,
                    "is_true": True,
                },
            ],
        }
        response = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data.get("ok"))
        self.assertEqual(data.get("title"), "Evaluación de Algoritmos")
        self.assertTrue(Exam.objects.filter(title="Evaluación de Algoritmos").exists())
        exam = Exam.objects.get(title="Evaluación de Algoritmos")
        self.assertEqual(exam.creator, self.educator_user)
        self.assertEqual(exam.subject, "Programación")
        self.assertEqual(exam.grade, "5to Año")
        self.assertEqual(exam.section, "B")
        self.assertEqual(exam.questions.count(), 2)

        invalid_payload = dict(payload, title="Fuera de catálogo", grade="11", section="A")
        invalid_response = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(invalid_payload),
            content_type="application/json",
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertFalse(Exam.objects.filter(title="Fuera de catálogo").exists())

    def test_exam_save_api_keeps_date_and_object_options(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        payload = {
            "title": "Evaluación con fecha y opciones",
            "subject": "Programación",
            "grade": "5to Año",
            "section": "B",
            "duration": 45,
            "date": "2030-05-20",
            "max_score": "5,00",
            "questions": [
                {
                    "type": "multiple",
                    "prompt": "¿Cuál opción es correcta?",
                    "points": 5,
                    "options": [
                        {"text": "Incorrecta", "correct": False},
                        {"text": "Correcta", "correct": True},
                    ],
                }
            ],
        }
        response = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        exam = Exam.objects.get(title="Evaluación con fecha y opciones")
        local_start = timezone.localtime(exam.start_window)
        self.assertEqual(local_start.date().isoformat(), "2030-05-20")
        self.assertEqual(exam.state, ExamState.DRAFT)
        question = exam.questions.get()
        self.assertEqual(question.correct_answer_payload["answer"], "B")
        self.assertEqual(
            [option["text"] for option in question.correct_answer_payload["options"]],
            ["Incorrecta", "Correcta"],
        )

    def test_exam_save_api_nested_sections_and_media(self):
        call_command("seed_portal_data", verbosity=0)
        self.client.force_login(self.educator_user)
        payload = {
            "title": "Evaluación por secciones",
            "subject": "Programación",
            "grade": "5to Año",
            "section": "B",
            "duration": 50,
            "date": "2030-06-10",
            "max_score": "10,00",
            "sections": [
                {
                    "title": "Fundamentos",
                    "media": [
                        {
                            "kind": "imagen",
                            "url": "https://example.com/esquema.png",
                            "title": "Esquema",
                        }
                    ],
                    "questions": [
                        {
                            "type": "simple",
                            "prompt": "¿Qué estructura usa LIFO?",
                            "points": 4,
                            "options": [
                                {"text": "Pila", "correct": True},
                                {"text": "Cola", "correct": False},
                            ],
                        }
                    ],
                },
                {
                    "title": "Relaciona conceptos",
                    "questions": [
                        {
                            "type": "matching",
                            "prompt": "Relaciona cada término con su definición.",
                            "points": 6,
                            "pairs": [
                                {"left": "Pila", "right": "LIFO"},
                                {"left": "Cola", "right": "FIFO"},
                            ],
                        }
                    ],
                },
            ],
        }
        response = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(
            data["detail_url"],
            reverse("assessments:exam_detail", args=[data["exam_id"]]),
        )

        exam = Exam.objects.get(title="Evaluación por secciones")
        sections = list(exam.sections.order_by("order_index", "pk"))
        self.assertEqual(
            [section.title for section in sections],
            ["Fundamentos", "Relaciona conceptos"],
        )
        questions = list(exam.questions.order_by("order_index", "pk"))
        self.assertEqual(
            [question.section_id for question in questions],
            [sections[0].pk, sections[1].pk],
        )
        self.assertEqual(
            questions[1].question_type, QuestionType.ESSAY
        )
        self.assertEqual(
            questions[1].correct_answer_payload["ui_type"], "matching"
        )
        self.assertEqual(
            questions[1].correct_answer_payload["pairs"][0]["left"], "Pila"
        )
        self.assertTrue(
            ExamMedia.objects.filter(
                exam=exam,
                section=sections[0],
                url="https://example.com/esquema.png",
            ).exists()
        )

    def test_creator_builder_ui_matches_prototype(self):
        self.client.force_login(self.educator_user)
        response = self.client.get(
            reverse("assessments:educator_dashboard") + "?view=creator"
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="creator-sections"')
        self.assertContains(response, 'id="creator-add-menu"')
        self.assertContains(response, 'data-save-url=')
        self.assertContains(response, 'data-deploy-url=')
        self.assertContains(response, "creator_builder.js")
        for label in (
            "Selección simple",
            "Selección múltiple",
            "Verdadero / Falso",
            "Respuesta corta",
            "Rellenar espacios",
            "Arrastrar y soltar",
            "Emparejamiento",
            "Multimedia",
        ):
            self.assertContains(response, label)

    def test_submission_grade_api(self):
        self.client.force_login(self.educator_user)
        now = timezone.now()
        exam = Exam.objects.create(
            creator=self.educator_user,
            title="Prueba Calificada",
            start_window=now - timezone.timedelta(hours=2),
            end_window=now + timezone.timedelta(hours=2),
            duration_minutes=30,
        )
        Question.objects.create(
            exam=exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Pregunta 1",
            max_points=Decimal("20.00"),
            order_index=1,
        )
        submission = Submission.objects.create(
            exam=exam,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timezone.timedelta(minutes=25),
            submitted_at=now - timezone.timedelta(minutes=5),
        )

        response = self.client.post(
            reverse("assessments:submission_grade_api", args=[submission.pk]),
            data=json.dumps({"score": "18.5"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data.get("ok"))
        self.assertEqual(Decimal(str(data.get("score"))), Decimal("18.5"))
        submission.refresh_from_db()
        self.assertEqual(submission.status, SubmissionStatus.GRADED)
        self.assertEqual(submission.final_score, Decimal("18.50"))

    def test_submission_grade_view_saves_score(self):
        self.client.force_login(self.educator_user)
        now = timezone.now()
        exam = Exam.objects.create(
            creator=self.educator_user,
            title="Prueba de calificación manual",
            start_window=now - timezone.timedelta(hours=2),
            end_window=now + timezone.timedelta(hours=2),
            duration_minutes=30,
        )
        Question.objects.create(
            exam=exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="Pregunta 1",
            max_points=Decimal("20.00"),
            order_index=1,
        )
        submission = Submission.objects.create(
            exam=exam,
            student=self.student,
            status=SubmissionStatus.SUBMITTED,
            started_at=now - timezone.timedelta(minutes=25),
            submitted_at=now - timezone.timedelta(minutes=5),
        )
        grade_url = reverse(
            "assessments:submission_grade",
            args=[exam.pk, submission.pk],
        )
        response = self.client.get(grade_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Calificación Final")

        response = self.client.post(grade_url, {"final_score": "17.50"})
        self.assertEqual(response.status_code, 302)
        submission.refresh_from_db()
        self.assertEqual(submission.status, SubmissionStatus.GRADED)
        self.assertEqual(submission.final_score, Decimal("17.50"))

    def test_admin_provisions_educator_with_subject(self):
        subject = Subject.objects.create(
            name="ITP", slug="itp", level="Educacion Secundaria"
        )
        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse("assessments:admin_user_save"),
            data=json.dumps(
                {
                    "name": "Nuevo Docente",
                    "email": "nuevo.docente@test.com",
                    "password": "secretpass123",
                    "role": "Docente",
                    "status": "Activo",
                    "subjects": "ITP",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email="nuevo.docente@test.com")
        self.assertEqual(user.role, UserRole.EDUCATOR)
        self.assertTrue(user.check_password("secretpass123"))
        self.assertEqual(
            list(user.subjects.values_list("name", flat=True)), [subject.name]
        )

    def test_educator_subject_scope_is_enforced(self):
        allowed = Subject.objects.create(name="ITP", slug="itp")
        Subject.objects.create(name="Arte", slug="arte")
        self.educator_user.subjects.set([allowed])
        now = timezone.now()
        question = {
            "question_type": QuestionType.SHORT_ANSWER,
            "prompt_content": "Pregunta",
            "max_points": Decimal("10.00"),
            "correct_answer_payload": {"text": "Respuesta"},
        }
        exam = create_exam(
            creator=self.educator_user,
            title="Examen ITP",
            subject="ITP",
            grade="4to Ano",
            section="A",
            start_window=now,
            end_window=now + timezone.timedelta(hours=1),
            duration_minutes=30,
            max_score=Decimal("10.00"),
            questions=[question],
        )
        self.assertEqual(exam.subject, "ITP")

        with self.assertRaises(InvalidExam):
            create_exam(
                creator=self.educator_user,
                title="Examen Arte",
                subject="Arte",
                grade="4to Ano",
                section="A",
                start_window=now,
                end_window=now + timezone.timedelta(hours=1),
                duration_minutes=30,
                max_score=Decimal("10.00"),
                questions=[question],
            )

        self.client.force_login(self.educator_user)
        response = self.client.post(
            reverse("assessments:exam_save_api"),
            data=json.dumps(
                {
                    "title": "Examen Arte API",
                    "subject": "Arte",
                    "grade": "4to Ano",
                    "section": "A",
                    "duration": 30,
                    "questions": [
                        dict(question, max_points="10.00")
                    ],
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_admin_cannot_access_live_monitor_api(self):
        now = timezone.now()
        exam = Exam.objects.create(
            creator=self.educator_user,
            title="Monitoreo",
            subject="ITP",
            grade="4to Ano",
            section="A",
            start_window=now,
            end_window=now + timezone.timedelta(hours=1),
            duration_minutes=30,
        )
        self.client.force_login(self.admin_user)
        response = self.client.get(
            reverse("assessments:exam_monitor_api", args=[exam.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_user_save_enforces_eight_char_password(self):
        self.client.force_login(self.admin_user)
        short_create = self.client.post(
            reverse("assessments:admin_user_save"),
            data=json.dumps(
                {
                    "name": "Docente Clave Corta",
                    "email": "corta@test.com",
                    "password": "short",
                    "role": "Docente",
                    "status": "Activo",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(short_create.status_code, 400)
        self.assertIn("8 caracteres", short_create.json().get("error", ""))
        self.assertFalse(User.objects.filter(email="corta@test.com").exists())

        valid_create = self.client.post(
            reverse("assessments:admin_user_save"),
            data=json.dumps(
                {
                    "name": "Docente Clave Valida",
                    "email": "valida@test.com",
                    "password": "claveSegura8",
                    "role": "Docente",
                    "status": "Activo",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(valid_create.status_code, 200)
        created_user = User.objects.get(email="valida@test.com")
        self.assertTrue(created_user.check_password("claveSegura8"))

        short_edit = self.client.post(
            reverse("assessments:admin_user_save"),
            data=json.dumps(
                {
                    "user_id": created_user.pk,
                    "name": "Docente Clave Valida",
                    "email": "valida@test.com",
                    "password": "1234567",
                    "role": "Docente",
                    "status": "Activo",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(short_edit.status_code, 400)
        self.assertIn("8 caracteres", short_edit.json().get("error", ""))
        created_user.refresh_from_db()
        self.assertTrue(created_user.check_password("claveSegura8"))

        blank_pw_edit = self.client.post(
            reverse("assessments:admin_user_save"),
            data=json.dumps(
                {
                    "user_id": created_user.pk,
                    "name": "Docente Renombrado",
                    "email": "valida@test.com",
                    "password": "",
                    "role": "Docente",
                    "status": "Activo",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(blank_pw_edit.status_code, 200)
        created_user.refresh_from_db()
        self.assertEqual(created_user.first_name, "Docente")
        self.assertTrue(created_user.check_password("claveSegura8"))

    def test_admin_delete_actions_hide_from_views_without_hard_deleting_db_rows(self):
        subject = Subject.objects.create(
            name="Robótica", slug="robotica", level="Educación Secundaria"
        )
        now = timezone.now()
        Exam.objects.create(
            creator=self.educator_user,
            title="Examen Robótica",
            subject="Robótica",
            grade="4to Año",
            section="A",
            start_window=now,
            end_window=now + timezone.timedelta(hours=1),
            duration_minutes=30,
        )
        self.client.force_login(self.admin_user)

        del_user_resp = self.client.post(
            reverse("assessments:admin_user_delete", args=[self.educator_user.pk]),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(del_user_resp.status_code, 200)
        self.educator_user.refresh_from_db()
        self.assertTrue(self.educator_user.is_archived)
        self.assertFalse(self.educator_user.is_active)
        self.assertTrue(User.objects.filter(pk=self.educator_user.pk).exists())

        del_subj_resp = self.client.post(
            reverse("assessments:admin_subject_delete", args=[subject.pk]),
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(del_subj_resp.status_code, 200)
        subject.refresh_from_db()
        self.assertTrue(subject.is_archived)
        self.assertTrue(Subject.objects.filter(pk=subject.pk).exists())

        dash_resp = self.client.get(reverse("assessments:supervision"))
        self.assertEqual(dash_resp.status_code, 200)
        portal_data = dash_resp.context["admin_portal_data"]
        visible_emails = [u["email"] for u in portal_data["users"]]
        visible_subjects = [s["name"] for s in portal_data["subjects"]]
        self.assertNotIn(self.educator_user.email, visible_emails)
        self.assertNotIn("Robótica", visible_subjects)

        del_stu_resp = self.client.post(
            reverse("assessments:student_delete", args=[self.student.pk])
        )
        self.assertEqual(del_stu_resp.status_code, 302)
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_archived)
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())

        roster_resp = self.client.get(
            reverse("assessments:roster"),
            {"grade": self.student.grade, "section": self.student.section},
        )
        self.assertEqual(roster_resp.status_code, 200)
        self.assertNotContains(roster_resp, self.student.full_name)
        self.assertContains(roster_resp, 'id="portal-nav-back"')
        self.assertContains(roster_resp, 'id="portal-nav-forward"')
        self.assertNotContains(roster_resp, "Volver al panel")

    def test_unified_admin_and_educator_rosters_have_36_per_section_and_quotes(self):
        call_command("seed_section_students", verbosity=0)
        self.assertEqual(
            Student.objects.filter(is_archived=False).count(),
            45 * 36,
        )
        for grade in ("Maternal", "Preescolar", "1er Grado", "6to Grado", "3er Año", "4to Año", "5to Año"):
            for sec in ("A", "B", "C"):
                self.assertEqual(
                    Student.objects.filter(grade=grade, section=sec, is_archived=False).count(),
                    36,
                    f"{grade} {sec} should have 36 students",
                )
        self.assertTrue(Student.objects.filter(id_number="30184232", first_name="Frank", grade="5to Año", section="A").exists())
        self.assertTrue(Student.objects.filter(first_name="Tyron", last_name="Rojas", grade="5to Año", section="A").exists())
        self.assertTrue(Student.objects.filter(id_number="28456901", first_name="Valeria", grade="4to Año", section="A").exists())
        self.assertTrue(Student.objects.filter(id_number="30771665", first_name="Lucía", grade="Preescolar", section="A").exists())

        self.client.force_login(self.admin_user)
        admin_resp = self.client.get(reverse("assessments:supervision"))
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, 'id="admin-greeting-text"')
        self.assertContains(admin_resp, "Hola, buenos días")
        self.assertContains(
            admin_resp,
            "No el mucho saber harta y satisface al ánima, mas el sentir y gustar de las cosas internamente.",
        )
        self.assertContains(admin_resp, "Ad Majorem Dei Gloriam")
        self.assertContains(admin_resp, "«Dios está en los detalles»")
        students_api_resp = self.client.get(reverse("assessments:admin_students_list"))
        self.assertEqual(students_api_resp.status_code, 200)
        portal_students = students_api_resp.json()["students"]
        self.assertEqual(len(portal_students), 45 * 36)

        self.client.force_login(self.educator_user)
        edu_resp = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(edu_resp.status_code, 200)
        self.assertContains(edu_resp, "«Dios está en los detalles»")
        self.assertNotContains(
            edu_resp,
            "No el mucho saber harta y satisface al ánima",
        )

        now = timezone.now()
        exam = Exam.objects.create(
            creator=self.educator_user,
            title="Examen Detalles",
            subject="Programación",
            grade="5to Año",
            section="A",
            start_window=now - timezone.timedelta(minutes=10),
            end_window=now + timezone.timedelta(hours=1),
            duration_minutes=30,
            state=ExamState.DEPLOYED,
            deployed_at=now,
        )
        Question.objects.create(
            exam=exam,
            question_type=QuestionType.SHORT_ANSWER,
            prompt_content="¿Qué destaca en cada obra?",
            max_points=Decimal("10.00"),
            order_index=1,
        )
        entry_resp = self.client_class().get(
            reverse("assessments:student_entry", args=[exam.link_token])
        )
        self.assertEqual(entry_resp.status_code, 200)
        self.assertContains(entry_resp, "«Dios está en los detalles»")

    def test_educator_nav_scoping_calendar_past_gray_modal_scroll_and_summary_stability(self):
        now = timezone.now()
        for idx in range(38):
            Exam.objects.create(
                creator=self.educator_user,
                title=f"Evaluación Masiva {idx + 1:02d}",
                subject="Programación",
                grade="5to Año",
                section="A",
                start_window=now + timezone.timedelta(minutes=30),
                end_window=now + timezone.timedelta(hours=2),
                duration_minutes=45,
                state=ExamState.DEPLOYED,
                deployed_at=now,
            )

        login_resp = self.client_class().get(reverse("assessments:login"))
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, "portalNavHistory:educator")
        self.assertContains(login_resp, "portalNavHistory:admin")

        self.client.force_login(self.educator_user)
        edu_resp = self.client.get(reverse("assessments:educator_dashboard"))
        self.assertEqual(edu_resp.status_code, 200)
        self.assertEqual(edu_resp["Cache-Control"], "max-age=0, no-cache, no-store, must-revalidate, private")
        self.assertContains(edu_resp, 'data-nav-role="educator"')
        self.assertContains(edu_resp, "cal-modal-scroll")
        self.assertContains(edu_resp, "summary-filter-scroll")
        self.assertContains(edu_resp, 'id="view-home" class="view-section active w-full min-w-0 box-border')
        self.assertContains(edu_resp, "height: 7.75rem;")
        self.assertNotContains(edu_resp, ">Vista general</p>")
        if now.day > 1:
            self.assertContains(edu_resp, "calendar-day-past text-neutral-400")

        forbidden_resp = self.client.get(reverse("assessments:supervision"))
        self.assertEqual(forbidden_resp.status_code, 403)
        self.assertContains(forbidden_resp, "Volver al Portal Docente", status_code=403)

        roster_login_redirect = self.client.get(reverse("assessments:roster"))
        self.assertEqual(roster_login_redirect.status_code, 200)
        self.assertContains(roster_login_redirect, 'data-nav-role="educator"')

        self.client.force_login(self.admin_user)
        sup_resp = self.client.get(reverse("assessments:supervision"))
        self.assertEqual(sup_resp.status_code, 200)
        self.assertContains(sup_resp, 'data-nav-role="admin"')
        self.assertContains(sup_resp, "portalNavHistory:admin")

    def test_login_self_heals_missing_is_archived_column_and_handles_db_errors_gracefully(self):
        from unittest.mock import patch
        from django.db import DatabaseError as DjangoDatabaseError, connection
        from assessments.schema_guard import ensure_runtime_schema, reset_schema_guard_cache
        from config.settings import database_from_url

        pooler_cfg = database_from_url(
            "postgresql://postgres.projref:secret@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
        )["default"]
        self.assertEqual(pooler_cfg["OPTIONS"].get("sslmode"), "require")
        self.assertIsNone(pooler_cfg["OPTIONS"].get("prepare_threshold"))
        self.assertEqual(pooler_cfg["CONN_MAX_AGE"], 0)
        self.assertTrue(pooler_cfg["DISABLE_SERVER_SIDE_CURSORS"])

        # Simulate Vercel's pre-0012 database missing is_archived while user has an active session cookie
        self.client.force_login(self.admin_user)
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE "assessments_user" DROP COLUMN "is_archived"')
            cursor.execute('ALTER TABLE "assessments_student" DROP COLUMN "is_archived"')
            cursor.execute('ALTER TABLE "assessments_subject" DROP COLUMN "is_archived"')
        reset_schema_guard_cache()

        authed_login_get = self.client.get(reverse("assessments:login"))
        self.assertEqual(authed_login_get.status_code, 302)
        self.assertEqual(authed_login_get["Location"], reverse("assessments:supervision"))

        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE "assessments_user" DROP COLUMN "is_archived"')
        reset_schema_guard_cache()

        anon_client = self.client_class()
        post_resp = anon_client.post(
            reverse("assessments:login"),
            {
                "role": "admin",
                "username": self.admin_user.email,
                "password": "adminpassword123",
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertTrue(ensure_runtime_schema(force=True))

        # Simulate transient Supabase outage during session/user lookup on GET /login/ and POST /login/
        broken_client = self.client_class()
        broken_client.cookies["sessionid"] = "stale-broken-session-cookie"
        with patch(
            "assessments.views.ensure_runtime_schema", return_value=False
        ), patch(
            "django.contrib.sessions.backends.db.SessionStore.load",
            side_effect=DjangoDatabaseError("simulated pooler outage"),
        ):
            safe_get = broken_client.get(reverse("assessments:login"))
            self.assertEqual(safe_get.status_code, 200)
            self.assertContains(safe_get, "Bienvenido de nuevo")

        with patch(
            "assessments.schema_guard.ensure_runtime_schema", return_value=False
        ), patch(
            "assessments.views.ensure_runtime_schema", return_value=False
        ), patch(
            "django.contrib.auth.forms.authenticate",
            side_effect=DjangoDatabaseError("simulated auth query outage"),
        ):
            safe_post = self.client_class().post(
                reverse("assessments:login"),
                {
                    "role": "admin",
                    "username": self.admin_user.email,
                    "password": "AdminPassword123!",
                },
            )
            self.assertIn(safe_post.status_code, (200, 503))
            self.assertContains(
                safe_post,
                "El servicio de autenticación no está disponible temporalmente.",
                status_code=safe_post.status_code,
            )
