import unicodedata

from django.utils.text import slugify


CORE_SUBJECTS = (
    {
        "name": "Matemáticas",
        "english_name": "Math",
        "slug": "matematicas",
        "level": "Educación Secundaria",
    },
    {
        "name": "Física",
        "english_name": "Physics",
        "slug": "fisica",
        "level": "Educación Secundaria",
    },
    {
        "name": "Química",
        "english_name": "Chemistry",
        "slug": "quimica",
        "level": "Educación Secundaria",
    },
    {
        "name": "Programación",
        "english_name": "Programming",
        "slug": "programacion",
        "level": "Educación Secundaria",
    },
    {
        "name": "Historia",
        "english_name": "History",
        "slug": "historia",
        "level": "Educación Secundaria",
    },
    {
        "name": "Geopolítica",
        "english_name": "Geopolitics",
        "slug": "geopolitica",
        "level": "Educación Secundaria",
    },
    {
        "name": "Pertenencia Ciudadana",
        "english_name": "Civic Belonging / Citizenship",
        "slug": "pertenencia-ciudadana",
        "level": "Educación Secundaria",
    },
    {
        "name": "Lingüística",
        "english_name": "Linguistics",
        "slug": "linguistica",
        "level": "Educación Secundaria",
    },
    {
        "name": "Inglés",
        "english_name": "English / Languages",
        "slug": "ingles",
        "level": "Educación Secundaria",
    },
    {
        "name": "Biología",
        "english_name": "Biology",
        "slug": "biologia",
        "level": "Educación Secundaria",
    },
    {
        "name": "Deportes",
        "english_name": "Sports",
        "slug": "deportes",
        "level": "Educación Secundaria",
    },
    {
        "name": "Música",
        "english_name": "Music",
        "slug": "musica",
        "level": "Educación Secundaria",
    },
    {
        "name": "Arte",
        "english_name": "Art",
        "slug": "arte",
        "level": "Educación Secundaria",
    },
) + (
    {
        "name": "ITP",
        "english_name": "Information Technology and Programming",
        "slug": "itp",
        "level": "Educación Secundaria",
    },
)

SUBJECT_NAMES = tuple(subject["name"] for subject in CORE_SUBJECTS)
SUBJECT_CHOICES = tuple((name, name) for name in SUBJECT_NAMES)


def normalize_subject_text(value):
    """Normalize unicode and collapse surrounding/internal whitespace."""
    normalized = unicodedata.normalize("NFKC", str(value or ""))
    return " ".join(normalized.split())


def is_valid_subject_name(name):
    """Require non-empty subject text containing at least one alphanumeric character."""
    return bool(name) and any(ch.isalnum() for ch in name)


def subject_slug_base(name):
    """Return a URL-safe slug stem capped to Subject.slug max_length."""
    return (slugify(name) or "materia")[:80].rstrip("-") or "materia"
