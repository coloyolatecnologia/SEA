import math
import re
import secrets
from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from assessments.domain.exam_window import is_exam_active
from assessments.domain.student_ids import format_id_number, normalize_id_number
from assessments.domain.subjects import (
    is_valid_subject_name,
    normalize_subject_text,
    subject_slug_base,
)


class UserRole(models.TextChoices):
    ADMIN = "admin", "Administrador"
    EDUCATOR = "educator", "Profesor"


class QuestionType(models.TextChoices):
    MULTIPLE_CHOICE = "multiple_choice", "Selección múltiple"
    TRUE_FALSE = "true_false", "Verdadero/Falso"
    SHORT_ANSWER = "short_answer", "Respuesta corta"
    ESSAY = "essay", "Ensayo"


class MediaType(models.TextChoices):
    IMAGE = "image", "Imagen"
    AUDIO = "audio", "Audio"
    VIDEO = "video", "Video / embed"
    DOCUMENT = "document", "Documento / enlace"
    DRIVE = "drive", "Google Drive"


class ExamState(models.TextChoices):
    DRAFT = "draft", "Borrador"
    DEPLOYED = "deployed", "Publicada"
    CLOSED = "closed", "Cerrada"


class ExamAuditAction(models.TextChoices):
    TRASHED = "trashed", "Movida a papelera"
    RESTORED = "restored", "Restaurada de papelera"
    TRASH_EXPIRED = "trash_expired", "Expirada en papelera (conservada para auditoría)"


TRASH_RETENTION_DAYS = 14
ALLOWED_EXAM_MAX_SCORES = (
    Decimal("5.00"),
    Decimal("10.00"),
    Decimal("15.00"),
    Decimal("20.00"),
)


def validate_exam_max_score_threshold(value):
    if value is None:
        raise ValidationError(
            "La nota máxima debe ser 5,00, 10,00, 15,00 o 20,00 puntos."
        )
    quantized = Decimal(str(value)).quantize(Decimal("0.01"))
    if quantized not in ALLOWED_EXAM_MAX_SCORES:
        raise ValidationError(
            "La nota máxima debe ser uno de los umbrales permitidos: 5,00, 10,00, 15,00 o 20,00 puntos."
        )


class SubmissionStatus(models.TextChoices):
    IN_PROGRESS = "in_progress", "En curso"
    SUBMITTED = "submitted", "Entregada"
    GRADED = "graded", "Calificada"


def generate_link_token():
    return secrets.token_urlsafe(32)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("The email address is required.")
        if extra_fields.get("role") not in UserRole.values:
            raise ValueError("A valid user role is required.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields["role"] = UserRole.ADMIN
        extra_fields["is_superuser"] = True
        extra_fields["is_active"] = True
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150, null=True, blank=True)
    role = models.CharField(max_length=16, choices=UserRole.choices)
    subjects = models.ManyToManyField(
        "Subject",
        blank=True,
        related_name="educators",
    )
    academic_groups = models.ManyToManyField(
        "AcademicGroup",
        blank=True,
        related_name="educators",
    )
    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name"]

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=UserRole.values),
                name="user_role_valid",
            ),
        ]

    @property
    def is_staff(self):
        return self.role == UserRole.ADMIN

    def get_full_name(self):
        return f"{self.first_name} {self.last_name or ''}".strip()

    def get_short_name(self):
        return self.first_name

    def __str__(self):
        return self.get_full_name() or self.email


MAX_STUDENTS_PER_SECTION = 36


class Student(models.Model):
    MAX_SECTION_SIZE = MAX_STUDENTS_PER_SECTION

    id_number = models.CharField(
        max_length=32,
        unique=True,
        null=True,
        blank=True,
        help_text="Cédula. Se guarda sin puntos ni guiones; se muestra con formato.",
    )
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    grade = models.CharField(max_length=20)
    section = models.CharField(max_length=20)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["last_name", "first_name"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(id_number=""),
                name="student_id_not_blank",
            ),
        ]

    def _validate_section_capacity(self):
        if self.is_archived:
            return
        grade = (self.grade or "").strip()
        section = (self.section or "").strip()
        if not grade or not section:
            return
        qs = Student.objects.filter(grade=grade, section=section, is_archived=False)
        if self.pk is not None:
            qs = qs.exclude(pk=self.pk)
        if qs.count() >= MAX_STUDENTS_PER_SECTION:
            raise ValidationError(
                f"La sección {grade} {section} ya alcanzó el máximo de {MAX_STUDENTS_PER_SECTION} estudiantes."
            )

    def clean(self):
        super().clean()
        self._validate_section_capacity()

    def save(self, *args, **kwargs):
        self.id_number = normalize_id_number(self.id_number)
        self._validate_section_capacity()
        super().save(*args, **kwargs)

    @property
    def id_number_display(self):
        return format_id_number(self.id_number)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def __str__(self):
        suffix = f" ({self.id_number_display})" if self.id_number else ""
        return f"{self.full_name}{suffix}"


class Subject(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    english_name = models.CharField(max_length=80, blank=True)
    level = models.CharField(max_length=40, blank=True)
    order_index = models.PositiveIntegerField(default=0)
    is_archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["order_index", "name"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(name=""),
                name="subject_name_not_blank",
            ),
            models.UniqueConstraint(
                Lower("name"),
                name="subject_name_ci_unique",
            ),
        ]

    def clean(self):
        self.name = normalize_subject_text(self.name)
        self.english_name = normalize_subject_text(self.english_name)
        self.level = normalize_subject_text(self.level)
        if not is_valid_subject_name(self.name):
            raise ValidationError(
                {"name": "El nombre de la materia debe contener letras o números válidos."}
            )
        duplicate = Subject.objects.filter(name__iexact=self.name)
        if self.pk:
            duplicate = duplicate.exclude(pk=self.pk)
        if duplicate.exists():
            raise ValidationError(
                {"name": f'Ya existe una materia con el nombre "{self.name}".'}
            )

    def save(self, *args, **kwargs):
        self.name = normalize_subject_text(self.name)
        self.english_name = normalize_subject_text(self.english_name)
        self.level = normalize_subject_text(self.level)
        if not self.slug and self.name:
            base = subject_slug_base(self.name)
            slug = base
            seq = 2
            qs = Subject.objects.exclude(pk=self.pk) if self.pk else Subject.objects.all()
            while qs.filter(slug=slug).exists():
                suffix = f"-{seq}"
                slug = base[: 80 - len(suffix)].rstrip("-") + suffix
                seq += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class AcademicGroup(models.Model):
    level = models.CharField(max_length=40)
    grade = models.CharField(max_length=40)
    section = models.CharField(max_length=20)
    subjects = models.CharField(max_length=500, blank=True)
    order_index = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order_index", "level", "grade", "section"]
        constraints = [
            models.UniqueConstraint(
                fields=["level", "grade", "section"],
                name="unique_academic_group",
            ),
        ]

    def __str__(self):
        return f"{self.level} / {self.grade} / Sección {self.section}"


class ExamQuerySet(models.QuerySet):
    def active(self):
        return self.filter(deleted_at__isnull=True)

    def in_trash(self, moment=None):
        now = moment or timezone.now()
        cutoff = now - timedelta(days=TRASH_RETENTION_DAYS)
        return self.filter(
            deleted_at__isnull=False,
            purged_at__isnull=True,
        ).filter(
            models.Q(trash_expires_at__gt=now)
            | models.Q(trash_expires_at__isnull=True, deleted_at__gt=cutoff)
        )

    def expired_trash(self, moment=None):
        now = moment or timezone.now()
        cutoff = now - timedelta(days=TRASH_RETENTION_DAYS)
        return self.filter(deleted_at__isnull=False).filter(
            models.Q(purged_at__isnull=False)
            | models.Q(trash_expires_at__lte=now)
            | models.Q(trash_expires_at__isnull=True, deleted_at__lte=cutoff)
        )


class Exam(models.Model):
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_exams",
    )
    title = models.CharField(max_length=200)
    subject = models.CharField(max_length=80, blank=True)
    grade = models.CharField(max_length=40, blank=True)
    section = models.CharField(max_length=20, blank=True)
    link_token = models.CharField(
        max_length=64,
        unique=True,
        default=generate_link_token,
        editable=False,
    )
    draft_token = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    start_window = models.DateTimeField()
    end_window = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField()
    max_score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("20.00"),
        validators=[validate_exam_max_score_threshold],
    )
    allow_late_submissions = models.BooleanField(
        default=False,
        help_text="Permite que un intento iniciado continúe después de la ventana configurada.",
    )
    is_manually_locked = models.BooleanField(default=False)
    state = models.CharField(
        max_length=16,
        choices=ExamState.choices,
        default=ExamState.DRAFT,
    )
    deployed_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deleted_exams",
    )
    trash_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    purged_at = models.DateTimeField(null=True, blank=True, db_index=True)
    restored_at = models.DateTimeField(null=True, blank=True)
    restored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="restored_exams",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ExamQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_window__gt=models.F("start_window")),
                name="exam_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(duration_minutes__gt=0),
                name="exam_duration_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(max_score__gt=0),
                name="exam_max_score_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(max_score__in=ALLOWED_EXAM_MAX_SCORES),
                name="exam_max_score_allowed_threshold",
            ),
            models.CheckConstraint(
                condition=models.Q(state__in=ExamState.values),
                name="exam_state_valid",
            ),
            models.UniqueConstraint(
                fields=["creator", "draft_token"],
                condition=~models.Q(draft_token=""),
                name="unique_creator_draft_token",
            ),
        ]

    def save(self, *args, **kwargs):
        creator_role = (
            User.objects.filter(pk=self.creator_id)
            .values_list("role", flat=True)
            .first()
        )
        if creator_role != UserRole.EDUCATOR:
            raise ValidationError("Las evaluaciones deben pertenecer a un docente.")
        super().save(*args, **kwargs)

    @property
    def share_url(self):
        return reverse("assessments:student_entry", args=[self.link_token])

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    @property
    def effective_trash_expires_at(self):
        if self.deleted_at is None:
            return None
        return self.trash_expires_at or (
            self.deleted_at + timedelta(days=TRASH_RETENTION_DAYS)
        )

    @property
    def is_in_trash(self):
        if self.deleted_at is None or self.purged_at is not None:
            return False
        expires_at = self.effective_trash_expires_at
        return bool(expires_at and expires_at > timezone.now())

    @property
    def is_trash_expired(self):
        return self.deleted_at is not None and not self.is_in_trash

    @property
    def trash_days_remaining(self):
        if not self.is_in_trash:
            return 0
        remaining_seconds = (
            self.effective_trash_expires_at - timezone.now()
        ).total_seconds()
        if remaining_seconds <= 0:
            return 0
        return max(1, math.ceil(remaining_seconds / 86400))

    @property
    def is_expired(self):
        return bool(self.end_window and timezone.now() >= self.end_window)

    @property
    def is_time_expired(self):
        now = timezone.now()
        if self.end_window and now >= self.end_window:
            return True
        if self.state == ExamState.DEPLOYED and self.deployed_at is not None:
            clock_start = self.deployed_at
            if self.start_window is not None and self.start_window > self.deployed_at:
                clock_start = self.start_window
            if now >= clock_start + timedelta(minutes=self.duration_minutes):
                return True
        return False

    @property
    def can_launch_test_mode(self):
        return (
            self.deleted_at is None
            and self.state != ExamState.DRAFT
            and (self.state == ExamState.CLOSED or self.is_time_expired)
        )

    @property
    def can_unlock(self):
        return (
            self.deleted_at is None
            and self.is_manually_locked
            and self.state != ExamState.CLOSED
            and not self.is_expired
        )

    @property
    def can_close(self):
        return (
            self.deleted_at is None
            and self.state == ExamState.DEPLOYED
            and not self.is_manually_locked
            and not self.is_time_expired
            and self.is_active
        )

    @property
    def is_active(self):
        if self.deleted_at is not None:
            return False
        return self.state == ExamState.DEPLOYED and is_exam_active(
            start_window=self.start_window,
            end_window=self.end_window,
            is_manually_locked=self.is_manually_locked,
            moment=timezone.now(),
        )

    def __str__(self):
        return self.title


class ExamAuditLog(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=32, choices=ExamAuditAction.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="exam_audit_logs",
    )
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(action__in=ExamAuditAction.values),
                name="exam_audit_action_valid",
            ),
        ]

    def __str__(self):
        return f"Exam {self.exam_id} · {self.action} @ {self.occurred_at:%Y-%m-%d %H:%M}"


class ExamList(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="roster_entries",
    )
    cedula = models.ForeignKey(
        Student,
        to_field="id_number",
        db_column="cedula",
        on_delete=models.PROTECT,
        related_name="exam_entries",
    )
    is_used = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["exam", "cedula"],
                name="unique_exam_cedula",
            ),
        ]

    def __str__(self):
        return f"{self.exam_id}:{self.cedula_id}"


class ExamSection(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="sections",
    )
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    order_index = models.PositiveIntegerField()

    class Meta:
        ordering = ["order_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["exam", "order_index"],
                name="unique_exam_section_order",
            ),
        ]

    def __str__(self):
        return f"{self.exam_id} / {self.title}"


class Question(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="questions",
    )
    section = models.ForeignKey(
        ExamSection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="questions",
    )
    question_type = models.CharField(max_length=32, choices=QuestionType.choices)
    prompt_content = models.TextField()
    max_points = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    correct_answer_payload = models.JSONField(default=dict, blank=True)
    order_index = models.PositiveIntegerField()

    class Meta:
        ordering = ["order_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["exam", "order_index"],
                name="unique_exam_question_order",
            ),
            models.CheckConstraint(
                condition=models.Q(max_points__gt=0),
                name="question_max_points_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(question_type__in=QuestionType.values),
                name="question_type_valid",
            ),
        ]

    def __str__(self):
        return f"{self.exam_id} #{self.order_index}"


class ExamMedia(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="media",
    )
    section = models.ForeignKey(
        ExamSection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="media",
    )
    media_type = models.CharField(max_length=16, choices=MediaType.choices)
    title = models.CharField(max_length=200, blank=True)
    url = models.URLField(max_length=1000, blank=True)
    file = models.FileField(upload_to="exam-media/%Y/%m/", blank=True)
    order_index = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order_index", "pk"]

    def __str__(self):
        return self.title or self.get_media_type_display()

    @staticmethod
    def _extract_youtube_id(url):
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path_parts = [p for p in (parsed.path or "").split("/") if p]
        if host in {"youtu.be", "www.youtu.be"} and path_parts:
            return path_parts[0]
        if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
            if parsed.path == "/watch":
                vid = parse_qs(parsed.query).get("v", [""])[0]
                if vid:
                    return vid
            if len(path_parts) >= 2 and path_parts[0] in {"embed", "shorts", "live", "v"}:
                return path_parts[1]
        return ""

    @staticmethod
    def _extract_vimeo_id(url):
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in {"vimeo.com", "www.vimeo.com", "player.vimeo.com"}:
            match = re.search(r"/(?:video/)?(\d+)", parsed.path or "")
            if match:
                return match.group(1)
        return ""

    @staticmethod
    def _extract_google_drive_id(url):
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host not in {"drive.google.com", "docs.google.com"}:
            return ""
        match = re.search(r"/file/d/([A-Za-z0-9_-]+)", parsed.path or "")
        if match:
            return match.group(1)
        qs = parse_qs(parsed.query)
        file_id = (qs.get("id") or [""])[0].strip()
        if file_id:
            return file_id
        return ""

    @property
    def source(self):
        media_prefix = "/" + str(getattr(settings, "MEDIA_URL", "/media/")).strip("/") + "/"
        if self.file:
            raw_name = str(self.file.name or "").strip().replace("\\", "/").lstrip("/")
            if not raw_name:
                return ""
            try:
                url = str(self.file.url or "").strip()
            except Exception:
                url = ""
            if url:
                if url.startswith(("http://", "https://", "/")):
                    return url
                return "/" + url.lstrip("/")
            return f"{media_prefix}{raw_name}"
        raw_url = (self.url or "").strip()
        if not raw_url:
            return ""
        if raw_url.startswith(("http://", "https://", "/")):
            return raw_url
        cleaned = raw_url.replace("\\", "/").lstrip("/")
        if cleaned.startswith("media/"):
            return "/" + cleaned
        if cleaned.startswith("exam-media/"):
            return f"{media_prefix}{cleaned}"
        return raw_url

    @property
    def is_local_file(self):
        src = self.source
        media_prefix = "/" + str(getattr(settings, "MEDIA_URL", "/media/")).strip("/") + "/"
        return bool(self.file) or src.startswith(media_prefix)

    @property
    def open_url(self):
        return self.source

    @property
    def fallback_image_url(self):
        if self.media_type != MediaType.IMAGE:
            return ""
        drive_id = self._extract_google_drive_id(self.source)
        if drive_id:
            return f"https://lh3.googleusercontent.com/d/{drive_id}"
        return ""

    def embed_url(self):
        source = self.source
        if not source:
            return ""
        if self.media_type == MediaType.IMAGE:
            drive_id = self._extract_google_drive_id(source)
            if drive_id:
                return f"https://drive.google.com/thumbnail?id={drive_id}&sz=w1600"
            return source
        if self.media_type == MediaType.VIDEO:
            yt_id = self._extract_youtube_id(source)
            if yt_id:
                return f"https://www.youtube.com/embed/{yt_id}"
            vimeo_id = self._extract_vimeo_id(source)
            if vimeo_id:
                return f"https://player.vimeo.com/video/{vimeo_id}"
            drive_id = self._extract_google_drive_id(source)
            if drive_id:
                return f"https://drive.google.com/file/d/{drive_id}/preview"
            return source
        if self.media_type in (MediaType.DRIVE, MediaType.AUDIO):
            drive_id = self._extract_google_drive_id(source)
            if drive_id:
                return f"https://drive.google.com/file/d/{drive_id}/preview"
            return source
        return source

    @property
    def file_extension(self):
        url = self.source
        if not url:
            return ""
        parsed = urlparse(url)
        raw_path = (parsed.path or url).strip().lower()
        dot_idx = raw_path.rfind(".")
        if dot_idx < 0:
            return ""
        return raw_path[dot_idx:]

    @property
    def is_pdf(self):
        return self.file_extension == ".pdf"

    @property
    def render_mode(self):
        url = self.embed_url()
        if not url:
            return "none"
        ext = self.file_extension
        if ext in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".jfif"}:
            return "image"
        if ext == ".pdf":
            return "iframe"
        if self.media_type == MediaType.IMAGE:
            return "image"
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        is_embed_host = (
            host.endswith("youtube.com")
            or host.endswith("youtube-nocookie.com")
            or host == "player.vimeo.com"
            or (host in {"drive.google.com", "docs.google.com"} and "/preview" in (parsed.path or ""))
        )
        if self.media_type == MediaType.VIDEO or ext in {".mp4", ".webm", ".mov"}:
            return "iframe" if is_embed_host else "video"
        if self.media_type == MediaType.AUDIO or ext in {".mp3", ".wav", ".ogg", ".m4a", ".aac"}:
            return "iframe" if is_embed_host else "audio"
        if self.media_type == MediaType.DRIVE:
            return "iframe" if is_embed_host else "link"
        return "link"


class SubmissionQuerySet(models.QuerySet):
    def real(self):
        return self.filter(is_test=False)

    def test_runs(self):
        return self.filter(is_test=True)


class Submission(models.Model):
    exam = models.ForeignKey(
        Exam,
        on_delete=models.CASCADE,
        related_name="submissions",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="submissions",
    )
    is_test = models.BooleanField(default=False, db_index=True)
    tested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="test_submissions",
    )
    status = models.CharField(
        max_length=16,
        choices=SubmissionStatus.choices,
        default=SubmissionStatus.IN_PROGRESS,
    )
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    is_late = models.BooleanField(default=False)
    last_activity_at = models.DateTimeField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    final_score = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    raw_earned_points = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    raw_max_points = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    target_max_score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.10"))],
    )
    graded_at = models.DateTimeField(null=True, blank=True)
    graded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="graded_submissions",
    )

    objects = SubmissionQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=SubmissionStatus.values),
                name="submission_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(final_score__isnull=True) | models.Q(final_score__gte=0),
                name="submission_score_non_negative",
            ),
            models.CheckConstraint(
                condition=~models.Q(status=SubmissionStatus.IN_PROGRESS) | ~models.Q(is_late=True),
                name="submission_late_requires_closed",
            ),
            models.CheckConstraint(
                condition=models.Q(is_test=True) | models.Q(student__isnull=False),
                name="submission_student_required_unless_test",
            ),
            models.UniqueConstraint(
                fields=["exam", "student"],
                condition=models.Q(is_test=False, student__isnull=False),
                name="unique_exam_student_submission",
            ),
        ]

    @property
    def participant_name(self):
        if self.is_test:
            if self.tested_by_id and self.tested_by:
                full_name = (self.tested_by.get_full_name() or "").strip()
                if full_name:
                    return f"{full_name} (Prueba)"
                return f"{self.tested_by.email} (Prueba)"
            return "Prueba docente"
        if self.student_id and self.student:
            return self.student.full_name
        return "Estudiante"

    @property
    def participant_meta(self):
        if self.is_test:
            return "Modo prueba docente · Aislado de estadísticas"
        if self.student_id and self.student:
            return f"{self.student.id_number_display} · {self.student.grade}-{self.student.section}"
        return ""

    def __str__(self):
        prefix = "Test Submission" if self.is_test else "Submission"
        return f"{prefix} {self.pk} ({self.status})"


class StudentAnswer(models.Model):
    submission = models.ForeignKey(
        Submission,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    student_response_payload = models.JSONField(default=dict, blank=True)
    last_saved_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["submission", "question"],
                name="unique_submission_question",
            ),
        ]

    def __str__(self):
        return f"Submission {self.submission_id} / Question {self.question_id}"
