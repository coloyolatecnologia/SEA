import calendar
import csv
import json
import logging
import mimetypes
import re
import shutil
import uuid
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.views import LoginView
from django.contrib.sessions.backends.base import SessionBase
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation, ValidationError
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.signing import BadSignature, Signer
from django.db import DatabaseError, IntegrityError, close_old_connections, transaction
from django.db.models import Count, Max, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils._os import safe_join
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_POST

from assessments.domain.question_payloads import (
    build_choice_payload,
    choice_is_multi,
    choice_options,
    correct_choice_key,
    correct_choice_keys,
    correct_answer_display,
    evaluate_question_answer,
    is_manual_grading_question,
    option_letter,
    response_display,
    response_value,
)
from assessments.domain.student_ids import format_id_number, normalize_id_number
from assessments.domain.subjects import (
    is_valid_subject_name,
    normalize_subject_text,
    subject_slug_base,
)
from assessments.forms import (
    CedulaForm,
    academic_grade_choices,
    academic_sections_by_grade,
    choice_values,
    EmailAuthenticationForm,
    ExamMediaForm,
    ExamSectionForm,
    ExamForm,
    GradeSubmissionForm,
    MEDIA_ALLOWED_CONTENT_TYPES,
    MEDIA_ALLOWED_EXTENSIONS,
    MEDIA_DISALLOWED_CONTENT_TYPES,
    MEDIA_MAX_UPLOAD_BYTES,
    format_upload_size_limit,
    get_media_max_upload_bytes,
    QuestionForm,
    QuestionFormSet,
    StudentForm,
    subject_catalog_names,
)
from assessments.models import (
    TRASH_RETENTION_DAYS,
    AcademicGroup,
    Exam,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    MediaType,
    Question,
    QuestionType,
    Student,
    StudentAnswer,
    Subject,
    Submission,
    SubmissionStatus,
    User,
    UserRole,
)
from assessments.use_cases.content import (
    create_media,
    create_question,
    create_section,
    delete_media,
    delete_question,
    delete_section,
    reorder_questions,
    reorder_sections,
    update_media,
    update_question,
    update_section,
)
from assessments.use_cases.attempts import (
    attempt_session_key,
    close_attempt,
    close_expired_submissions,
    completed_attempt_session_key,
    effective_deadline,
    ensure_attempt_open_state,
    exam_global_deadline,
    get_session_submission,
    get_session_test_submission,
    save_answers,
    seconds_remaining,
    start_attempt,
    start_educator_test_attempt,
    submit_attempt,
    test_attempt_session_key,
)
from assessments.use_cases.authoring import (
    ALL_SECTIONS_SENTINEL,
    ALLOWED_EXAM_MAX_SCORES,
    DEFAULT_MAX_SCORE,
    EXAM_TITLE_INVALID_ERROR,
    HALF_STEP_POINTS_ERROR,
    MAX_EXAM_POINTS,
    MAX_QUESTION_WEIGHT,
    MIN_QUESTION_POINTS,
    RAW_DRAFT_PLACEHOLDER_TITLE,
    STANDARD_SECTIONS,
    TEMP_DRAFT_TITLE_PREFIX,
    UNNAMED_DRAFT_TITLE,
    _normalize_max_score,
    acquire_educator_exam_lock,
    close_exam,
    create_exam,
    delete_exam,
    deploy_exam,
    display_exam_sections,
    empty_exam_trash,
    expand_exam_sections,
    expire_stale_trashed_exams,
    format_exam_sections,
    generate_temporary_draft_title,
    get_exam_publish_blocker,
    is_temporary_draft_title,
    is_valid_exam_title,
    is_valid_half_point,
    normalize_draft_token,
    normalize_section_merge_key,
    purge_trashed_exam,
    rebalance_points_to_threshold,
    restore_all_exam_trash,
    restore_exam,
    sanitize_exam_title,
    snap_to_half_point,
    sync_exam_roster,
    update_exam,
)
from assessments.use_cases.students import (
    assign_roster,
    delete_student,
    remove_roster,
    save_student,
)
from assessments.use_cases.exceptions import (
    AttemptClosed,
    AttemptNotFound,
    ExamUnavailable,
    InvalidAnswer,
    InvalidExam,
    InvalidGrade,
    OperationNotAllowed,
    RosterAccessDenied,
)
from assessments.use_cases.grading import (
    _parse_strict_score_input,
    calculate_proportional_grade,
    calculate_submission_grade,
    compute_submission_breakdown,
    format_spanish_score,
    grade_submission,
)
from assessments.schema_guard import ensure_runtime_schema

logger = logging.getLogger(__name__)


def role_required(*roles):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if request.user.role not in roles:
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def _educator_assigned_subject_names(user):
    return list(
        user.subjects.order_by("order_index", "name").values_list(
            "name", flat=True
        )
    )


def _educator_subject_names(user):
    return _educator_assigned_subject_names(user) or subject_catalog_names()


def _educator_assigned_groups(user):
    return list(
        user.academic_groups.order_by(
            "order_index", "level", "grade", "section"
        )
    )


def _format_groups_summary(groups):
    by_grade = {}
    for group in groups:
        entries = by_grade.setdefault(group.grade, [])
        if group.section and group.section not in entries:
            entries.append(group.section)
    parts = []
    for grade, sections in by_grade.items():
        if sections:
            parts.append(f"{grade} ({', '.join(sections)})")
        else:
            parts.append(grade)
    return " · ".join(parts)


def _request_payload(request):
    content_type = (request.content_type or "").split(";")[0].strip().lower()
    if content_type == "application/json":
        try:
            data = json.loads(request.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None
    return request.POST.dict()


def _payload_subjects(data):
    raw = data.get("subjects")
    if raw is None:
        raw = data.get("subjects[]")
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list):
        return []
    seen = set()
    names = []
    for value in raw:
        normalized = normalize_subject_text(value)
        if not normalized:
            continue
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            names.append(normalized)
    return names


def _payload_subject_ids(data):
    raw = data.get("subject_ids")
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, list):
        raise ValidationError("Formato de materias inválido.")
    ids = []
    seen = set()
    for value in raw:
        try:
            pk = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Identificador de materia inválido.") from exc
        if pk <= 0:
            raise ValidationError("Identificador de materia inválido.")
        if pk not in seen:
            seen.add(pk)
            ids.append(pk)
    return ids


def _payload_role(value, current=None):
    normalized = (value or "").strip().lower()
    if normalized in UserRole.values:
        return normalized
    if "admin" in normalized or "administrador" in normalized:
        return UserRole.ADMIN
    if "docente" in normalized or "profesor" in normalized:
        return UserRole.EDUCATOR
    return current or UserRole.EDUCATOR


def _payload_active(value, current=True):
    if value is None:
        return current
    normalized = str(value).strip().lower()
    if normalized in {"activo", "active", "true", "1", "yes", "si", "sí"}:
        return True
    if normalized in {"inactivo", "inactive", "false", "0", "no"}:
        return False
    return current


def _next_subject_slug(name, exclude_pk=None):
    base = subject_slug_base(name)
    queryset = Subject.objects.all()
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    slug = base
    sequence = 2
    while queryset.filter(slug=slug).exists():
        suffix = "-{0}".format(sequence)
        slug = base[: 80 - len(suffix)].rstrip("-") + suffix
        sequence += 1
    return slug


def _fallback_educator_name():
    educator = (
        User.objects.filter(role=UserRole.EDUCATOR, is_archived=False)
        .order_by("first_name", "last_name")
        .values("first_name", "last_name", "email")
        .first()
    )
    if not educator:
        return "Equipo docente"
    full_name = " ".join(
        part for part in (educator["first_name"], educator["last_name"]) if part
    ).strip()
    return full_name or educator["email"] or "Equipo docente"


def _serialize_subject(subject, teacher_by_subject=None, fallback_teacher=None):
    educators = [
        educator
        for educator in subject.educators.order_by("first_name", "last_name", "email")
        if not educator.is_archived
    ]
    assigned_teacher = educators[0] if educators else None
    fallback = fallback_teacher or "Equipo docente"
    teacher_name = (
        assigned_teacher.get_full_name() or assigned_teacher.email
        if assigned_teacher
        else (teacher_by_subject or {}).get(subject.name, fallback)
    )
    return {
        "id": f"s{subject.pk}",
        "db_id": subject.pk,
        "name": subject.name,
        "english_name": subject.english_name,
        "level": subject.level or "Educación Secundaria",
        "slug": subject.slug,
        "order_index": subject.order_index,
        "teacher": teacher_name,
        "educator_count": len(educators),
    }


def _admin_subjects_payload(exams=None):
    fallback_teacher = _fallback_educator_name()
    if exams is None:
        teacher_by_subject = {
            exam.subject: exam.creator.get_full_name() or exam.creator.email
            for exam in Exam.objects.active().select_related("creator").exclude(subject="").order_by("-created_at")
        }
    else:
        teacher_by_subject = {
            exam.subject: exam.creator.get_full_name() or exam.creator.email
            for exam in exams
            if exam.subject
        }
    return [
        _serialize_subject(
            subject,
            teacher_by_subject=teacher_by_subject,
            fallback_teacher=fallback_teacher,
        )
        for subject in Subject.objects.filter(is_archived=False).prefetch_related("educators").order_by(
            "order_index", "name"
        )
    ]


def _serialize_admin_user(staff_user):
    assigned = list(
        staff_user.subjects.filter(is_archived=False).order_by("order_index", "name").values_list(
            "pk", "name"
        )
    )
    assigned_groups = _educator_assigned_groups(staff_user)
    grades = list(dict.fromkeys(group.grade for group in assigned_groups if group.grade))
    return {
        "id": f"u{staff_user.pk}",
        "db_id": staff_user.pk,
        "name": staff_user.get_full_name() or staff_user.email,
        "email": staff_user.email,
        "role": (
            "Administrador"
            if staff_user.role == UserRole.ADMIN
            else "Docente"
        ),
        "status": "Activo" if staff_user.is_active else "Inactivo",
        "subjects": ", ".join(name for _pk, name in assigned),
        "subject_ids": [pk for pk, _name in assigned],
        "academic_group_ids": [group.pk for group in assigned_groups],
        "assigned_groups": [
            {
                "db_id": group.pk,
                "level": group.level,
                "grade": group.grade,
                "section": group.section,
            }
            for group in assigned_groups
        ],
        "grades": grades,
        "grades_sections_label": _format_groups_summary(assigned_groups),
    }


def _payload_academic_group_ids(data):
    raw = data.get("academic_group_ids")
    if raw is None:
        return None
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, list):
        raise ValidationError("Formato de años y secciones inválido.")
    ids = []
    seen = set()
    for value in raw:
        try:
            pk = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Identificador de año/sección inválido.") from exc
        if pk <= 0:
            raise ValidationError("Identificador de año/sección inválido.")
        if pk not in seen:
            seen.add(pk)
            ids.append(pk)
    return ids


def _payload_custom_groups(data):
    raw = data.get("custom_groups")
    if raw is None:
        raw = data.get("assigned_groups")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValidationError("Formato de años y secciones personalizados inválido.")
    specs = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValidationError("Cada año y sección debe incluir sus datos completos.")
        level = normalize_subject_text(item.get("level")) or "Educación Secundaria"
        grade = normalize_subject_text(item.get("grade"))
        raw_sections = item.get("sections") if item.get("sections") is not None else item.get("section")
        if isinstance(raw_sections, str):
            section_list = [normalize_subject_text(part) for part in raw_sections.split(",")]
        elif isinstance(raw_sections, list):
            section_list = [normalize_subject_text(part) for part in raw_sections]
        else:
            section_list = []
        section_list = [sec for sec in section_list if sec]
        if not grade or not section_list:
            raise ValidationError("Cada año asignado debe indicar su nombre y al menos una sección.")
        if len(level) > 40 or len(grade) > 40:
            raise ValidationError("El nivel o año supera la longitud máxima permitida.")
        for sec in section_list:
            if len(sec) > 20:
                raise ValidationError("La sección no puede superar 20 caracteres.")
            key = (level.lower(), grade.lower(), sec.lower())
            if key not in seen:
                seen.add(key)
                specs.append((level, grade, sec))
    return specs


MIN_ADMIN_PASSWORD_LENGTH = 8


@role_required(UserRole.ADMIN)
@require_POST
def admin_user_save(request):
    data = _request_payload(request)
    if data is None:
        return JsonResponse(
            {"ok": False, "error": "Solicitud JSON inválida."}, status=400
        )
    user_id = data.get("user_id") or data.get("db_id")
    user = None
    if user_id:
        try:
            user = User.objects.filter(pk=int(user_id)).first()
        except (TypeError, ValueError):
            return JsonResponse(
                {"ok": False, "error": "Identificador de usuario inválido."},
                status=400,
            )
        if user is None:
            return JsonResponse(
                {"ok": False, "error": "El usuario no existe."}, status=404
            )

    email = (data.get("email") or "").strip().lower() or (
        user.email if user else ""
    )
    name = (data.get("name") or "").strip()
    first_name = (data.get("first_name") or "").strip()
    last_name = (data.get("last_name") or "").strip()
    if name and not first_name:
        first_name, _, last_name = name.partition(" ")
    if not first_name and user:
        first_name = user.first_name
    if not last_name and user:
        last_name = user.last_name or ""
    role = _payload_role(
        data.get("role"), current=user.role if user else UserRole.EDUCATOR
    )
    password = data.get("password") or ""

    if not email:
        return JsonResponse(
            {"ok": False, "error": "El correo es obligatorio."}, status=400
        )
    if not first_name:
        return JsonResponse(
            {"ok": False, "error": "El nombre es obligatorio."}, status=400
        )

    duplicate = User.objects.filter(email__iexact=email)
    if user:
        duplicate = duplicate.exclude(pk=user.pk)
    if duplicate.filter(is_archived=False).exists():
        return JsonResponse(
            {"ok": False, "error": "Ese correo ya está registrado."}, status=400
        )

    is_new_entry = user is None
    if user is None:
        archived_match = duplicate.filter(is_archived=True).first()
        if archived_match is not None:
            user = archived_match

    if is_new_entry and (not password or not password.strip()):
        return JsonResponse(
            {
                "ok": False,
                "error": "La contraseña es obligatoria y debe tener al menos 8 caracteres.",
            },
            status=400,
        )
    if password and (len(password) < MIN_ADMIN_PASSWORD_LENGTH or not password.strip()):
        return JsonResponse(
            {
                "ok": False,
                "error": "La contraseña debe tener al menos 8 caracteres.",
            },
            status=400,
        )

    subjects_to_assign = None
    try:
        subject_ids = _payload_subject_ids(data)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": exc.messages[0]}, status=400)

    if subject_ids is not None:
        subjects_by_id = Subject.objects.filter(is_archived=False).in_bulk(subject_ids)
        if len(subjects_by_id) != len(subject_ids):
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Una o más materias seleccionadas no existen en la base de datos.",
                },
                status=400,
            )
        subjects_to_assign = [subjects_by_id[pk] for pk in subject_ids]
    elif "subjects" in data or "subjects[]" in data:
        subject_names = _payload_subjects(data)
        subjects_by_lower = {
            subject.name.lower(): subject
            for subject in Subject.objects.filter(is_archived=False)
        }
        missing = [
            subject_name
            for subject_name in subject_names
            if subject_name.lower() not in subjects_by_lower
        ]
        if missing:
            return JsonResponse(
                {
                    "ok": False,
                    "error": 'La materia "{0}" no está registrada en la base de datos.'.format(
                        missing[0]
                    ),
                },
                status=400,
            )
        subjects_to_assign = [
            subjects_by_lower[subject_name.lower()]
            for subject_name in subject_names
        ]

    groups_to_assign = None
    custom_group_specs = None
    try:
        academic_group_ids = _payload_academic_group_ids(data)
        custom_group_specs = _payload_custom_groups(data)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": exc.messages[0]}, status=400)

    if academic_group_ids is not None:
        groups_by_id = AcademicGroup.objects.in_bulk(academic_group_ids)
        if len(groups_by_id) != len(academic_group_ids):
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Uno o más años/secciones seleccionados no existen en la base de datos.",
                },
                status=400,
            )
        groups_to_assign = [groups_by_id[pk] for pk in academic_group_ids]
    elif "grades" in data and custom_group_specs is None:
        raw_grades = data.get("grades")
        if isinstance(raw_grades, str):
            grade_names = [normalize_subject_text(g) for g in raw_grades.split(",") if normalize_subject_text(g)]
        elif isinstance(raw_grades, list):
            grade_names = [normalize_subject_text(g) for g in raw_grades if normalize_subject_text(g)]
        else:
            grade_names = []
        if grade_names:
            matched = list(
                AcademicGroup.objects.filter(grade__in=grade_names).order_by(
                    "order_index", "level", "grade", "section"
                )
            )
            if not matched:
                return JsonResponse(
                    {
                        "ok": False,
                        "error": "Los años seleccionados no tienen secciones registradas.",
                    },
                    status=400,
                )
            groups_to_assign = matched
        else:
            groups_to_assign = []

    try:
        with transaction.atomic():
            if not user:
                user = User(email=email, role=role)
            user.email = email
            user.first_name = first_name
            user.last_name = last_name
            user.role = role
            user.is_archived = False
            user.is_active = _payload_active(data.get("status"), True if is_new_entry else user.is_active)
            if password:
                user.set_password(password)
            elif is_new_entry:
                user.set_unusable_password()
            user.save()

            if subjects_to_assign is not None:
                user.subjects.set(subjects_to_assign)
            if custom_group_specs is not None:
                resolved_groups = list(groups_to_assign or [])
                seen_group_pks = {group.pk for group in resolved_groups}
                next_order = (
                    AcademicGroup.objects.aggregate(Max("order_index")).get(
                        "order_index__max"
                    )
                    or 0
                )
                for level, grade, section in custom_group_specs:
                    existing_group = AcademicGroup.objects.filter(
                        grade__iexact=grade,
                        section__iexact=section,
                    ).first()
                    if existing_group is None:
                        next_order += 1
                        existing_group = AcademicGroup.objects.create(
                            level=level,
                            grade=grade,
                            section=section,
                            order_index=next_order,
                        )
                    if existing_group.pk not in seen_group_pks:
                        seen_group_pks.add(existing_group.pk)
                        resolved_groups.append(existing_group)
                groups_to_assign = resolved_groups
            if groups_to_assign is not None:
                user.academic_groups.set(groups_to_assign)
    except (IntegrityError, DatabaseError):
        return JsonResponse(
            {
                "ok": False,
                "error": "No se pudo guardar el usuario en la base de datos.",
            },
            status=500,
        )

    return JsonResponse(
        {
            "ok": True,
            "user": _serialize_admin_user(user),
            "academic_levels": _academic_directory_levels(),
        }
    )


@role_required(UserRole.ADMIN)
@require_POST
def admin_user_delete(request, pk):
    user = get_object_or_404(User, pk=pk)
    if user.pk == request.user.pk:
        return JsonResponse(
            {"ok": False, "error": "No puedes eliminar tu propio usuario."},
            status=400,
        )
    user.is_archived = True
    user.is_active = False
    user.save(update_fields=["is_archived", "is_active"])
    return JsonResponse({"ok": True, "archived": True})


@role_required(UserRole.ADMIN)
@require_GET
def admin_subjects_list(request):
    return JsonResponse({"ok": True, "subjects": _admin_subjects_payload()})


@role_required(UserRole.ADMIN)
@require_POST
def admin_subject_save(request):
    data = _request_payload(request)
    if data is None:
        return JsonResponse(
            {"ok": False, "error": "Solicitud JSON inválida."}, status=400
        )
    subject_id = data.get("subject_id") or data.get("db_id")
    if subject_id:
        try:
            subject_id = int(subject_id)
        except (TypeError, ValueError):
            return JsonResponse(
                {"ok": False, "error": "Identificador de materia inválido."},
                status=400,
            )

    name = normalize_subject_text(data.get("name"))
    english_name = normalize_subject_text(data.get("english_name"))
    level = normalize_subject_text(data.get("level")) or "Educación Secundaria"
    if not name or not is_valid_subject_name(name):
        return JsonResponse(
            {
                "ok": False,
                "error": "Ingresa un nombre o código de materia válido.",
            },
            status=400,
        )
    if len(name) > 80:
        return JsonResponse(
            {
                "ok": False,
                "error": "El nombre de la materia no puede superar 80 caracteres.",
            },
            status=400,
        )
    if len(english_name) > 80:
        return JsonResponse(
            {
                "ok": False,
                "error": "El nombre en inglés no puede superar 80 caracteres.",
            },
            status=400,
        )
    if len(level) > 40:
        return JsonResponse(
            {
                "ok": False,
                "error": "El nivel no puede superar 40 caracteres.",
            },
            status=400,
        )

    slug_base = subject_slug_base(name)
    duplicate = Subject.objects.filter(Q(name__iexact=name) | Q(slug=slug_base))
    if subject_id:
        duplicate = duplicate.exclude(pk=subject_id)
    existing_active = duplicate.filter(is_archived=False).first()
    if existing_active is not None:
        return JsonResponse(
            {
                "ok": False,
                "error": 'Ya existe una materia registrada como "{0}".'.format(
                    existing_active.name
                ),
            },
            status=400,
        )
    restored_from_archive = False
    if not subject_id:
        archived_subject = duplicate.filter(is_archived=True).first()
        if archived_subject is not None:
            subject_id = archived_subject.pk
            restored_from_archive = True

    try:
        with transaction.atomic():
            if subject_id:
                subject = Subject.objects.filter(pk=subject_id).first()
                if subject is None:
                    return JsonResponse(
                        {"ok": False, "error": "La materia no existe."},
                        status=404,
                    )
                previous_name = subject.name
                subject.name = name
                if "english_name" in data:
                    subject.english_name = english_name
                subject.level = level
                subject.slug = _next_subject_slug(name, subject.pk)
                subject.is_archived = False
                subject.full_clean()
                subject.save()
                if previous_name != name:
                    Exam.objects.filter(subject=previous_name).update(
                        subject=name
                    )
            else:
                next_order = (
                    Subject.objects.aggregate(Max("order_index")).get(
                        "order_index__max"
                    )
                    or 0
                ) + 1
                subject = Subject(
                    name=name,
                    english_name=english_name,
                    level=level,
                    slug=_next_subject_slug(name),
                    order_index=next_order,
                )
                subject.full_clean()
                subject.save()
    except ValidationError as exc:
        message = (
            exc.messages[0]
            if getattr(exc, "messages", None)
            else "Datos de materia inválidos."
        )
        return JsonResponse({"ok": False, "error": message}, status=400)
    except IntegrityError:
        return JsonResponse(
            {
                "ok": False,
                "error": 'Ya existe una materia registrada con el nombre "{0}".'.format(
                    name
                ),
            },
            status=400,
        )
    except DatabaseError:
        return JsonResponse(
            {
                "ok": False,
                "error": "No se pudo guardar la materia en la base de datos.",
            },
            status=500,
        )

    return JsonResponse(
        {
            "ok": True,
            "created": restored_from_archive or not bool(subject_id),
            "subject": _serialize_subject(
                subject, fallback_teacher=_fallback_educator_name()
            ),
        }
    )


@role_required(UserRole.ADMIN)
@require_POST
def admin_subject_delete(request, pk):
    subject = get_object_or_404(Subject, pk=pk)
    subject.is_archived = True
    subject.save(update_fields=["is_archived"])
    return JsonResponse({"ok": True, "archived": True})


def _serialize_admin_student(student):
    has_cedula = bool(student.id_number)
    return {
        "id": f"st{student.pk}",
        "db_id": student.pk,
        "name": student.full_name,
        "first_name": student.first_name,
        "last_name": student.last_name,
        "cedula": student.id_number_display if has_cedula else "Sin asignar",
        "grade": student.grade,
        "section": student.section,
        "status": "Activo",
        "access": "Autorizado" if has_cedula else "Pendiente",
    }


def _admin_students_payload():
    group_order = {
        (g.grade, g.section): g.order_index
        for g in AcademicGroup.objects.order_by("order_index", "pk")
    }
    students = list(
        Student.objects.filter(is_archived=False).order_by(
            "last_name", "first_name", "pk"
        )
    )
    students.sort(
        key=lambda st: (
            group_order.get((st.grade, st.section), 9999),
            st.grade or "",
            st.section or "",
            (st.last_name or "").lower(),
            (st.first_name or "").lower(),
        )
    )
    return [_serialize_admin_student(st) for st in students]


@role_required(UserRole.ADMIN)
@require_GET
def admin_students_list(request):
    return JsonResponse({"ok": True, "students": _admin_students_payload()})


@role_required(UserRole.ADMIN)
@require_POST
def admin_student_save(request):
    data = _request_payload(request)
    if data is None:
        return JsonResponse(
            {"ok": False, "error": "Solicitud JSON inválida."}, status=400
        )
    student_id = data.get("student_id") or data.get("db_id")
    student = None
    if student_id:
        try:
            student = Student.objects.filter(pk=int(student_id)).first()
        except (TypeError, ValueError):
            return JsonResponse(
                {"ok": False, "error": "Identificador de estudiante inválido."},
                status=400,
            )
        if student is None:
            return JsonResponse(
                {"ok": False, "error": "El estudiante no existe."}, status=404
            )

    full_name = normalize_subject_text(data.get("name"))
    first_name = normalize_subject_text(data.get("first_name"))
    last_name = normalize_subject_text(data.get("last_name"))
    if full_name and not first_name:
        first_name, _, last_name = full_name.partition(" ")
        if not last_name and student:
            last_name = student.last_name
    raw_cedula = normalize_subject_text(data.get("cedula") or data.get("id_number"))
    if raw_cedula.lower() in {"sin asignar", "—", "-"}:
        raw_cedula = ""
    grade = normalize_subject_text(data.get("grade")) or (student.grade if student else "")
    section = normalize_subject_text(data.get("section")) or (student.section if student else "A")

    try:
        saved = save_student(
            actor=request.user,
            student=student,
            id_number=raw_cedula,
            first_name=first_name,
            last_name=last_name,
            grade=grade,
            section=section,
        )
    except (InvalidExam, OperationNotAllowed, ValidationError) as exc:
        msg = exc.messages[0] if getattr(exc, "messages", None) else str(exc)
        return JsonResponse({"ok": False, "error": msg}, status=400)

    return JsonResponse(
        {
            "ok": True,
            "student": _serialize_admin_student(saved),
        }
    )


@role_required(UserRole.ADMIN)
@require_POST
def admin_student_delete(request, pk):
    student = get_object_or_404(Student, pk=pk)
    delete_student(actor=request.user, student=student)
    return JsonResponse({"ok": True, "archived": True})


SPANISH_MONTHS = [
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
]
SPANISH_WEEKDAYS = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"]


def _annotated_exams(queryset):
    return queryset.select_related("creator").annotate(
        question_count=Count("questions", distinct=True),
        roster_count=Count("roster_entries", distinct=True),
        submission_count=Count(
            "submissions",
            filter=Q(submissions__is_test=False),
            distinct=True,
        ),
        in_progress_count=Count(
            "submissions",
            filter=Q(
                submissions__is_test=False,
                submissions__status=SubmissionStatus.IN_PROGRESS,
            ),
            distinct=True,
        ),
        submitted_count=Count(
            "submissions",
            filter=Q(
                submissions__is_test=False,
                submissions__status=SubmissionStatus.SUBMITTED,
            ),
            distinct=True,
        ),
        graded_count=Count(
            "submissions",
            filter=Q(
                submissions__is_test=False,
                submissions__status=SubmissionStatus.GRADED,
            ),
            distinct=True,
        ),
        test_submission_count=Count(
            "submissions",
            filter=Q(submissions__is_test=True),
            distinct=True,
        ),
    )


def _student_directory():
    rows = (
        Student.objects.filter(is_archived=False)
        .values("grade", "section", "first_name", "last_name", "id_number")
        .order_by("grade", "section", "last_name", "first_name")
    )
    directory = []
    current_key = None
    current_entry = None
    for row in rows:
        key = (row["grade"], row["section"])
        if key != current_key:
            current_key = key
            current_entry = {
                "grade": row["grade"],
                "section": row["section"],
                "student_count": 0,
                "students": [],
            }
            directory.append(current_entry)
        current_entry["student_count"] += 1
        current_entry["students"].append(
            {
                "name": (
                    f"{row['first_name']} {row['last_name']}"
                ).strip(),
                "id_number": format_id_number(row["id_number"]) if row["id_number"] else "",
            }
        )
    return directory


def _group_directory(directory):
    groups = {}
    for entry in directory:
        groups.setdefault(entry["grade"], []).append(entry)
    return [
        {
            "grade": grade,
            "sections": sections,
            "student_count": sum(
                section["student_count"] for section in sections
            ),
        }
        for grade, sections in groups.items()
    ]


def _programming_by_grade(directory, sections_by_year, exams=None):
    entries = {
        (entry["grade"], entry["section"]): dict(entry) for entry in directory
    }
    exam_counts = {}
    active_counts = {}
    for exam in (exams or []):
        e_grade = (exam.grade or "").strip()
        e_sections = expand_exam_sections(exam.section)
        if not e_grade or not e_sections:
            continue
        for sec in e_sections:
            key = (e_grade, sec)
            exam_counts[key] = exam_counts.get(key, 0) + 1
            if exam.is_active:
                active_counts[key] = active_counts.get(key, 0) + 1

    result = []
    for grade, sections in sections_by_year.items():
        sec_rows = []
        for section in sections:
            base = dict(
                entries.get((grade, section))
                or {
                    "grade": grade,
                    "section": section,
                    "student_count": 0,
                    "students": [],
                }
            )
            base["exam_count"] = exam_counts.get((grade, section), 0)
            base["active_exam_count"] = active_counts.get((grade, section), 0)
            sec_rows.append(base)
        result.append(
            {
                "grade": grade,
                "element_id": GRADE_ELEMENT_IDS.get(grade, slugify(grade)),
                "section_labels": ", ".join(sections),
                "sections": sec_rows,
            }
        )
    return result


LEVEL_ELEMENT_IDS = {
    "Educación Inicial": "inicial",
    "Educación Primaria": "primaria",
    "Educación Secundaria": "secundaria",
}


GRADE_ELEMENT_IDS = {
    "Maternal": "maternal",
    "Kinder 1": "kinder-1",
    "Kinder 2": "kinder-2",
    "Preescolar": "preescolar",
    "1er Grado": "1g",
    "2do Grado": "2g",
    "3er Grado": "3g",
    "4to Grado": "4g",
    "5to Grado": "5g",
    "6to Grado": "6g",
    "1er Año": "1a",
    "2do Año": "2a",
    "3er Año": "3a",
    "4to Año": "4a",
    "5to Año": "5a",
}


def _academic_directory_levels(groups=None):
    levels = {}
    if groups is None:
        groups = AcademicGroup.objects.order_by(
            "order_index", "level", "grade", "section"
        )
    for group in groups:
        level = levels.setdefault(
            group.level,
            {
                "level": group.level,
                "element_id": LEVEL_ELEMENT_IDS.get(
                    group.level, slugify(group.level)
                ),
                "is_default_open": False,
                "grades": {},
            },
        )
        grade = level["grades"].setdefault(
            group.grade,
            {
                "grade": group.grade,
                "element_id": GRADE_ELEMENT_IDS.get(
                    group.grade, slugify(group.grade)
                ),
                "is_default_open": False,
                "sections": [],
            },
        )
        grade["sections"].append(
            {
                "db_id": group.pk,
                "section": group.section,
                "subjects": group.subjects,
                "student_count": Student.objects.filter(
                    grade=group.grade,
                    section=group.section,
                    is_archived=False,
                ).count(),
                "exam_count": Exam.objects.active().filter(
                    grade=group.grade,
                    section=group.section,
                ).count(),
            }
        )
    return [
        {
            **level,
            "grades": list(level["grades"].values()),
        }
        for level in levels.values()
    ]


def _section_filter_q(section_code):
    sec = (section_code or "").strip()
    return (
        Q(section=sec)
        | Q(section__startswith=f"{sec},")
        | Q(section__endswith=f",{sec}")
        | Q(section__contains=f",{sec},")
    )


def _creator_sections_by_year(academic_levels, sections_by_year):
    """Ensure every grade available in the exam creator exposes exactly A, B, C cleanly."""
    creator_map = {}
    for grade in (sections_by_year or {}).keys():
        if grade:
            creator_map[grade] = list(STANDARD_SECTIONS)
    for level in academic_levels or []:
        for grade_info in level.get("grades") or []:
            grade_name = grade_info.get("grade")
            if grade_name:
                creator_map[grade_name] = list(STANDARD_SECTIONS)
    return creator_map


def _sections_by_year(groups=None):
    sections = {}
    if groups is None:
        groups = AcademicGroup.objects.order_by(
            "order_index", "level", "grade", "section"
        )
    for group in groups:
        if not group.section:
            continue
        entries = sections.setdefault(group.grade, [])
        if group.section not in entries:
            entries.append(group.section)
    if sections or groups is not None:
        return sections
    for student in Student.objects.exclude(grade="").exclude(
        section=""
    ).order_by("grade", "section"):
        entries = sections.setdefault(student.grade, [])
        if student.section not in entries:
            entries.append(student.section)
    return sections


def _submission_minutes(submission):
    if not submission.submitted_at:
        return 0
    return max(
        0,
        int((submission.submitted_at - submission.started_at).total_seconds() // 60),
    )


def _grading_submissions(exams):
    rows = []
    submissions = (
        Submission.objects.filter(
            exam__in=exams,
            is_test=False,
            status__in=(SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED),
        )
        .select_related("student", "exam")
        .prefetch_related("answers__question", "exam__questions")
        .order_by("exam__start_window", "student__last_name", "student__first_name")
    )
    for submission in submissions:
        student = submission.student
        breakdown = compute_submission_breakdown(submission, backfill=True)
        questions = []
        for row in breakdown["rows"]:
            question = row["question"]
            questions.append(
                {
                    "id": question.pk,
                    "prompt": question.prompt_content,
                    "type_display": row["type_display"],
                    "is_fill_blank": row["is_fill_blank"],
                    "fill_segments": row["fill_segments"],
                    "has_response": row["has_response"],
                    "answer": row["response"] or "Sin respuesta registrada",
                    "correct_answer": row["correct_answer"],
                    "max_score": float(question.max_points),
                    "max_score_es": format_spanish_score(question.max_points),
                    "score": float(row["earned_points"]) if row["earned_points"] is not None else None,
                    "score_es": format_spanish_score(row["earned_points"]) if row["earned_points"] is not None else None,
                    "manual_score": float(row["display_manual_score"]),
                    "manual_score_es": row["display_manual_score_es"],
                    "auto_graded": row["auto_graded"],
                    "is_correct": row["is_correct"],
                    "needs_manual": row["needs_manual"],
                }
            )
        exam_secs = expand_exam_sections(submission.exam.section)
        grading_section = (
            (student.section or "").strip()
            if len(exam_secs) > 1 and (student.section or "").strip()
            else (submission.exam.section or student.section or "").strip()
        )
        rows.append(
            {
                "submission_id": submission.pk,
                "exam_id": submission.exam_id,
                "grade_api_url": reverse(
                    "assessments:submission_grade_api",
                    args=[submission.pk],
                ),
                "name": f"{student.first_name} {student.last_name}".strip(),
                "id_card": format_id_number(student.id_number),
                "grade": (submission.exam.grade or student.grade or "").strip(),
                "section": grading_section,
                "exam_title": submission.exam.title,
                "status": (
                    "GRADED"
                    if submission.status == SubmissionStatus.GRADED
                    else "PENDING"
                ),
                "score": float(breakdown["computed_total_score"]),
                "score_es": format_spanish_score(breakdown["computed_total_score"]),
                "total_points": float(breakdown["effective_max_points"]),
                "total_points_es": format_spanish_score(breakdown["effective_max_points"]),
                "scale_max_points": float(breakdown["scale_max_points"]),
                "scale_max_points_es": format_spanish_score(breakdown["scale_max_points"]),
                "raw_earned": float(breakdown["raw_earned"]),
                "raw_earned_es": breakdown["raw_earned_es"],
                "raw_max": float(breakdown["raw_max"]),
                "raw_max_es": breakdown["raw_max_es"],
                "max_score": float(breakdown["max_score"]),
                "max_score_es": breakdown["max_score_es"],
                "auto_earned": float(breakdown["auto_earned_total"]),
                "auto_max": float(breakdown["auto_max_total"]),
                "manual_earned": float(breakdown["manual_earned_total"]),
                "manual_max": float(breakdown["manual_max_total"]),
                "manual_count": breakdown["manual_question_count"],
                "detail_url": reverse(
                    "assessments:submission_grade",
                    args=[submission.exam_id, submission.pk],
                ),
                "questions": questions,
            }
        )
    return rows


def _build_exam_stats_snapshot(
    exam,
    *,
    questions=None,
    submissions=None,
    roster_count=None,
):
    if questions is None:
        questions = list(exam.questions.order_by("order_index", "pk"))
    else:
        questions = sorted(questions, key=lambda q: (q.order_index, q.pk))

    if submissions is None:
        raw_submissions = list(
            exam.submissions.filter(
                is_test=False,
                status__in=(SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED),
            )
            .select_related("student")
            .prefetch_related("answers")
            .order_by("-submitted_at", "-started_at", "-pk")
        )
    else:
        raw_submissions = [
            sub
            for sub in submissions
            if not sub.is_test
            and sub.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED)
        ]

    deduped_submissions = []
    seen_students = set()
    for sub in raw_submissions:
        stu_key = sub.student_id or f"sub-{sub.pk}"
        if stu_key in seen_students:
            continue
        seen_students.add(stu_key)
        deduped_submissions.append(sub)

    effective_max = Decimal(
        str(exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"))
    passing_threshold = (effective_max / Decimal("2")).quantize(Decimal("0.01"))
    max_points_es = format_spanish_score(effective_max)
    passing_threshold_es = format_spanish_score(passing_threshold)

    total_points = sum(
        (Decimal(str(q.max_points or 0)) for q in questions),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))

    if roster_count is None:
        roster_count = exam.roster_entries.count()

    question_buckets = {}
    question_order = []
    for idx, q in enumerate(questions, start=1):
        ui_type = _resolve_question_ui_type(q)
        bucket = {
            "number": idx,
            "question_id": q.pk,
            "prompt": (q.prompt_content or "").strip(),
            "type_label": _UI_TYPE_LABELS.get(ui_type, q.get_question_type_display()),
            "max_points_es": format_spanish_score(q.max_points or Decimal("0.00")),
            "approved_students": [],
            "failed_students": [],
        }
        question_buckets[q.pk] = bucket
        question_order.append(bucket)

    student_rows = []
    graded = []
    pending_count = 0
    for sub in deduped_submissions:
        sub.exam = exam
        breakdown = compute_submission_breakdown(sub, backfill=True)
        grade_url = f"{reverse('assessments:submission_grade', args=[exam.pk, sub.pk])}?single=1"
        stu_name = (
            sub.student.full_name
            if sub.student is not None
            else "Estudiante"
        )
        stu_id = (
            sub.student.id_number_display
            if sub.student is not None
            else ""
        )
        stu_section = (
            (sub.student.section or "").strip()
            if sub.student is not None
            else ""
        )
        is_pending = sub.status != SubmissionStatus.GRADED
        if is_pending:
            pending_count += 1
        elif sub.final_score is not None:
            graded.append(sub)

        passed_exam = (
            not is_pending
            and sub.final_score is not None
            and sub.final_score >= passing_threshold
        )
        student_rows.append(
            {
                "name": stu_name,
                "id": stu_id,
                "id_number": stu_id,
                "section": stu_section,
                "time_used": f"{_submission_minutes(sub)} min",
                "time_minutes": _duration_minutes(sub.started_at, sub.submitted_at),
                "status": "Por calificar" if is_pending else "Calificado",
                "score": float(sub.final_score) if sub.final_score is not None else None,
                "score_es": (
                    format_spanish_score(sub.final_score)
                    if sub.final_score is not None
                    else None
                ),
                "pending": is_pending,
                "passed": passed_exam,
                "grade_url": grade_url,
            }
        )

        for row in breakdown["rows"]:
            q_obj = row["question"]
            bucket = question_buckets.get(q_obj.pk)
            if bucket is None:
                continue
            q_max = row["max_points"]
            if row["auto_graded"]:
                earned = row["earned_points"] if row["earned_points"] is not None else Decimal("0.00")
                evaluated = True
            else:
                if sub.status == SubmissionStatus.GRADED or row["manual_score"] is not None:
                    earned = (
                        row["manual_score"]
                        if row["manual_score"] is not None
                        else row["display_manual_score"]
                    )
                    evaluated = True
                else:
                    earned = Decimal("0.00")
                    evaluated = False
            if not evaluated:
                continue
            q_passed = q_max > Decimal("0.00") and earned >= (q_max / Decimal("2"))
            entry = {
                "name": stu_name,
                "id_number": stu_id,
                "section": stu_section,
                "score_es": format_spanish_score(earned),
                "max_es": row["max_points_es"],
                "grade_url": grade_url,
            }
            if q_passed:
                bucket["approved_students"].append(entry)
            else:
                bucket["failed_students"].append(entry)

    question_rows = []
    for bucket in question_order:
        approved_list = sorted(
            bucket["approved_students"], key=lambda item: item["name"].lower()
        )
        failed_list = sorted(
            bucket["failed_students"], key=lambda item: item["name"].lower()
        )
        approved_count = len(approved_list)
        failed_count = len(failed_list)
        evaluated_count = approved_count + failed_count
        approved_pct = (
            int(round(approved_count / evaluated_count * 100))
            if evaluated_count
            else None
        )
        failed_pct = (100 - approved_pct) if approved_pct is not None else None
        question_rows.append(
            {
                "number": bucket["number"],
                "question_id": bucket["question_id"],
                "prompt": bucket["prompt"],
                "type_label": bucket["type_label"],
                "max_points_es": bucket["max_points_es"],
                "approved_count": approved_count,
                "failed_count": failed_count,
                "evaluated_count": evaluated_count,
                "approved_percent": approved_pct,
                "failed_percent": failed_pct,
                "approved_students": approved_list,
                "failed_students": failed_list,
            }
        )

    pass_count = sum(
        1 for sub in graded if sub.final_score >= passing_threshold
    )
    fail_count = len(graded) - pass_count
    pass_percent = (
        int(round(pass_count / len(graded) * 100)) if graded else None
    )
    fail_percent = (100 - pass_percent) if pass_percent is not None else None
    average_score = (
        (
            sum((sub.final_score for sub in graded), Decimal("0.00"))
            / Decimal(len(graded))
        ).quantize(Decimal("0.01"))
        if graded
        else None
    )
    average_score_es = (
        format_spanish_score(average_score) if average_score is not None else None
    )
    average_percent = (
        float(average_score / effective_max * 100)
        if average_score is not None and effective_max > 0
        else None
    )
    participation_percent = (
        int(round(len(deduped_submissions) / roster_count * 100))
        if roster_count
        else None
    )
    minutes_list = [
        _submission_minutes(sub)
        for sub in deduped_submissions
        if sub.submitted_at
    ]
    avg_minutes = (
        int(round(sum(minutes_list) / len(minutes_list)))
        if minutes_list
        else None
    )
    active_sections = expand_exam_sections(exam.section)
    if not active_sections:
        active_sections = sorted(
            {
                (sub.student.section or "").strip().upper()
                for sub in deduped_submissions
                if sub.student is not None and (sub.student.section or "").strip()
            }
        )
    exam_meta = " · ".join(
        part
        for part in (
            exam.subject or "General",
            exam.grade or "Todos los años",
            (
                f"Secciones {display_exam_sections(exam.section)}"
                if len(active_sections) > 1
                else (
                    f"Sección {display_exam_sections(exam.section)}"
                    if active_sections
                    else ""
                )
            ),
        )
        if part
    )
    student_rows.sort(key=lambda item: item["name"].lower())

    return {
        "exam_id": exam.pk,
        "exam_title": exam.title,
        "exam_meta": exam_meta,
        "section_list": active_sections,
        "total_points": total_points,
        "total_points_es": format_spanish_score(total_points),
        "effective_max_points": effective_max,
        "effective_max_points_es": max_points_es,
        "max_points": float(effective_max),
        "max_points_es": max_points_es,
        "passing_threshold": float(passing_threshold),
        "passing_threshold_es": passing_threshold_es,
        "average_score": average_score,
        "average_score_es": average_score_es,
        "avg": float(average_score) if average_score is not None else None,
        "avg_es": average_score_es,
        "average_percent": average_percent,
        "roster_count": roster_count,
        "submission_count": len(deduped_submissions),
        "submitted": len(deduped_submissions),
        "graded_count": len(graded),
        "pending_count": pending_count,
        "participation_percent": participation_percent,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "pass_percent": pass_percent,
        "fail_percent": fail_percent,
        "passing": pass_percent if pass_percent is not None else 0,
        "avg_minutes": avg_minutes if avg_minutes is not None else 0,
        "planned_minutes": exam.duration_minutes,
        "question_rows": question_rows,
        "students": student_rows,
        "student_rows": student_rows,
    }


def _stats_rows(exams):
    rows = []
    exams = list(exams)
    if not exams:
        return rows
    exam_ids = [exam.pk for exam in exams]
    grouped_submissions = {exam_id: [] for exam_id in exam_ids}
    for submission in (
        Submission.objects.filter(
            exam_id__in=exam_ids,
            is_test=False,
            status__in=(SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED),
        )
        .select_related("student")
        .prefetch_related("answers")
        .order_by("-submitted_at", "-started_at", "-pk")
    ):
        grouped_submissions.setdefault(submission.exam_id, []).append(submission)

    grouped_questions = {exam_id: [] for exam_id in exam_ids}
    for question in Question.objects.filter(exam_id__in=exam_ids).order_by(
        "order_index", "pk"
    ):
        grouped_questions.setdefault(question.exam_id, []).append(question)

    roster_counts = {
        row["exam_id"]: row["total"]
        for row in ExamList.objects.filter(exam_id__in=exam_ids)
        .values("exam_id")
        .annotate(total=Count("pk"))
    }

    for exam in exams:
        snap = _build_exam_stats_snapshot(
            exam,
            questions=grouped_questions.get(exam.pk, []),
            submissions=grouped_submissions.get(exam.pk, []),
            roster_count=roster_counts.get(exam.pk, 0),
        )
        rows.append(
            {
                "exam_id": snap["exam_id"],
                "exam_title": snap["exam_title"],
                "exam_meta": snap["exam_meta"],
                "section_list": snap["section_list"],
                "avg": snap["avg"],
                "avg_es": snap["avg_es"],
                "max_points": snap["max_points"],
                "max_points_es": snap["max_points_es"],
                "passing_threshold": snap["passing_threshold"],
                "passing_threshold_es": snap["passing_threshold_es"],
                "submitted": snap["submitted"],
                "roster_count": snap["roster_count"],
                "graded_count": snap["graded_count"],
                "pending_count": snap["pending_count"],
                "pass_count": snap["pass_count"],
                "fail_count": snap["fail_count"],
                "pass_percent": snap["pass_percent"],
                "fail_percent": snap["fail_percent"],
                "passing": snap["passing"],
                "avg_minutes": snap["avg_minutes"],
                "planned_minutes": snap["planned_minutes"],
                "question_rows": snap["question_rows"],
                "students": snap["students"],
            }
        )
    return rows


def _roster_groups(exam):
    groups = {}
    for entry in exam.roster_entries.select_related("cedula"):
        student = entry.cedula
        key = (student.grade, student.section)
        groups.setdefault(key, []).append(student)
    return [
        {
            "grade": grade,
            "section": section,
            "students": sorted(
                students,
                key=lambda student: (
                    student.last_name,
                    student.first_name,
                ),
            ),
        }
        for (grade, section), students in sorted(groups.items())
    ]


def _month_calendar(exams, today):
    exam_days = {}
    for exam in exams:
        local_start = timezone.localtime(exam.start_window)
        if (
            local_start.year == today.year
            and local_start.month == today.month
        ):
            exam_days[local_start.day] = exam_days.get(local_start.day, 0) + 1

    weeks = []
    week = []
    month_calendar = calendar.Calendar(firstweekday=0)
    for day in month_calendar.itermonthdates(today.year, today.month):
        week.append(
            {
                "day": day.day,
                "iso_date": day.strftime("%Y-%m-%d"),
                "is_past": day < today,
                "in_month": day.month == today.month,
                "is_today": day == today,
                "exam_count": (
                    exam_days.get(day.day, 0)
                    if day.month == today.month
                    else 0
                ),
            }
        )
        if len(week) == 7:
            weeks.append(week)
            week = []
    if week:
        weeks.append(week)
    return weeks


def _duration_minutes(start, end):
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / 60)


def _section_choices(exam=None):
    choices = [("", "General (automática)")]
    if exam is not None:
        choices.extend(
            (str(section.pk), section.title)
            for section in exam.sections.order_by("order_index", "pk")
        )
    return choices


def _question_initial(question):
    payload = question.correct_answer_payload or {}
    options_text = "\n".join(
        option["text"] for option in choice_options(payload)
    )
    answer = ""
    if question.question_type == QuestionType.MULTIPLE_CHOICE:
        answer = correct_choice_key(payload)
    elif question.question_type == QuestionType.TRUE_FALSE:
        raw = payload.get("answer") if isinstance(payload, dict) else ""
        answer = "Verdadero" if raw == "true" else "Falso" if raw == "false" else ""
    elif question.question_type == QuestionType.SHORT_ANSWER:
        raw = payload.get("answer") if isinstance(payload, dict) else ""
        answer = str(raw or "")
    return {
        "section": str(question.section_id) if question.section_id else "",
        "question_type": question.question_type,
        "prompt_content": question.prompt_content,
        "max_points": question.max_points,
        "options_text": options_text,
        "correct_answer": answer,
    }


def _questions_from_formset(formset):
    deleted_forms = formset.deleted_forms
    return [
        form.question_data()
        for form in formset.forms
        if form not in deleted_forms
        and (form.has_changed() or form.initial)
        and form.cleaned_data
    ]


def _monitor_payload(exam):
    now = timezone.now()
    total_questions = exam.questions.count()
    effective_max_points = Decimal(
        str(exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"))
    effective_max_points_es = format_spanish_score(effective_max_points)
    roster_count = exam.roster_entries.count()
    submissions = (
        Submission.objects.filter(exam=exam, is_test=False)
        .select_related("student")
        .annotate(answered_count=Count("answers", distinct=True))
        .prefetch_related("answers")
        .order_by("-last_activity_at", "-started_at", "-pk")
    )
    status_priority = {
        SubmissionStatus.IN_PROGRESS: 0,
        SubmissionStatus.SUBMITTED: 1,
        SubmissionStatus.GRADED: 2,
    }
    deduped_submissions = []
    seen_student_ids = set()
    for submission in sorted(
        submissions,
        key=lambda sub: (
            status_priority.get(sub.status, 3),
            -(sub.last_activity_at.timestamp() if sub.last_activity_at else 0),
            -(sub.started_at.timestamp() if sub.started_at else 0),
            -sub.pk,
        ),
    ):
        student_key = submission.student_id or f"sub-{submission.pk}"
        if student_key in seen_student_ids:
            continue
        seen_student_ids.add(student_key)
        deduped_submissions.append(submission)

    rows = []
    for submission in deduped_submissions:
        started_at = submission.started_at
        reference_end = submission.submitted_at or now
        elapsed_seconds = max(0, int((reference_end - started_at).total_seconds())) if started_at else 0
        final_score_val = (
            str(submission.final_score)
            if submission.final_score is not None
            else None
        )
        final_score_es = (
            format_spanish_score(submission.final_score)
            if submission.final_score is not None
            else None
        )
        sub_max = Decimal(
            str(
                submission.target_max_score
                if submission.target_max_score is not None
                else effective_max_points
            )
        ).quantize(Decimal("0.01"))
        sub_max_es = format_spanish_score(sub_max)
        rows.append(
            {
                "id": submission.pk,
                "student_id": submission.student_id,
                "student": submission.student.full_name,
                "id_number": submission.student.id_number_display,
                "grade": (submission.student.grade or "").strip(),
                "section": (submission.student.section or "").strip(),
                "status": submission.status,
                "status_label": submission.get_status_display(),
                "is_late": submission.is_late,
                "ready_to_grade": submission.status == SubmissionStatus.SUBMITTED,
                "final_score": final_score_val,
                "final_score_es": final_score_es,
                "max_points": float(sub_max),
                "max_points_es": sub_max_es,
                "started_at": started_at.isoformat() if started_at else None,
                "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
                "elapsed_seconds": elapsed_seconds,
                "answered_count": int(submission.answered_count or 0),
                "total_questions": total_questions,
                "last_activity_at": (
                    submission.last_activity_at.isoformat()
                    if submission.last_activity_at
                    else None
                ),
                "grade_url": (
                    f"{reverse('assessments:submission_grade', args=[exam.pk, submission.pk])}?single=1"
                ),
            }
        )
    return {
        "ok": True,
        "updated_at": now.isoformat(),
        "total_questions": total_questions,
        "counts": {
            "roster": roster_count,
            "total": len(rows),
            "in_progress": sum(1 for row in rows if row["status"] == SubmissionStatus.IN_PROGRESS),
            "submitted": sum(1 for row in rows if row["status"] == SubmissionStatus.SUBMITTED),
            "graded": sum(1 for row in rows if row["status"] == SubmissionStatus.GRADED),
        },
        "test_submission_count": Submission.objects.filter(exam=exam, is_test=True).count(),
        "max_points": float(effective_max_points),
        "max_points_es": effective_max_points_es,
        "submissions": rows,
    }


def _dashboard_monitor_rows(exams):
    exam_list = list(exams)
    submissions = (
        Submission.objects.filter(exam__in=exam_list, is_test=False)
        .select_related("student", "exam")
        .order_by("-last_activity_at", "-submitted_at", "-started_at")
    )
    rows = []
    for submission in submissions:
        student = submission.student
        grade_val = (submission.exam.grade or student.grade or "").strip()
        exam_secs = expand_exam_sections(submission.exam.section)
        section_val = (
            (student.section or "").strip()
            if len(exam_secs) > 1 and (student.section or "").strip()
            else (submission.exam.section or student.section or "").strip()
        )
        if submission.status == SubmissionStatus.IN_PROGRESS:
            status_code = "IN_PROGRESS"
            status_label = "En curso"
        elif submission.status == SubmissionStatus.GRADED:
            status_code = "GRADED"
            status_label = "Calificada"
        else:
            status_code = "PENDING"
            status_label = "Entregada"
        score_val = (
            float(submission.final_score)
            if submission.final_score is not None
            else None
        )
        score_es = (
            format_spanish_score(submission.final_score)
            if submission.final_score is not None
            else None
        )
        exam_max = Decimal(
            str(
                submission.target_max_score
                if submission.target_max_score is not None
                else (
                    submission.exam.max_score
                    if submission.exam.max_score is not None
                    else DEFAULT_MAX_SCORE
                )
            )
        ).quantize(Decimal("0.01"))
        exam_max_es = format_spanish_score(exam_max)
        rows.append(
            {
                "id": submission.pk,
                "exam_id": submission.exam_id,
                "exam_title": submission.exam.title,
                "name": f"{student.first_name} {student.last_name}".strip(),
                "id_card": format_id_number(student.id_number),
                "grade": grade_val,
                "section": section_val,
                "status": submission.status,
                "status_code": status_code,
                "status_label": status_label,
                "is_late": submission.is_late,
                "score": score_val,
                "score_es": score_es,
                "max_points": float(exam_max),
                "max_points_es": exam_max_es,
                "started_at": submission.started_at.isoformat() if submission.started_at else None,
                "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
                "last_activity_at": (
                    submission.last_activity_at.isoformat()
                    if submission.last_activity_at
                    else None
                ),
                "detail_url": reverse(
                    "assessments:submission_grade",
                    args=[submission.exam_id, submission.pk],
                ),
            }
        )
    return rows


def _educator_monitor_payload(educator, *, grade_filter="", section_filter=""):
    now = timezone.now()
    exams_qs = _annotated_exams(Exam.objects.active().filter(creator=educator))
    grade_clean = (grade_filter or "").strip()
    section_clean = (section_filter or "").strip()
    if grade_clean and grade_clean.upper() != "ALL":
        exams_qs = exams_qs.filter(grade=grade_clean)
    if section_clean and section_clean.upper() != "ALL":
        exams_qs = exams_qs.filter(_section_filter_q(section_clean))

    exams = list(exams_qs.order_by("-created_at"))
    for ex in exams:
        if ex.state == ExamState.DEPLOYED:
            close_expired_submissions(exam=ex)
    active_exams = [exam for exam in exams if exam.is_active]
    rows = _dashboard_monitor_rows(exams)

    students_qs = Student.objects.filter(is_archived=False)
    assigned_groups = list(
        educator.academic_groups.values_list("grade", "section")
    )
    if grade_clean and grade_clean.upper() != "ALL":
        students_qs = students_qs.filter(grade=grade_clean)
        if section_clean and section_clean.upper() != "ALL":
            students_qs = students_qs.filter(section=section_clean)
    elif assigned_groups:
        group_q = Q()
        for grp_grade, grp_section in assigned_groups:
            group_q |= Q(grade=grp_grade, section=grp_section)
        students_qs = students_qs.filter(group_q)
    student_count = students_qs.count()

    in_progress_count = sum(1 for row in rows if row["status"] == SubmissionStatus.IN_PROGRESS)
    submitted_only_count = sum(1 for row in rows if row["status"] == SubmissionStatus.SUBMITTED)
    graded_count = sum(1 for row in rows if row["status"] == SubmissionStatus.GRADED)
    delivered_count = submitted_only_count + graded_count

    return {
        "ok": True,
        "updated_at": now.isoformat(),
        "counts": {
            "in_progress": in_progress_count,
            "submitted": delivered_count,
            "pending_grading": submitted_only_count,
            "graded": graded_count,
            "total": len(rows),
            "student_count": student_count,
            "active_duration_minutes": active_exams[0].duration_minutes if active_exams else 0,
        },
        "submissions": rows,
    }


def redirect_allowed_for_role(redirect_to, role):
    if not redirect_to:
        return True
    path = urlparse(redirect_to).path
    if path == reverse("assessments:home"):
        return True
    if role == UserRole.ADMIN:
        allowed_prefixes = (
            reverse("assessments:supervision"),
            reverse("assessments:roster"),
            "/roster/",
        )
        return any(path.startswith(prefix) for prefix in allowed_prefixes)
    if role == UserRole.EDUCATOR:
        allowed_prefixes = (
            reverse("assessments:educator_dashboard"),
            reverse("assessments:roster"),
            "/educator/",
            "/roster/",
        )
        return any(path.startswith(prefix) for prefix in allowed_prefixes)
    return False


def _reset_request_to_anonymous(request):
    anon = AnonymousUser()
    request.user = anon
    request._cached_user = anon
    safe_session = SessionBase()
    safe_session.modified = False
    safe_session.accessed = False
    request.session = safe_session
    request._clear_broken_session_cookie = True


def _safe_is_authenticated(request):
    ensure_runtime_schema()
    try:
        return bool(request.user.is_authenticated)
    except DatabaseError:
        close_old_connections()
        if ensure_runtime_schema(force=True):
            try:
                if hasattr(request, "_cached_user"):
                    delattr(request, "_cached_user")
                request.user = get_user(request)
                return bool(request.user.is_authenticated)
            except DatabaseError:
                pass
        logger.warning(
            "Database error resolving session user; falling back to anonymous request.",
            exc_info=True,
        )
        _reset_request_to_anonymous(request)
        return False


class RoleLoginView(LoginView):
    template_name = "staff/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def dispatch(self, request, *args, **kwargs):
        _safe_is_authenticated(request)
        try:
            response = super().dispatch(request, *args, **kwargs)
        except DatabaseError:
            close_old_connections()
            if ensure_runtime_schema(force=True):
                try:
                    response = super().dispatch(request, *args, **kwargs)
                except DatabaseError:
                    response = self._render_db_unavailable_login(request)
            else:
                response = self._render_db_unavailable_login(request)
        if getattr(request, "_clear_broken_session_cookie", False):
            response.delete_cookie(settings.SESSION_COOKIE_NAME)
        return response

    def _render_db_unavailable_login(self, request):
        logger.error("Unhandled database error during /login/ request.", exc_info=True)
        _reset_request_to_anonymous(request)
        form = self.authentication_form(request=request)
        if request.method == "POST":
            form.is_bound = True
            form.data = request.POST
            form._errors = form.error_class()
            form.cleaned_data = {}
            form.add_error(
                None,
                EmailAuthenticationForm.error_messages["db_unavailable"],
            )
        return render(
            request,
            self.template_name,
            {"form": form},
            status=503 if request.method == "POST" else 200,
        )

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.POST.get("keep_session"):
            self.request.session.set_expiry(60 * 60 * 24 * 30)
        else:
            self.request.session.set_expiry(0)
        return response

    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        if redirect_to and redirect_allowed_for_role(
            redirect_to, self.request.user.role
        ):
            return redirect_to
        if self.request.user.role == UserRole.ADMIN:
            return reverse("assessments:supervision")
        return reverse("assessments:educator_dashboard")


def home(request):
    if not _safe_is_authenticated(request):
        response = redirect("assessments:login")
        if getattr(request, "_clear_broken_session_cookie", False):
            response.delete_cookie(settings.SESSION_COOKIE_NAME)
        return response
    if request.user.role == UserRole.ADMIN:
        return redirect("assessments:supervision")
    if request.user.role == UserRole.EDUCATOR:
        return redirect("assessments:educator_dashboard")
    raise PermissionDenied


@require_POST
@login_required
def logout_view(request):
    logout(request)
    messages.info(request, "Has cerrado sesión.")
    return redirect("assessments:login")


@never_cache
@role_required(UserRole.ADMIN)
def supervision_dashboard(request):
    expire_stale_trashed_exams()
    exams = list(
        _annotated_exams(Exam.objects.active()).order_by("-created_at")
    )
    directory_groups = list(
        Student.objects.filter(is_archived=False)
        .values("grade", "section")
        .annotate(student_count=Count("id"))
        .order_by("grade", "section")
    )
    today = timezone.localdate()
    now = timezone.now()

    subject_rows = _admin_subjects_payload(exams=exams)

    admin_users = [
        _serialize_admin_user(staff_user)
        for staff_user in (
            User.objects.filter(
                role__in=[UserRole.ADMIN, UserRole.EDUCATOR],
                is_archived=False,
            )
            .prefetch_related("subjects", "academic_groups")
            .order_by("first_name", "last_name", "email")
        )
    ]
    exam_rows = []
    calendar_events = {}
    for exam in exams:
        if exam.state == ExamState.CLOSED or exam.is_time_expired or exam.is_manually_locked or exam.end_window <= now:
            status = "Finalizada"
        elif exam.is_active:
            status = "Activa"
        else:
            status = "Programada"
        local_start = timezone.localtime(exam.start_window)
        exam_date = local_start.date().isoformat()
        exam_rows.append(
            {
                "id": f"e{exam.pk}",
                "title": exam.title,
                "subject": exam.subject or "Evaluación",
                "grade": exam.grade or "General",
                "sections": exam.section or "General",
                "date": exam_date,
                "status": status,
                "token": exam.link_token,
                "teacher": exam.creator.get_full_name() or exam.creator.email,
                "submission_count": exam.submission_count,
                "graded_count": exam.graded_count,
            }
        )
        calendar_events.setdefault(exam_date, []).append(
            {
                "title": exam.title,
                "subject": exam.subject or "Evaluación",
                "grade": exam.grade or "General",
                "sections": exam.section or "General",
                "time": local_start.strftime("%H:%M"),
                "status": status,
                "teacher": exam.creator.get_full_name() or exam.creator.email,
                "submission_count": exam.submission_count,
                "graded_count": exam.graded_count,
            }
        )
    for events in calendar_events.values():
        events.sort(key=lambda event: event["time"])

    admin_portal_data = {
        "users": admin_users,
        "subjects": subject_rows,
        "evaluations": exam_rows,
    }

    context = {
        "exams": exams,
        "directory_groups": directory_groups,
        "academic_levels": _academic_directory_levels(),
        "calendar_weeks": _month_calendar(exams, today),
        "calendar_month": (
            f"{SPANISH_MONTHS[today.month - 1]} {today.year}"
        ),
        "calendar_weekdays": SPANISH_WEEKDAYS,
        "admin_calendar_events": calendar_events,
        "admin_calendar_today": today.isoformat(),
        "upcoming_exams": sorted(
            [exam for exam in exams if exam.end_window >= now],
            key=lambda exam: exam.start_window,
        )[:3],
        "admin_portal_data": admin_portal_data,
        "student_count": Student.objects.filter(is_archived=False).count(),
        "exam_count": len(exams),
        "submission_count": Submission.objects.filter(
            is_test=False,
            exam__deleted_at__isnull=True,
        ).count(),
        "graded_count": Submission.objects.filter(
            is_test=False,
            status=SubmissionStatus.GRADED,
            exam__deleted_at__isnull=True,
        ).count(),
    }
    return render(request, "staff/supervision.html", context)


def _serialize_media_kind(media_type):
    if media_type == MediaType.IMAGE:
        return "imagen"
    if media_type in (MediaType.AUDIO, MediaType.VIDEO, MediaType.DOCUMENT, MediaType.DRIVE):
        return media_type
    return "document"


def _serialize_exam_for_creator(exam):
    media_rows = list(exam.media.all().order_by("order_index", "pk"))
    sections = list(exam.sections.all().order_by("order_index", "pk"))
    questions = list(exam.questions.select_related("section").order_by("order_index", "pk"))

    media_by_section = {}
    media_by_question = {}
    for media in media_rows:
        item = {
            "kind": _serialize_media_kind(media.media_type),
            "url": media.source,
            "file_path": media.file.name if media.file else "",
            "title": media.title or "",
        }
        if media.question_id:
            media_by_question.setdefault(media.question_id, []).append(item)
        elif media.section_id:
            media_by_section.setdefault(media.section_id, []).append(item)

    def _serialize_question(question):
        payload = question.correct_answer_payload if isinstance(question.correct_answer_payload, dict) else {}
        ui_type = str(payload.get("ui_type") or "").strip().lower()
        if question.question_type == QuestionType.MULTIPLE_CHOICE:
            q_type = "multiple" if choice_is_multi(payload) else "simple"
            correct_keys = set(correct_choice_keys(payload))
            opts = [
                {"text": opt["text"], "correct": opt["key"] in correct_keys}
                for opt in choice_options(payload)
            ]
            q_data = {"type": q_type, "options": opts}
        elif question.question_type == QuestionType.TRUE_FALSE:
            ans = str(payload.get("answer") or "true").strip().lower()
            q_data = {"type": "truefalse", "answer": ans == "true"}
        elif question.question_type == QuestionType.SHORT_ANSWER and ui_type == "fill":
            raw_opts = payload.get("options") or []
            correct_text = str(payload.get("answer") or "").strip().lower()
            opts = []
            for raw_opt in raw_opts:
                if isinstance(raw_opt, dict):
                    text = str(raw_opt.get("text") or "").strip()
                    is_corr = bool(raw_opt.get("correct")) or (
                        bool(correct_text) and text.lower() == correct_text
                    )
                else:
                    text = str(raw_opt).strip()
                    is_corr = bool(correct_text) and text.lower() == correct_text
                if text:
                    opts.append({"text": text, "correct": is_corr})
            q_data = {"type": "fill", "options": opts, "answer": str(payload.get("answer") or "").strip()}
        elif question.question_type == QuestionType.ESSAY and ui_type in ("dragdrop", "matching"):
            pairs = _api_pair_rows(payload.get("pairs"))
            if not pairs and payload.get("items") and payload.get("targets"):
                pairs = [
                    {
                        "left": str(it.get("text") or "").strip(),
                        "right": str(tg.get("label") or "").strip(),
                    }
                    for it, tg in zip(payload.get("items"), payload.get("targets"))
                ]
            q_data = {"type": ui_type, "pairs": pairs}
        else:
            q_data = {"type": "short", "answer": str(payload.get("answer") or "").strip()}

        effective_points = question.max_points
        if exam.state == ExamState.DRAFT and "draft_points" in payload:
            try:
                parsed_draft = Decimal(
                    str(payload["draft_points"]).strip().replace(",", ".")
                ).quantize(Decimal("0.01"))
                if Decimal("0.00") <= parsed_draft <= MAX_QUESTION_WEIGHT:
                    effective_points = parsed_draft
            except (InvalidOperation, TypeError, ValueError):
                pass

        q_data.update(
            {
                "prompt": question.prompt_content,
                "points": float(effective_points),
                "points_es": format_spanish_score(effective_points),
                "points_manual": bool(payload.get("points_manual", False)),
            }
        )
        q_media = media_by_question.get(question.pk)
        if q_media:
            q_data["media"] = q_media[0]
        return q_data

    serialized_sections = []
    questions_by_section = {}
    orphan_questions = []
    for question in questions:
        if question.section_id:
            questions_by_section.setdefault(question.section_id, []).append(_serialize_question(question))
        else:
            orphan_questions.append(_serialize_question(question))

    for section in sections:
        sec_questions = questions_by_section.get(section.pk, [])
        sec_media = media_by_section.get(section.pk, [])
        distinct_q_types = {q["type"] for q in sec_questions if q.get("type")}
        if sec_media or len(distinct_q_types) > 1:
            sec_type = "multimedia"
        elif sec_questions:
            sec_type = sec_questions[0]["type"]
        else:
            sec_type = "simple"
        serialized_sections.append(
            {
                "title": section.title,
                "type": sec_type,
                "media": sec_media,
                "questions": sec_questions,
            }
        )

    if orphan_questions:
        serialized_sections.append(
            {
                "title": "General",
                "type": orphan_questions[0]["type"],
                "media": [],
                "questions": orphan_questions,
            }
        )

    local_start = timezone.localtime(exam.start_window)
    exam_max_score = Decimal(
        str(exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"))
    return {
        "id": exam.pk,
        "title": exam.title,
        "subject": exam.subject or "",
        "grade": exam.grade or "",
        "section": exam.section or "",
        "date": local_start.strftime("%Y-%m-%d"),
        "duration": exam.duration_minutes,
        "max_score": float(exam_max_score),
        "max_score_es": format_spanish_score(exam_max_score),
        "allow_late": bool(exam.allow_late_submissions),
        "state": exam.state,
        "link_token": exam.link_token,
        "draft_token": exam.draft_token or "",
        "has_submissions": exam.submissions.filter(is_test=False).exists(),
        "detail_url": reverse("assessments:exam_detail", args=[exam.pk]),
        "sections": serialized_sections,
    }


def _educator_dashboard_context(request, *, edit_exam=None):
    expire_stale_trashed_exams()
    exams = list(
        _annotated_exams(
            Exam.objects.active().filter(creator=request.user)
        ).order_by("-created_at", "-pk")
    )
    trashed_exams = list(
        _annotated_exams(
            Exam.objects.in_trash().filter(creator=request.user)
        ).order_by("-deleted_at", "-pk")
    )
    exam_ids = [exam.pk for exam in exams] + [exam.pk for exam in trashed_exams]
    totals_by_exam = {}
    if exam_ids:
        for row in (
            Question.objects.filter(exam_id__in=exam_ids)
            .values("exam_id")
            .annotate(total=Sum("max_points"))
        ):
            totals_by_exam[row["exam_id"]] = row["total"] or Decimal("0.00")
    for exam in exams + trashed_exams:
        pts = Decimal(str(totals_by_exam.get(exam.pk, Decimal("0.00")))).quantize(Decimal("0.01"))
        exam.total_points = pts
        exam.total_points_es = format_spanish_score(pts)
        exam.max_score_es = format_spanish_score(
            exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE
        )
    first_sub_by_exam = {}
    active_exam_ids = [exam.pk for exam in exams]
    if active_exam_ids:
        gradable_subs = (
            Submission.objects.filter(
                exam_id__in=active_exam_ids,
                is_test=False,
                status__in=(SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED),
            )
            .select_related("student")
            .order_by("student__last_name", "student__first_name", "pk")
        )
        for sub in gradable_subs:
            existing = first_sub_by_exam.get(sub.exam_id)
            if existing is None or (
                existing.status != SubmissionStatus.SUBMITTED
                and sub.status == SubmissionStatus.SUBMITTED
            ):
                first_sub_by_exam[sub.exam_id] = sub
    for exam in exams:
        first_sub = first_sub_by_exam.get(exam.pk)
        exam.direct_grade_url = (
            reverse("assessments:submission_grade", args=[exam.pk, first_sub.pk])
            if first_sub is not None
            else reverse("assessments:exam_grade_direct", args=[exam.pk])
        )
    now = timezone.now()
    today = timezone.localdate()
    active_exams = [exam for exam in exams if exam.is_active]
    active_exam_grades = sorted(
        {exam.grade for exam in active_exams if exam.grade}
    )
    active_exam_sections = sorted(
        {
            section.strip()
            for exam in active_exams
            for section in (exam.section or "").split(",")
            if section.strip()
        }
    )
    draft_exams = [exam for exam in exams if exam.state == ExamState.DRAFT]
    scheduled_exams = [
        exam
        for exam in exams
        if exam.state == ExamState.DEPLOYED and not exam.is_active and exam.start_window > now
    ]
    grading_exams = [exam for exam in exams if exam.submitted_count > 0]
    calendar_evaluations = {}
    for exam in exams:
        local_start = timezone.localtime(exam.start_window)
        key = local_start.strftime("%Y-%m-%d")
        calendar_evaluations.setdefault(key, []).append(exam.title)

    assigned_subjects = _educator_assigned_subject_names(request.user)
    available_subjects = _educator_subject_names(request.user)
    assigned_groups = _educator_assigned_groups(request.user)
    all_directory = _student_directory()
    if assigned_groups:
        allowed_pairs = {(group.grade, group.section) for group in assigned_groups}
        directory = [
            entry
            for entry in all_directory
            if (entry["grade"], entry["section"]) in allowed_pairs
        ]
        sections_by_year = _sections_by_year(groups=assigned_groups)
        academic_levels = _academic_directory_levels(groups=assigned_groups)
        scoped_student_count = sum(entry["student_count"] for entry in directory)
    else:
        directory = all_directory
        sections_by_year = _sections_by_year()
        academic_levels = _academic_directory_levels()
        scoped_student_count = sum(entry["student_count"] for entry in directory)
    educator_subject_summary = ", ".join(assigned_subjects)
    educator_grades_summary = _format_groups_summary(assigned_groups)
    educator_subjects_heading = (
        "Mi asignatura" if len(assigned_subjects) == 1 else "Mis asignaturas"
    )

    subject_card_names = assigned_subjects or ["Materias asignadas"]
    educator_subject_cards = []
    for idx, subj_name in enumerate(subject_card_names):
        is_first_card = idx == 0
        card_slug = slugify(subj_name) or f"materia-{idx + 1}"
        subj_norm = subj_name.strip().lower()
        if assigned_subjects:
            if len(assigned_subjects) == 1:
                subj_exams = [
                    ex
                    for ex in exams
                    if not (ex.subject or "").strip()
                    or (ex.subject or "").strip().lower() == subj_norm
                ]
            else:
                subj_exams = [
                    ex
                    for ex in exams
                    if (ex.subject or "").strip().lower() == subj_norm
                ]
        else:
            subj_exams = list(exams)

        if assigned_groups and assigned_subjects:
            matching_groups = [
                g
                for g in assigned_groups
                if subj_norm
                in {
                    token.strip().lower()
                    for token in (g.subjects or "").split(",")
                    if token.strip()
                }
            ]
            card_groups = matching_groups or assigned_groups
            card_pairs = {(g.grade, g.section) for g in card_groups}
            card_directory = [
                entry
                for entry in directory
                if (entry["grade"], entry["section"]) in card_pairs
            ]
            card_sections_by_year = _sections_by_year(groups=card_groups)
        else:
            card_directory = directory
            card_sections_by_year = sections_by_year

        card_programming = _programming_by_grade(
            card_directory, card_sections_by_year, exams=subj_exams
        )
        for grade_group in card_programming:
            grade_group["accordion_id"] = (
                grade_group["element_id"]
                if is_first_card
                else f"{card_slug}-{grade_group['element_id']}"
            )
        educator_subject_cards.append(
            {
                "name": subj_name,
                "slug": card_slug,
                "panel_id": (
                    "prog-main-panel"
                    if is_first_card
                    else f"prog-subject-{card_slug}-panel"
                ),
                "chevron_id": (
                    "prog-main-chevron"
                    if is_first_card
                    else f"prog-subject-{card_slug}-chevron"
                ),
                "section_count": len(card_directory),
                "student_count": sum(
                    entry["student_count"] for entry in card_directory
                ),
                "exam_count": len(subj_exams),
                "programming_by_grade": card_programming,
            }
        )

    home_overview_exams = []
    seen_overview_ids = set()
    for candidate_list in (active_exams, draft_exams, grading_exams, exams):
        for ex in candidate_list:
            if ex.pk in seen_overview_ids:
                continue
            seen_overview_ids.add(ex.pk)
            home_overview_exams.append(ex)

    home_summary_panels = {
        "all": home_overview_exams,
        "active": list(active_exams),
        "drafts": list(draft_exams),
        "grading": list(grading_exams),
    }
    home_default_summary_filter = ""
    home_default_summary_title = "Evaluaciones"

    raw_view_param = (request.GET.get("vista") or request.GET.get("view") or "home").strip().lower()
    view_alias_map = {
        "inicio": "home",
        "evaluaciones": "evaluations",
        "estadisticas": "stats",
        "creador": "creator",
    }
    normalized_view = view_alias_map.get(raw_view_param, raw_view_param)

    if edit_exam is None:
        raw_edit_id = (request.GET.get("editar") or request.GET.get("edit") or "").strip()
        if not raw_edit_id and normalized_view in ("home", "creator"):
            raw_edit_id = (request.GET.get("examen") or request.GET.get("exam") or "").strip()
        if raw_edit_id.isdigit():
            candidate = Exam.objects.active().filter(pk=int(raw_edit_id), creator=request.user).first()
            if candidate is not None:
                if candidate.state != ExamState.DRAFT:
                    messages.warning(
                        request,
                        "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                    )
                else:
                    edit_exam = candidate
    elif edit_exam.state != ExamState.DRAFT or edit_exam.deleted_at is not None:
        edit_exam = None

    edit_exam_data = _serialize_exam_for_creator(edit_exam) if edit_exam is not None else None
    active_view = "creator" if edit_exam_data is not None else normalized_view
    raw_subview = (request.GET.get("subvista") or request.GET.get("subview") or "monitor").strip().lower()
    if raw_subview == "papelera":
        raw_subview = "trash"
    active_subview = (
        "monitor"
        if raw_subview in ("", "history", "list", "sections", "grading", "monitoreo")
        else raw_subview
    )
    raw_highlighted_draft = (request.GET.get("borrador") or request.GET.get("draft") or "").strip()
    highlighted_draft_id = int(raw_highlighted_draft) if raw_highlighted_draft.isdigit() else None
    eval_grade_filter = (
        (request.GET.get("grado") or request.GET.get("grade") or "").strip()
        if active_view == "evaluations"
        else ""
    )
    eval_section_filter = (
        (request.GET.get("seccion") or request.GET.get("section") or "").strip()
        if active_view == "evaluations"
        else ""
    )
    if eval_grade_filter or eval_section_filter:
        history_exams = [
            exam
            for exam in exams
            if (not eval_grade_filter or (exam.grade or "").strip() == eval_grade_filter)
            and (
                not eval_section_filter
                or eval_section_filter in expand_exam_sections(exam.section)
            )
        ]
        history_server_filtered = True
    else:
        history_exams = list(exams)
        history_server_filtered = False

    if highlighted_draft_id is not None:
        draft_idx = next(
            (idx for idx, exam in enumerate(history_exams) if exam.pk == highlighted_draft_id),
            None,
        )
        if draft_idx is not None and draft_idx > 0:
            pinned_draft = history_exams.pop(draft_idx)
            history_exams.insert(0, pinned_draft)

    creator_sections_by_year = _creator_sections_by_year(
        academic_levels, sections_by_year
    )

    educator_direct_grade_url = ""
    scoped_grade_candidates = history_exams or exams
    for candidate_list in (scoped_grade_candidates, exams):
        first_pending_exam_sub = None
        first_any_exam_sub = None
        for ex in candidate_list:
            sub_match = first_sub_by_exam.get(ex.pk)
            if sub_match is None:
                continue
            if first_any_exam_sub is None:
                first_any_exam_sub = sub_match
            if sub_match.status == SubmissionStatus.SUBMITTED:
                first_pending_exam_sub = sub_match
                break
        chosen_sub = first_pending_exam_sub or first_any_exam_sub
        if chosen_sub is not None:
            educator_direct_grade_url = reverse(
                "assessments:submission_grade",
                args=[chosen_sub.exam_id, chosen_sub.pk],
            )
            break
    if not educator_direct_grade_url:
        educator_direct_grade_url = reverse("assessments:educator_grade_direct")

    stats_rows = _stats_rows(exams)
    raw_stats_exam_id = (request.GET.get("examen") or request.GET.get("exam") or "").strip()
    selected_stats_row = (
        next((row for row in stats_rows if str(row.get("exam_id")) == raw_stats_exam_id), None)
        if raw_stats_exam_id
        else None
    ) or (stats_rows[0] if stats_rows else None)

    return {
        "active_view": active_view,
        "active_subview": active_subview,
        "educator_direct_grade_url": educator_direct_grade_url,
        "highlighted_draft_id": highlighted_draft_id,
        "edit_exam": edit_exam,
        "edit_exam_data": edit_exam_data,
        "exams": exams,
        "trashed_exams": trashed_exams,
        "trashed_exam_count": len(trashed_exams),
        "trash_retention_days": TRASH_RETENTION_DAYS,
        "history_exams": history_exams,
        "history_server_filtered": history_server_filtered,
        "eval_grade_filter": eval_grade_filter,
        "eval_section_filter": eval_section_filter,
        "active_exams": active_exams,
        "active_exam": active_exams[0] if active_exams else None,
        "active_exam_grades": active_exam_grades,
        "active_exam_sections": active_exam_sections,
        "scheduled_exams": scheduled_exams,
        "draft_exams": draft_exams,
        "grading_exams": grading_exams,
        "directory": directory,
        "directory_groups": _group_directory(directory),
        "directory_json": directory,
        "academic_levels": academic_levels,
        "sections_by_year": sections_by_year,
        "creator_sections_by_year": creator_sections_by_year,
        "programming_by_grade": _programming_by_grade(
            directory, sections_by_year, exams=exams
        ),
        "section_count": sum(
            len(sections) for sections in sections_by_year.values()
        ),
        "grading_submissions": _grading_submissions(exams),
        "monitor_submissions": _dashboard_monitor_rows(exams),
        "monitor_submitted_count": sum(
            exam.submitted_count + exam.graded_count for exam in exams
        ),
        "monitor_api_url": reverse("assessments:educator_monitor_api"),
        "media_max_upload_bytes": get_media_max_upload_bytes(),
        "media_upload_chunk_bytes": int(
            getattr(settings, "MEDIA_UPLOAD_CHUNK_BYTES", 8 * 1024 * 1024)
        ),
        "available_subjects": available_subjects,
        "educator_subjects": assigned_subjects,
        "educator_subject_summary": educator_subject_summary,
        "educator_subjects_heading": educator_subjects_heading,
        "educator_subject_cards": educator_subject_cards,
        "home_summary_panels": home_summary_panels,
        "home_default_summary_filter": home_default_summary_filter,
        "home_default_summary_title": home_default_summary_title,
        "educator_grades_summary": educator_grades_summary,
        "educator_has_assigned_groups": bool(assigned_groups),
        "educator_assigned_groups": assigned_groups,
        "stats_rows": stats_rows,
        "selected_stats_row": selected_stats_row,
        "calendar_evaluations": calendar_evaluations,
        "calendar_weeks": _month_calendar(exams, today),
        "calendar_month": (
            f"{SPANISH_MONTHS[today.month - 1]} {today.year}"
        ),
        "calendar_year_month": today.strftime("%Y-%m"),
        "calendar_weekdays": SPANISH_WEEKDAYS,
        "exam_count": len(exams),
        "active_exam_count": len(active_exams),
        "scheduled_exam_count": len(scheduled_exams),
        "draft_exam_count": len(draft_exams),
        "grading_exam_count": len(grading_exams),
        "in_progress_count": sum(
            exam.in_progress_count for exam in exams
        ),
        "submitted_count": sum(exam.submission_count for exam in exams),
        "graded_count": sum(exam.graded_count for exam in exams),
        "submission_count": sum(exam.submission_count for exam in exams),
        "student_count": scoped_student_count,
        "total_student_count": Student.objects.filter(is_archived=False).count(),
        "today": today,
    }


@never_cache
@role_required(UserRole.EDUCATOR)
def educator_dashboard(request):
    from urllib.parse import urlencode

    raw_vista = (request.GET.get("vista") or "").strip().lower()
    raw_legacy_view = (request.GET.get("view") or "").strip().lower()
    raw_view = raw_vista or raw_legacy_view
    raw_subview = (request.GET.get("subvista") or request.GET.get("subview") or "").strip().lower()
    if raw_view in ("evaluations", "evaluaciones") and raw_subview in ("grading", "calificar"):
        params = {}
        grade_q = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
        section_q = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
        if grade_q and grade_q.upper() != "ALL":
            params["grado"] = grade_q
        if section_q and section_q.upper() != "ALL":
            params["seccion"] = section_q
        base_url = reverse("assessments:educator_grade_direct")
        return redirect(f"{base_url}?{urlencode(params)}" if params else base_url)
    spanish_vista_redirect_map = {
        "home": "inicio",
        "evaluations": "evaluaciones",
        "stats": "estadisticas",
        "creator": "creador",
    }
    if raw_vista in spanish_vista_redirect_map or raw_legacy_view == "stats":
        canonical_vista = spanish_vista_redirect_map.get(raw_vista) or "estadisticas"
        params = {"vista": canonical_vista}
        if raw_subview:
            params["subvista"] = "papelera" if raw_subview in ("trash", "papelera") else "monitoreo"
        exam_q = (request.GET.get("examen") or request.GET.get("exam") or "").strip()
        if exam_q:
            params["examen"] = exam_q
        edit_q = (request.GET.get("editar") or request.GET.get("edit") or "").strip()
        if edit_q:
            params["editar"] = edit_q
        draft_q = (request.GET.get("borrador") or request.GET.get("draft") or "").strip()
        if draft_q:
            params["borrador"] = draft_q
        grade_q = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
        if grade_q and grade_q.upper() != "ALL":
            params["grado"] = grade_q
        section_q = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
        if section_q and section_q.upper() != "ALL":
            params["seccion"] = section_q
        return redirect(f"{reverse('assessments:educator_dashboard')}?{urlencode(params)}")
    context = _educator_dashboard_context(request)
    return render(request, "educator/dashboard.html", context)


@role_required(UserRole.EDUCATOR)
def educator_evaluations(request):
    grade_filter = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
    section_filter = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
    if not (request.GET.get("completo") or request.GET.get("classic")):
        from urllib.parse import quote
        raw_subview = (request.GET.get("subvista") or request.GET.get("subview") or "monitoreo").strip().lower()
        subview = (
            "papelera"
            if raw_subview in ("trash", "papelera")
            else "monitoreo"
        )
        params = ["vista=evaluaciones", f"subvista={quote(subview)}"]
        if grade_filter:
            params.append(f"grado={quote(grade_filter)}")
        if section_filter:
            params.append(f"seccion={quote(section_filter)}")
        return redirect(f"{reverse('assessments:educator_dashboard')}?{'&'.join(params)}")
    expire_stale_trashed_exams()
    exams_query = _annotated_exams(
        Exam.objects.active().filter(creator=request.user)
    )
    if grade_filter:
        exams_query = exams_query.filter(grade=grade_filter)
    if section_filter:
        exams_query = exams_query.filter(_section_filter_q(section_filter))

    exams = list(exams_query.order_by("-created_at"))
    grade_options = academic_grade_choices()
    section_options = list(STANDARD_SECTIONS)
    context = {
        "exams": exams,
        "exam_count": len(exams),
        "now": timezone.now(),
        "grade_filter": grade_filter,
        "section_filter": section_filter,
        "grade_options": grade_options,
        "section_options": section_options,
        "in_progress_count": sum(
            exam.in_progress_count for exam in exams
        ),
        "submitted_count": sum(exam.submitted_count for exam in exams),
        "graded_count": sum(exam.graded_count for exam in exams),
    }
    return render(request, "educator/evaluations.html", context)


@role_required(UserRole.EDUCATOR)
def educator_stats(request):
    if not (request.GET.get("completo") or request.GET.get("classic")):
        from urllib.parse import quote
        exam_id = (request.GET.get("examen") or request.GET.get("exam") or "").strip()
        query = f"?vista=estadisticas&examen={quote(exam_id)}" if exam_id else "?vista=estadisticas"
        return redirect(f"{reverse('assessments:educator_dashboard')}{query}")

    expire_stale_trashed_exams()
    exams = list(
        _annotated_exams(
            Exam.objects.active().filter(creator=request.user)
        ).order_by("-created_at", "-pk")
    )
    exam_ids = [exam.pk for exam in exams]
    totals_by_exam = {}
    if exam_ids:
        for row in (
            Question.objects.filter(exam_id__in=exam_ids)
            .values("exam_id")
            .annotate(total=Sum("max_points"))
        ):
            totals_by_exam[row["exam_id"]] = row["total"] or Decimal("0.00")
    for exam in exams:
        pts = Decimal(str(totals_by_exam.get(exam.pk, Decimal("0.00")))).quantize(Decimal("0.01"))
        exam.total_points = pts
        exam.total_points_es = format_spanish_score(pts)
        exam.max_score_es = format_spanish_score(
            exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE
        )
    selected_exam = None
    exam_id = (request.GET.get("examen") or request.GET.get("exam") or "").strip()
    if exam_id:
        selected_exam = next(
            (exam for exam in exams if str(exam.pk) == exam_id),
            None,
        )
    if selected_exam is None and exams:
        selected_exam = exams[0]

    stats = None
    if selected_exam is not None:
        close_expired_submissions(exam=selected_exam)
        stats = _build_exam_stats_snapshot(selected_exam)

    context = {
        "exams": exams,
        "selected_exam": selected_exam,
        "stats": stats,
    }
    return render(request, "educator/stats.html", context)


@role_required(UserRole.EDUCATOR)
def exam_create(request):
    section_choices = _section_choices()
    assigned_groups = _educator_assigned_groups(request.user)
    assigned_subjects = _educator_subject_names(request.user)
    allowed_groups = (
        [(g.level, g.grade, g.section) for g in assigned_groups]
        if assigned_groups
        else None
    )
    raw_sections_by_grade = (
        _sections_by_year(groups=assigned_groups)
        if assigned_groups
        else _sections_by_year()
    )
    sections_by_grade = _creator_sections_by_year([], raw_sections_by_grade)
    initial = {}
    if request.GET.get("grado") or request.GET.get("grade"):
        initial["grade"] = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
    if request.GET.get("seccion") or request.GET.get("section"):
        initial["section"] = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
    exam_form = ExamForm(
        request.POST or None,
        initial=initial,
        allowed_subjects=assigned_subjects,
        allowed_groups=allowed_groups,
    )
    question_formset = QuestionFormSet(
        request.POST or None,
        prefix="questions",
        section_choices=section_choices,
    )
    question_error = ""

    if request.method == "POST":
        exam_is_valid = exam_form.is_valid()
        formset_is_valid = question_formset.is_valid()

        if exam_is_valid and formset_is_valid:
            questions = _questions_from_formset(question_formset)

            if not questions:
                question_error = "Agrega al menos una pregunta completa."
            else:
                try:
                    exam = create_exam(
                        creator=request.user,
                        title=exam_form.cleaned_data["title"],
                        subject=exam_form.cleaned_data["subject"],
                        grade=exam_form.cleaned_data["grade"],
                        section=exam_form.cleaned_data["section"],
                        start_window=exam_form.cleaned_data["start_window"],
                        end_window=exam_form.cleaned_data["end_window"],
                        duration_minutes=exam_form.cleaned_data[
                            "duration_minutes"
                        ],
                        max_score=exam_form.cleaned_data.get(
                            "max_score", DEFAULT_MAX_SCORE
                        ),
                        allow_late_submissions=exam_form.cleaned_data.get(
                            "allow_late_submissions", False
                        ),
                        questions=questions,
                    )
                except InvalidExam as exc:
                    question_error = str(exc)
                else:
                    messages.success(request, "Evaluación creada.")
                    return redirect("assessments:exam_detail", pk=exam.pk)

    if not (request.GET.get("completo") or request.GET.get("classic")):
        from urllib.parse import quote
        params = ["vista=creador"]
        param_pairs = (
            ("materia", ("materia", "subject")),
            ("grado", ("grado", "grade")),
            ("seccion", ("seccion", "section")),
            ("fecha", ("fecha", "date")),
        )
        for spanish_key, candidate_keys in param_pairs:
            val = next(
                ((request.GET.get(k) or "").strip() for k in candidate_keys if (request.GET.get(k) or "").strip()),
                "",
            )
            if val:
                params.append(f"{spanish_key}={quote(val)}")
        return redirect(f"{reverse('assessments:educator_dashboard')}?{'&'.join(params)}")

    context = {
        "exam": None,
        "exam_form": exam_form,
        "question_formset": question_formset,
        "question_error": question_error,
        "sections_by_grade": sections_by_grade,
    }
    return render(request, "educator/exam_form.html", context)


def _redirect_if_exam_trashed_for_educator(request, pk):
    if Exam.objects.in_trash().filter(pk=pk, creator=request.user).exists():
        messages.info(
            request,
            "Esta evaluación se encuentra en la papelera. Puedes restaurarla desde Evaluaciones.",
        )
        return redirect(
            f"{reverse('assessments:educator_dashboard')}?vista=evaluaciones&subvista=papelera"
        )
    return None


@role_required(UserRole.EDUCATOR)
def exam_edit(request, pk):
    exam = (
        Exam.objects.active()
        .select_related("creator")
        .filter(pk=pk, creator=request.user)
        .first()
    )
    if exam is None:
        trashed_redirect = _redirect_if_exam_trashed_for_educator(request, pk)
        if trashed_redirect is not None:
            return trashed_redirect
        raise Http404("No Exam matches the given query.")
    if exam.state != ExamState.DRAFT:
        messages.error(
            request,
            "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
        )
        return redirect("assessments:exam_detail", pk=exam.pk)
    if request.method == "GET" and not (request.GET.get("completo") or request.GET.get("classic")):
        context = _educator_dashboard_context(request, edit_exam=exam)
        return render(request, "educator/dashboard.html", context)
    section_choices = _section_choices(exam)
    assigned_groups = _educator_assigned_groups(request.user)
    assigned_subjects = _educator_assigned_subject_names(request.user)
    allowed_groups = (
        [(g.level, g.grade, g.section) for g in assigned_groups]
        if assigned_groups
        else None
    )
    raw_sections_by_grade = (
        _sections_by_year(groups=assigned_groups)
        if assigned_groups
        else _sections_by_year()
    )
    sections_by_grade = _creator_sections_by_year([], raw_sections_by_grade)
    initial = [
        _question_initial(question)
        for question in exam.questions.order_by("order_index", "pk")
    ]
    exam_form = ExamForm(
        request.POST or None,
        instance=exam,
        allowed_subjects=assigned_subjects,
        allowed_groups=allowed_groups,
    )
    question_formset = QuestionFormSet(
        request.POST or None,
        prefix="questions",
        initial=initial,
        section_choices=section_choices,
    )
    question_error = ""

    if request.method == "POST":
        exam_is_valid = exam_form.is_valid()
        formset_is_valid = question_formset.is_valid()
        if exam_is_valid and formset_is_valid:
            has_submissions = exam.submissions.filter(is_test=False).exists()
            questions = (
                None
                if has_submissions
                else _questions_from_formset(question_formset)
            )
            try:
                update_exam(
                    exam=exam,
                    educator=request.user,
                    title=exam_form.cleaned_data["title"],
                    subject=exam_form.cleaned_data["subject"],
                    grade=exam_form.cleaned_data["grade"],
                    section=exam_form.cleaned_data["section"],
                    start_window=exam_form.cleaned_data["start_window"],
                    end_window=exam_form.cleaned_data["end_window"],
                    duration_minutes=exam_form.cleaned_data["duration_minutes"],
                    max_score=exam_form.cleaned_data.get(
                        "max_score", exam.max_score or DEFAULT_MAX_SCORE
                    ),
                    allow_late_submissions=exam_form.cleaned_data.get(
                        "allow_late_submissions", False
                    ),
                    questions=questions,
                )
            except (InvalidExam, OperationNotAllowed) as exc:
                question_error = str(exc)
            else:
                if has_submissions and any(
                    form.has_changed() for form in question_formset.forms
                ):
                    messages.warning(
                        request,
                        "Las preguntas no se modificaron porque la evaluación "
                        "ya tiene entregas.",
                    )
                messages.success(request, "Evaluación actualizada.")
                return redirect("assessments:exam_detail", pk=exam.pk)

    context = {
        "exam": exam,
        "exam_form": exam_form,
        "question_formset": question_formset,
        "question_error": question_error,
        "sections_by_grade": sections_by_grade,
    }
    return render(request, "educator/exam_form.html", context)


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_delete(request, pk):
    from urllib.parse import urlencode

    exam = Exam.objects.filter(pk=pk, creator=request.user).first()
    if exam is None:
        raise Http404("No Exam matches the given query.")
    title = exam.title
    if exam.deleted_at is not None:
        messages.info(
            request,
            f"La evaluación «{title}» ya se encontraba en la papelera.",
        )
    else:
        try:
            delete_exam(exam=exam, educator=request.user)
        except OperationNotAllowed as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"Evaluación «{title}» movida a la papelera. Podrás restaurarla durante los próximos {TRASH_RETENTION_DAYS} días.",
            )
    params = {"vista": "evaluaciones", "subvista": "monitoreo"}
    grade_filter = (request.POST.get("grado") or request.POST.get("grade") or "").strip()
    section_filter = (request.POST.get("seccion") or request.POST.get("section") or "").strip()
    if grade_filter and grade_filter.upper() != "ALL":
        params["grado"] = grade_filter
    if section_filter and section_filter.upper() != "ALL":
        params["seccion"] = section_filter
    return redirect(f"{reverse('assessments:educator_dashboard')}?{urlencode(params)}")


def _trash_redirect_url(request):
    from urllib.parse import urlencode

    params = {"vista": "evaluaciones", "subvista": "papelera"}
    grade_filter = (request.POST.get("grado") or request.POST.get("grade") or "").strip()
    section_filter = (request.POST.get("seccion") or request.POST.get("section") or "").strip()
    if grade_filter and grade_filter.upper() != "ALL":
        params["grado"] = grade_filter
    if section_filter and section_filter.upper() != "ALL":
        params["seccion"] = section_filter
    return f"{reverse('assessments:educator_dashboard')}?{urlencode(params)}"


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_restore(request, pk):
    expire_stale_trashed_exams()
    exam = get_object_or_404(Exam, pk=pk, creator=request.user)
    try:
        restored = restore_exam(exam=exam, educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"Evaluación «{restored.title}» restaurada correctamente desde la papelera.",
        )
    return redirect(_trash_redirect_url(request))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_trash_restore_all(request):
    expire_stale_trashed_exams()
    try:
        restored_count = restore_all_exam_trash(educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        if restored_count > 0:
            messages.success(
                request,
                f"Se restauraron {restored_count} elemento"
                f"{'s' if restored_count != 1 else ''} de la papelera correctamente.",
            )
        else:
            messages.info(request, "La papelera ya se encontraba vacía.")
    return redirect(_trash_redirect_url(request))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_trash_purge(request, pk):
    expire_stale_trashed_exams()
    exam = get_object_or_404(Exam, pk=pk, creator=request.user)
    if exam.purged_at is not None:
        messages.info(
            request,
            f"La evaluación «{exam.title}» ya había sido borrada de la papelera.",
        )
        return redirect(_trash_redirect_url(request))
    try:
        purged = purge_trashed_exam(exam=exam, educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"Evaluación «{purged.title}» borrada definitivamente de la papelera "
            "(su registro histórico permanece en la base de datos para auditoría).",
        )
    return redirect(_trash_redirect_url(request))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_trash_empty(request):
    expire_stale_trashed_exams()
    try:
        emptied_count = empty_exam_trash(educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        if emptied_count > 0:
            messages.success(
                request,
                f"Papelera vaciada correctamente. Se retiraron {emptied_count} "
                f"elemento{'s' if emptied_count != 1 else ''} de la vista "
                "(los registros históricos permanecen en la base de datos para auditoría).",
            )
        else:
            messages.info(request, "La papelera ya se encontraba vacía.")
    return redirect(_trash_redirect_url(request))


def _api_moment(value):
    if value in (None, ""):
        return None
    text = str(value).strip()
    parsed = parse_datetime(text)
    if parsed is not None:
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(
                parsed, timezone.get_current_timezone()
            )
        return parsed
    parsed_date = parse_date(text)
    if parsed_date is not None:
        return timezone.make_aware(
            datetime.combine(parsed_date, time.min),
            timezone.get_current_timezone(),
        )
    return None


def _api_exam_window(data):
    start_raw = (
        data.get("start_window") or data.get("start") or data.get("date")
    )
    end_raw = data.get("end_window") or data.get("end")
    start = _api_moment(start_raw) or timezone.now()
    end = _api_moment(end_raw)
    date_only = (
        isinstance(start_raw, str)
        and parse_date(start_raw.strip()) is not None
        and parse_datetime(start_raw.strip()) is None
    )
    if end is None:
        end = start + timezone.timedelta(days=1 if date_only else 7)
    if end <= start:
        end = start + timezone.timedelta(days=1)
    return start, end


def _api_choice_payload(question):
    raw_options = question.get("options") or question.get("choices") or []
    options = []
    flagged_index = None
    for raw_option in raw_options:
        if isinstance(raw_option, dict):
            text = (
                raw_option.get("text")
                or raw_option.get("label")
                or raw_option.get("value")
                or ""
            )
            if (
                raw_option.get("correct")
                or raw_option.get("is_correct")
                or raw_option.get("isCorrect")
            ):
                flagged_index = len(options)
        else:
            text = raw_option
        options.append(str(text).strip())

    if len(options) < 2:
        options = [option for option in options if option] or [
            "Opción A",
            "Opción B",
        ]
    if len(options) < 2:
        options = ["Opción A", "Opción B"]

    correct = question.get(
        "correct_index",
        question.get("correctIndex"),
    )
    if correct is None:
        correct = question.get(
            "correct",
            question.get("correct_answer", question.get("answer")),
        )
    if isinstance(correct, list):
        correct = correct[0] if correct else None

    key = None
    if flagged_index is not None and 0 <= flagged_index < len(options):
        key = option_letter(flagged_index)
    if key is None and correct is not None:
        if isinstance(correct, bool):
            key = option_letter(0)
        elif isinstance(correct, (int, float)):
            index = int(correct)
            if 0 <= index < len(options):
                key = option_letter(index)
        else:
            text = str(correct).strip()
            if text.isdigit():
                index = int(text)
                if 0 <= index < len(options):
                    key = option_letter(index)
            elif len(text) == 1 and text.upper().isalpha():
                index = ord(text.upper()) - ord("A")
                if 0 <= index < len(options):
                    key = text.upper()
            else:
                for index, option in enumerate(options):
                    if option.lower() == text.lower():
                        key = option_letter(index)
                        break
    if key is None:
        key = "A"
    return build_choice_payload(options, key)


def _api_truth_value(question):
    raw_value = question.get(
        "is_true",
        question.get("answer", question.get("correct", True)),
    )
    if isinstance(raw_value, str):
        return (
            "true"
            if raw_value.strip().lower()
            in {"true", "verdadero", "v", "1", "si", "sí"}
            else "false"
        )
    return "true" if raw_value else "false"


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_deploy(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    try:
        exam = deploy_exam(exam=exam, educator=request.user)
    except InvalidExam as exc:
        messages.warning(
            request,
            f"La evaluación se guardó como borrador y no se publicó: {exc}",
        )
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        sections_text = display_exam_sections(exam.section)
        roster_total = exam.roster_entries.count()
        section_note = (
            f" Nómina actualizada para {exam.grade} ({sections_text}): {roster_total} estudiante{'s' if roster_total != 1 else ''}."
            if sections_text
            else ""
        )
        messages.success(
            request,
            f"Evaluación publicada. El enlace ya está disponible para los estudiantes.{section_note}",
        )
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_close(request, pk):
    is_ajax = (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("Accept") or "")
    )
    exam = Exam.objects.active().filter(pk=pk, creator=request.user).first()
    if exam is None:
        if not is_ajax:
            trashed_redirect = _redirect_if_exam_trashed_for_educator(request, pk)
            if trashed_redirect is not None:
                return trashed_redirect
        raise Http404("No Exam matches the given query.")
    try:
        exam, closed_count = close_exam(exam=exam, educator=request.user)
    except OperationNotAllowed as exc:
        if is_ajax:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)
        messages.error(request, str(exc))
    else:
        success_msg = (
            f"Evaluación cerrada. {closed_count} intento"
            f"{'s' if closed_count != 1 else ''} en curso enviado"
            f"{'s' if closed_count != 1 else ''}."
        )
        if is_ajax:
            return JsonResponse(
                {
                    "ok": True,
                    "closed_count": closed_count,
                    "state": exam.state,
                    "message": success_msg,
                }
            )
        messages.success(request, success_msg)
    return redirect("assessments:exam_detail", pk=exam.pk)


_API_QUESTION_TYPES = {
    "simple": QuestionType.MULTIPLE_CHOICE,
    "multiple": QuestionType.MULTIPLE_CHOICE,
    "truefalse": QuestionType.TRUE_FALSE,
    "short": QuestionType.SHORT_ANSWER,
    "fill": QuestionType.SHORT_ANSWER,
    "dragdrop": QuestionType.ESSAY,
    "matching": QuestionType.ESSAY,
    "multimedia": QuestionType.ESSAY,
}

_API_MEDIA_TYPES = {
    "imagen": MediaType.IMAGE,
    "image": MediaType.IMAGE,
    "audio": MediaType.AUDIO,
    "video": MediaType.VIDEO,
    "links": MediaType.DOCUMENT,
    "link": MediaType.DOCUMENT,
    "document": MediaType.DOCUMENT,
    "drive": MediaType.DRIVE,
}


def _api_option_rows(raw_options):
    rows = []
    for raw_option in raw_options or []:
        if isinstance(raw_option, dict):
            text = (
                raw_option.get("text")
                or raw_option.get("label")
                or raw_option.get("value")
                or ""
            )
            correct = bool(
                raw_option.get("correct")
                or raw_option.get("is_correct")
                or raw_option.get("isCorrect")
            )
        else:
            text = raw_option
            correct = False
        text = str(text).strip()
        if text:
            rows.append({"text": text, "correct": correct})
    return rows


def _api_pair_rows(raw_pairs):
    pairs = []
    for raw_pair in raw_pairs or []:
        if not isinstance(raw_pair, dict):
            continue
        left = str(raw_pair.get("left") or raw_pair.get("prompt") or "").strip()
        right = str(raw_pair.get("right") or raw_pair.get("answer") or "").strip()
        if left or right:
            pairs.append({"left": left, "right": right})
    return pairs


def _extract_local_media_file_path(url, explicit_file_path=""):
    raw_fp = unquote(str(explicit_file_path or "")).strip().replace("\\", "/").lstrip("/")
    if raw_fp.startswith("media/"):
        raw_fp = raw_fp[6:].lstrip("/")
    if raw_fp:
        return raw_fp
    raw_url = str(url or "").strip()
    if not raw_url:
        return ""
    media_slug = str(getattr(settings, "MEDIA_URL", "/media/")).strip("/")
    media_prefix = f"/{media_slug}/"
    parsed = urlparse(raw_url)
    path_part = unquote(parsed.path if parsed.scheme else raw_url).replace("\\", "/")
    normalized_path = "/" + path_part.lstrip("/")
    if normalized_path.startswith(media_prefix):
        rel = normalized_path[len(media_prefix):].lstrip("/")
        if rel.startswith("exam-media/"):
            return rel
    elif path_part.lstrip("/").startswith("exam-media/"):
        return path_part.lstrip("/")
    return ""


_MEDIA_MIME_FALLBACKS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
}

_RANGE_HEADER_RE = re.compile(r"bytes=(\d*)-(\d*)$")
_RANGE_STREAM_THRESHOLD_BYTES = 4 * 1024 * 1024


def _iter_file_range(full_path, start, length, chunk_size=262144):
    remaining = length
    with full_path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@xframe_options_sameorigin
def serve_media_file(request, path):
    """Serve uploaded files from MEDIA_ROOT reliably in both DEBUG and non-DEBUG modes with streaming HTTP Range support."""
    if request.method not in ("GET", "HEAD"):
        return HttpResponse(status=405)
    rel_path = unquote(str(path or "")).replace("\\", "/").lstrip("/")
    if not rel_path or rel_path == ".chunks" or rel_path.startswith(".chunks/"):
        raise Http404("Archivo multimedia no encontrado.")
    try:
        full_path = Path(safe_join(str(settings.MEDIA_ROOT), rel_path))
    except (SuspiciousFileOperation, ValueError):
        raise Http404("Ruta de archivo no válida.")
    if not full_path.is_file() and rel_path.startswith("exam-media/"):
        bundled_dir = Path(settings.BASE_DIR) / "assessments" / "fixtures" / "sample_assets"
        candidate_name = Path(rel_path).name
        if candidate_name and "/" not in candidate_name and "\\" not in candidate_name:
            try:
                bundled_candidate = Path(safe_join(str(bundled_dir), candidate_name))
                if bundled_candidate.is_file():
                    full_path = bundled_candidate
            except (SuspiciousFileOperation, ValueError):
                pass
    if not full_path.is_file():
        raise Http404("Archivo multimedia no encontrado.")

    ext = full_path.suffix.lower()
    content_type = _MEDIA_MIME_FALLBACKS.get(ext)
    if not content_type:
        content_type, _ = mimetypes.guess_type(str(full_path))
    if not content_type:
        content_type = "application/octet-stream"

    file_size = full_path.stat().st_size
    range_header = (request.META.get("HTTP_RANGE") or "").strip()
    if range_header:
        match = _RANGE_HEADER_RE.match(range_header)
        if match and file_size > 0:
            raw_start, raw_end = match.group(1), match.group(2)
            if raw_start == "" and raw_end == "":
                start, end = 0, file_size - 1
            elif raw_start == "":
                suffix_len = int(raw_end)
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                start = int(raw_start)
                end = int(raw_end) if raw_end else file_size - 1
            if start >= file_size or start > end:
                resp = HttpResponse(status=416)
                resp["Content-Range"] = f"bytes */{file_size}"
                return resp
            end = min(end, file_size - 1)
            length = end - start + 1
            if request.method == "HEAD":
                resp = HttpResponse(status=206, content_type=content_type)
            elif length > _RANGE_STREAM_THRESHOLD_BYTES:
                resp = StreamingHttpResponse(
                    _iter_file_range(full_path, start, length),
                    status=206,
                    content_type=content_type,
                )
            else:
                with full_path.open("rb") as fh:
                    fh.seek(start)
                    data = fh.read(length)
                resp = HttpResponse(data, status=206, content_type=content_type)
            resp["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            resp["Content-Length"] = str(length)
            resp["Accept-Ranges"] = "bytes"
            resp["Cache-Control"] = "public, max-age=86400"
            resp["Cross-Origin-Resource-Policy"] = "same-origin"
            resp["X-Frame-Options"] = "SAMEORIGIN"
            resp["Content-Disposition"] = "inline"
            return resp

    if request.method == "HEAD":
        resp = HttpResponse(status=200, content_type=content_type)
        resp["Content-Length"] = str(file_size)
    else:
        resp = FileResponse(full_path.open("rb"), content_type=content_type)
        resp["Content-Length"] = str(file_size)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "public, max-age=86400"
    resp["Cross-Origin-Resource-Policy"] = "same-origin"
    resp["X-Frame-Options"] = "SAMEORIGIN"
    resp["Content-Disposition"] = "inline"
    return resp


def _api_media_spec(raw_media):
    if not isinstance(raw_media, dict):
        return None
    kind = str(
        raw_media.get("kind") or raw_media.get("type") or ""
    ).strip().lower()
    url = str(raw_media.get("url") or raw_media.get("link") or "").strip()
    file_path = _extract_local_media_file_path(
        url,
        raw_media.get("file_path") or raw_media.get("filePath") or "",
    )
    title = str(raw_media.get("title") or raw_media.get("name") or "").strip()
    if not url and not file_path:
        return None
    target_path = file_path or (urlparse(url).path if url else "")
    ext = Path(unquote(target_path or "")).suffix.lower()
    if ext in {".gif", ".jpeg", ".jpg", ".jfif", ".png", ".webp", ".bmp"}:
        media_type = MediaType.IMAGE
    elif ext in {".mp3", ".wav", ".ogg", ".m4a", ".aac"}:
        media_type = MediaType.AUDIO
    elif ext in {".mp4", ".webm", ".mov"}:
        media_type = MediaType.VIDEO
    elif ext in {".pdf", ".txt"}:
        media_type = MediaType.DOCUMENT
    else:
        media_type = _API_MEDIA_TYPES.get(kind, MediaType.DOCUMENT)
    return {
        "media_type": media_type,
        "title": title[:200],
        "url": "" if file_path else url[:1000],
        "file_path": file_path,
    }


def _detect_upload_media_kind(extension, content_type):
    ext = (extension or "").lower()
    ct = (content_type or "").lower()
    if ext in {".gif", ".jpeg", ".jpg", ".jfif", ".png", ".webp", ".bmp"} or ct.startswith("image/"):
        return "imagen"
    if ext in {".mp3", ".wav", ".ogg", ".m4a", ".aac"} or ct.startswith("audio/"):
        return "audio"
    if ext in {".mp4", ".webm", ".mov"} or ct.startswith("video/"):
        return "video"
    return "document"


_UPLOAD_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def _validate_media_upload_meta(filename, size, content_type):
    extension = Path(filename or "").suffix.lower()
    if extension not in MEDIA_ALLOWED_EXTENSIONS:
        return (
            None,
            None,
            "Tipo de archivo no permitido. Usa imágenes (JPG, JPEG, PNG, GIF, WEBP, BMP), "
            "audio (MP3, WAV, OGG, M4A, AAC), video (MP4, WEBM, MOV), PDF o TXT.",
        )
    try:
        numeric_size = int(size)
    except (TypeError, ValueError):
        return None, None, "El tamaño del archivo no es válido."
    if numeric_size <= 0:
        return None, None, "El archivo está vacío."
    max_bytes = get_media_max_upload_bytes()
    if max_bytes > 0 and numeric_size > max_bytes:
        return (
            None,
            None,
            f"El archivo no puede superar los {format_upload_size_limit(max_bytes)}.",
        )
    norm_ct = (content_type or "").split(";")[0].strip().lower()
    if norm_ct in MEDIA_DISALLOWED_CONTENT_TYPES:
        return (
            None,
            None,
            "El tipo de contenido del archivo no está permitido.",
        )
    return extension, norm_ct, None


def _media_upload_rel_target(filename, extension):
    raw_stem = Path(filename or "recurso").stem
    safe_stem = slugify(raw_stem)[:60] or "recurso"
    now = timezone.localtime(timezone.now())
    rel_target = f"exam-media/{now:%Y/%m}/{safe_stem}-{uuid.uuid4().hex[:8]}{extension}"
    return raw_stem, rel_target


def _chunk_root_dir():
    root = Path(settings.MEDIA_ROOT) / ".chunks"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _prune_stale_chunk_dirs(max_age_seconds=86400):
    try:
        root = _chunk_root_dir()
        cutoff = timezone.now().timestamp() - max_age_seconds
        for entry in root.iterdir():
            if entry.is_dir():
                try:
                    if entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry, ignore_errors=True)
                except OSError:
                    continue
    except OSError:
        return


def _resolve_chunk_session_dir(upload_id):
    clean_id = str(upload_id or "").strip().lower()
    if not _UPLOAD_ID_RE.match(clean_id):
        return None, None
    session_dir = _chunk_root_dir() / clean_id
    meta_path = session_dir / "meta.json"
    if not session_dir.is_dir() or not meta_path.is_file():
        return None, None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    return session_dir, meta


@role_required(UserRole.EDUCATOR)
@require_POST
def media_upload_api(request):
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return JsonResponse(
            {"ok": False, "error": "Selecciona o arrastra un archivo multimedia válido."},
            status=400,
        )

    extension, content_type, error = _validate_media_upload_meta(
        uploaded.name,
        uploaded.size,
        getattr(uploaded, "content_type", ""),
    )
    if error:
        return JsonResponse({"ok": False, "error": error}, status=400)

    raw_stem, rel_target = _media_upload_rel_target(uploaded.name, extension)
    saved_path = default_storage.save(rel_target, uploaded)
    media_url = default_storage.url(saved_path)
    kind = _detect_upload_media_kind(extension, content_type)
    return JsonResponse(
        {
            "ok": True,
            "url": media_url,
            "file_path": saved_path,
            "title": raw_stem[:200],
            "filename": uploaded.name,
            "kind": kind,
            "size": uploaded.size,
        }
    )


@role_required(UserRole.EDUCATOR)
@require_POST
def media_upload_chunk_api(request):
    """Streaming chunked upload endpoint supporting >1 GB multimedia files without RAM blowups or proxy timeouts."""
    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            return JsonResponse({"ok": False, "error": "Solicitud JSON inválida."}, status=400)
        action = str(payload.get("action") or "").strip().lower()
    else:
        payload = request.POST
        action = str(payload.get("action") or "chunk").strip().lower()

    chunk_size = int(getattr(settings, "MEDIA_UPLOAD_CHUNK_BYTES", 8 * 1024 * 1024))
    max_bytes = get_media_max_upload_bytes()

    if action == "init":
        _prune_stale_chunk_dirs()
        filename = str(payload.get("filename") or "").strip()
        raw_size = payload.get("size")
        raw_ct = str(payload.get("content_type") or "").strip()
        try:
            total_chunks = int(payload.get("total_chunks") or 0)
        except (TypeError, ValueError):
            total_chunks = 0
        extension, norm_ct, error = _validate_media_upload_meta(filename, raw_size, raw_ct)
        if error:
            return JsonResponse({"ok": False, "error": error}, status=400)
        if total_chunks <= 0 or total_chunks > 10000:
            return JsonResponse(
                {"ok": False, "error": "Número de fragmentos inválido."},
                status=400,
            )

        upload_id = uuid.uuid4().hex
        session_dir = _chunk_root_dir() / upload_id
        session_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            "upload_id": upload_id,
            "user_id": request.user.pk,
            "filename": filename,
            "extension": extension,
            "content_type": norm_ct,
            "size": int(raw_size),
            "total_chunks": total_chunks,
            "chunk_size": chunk_size,
        }
        (session_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
        return JsonResponse(
            {
                "ok": True,
                "upload_id": upload_id,
                "chunk_size": chunk_size,
                "max_bytes": max_bytes,
            }
        )

    upload_id = str(payload.get("upload_id") or "").strip()
    session_dir, meta = _resolve_chunk_session_dir(upload_id)
    if session_dir is None or meta is None or meta.get("user_id") != request.user.pk:
        return JsonResponse(
            {"ok": False, "error": "Sesión de carga no encontrada o expirada."},
            status=404,
        )

    if action == "abort":
        shutil.rmtree(session_dir, ignore_errors=True)
        return JsonResponse({"ok": True, "aborted": True})

    if action == "chunk":
        try:
            chunk_index = int(payload.get("chunk_index"))
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Índice de fragmento inválido."}, status=400)
        total_chunks = int(meta.get("total_chunks") or 0)
        if chunk_index < 0 or chunk_index >= total_chunks:
            return JsonResponse({"ok": False, "error": "Índice de fragmento fuera de rango."}, status=400)
        chunk_file = request.FILES.get("chunk")
        if chunk_file is None:
            return JsonResponse({"ok": False, "error": "Fragmento de archivo faltante."}, status=400)

        part_path = session_dir / f"part_{chunk_index:06d}"
        part_tmp = session_dir / f"part_{chunk_index:06d}.tmp"
        written = 0
        try:
            with part_tmp.open("wb") as out_fh:
                for buf in chunk_file.chunks(chunk_size=262144):
                    written += len(buf)
                    if max_bytes > 0 and written > max_bytes:
                        out_fh.close()
                        shutil.rmtree(session_dir, ignore_errors=True)
                        return JsonResponse(
                            {
                                "ok": False,
                                "error": f"El archivo no puede superar los {format_upload_size_limit(max_bytes)}.",
                            },
                            status=400,
                        )
                    out_fh.write(buf)
            part_tmp.replace(part_path)
        except OSError:
            part_tmp.unlink(missing_ok=True)
            raise
        return JsonResponse(
            {
                "ok": True,
                "upload_id": upload_id,
                "chunk_index": chunk_index,
                "received_bytes": written,
            }
        )

    if action == "complete":
        total_chunks = int(meta.get("total_chunks") or 0)
        parts = [session_dir / f"part_{idx:06d}" for idx in range(total_chunks)]
        missing = [idx for idx, p in enumerate(parts) if not p.is_file()]
        if missing:
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"Faltan fragmentos por subir ({len(missing)} pendiente(s)).",
                },
                status=400,
            )

        total_size = sum(p.stat().st_size for p in parts)
        if total_size <= 0:
            shutil.rmtree(session_dir, ignore_errors=True)
            return JsonResponse({"ok": False, "error": "El archivo ensamblado está vacío."}, status=400)
        if max_bytes > 0 and total_size > max_bytes:
            shutil.rmtree(session_dir, ignore_errors=True)
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"El archivo no puede superar los {format_upload_size_limit(max_bytes)}.",
                },
                status=400,
            )

        filename = meta.get("filename") or "recurso"
        extension = meta.get("extension") or Path(filename).suffix.lower()
        content_type = meta.get("content_type") or ""
        raw_stem, rel_target = _media_upload_rel_target(filename, extension)

        assembled_tmp = session_dir / "assembled.tmp"
        try:
            with assembled_tmp.open("wb") as out_fh:
                for part in parts:
                    with part.open("rb") as in_fh:
                        shutil.copyfileobj(in_fh, out_fh, length=1024 * 1024)

            if isinstance(default_storage, FileSystemStorage):
                saved_path = default_storage.get_available_name(rel_target)
                final_abs = Path(safe_join(str(default_storage.location), saved_path))
                final_abs.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(assembled_tmp), str(final_abs))
            else:
                with assembled_tmp.open("rb") as fh:
                    saved_path = default_storage.save(rel_target, fh)
        finally:
            shutil.rmtree(session_dir, ignore_errors=True)

        media_url = default_storage.url(saved_path)
        kind = _detect_upload_media_kind(extension, content_type)
        return JsonResponse(
            {
                "ok": True,
                "url": media_url,
                "file_path": saved_path,
                "title": raw_stem[:200],
                "filename": filename,
                "kind": kind,
                "size": total_size,
            }
        )

    return JsonResponse({"ok": False, "error": "Acción de carga no reconocida."}, status=400)


def _api_question_payload(question, *, strict_points=False):
    ui_type = str(question.get("type") or "short").strip().lower()
    question_type = _API_QUESTION_TYPES.get(ui_type, QuestionType.SHORT_ANSWER)
    prompt = str(
        question.get("prompt") if question.get("prompt") is not None else (question.get("title") or "")
    ).strip()
    raw_points = question.get("points", question.get("max_points"))
    if raw_points is None and not strict_points:
        raw_points = 4
    raw_draft_points = None
    try:
        points = Decimal(str(raw_points).strip().replace(",", "."))
        raw_draft_points = points.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        if strict_points:
            raise InvalidExam(
                "Cada pregunta debe tener una puntuación mínima de 0,50 puntos (no se permiten preguntas de 0 puntos)."
            ) from exc
        points = Decimal("1.00")
    if points < MIN_QUESTION_POINTS:
        if strict_points:
            raise InvalidExam(
                "Cada pregunta debe tener una puntuación mínima de 0,50 puntos (no se permiten preguntas de 0 puntos)."
            )
        if raw_draft_points is not None and raw_draft_points < Decimal("0.00"):
            raw_draft_points = Decimal("0.00")
        elif raw_draft_points is not None and raw_draft_points > Decimal("0.00"):
            raw_draft_points = snap_to_half_point(
                raw_draft_points,
                min_value=MIN_QUESTION_POINTS,
                max_value=MAX_QUESTION_WEIGHT,
            )
        points = Decimal("1.00")
    if points > MAX_QUESTION_WEIGHT:
        if strict_points:
            raise InvalidExam(
                f"La puntuación de cada pregunta no puede superar {format_spanish_score(MAX_QUESTION_WEIGHT)} puntos."
            )
        points = MAX_QUESTION_WEIGHT
        if raw_draft_points is not None and raw_draft_points > MAX_QUESTION_WEIGHT:
            raw_draft_points = MAX_QUESTION_WEIGHT
    if not is_valid_half_point(points):
        if strict_points:
            raise InvalidExam(HALF_STEP_POINTS_ERROR)
        points = snap_to_half_point(
            points,
            min_value=MIN_QUESTION_POINTS,
            max_value=MAX_QUESTION_WEIGHT,
        )
        if raw_draft_points is not None and raw_draft_points > Decimal("0.00"):
            raw_draft_points = points

    if question_type == QuestionType.MULTIPLE_CHOICE:
        payload = _api_choice_payload(question)
        if ui_type == "multiple":
            correct_keys = [
                option_letter(index)
                for index, option in enumerate(
                    _api_option_rows(
                        question.get("options") or question.get("choices")
                    )
                )
                if option["correct"]
            ]
            if correct_keys:
                payload["correct_keys"] = correct_keys
                payload["answer"] = correct_keys[0]
    elif question_type == QuestionType.TRUE_FALSE:
        payload = {"answer": _api_truth_value(question)}
    else:
        answer = question.get(
            "correct_answer", question.get("answer", "")
        )
        if isinstance(answer, list):
            answer = answer[0] if answer else ""
        payload = {
            "answer": "" if answer is None else str(answer),
            "ui_type": ui_type,
        }
        options = _api_option_rows(
            question.get("options") or question.get("choices")
        )
        if options:
            payload["options"] = options
        pairs = _api_pair_rows(question.get("pairs"))
        if pairs:
            payload["pairs"] = pairs

    payload["ui_type"] = ui_type
    if question.get("points_manual") is not None:
        payload["points_manual"] = bool(question.get("points_manual"))
    if not strict_points and raw_draft_points is not None:
        payload["draft_points"] = f"{raw_draft_points:.2f}"
    else:
        payload.pop("draft_points", None)

    return {
        "question_type": question_type,
        "prompt_content": prompt,
        "max_points": points,
        "correct_answer_payload": payload,
    }


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_save_api(request):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "JSON inválido"}, status=400)

    autosave = bool(data.get("autosave", False))
    want_publish = bool(data.get("publish", False)) and not autosave
    draft_token = normalize_draft_token(data.get("draft_token"))

    exam_id = data.get("exam_id")
    existing_exam = None
    if exam_id not in (None, ""):
        try:
            existing_exam = Exam.objects.active().get(pk=int(exam_id), creator=request.user)
        except (TypeError, ValueError, Exam.DoesNotExist):
            return JsonResponse(
                {"ok": False, "error": "No se encontró la evaluación para editar."},
                status=404,
            )
        if existing_exam.state != ExamState.DRAFT:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                    "code": "EXAM_PUBLISHED_LOCKED",
                },
                status=403,
            )
    elif draft_token:
        token_match = Exam.objects.filter(
            creator=request.user, draft_token=draft_token
        ).first()
        if token_match is not None:
            if token_match.deleted_at is not None:
                return JsonResponse(
                    {"ok": False, "error": "No se encontró la evaluación para editar."},
                    status=404,
                )
            if token_match.state != ExamState.DRAFT:
                return JsonResponse(
                    {
                        "ok": False,
                        "error": "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                        "code": "EXAM_PUBLISHED_LOCKED",
                    },
                    status=403,
                )
            existing_exam = token_match

    title = (data.get("title") or "").strip()
    subject = (data.get("subject") or "").strip()
    grade = (data.get("grade") or "").strip()
    raw_section_input = data.get("sections_selected") or data.get("section") or ""
    assigned_groups = _educator_assigned_groups(request.user)
    valid_grades = choice_values(academic_grade_choices())
    sections_map = academic_sections_by_grade()
    catalog_sections_for_grade = list(
        dict.fromkeys(list(STANDARD_SECTIONS) + list(sections_map.get(grade, [])))
    )
    expanded_sections = expand_exam_sections(
        raw_section_input,
        available_sections=catalog_sections_for_grade,
    )
    section = format_exam_sections(
        expanded_sections,
        available_sections=catalog_sections_for_grade,
    )

    if autosave:
        fallback_title = (
            UNNAMED_DRAFT_TITLE
            if data.get("use_unnamed_title")
            else generate_temporary_draft_title()
        )
        title = sanitize_exam_title(title) or fallback_title
        if not subject:
            avail_subj = _educator_subject_names(request.user)
            subject = avail_subj[0] if avail_subj else ""
        if assigned_groups:
            assigned_grades = {g.grade for g in assigned_groups if g.grade}
            allowed_pairs = [(g.grade, g.section) for g in assigned_groups]
            if (
                grade not in assigned_grades
                or not expanded_sections
                or any(s not in catalog_sections_for_grade for s in expanded_sections)
            ):
                grade, section = allowed_pairs[0]
        elif (
            grade not in valid_grades
            or not expanded_sections
            or any(s not in catalog_sections_for_grade for s in expanded_sections)
        ):
            grade = ""
            section = ""
    else:
        if not title:
            return JsonResponse(
                {"ok": False, "error": "El título es obligatorio."},
                status=400,
            )
        if not is_valid_exam_title(title):
            return JsonResponse(
                {"ok": False, "error": EXAM_TITLE_INVALID_ERROR},
                status=400,
            )
        if not subject:
            return JsonResponse(
                {"ok": False, "error": "Selecciona una materia."},
                status=400,
            )
        if (
            grade not in valid_grades
            or not expanded_sections
            or any(s not in catalog_sections_for_grade for s in expanded_sections)
        ):
            return JsonResponse(
                {"ok": False, "error": "Grado o sección fuera del catálogo."},
                status=400,
            )
        if assigned_groups:
            assigned_grades = {
                group.grade for group in assigned_groups if group.grade
            }
            allowed_sections = set(STANDARD_SECTIONS) | {
                group.section
                for group in assigned_groups
                if group.grade == grade and group.section
            }
            if grade not in assigned_grades or any(
                sec not in allowed_sections for sec in expanded_sections
            ):
                return JsonResponse(
                    {
                        "ok": False,
                        "error": "El año o la sección seleccionados no están asignados a tu perfil.",
                    },
                    status=400,
                )
    try:
        duration = int(data.get("duration", 45))
    except (TypeError, ValueError):
        duration = 45
    if duration <= 0:
        if autosave:
            duration = 45
        else:
            return JsonResponse(
                {"ok": False, "error": "La duración debe ser mayor que cero."},
                status=400,
            )

    server_today = timezone.localdate()
    client_today_raw = str(data.get("client_today") or "").strip()
    client_today = parse_date(client_today_raw) if client_today_raw else None
    if client_today and abs((client_today - server_today).days) <= 1:
        min_allowed_date = max(server_today, client_today)
        active_today = client_today
    else:
        min_allowed_date = server_today
        active_today = server_today

    raw_date_str = str(
        data.get("date") or data.get("start_window") or data.get("start") or ""
    ).strip()
    explicit_parsed_date = parse_date(raw_date_str[:10]) if len(raw_date_str) >= 10 else None
    if explicit_parsed_date is not None and explicit_parsed_date < min_allowed_date:
        if autosave:
            data = dict(data, date=min_allowed_date.isoformat(), start_window=None, start=None)
        else:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "La fecha de la evaluación no puede ser anterior a hoy.",
                },
                status=400,
            )

    start_window, end_window = _api_exam_window(data)
    start_local_date = timezone.localtime(start_window).date()
    if start_local_date < min_allowed_date:
        if autosave:
            start_window = timezone.now()
            end_window = start_window + timezone.timedelta(days=1)
            start_local_date = timezone.localtime(start_window).date()
        else:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "La fecha de la evaluación no puede ser anterior a hoy.",
                },
                status=400,
            )

    raw_sections = data.get("sections")
    section_specs = []
    flat_questions = []
    nested_sections = isinstance(raw_sections, list) and any(
        isinstance(item, dict) and isinstance(item.get("questions"), list)
        for item in raw_sections
    )

    if nested_sections:
        for section_index, raw_section in enumerate(raw_sections):
            if not isinstance(raw_section, dict):
                raw_section = {"title": str(raw_section)}
            section_title = (
                str(raw_section.get("title") or "").strip()
                or f"Sección {section_index + 1}"
            )
            raw_media = raw_section.get("media")
            if not isinstance(raw_media, list):
                raw_media = []
            section_specs.append(
                {"title": section_title, "media": raw_media}
            )
            for raw_question in raw_section.get("questions") or []:
                if isinstance(raw_question, dict):
                    flat_questions.append((section_index, raw_question))
    else:
        if isinstance(raw_sections, list):
            for section_index, raw_section in enumerate(raw_sections):
                if isinstance(raw_section, dict):
                    section_title = (
                        str(raw_section.get("title") or "").strip()
                        or f"Sección {section_index + 1}"
                    )
                else:
                    section_title = str(raw_section).strip()
                if section_title:
                    section_specs.append(
                        {"title": section_title, "media": []}
                    )
        if not section_specs:
            section_specs.append({"title": "General", "media": []})

        for raw_question in data.get("questions", []):
            if not isinstance(raw_question, dict):
                continue
            try:
                section_index = int(raw_question.get("section_index", 0))
            except (TypeError, ValueError):
                section_index = 0
            section_index = max(
                0, min(section_index, len(section_specs) - 1)
            )
            flat_questions.append((section_index, raw_question))

    # Merge sections with identical or near-identical normalized names
    # (case-insensitive, trimmed, normalized accents/whitespace/punctuation)
    unified_section_specs = []
    section_index_remap = {}
    merge_key_to_new_index = {}
    merged_sections_count = 0
    for old_index, spec in enumerate(section_specs):
        merge_key = normalize_section_merge_key(spec.get("title"))
        if merge_key and merge_key in merge_key_to_new_index:
            target_index = merge_key_to_new_index[merge_key]
            unified_section_specs[target_index]["media"].extend(spec.get("media") or [])
            section_index_remap[old_index] = target_index
            merged_sections_count += 1
        else:
            new_index = len(unified_section_specs)
            unified_section_specs.append(
                {
                    "title": spec.get("title") or f"Sección {new_index + 1}",
                    "media": list(spec.get("media") or []),
                }
            )
            if merge_key:
                merge_key_to_new_index[merge_key] = new_index
            section_index_remap[old_index] = new_index

    if merged_sections_count > 0:
        grouped_questions = {idx: [] for idx in range(len(unified_section_specs))}
        for old_sec_idx, raw_question in flat_questions:
            target_idx = section_index_remap.get(old_sec_idx, 0)
            grouped_questions.setdefault(target_idx, []).append(raw_question)
        reordered_flat = []
        for unified_idx in range(len(unified_section_specs)):
            for raw_question in grouped_questions.get(unified_idx, []):
                reordered_flat.append((unified_idx, raw_question))
        flat_questions = reordered_flat
        section_specs = unified_section_specs

    try:
        questions_payload = [
            _api_question_payload(raw_question, strict_points=not autosave)
            for _section_index, raw_question in flat_questions
        ]
    except InvalidExam as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    try:
        resolved_max_score = _normalize_max_score(
            data.get("max_score"), default=DEFAULT_MAX_SCORE
        )
    except InvalidExam as exc:
        if autosave:
            resolved_max_score = DEFAULT_MAX_SCORE
        else:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    total_exam_points = sum(
        (q["max_points"] for q in questions_payload), Decimal("0.00")
    ).quantize(Decimal("0.01"))
    if not autosave:
        if not questions_payload or total_exam_points < MIN_QUESTION_POINTS:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "No se puede guardar una evaluación con 0 puntos totales. Agrega al menos una pregunta con mínimo 0,50 puntos.",
                },
                status=400,
            )
        if any(q["max_points"] > resolved_max_score for q in questions_payload):
            return JsonResponse(
                {
                    "ok": False,
                    "error": (
                        f"Ninguna pregunta puede superar la nota máxima seleccionada "
                        f"({format_spanish_score(resolved_max_score)} pts)."
                    ),
                },
                status=400,
            )
        if total_exam_points != resolved_max_score:
            return JsonResponse(
                {
                    "ok": False,
                    "error": (
                        f"La suma de las preguntas ({format_spanish_score(total_exam_points)} pts) "
                        f"debe coincidir exactamente con la nota máxima seleccionada "
                        f"({format_spanish_score(resolved_max_score)} pts)."
                    ),
                },
                status=400,
            )
    elif questions_payload and total_exam_points != resolved_max_score:
        rebalanced_pts = rebalance_points_to_threshold(
            [q["max_points"] for q in questions_payload],
            resolved_max_score,
            min_item_points=MIN_QUESTION_POINTS,
        )
        for q_item, new_pts in zip(questions_payload, rebalanced_pts):
            q_item["max_points"] = new_pts
        total_exam_points = sum(
            (q["max_points"] for q in questions_payload), Decimal("0.00")
        ).quantize(Decimal("0.01"))

    question_sections = [
        section_index for section_index, _raw in flat_questions
    ]

    try:
        with transaction.atomic():
            # Serialize concurrent draft saves/deletes per educator via advisory lock (never row-locks assessments_user)
            acquire_educator_exam_lock(request.user.pk)

            if exam_id not in (None, ""):
                existing_exam = (
                    Exam.objects.active()
                    .filter(pk=int(exam_id), creator=request.user)
                    .first()
                )
                if existing_exam is None:
                    return JsonResponse(
                        {"ok": False, "error": "No se encontró la evaluación para editar."},
                        status=404,
                    )
                if existing_exam.state != ExamState.DRAFT:
                    return JsonResponse(
                        {
                            "ok": False,
                            "error": "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                            "code": "EXAM_PUBLISHED_LOCKED",
                        },
                        status=403,
                    )
            elif draft_token:
                token_match = Exam.objects.filter(
                    creator=request.user, draft_token=draft_token
                ).first()
                if token_match is not None:
                    if token_match.deleted_at is not None:
                        return JsonResponse(
                            {"ok": False, "error": "No se encontró la evaluación para editar."},
                            status=404,
                        )
                    if token_match.state != ExamState.DRAFT:
                        return JsonResponse(
                            {
                                "ok": False,
                                "error": "No se puede editar una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios.",
                                "code": "EXAM_PUBLISHED_LOCKED",
                            },
                            status=403,
                        )
                    existing_exam = token_match
            elif existing_exam is None and autosave and is_temporary_draft_title(title):
                recent_cutoff = timezone.now() - timezone.timedelta(seconds=15)
                existing_exam = (
                    Exam.objects.active()
                    .filter(
                        creator=request.user,
                        state=ExamState.DRAFT,
                        draft_token="",
                        subject=subject,
                        grade=grade,
                        section=section,
                        created_at__gte=recent_cutoff,
                    )
                    .filter(
                        Q(title__iexact=UNNAMED_DRAFT_TITLE)
                        | Q(title__iexact=RAW_DRAFT_PLACEHOLDER_TITLE)
                        | Q(title__istartswith=TEMP_DRAFT_TITLE_PREFIX)
                    )
                    .order_by("-created_at", "-pk")
                    .first()
                )

            if existing_exam is not None:
                has_submissions = existing_exam.submissions.filter(is_test=False).exists()
                exam = update_exam(
                    exam=existing_exam,
                    educator=request.user,
                    title=title,
                    subject=subject,
                    grade=grade,
                    section=section,
                    start_window=start_window,
                    end_window=end_window,
                    duration_minutes=duration,
                    max_score=resolved_max_score,
                    allow_late_submissions=bool(data.get("allow_late", False)),
                    questions=None if has_submissions else questions_payload,
                    allow_empty_questions=True,
                    allow_incomplete_questions=True,
                    draft_token=draft_token,
                )
                if not has_submissions:
                    ExamMedia.objects.filter(exam=exam).delete()
                    ExamSection.objects.filter(exam=exam).delete()
                    section_objects = [
                        ExamSection.objects.create(
                            exam=exam,
                            title=spec["title"],
                            order_index=section_index + 1,
                        )
                        for section_index, spec in enumerate(section_specs)
                    ]
                else:
                    section_objects = list(exam.sections.order_by("order_index", "pk"))
            else:
                exam = create_exam(
                    creator=request.user,
                    title=title,
                    subject=subject,
                    grade=grade,
                    section=section,
                    start_window=start_window,
                    end_window=end_window,
                    duration_minutes=duration,
                    max_score=resolved_max_score,
                    allow_late_submissions=bool(data.get("allow_late", False)),
                    questions=questions_payload,
                    allow_empty_questions=True,
                    allow_incomplete_questions=True,
                    draft_token=draft_token,
                )

                created_sections = list(
                    exam.sections.order_by("order_index", "pk")
                )
                base_section = created_sections[0]
                section_objects = []
                for section_index, spec in enumerate(section_specs):
                    if section_index == 0:
                        target = base_section
                        if spec["title"] and target.title != spec["title"]:
                            target.title = spec["title"]
                            target.save(update_fields=["title"])
                    else:
                        target = ExamSection.objects.create(
                            exam=exam,
                            title=spec["title"],
                            order_index=section_index + 1,
                        )
                    section_objects.append(target)

            if existing_exam is None or not existing_exam.submissions.filter(is_test=False).exists():
                question_objects = list(
                    Question.objects.filter(exam=exam).order_by("order_index", "pk")
                )
                for question_object, section_index in zip(
                    question_objects, question_sections
                ):
                    if 0 <= section_index < len(section_objects):
                        target_section = section_objects[section_index]
                        if question_object.section_id != target_section.pk:
                            question_object.section = target_section
                            question_object.save(update_fields=["section"])

                for spec, target_section in zip(section_specs, section_objects):
                    for raw_media in spec["media"]:
                        media_spec = _api_media_spec(raw_media)
                        if media_spec is None:
                            continue
                        try:
                            create_media(
                                exam=exam,
                                educator=request.user,
                                section_id=target_section.pk,
                                media_type=media_spec["media_type"],
                                title=media_spec["title"],
                                url=media_spec["url"],
                                file_path=media_spec.get("file_path", ""),
                            )
                        except InvalidExam:
                            continue

                for question_object, (_section_index, raw_question) in zip(
                    question_objects, flat_questions
                ):
                    raw_media = raw_question.get("media")
                    media_items = raw_media if isinstance(raw_media, list) else [raw_media]
                    for raw_item in media_items:
                        media_spec = _api_media_spec(raw_item)
                        if media_spec is None:
                            continue
                        try:
                            create_media(
                                exam=exam,
                                educator=request.user,
                                question_id=question_object.pk,
                                media_type=media_spec["media_type"],
                                title=media_spec["title"],
                                url=media_spec["url"],
                                file_path=media_spec.get("file_path", ""),
                            )
                        except InvalidExam:
                            continue
    except (InvalidExam, OperationNotAllowed) as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    # Automatic Borrador fallback checks (empty sections, missing enunciado, incomplete options/criteria, or scheduled date mismatch)
    has_empty_section = nested_sections and any(
        isinstance(raw_sec, dict) and not (raw_sec.get("questions") or [])
        for raw_sec in (raw_sections or [])
    )
    missing_enunciado = (
        not flat_questions
        or any(
            not str(
                raw_q.get("prompt")
                if raw_q.get("prompt") is not None
                else (raw_q.get("title") or "")
            ).strip()
            for _sec_idx, raw_q in flat_questions
        )
    )
    incomplete_choices = False
    incomplete_criteria = False
    for _sec_idx, raw_q in flat_questions:
        q_ui = str(raw_q.get("type") or "short").strip().lower()
        if q_ui in ("simple", "multiple"):
            raw_opts = raw_q.get("options") or raw_q.get("choices") or []
            opt_rows = _api_option_rows(raw_opts)
            has_explicit_correct = (
                any(o["correct"] for o in opt_rows)
                or raw_q.get("correct_index") is not None
                or raw_q.get("correctIndex") is not None
                or raw_q.get("correct") is not None
                or raw_q.get("correct_answer") is not None
                or raw_q.get("answer") is not None
            )
            if len(opt_rows) < 2 or not has_explicit_correct:
                incomplete_choices = True
                break
        elif q_ui == "fill":
            raw_opts = raw_q.get("options") or raw_q.get("choices") or []
            opt_rows = _api_option_rows(raw_opts)
            ans_txt = str(raw_q.get("answer") or raw_q.get("correct_answer") or "").strip()
            if not ans_txt and not any(o["correct"] for o in opt_rows):
                incomplete_criteria = True
        elif q_ui in ("short", "multimedia"):
            ans_txt = str(raw_q.get("answer") or raw_q.get("correct_answer") or "").strip()
            if not ans_txt:
                incomplete_criteria = True
        elif q_ui in ("dragdrop", "matching"):
            pairs = _api_pair_rows(raw_q.get("pairs"))
            complete_pairs = [p for p in pairs if p.get("left") and p.get("right")]
            if not complete_pairs:
                incomplete_criteria = True

    checked_date = explicit_parsed_date or start_local_date
    scheduled_date_mismatch = (
        checked_date != active_today
        or checked_date != server_today
        or start_window > timezone.now() + timezone.timedelta(minutes=2)
    )

    draft_reason = ""
    if is_temporary_draft_title(title):
        draft_reason = (
            "Asigna un título definitivo antes de publicar. La evaluación se mantiene como Borrador."
        )
    elif has_empty_section:
        draft_reason = (
            "Una o más secciones no tienen preguntas. La evaluación se guardó automáticamente como Borrador."
        )
    elif missing_enunciado:
        draft_reason = (
            "Falta el enunciado en una o más preguntas. La evaluación se guardó automáticamente como Borrador."
        )
    elif incomplete_choices:
        draft_reason = (
            "Una o más preguntas de selección están incompletas. La evaluación se guardó automáticamente como Borrador."
        )
    elif incomplete_criteria:
        draft_reason = (
            "Falta la respuesta esperada o criterio de corrección en una o más preguntas. La evaluación se guardó automáticamente como Borrador."
        )
    elif scheduled_date_mismatch:
        draft_reason = (
            "La fecha u hora programada no coincide con el día y hora actual. La evaluación se guardó automáticamente como Borrador."
        )

    published = False
    saved_as_draft = exam.state == ExamState.DRAFT

    if draft_reason:
        if exam.state == ExamState.DEPLOYED and not exam.submissions.filter(is_test=False).exists():
            exam.state = ExamState.DRAFT
            exam.deployed_at = None
            exam.save(update_fields=["state", "deployed_at"])
        saved_as_draft = exam.state == ExamState.DRAFT
        if want_publish:
            messages.warning(request, draft_reason)
    elif want_publish:
        try:
            exam = deploy_exam(exam=exam, educator=request.user)
            published = True
            saved_as_draft = False
            messages.success(
                request,
                "Evaluación publicada. El enlace ya está disponible para los estudiantes.",
            )
        except InvalidExam as exc:
            draft_reason = f"La evaluación se guardó como Borrador y no se publicó: {exc}"
            saved_as_draft = True
            messages.warning(request, draft_reason)
    elif not autosave and saved_as_draft:
        messages.success(
            request,
            f"Borrador «{exam.title}» guardado.",
        )

    detail_url = reverse("assessments:exam_detail", args=[exam.pk])
    evaluations_url = (
        f"{reverse('assessments:educator_dashboard')}?vista=evaluaciones&subvista=monitoreo&borrador={exam.pk}"
    )
    redirect_url = detail_url if (published or not saved_as_draft) else evaluations_url

    return JsonResponse(
        {
            "ok": True,
            "exam_id": exam.pk,
            "title": exam.title,
            "is_temp_title": is_temporary_draft_title(exam.title),
            "max_score": str(exam.max_score),
            "max_score_es": format_spanish_score(exam.max_score),
            "raw_total_points": str(total_exam_points),
            "raw_total_points_es": format_spanish_score(total_exam_points),
            "section": exam.section,
            "section_list": expand_exam_sections(exam.section),
            "roster_count": exam.roster_entries.count(),
            "state": exam.state,
            "published": published,
            "saved_as_draft": saved_as_draft,
            "autosaved": autosave,
            "draft_reason": draft_reason,
            "link_token": exam.link_token,
            "draft_token": exam.draft_token or "",
            "detail_url": detail_url,
            "evaluations_url": evaluations_url,
            "redirect_url": redirect_url,
            "sections": list(
                exam.sections.order_by("order_index").values_list(
                    "title", flat=True
                )
            ),
            "merged_sections": merged_sections_count,
        }
    )


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_update_schedule_api(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    if exam.state != ExamState.DRAFT:
        return JsonResponse(
            {
                "ok": False,
                "error": "No se puede editar el horario de una evaluación ya publicada.",
                "code": "EXAM_PUBLISHED_LOCKED",
            },
            status=403,
        )
    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "JSON inválido"}, status=400)

    start_raw = data.get("start_window") or data.get("start")
    end_raw = data.get("end_window") or data.get("end")
    duration_raw = data.get("duration_minutes") or data.get("duration")

    if not start_raw:
        return JsonResponse({"ok": False, "error": "Fecha de inicio requerida"}, status=400)

    try:
        start = parse_datetime(start_raw)
        if start is None:
            return JsonResponse({"ok": False, "error": "Formato de fecha de inicio inválido"}, status=400)
        if timezone.is_naive(start):
            start = timezone.make_aware(start, timezone.get_current_timezone())
    except Exception:
        return JsonResponse({"ok": False, "error": "Fecha de inicio inválida"}, status=400)

    if end_raw:
        try:
            end = parse_datetime(end_raw)
            if end is None:
                return JsonResponse({"ok": False, "error": "Formato de fecha de fin inválido"}, status=400)
            if timezone.is_naive(end):
                end = timezone.make_aware(end, timezone.get_current_timezone())
        except Exception:
            return JsonResponse({"ok": False, "error": "Fecha de fin inválida"}, status=400)
    else:
        end = start + timezone.timedelta(hours=1)

    if end <= start:
        return JsonResponse({"ok": False, "error": "La fecha de fin debe ser posterior a la de inicio"}, status=400)

    today_local = timezone.localdate()
    start_local_date = timezone.localtime(start).date()
    if start_local_date < today_local:
        return JsonResponse(
            {"ok": False, "error": "La fecha de la evaluación no puede ser anterior a hoy."},
            status=400,
        )

    if duration_raw is not None:
        try:
            duration = int(duration_raw)
            if duration <= 0:
                return JsonResponse({"ok": False, "error": "La duración debe ser mayor que cero"}, status=400)
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Duración inválida"}, status=400)
    else:
        duration = exam.duration_minutes

    if exam.submissions.filter(
        is_test=False,
        status__in=[SubmissionStatus.IN_PROGRESS, SubmissionStatus.SUBMITTED],
    ).exists():
        return JsonResponse({
            "ok": False,
            "error": "No se puede cambiar la fecha de un examen con entregas en curso o enviadas",
            "code": "HAS_SUBMISSIONS"
        }, status=400)

    try:
        with transaction.atomic():
            acquire_educator_exam_lock(request.user.pk)
            locked_exam = Exam.objects.select_for_update(no_key=True).get(pk=exam.pk)
            locked_exam.start_window = start
            locked_exam.end_window = end
            locked_exam.duration_minutes = duration
            update_fields = ["start_window", "end_window", "duration_minutes"]
            if (
                (start_local_date != today_local or start > timezone.now() + timezone.timedelta(minutes=2))
                and locked_exam.state == ExamState.DEPLOYED
                and not locked_exam.submissions.filter(is_test=False).exists()
            ):
                locked_exam.state = ExamState.DRAFT
                locked_exam.deployed_at = None
                update_fields.extend(["state", "deployed_at"])
            locked_exam.save(update_fields=update_fields)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)

    local_start = timezone.localtime(locked_exam.start_window)
    local_end = timezone.localtime(locked_exam.end_window)
    return JsonResponse({
        "ok": True,
        "exam": {
            "id": locked_exam.pk,
            "title": locked_exam.title,
            "subject": locked_exam.subject,
            "grade": locked_exam.grade,
            "section": locked_exam.section,
            "start_window": locked_exam.start_window.isoformat(),
            "end_window": locked_exam.end_window.isoformat(),
            "duration_minutes": locked_exam.duration_minutes,
            "date": local_start.date().isoformat(),
            "time": local_start.strftime("%H:%M"),
            "end_time": local_end.strftime("%H:%M"),
            "state": locked_exam.state,
        }
    })


@role_required(UserRole.EDUCATOR)
@require_POST
def submission_grade_api(request, submission_id):
    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"ok": False, "error": "JSON inválido"}, status=400)

    submission = get_object_or_404(
        Submission.objects.select_related("exam"),
        pk=submission_id,
        exam__creator=request.user,
        exam__deleted_at__isnull=True,
    )
    manual_scores = data.get("manual_scores")
    score_val = data.get("score")
    feedback = data.get("feedback") if "feedback" in data else None

    if isinstance(manual_scores, dict) or score_val is not None:
        try:
            score = (
                _parse_strict_score_input(score_val, allow_three_int_digits=True)
                if score_val not in (None, "")
                else None
            )
            pre_breakdown = compute_submission_breakdown(submission, backfill=False)
            if (
                pre_breakdown["manual_question_count"] == 0
                and not isinstance(manual_scores, dict)
                and score is not None
            ):
                locked_auto = pre_breakdown["final_grade"]
                if score.quantize(Decimal("0.01")) != locked_auto:
                    raise InvalidGrade(
                        "Esta evaluación es 100% auto-calificada; el puntaje está bloqueado y no puede modificarse manualmente."
                    )
            submission = grade_submission(
                submission=submission,
                educator=request.user,
                score=score,
                feedback=feedback,
                manual_scores=manual_scores if isinstance(manual_scores, dict) else None,
            )
            breakdown = compute_submission_breakdown(submission, backfill=False)
            return JsonResponse(
                {
                    "ok": True,
                    "score": str(submission.final_score),
                    "score_es": format_spanish_score(submission.final_score),
                    "raw_earned": str(breakdown["raw_earned"]),
                    "raw_earned_es": breakdown["raw_earned_es"],
                    "raw_max": str(breakdown["raw_max"]),
                    "raw_max_es": breakdown["raw_max_es"],
                    "max_score": str(breakdown["max_score"]),
                    "max_score_es": breakdown["max_score_es"],
                    "auto_earned": str(breakdown["auto_earned_total"]),
                    "manual_earned": str(breakdown["manual_earned_total"]),
                    "total_points": str(breakdown["total_points"]),
                    "effective_max_points": str(breakdown["effective_max_points"]),
                    "effective_max_points_es": breakdown["effective_max_points_es"],
                    "status": (
                        "GRADED"
                        if submission.status == SubmissionStatus.GRADED
                        else "PENDING"
                    ),
                }
            )
        except Exception as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    return JsonResponse({"ok": False, "error": "Falta la calificación"}, status=400)


_UI_TYPE_LABELS = {
    "simple": "Selección simple",
    "multiple": "Selección múltiple",
    "truefalse": "Verdadero / Falso",
    "short": "Respuesta corta",
    "fill": "Rellenar espacios",
    "dragdrop": "Arrastrar y soltar",
    "matching": "Emparejamiento",
    "multimedia": "Multimedia",
}


def _resolve_question_ui_type(question):
    payload = question.correct_answer_payload if isinstance(question.correct_answer_payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()
    if ui_type in _UI_TYPE_LABELS:
        return ui_type
    if question.question_type == QuestionType.MULTIPLE_CHOICE:
        return "multiple" if choice_is_multi(payload) else "simple"
    if question.question_type == QuestionType.TRUE_FALSE:
        return "truefalse"
    if question.question_type == QuestionType.SHORT_ANSWER:
        return "short"
    return "short"


def _csv_safe_cell(value):
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def _roster_row_status_label(row):
    sub = row.get("submission")
    entry = row.get("entry")
    if sub is not None:
        if sub.status == SubmissionStatus.GRADED:
            return "Calificado (Tardío)" if sub.is_late else "Calificado"
        if sub.status == SubmissionStatus.SUBMITTED:
            return "Entregado (Tardío)" if sub.is_late else "Entregado"
        if sub.status == SubmissionStatus.IN_PROGRESS:
            return "En curso"
    if row.get("missing_id"):
        return "Sin cédula"
    if entry is not None and entry.is_used:
        return "Entregado"
    return "Pendiente"


def _build_exam_roster_snapshot(exam):
    raw_submissions = list(
        exam.submissions.filter(is_test=False)
        .select_related("student")
        .annotate(answered_count=Count("answers", distinct=True))
        .prefetch_related("answers")
        .order_by("-last_activity_at", "-started_at", "-pk")
    )
    status_priority = {
        SubmissionStatus.IN_PROGRESS: 0,
        SubmissionStatus.SUBMITTED: 1,
        SubmissionStatus.GRADED: 2,
    }
    submissions = []
    seen_student_ids = set()
    for sub in sorted(
        raw_submissions,
        key=lambda item: (
            status_priority.get(item.status, 3),
            -(item.last_activity_at.timestamp() if item.last_activity_at else 0),
            -(item.started_at.timestamp() if item.started_at else 0),
            -item.pk,
        ),
    ):
        stu_key = sub.student_id or f"sub-{sub.pk}"
        if stu_key in seen_student_ids:
            continue
        seen_student_ids.add(stu_key)
        submissions.append(sub)

    effective_max_points = Decimal(
        str(exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"))
    effective_max_points_es = format_spanish_score(effective_max_points)

    for sub in submissions:
        if sub.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED):
            sub.exam = exam
            compute_submission_breakdown(sub, backfill=True)
        sub.final_score_es = (
            format_spanish_score(sub.final_score)
            if sub.final_score is not None
            else None
        )
        sub.max_score_es = format_spanish_score(
            sub.target_max_score
            if sub.target_max_score is not None
            else effective_max_points
        )

    roster_entries = list(
        exam.roster_entries.select_related("cedula").order_by(
            "cedula__section", "cedula__last_name", "cedula__first_name"
        )
    )
    submission_by_student_id = {sub.student_id: sub for sub in submissions}
    rostered_student_pks = {entry.cedula.pk for entry in roster_entries if entry.cedula}
    roster_card_rows = []
    for idx, entry in enumerate(roster_entries, start=1):
        sub = submission_by_student_id.get(entry.cedula.pk)
        grade_url = (
            f"{reverse('assessments:submission_grade', args=[exam.pk, sub.pk])}?single=1"
            if sub is not None and sub.status != SubmissionStatus.IN_PROGRESS
            else ""
        )
        roster_card_rows.append(
            {
                "index_str": f"{idx:02d}",
                "entry": entry,
                "student": entry.cedula,
                "submission": sub,
                "grade_url": grade_url,
                "missing_id": False,
            }
        )
    exam_section_list = expand_exam_sections(exam.section)
    if exam.grade and exam_section_list:
        unlinked_section_students = list(
            Student.objects.filter(
                grade=exam.grade.strip(),
                section__in=exam_section_list,
                is_archived=False,
            )
            .exclude(pk__in=rostered_student_pks)
            .order_by("section", "last_name", "first_name", "pk")
        )
        for stu in unlinked_section_students:
            idx = len(roster_card_rows) + 1
            stu_sub = submission_by_student_id.get(stu.pk)
            stu_grade_url = (
                f"{reverse('assessments:submission_grade', args=[exam.pk, stu_sub.pk])}?single=1"
                if stu_sub is not None and stu_sub.status != SubmissionStatus.IN_PROGRESS
                else ""
            )
            roster_card_rows.append(
                {
                    "index_str": f"{idx:02d}",
                    "entry": None,
                    "student": stu,
                    "submission": stu_sub,
                    "grade_url": stu_grade_url,
                    "missing_id": not bool(stu.id_number),
                }
            )
    included_student_pks = {
        row["student"].pk for row in roster_card_rows if row.get("student")
    }
    for sub in submissions:
        if sub.student and sub.student.pk not in included_student_pks:
            idx = len(roster_card_rows) + 1
            sub_grade_url = (
                f"{reverse('assessments:submission_grade', args=[exam.pk, sub.pk])}?single=1"
                if sub.status != SubmissionStatus.IN_PROGRESS
                else ""
            )
            roster_card_rows.append(
                {
                    "index_str": f"{idx:02d}",
                    "entry": None,
                    "student": sub.student,
                    "submission": sub,
                    "grade_url": sub_grade_url,
                    "missing_id": not bool(sub.student.id_number),
                }
            )
            included_student_pks.add(sub.student.pk)

    return {
        "submissions": submissions,
        "effective_max_points": effective_max_points,
        "effective_max_points_es": effective_max_points_es,
        "roster_entries": roster_entries,
        "exam_section_list": exam_section_list,
        "roster_card_rows": roster_card_rows,
    }


@role_required(UserRole.EDUCATOR)
@require_GET
@never_cache
def exam_export_csv(request, pk):
    exam = get_object_or_404(
        Exam.objects.active().select_related("creator"),
        pk=pk,
        creator=request.user,
    )
    sync_exam_roster(exam)
    close_expired_submissions(exam=exam)
    snapshot = _build_exam_roster_snapshot(exam)
    rows = snapshot["roster_card_rows"]
    effective_max_points_es = snapshot["effective_max_points_es"]

    raw_section = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
    selected_section = (
        ""
        if (not raw_section or raw_section.upper() == "ALL")
        else raw_section.upper()
    )
    if selected_section:
        rows = [
            row
            for row in rows
            if ((row["student"].section or "").strip().upper() == selected_section)
        ]

    title_slug = slugify(exam.title) or f"evaluacion-{exam.pk}"
    section_slug = f"-sec-{slugify(selected_section)}" if selected_section else ""
    filename = f"{title_slug}{section_slug}.csv"

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"

    # UTF-8 BOM ensures Excel renders Spanish accents properly.
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(
        [
            "N°",
            "Estudiante",
            "Cédula",
            "Año",
            "Sección",
            "Estado",
            "Nota",
            "Escala",
            "Fecha de entrega",
        ]
    )
    for export_idx, row in enumerate(rows, start=1):
        student = row["student"]
        sub = row.get("submission")
        score_text = ""
        max_score_text = effective_max_points_es
        submitted_text = ""
        if sub is not None:
            if sub.final_score_es is not None:
                score_text = sub.final_score_es
            if sub.max_score_es:
                max_score_text = sub.max_score_es
            if sub.submitted_at:
                submitted_text = timezone.localtime(sub.submitted_at).strftime(
                    "%d/%m/%Y %H:%M"
                )
        writer.writerow(
            [
                f"{export_idx:02d}",
                _csv_safe_cell(student.full_name),
                _csv_safe_cell(student.id_number_display),
                _csv_safe_cell(student.grade or exam.grade or ""),
                _csv_safe_cell(student.section or ""),
                _roster_row_status_label(row),
                score_text,
                max_score_text,
                submitted_text,
            ]
        )
    return response


@role_required(UserRole.EDUCATOR)
def exam_detail(request, pk):
    exam = get_object_or_404(
        Exam.objects.active().select_related("creator"),
        pk=pk,
        creator=request.user,
    )
    sync_exam_roster(exam)
    closed_count = close_expired_submissions(exam=exam)
    if closed_count:
        messages.info(
            request,
            f"{closed_count} intento"
            f"{'s' if closed_count != 1 else ''} vencido"
            f"{'s' if closed_count != 1 else ''} enviado"
            f"{'s' if closed_count != 1 else ''} automáticamente.",
        )
    questions = list(exam.questions.all())
    section_choices = _section_choices(exam)
    roster_snapshot = _build_exam_roster_snapshot(exam)
    submissions = roster_snapshot["submissions"]
    effective_max_points = roster_snapshot["effective_max_points"]
    effective_max_points_es = roster_snapshot["effective_max_points_es"]
    roster_entries = roster_snapshot["roster_entries"]
    exam_section_list = roster_snapshot["exam_section_list"]
    roster_card_rows = roster_snapshot["roster_card_rows"]
    test_submissions = list(
        exam.submissions.filter(is_test=True)
        .select_related("tested_by")
        .prefetch_related("answers")
        .order_by("-started_at")
    )
    for sub in test_submissions:
        sub.exam = exam
        if sub.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED):
            compute_submission_breakdown(sub, backfill=True)
    question_rows = []
    for index, question in enumerate(questions, start=1):
        payload = (
            question.correct_answer_payload
            if isinstance(question.correct_answer_payload, dict)
            else {}
        )
        ui_type = _resolve_question_ui_type(question)
        options_list = (
            choice_options(payload)
            if question.question_type == QuestionType.MULTIPLE_CHOICE
            else []
        )
        correct_keys_set = (
            set(correct_choice_keys(payload))
            if question.question_type == QuestionType.MULTIPLE_CHOICE
            else set()
        )
        enriched_options = [
            {
                "key": opt["key"],
                "text": opt["text"],
                "is_correct": opt["key"] in correct_keys_set,
            }
            for opt in options_list
        ]
        fill_options = []
        if ui_type == "fill":
            expected_fill = str(payload.get("answer") or "").strip().lower()
            for raw_opt in payload.get("options") or []:
                if isinstance(raw_opt, dict):
                    opt_text = str(raw_opt.get("text") or "").strip()
                    opt_corr = bool(raw_opt.get("correct")) or (
                        bool(expected_fill) and opt_text.lower() == expected_fill
                    )
                else:
                    opt_text = str(raw_opt).strip()
                    opt_corr = bool(expected_fill) and opt_text.lower() == expected_fill
                if opt_text:
                    fill_options.append({"text": opt_text, "is_correct": opt_corr})
        pair_rows = (
            _api_pair_rows(payload.get("pairs"))
            if ui_type in ("dragdrop", "matching")
            else []
        )
        truth_answer = ""
        if question.question_type == QuestionType.TRUE_FALSE:
            raw_truth = str(payload.get("answer") or "").strip().lower()
            truth_answer = "true" if raw_truth in {"true", "verdadero", "v", "1"} else "false"
        pts_es = format_spanish_score(question.max_points)
        question_rows.append(
            {
                "number": index,
                "question": question,
                "ui_type": ui_type,
                "ui_type_label": _UI_TYPE_LABELS.get(ui_type, question.get_question_type_display()),
                "points_es": pts_es,
                "form": QuestionForm(
                    prefix=f"question-{question.pk}",
                    initial=_question_initial(question),
                    section_choices=section_choices,
                ),
                "options": enriched_options,
                "fill_options": fill_options,
                "pairs": pair_rows,
                "truth_answer": truth_answer,
                "correct_answer": correct_answer_display(
                    question.question_type,
                    question.correct_answer_payload,
                ),
            }
        )

    total_points = (
        exam.questions.aggregate(total=Sum("max_points"))["total"]
        or Decimal("0.00")
    )
    total_points_es = format_spanish_score(total_points)
    for sub in test_submissions:
        sub.final_score_es = (
            format_spanish_score(sub.final_score)
            if sub.final_score is not None
            else None
        )
        sub.max_score_es = format_spanish_score(
            sub.target_max_score
            if sub.target_max_score is not None
            else effective_max_points
        )
    publish_blocker = (
        get_exam_publish_blocker(exam) if exam.state == ExamState.DRAFT else None
    )
    can_publish_exam = exam.state == ExamState.DRAFT and publish_blocker is None
    public_url = request.build_absolute_uri(
        reverse(
            "assessments:student_entry",
            args=[exam.link_token],
        )
    )
    sections = list(exam.sections.order_by("order_index", "pk"))
    section_rows = [
        {
            "section": section,
            "form": ExamSectionForm(
                prefix=f"section-{section.pk}",
                initial={
                    "section_id": section.pk,
                    "title": section.title,
                    "description": section.description,
                }
            ),
            "questions": [
                question for question in questions if question.section_id == section.pk
            ],
            "media": [
                media for media in exam.media.all() if media.section_id == section.pk
            ],
        }
        for section in sections
    ]
    question_choices = [
        (str(question.pk), f"{question.order_index}. {question.prompt_content[:60]}")
        for question in questions
    ]
    question_choices = [("", "Ninguna")] + question_choices

    def media_form(media):
        return ExamMediaForm(
            prefix=f"media-{media.pk}",
            initial={
                "media_id": media.pk,
                "section": str(media.section_id) if media.section_id else "",
                "question": str(media.question_id) if media.question_id else "",
                "media_type": media.media_type,
                "title": media.title,
                "url": media.url,
            },
            section_choices=section_choices,
            question_choices=question_choices,
        )

    media_rows = list(
        exam.media.select_related("section", "question").order_by("order_index", "pk")
    )
    for row in section_rows:
        row["media"] = [
            {"media": media, "form": media_form(media)}
            for media in media_rows
            if media.section_id == row["section"].pk
        ]
    for row in question_rows:
        row["media"] = [
            {"media": media, "form": media_form(media)}
            for media in media_rows
            if media.question_id == row["question"].pk
        ]
    for row in section_rows:
        sec_q_rows = [
            q_row
            for q_row in question_rows
            if q_row["question"].section_id == row["section"].pk
        ]
        sec_pts = sum(
            (q_row["question"].max_points for q_row in sec_q_rows),
            Decimal("0.00"),
        )
        row["question_rows"] = sec_q_rows
        row["points_es"] = format_spanish_score(sec_pts)
    orphan_question_rows = [
        q_row for q_row in question_rows if q_row["question"].section_id is None
    ]
    general_media = [
        {"media": media, "form": media_form(media)}
        for media in media_rows
        if media.section_id is None and media.question_id is None
    ]
    rostered_ids = set(
        exam.roster_entries.values_list("cedula_id", flat=True)
    )
    available_students = [
        student
        for student in Student.objects.filter(is_archived=False).exclude(id_number__isnull=True)
        if student.id_number not in rostered_ids
    ]

    exam_sections_display = ", ".join(exam_section_list)
    exam_sections_label = (
        f"Secciones {exam_sections_display}"
        if len(exam_section_list) > 1
        else (f"Sección {exam_sections_display}" if exam_sections_display else "Sección —")
    )

    pending_submissions_ordered = sorted(
        (
            submission
            for submission in submissions
            if submission.status == SubmissionStatus.SUBMITTED
        ),
        key=lambda sub: (
            (sub.student.last_name or "").lower(),
            (sub.student.first_name or "").lower(),
            sub.pk,
        ),
    )
    graded_submissions_ordered = sorted(
        (
            submission
            for submission in submissions
            if submission.status == SubmissionStatus.GRADED
        ),
        key=lambda sub: (
            (sub.student.last_name or "").lower(),
            (sub.student.first_name or "").lower(),
            sub.pk,
        ),
    )
    first_gradable = (
        pending_submissions_ordered[0]
        if pending_submissions_ordered
        else (graded_submissions_ordered[0] if graded_submissions_ordered else None)
    )
    direct_grade_url = (
        reverse("assessments:submission_grade", args=[exam.pk, first_gradable.pk])
        if first_gradable is not None
        else reverse("assessments:exam_grade_direct", args=[exam.pk])
    )

    server_now = timezone.now()
    closing_deadline = None
    closing_remaining_seconds = None
    if exam.state == ExamState.DEPLOYED and not exam.is_manually_locked:
        try:
            closing_deadline = exam_global_deadline(exam)
        except Exception:
            closing_deadline = exam.end_window
        if closing_deadline is not None:
            closing_remaining_seconds = max(
                0, int((closing_deadline - server_now).total_seconds())
            )

    context = {
        "exam": exam,
        "can_close_exam": exam.can_close,
        "exam_section_list": exam_section_list,
        "exam_sections_display": exam_sections_display,
        "exam_sections_label": exam_sections_label,
        "direct_grade_url": direct_grade_url,
        "has_gradable_submissions": first_gradable is not None,
        "now": server_now,
        "server_now": server_now,
        "closing_deadline": closing_deadline,
        "closing_remaining_seconds": closing_remaining_seconds,
        "question_rows": question_rows,
        "question_count": len(questions),
        "submissions": submissions,
        "test_submissions": test_submissions,
        "test_submission_count": len(test_submissions),
        "sections": sections,
        "section_rows": section_rows,
        "orphan_question_rows": orphan_question_rows,
        "trash_retention_days": TRASH_RETENTION_DAYS,
        "section_form": ExamSectionForm(),
        "question_form": QuestionForm(section_choices=section_choices),
        "media_form": ExamMediaForm(
            section_choices=section_choices,
            question_choices=question_choices,
        ),
        "general_media": general_media,
        "available_students": available_students,
        "roster_entries": roster_entries,
        "roster_card_rows": roster_card_rows,
        "monitor_url": reverse("assessments:exam_monitor_api", args=[exam.pk]),
        "export_csv_url": reverse("assessments:exam_export_csv", args=[exam.pk]),
        "stats_url": (
            f"{reverse('assessments:educator_stats')}?completo=1&examen={exam.pk}"
        ),
        "pending_submissions": [
            submission
            for submission in submissions
            if submission.status == SubmissionStatus.SUBMITTED
        ],
        "roster_groups": _roster_groups(exam),
        "total_points": total_points,
        "total_points_es": total_points_es,
        "effective_max_points": effective_max_points,
        "effective_max_points_es": effective_max_points_es,
        "max_score": effective_max_points,
        "max_score_es": effective_max_points_es,
        "scale_max_points": effective_max_points,
        "can_publish_exam": can_publish_exam,
        "publish_blocker": publish_blocker or "",
        "public_url": public_url,
        "roster_count": len(roster_card_rows),
        "submission_count": len(submissions),
        "submitted_count": sum(
            1
            for submission in submissions
            if submission.status == SubmissionStatus.SUBMITTED
        ),
        "in_progress_count": sum(
            1
            for submission in submissions
            if submission.status == SubmissionStatus.IN_PROGRESS
        ),
        "graded_count": sum(
            1
            for submission in submissions
            if submission.status == SubmissionStatus.GRADED
        ),
    }
    return render(request, "educator/exam_detail.html", context)


@role_required(UserRole.EDUCATOR)
@require_POST
def section_create(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    form = ExamSectionForm(request.POST)
    if form.is_valid():
        try:
            create_section(
                exam=exam,
                educator=request.user,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Sección agregada.")
    else:
        messages.error(request, "Revisa los datos de la sección.")
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def section_update(request, pk):
    section = get_object_or_404(
        ExamSection,
        pk=pk,
        exam__creator=request.user,
    )
    form = ExamSectionForm(request.POST, prefix=f"section-{pk}")
    if form.is_valid():
        try:
            update_section(
                section=section,
                educator=request.user,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Sección actualizada.")
    else:
        messages.error(request, "Revisa los datos de la sección.")
    return redirect("assessments:exam_detail", pk=section.exam_id)


@role_required(UserRole.EDUCATOR)
@require_POST
def section_delete(request, pk):
    section = get_object_or_404(
        ExamSection,
        pk=pk,
        exam__creator=request.user,
    )
    try:
        delete_section(section=section, educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Sección eliminada; su contenido se movió a General.")
    return redirect("assessments:exam_detail", pk=section.exam_id)


@role_required(UserRole.EDUCATOR)
@require_POST
def section_reorder(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    ordered_ids = [value for value in request.POST.get("order", "").split(",") if value]
    try:
        reorder_sections(exam=exam, educator=request.user, ordered_ids=ordered_ids)
    except (InvalidExam, OperationNotAllowed) as exc:
        messages.error(request, str(exc))
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def question_create(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    form = QuestionForm(
        request.POST,
        section_choices=_section_choices(exam),
    )
    if form.is_valid():
        payload = form.question_data()
        payload["section_id"] = request.POST.get("section") or None
        try:
            create_question(
                exam=exam,
                educator=request.user,
                section=payload["section_id"],
                question_data=payload,
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Pregunta agregada.")
    else:
        messages.error(request, "Revisa los datos de la pregunta.")
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def question_update(request, pk):
    question = get_object_or_404(
        Question,
        pk=pk,
        exam__creator=request.user,
    )
    form = QuestionForm(
        request.POST,
        prefix=f"question-{pk}",
        section_choices=_section_choices(question.exam),
    )
    if form.is_valid():
        payload = form.question_data()
        payload["section_id"] = request.POST.get(f"question-{pk}-section") or None
        try:
            update_question(
                question=question,
                educator=request.user,
                section=payload["section_id"],
                question_data=payload,
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Pregunta actualizada.")
    else:
        messages.error(request, "Revisa los datos de la pregunta.")
    return redirect("assessments:exam_detail", pk=question.exam_id)


@role_required(UserRole.EDUCATOR)
@require_POST
def question_delete(request, pk):
    question = get_object_or_404(
        Question,
        pk=pk,
        exam__creator=request.user,
    )
    try:
        delete_question(question=question, educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Pregunta eliminada.")
    return redirect("assessments:exam_detail", pk=question.exam_id)


@role_required(UserRole.EDUCATOR)
@require_POST
def question_reorder(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    ordered_ids = [value for value in request.POST.get("order", "").split(",") if value]
    try:
        reorder_questions(exam=exam, educator=request.user, ordered_ids=ordered_ids)
    except (InvalidExam, OperationNotAllowed) as exc:
        messages.error(request, str(exc))
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def media_create(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    form = ExamMediaForm(
        request.POST,
        request.FILES,
        section_choices=_section_choices(exam),
        question_choices=[
            (str(question.pk), f"{question.order_index}. {question.prompt_content[:60]}")
            for question in exam.questions.all()
        ],
    )
    if form.is_valid():
        try:
            create_media(
                exam=exam,
                educator=request.user,
                section_id=form.cleaned_data["section"] or None,
                question_id=form.cleaned_data["question"] or None,
                media_type=form.cleaned_data["media_type"],
                title=form.cleaned_data["title"],
                url=form.cleaned_data["url"],
                uploaded_file=form.cleaned_data.get("file"),
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Material multimedia agregado.")
    else:
        messages.error(request, "Revisa los datos del material multimedia.")
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def media_update(request, pk):
    media = get_object_or_404(
        ExamMedia,
        pk=pk,
        exam__creator=request.user,
    )
    form = ExamMediaForm(
        request.POST,
        request.FILES,
        prefix=f"media-{pk}",
        section_choices=_section_choices(media.exam),
        question_choices=[
            (str(question.pk), f"{question.order_index}. {question.prompt_content[:60]}")
            for question in media.exam.questions.all()
        ],
    )
    if form.is_valid():
        try:
            update_media(
                media=media,
                educator=request.user,
                title=form.cleaned_data["title"],
                url=form.cleaned_data["url"],
                uploaded_file=form.cleaned_data.get("file"),
            )
        except OperationNotAllowed as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Material multimedia actualizado.")
    else:
        messages.error(request, "Revisa los datos del material multimedia.")
    return redirect("assessments:exam_detail", pk=media.exam_id)


@role_required(UserRole.EDUCATOR)
@require_POST
def media_delete(request, pk):
    media = get_object_or_404(
        ExamMedia,
        pk=pk,
        exam__creator=request.user,
    )
    try:
        delete_media(media=media, educator=request.user)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Material multimedia eliminado.")
    return redirect("assessments:exam_detail", pk=media.exam_id)


@role_required(UserRole.EDUCATOR)
def educator_monitor_api(request):
    grade_filter = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
    section_filter = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
    payload = _educator_monitor_payload(
        request.user,
        grade_filter=grade_filter,
        section_filter=section_filter,
    )
    response = JsonResponse(payload)
    response["Cache-Control"] = "no-store"
    return response


@role_required(UserRole.EDUCATOR)
def exam_monitor_api(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    close_expired_submissions(exam=exam)
    response = JsonResponse(_monitor_payload(exam))
    response["Cache-Control"] = "no-store"
    return response


@role_required(UserRole.EDUCATOR)
@require_POST
def roster_assign(request, pk):
    exam = get_object_or_404(Exam.objects.active(), pk=pk, creator=request.user)
    student = get_object_or_404(Student, pk=request.POST.get("student_id"))
    try:
        _, created = assign_roster(actor=request.user, exam=exam, student=student)
    except (InvalidExam, OperationNotAllowed) as exc:
        messages.error(request, str(exc))
    else:
        message = "Estudiante agregado al examen." if created else "El estudiante ya estaba en el examen."
        messages.success(request, message)
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
@require_POST
def roster_remove(request, pk):
    entry = get_object_or_404(
        ExamList,
        pk=pk,
        exam__creator=request.user,
    )
    try:
        remove_roster(actor=request.user, entry=entry)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Estudiante retirado del examen.")
    return redirect("assessments:exam_detail", pk=entry.exam_id)


@role_required(UserRole.ADMIN, UserRole.EDUCATOR)
@require_POST
def student_save(request):
    raw_id = request.POST.get("student_id")
    if not raw_id:
        for key in request.POST:
            if key.startswith("student-") and key.endswith("-student_id"):
                raw_id = request.POST.get(key)
                break
    prefix = f"student-{raw_id}" if raw_id else None
    form = StudentForm(request.POST, prefix=prefix)
    student = None
    if raw_id:
        student = Student.objects.filter(pk=raw_id).first()
    if form.is_valid():
        try:
            save_student(
                actor=request.user,
                student=student,
                id_number=form.cleaned_data["id_number"],
                first_name=form.cleaned_data["first_name"],
                last_name=form.cleaned_data["last_name"],
                grade=form.cleaned_data["grade"],
                section=form.cleaned_data["section"],
            )
        except (InvalidExam, OperationNotAllowed) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Estudiante guardado.")
    else:
        messages.error(request, "Revisa los datos del estudiante.")

    grade = (form.cleaned_data.get("grade") or "").strip() if form.is_valid() else ""
    section = (form.cleaned_data.get("section") or "").strip() if form.is_valid() else ""
    return redirect(f"{reverse('assessments:roster')}?grade={grade}&section={section}")


@role_required(UserRole.ADMIN, UserRole.EDUCATOR)
@require_POST
def student_delete(request, pk):
    student = get_object_or_404(Student, pk=pk)
    grade = student.grade
    section = student.section
    try:
        delete_student(actor=request.user, student=student)
    except OperationNotAllowed as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Estudiante retirado de la vista.")
    return redirect(f"{reverse('assessments:roster')}?grade={grade}&section={section}")


@role_required(UserRole.EDUCATOR)
def educator_grade_direct(request):
    grade_filter = (request.GET.get("grado") or request.GET.get("grade") or "").strip()
    section_filter = (request.GET.get("seccion") or request.GET.get("section") or "").strip()
    if grade_filter.upper() == "ALL":
        grade_filter = ""
    if section_filter.upper() == "ALL":
        section_filter = ""

    base_exams = Exam.objects.active().filter(creator=request.user).order_by("-created_at", "-pk")
    scoped_exams = base_exams
    if grade_filter:
        scoped_exams = scoped_exams.filter(grade=grade_filter)
    if section_filter:
        scoped_exams = scoped_exams.filter(_section_filter_q(section_filter))

    def _pick_submission(exam_qs):
        exam_ids = list(exam_qs.values_list("pk", flat=True))
        if not exam_ids:
            return None
        for ex in Exam.objects.filter(pk__in=exam_ids):
            close_expired_submissions(exam=ex)
        pending = (
            Submission.objects.filter(
                exam_id__in=exam_ids,
                is_test=False,
                status=SubmissionStatus.SUBMITTED,
            )
            .select_related("student", "exam")
            .order_by("-exam__created_at", "student__last_name", "student__first_name", "pk")
            .first()
        )
        if pending is not None:
            return pending
        return (
            Submission.objects.filter(
                exam_id__in=exam_ids,
                is_test=False,
                status=SubmissionStatus.GRADED,
            )
            .select_related("student", "exam")
            .order_by("-exam__created_at", "student__last_name", "student__first_name", "pk")
            .first()
        )

    target_submission = _pick_submission(scoped_exams)
    if target_submission is None and (grade_filter or section_filter):
        target_submission = _pick_submission(base_exams)

    if target_submission is not None:
        return redirect(
            "assessments:submission_grade",
            pk=target_submission.exam_id,
            submission_id=target_submission.pk,
        )

    messages.info(
        request,
        "Aún no hay entregas listas para calificar.",
    )
    from urllib.parse import urlencode

    back_params = {"vista": "evaluaciones", "subvista": "monitoreo"}
    if grade_filter:
        back_params["grado"] = grade_filter
    if section_filter:
        back_params["seccion"] = section_filter
    return redirect(f"{reverse('assessments:educator_dashboard')}?{urlencode(back_params)}")


@role_required(UserRole.EDUCATOR)
def exam_grade_direct(request, pk):
    exam = Exam.objects.active().filter(pk=pk, creator=request.user).first()
    if exam is None:
        trashed_redirect = _redirect_if_exam_trashed_for_educator(request, pk)
        if trashed_redirect is not None:
            return trashed_redirect
        raise Http404("No Exam matches the given query.")
    close_expired_submissions(exam=exam)
    first_pending = (
        Submission.objects.filter(
            exam=exam,
            is_test=False,
            status=SubmissionStatus.SUBMITTED,
        )
        .select_related("student")
        .order_by("student__last_name", "student__first_name", "pk")
        .first()
    )
    target_submission = first_pending or (
        Submission.objects.filter(
            exam=exam,
            is_test=False,
            status=SubmissionStatus.GRADED,
        )
        .select_related("student")
        .order_by("student__last_name", "student__first_name", "pk")
        .first()
    )
    if target_submission is not None:
        return redirect(
            "assessments:submission_grade",
            pk=exam.pk,
            submission_id=target_submission.pk,
        )
    messages.info(
        request,
        "Esta evaluación aún no tiene entregas listas para calificar.",
    )
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.EDUCATOR)
def submission_grade(request, pk, submission_id):
    exam = Exam.objects.active().filter(pk=pk, creator=request.user).first()
    if exam is None:
        trashed_redirect = _redirect_if_exam_trashed_for_educator(request, pk)
        if trashed_redirect is not None:
            return trashed_redirect
        raise Http404("No Exam matches the given query.")
    close_expired_submissions(exam=exam)
    submission = (
        Submission.objects.select_related("student", "tested_by", "exam")
        .filter(pk=submission_id, exam=exam)
        .first()
    )
    if submission is None:
        fallback_sub = (
            Submission.objects.filter(
                exam=exam,
                is_test=False,
                status=SubmissionStatus.SUBMITTED,
            )
            .order_by("student__last_name", "student__first_name", "pk")
            .first()
            or Submission.objects.filter(
                exam=exam,
                is_test=False,
                status=SubmissionStatus.GRADED,
            )
            .order_by("student__last_name", "student__first_name", "pk")
            .first()
        )
        messages.info(
            request,
            "La entrega solicitada ya no existe o fue eliminada.",
        )
        if fallback_sub is not None:
            return redirect(
                "assessments:submission_grade",
                pk=exam.pk,
                submission_id=fallback_sub.pk,
            )
        return redirect("assessments:exam_detail", pk=exam.pk)
    single_student_mode = (
        request.GET.get("single") == "1"
        or request.POST.get("single") == "1"
    )
    if submission.status == SubmissionStatus.IN_PROGRESS:
        messages.error(request, "Esta entrega aún está en curso.")
        return redirect("assessments:exam_detail", pk=exam.pk)

    breakdown = compute_submission_breakdown(submission, backfill=True)
    answer_rows = breakdown["rows"]
    total_points = breakdown["raw_max"]
    effective_max_points = breakdown["max_score"]
    total_points_es = format_spanish_score(total_points)
    effective_max_points_es = format_spanish_score(effective_max_points)
    auto_earned_total = breakdown["auto_earned_total"]
    auto_max_total = breakdown["auto_max_total"]
    auto_question_count = breakdown["auto_question_count"]
    manual_earned_total = breakdown["manual_earned_total"]
    manual_max_total = breakdown["manual_max_total"]
    manual_question_count = breakdown["manual_question_count"]
    initial_score = breakdown["final_grade"]
    final_score_locked = True

    posted_manual_scores = {}
    posted_auto_override = False
    if request.method == "POST":
        for row in answer_rows:
            field_key = f"manual_score_{row['question'].pk}"
            if field_key in request.POST:
                if row["needs_manual"]:
                    posted_manual_scores[str(row["question"].pk)] = request.POST.get(
                        field_key, ""
                    )
                else:
                    posted_auto_override = True

    post_data = None
    if request.method == "POST":
        post_data = request.POST.copy()
        if manual_question_count == 0:
            post_data["final_score"] = str(breakdown["final_grade"])
        elif "final_score" in post_data:
            raw_final = (post_data.get("final_score") or "").strip()
            if raw_final:
                post_data["final_score"] = raw_final.replace(",", ".")
        if posted_manual_scores and not (post_data.get("final_score") or "").strip():
            post_data["final_score"] = str(initial_score)

    form = GradeSubmissionForm(
        post_data,
        initial={
            "final_score": format_spanish_score(initial_score),
            "feedback": submission.feedback,
        },
        max_score=effective_max_points,
        readonly_final=final_score_locked,
        allow_zero_auto=(manual_question_count == 0),
    )

    if request.method == "POST" and form.is_valid():
        try:
            if posted_auto_override:
                raise InvalidGrade(
                    "Las preguntas de calificación automática están bloqueadas y no admiten modificación manual."
                )
            if manual_question_count == 0:
                grade_submission(
                    submission=submission,
                    educator=request.user,
                    score=None,
                    feedback=form.cleaned_data["feedback"],
                )
            else:
                use_manual_map = False
                if posted_manual_scores:
                    parsed_manual_sum = Decimal("0.00")
                    for raw_val in posted_manual_scores.values():
                        if raw_val is None or str(raw_val).strip() == "":
                            raise InvalidGrade(
                                "No se puede guardar la calificación con 0 o campo vacío en una pregunta. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20)."
                            )
                        parsed_pts = _parse_strict_score_input(
                            raw_val, allow_three_int_digits=True
                        )
                        if parsed_pts < MIN_QUESTION_POINTS:
                            raise InvalidGrade(
                                "No se puede guardar la calificación con 0 o 0,00 en una pregunta. Asigna al menos 0,10 puntos (ej. 0,10 o 0,20)."
                            )
                        parsed_manual_sum += parsed_pts
                    posted_final = form.cleaned_data["final_score"].quantize(Decimal("0.01"))
                    expected_from_inputs = calculate_proportional_grade(
                        auto_earned_total + parsed_manual_sum,
                        total_points,
                        effective_max_points,
                    )
                    raw_final_posted = (request.POST.get("final_score") or "").strip()
                    if (
                        final_score_locked
                        or not raw_final_posted
                        or posted_final == expected_from_inputs
                        or parsed_manual_sum.quantize(Decimal("0.01"))
                        != manual_earned_total.quantize(Decimal("0.01"))
                    ):
                        use_manual_map = True

                if use_manual_map:
                    grade_submission(
                        submission=submission,
                        educator=request.user,
                        manual_scores=posted_manual_scores,
                        feedback=form.cleaned_data["feedback"],
                    )
                else:
                    grade_submission(
                        submission=submission,
                        educator=request.user,
                        score=form.cleaned_data["final_score"],
                        feedback=form.cleaned_data["feedback"],
                    )
        except (InvalidGrade, OperationNotAllowed) as exc:
            form.add_error(None, str(exc))
            for row in answer_rows:
                qid_str = str(row["question"].pk)
                if qid_str in posted_manual_scores:
                    row["display_manual_score"] = posted_manual_scores[qid_str]
                    row["display_manual_score_es"] = posted_manual_scores[qid_str]
        else:
            if single_student_mode:
                messages.success(
                    request,
                    "Calificación de prueba guardada." if submission.is_test else "Calificación guardada.",
                )
                return redirect("assessments:exam_detail", pk=exam.pk)
            next_qs = (
                Submission.objects.filter(
                    exam=exam,
                    is_test=submission.is_test,
                    status=SubmissionStatus.SUBMITTED,
                )
                .exclude(pk=submission.pk)
            )
            next_ungraded = (
                next_qs.order_by("-started_at", "pk").first()
                if submission.is_test
                else next_qs.order_by("student__last_name", "student__first_name", "pk").first()
            )
            if next_ungraded is not None:
                messages.success(
                    request,
                    f"Calificación guardada ({submission.participant_name}). "
                    f"Mostrando siguiente {'prueba' if submission.is_test else 'entrega'} pendiente.",
                )
                return redirect(
                    "assessments:submission_grade",
                    pk=exam.pk,
                    submission_id=next_ungraded.pk,
                )
            messages.success(
                request,
                "Calificación de prueba guardada." if submission.is_test else "Calificación guardada.",
            )
            return redirect("assessments:exam_detail", pk=exam.pk)

    raw_queue_status = (request.GET.get("status") or "all").strip().lower()
    queue_status = raw_queue_status if raw_queue_status in ("all", "pending", "graded") else "all"
    queue_query = (request.GET.get("q") or "").strip()

    gradable_qs = (
        Submission.objects.filter(
            exam=exam,
            is_test=submission.is_test,
            status__in=(SubmissionStatus.SUBMITTED, SubmissionStatus.GRADED),
        )
        .select_related("student", "tested_by")
    )
    gradable_submissions = list(
        gradable_qs.order_by("-started_at", "pk")
        if submission.is_test
        else gradable_qs.order_by("student__last_name", "student__first_name", "pk")
    )
    gradable_pending_count = 0
    gradable_graded_count = 0
    for item_sub in gradable_submissions:
        item_sub.final_score_es = (
            format_spanish_score(item_sub.final_score)
            if item_sub.final_score is not None
            else None
        )
        item_sub.max_score_es = format_spanish_score(
            item_sub.target_max_score
            if item_sub.target_max_score is not None
            else effective_max_points
        )
        is_graded_item = item_sub.status == SubmissionStatus.GRADED
        if is_graded_item:
            gradable_graded_count += 1
        else:
            gradable_pending_count += 1
        item_sub.status_filter_key = "graded" if is_graded_item else "pending"
        item_sub.status_badge_label = "Calificada" if is_graded_item else "Pendiente"
        raw_student_id = (
            item_sub.student.id_number
            if (not item_sub.is_test and item_sub.student_id and item_sub.student.id_number)
            else ""
        )
        item_sub.student_id_display = format_id_number(raw_student_id) if raw_student_id else ""
        item_sub.search_blob = " ".join(
            part
            for part in (
                item_sub.participant_name,
                item_sub.student_id_display,
                normalize_id_number(raw_student_id) if raw_student_id else "",
                item_sub.status_badge_label,
            )
            if part
        ).lower()

    gradable_total_count = len(gradable_submissions)
    gradable_exams_switcher = []
    if not submission.is_test:
        switcher_qs = (
            Exam.objects.active()
            .filter(creator=request.user)
            .annotate(
                gradable_total=Count(
                    "submissions",
                    filter=Q(
                        submissions__is_test=False,
                        submissions__status__in=(
                            SubmissionStatus.SUBMITTED,
                            SubmissionStatus.GRADED,
                        ),
                    ),
                ),
                gradable_pending=Count(
                    "submissions",
                    filter=Q(
                        submissions__is_test=False,
                        submissions__status=SubmissionStatus.SUBMITTED,
                    ),
                ),
                gradable_graded=Count(
                    "submissions",
                    filter=Q(
                        submissions__is_test=False,
                        submissions__status=SubmissionStatus.GRADED,
                    ),
                ),
            )
            .filter(Q(pk=exam.pk) | Q(gradable_total__gt=0))
            .order_by("-created_at", "-pk")
        )
        for sw_exam in switcher_qs:
            gradable_exams_switcher.append(
                {
                    "id": sw_exam.pk,
                    "title": sw_exam.title,
                    "grade": sw_exam.grade,
                    "section": display_exam_sections(sw_exam.section) if sw_exam.section else "",
                    "total_count": sw_exam.gradable_total,
                    "pending_count": sw_exam.gradable_pending,
                    "graded_count": sw_exam.gradable_graded,
                    "grade_url": reverse("assessments:exam_grade_direct", args=[sw_exam.pk]),
                    "is_current": sw_exam.pk == exam.pk,
                }
            )
    can_grade_points = (
        bool(answer_rows)
        and total_points >= MIN_QUESTION_POINTS
        and all(
            row["question"].max_points is not None
            and Decimal(str(row["question"].max_points)) >= MIN_QUESTION_POINTS
            for row in answer_rows
        )
    )
    context = {
        "exam": exam,
        "submission": submission,
        "single_student_mode": single_student_mode,
        "gradable_submissions": gradable_submissions,
        "gradable_total_count": gradable_total_count,
        "gradable_pending_count": gradable_pending_count,
        "gradable_graded_count": gradable_graded_count,
        "gradable_exams_switcher": gradable_exams_switcher,
        "queue_status": queue_status,
        "queue_query": queue_query,
        "answer_rows": answer_rows,
        "form": form,
        "total_points": total_points,
        "total_points_es": total_points_es,
        "raw_earned_points": breakdown["raw_earned"],
        "raw_earned_points_es": breakdown["raw_earned_es"],
        "raw_max_points": breakdown["raw_max"],
        "raw_max_points_es": breakdown["raw_max_es"],
        "effective_max_points": effective_max_points,
        "effective_max_points_es": effective_max_points_es,
        "max_score": effective_max_points,
        "max_score_es": effective_max_points_es,
        "scale_max_points": effective_max_points,
        "can_grade_points": can_grade_points,
        "auto_earned_total": auto_earned_total,
        "auto_max_total": auto_max_total,
        "auto_question_count": auto_question_count,
        "manual_earned_total": manual_earned_total,
        "manual_max_total": manual_max_total,
        "manual_question_count": manual_question_count,
        "final_score_locked": final_score_locked,
    }
    return render(request, "educator/submission_grade.html", context)


def _find_exam(link_token):
    return Exam.objects.active().filter(link_token=link_token).first()


def _render_unavailable(request, message, exam=None, status=410):
    return render(
        request,
        "student/unavailable.html",
        {"message": message, "exam": exam},
        status=status,
    )


_RECEIPT_SIGNER = Signer(salt="loyola.exam.receipt.v1")


def _make_receipt_token(exam, submission):
    if submission is None:
        return ""
    payload = f"{exam.pk}:{submission.pk}:{submission.student_id or 0}"
    return _RECEIPT_SIGNER.sign(payload)


def _resolve_receipt_submission(exam, raw_token):
    token = (raw_token or "").strip()
    if not token:
        return None
    try:
        unsigned = _RECEIPT_SIGNER.unsign(token)
        exam_id_s, sub_id_s, stu_id_s = unsigned.split(":", 2)
        if int(exam_id_s) != exam.pk:
            return None
        sub_id = int(sub_id_s)
        stu_id = int(stu_id_s)
    except (BadSignature, ValueError, TypeError):
        return None
    qs = Submission.objects.select_related("exam", "student").filter(
        pk=sub_id,
        exam=exam,
        is_test=False,
    )
    if stu_id:
        qs = qs.filter(student_id=stu_id)
    return qs.first()


def _clear_attempt_session(session, exam, *, completed_submission=None):
    if session is None or exam is None:
        return
    session.pop(attempt_session_key(exam.pk), None)
    if completed_submission is not None:
        session[completed_attempt_session_key(exam.pk)] = completed_submission.pk


def _complete_url(exam, submission=None):
    return reverse(
        "assessments:student_complete",
        args=[exam.link_token],
    )


def _answers_from_request(request):
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidAnswer("El contenido JSON no es válido.") from exc

    if not isinstance(data, dict):
        raise InvalidAnswer("El contenido JSON no es válido.")

    answers = data.get("answers", {})
    if not isinstance(answers, dict):
        raise InvalidAnswer("Las respuestas deben enviarse como un objeto.")
    return answers


def _unavailable_reason(exam):
    if exam.state == ExamState.DRAFT:
        return "Esta evaluación todavía no ha sido publicada."
    if exam.state == ExamState.CLOSED or exam.is_time_expired:
        return "Esta evaluación ha finalizado."
    if exam.is_manually_locked:
        return "El docente ha bloqueado esta evaluación."
    if timezone.now() < exam.start_window:
        return "Esta evaluación todavía no ha comenzado."
    return "Esta evaluación ha finalizado."


def _apply_no_store_headers(response):
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


@never_cache
def student_entry(request, link_token):
    exam = _find_exam(link_token)
    if exam is None:
        return _apply_no_store_headers(
            _render_unavailable(
                request,
                "Este enlace de evaluación no es válido.",
                status=404,
            )
        )

    existing_submission = get_session_submission(request.session, exam)
    if existing_submission is not None:
        if existing_submission.status == SubmissionStatus.IN_PROGRESS:
            if ensure_attempt_open_state(existing_submission):
                return _apply_no_store_headers(
                    redirect("assessments:student_take", link_token=exam.link_token)
                )
            _clear_attempt_session(
                request.session, exam, completed_submission=existing_submission
            )
            return _apply_no_store_headers(
                redirect(_complete_url(exam, existing_submission))
            )
        # Release any lingering browser-wide active-attempt pointer once an attempt is
        # submitted/graded so subsequent students (e.g., Section B on the same PC) can open entry.
        _clear_attempt_session(
            request.session, exam, completed_submission=existing_submission
        )

    if not exam.is_active or timezone.now() >= exam_global_deadline(exam):
        return _apply_no_store_headers(
            _render_unavailable(
                request,
                _unavailable_reason(exam),
                exam=exam,
            )
        )

    if not exam.questions.exists():
        return _apply_no_store_headers(
            _render_unavailable(
                request,
                "Esta evaluación todavía no tiene preguntas.",
                exam=exam,
            )
        )

    form = CedulaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            start_attempt(
                exam=exam,
                cedula=form.cleaned_data["cedula"],
                session=request.session,
            )
        except ExamUnavailable as exc:
            form.add_error(None, str(exc))
        except RosterAccessDenied as exc:
            form.add_error("cedula", str(exc))
        else:
            messages.success(
                request,
                "Tu intento ha comenzado. El cronómetro está en marcha.",
            )
            return _apply_no_store_headers(
                redirect("assessments:student_take", link_token=exam.link_token)
            )

    return _apply_no_store_headers(
        render(
            request,
            "student/entry.html",
            {"exam": exam, "form": form},
        )
    )


def _build_take_context(
    exam,
    submission,
    questions,
    *,
    heartbeat_url,
    submit_url,
    complete_url,
    local_storage_key,
    is_test_mode=False,
    exam_detail_url="",
    test_exam_token="",
):
    answer_map = {
        answer.question_id: answer
        for answer in submission.answers.all()
    }
    media_rows = list(exam.media.select_related("section", "question"))
    question_rows = []
    for index, question in enumerate(questions, start=1):
        answer = answer_map.get(question.pk)
        payload = question.correct_answer_payload or {}
        ui_type = str(payload.get("ui_type") or "").strip().lower()
        type_display = question.get_question_type_display()
        if question.question_type == QuestionType.MULTIPLE_CHOICE:
            if choice_is_multi(payload):
                ui_type = ui_type or "multiple"
                type_display = "Selección múltiple"
            else:
                ui_type = ui_type or "simple"
                type_display = "Selección simple"
        elif question.question_type == QuestionType.SHORT_ANSWER and ui_type == "fill":
            type_display = "Rellenar espacios"
        elif question.question_type == QuestionType.ESSAY and ui_type == "dragdrop":
            type_display = "Arrastrar y soltar"
        elif question.question_type == QuestionType.ESSAY and ui_type == "matching":
            type_display = "Emparejamiento"

        row_data = {
            "id": question.pk,
            "number": index,
            "type": question.question_type,
            "ui_type": ui_type,
            "type_display": type_display,
            "prompt": question.prompt_content,
            "max_points": question.max_points,
            "max_points_es": format_spanish_score(question.max_points),
            "section_id": question.section_id,
            "section_title": question.section.title if question.section_id else "General",
            "media": [
                media for media in media_rows if media.question_id == question.pk
            ],
            "options": choice_options(question.correct_answer_payload)
            if question.question_type == QuestionType.MULTIPLE_CHOICE
            else [],
            "value": response_value(
                answer.student_response_payload if answer is not None else {}
            ),
        }

        if ui_type == "dragdrop":
            items = payload.get("items", [])
            targets = payload.get("targets", [])
            saved_mapping = {}
            if answer and answer.student_response_payload:
                try:
                    saved_mapping = answer.student_response_payload.get("value", {})
                    if isinstance(saved_mapping, str):
                        saved_mapping = json.loads(saved_mapping)
                except (json.JSONDecodeError, AttributeError):
                    saved_mapping = {}
            if not isinstance(saved_mapping, dict):
                saved_mapping = {}

            if not items or not targets:
                pairs = _api_pair_rows(payload.get("pairs"))
                items = [
                    {"id": f"i{idx}", "text": pair["left"]}
                    for idx, pair in enumerate(pairs, start=1)
                    if pair.get("left")
                ]
                targets = [
                    {"id": f"t{idx}", "label": pair["right"]}
                    for idx, pair in enumerate(pairs, start=1)
                    if pair.get("right")
                ]
                normalized_mapping = {}
                text_to_target = {str(t["label"]).strip(): t["id"] for t in targets}
                text_to_item = {str(i["text"]).strip(): i["id"] for i in items}
                for k, v in saved_mapping.items():
                    target_id = text_to_target.get(str(k).strip(), str(k).strip())
                    item_id = text_to_item.get(str(v).strip(), str(v).strip())
                    if target_id and item_id:
                        normalized_mapping[target_id] = item_id
                saved_mapping = normalized_mapping

            filled_items = {}
            for target_id, item_id in saved_mapping.items():
                for item in items:
                    if item.get("id") == item_id:
                        filled_items[target_id] = item
                        break

            row_data["dragdrop_items"] = items
            row_data["dragdrop_targets"] = [
                {**target, "filled_item": filled_items.get(target.get("id"))}
                for target in targets
            ]
            row_data["dragdrop_total"] = len(targets)
            row_data["dragdrop_placed_count"] = sum(
                1 for target in row_data["dragdrop_targets"] if target.get("filled_item")
            )

        elif ui_type == "matching":
            pairs = _api_pair_rows(payload.get("pairs"))
            items_a = [
                {"id": f"a{idx}", "text": pair["left"]}
                for idx, pair in enumerate(pairs, start=1)
                if pair.get("left")
            ]
            items_b = [
                {"id": f"b{idx}", "text": pair["right"]}
                for idx, pair in enumerate(pairs, start=1)
                if pair.get("right")
            ]

            row_data["matching_items_a"] = items_a
            row_data["matching_items_b"] = items_b

        elif question.question_type == QuestionType.SHORT_ANSWER and ui_type == "fill":
            raw_options = payload.get("options") or []
            options = []
            for opt_index, raw_option in enumerate(raw_options):
                if isinstance(raw_option, dict):
                    text = str(raw_option.get("text") or "").strip()
                else:
                    text = str(raw_option).strip()
                if text:
                    options.append({"key": option_letter(opt_index), "text": text})
            row_data["options"] = options

        question_rows.append(row_data)

    section_media_map = {}
    for section in exam.sections.order_by("order_index", "pk"):
        section_media_map[section.pk] = [
            media
            for media in media_rows
            if media.section_id == section.pk and media.question_id is None
        ]
    section_rows = [
        {
            "section": section,
            "media": section_media_map.get(section.pk, []),
        }
        for section in exam.sections.order_by("order_index", "pk")
    ]
    general_media = [
        media
        for media in media_rows
        if media.section_id is None and media.question_id is None
    ]

    section_ids_with_questions = {row["section_id"] for row in question_rows}
    ordered_sections = list(exam.sections.order_by("order_index", "pk"))
    orphan_media_before_section = {}
    pending_orphan_media = []
    for section in ordered_sections:
        sec_media = section_media_map.get(section.pk, [])
        if section.pk not in section_ids_with_questions:
            if sec_media:
                pending_orphan_media.extend(sec_media)
        elif pending_orphan_media:
            orphan_media_before_section[section.pk] = list(pending_orphan_media)
            pending_orphan_media = []

    total_q = len(question_rows)
    for idx, row in enumerate(question_rows):
        prev_sec = question_rows[idx - 1]["section_id"] if idx > 0 else object()
        is_first_in_section = row["section_id"] != prev_sec

        sec_media = section_media_map.get(row["section_id"], [])
        carried_media = (
            orphan_media_before_section.get(row["section_id"], [])
            if is_first_in_section
            else []
        )
        leading_media = []
        if idx == 0 and general_media:
            leading_media.extend(general_media)
        if carried_media:
            leading_media.extend(carried_media)
        if is_first_in_section and sec_media:
            leading_media.extend(sec_media)
        if idx == total_q - 1 and pending_orphan_media:
            leading_media.extend(pending_orphan_media)

        has_group_media = (
            bool(sec_media)
            or bool(carried_media)
            or (idx == 0 and bool(general_media))
            or (idx == total_q - 1 and bool(pending_orphan_media))
        )
        prev_has_sec_media = (
            idx > 0
            and question_rows[idx - 1]["section_id"] == row["section_id"]
            and bool(sec_media)
        )
        next_has_sec_media = (
            idx + 1 < total_q
            and question_rows[idx + 1]["section_id"] == row["section_id"]
            and bool(sec_media)
        )

        row["leading_media"] = leading_media
        row["in_media_group"] = has_group_media
        starts_group = has_group_media and (not prev_has_sec_media or bool(leading_media))
        row["starts_media_group"] = starts_group
        row["ends_media_group"] = has_group_media and not next_has_sec_media
        if starts_group and idx > 0 and question_rows[idx - 1]["in_media_group"]:
            question_rows[idx - 1]["ends_media_group"] = True

    now = timezone.now()
    deadline = effective_deadline(submission)
    total_points = (
        exam.questions.aggregate(total=Sum("max_points"))["total"]
        or Decimal("0.00")
    )
    exam_max_score = Decimal(
        str(exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
    ).quantize(Decimal("0.01"))
    return {
        "exam": exam,
        "submission": submission,
        "submission_id": submission.pk,
        "student_cedula": (
            submission.student.id_number
            if submission.student is not None and submission.student.id_number
            else ""
        ),
        "is_test_mode": is_test_mode,
        "exam_detail_url": exam_detail_url,
        "test_exam_token": test_exam_token,
        "question_rows": question_rows,
        "section_rows": section_rows,
        "general_media": general_media,
        "question_count": len(question_rows),
        "answered_count": sum(1 for row in question_rows if row["value"]),
        "total_points": total_points,
        "total_points_es": format_spanish_score(total_points),
        "max_score": exam_max_score,
        "max_score_es": format_spanish_score(exam_max_score),
        "deadline": deadline,
        "server_now": now,
        "remaining_seconds": seconds_remaining(submission, now),
        "heartbeat_url": heartbeat_url,
        "submit_url": submit_url,
        "complete_url": complete_url,
        "local_storage_key": local_storage_key,
        "server_saved_at": (
            submission.last_activity_at.isoformat()
            if submission.last_activity_at
            else ""
        ),
    }


def _build_complete_context(
    exam,
    submission,
    *,
    is_test_mode=False,
    exam_detail_url="",
    grade_test_url="",
):
    total_points = (
        exam.questions.aggregate(total=Sum("max_points"))["total"]
        or Decimal("0.00")
    )
    target_max_score = Decimal(
        str(
            submission.target_max_score
            if submission.target_max_score is not None
            else (exam.max_score if exam.max_score is not None else DEFAULT_MAX_SCORE)
        )
    ).quantize(Decimal("0.01"))
    submitted_timestamp = (
        submission.submitted_at
        or submission.last_activity_at
        or submission.graded_at
    )
    submitted_local_date = ""
    submitted_local_time = ""
    if submitted_timestamp is not None:
        from datetime import timezone as dt_timezone

        try:
            from zoneinfo import ZoneInfo

            caracas_tz = ZoneInfo("America/Caracas")
        except Exception:
            caracas_tz = dt_timezone(timezone.timedelta(hours=-4))
        local_dt = submitted_timestamp.astimezone(caracas_tz)
        submitted_local_date = local_dt.strftime("%d/%m/%Y")
        submitted_local_time = local_dt.strftime("%H:%M:%S")
    return {
        "exam": exam,
        "submission": submission,
        "student_cedula": (
            submission.student.id_number
            if submission.student is not None and submission.student.id_number
            else ""
        ),
        "is_test_mode": is_test_mode,
        "exam_detail_url": exam_detail_url,
        "grade_test_url": grade_test_url,
        "total_points": total_points,
        "total_points_es": format_spanish_score(total_points),
        "max_score": target_max_score,
        "max_score_es": format_spanish_score(target_max_score),
        "final_score_es": (
            format_spanish_score(submission.final_score)
            if submission.final_score is not None
            else None
        ),
        "submitted_timestamp": submitted_timestamp,
        "submitted_local_date": submitted_local_date,
        "submitted_local_time": submitted_local_time,
    }


@never_cache
def student_take(request, link_token):
    exam = _find_exam(link_token)
    if exam is None:
        return _render_unavailable(
            request,
            "Este enlace de evaluación no es válido.",
            status=404,
        )

    submission = get_session_submission(request.session, exam, include_completed=True)
    if submission is None:
        return redirect("assessments:student_entry", link_token=exam.link_token)

    if submission.status != SubmissionStatus.IN_PROGRESS:
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        return _apply_no_store_headers(redirect(_complete_url(exam, submission)))

    if not ensure_attempt_open_state(submission):
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        messages.info(
            request,
            "Se agotó el tiempo. Tus respuestas guardadas fueron enviadas.",
        )
        return _apply_no_store_headers(redirect(_complete_url(exam, submission)))

    questions = list(exam.questions.all())
    if not questions:
        close_attempt(submission)
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        messages.info(request, "Esta evaluación no tiene preguntas y fue cerrada.")
        return _apply_no_store_headers(redirect(_complete_url(exam, submission)))

    context = _build_take_context(
        exam,
        submission,
        questions,
        heartbeat_url=reverse(
            "assessments:student_heartbeat",
            args=[exam.link_token],
        ),
        submit_url=reverse(
            "assessments:student_submit",
            args=[exam.link_token],
        ),
        complete_url=_complete_url(exam, submission),
        local_storage_key=f"examDraft:{submission.pk}",
        is_test_mode=False,
    )
    return _apply_no_store_headers(render(request, "student/take.html", context))


@require_POST
def student_heartbeat(request, link_token):
    exam = _find_exam(link_token)
    if exam is None:
        return JsonResponse({"error": "Este enlace de evaluación no es válido."}, status=404)

    submission = get_session_submission(request.session, exam, include_completed=True)
    if submission is None:
        return JsonResponse(
            {"error": "Inicia la evaluación antes de guardar respuestas."},
            status=403,
        )

    if submission.status != SubmissionStatus.IN_PROGRESS:
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        return JsonResponse(
            {
                "status": submission.status,
                "redirect": _complete_url(exam, submission),
            }
        )

    try:
        answers = _answers_from_request(request)
        saved_count, submission = save_answers(
            submission_id=submission.pk,
            answers=answers,
        )
    except AttemptClosed:
        submission.refresh_from_db()
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        return JsonResponse(
            {
                "status": submission.status,
                "closed": True,
                "redirect": _complete_url(exam, submission),
            },
            status=409,
        )
    except AttemptNotFound:
        return JsonResponse(
            {"error": "No se pudo encontrar este intento."},
            status=410,
        )
    except InvalidAnswer as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    now = timezone.now()
    return JsonResponse(
        {
            "status": submission.status,
            "saved": saved_count,
            "remaining_seconds": seconds_remaining(submission, now),
            "deadline": effective_deadline(submission).isoformat(),
            "server_time": now.isoformat(),
        }
    )


@require_POST
def student_submit(request, link_token):
    exam = _find_exam(link_token)
    if exam is None:
        return JsonResponse({"error": "Este enlace de evaluación no es válido."}, status=404)

    submission = get_session_submission(request.session, exam, include_completed=True)
    if submission is None:
        return JsonResponse(
            {"error": "Inicia la evaluación antes de enviarla."},
            status=403,
        )

    if submission.status != SubmissionStatus.IN_PROGRESS:
        _clear_attempt_session(
            request.session, exam, completed_submission=submission
        )
        return JsonResponse(
            {
                "status": submission.status,
                "error": "El examen ya ha sido entregado.",
                "redirect": _complete_url(exam, submission),
            },
            status=409,
        )

    try:
        answers = _answers_from_request(request)
        submission = submit_attempt(
            submission_id=submission.pk,
            answers=answers,
        )
    except AttemptNotFound:
        return JsonResponse(
            {"error": "No se pudo encontrar este intento."},
            status=410,
        )
    except InvalidAnswer as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    _clear_attempt_session(
        request.session, exam, completed_submission=submission
    )
    return JsonResponse(
        {
            "status": submission.status,
            "redirect": _complete_url(exam, submission),
        }
    )


@never_cache
def student_complete(request, link_token):
    exam = _find_exam(link_token)
    if exam is None:
        return _render_unavailable(
            request,
            "Este enlace de evaluación no es válido.",
            status=404,
        )

    submission = _resolve_receipt_submission(exam, request.GET.get("recibo"))
    if submission is None:
        submission = get_session_submission(
            request.session, exam, include_completed=True
        )
    if submission is None:
        return _apply_no_store_headers(
            redirect("assessments:student_entry", link_token=exam.link_token)
        )

    if submission.status == SubmissionStatus.IN_PROGRESS:
        if ensure_attempt_open_state(submission):
            return _apply_no_store_headers(
                redirect("assessments:student_take", link_token=exam.link_token)
            )

    _clear_attempt_session(
        request.session, exam, completed_submission=submission
    )
    context = _build_complete_context(exam, submission, is_test_mode=False)
    return _apply_no_store_headers(render(request, "student/complete.html", context))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_test_start(request, pk):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    try:
        start_educator_test_attempt(
            exam=exam,
            educator=request.user,
            session=request.session,
        )
    except (ExamUnavailable, OperationNotAllowed) as exc:
        messages.error(request, str(exc))
        return redirect("assessments:exam_detail", pk=exam.pk)
    return redirect("assessments:exam_test_take", pk=exam.pk)


def _resolve_educator_test_submission(request, exam, *, prefer_open=True):
    requested_id = (request.GET.get("submission") or "").strip()
    if requested_id.isdigit():
        explicit = (
            Submission.objects.select_related("exam", "tested_by")
            .filter(
                pk=int(requested_id),
                exam=exam,
                is_test=True,
                tested_by=request.user,
            )
            .first()
        )
        if explicit is not None:
            request.session[test_attempt_session_key(exam.pk)] = explicit.pk
            return explicit

    submission = get_session_test_submission(request.session, exam, request.user)
    if submission is not None:
        return submission

    qs = Submission.objects.select_related("exam", "tested_by").filter(
        exam=exam,
        is_test=True,
        tested_by=request.user,
    )
    if prefer_open:
        qs = qs.filter(status=SubmissionStatus.IN_PROGRESS)
    else:
        qs = qs.exclude(status=SubmissionStatus.IN_PROGRESS)
    fallback = qs.order_by("-started_at").first()
    if fallback is not None:
        request.session[test_attempt_session_key(exam.pk)] = fallback.pk
    return fallback


@role_required(UserRole.EDUCATOR)
@never_cache
def exam_test_take(request, pk):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    submission = _resolve_educator_test_submission(request, exam, prefer_open=True)
    if submission is None:
        messages.info(
            request,
            "Inicia una prueba docente desde el detalle de la evaluación.",
        )
        return redirect("assessments:exam_detail", pk=exam.pk)

    if submission.status != SubmissionStatus.IN_PROGRESS:
        return redirect("assessments:exam_test_complete", pk=exam.pk)

    if not ensure_attempt_open_state(submission):
        messages.info(
            request,
            "Se agotó el tiempo de la prueba. Tus respuestas guardadas fueron enviadas.",
        )
        return redirect("assessments:exam_test_complete", pk=exam.pk)

    questions = list(exam.questions.all())
    if not questions:
        close_attempt(submission)
        messages.info(request, "Esta evaluación no tiene preguntas para probar.")
        return redirect("assessments:exam_detail", pk=exam.pk)

    context = _build_take_context(
        exam,
        submission,
        questions,
        heartbeat_url=reverse("assessments:exam_test_heartbeat", args=[exam.pk]),
        submit_url=reverse("assessments:exam_test_submit", args=[exam.pk]),
        complete_url=reverse("assessments:exam_test_complete", args=[exam.pk]),
        local_storage_key=f"examTestDraft:{submission.pk}",
        is_test_mode=True,
        exam_detail_url=reverse("assessments:exam_detail", args=[exam.pk]),
        test_exam_token=f"test-{submission.pk}",
    )
    return _apply_no_store_headers(render(request, "student/take.html", context))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_test_heartbeat(request, pk):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    complete_url = reverse("assessments:exam_test_complete", args=[exam.pk])
    submission = get_session_test_submission(request.session, exam, request.user)
    if submission is None:
        return JsonResponse(
            {"error": "Inicia una prueba antes de guardar respuestas."},
            status=403,
        )

    if submission.status != SubmissionStatus.IN_PROGRESS:
        return JsonResponse(
            {
                "status": submission.status,
                "redirect": complete_url,
            }
        )

    try:
        answers = _answers_from_request(request)
        saved_count, submission = save_answers(
            submission_id=submission.pk,
            answers=answers,
        )
    except AttemptClosed:
        submission.refresh_from_db()
        return JsonResponse(
            {
                "status": submission.status,
                "closed": True,
                "redirect": complete_url,
            },
            status=409,
        )
    except AttemptNotFound:
        return JsonResponse(
            {"error": "No se pudo encontrar este intento de prueba."},
            status=410,
        )
    except InvalidAnswer as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    now = timezone.now()
    return JsonResponse(
        {
            "status": submission.status,
            "saved": saved_count,
            "remaining_seconds": seconds_remaining(submission, now),
            "deadline": effective_deadline(submission).isoformat(),
            "server_time": now.isoformat(),
        }
    )


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_test_submit(request, pk):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    complete_url = reverse("assessments:exam_test_complete", args=[exam.pk])
    submission = get_session_test_submission(request.session, exam, request.user)
    if submission is None:
        return JsonResponse(
            {"error": "Inicia una prueba antes de enviarla."},
            status=403,
        )

    if submission.status != SubmissionStatus.IN_PROGRESS:
        return JsonResponse(
            {
                "status": submission.status,
                "error": "Esta prueba ya fue enviada.",
                "redirect": complete_url,
            },
            status=409,
        )

    try:
        answers = _answers_from_request(request)
        submission = submit_attempt(
            submission_id=submission.pk,
            answers=answers,
        )
    except AttemptNotFound:
        return JsonResponse(
            {"error": "No se pudo encontrar este intento de prueba."},
            status=410,
        )
    except InvalidAnswer as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    return JsonResponse(
        {
            "status": submission.status,
            "redirect": complete_url,
        }
    )


@role_required(UserRole.EDUCATOR)
@never_cache
def exam_test_complete(request, pk):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    submission = _resolve_educator_test_submission(request, exam, prefer_open=False)
    if submission is None:
        return redirect("assessments:exam_detail", pk=exam.pk)

    if submission.status == SubmissionStatus.IN_PROGRESS:
        if ensure_attempt_open_state(submission):
            return redirect("assessments:exam_test_take", pk=exam.pk)

    context = _build_complete_context(
        exam,
        submission,
        is_test_mode=True,
        exam_detail_url=reverse("assessments:exam_detail", args=[exam.pk]),
        grade_test_url=reverse(
            "assessments:submission_grade", args=[exam.pk, submission.pk]
        ),
    )
    return _apply_no_store_headers(render(request, "student/complete.html", context))


@role_required(UserRole.EDUCATOR)
@require_POST
def exam_test_delete(request, pk, submission_id):
    exam = get_object_or_404(
        Exam.objects.active(),
        pk=pk,
        creator=request.user,
    )
    submission = get_object_or_404(
        Submission,
        pk=submission_id,
        exam=exam,
        is_test=True,
    )
    session_key = test_attempt_session_key(exam.pk)
    if request.session.get(session_key) == submission.pk:
        request.session.pop(session_key, None)
    submission.delete()
    messages.success(request, "Intento de prueba eliminado.")
    return redirect("assessments:exam_detail", pk=exam.pk)


@role_required(UserRole.ADMIN, UserRole.EDUCATOR)
def roster_view(request, grade=None, section=None):
    assigned_groups = _educator_assigned_groups(request.user) if request.user.role == UserRole.EDUCATOR else None
    allowed_pairs = (
        {(g.grade, g.section) for g in assigned_groups}
        if assigned_groups
        else None
    )
    allowed_groups_list = (
        [(g.level, g.grade, g.section) for g in assigned_groups]
        if assigned_groups
        else None
    )

    first_student = Student.objects.filter(is_archived=False).order_by("grade", "section").first()
    if assigned_groups and first_student:
        first_student = (
            Student.objects.filter(
                is_archived=False,
                grade__in=[g.grade for g in assigned_groups],
                section__in=[g.section for g in assigned_groups],
            )
            .order_by("grade", "section")
            .first()
        )
    selected_grade = (
        grade
        or request.GET.get("grade", "").strip()
        or (first_student.grade if first_student else "")
    )
    selected_section = (
        section
        or request.GET.get("section", "").strip()
        or (first_student.section if first_student else "")
    )

    if allowed_pairs and (selected_grade, selected_section) not in allowed_pairs:
        if assigned_groups:
            first_assigned = assigned_groups[0]
            selected_grade = first_assigned.grade
            selected_section = first_assigned.section
        else:
            selected_grade = ""
            selected_section = ""

    db_students = list(
        Student.objects.filter(
            is_archived=False,
            grade__iexact=selected_grade,
            section__iexact=selected_section,
        )
    )
    students_data = [
        {
            "index_str": f"{idx:02d}",
            "student": st,
            "name": st.full_name,
            "id_number": st.id_number_display,
            "status_key": "active" if st.id_number else "pending",
            "form": StudentForm(
                prefix=f"student-{st.pk}",
                allowed_groups=allowed_groups_list,
                initial={
                    "student_id": st.pk,
                    "id_number": st.id_number_display,
                    "first_name": st.first_name,
                    "last_name": st.last_name,
                    "grade": st.grade,
                    "section": st.section,
                }
            ),
        }
        for idx, st in enumerate(db_students, start=1)
    ]
    total_count = len(students_data)
    active_count = sum(1 for row in students_data if row["status_key"] == "active")
    pending_count = total_count - active_count

    if assigned_groups:
        grade_options = []
        for level, grades in academic_grade_choices():
            filtered_grades = [(g, g) for g in dict(grades).keys() if any(g == ag.grade for ag in assigned_groups)]
            if filtered_grades:
                grade_options.append((level, filtered_grades))
        section_options = list(STANDARD_SECTIONS)
    else:
        grade_options = academic_grade_choices()
        section_options = list(STANDARD_SECTIONS)

    context = {
        "selected_grade": selected_grade,
        "selected_section": selected_section,
        "students": students_data,
        "student_form": StudentForm(
            allowed_groups=allowed_groups_list,
            initial={"grade": selected_grade, "section": selected_section}
        ),
        "grade_options": grade_options,
        "section_options": section_options,
        "total_count": total_count,
        "active_count": active_count,
        "pending_count": pending_count,
        "educator_has_assigned_groups": bool(assigned_groups),
    }
    return render(request, "staff/roster.html", context)


@role_required(UserRole.ADMIN, UserRole.EDUCATOR)
@require_POST
def roster_add(request):
    assigned_groups = _educator_assigned_groups(request.user) if request.user.role == UserRole.EDUCATOR else None
    allowed_pairs = (
        {(g.grade, g.section) for g in assigned_groups}
        if assigned_groups
        else None
    )

    first_student = Student.objects.filter(is_archived=False).order_by("grade", "section").first()
    if assigned_groups and first_student:
        first_student = (
            Student.objects.filter(
                is_archived=False,
                grade__in=[g.grade for g in assigned_groups],
                section__in=[g.section for g in assigned_groups],
            )
            .order_by("grade", "section")
            .first()
        )
    grade = request.POST.get("grade", "").strip()
    section = request.POST.get("section", "").strip()
    if not grade and first_student:
        grade = first_student.grade
    if not section and first_student:
        section = first_student.section

    if allowed_pairs and (grade, section) not in allowed_pairs:
        messages.error(request, "No tienes permiso para agregar estudiantes a ese año y sección.")
        return redirect(
            f"{reverse('assessments:roster')}?grade={grade}&section={section}"
        )

    first_name = request.POST.get("first_name", "").strip()
    last_name = request.POST.get("last_name", "").strip()
    if not first_name:
        name = request.POST.get("name", "").strip()
        parts = name.split(" ", 1)
        first_name = parts[0] if parts else ""
        last_name = parts[1] if len(parts) > 1 else ""

    try:
        save_student(
            actor=request.user,
            id_number=request.POST.get("id_number", ""),
            first_name=first_name,
            last_name=last_name,
            grade=grade,
            section=section,
        )
    except (InvalidExam, OperationNotAllowed) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Estudiante guardado.")
    return redirect(
        f"{reverse('assessments:roster')}?grade={grade}&section={section}"
    )
