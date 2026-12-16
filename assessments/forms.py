from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from django import forms
from django.conf import settings

from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from assessments.domain.question_payloads import (
    build_choice_payload,
    option_letter,
)
from assessments.domain.student_ids import normalize_id_number
from assessments.domain.subjects import SUBJECT_NAMES
from assessments.use_cases.authoring import (
    ALL_SECTIONS_SENTINEL,
    DEFAULT_MAX_SCORE,
    EXAM_TITLE_INVALID_ERROR,
    MAX_QUESTION_WEIGHT,
    MAX_TARGET_SCORE,
    MIN_QUESTION_POINTS,
    STANDARD_SECTIONS,
    expand_exam_sections,
    format_exam_sections,
    is_valid_exam_title,
)
from assessments.use_cases.exceptions import InvalidGrade
from assessments.use_cases.grading import (
    format_spanish_score,
    validate_grading_note,
)
from assessments.models import (
    AcademicGroup,
    Exam,
    MediaType,
    QuestionType,
    Student,
    Subject,
    User,
    UserRole,
)

MEDIA_ALLOWED_EXTENSIONS = {
    ".aac",
    ".bmp",
    ".gif",
    ".jfif",
    ".jpeg",
    ".jpg",
    ".m4a",
    ".mov",
    ".mp3",
    ".mp4",
    ".ogg",
    ".pdf",
    ".png",
    ".txt",
    ".wav",
    ".webm",
    ".webp",
}
MEDIA_ALLOWED_CONTENT_TYPES = {
    "application/acrobat",
    "application/download",
    "application/force-download",
    "application/octet-stream",
    "application/pdf",
    "application/x-pdf",
    "applications/vnd.pdf",
    "audio/aac",
    "audio/m4a",
    "audio/mp3",
    "audio/mp4",
    "audio/mpeg",
    "audio/ogg",
    "audio/wav",
    "audio/wave",
    "audio/webm",
    "audio/x-m4a",
    "audio/x-mpeg",
    "audio/x-pn-wav",
    "audio/x-wav",
    "binary/octet-stream",
    "image/bmp",
    "image/gif",
    "image/jpeg",
    "image/jpg",
    "image/pjpeg",
    "image/png",
    "image/webp",
    "image/x-ms-bmp",
    "image/x-png",
    "text/plain",
    "video/mp4",
    "video/ogg",
    "video/quicktime",
    "video/webm",
}
MEDIA_DISALLOWED_CONTENT_TYPES = {
    "application/javascript",
    "application/x-httpd-php",
    "application/x-javascript",
    "application/x-msdownload",
    "application/x-sh",
    "image/svg+xml",
    "text/html",
    "text/javascript",
}
MEDIA_ACCEPT_ATTR = (
    ".jpg,.jpeg,.jfif,.png,.webp,.gif,.bmp,.mp3,.wav,.ogg,.m4a,.aac,.mp4,.webm,.mov,.pdf,.txt,"
    "image/jpeg,image/png,image/webp,image/gif,image/bmp,audio/*,video/*,application/pdf,text/plain"
)
MEDIA_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB (supports > 1 GB uploads)


def get_media_max_upload_bytes():
    return int(getattr(settings, "MEDIA_MAX_UPLOAD_BYTES", MEDIA_MAX_UPLOAD_BYTES))


def format_upload_size_limit(limit_bytes):
    if limit_bytes <= 0:
        return "sin límite"
    gib = 1024 * 1024 * 1024
    mib = 1024 * 1024
    if limit_bytes >= gib:
        val = limit_bytes / gib
        return f"{int(val)} GB" if val.is_integer() else f"{val:.1f} GB"
    val = limit_bytes / mib
    return f"{int(val)} MB" if val.is_integer() else f"{val:.1f} MB"


def academic_group_level_rows():

    rows = list(
        AcademicGroup.objects.order_by("order_index", "level", "grade", "section")
        .values_list("level", "grade", "section")
    )
    if rows:
        return rows
    return [
        ("Años registrados", grade, section)
        for grade, section in Student.objects.filter(is_archived=False).exclude(grade="")
        .exclude(section="")
        .order_by("grade", "section")
        .values_list("grade", "section")
    ]


def academic_group_rows():
    return [
        (grade, section) for _level, grade, section in academic_group_level_rows()
    ]


def academic_grade_choices():
    levels = {}
    used = set()
    for level, grade, _section in academic_group_level_rows():
        if grade in used:
            continue
        used.add(grade)
        levels.setdefault(level, []).append(grade)
    return [
        (level, [(grade, grade) for grade in grades])
        for level, grades in levels.items()
    ]


def choice_values(choices):
    values = set()
    for value, label in choices:
        if isinstance(label, (list, tuple)):
            values.update(choice_values(label))
        else:
            values.add(value)
    return values


def academic_sections_by_grade():
    sections = {}
    for grade, section in academic_group_rows():
        if not section:
            continue
        entries = sections.setdefault(grade, [])
        if section not in entries:
            entries.append(section)
    return sections


def academic_section_choices():
    sections = (
        section
        for entries in academic_sections_by_grade().values()
        for section in entries
    )
    return [(section, section) for section in dict.fromkeys(sections)]


ROLE_CHOICES = [
    (UserRole.ADMIN, "Administrador"),
    (UserRole.EDUCATOR, "Profesor"),
]


class EmailAuthenticationForm(AuthenticationForm):
    error_messages = {
        "invalid_login": (
            "Correo o contraseña incorrectos, o el acceso seleccionado no corresponde."
        ),
        "inactive": "Esta cuenta está inactiva.",
        "db_unavailable": (
            "El servicio de autenticación no está disponible temporalmente. "
            "Intente nuevamente en unos momentos."
        ),
    }

    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        widget=forms.HiddenInput(attrs={"id": "login-role-input"}),
    )
    username = forms.CharField(
        label="Correo institucional o cédula",
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autofocus": True,
                "placeholder": "ej. g.damas@loyolagumilla.edu.ve o V-18.450.120",
                "id": "login-identifier",
                "class": "w-full text-sm border border-neutral-300 rounded-xl pl-9 pr-3.5 py-2.5 font-medium focus:outline-none focus:border-loyola",
            }
        ),
    )
    password = forms.CharField(
        label="Contraseña",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "id": "login-password",
                "placeholder": "••••••••••••",
                "class": "w-full text-sm border border-neutral-300 rounded-xl pl-9 pr-3.5 py-2.5 font-medium focus:outline-none focus:border-loyola",
            }
        ),
    )

    def clean_username(self):
        username = self.cleaned_data.get("username", "").strip()
        if "@" in username:
            return username.lower()
        try:
            user = User.objects.filter(email__iexact=username).first()
        except DatabaseError:
            close_old_connections()
            from assessments.schema_guard import ensure_runtime_schema

            if ensure_runtime_schema(force=True):
                try:
                    user = User.objects.filter(email__iexact=username).first()
                except DatabaseError as exc:
                    raise ValidationError(
                        self.error_messages["db_unavailable"],
                        code="db_unavailable",
                    ) from exc
            else:
                raise ValidationError(
                    self.error_messages["db_unavailable"],
                    code="db_unavailable",
                )
        if user:
            return user.email
        return username

    def clean(self):
        try:
            cleaned_data = super().clean()
        except DatabaseError:
            close_old_connections()
            from assessments.schema_guard import ensure_runtime_schema

            if ensure_runtime_schema(force=True):
                try:
                    cleaned_data = super().clean()
                except DatabaseError as exc:
                    raise ValidationError(
                        self.error_messages["db_unavailable"],
                        code="db_unavailable",
                    ) from exc
            else:
                raise ValidationError(
                    self.error_messages["db_unavailable"],
                    code="db_unavailable",
                )
        selected_role = self.cleaned_data.get("role")
        if self.user_cache is not None:
            if getattr(self.user_cache, "is_archived", False):
                self.user_cache = None
                raise ValidationError(
                    self.error_messages["inactive"],
                    code="inactive",
                )
            if selected_role and self.user_cache.role != selected_role:
                self.user_cache = None
                raise ValidationError(
                    self.error_messages["invalid_login"],
                    code="invalid_login",
                )
        return cleaned_data



def subject_catalog_names():
    names = list(
        Subject.objects.filter(is_archived=False)
        .order_by("order_index", "name")
        .values_list("name", flat=True)
    )
    return names or list(SUBJECT_NAMES)


EXAM_MAX_SCORE_CHOICES = (
    ("5.00", "5,00"),
    ("10.00", "10,00"),
    ("15.00", "15,00"),
    ("20.00", "20,00"),
)
ALLOWED_MAX_SCORE_STRINGS = {choice[0] for choice in EXAM_MAX_SCORE_CHOICES}


class ThresholdMaxScoreField(forms.ChoiceField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("choices", EXAM_MAX_SCORE_CHOICES)
        kwargs.setdefault("required", False)
        kwargs.setdefault("initial", "20.00")
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        raw = str(value or "").strip()
        if not raw:
            return "20.00"
        try:
            dec = Decimal(raw.replace(",", ".")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            return f"{dec:.2f}"
        except (InvalidOperation, TypeError, ValueError):
            return raw

    def validate(self, value):
        if value not in ALLOWED_MAX_SCORE_STRINGS:
            raise ValidationError(
                "La nota máxima debe ser uno de los umbrales permitidos: 5,00, 10,00, 15,00 o 20,00 puntos."
            )


class ExamForm(forms.ModelForm):
    subject = forms.ChoiceField(
        choices=[("", "Seleccione una materia")],
        label="Materia",
    )
    grade = forms.ChoiceField(label="Grado")
    section = forms.ChoiceField(label="Sección")
    max_score = ThresholdMaxScoreField(
        label="Nota máxima",
        help_text="",
    )

    def __init__(self, *args, **kwargs):
        allowed_subjects = kwargs.pop("allowed_subjects", None)
        allowed_groups = kwargs.pop("allowed_groups", None)
        super().__init__(*args, **kwargs)
        self.allowed_groups = list(allowed_groups) if allowed_groups else None
        subject_names = (
            list(allowed_subjects)
            if allowed_subjects is not None
            else subject_catalog_names()
        )
        current_subject = getattr(self.instance, "subject", None)
        if current_subject and current_subject not in subject_names:
            subject_names.append(current_subject)
        self.fields["subject"].choices = [
            ("", "Seleccione una materia")
        ] + [(name, name) for name in subject_names]
        if self.allowed_groups:
            allowed_levels = {}
            allowed_sections = list(STANDARD_SECTIONS)
            seen_grades = set()
            for level, grade, section in self.allowed_groups:
                if grade and grade not in seen_grades:
                    seen_grades.add(grade)
                    allowed_levels.setdefault(level or "Años asignados", []).append(
                        (grade, grade)
                    )
                if section and section not in allowed_sections:
                    allowed_sections.append(section)
            grade_choices = [("", "Seleccione un año")] + list(
                allowed_levels.items()
            )
            section_choices = (
                [("", "Seleccione una sección")]
                + [
                    (section, section)
                    for section in allowed_sections
                    if str(section).strip().upper() != ALL_SECTIONS_SENTINEL
                    and str(section).strip().lower() != "todas"
                ]
            )
        else:
            grade_choices = [("", "Seleccione un año")] + academic_grade_choices()
            base_sections = list(STANDARD_SECTIONS)
            for sec_val, _sec_label in academic_section_choices():
                if (
                    sec_val
                    and sec_val not in base_sections
                    and str(sec_val).strip().upper() != ALL_SECTIONS_SENTINEL
                    and str(sec_val).strip().lower() != "todas"
                ):
                    base_sections.append(sec_val)
            section_choices = (
                [("", "Seleccione una sección")]
                + [(section, section) for section in base_sections]
            )
        current_values = {
            "grade": [getattr(self.instance, "grade", None)],
            "section": [getattr(self.instance, "section", None)],
        }
        if self.is_bound:
            for field_name in ("grade", "section"):
                posted = self.data.get(self.add_prefix(field_name))
                if posted:
                    if field_name == "section" and (
                        "," in str(posted) or str(posted).strip().upper() == ALL_SECTIONS_SENTINEL
                    ):
                        current_values[field_name].append(posted)
                    elif posted == getattr(self.instance, field_name, None):
                        current_values[field_name].append(posted)
        for field_name, choices in (
            ("grade", grade_choices),
            ("section", section_choices),
        ):
            known = choice_values(choices)
            for value in current_values[field_name]:
                if value and value not in known:
                    label = ", ".join(expand_exam_sections(value)) if field_name == "section" else value
                    choices.append((value, label or value))
                    known.add(value)
            self.fields[field_name].choices = choices
        min_dt = timezone.localtime(timezone.now()).strftime("%Y-%m-%dT00:00")
        self.fields["start_window"].widget.attrs["min"] = min_dt
        self.fields["end_window"].widget.attrs["min"] = min_dt
        if not self.is_bound:
            inst_max = getattr(self.instance, "max_score", None)
            resolved_init = Decimal(
                str(inst_max if inst_max is not None else DEFAULT_MAX_SCORE)
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            self.initial["max_score"] = f"{resolved_init:.2f}"

    class Meta:
        model = Exam

        fields = [
            "title",
            "subject",
            "grade",
            "section",
            "start_window",
            "end_window",
            "duration_minutes",
            "max_score",
            "allow_late_submissions",
        ]
        widgets = {
            "title": forms.TextInput(),
            "start_window": forms.DateTimeInput(
                attrs={"type": "datetime-local", "step": "60"},
                format="%Y-%m-%dT%H:%M",
            ),
            "end_window": forms.DateTimeInput(
                attrs={"type": "datetime-local", "step": "60"},
                format="%Y-%m-%dT%H:%M",
            ),
            "duration_minutes": forms.NumberInput(
                attrs={"min": "1", "step": "1"}
            ),
        }
        labels = {
            "start_window": "Inicio de la ventana (UTC)",
            "end_window": "Fin de la ventana (UTC)",
            "duration_minutes": "Duración (minutos)",
            "allow_late_submissions": "Permitir entrega tardía",
        }
        help_texts = {
            "start_window": "Los estudiantes solo pueden comenzar entre estas fechas UTC.",
            "end_window": "El intento se cierra automáticamente al pasar esta fecha.",
            "duration_minutes": "Duración del cronómetro individual de cada estudiante.",
            "allow_late_submissions": "Un intento iniciado a tiempo podrá terminar después del cierre; se marcará como tardío.",
        }

    def clean_title(self):
        title = (self.cleaned_data.get("title") or "").strip()
        if not title:
            raise ValidationError("El título es obligatorio.")
        if not is_valid_exam_title(title):
            raise ValidationError(EXAM_TITLE_INVALID_ERROR)
        return title

    def clean_max_score(self):
        raw = str(self.cleaned_data.get("max_score") or "").strip()
        if not raw:
            return DEFAULT_MAX_SCORE
        try:
            val = Decimal(raw.replace(",", ".")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValidationError(
                "La nota máxima debe ser uno de los umbrales permitidos: 5,00, 10,00, 15,00 o 20,00 puntos."
            ) from exc
        if f"{val:.2f}" not in ALLOWED_MAX_SCORE_STRINGS:
            raise ValidationError(
                "La nota máxima debe ser uno de los umbrales permitidos: 5,00, 10,00, 15,00 o 20,00 puntos."
            )
        return val

    def clean(self):
        cleaned_data = super().clean()
        grade = cleaned_data.get("grade")
        section = cleaned_data.get("section")
        if grade and section:
            catalog_for_grade = academic_sections_by_grade().get(grade, [])
            valid_sections = list(dict.fromkeys(list(STANDARD_SECTIONS) + list(catalog_for_grade)))
            if self.allowed_groups:
                assigned_grades = {
                    grp_grade for _lvl, grp_grade, _grp_section in self.allowed_groups if grp_grade
                }
                if grade not in assigned_grades:
                    self.add_error(
                        "grade",
                        "El año seleccionado no está asignado a tu perfil.",
                    )
                for _lvl, grp_grade, grp_section in self.allowed_groups:
                    if grp_grade == grade and grp_section and grp_section not in valid_sections:
                        valid_sections.append(grp_section)
            expanded_sections = expand_exam_sections(section, available_sections=valid_sections)
            canonical_section = format_exam_sections(expanded_sections, available_sections=valid_sections)
            legacy_pair = (
                grade == getattr(self.instance, "grade", None)
                and section == getattr(self.instance, "section", None)
            )
            if (not expanded_sections or any(part not in valid_sections for part in expanded_sections)) and not legacy_pair:
                self.add_error(
                    "section",
                    "Selecciona una sección válida para el año elegido.",
                )
            else:
                cleaned_data["section"] = canonical_section

        start_window = cleaned_data.get("start_window")
        end_window = cleaned_data.get("end_window")

        if start_window:
            start_date = (
                timezone.localtime(start_window).date()
                if timezone.is_aware(start_window)
                else start_window.date()
            )
            if start_date < timezone.localdate():
                self.add_error(
                    "start_window",
                    "La fecha de la evaluación no puede ser anterior a hoy.",
                )

        if start_window and end_window and end_window <= start_window:
            self.add_error(
                "end_window",
                "La ventana de fin debe ser posterior a la de inicio.",
            )

        return cleaned_data


class QuestionForm(forms.Form):
    section = forms.ChoiceField(
        choices=[],
        required=False,
        label="Sección",
        widget=forms.Select(attrs={"data-question-section": ""}),
    )
    question_type = forms.ChoiceField(
        choices=QuestionType.choices,
        label="Tipo de pregunta",
        widget=forms.Select(attrs={"data-question-type": ""}),
    )
    prompt_content = forms.CharField(
        label="Enunciado",
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Escribe la pregunta que verán los estudiantes.",
            }
        ),
    )
    max_points = forms.DecimalField(
        label="Puntos",
        max_digits=6,
        decimal_places=2,
        min_value=MIN_QUESTION_POINTS,
        max_value=MAX_QUESTION_WEIGHT,
        error_messages={
            "min_value": "Cada pregunta debe tener una puntuación mínima de 0,10 puntos.",
            "max_value": "La puntuación de cada pregunta no puede superar los 20,00 puntos.",
        },
        widget=forms.NumberInput(
            attrs={"min": "0.10", "max": "20.00", "step": "0.50", "class": "no-number-spinner"}
        ),
    )
    options_text = forms.CharField(
        label="Opciones de respuesta",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "Una opción por línea",
                "data-question-options": "",
            }
        ),
        help_text="Solo para selección múltiple. Escribe una opción por línea.",
    )
    correct_answer = forms.CharField(
        label="Respuesta correcta",
        required=False,
        max_length=2000,
        widget=forms.TextInput(
            attrs={
                "placeholder": "A, B, C... o Verdadero/Falso",
                "data-question-answer": "",
            }
        ),
        help_text="En selección múltiple escribe la letra. En verdadero/falso escribe Verdadero o Falso.",
    )

    def __init__(self, *args, section_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].choices = list(section_choices)
        self.question_payload = {}


    def clean(self):
        cleaned_data = super().clean()
        question_type = cleaned_data.get("question_type")
        answer = (cleaned_data.get("correct_answer") or "").strip()
        self.question_payload = {}
        has_errors = False

        if question_type == QuestionType.MULTIPLE_CHOICE:
            options = [
                line.strip()
                for line in (cleaned_data.get("options_text") or "").splitlines()
                if line.strip()
            ]
            if len(options) < 2:
                self.add_error(
                    "options_text",
                    "Ingresa al menos dos opciones de respuesta.",
                )
                has_errors = True
            elif len(options) > 26:
                self.add_error(
                    "options_text",
                    "Una pregunta puede tener como máximo 26 opciones.",
                )
                has_errors = True

            answer = answer.upper()
            valid_keys = [option_letter(index) for index in range(len(options))]
            if len(options) >= 2:
                if not answer:
                    self.add_error(
                        "correct_answer",
                        "Ingresa la letra de la opción correcta.",
                    )
                    has_errors = True
                elif answer not in valid_keys:
                    self.add_error(
                        "correct_answer",
                        f"Elige una letra entre A y {valid_keys[-1]}.",
                    )
                    has_errors = True

            if not has_errors:
                self.question_payload = build_choice_payload(options, answer)

        elif question_type == QuestionType.TRUE_FALSE:
            normalized = {
                "true": "true",
                "t": "true",
                "verdadero": "true",
                "v": "true",
                "yes": "true",
                "si": "true",
                "sí": "true",
                "1": "true",
                "false": "false",
                "f": "false",
                "falso": "false",
                "no": "false",
                "0": "false",
            }.get(answer.lower())

            if normalized is None:
                self.add_error(
                    "correct_answer",
                    "Ingresa Verdadero o Falso.",
                )
                has_errors = True
            else:
                self.question_payload = {"answer": normalized}

        elif question_type == QuestionType.SHORT_ANSWER:
            self.question_payload = {"answer": answer} if answer else {}

        elif question_type == QuestionType.ESSAY:
            self.question_payload = {}

        cleaned_data["question_payload"] = self.question_payload
        return cleaned_data

    def question_data(self):
        if self.errors:
            raise ValueError("La pregunta no es válida.")

        cleaned_data = self.cleaned_data
        return {
            "section_id": cleaned_data.get("section") or None,
            "question_type": cleaned_data["question_type"],
            "prompt_content": cleaned_data["prompt_content"],
            "max_points": cleaned_data["max_points"],
            "correct_answer_payload": cleaned_data["question_payload"],
        }


class BaseQuestionFormSet(forms.BaseFormSet):
    def __init__(self, *args, section_choices=(), **kwargs):
        form_kwargs = dict(kwargs.pop("form_kwargs", {}))
        form_kwargs["section_choices"] = section_choices
        super().__init__(*args, form_kwargs=form_kwargs, **kwargs)

    def clean(self):
        super().clean()
        if any(self.errors):
            return


QuestionFormSet = forms.formset_factory(
    QuestionForm,
    formset=BaseQuestionFormSet,
    extra=2,
    can_delete=True,
)


class GradeSubmissionForm(forms.Form):
    final_score = forms.DecimalField(
        label="Calificación Final",
        max_digits=7,
        decimal_places=2,
        min_value=Decimal("0"),
        widget=forms.TextInput(
            attrs={
                "inputmode": "decimal",
                "autocomplete": "off",
                "class": "grading-score-input w-full text-right text-base font-black border border-neutral-900 rounded-lg px-3 py-2 bg-white text-[#111111]",
            }
        ),
    )
    feedback = forms.CharField(
        label="Nota",
        required=False,
        widget=forms.Textarea(
            attrs={"rows": 3, "placeholder": "Escribe una nota u observación opcional..."}
        ),
    )


    def __init__(self, *args, max_score=None, readonly_final=True, allow_zero_auto=False, **kwargs):
        if max_score is not None:
            effective = Decimal(str(max_score)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            effective = DEFAULT_MAX_SCORE
        self.max_score = effective
        self.readonly_final = bool(readonly_final)
        self.allow_zero_auto = bool(allow_zero_auto)
        super().__init__(*args, **kwargs)
        self.fields["final_score"].help_text = ""
        self.fields["final_score"].widget.attrs["max"] = str(effective)
        if self.readonly_final:
            self.fields["final_score"].widget.attrs["readonly"] = "readonly"
            self.fields["final_score"].widget.attrs["data-locked-final-score"] = "true"
            self.fields["final_score"].widget.attrs["aria-readonly"] = "true"
            self.fields["final_score"].widget.attrs["class"] = (
                "grading-score-input w-full text-right text-base font-black border border-neutral-300 "
                "rounded-lg px-3 py-2 bg-neutral-100 text-neutral-900 cursor-default select-none"
            )

    def clean_final_score(self):
        raw_val = str(self.data.get(self.add_prefix("final_score"), "") or "").strip()
        if any(ch in raw_val for ch in ("_", "-", "+")):
            raise ValidationError(
                "La calificación solo admite números y coma decimal."
            )
        score = self.cleaned_data["final_score"]
        if not self.allow_zero_auto and score < Decimal("0.10"):
            raise ValidationError(
                "No se puede guardar una calificación con 0 o 0,00. Asigna al menos 0,10 puntos (por ejemplo 0,10 o 0,20)."
            )
        if self.max_score is not None and score > self.max_score:
            max_es = format_spanish_score(self.max_score)
            raise ValidationError(
                f"La calificación no puede superar {max_es}."
            )
        return score

    def clean_feedback(self):
        raw = self.cleaned_data.get("feedback") or ""
        try:
            return validate_grading_note(raw)
        except InvalidGrade as exc:
            raise ValidationError(str(exc)) from exc


class CedulaForm(forms.Form):
    cedula = forms.CharField(
        label="Cédula del estudiante",
        max_length=32,
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "autocomplete": "off",
                "placeholder": "Ej. V-28.123.456",
            }
        ),
    )

    def clean_cedula(self):
        cedula = normalize_id_number(self.cleaned_data["cedula"])
        if not cedula or not cedula.isdigit() or len(cedula) not in (7, 8):
            raise ValidationError(
                "La cedula debe contener entre 7 y 8 digitos."
            )
        if not Student.objects.filter(id_number=cedula).exists():
            raise ValidationError(
                "El número de cédula no está registrado en el sistema."
            )
        return cedula


class StudentForm(forms.Form):
    student_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    id_number = forms.CharField(
        label="Cédula",
        required=False,
        max_length=32,
        widget=forms.TextInput(attrs={"placeholder": "30.184.232"}),
    )
    first_name = forms.CharField(label="Nombre", max_length=150)
    last_name = forms.CharField(label="Apellido", max_length=150)
    grade = forms.ChoiceField(label="Grado", required=False)
    section = forms.ChoiceField(label="Sección", required=False)

    def __init__(self, *args, allowed_groups=None, **kwargs):
        super().__init__(*args, **kwargs)
        if allowed_groups:
            allowed_levels = {}
            allowed_sections = []
            seen_grades = set()
            for level, grade, section in allowed_groups:
                if grade and grade not in seen_grades:
                    seen_grades.add(grade)
                    allowed_levels.setdefault(level or "Años asignados", []).append(
                        (grade, grade)
                    )
                if section and section not in allowed_sections:
                    allowed_sections.append(section)
            grade_choices = [("", "Seleccione un año")] + list(allowed_levels.items())
            section_choices = [("", "Seleccione una sección")] + [
                (section, section) for section in allowed_sections
            ]
        else:
            grade_choices = [("", "Seleccione un año")] + academic_grade_choices()
            section_choices = [
                ("", "Seleccione una sección")
            ] + academic_section_choices()
        current_values = {
            "grade": [self.initial.get("grade")],
            "section": [self.initial.get("section")],
        }
        if self.is_bound:
            for field_name in ("grade", "section"):
                posted = self.data.get(self.add_prefix(field_name))
                if posted:
                    current_values[field_name].append(posted)
        for field_name, choices in (
            ("grade", grade_choices),
            ("section", section_choices),
        ):
            known = choice_values(choices)
            for value in current_values[field_name]:
                if value and value not in known:
                    choices.append((value, value))
                    known.add(value)
            self.fields[field_name].choices = choices


    def clean_id_number(self):
        raw_value = self.cleaned_data.get("id_number")
        normalized = normalize_id_number(raw_value)
        if not normalized:
            return normalized
        if normalized.isdigit() and len(normalized) in (7, 8):
            return normalized

        raise ValidationError(
            "La cédula debe contener entre 7 y 8 dígitos."
        )


class ExamSectionForm(forms.Form):
    section_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    title = forms.CharField(label="Título", max_length=120)
    description = forms.CharField(
        label="Descripción",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class ExamMediaForm(forms.Form):
    media_id = forms.IntegerField(required=False, widget=forms.HiddenInput())
    section = forms.ChoiceField(choices=[], required=False, label="Sección")
    question = forms.ChoiceField(choices=[], required=False, label="Pregunta")
    media_type = forms.ChoiceField(
        choices=MediaType.choices,
        label="Tipo de medio",
    )
    title = forms.CharField(label="Título", max_length=200, required=False)
    url = forms.URLField(label="URL o enlace", required=False)
    file = forms.FileField(
        label="Archivo",
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": MEDIA_ACCEPT_ATTR}),
    )

    def __init__(self, *args, section_choices=(), question_choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].choices = list(section_choices)
        self.fields["question"].choices = list(question_choices)

    def clean_file(self):
        uploaded = self.cleaned_data.get("file")
        if not uploaded:
            return uploaded
        extension = Path(uploaded.name).suffix.lower()
        if extension not in MEDIA_ALLOWED_EXTENSIONS:
            raise ValidationError(
                "Tipo de archivo no permitido. Usa imágenes (JPG, JPEG, PNG, GIF, WEBP), "
                "audio (MP3, WAV, OGG, M4A), video (MP4, WEBM), PDF o TXT."
            )
        max_bytes = get_media_max_upload_bytes()
        if max_bytes > 0 and uploaded.size > max_bytes:
            raise ValidationError(
                f"El archivo no puede superar los {format_upload_size_limit(max_bytes)}."
            )
        content_type = (getattr(uploaded, "content_type", "") or "").split(";")[0].strip().lower()
        if content_type in MEDIA_DISALLOWED_CONTENT_TYPES:
            raise ValidationError("Este tipo de contenido no está permitido.")
        return uploaded


