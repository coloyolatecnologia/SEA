import json
import shutil
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify

from assessments.models import (
    AcademicGroup,
    Exam,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    Question,
    Student,
    StudentAnswer,
    Subject,
    Submission,
    User,
    UserRole,
)
from assessments.use_cases.authoring import sync_exam_roster

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "fixtures" / "working_test_exams.json"
)
BUNDLED_MEDIA_DIR = (
    Path(__file__).resolve().parents[2] / "fixtures" / "sample_assets"
)


def _parse_decimal(raw):
    if raw is None or raw == "":
        return None
    return Decimal(str(raw))


def _parse_dt(raw):
    if not raw:
        return None
    parsed = parse_datetime(str(raw))
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _ensure_local_media_file(rel_path):
    cleaned = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
    if not cleaned:
        return ""
    dest = Path(settings.MEDIA_ROOT) / cleaned
    if dest.is_file():
        return cleaned
    bundled = BUNDLED_MEDIA_DIR / Path(cleaned).name
    if bundled.is_file():
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled, dest)
        except OSError:
            # Read-only serverless filesystems (e.g. Vercel /var/task) cannot write MEDIA_ROOT.
            pass
    return cleaned


class Command(BaseCommand):
    help = (
        "Restaura de forma idempotente los exámenes de prueba de trabajo "
        "(secciones, preguntas, multimedia, nómina y entregas de ejemplo) "
        "desde assessments/fixtures/working_test_exams.json."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--fixture",
            default=str(FIXTURE_PATH),
            help="Ruta al archivo JSON de exámenes de prueba.",
        )
        parser.add_argument(
            "--default-password",
            default="Loyola2026!",
            help="Contraseña inicial si un docente aún no existe en la base de datos.",
        )
        parser.add_argument(
            "--refresh-windows",
            action="store_true",
            help="Ajusta las ventanas de los exámenes publicados activos al momento actual para pruebas en vivo.",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Reemplaza los exámenes existentes que coincidan por docente y título.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        fixture_file = Path(options["fixture"])
        if not fixture_file.is_file():
            raise CommandError(f"No se encontró el archivo de respaldo: {fixture_file}")

        payload = json.loads(fixture_file.read_text(encoding="utf-8"))
        default_password = options["default_password"]
        refresh_windows = bool(options["refresh_windows"])
        replace = bool(options["replace"])
        now = timezone.now()

        # 1) Ensure educators, subjects, and academic groups exist
        educators_by_email = {}
        for edu_spec in payload.get("educators", []):
            email = (edu_spec.get("email") or "").strip().lower()
            if not email:
                continue
            user = User.objects.filter(email__iexact=email).first()
            created = False
            if user is None:
                user = User.objects.create(
                    email=email,
                    first_name=edu_spec.get("first_name", ""),
                    last_name=edu_spec.get("last_name", ""),
                    role=edu_spec.get("role") or UserRole.EDUCATOR,
                    is_active=True,
                )
                created = True
            if created:
                user.set_password(default_password)
                user.save(update_fields=["password"])
            for subj_name in edu_spec.get("subjects", []):
                clean_name = (subj_name or "").strip()
                if not clean_name:
                    continue
                subject = Subject.objects.filter(name__iexact=clean_name).first()
                if subject is None:
                    subject = Subject.objects.create(
                        name=clean_name,
                        slug=slugify(clean_name)[:80] or "materia",
                    )
                user.subjects.add(subject)
            for grp_spec in edu_spec.get("academic_groups", []):
                group, _ = AcademicGroup.objects.get_or_create(
                    grade=(grp_spec.get("grade") or "").strip(),
                    section=(grp_spec.get("section") or "").strip(),
                    defaults={"level": (grp_spec.get("level") or "").strip()},
                )
                user.academic_groups.add(group)
            educators_by_email[email] = user

        created_exams = 0
        existing_exams = 0
        restored_submissions = 0

        # 2) Restore each exam idempotently
        for exam_spec in payload.get("exams", []):
            creator_email = (exam_spec.get("creator_email") or "").strip().lower()
            creator = educators_by_email.get(creator_email) or User.objects.filter(
                email__iexact=creator_email
            ).first()
            if creator is None:
                continue

            title = (exam_spec.get("title") or "").strip()
            existing = Exam.objects.active().filter(creator=creator, title=title).first()
            if existing is not None:
                if replace:
                    existing.delete()
                else:
                    if (
                        refresh_windows
                        and existing.state == ExamState.DEPLOYED
                        and not existing.is_manually_locked
                    ):
                        existing.start_window = now - timedelta(minutes=5)
                        existing.end_window = now + timedelta(
                            minutes=max(existing.duration_minutes, 120)
                        )
                        existing.deployed_at = now - timedelta(minutes=5)
                        existing.save(
                            update_fields=["start_window", "end_window", "deployed_at"]
                        )
                    existing_exams += 1
                    continue

            state = exam_spec.get("state") or ExamState.DRAFT
            duration_minutes = int(exam_spec.get("duration_minutes") or 45)
            is_locked = bool(exam_spec.get("is_manually_locked"))
            start_window = _parse_dt(exam_spec.get("start_window")) or now
            end_window = _parse_dt(exam_spec.get("end_window")) or (
                start_window + timedelta(minutes=max(duration_minutes, 60))
            )
            deployed_at = _parse_dt(exam_spec.get("deployed_at"))

            if (
                (refresh_windows or exam_spec.get("live_on_seed"))
                and state == ExamState.DEPLOYED
                and not is_locked
            ):
                if exam_spec.get("live_on_seed") and not refresh_windows:
                    start_window = now
                    end_window = now + timedelta(minutes=duration_minutes)
                    deployed_at = now
                else:
                    start_window = now - timedelta(minutes=5)
                    end_window = now + timedelta(minutes=max(duration_minutes, 120))
                    deployed_at = now - timedelta(minutes=5)

            exam = Exam.objects.create(
                creator=creator,
                title=title,
                subject=exam_spec.get("subject") or "",
                grade=exam_spec.get("grade") or "",
                section=exam_spec.get("section") or "",
                state=state,
                is_manually_locked=is_locked,
                allow_late_submissions=bool(exam_spec.get("allow_late_submissions")),
                duration_minutes=duration_minutes,
                max_score=_parse_decimal(exam_spec.get("max_score")) or Decimal("20.00"),
                start_window=start_window,
                end_window=end_window,
                deployed_at=deployed_at,
            )

            section_by_order = {}
            for sec_spec in exam_spec.get("sections", []):
                sec = ExamSection.objects.create(
                    exam=exam,
                    title=sec_spec.get("title") or "General",
                    description=sec_spec.get("description") or "",
                    order_index=int(sec_spec.get("order_index") or 1),
                )
                section_by_order[sec.order_index] = sec

            question_by_order = {}
            for q_spec in exam_spec.get("questions", []):
                q = Question.objects.create(
                    exam=exam,
                    section=section_by_order.get(q_spec.get("section_order")),
                    question_type=q_spec.get("question_type"),
                    prompt_content=q_spec.get("prompt_content") or "",
                    max_points=_parse_decimal(q_spec.get("max_points")) or Decimal("1.00"),
                    order_index=int(q_spec.get("order_index") or 1),
                    correct_answer_payload=q_spec.get("correct_answer_payload") or {},
                )
                question_by_order[q.order_index] = q

            for m_spec in exam_spec.get("media", []):
                file_rel = _ensure_local_media_file(m_spec.get("file_name"))
                ExamMedia.objects.create(
                    exam=exam,
                    section=section_by_order.get(m_spec.get("section_order")),
                    question=question_by_order.get(m_spec.get("question_order")),
                    media_type=m_spec.get("media_type"),
                    title=m_spec.get("title") or "",
                    url=m_spec.get("url") or "",
                    file=file_rel,
                    order_index=int(m_spec.get("order_index") or 1),
                )

            sync_exam_roster(exam)

            for sub_spec in exam_spec.get("submissions", []):
                stu_spec = sub_spec.get("student") or {}
                id_num = (stu_spec.get("id_number") or "").strip()
                if not id_num:
                    continue
                student, _ = Student.objects.get_or_create(
                    id_number=id_num,
                    defaults={
                        "first_name": stu_spec.get("first_name") or "Estudiante",
                        "last_name": stu_spec.get("last_name") or "Demo",
                        "grade": stu_spec.get("grade") or exam.grade or "",
                        "section": stu_spec.get("section") or "A",
                    },
                )
                ExamList.objects.update_or_create(
                    exam=exam,
                    cedula=student,
                    defaults={"is_used": True},
                )
                sub = Submission.objects.create(
                    exam=exam,
                    student=student,
                    status=sub_spec.get("status") or "submitted",
                    is_late=bool(sub_spec.get("is_late")),
                    started_at=_parse_dt(sub_spec.get("started_at")) or start_window,
                    submitted_at=_parse_dt(sub_spec.get("submitted_at")),
                    final_score=_parse_decimal(sub_spec.get("final_score")),
                    raw_earned_points=_parse_decimal(sub_spec.get("raw_earned_points")),
                    raw_max_points=_parse_decimal(sub_spec.get("raw_max_points")),
                    target_max_score=_parse_decimal(sub_spec.get("target_max_score")),
                    feedback=sub_spec.get("feedback") or "",
                )
                for ans_spec in sub_spec.get("answers", []):
                    q_obj = question_by_order.get(ans_spec.get("question_order"))
                    if q_obj is None:
                        continue
                    StudentAnswer.objects.create(
                        submission=sub,
                        question=q_obj,
                        student_response_payload=ans_spec.get("student_response_payload") or {},
                    )
                restored_submissions += 1

            created_exams += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Exámenes de prueba listos: {created_exams} creados, "
                f"{existing_exams} ya presentes, {restored_submissions} entregas restauradas."
            )
        )
