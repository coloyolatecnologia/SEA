import re

_SEPARATORS = re.compile(r"[\s.\-/]")
_PREFIX = re.compile(r"^(?:V|E)[\s.\-/]*(?=\d)", re.IGNORECASE)


def normalize_id_number(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = _PREFIX.sub("", text, count=1) if _PREFIX.match(text) else text
    text = _SEPARATORS.sub("", text).upper()
    return text or None


def id_number_matches(left, right):
    normalized_left = normalize_id_number(left)
    normalized_right = normalize_id_number(right)
    if normalized_left is None or normalized_right is None:
        return False
    return normalized_left == normalized_right


def format_id_number(value):
    normalized = normalize_id_number(value)
    if not normalized:
        return ""
    if not normalized.isdigit() or len(normalized) <= 4:
        return normalized

    groups = []
    remaining = normalized
    while len(remaining) > 3:
        groups.append(remaining[-3:])
        remaining = remaining[:-3]
    groups.append(remaining)
    return ".".join(reversed(groups))
