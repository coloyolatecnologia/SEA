from decimal import Decimal
from pathlib import PurePosixPath
from urllib.parse import unquote, urlparse

from django.core.files.storage import default_storage
from django.db import transaction

from assessments.models import (
    Exam,
    ExamMedia,
    ExamSection,
    ExamState,
    MediaType,
    Question,
    StudentAnswer,
    UserRole,
)
from assessments.use_cases.authoring import (
    _normalize_question,
    normalize_section_merge_key,
)
from assessments.use_cases.exceptions import InvalidExam, OperationNotAllowed


def _owned_exam(exam, educator):
    if educator.role != UserRole.EDUCATOR or exam.creator_id != educator.pk:
        raise OperationNotAllowed("No puedes administrar esta evaluación.")
    return exam


def _editable_owned_exam(exam, educator):
    _owned_exam(exam, educator)
    if exam.deleted_at is not None:
        raise OperationNotAllowed(
            "Esta evaluación se encuentra en la papelera. Restáurala antes de editarla."
        )
    if exam.state != ExamState.DRAFT:
        raise OperationNotAllowed(
            "No se puede editar el contenido de una evaluación ya publicada. Crea un nuevo borrador si necesitas hacer cambios."
        )
    return exam


def _section_in_exam(exam, section_id):
    if section_id in (None, "", "none"):
        return None
    return ExamSection.objects.filter(exam=exam, pk=section_id).first()


def _question_in_exam(exam, question_id):
    if question_id in (None, "", "none"):
        return None
    return Question.objects.filter(exam=exam, pk=question_id).first()


def create_section(*, exam, educator, title, description=""):
    _editable_owned_exam(exam, educator)
    title = (title or "").strip()
    if not title:
        raise InvalidExam("El título de la sección es obligatorio.")
    merge_key = normalize_section_merge_key(title)
    if merge_key:
        for existing in ExamSection.objects.filter(exam=exam).order_by("order_index", "pk"):
            if normalize_section_merge_key(existing.title) == merge_key:
                desc = (description or "").strip()
                if desc and not (existing.description or "").strip():
                    existing.description = desc
                    existing.save(update_fields=["description"])
                return existing
    next_order = ExamSection.objects.filter(exam=exam).count() + 1
    return ExamSection.objects.create(
        exam=exam,
        title=title,
        description=(description or "").strip(),
        order_index=next_order,
    )


def update_section(*, section, educator, title, description=""):
    exam = _editable_owned_exam(section.exam, educator)
    title = (title or "").strip()
    if not title:
        raise InvalidExam("El título de la sección es obligatorio.")
    merge_key = normalize_section_merge_key(title)
    if merge_key:
        target = next(
            (
                other
                for other in ExamSection.objects.filter(exam=exam)
                .exclude(pk=section.pk)
                .order_by("order_index", "pk")
                if normalize_section_merge_key(other.title) == merge_key
            ),
            None,
        )
        if target is not None:
            with transaction.atomic():
                Question.objects.filter(section=section).update(section=target)
                ExamMedia.objects.filter(section=section).update(section=target)
                desc = (description or "").strip()
                if desc and not (target.description or "").strip():
                    target.description = desc
                    target.save(update_fields=["description"])
                section.delete()
                for index, remaining in enumerate(
                    ExamSection.objects.filter(exam=exam).order_by("order_index", "pk"),
                    start=1,
                ):
                    if remaining.order_index != index:
                        remaining.order_index = index
                        remaining.save(update_fields=["order_index"])
            return target
    section.title = title
    section.description = (description or "").strip()
    section.save(update_fields=["title", "description"])
    return section


def delete_section(*, section, educator):
    exam = _editable_owned_exam(section.exam, educator)
    with transaction.atomic():
        fallback = (
            ExamSection.objects.filter(exam=exam)
            .exclude(pk=section.pk)
            .order_by("order_index", "pk")
            .first()
        )
        if fallback is None:
            fallback = ExamSection.objects.create(
                exam=exam,
                title="General",
                order_index=1,
            )
        Question.objects.filter(section=section).update(section=fallback)
        ExamMedia.objects.filter(section=section).update(section=fallback)
        section.delete()
        for index, remaining in enumerate(
            ExamSection.objects.filter(exam=exam).order_by("order_index", "pk"),
            start=1,
        ):
            if remaining.order_index != index:
                remaining.order_index = index
                remaining.save(update_fields=["order_index"])
    return fallback


def reorder_sections(*, exam, educator, ordered_ids):
    _editable_owned_exam(exam, educator)
    sections = list(ExamSection.objects.filter(exam=exam))
    by_id = {str(section.pk): section for section in sections}
    if len(ordered_ids) != len(by_id) or set(ordered_ids) != set(by_id):
        raise InvalidExam("El orden de secciones no es válido.")
    with transaction.atomic():
        for index, section_id in enumerate(ordered_ids, start=1):
            section = by_id[str(section_id)]
            section.order_index = index + 1_000_000
            section.save(update_fields=["order_index"])
        for index, section_id in enumerate(ordered_ids, start=1):
            section = by_id[str(section_id)]
            section.order_index = index
            section.save(update_fields=["order_index"])


def create_question(*, exam, educator, section, question_data):
    _editable_owned_exam(exam, educator)
    section = _section_in_exam(exam, section)
    if section is None:
        raise InvalidExam("Selecciona una sección válida.")
    next_order = Question.objects.filter(exam=exam).count() + 1
    fields = _normalize_question(question_data, next_order)
    return Question.objects.create(exam=exam, section=section, **fields)


def update_question(*, question, educator, section, question_data):
    exam = _editable_owned_exam(question.exam, educator)
    section = _section_in_exam(exam, section)
    if section is None:
        raise InvalidExam("Selecciona una sección válida.")
    fields = _normalize_question(question_data, question.order_index)
    for field, value in fields.items():
        if field != "order_index":
            setattr(question, field, value)
    question.section = section
    question.save(
        update_fields=[
            "section",
            "question_type",
            "prompt_content",
            "max_points",
            "correct_answer_payload",
        ]
    )
    return question


def delete_question(*, question, educator):
    _editable_owned_exam(question.exam, educator)
    if StudentAnswer.objects.filter(question=question).exists():
        raise OperationNotAllowed(
            "No se puede eliminar una pregunta que ya tiene respuestas guardadas."
        )
    exam_id = question.exam_id
    with transaction.atomic():
        question.delete()
        for index, remaining in enumerate(
            Question.objects.filter(exam_id=exam_id).order_by("order_index", "pk"),
            start=1,
        ):
            if remaining.order_index != index:
                remaining.order_index = index
                remaining.save(update_fields=["order_index"])


def reorder_questions(*, exam, educator, ordered_ids):
    _editable_owned_exam(exam, educator)
    questions = list(Question.objects.filter(exam=exam))
    by_id = {str(question.pk): question for question in questions}
    if len(ordered_ids) != len(by_id) or set(ordered_ids) != set(by_id):
        raise InvalidExam("El orden de preguntas no es válido.")
    with transaction.atomic():
        for index, question_id in enumerate(ordered_ids, start=1):
            question = by_id[str(question_id)]
            question.order_index = index + 1_000_000
            question.save(update_fields=["order_index"])
        for index, question_id in enumerate(ordered_ids, start=1):
            question = by_id[str(question_id)]
            question.order_index = index
            question.save(update_fields=["order_index"])


def _validate_media_target(exam, section_id, question_id):
    section = _section_in_exam(exam, section_id)
    question = _question_in_exam(exam, question_id)
    if section_id not in (None, "", "none") and section is None:
        raise InvalidExam("La sección seleccionada no pertenece a esta evaluación.")
    if question_id not in (None, "", "none") and question is None:
        raise InvalidExam("La pregunta seleccionada no pertenece a esta evaluación.")
    return section, question


def _normalize_media_url(url):
    url = (url or "").strip()
    if not url:
        return ""
    if urlparse(url).scheme not in ("http", "https"):
        raise InvalidExam("La URL debe usar http o https.")
    return url


def _normalize_uploaded_file_path(file_path):
    raw = unquote(str(file_path or "")).strip().replace("\\", "/").lstrip("/")
    if raw.startswith("media/"):
        raw = raw[6:].lstrip("/")
    if not raw:
        return ""
    parts = PurePosixPath(raw).parts
    if not parts or parts[0] != "exam-media" or ".." in parts:
        raise InvalidExam("La ruta del archivo multimedia no es válida.")
    normalized = "/".join(parts)
    if not default_storage.exists(normalized):
        raise InvalidExam("El archivo multimedia cargado no se encontró en el servidor.")
    return normalized


def create_media(*, exam, educator, section_id=None, question_id=None, media_type=None, title="", url="", uploaded_file=None, file_path=""):
    _editable_owned_exam(exam, educator)
    if media_type not in MediaType.values:
        raise InvalidExam("El tipo de medio no es válido.")
    norm_file_path = _normalize_uploaded_file_path(file_path) if file_path else ""
    clean_url = "" if norm_file_path else _normalize_media_url(url)
    if not clean_url and uploaded_file is None and not norm_file_path:
        raise InvalidExam("Indica una URL o selecciona un archivo.")
    section, question = _validate_media_target(exam, section_id, question_id)
    next_order = ExamMedia.objects.filter(exam=exam).count() + 1
    media = ExamMedia(
        exam=exam,
        section=section,
        question=question,
        media_type=media_type,
        title=(title or "").strip(),
        url=clean_url,
        order_index=next_order,
    )
    if uploaded_file is not None:
        media.file = uploaded_file
    elif norm_file_path:
        media.file.name = norm_file_path
    media.save()
    return media


def update_media(*, media, educator, title="", url="", uploaded_file=None):
    _editable_owned_exam(media.exam, educator)
    media.title = (title or "").strip()
    media.url = _normalize_media_url(url)
    if uploaded_file is not None:
        media.file = uploaded_file
    media.save(update_fields=["title", "url", "file"])
    return media


def delete_media(*, media, educator):
    _editable_owned_exam(media.exam, educator)
    media.delete()
