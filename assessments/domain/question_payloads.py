def option_letter(index):
    if 0 <= index < 26:
        return chr(ord("A") + index)
    return str(index + 1)


def choice_options(payload):
    if not isinstance(payload, dict):
        return []

    raw_options = payload.get("options")
    if not isinstance(raw_options, list):
        return []

    options = []
    for index, raw_option in enumerate(raw_options):
        if isinstance(raw_option, dict):
            raw_key = raw_option.get("key")
            raw_text = raw_option.get("text")
            key = str(raw_key) if raw_key else option_letter(index)
            text = str(raw_text) if raw_text is not None else ""
        else:
            key = option_letter(index)
            text = str(raw_option)

        text = text.strip()
        if text:
            options.append({"key": key, "text": text})

    return options


def correct_choice_key(payload):
    if not isinstance(payload, dict):
        return ""

    value = payload.get("answer")
    if value is None:
        return ""
    return str(value).strip().upper()


def correct_choice_keys(payload):
    if not isinstance(payload, dict):
        return []

    raw_keys = payload.get("correct_keys")
    if isinstance(raw_keys, list):
        keys = []
        for raw_key in raw_keys:
            key = str(raw_key).strip().upper()
            if key and key not in keys:
                keys.append(key)
        if keys:
            return keys

    key = correct_choice_key(payload)
    return [key] if key else []


def choice_is_multi(payload):
    if not isinstance(payload, dict):
        return False
    if str(payload.get("ui_type") or "").strip().lower() == "multiple":
        return True
    return len(correct_choice_keys(payload)) > 1


def build_choice_payload(options, correct_key):
    entries = [
        {"key": option_letter(index), "text": text.strip()}
        for index, text in enumerate(options)
        if text.strip()
    ]
    return {"options": entries, "answer": correct_key.strip().upper()}


def response_value(payload):
    if not isinstance(payload, dict):
        return ""

    value = payload.get("value")
    if not isinstance(value, str):
        return ""
    return value


def response_values(payload):
    if not isinstance(payload, dict):
        return []

    value = payload.get("value")
    if not isinstance(value, (list, tuple)):
        return []
    return [
        str(item).strip()
        for item in value
        if str(item).strip()
    ]


def response_is_answered(payload):
    if not isinstance(payload, dict):
        return False

    value = payload.get("value")
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return False


def _choice_display_keys(payload, keys):
    options = {
        option["key"]: option["text"]
        for option in choice_options(payload)
    }
    return [
        f"{key}. {options[key]}" if options.get(key) else key
        for key in keys
    ]


def correct_answer_display(question_type, payload):
    if question_type == "multiple_choice":
        correct_keys = correct_choice_keys(payload)
        if choice_is_multi(payload) and len(correct_keys) > 1:
            return "; ".join(_choice_display_keys(payload, correct_keys))
        correct_key = correct_choice_key(payload)
        for option in choice_options(payload):
            if option["key"] == correct_key:
                return f"{correct_key}. {option['text']}"
        return correct_key or "Sin respuesta correcta"

    if question_type == "true_false":
        answer = ""
        if isinstance(payload, dict):
            raw_answer = payload.get("answer")
            if raw_answer is not None:
                answer = str(raw_answer).strip().lower()
        if answer == "true":
            return "Verdadero"
        if answer == "false":
            return "Falso"
        return "Sin respuesta correcta"

    if question_type == "short_answer":
        answer = ""
        if isinstance(payload, dict):
            raw_answer = payload.get("answer")
            if raw_answer is not None:
                answer = str(raw_answer).strip()
        return answer or "Sin respuesta de referencia"

    return "Calificación manual"


def response_display(question_type, correct_payload, response_payload):
    if not isinstance(response_payload, dict):
        return ""

    value = response_payload.get("value")
    if not response_is_answered(response_payload):
        return ""

    if question_type == "multiple_choice":
        keys = (
            response_values(response_payload)
            if isinstance(value, (list, tuple))
            else [response_value(response_payload)]
        )
        return "; ".join(_choice_display_keys(correct_payload, keys) or keys)

    if question_type == "true_false":
        text = response_value(response_payload)
        if text == "true":
            return "Verdadero"
        if text == "false":
            return "Falso"
        return text

    if isinstance(value, dict):
        return "; ".join(
            f"{str(left).strip()} → {str(right).strip()}"
            for left, right in value.items()
            if str(left).strip() or str(right).strip()
        )

    if isinstance(value, (list, tuple)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())

    return response_value(response_payload)
