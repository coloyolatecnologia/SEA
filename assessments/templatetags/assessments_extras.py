from django import template

register = template.Library()


@register.filter
def question_type_icon(question_type):
    """Return FontAwesome icon class for a question type."""
    icons = {
        "multiple_choice": "fa-solid fa-square-check",
        "true_false": "fa-solid fa-toggle-on",
        "short_answer": "fa-solid fa-pen-clip",
        "essay": "fa-solid fa-pen-to-square",
    }
    return icons.get(question_type, "fa-solid fa-question")


@register.filter
def question_type_badge_class(question_type):
    """Return badge color class for a question type."""
    classes = {
        "multiple_choice": "badge-primary",
        "true_false": "badge-info",
        "short_answer": "badge-warning",
        "essay": "badge-secondary",
    }
    return classes.get(question_type, "badge-default")


@register.filter
def question_type_ui_icon(ui_type):
    """Return FontAwesome icon class for essay question ui_type (dragdrop, matching)."""
    icons = {
        "dragdrop": "fa-solid fa-arrows-up-down-left-right",
        "matching": "fa-solid fa-link",
        "fill": "fa-solid fa-pen-to-square",
    }
    return icons.get(ui_type, "fa-solid fa-pen-to-square")