from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from assessments.domain.question_payloads import build_choice_payload
from assessments.models import (
    Exam,
    ExamList,
    ExamMedia,
    ExamSection,
    ExamState,
    MediaType,
    Question,
    QuestionType,
    Student,
    User,
    UserRole,
)

DEFAULT_TITLE = "Evaluación Integral de Tipos de Pregunta (ITP)"
DEFAULT_EDUCATOR_EMAIL = "germandamas@gmail.com"
EXISTING_SAMPLE_JPEG_REL = (
    "exam-media/2026/12/whatsapp-image-2026-12-04-at-102105-am-e19f7720.jpeg"
)
FALLBACK_SAMPLE_JPEG_REL = "exam-media/samples/recurso-itp-referencia.jpeg"

# Valid minimal 1x1 JPEG image used when seeding on a fresh machine without local media files.
MINIMAL_JPEG_BYTES = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000"
    "ffdb004300080606070605080707070909080a0c"
    "140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20"
    "242e2720222c231c1c2837292c30313434341f27"
    "393d38323c2e333432ffc0000b08000100010101"
    "1100ffc4001f0000010501010101010100000000"
    "000000000102030405060708090a0bffc400b510"
    "0002010303020403050504040000017d01020300"
    "041105122131410613516107227114328191a108"
    "2342b1c11552d1f02433627282090a161718191a"
    "25262728292a3435363738393a43444546474849"
    "4a535455565758595a636465666768696a737475"
    "767778797a838485868788898a92939495969798"
    "999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9ba"
    "c2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2"
    "e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda"
    "0008010100003f00fb3effd9"
)


def _resolve_sample_jpeg_rel_path():
    media_root = Path(settings.MEDIA_ROOT)
    existing = media_root / EXISTING_SAMPLE_JPEG_REL
    if existing.is_file():
        return EXISTING_SAMPLE_JPEG_REL
    fallback = media_root / FALLBACK_SAMPLE_JPEG_REL
    fallback.parent.mkdir(parents=True, exist_ok=True)
    if not fallback.is_file():
        fallback.write_bytes(MINIMAL_JPEG_BYTES)
    return FALLBACK_SAMPLE_JPEG_REL


def _build_section_definitions():
    simple_payload = build_choice_payload(
        options=[
            "Identificación y diagnóstico de la necesidad real del usuario",
            "Publicación inmediata del producto final en redes sociales",
            "Compra masiva de equipos sin presupuesto definido",
            "Cierre administrativo del proyecto",
        ],
        correct_key="A",
    )
    simple_payload["ui_type"] = "simple"

    multiple_payload = build_choice_payload(
        options=[
            "Definir objetivos claros y entregables medibles",
            "Documentar los avances y cambios técnicos del equipo",
            "Realizar pruebas con usuarios antes de la entrega final",
            "Evitar cualquier tipo de planificación o control de versiones",
        ],
        correct_key="A",
    )
    multiple_payload["correct_keys"] = ["A", "B", "C"]
    multiple_payload["ui_type"] = "multiple"

    multimedia_q_payload = build_choice_payload(
        options=[
            "Facilitar la comprensión técnica y comunicar la propuesta con mayor claridad",
            "Reemplazar por completo los objetivos y el cronograma del proyecto",
            "Ocultar los resultados de las pruebas realizadas",
            "Aumentar el tamaño del documento sin aportar información",
        ],
        correct_key="A",
    )
    multimedia_q_payload["ui_type"] = "simple"

    return [
        {
            "title": "Sección 1 · Selección simple",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": (
                        "¿Cuál es la fase inicial recomendada en un proyecto de "
                        "Innovación Tecnológica Productiva antes de diseñar un prototipo?"
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": simple_payload,
                }
            ],
        },
        {
            "title": "Sección 2 · Selección múltiple",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": (
                        "Selecciona todas las prácticas recomendadas al gestionar "
                        "un proyecto tecnológico colaborativo:"
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": multiple_payload,
                }
            ],
        },
        {
            "title": "Sección 3 · Verdadero / Falso",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.TRUE_FALSE,
                    "prompt_content": (
                        "Un prototipo funcional permite validar hipótesis de diseño "
                        "y detectar mejoras antes de invertir en la producción final."
                    ),
                    "max_points": Decimal("2.00"),
                    "correct_answer_payload": {
                        "answer": "true",
                        "ui_type": "truefalse",
                    },
                }
            ],
        },
        {
            "title": "Sección 4 · Respuesta corta",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": (
                        "¿Cómo se denomina el modelo o versión preliminar de un "
                        "producto tecnológico creado para probar su funcionamiento "
                        "antes de la versión definitiva?"
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": {
                        "answer": "Prototipo",
                        "ui_type": "short",
                    },
                }
            ],
        },
        {
            "title": "Sección 5 · Rellenar espacios",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.SHORT_ANSWER,
                    "prompt_content": (
                        "En un proyecto de ITP, el análisis de ___ permite evaluar "
                        "si una solución tecnológica es realizable técnica y económicamente."
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": {
                        "answer": "factibilidad",
                        "ui_type": "fill",
                        "options": [
                            {"text": "factibilidad", "correct": True},
                            {"text": "improvisación", "correct": False},
                            {"text": "decoración", "correct": False},
                            {"text": "azar", "correct": False},
                        ],
                    },
                }
            ],
        },
        {
            "title": "Sección 6 · Arrastrar y soltar",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.ESSAY,
                    "prompt_content": (
                        "Arrastra cada etapa del ciclo de vida de un proyecto "
                        "tecnológico hacia su descripción correspondiente:"
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": {
                        "answer": "",
                        "ui_type": "dragdrop",
                        "pairs": [
                            {
                                "left": "Diagnóstico",
                                "right": "Detectar el problema y las necesidades de los usuarios",
                            },
                            {
                                "left": "Diseño",
                                "right": "Planificar la arquitectura, recursos y bocetos de la solución",
                            },
                            {
                                "left": "Pruebas",
                                "right": "Verificar que la solución funciona correctamente sin errores",
                            },
                            {
                                "left": "Implementación",
                                "right": "Poner la solución en marcha en el entorno real",
                            },
                        ],
                    },
                }
            ],
        },
        {
            "title": "Sección 7 · Emparejamiento",
            "media": [],
            "questions": [
                {
                    "question_type": QuestionType.ESSAY,
                    "prompt_content": (
                        "Empareja cada herramienta o concepto de ITP con su función principal:"
                    ),
                    "max_points": Decimal("2.50"),
                    "correct_answer_payload": {
                        "answer": "",
                        "ui_type": "matching",
                        "pairs": [
                            {
                                "left": "Cronograma",
                                "right": "Organizar actividades y fechas límite del proyecto",
                            },
                            {
                                "left": "Presupuesto",
                                "right": "Estimar y controlar los costos de materiales y recursos",
                            },
                            {
                                "left": "Diagrama de flujo",
                                "right": "Representar gráficamente los pasos de un proceso",
                            },
                            {
                                "left": "Bitácora técnica",
                                "right": "Registrar avances, incidencias y aprendizajes diarios",
                            },
                        ],
                    },
                }
            ],
        },
        {
            "title": "Sección 8 · Multimedia",
            "media": [
                {
                    "media_type": MediaType.IMAGE,
                    "title": "Recurso visual de referencia (JPEG)",
                }
            ],
            "questions": [
                {
                    "question_type": QuestionType.MULTIPLE_CHOICE,
                    "prompt_content": (
                        "Observa la imagen multimedia adjunta en esta sección. "
                        "¿Cuál es el propósito principal de incluir recursos visuales "
                        "en la documentación de un proyecto de ITP?"
                    ),
                    "max_points": Decimal("3.00"),
                    "correct_answer_payload": multimedia_q_payload,
                }
            ],
        },
    ]


class Command(BaseCommand):
    help = (
        "Idempotently create a draft exam containing every question type "
        "(simple, multiple, truefalse, short, fill, dragdrop, matching, and multimedia)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--educator-email",
            default="",
            help=(
                f"Educator email that owns the draft exam "
                f"(defaults to {DEFAULT_EDUCATOR_EMAIL} or the first active educator)."
            ),
        )
        parser.add_argument(
            "--title",
            default=DEFAULT_TITLE,
            help="Title of the draft exam.",
        )
        parser.add_argument("--subject", default="ITP", help="Exam subject.")
        parser.add_argument("--grade", default="4to Año", help="Exam grade.")
        parser.add_argument("--section", default="A", help="Exam section.")
        parser.add_argument(
            "--duration",
            type=int,
            default=60,
            help="Duration in minutes (default: 60).",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Replace sections, questions, and media if a matching draft exam already exists.",
        )

    def _resolve_educator(self, explicit_email):
        if explicit_email:
            educator = User.objects.filter(
                email__iexact=explicit_email.strip(),
                role=UserRole.EDUCATOR,
                is_archived=False,
            ).first()
            if educator is None:
                raise CommandError(
                    f"No se encontró un docente activo con el correo '{explicit_email}'."
                )
            return educator

        educator = (
            User.objects.filter(
                email__iexact=DEFAULT_EDUCATOR_EMAIL,
                role=UserRole.EDUCATOR,
                is_archived=False,
            ).first()
            or User.objects.filter(
                role=UserRole.EDUCATOR,
                is_active=True,
                is_archived=False,
            )
            .order_by("pk")
            .first()
        )
        if educator is None:
            raise CommandError(
                "No existe ningún docente activo en la base de datos. "
                "Crea un docente o ejecuta primero seed_demo / seed_portal_data."
            )
        return educator

    @transaction.atomic
    def handle(self, *args, **options):
        educator = self._resolve_educator(options["educator_email"])
        title = options["title"].strip() or DEFAULT_TITLE
        subject = options["subject"].strip() or "ITP"
        grade = options["grade"].strip() or "4to Año"
        section = options["section"].strip() or "A"
        duration = max(1, int(options["duration"] or 60))
        replace = bool(options["replace"])

        existing = (
            Exam.objects.active().filter(creator=educator, title=title)
            .order_by("pk")
            .first()
        )
        if existing is not None and not replace:
            self.stdout.write(
                self.style.SUCCESS(
                    f"El borrador '{existing.title}' (ID #{existing.pk}, estado={existing.state}) "
                    f"ya existe para {educator.email}."
                )
            )
            return

        now = timezone.now()
        if existing is not None:
            if existing.state != ExamState.DRAFT:
                raise CommandError(
                    f"La evaluación #{existing.pk} ('{existing.title}') ya está en estado "
                    f"'{existing.state}' y no puede sobrescribirse con --replace."
                )
            exam = existing
            exam.subject = subject
            exam.grade = grade
            exam.section = section
            exam.duration_minutes = duration
            exam.start_window = now
            exam.end_window = now + timedelta(days=1)
            exam.save(
                update_fields=[
                    "subject",
                    "grade",
                    "section",
                    "duration_minutes",
                    "start_window",
                    "end_window",
                ]
            )
            exam.media.all().delete()
            exam.questions.all().delete()
            exam.sections.all().delete()
            action_label = "Actualizado"
        else:
            exam = Exam.objects.create(
                creator=educator,
                title=title,
                subject=subject,
                grade=grade,
                section=section,
                start_window=now,
                end_window=now + timedelta(days=1),
                duration_minutes=duration,
                state=ExamState.DRAFT,
            )
            action_label = "Creado"

        sample_jpeg_rel = _resolve_sample_jpeg_rel_path()
        question_order = 1
        media_order = 1

        for sec_index, sec_def in enumerate(_build_section_definitions(), start=1):
            sec_obj = ExamSection.objects.create(
                exam=exam,
                title=sec_def["title"],
                order_index=sec_index,
            )
            for media_def in sec_def["media"]:
                media_item = ExamMedia(
                    exam=exam,
                    section=sec_obj,
                    media_type=media_def["media_type"],
                    title=media_def["title"],
                    order_index=media_order,
                )
                media_item.file.name = sample_jpeg_rel
                media_item.save()
                media_order += 1

            for q_def in sec_def["questions"]:
                Question.objects.create(
                    exam=exam,
                    section=sec_obj,
                    question_type=q_def["question_type"],
                    prompt_content=q_def["prompt_content"],
                    max_points=q_def["max_points"],
                    correct_answer_payload=q_def["correct_answer_payload"],
                    order_index=question_order,
                )
                question_order += 1

        section_students = Student.objects.filter(
            grade=grade,
            section=section,
            is_archived=False,
            id_number__isnull=False,
        )
        for student in section_students:
            ExamList.objects.get_or_create(exam=exam, cedula=student)

        total_points = sum((q.max_points for q in exam.questions.all()), Decimal("0.00"))
        self.stdout.write(
            self.style.SUCCESS(
                f"{action_label} borrador #{exam.pk} '{exam.title}' para {educator.email} "
                f"({exam.sections.count()} secciones, {exam.questions.count()} preguntas, "
                f"{exam.media.count()} multimedia, {total_points} pts)."
            )
        )
