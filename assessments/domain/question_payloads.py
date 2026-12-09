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

    for field_name in ("correct_keys", "answers", "answer"):
        raw_keys = payload.get(field_name)
        if isinstance(raw_keys, (list, tuple)):
            keys = []
            for raw_key in raw_keys:
                key = str(raw_key).strip().upper()
                if key and key not in keys:
                    keys.append(key)
            if keys:
                return keys

    raw_options = payload.get("options")
    if isinstance(raw_options, list):
        opt_keys = []
        for index, raw_opt in enumerate(raw_options):
            if isinstance(raw_opt, dict) and raw_opt.get("correct") is True:
                key = str(raw_opt.get("key") or option_letter(index)).strip().upper()
                if key and key not in opt_keys:
                    opt_keys.append(key)
        if len(opt_keys) > 1 or (opt_keys and not payload.get("answer")):
            return opt_keys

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


def _normalize_compare_text(value):
    cleaned = "".join(
        ch for ch in str(value or "").strip().lower()
        if ch == " " or ch.isalnum()
    )
    return " ".join(cleaned.split())


def _extract_pair_items_and_targets(payload):
    if not isinstance(payload, dict):
        return [], []
    items = payload.get("items") or []
    targets = payload.get("targets") or []
    if items and targets:
        return items, targets
    raw_pairs = payload.get("pairs") or []
    norm_items = []
    norm_targets = []
    for idx, pair in enumerate(raw_pairs, start=1):
        if not isinstance(pair, dict):
            continue
        left = str(pair.get("left") or "").strip()
        right = str(pair.get("right") or "").strip()
        if left and right:
            norm_items.append({"id": f"i{idx}", "text": left})
            norm_targets.append({"id": f"t{idx}", "label": right})
    return norm_items, norm_targets


def _parse_mapping_response(raw_value):
    if isinstance(raw_value, dict):
        return {
            str(k).strip(): str(v).strip()
            for k, v in raw_value.items()
            if str(k).strip() and str(v).strip()
        }
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return {}
        try:
            import json
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return {
                    str(k).strip(): str(v).strip()
                    for k, v in parsed.items()
                    if str(k).strip() and str(v).strip()
                }
        except Exception:
            return {}
    return {}


def is_manual_grading_question(question_type, payload):
    """Only open short-answer (non-fill) and plain essay (non-dragdrop/matching) need manual grading."""
    ui_type = str((payload or {}).get("ui_type") or "").strip().lower()
    if question_type == "short_answer":
        return ui_type != "fill"
    if question_type == "essay":
        return ui_type not in ("dragdrop", "matching")
    return False


def evaluate_question_answer(question_type, correct_payload, response_payload, max_points):
    """Evaluate a student's answer for a question.

    Returns dict:
        {
            "auto_graded": bool,
            "is_correct": bool | None,  # None when manual
            "earned_points": Decimal | None,  # None when manual
        }
    """
    from decimal import Decimal

    payload = correct_payload if isinstance(correct_payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()
    points = Decimal(str(max_points or 0))

    if is_manual_grading_question(question_type, payload):
        return {
            "auto_graded": False,
            "is_correct": None,
            "earned_points": None,
        }

    answered = response_is_answered(response_payload)
    if not answered:
        return {
            "auto_graded": True,
            "is_correct": False,
            "earned_points": Decimal("0.00"),
        }

    raw_value = response_payload.get("value") if isinstance(response_payload, dict) else None
    is_correct = False

    if question_type == "multiple_choice":
        expected_keys = {k.strip().upper() for k in correct_choice_keys(payload) if k.strip()}
        opts = choice_options(payload)
        text_to_key = {
            _normalize_compare_text(opt["text"]): opt["key"].strip().upper()
            for opt in opts
            if opt.get("text") and opt.get("key")
        }
        valid_keys = {opt["key"].strip().upper() for opt in opts if opt.get("key")}
        raw_items = raw_value if isinstance(raw_value, (list, tuple)) else [raw_value]
        actual_keys = set()
        for item in raw_items:
            token = str(item or "").strip()
            if not token:
                continue
            upper_tok = token.upper()
            if upper_tok in valid_keys or len(upper_tok) == 1:
                actual_keys.add(upper_tok)
            else:
                mapped = text_to_key.get(_normalize_compare_text(token))
                if mapped:
                    actual_keys.add(mapped)
        is_correct = bool(expected_keys and actual_keys == expected_keys)

    elif question_type == "true_false":
        raw_exp = payload.get("answer") if "answer" in payload else payload.get("correct", "")
        exp_str = str(raw_exp).strip().lower()
        if exp_str in ("true", "verdadero", "1", "si", "sí"):
            exp_norm = "true"
        elif exp_str in ("false", "falso", "0", "no"):
            exp_norm = "false"
        else:
            exp_norm = exp_str
        act_str = str(raw_value or "").strip().lower()
        if act_str in ("true", "verdadero", "1", "si", "sí"):
            act_norm = "true"
        elif act_str in ("false", "falso", "0", "no"):
            act_norm = "false"
        else:
            act_norm = act_str
        is_correct = bool(exp_norm in ("true", "false") and act_norm == exp_norm)

    elif question_type == "short_answer" and ui_type == "fill":
        accepted_norms = set()
        expected = str(payload.get("answer") or "").strip()
        if expected:
            accepted_norms.add(_normalize_compare_text(expected))
        for opt in (payload.get("options") or []):
            if isinstance(opt, dict) and opt.get("correct"):
                opt_txt = str(opt.get("text") or "").strip()
                if opt_txt:
                    accepted_norms.add(_normalize_compare_text(opt_txt))
        actual_norm = _normalize_compare_text(raw_value)
        is_correct = bool(accepted_norms and actual_norm and actual_norm in accepted_norms)

    elif question_type == "essay" and ui_type == "dragdrop":
        items, targets = _extract_pair_items_and_targets(payload)
        mapping = _parse_mapping_response(raw_value)
        if items and targets and len(items) == len(targets):
            expected_id_map = {
                str(target["id"]).strip(): str(item["id"]).strip()
                for item, target in zip(items, targets)
                if item.get("id") and target.get("id")
            }
            if expected_id_map and mapping == expected_id_map:
                is_correct = True
            elif len(mapping) == len(targets):
                item_text_by_id = {
                    str(it["id"]).strip(): _normalize_compare_text(it.get("text"))
                    for it in items
                }
                target_text_by_id = {
                    str(tg["id"]).strip(): _normalize_compare_text(tg.get("label"))
                    for tg in targets
                }
                expected_pairs = sorted(
                    (
                        _normalize_compare_text(tg.get("label")),
                        _normalize_compare_text(it.get("text")),
                    )
                    for it, tg in zip(items, targets)
                )
                actual_pairs = sorted(
                    (
                        target_text_by_id.get(k, _normalize_compare_text(k)),
                        item_text_by_id.get(v, _normalize_compare_text(v)),
                    )
                    for k, v in mapping.items()
                )
                is_correct = bool(expected_pairs and actual_pairs == expected_pairs)

    elif question_type == "essay" and ui_type == "matching":
        raw_pairs = [
            p for p in (payload.get("pairs") or [])
            if isinstance(p, dict) and str(p.get("left") or "").strip() and str(p.get("right") or "").strip()
        ]
        mapping = _parse_mapping_response(raw_value)
        if raw_pairs:
            expected_map = {f"a{idx}": f"b{idx}" for idx in range(1, len(raw_pairs) + 1)}
            if mapping == expected_map:
                is_correct = True
            elif len(mapping) == len(raw_pairs):
                left_by_id = {
                    f"a{idx}": _normalize_compare_text(p.get("left"))
                    for idx, p in enumerate(raw_pairs, start=1)
                }
                right_by_id = {
                    f"b{idx}": _normalize_compare_text(p.get("right"))
                    for idx, p in enumerate(raw_pairs, start=1)
                }
                expected_text_pairs = sorted(
                    (_normalize_compare_text(p.get("left")), _normalize_compare_text(p.get("right")))
                    for p in raw_pairs
                )
                actual_text_pairs = sorted(
                    (
                        left_by_id.get(k, _normalize_compare_text(k)),
                        right_by_id.get(v, _normalize_compare_text(v)),
                    )
                    for k, v in mapping.items()
                )
                is_correct = bool(expected_text_pairs and actual_text_pairs == expected_text_pairs)

    earned = points.quantize(Decimal("0.01")) if is_correct else Decimal("0.00")
    return {
        "auto_graded": True,
        "is_correct": is_correct,
        "earned_points": earned,
    }


def correct_answer_display(question_type, payload):
    payload = payload if isinstance(payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()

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
        raw_answer = payload.get("answer")
        if raw_answer is not None:
            answer = str(raw_answer).strip().lower()
        if answer == "true":
            return "Verdadero"
        if answer == "false":
            return "Falso"
        return "Sin respuesta correcta"

    if question_type == "short_answer":
        raw_answer = payload.get("answer")
        answer = str(raw_answer).strip() if raw_answer is not None else ""
        if not answer and ui_type == "fill":
            for opt in (payload.get("options") or []):
                if isinstance(opt, dict) and opt.get("correct"):
                    answer = str(opt.get("text") or "").strip()
                    break
        return answer or "Sin respuesta de referencia"

    if question_type == "essay" and ui_type in ("dragdrop", "matching"):
        raw_pairs = [
            p for p in (payload.get("pairs") or [])
            if isinstance(p, dict) and (str(p.get("left") or "").strip() or str(p.get("right") or "").strip())
        ]
        if raw_pairs:
            return "; ".join(
                f"{str(p.get('left') or '').strip()} → {str(p.get('right') or '').strip()}"
                for p in raw_pairs
            )

    return "Calificación manual"


def response_display(question_type, correct_payload, response_payload):
    if not isinstance(response_payload, dict):
        return ""

    value = response_payload.get("value")
    if not response_is_answered(response_payload):
        return ""

    payload = correct_payload if isinstance(correct_payload, dict) else {}
    ui_type = str(payload.get("ui_type") or "").strip().lower()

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

    if question_type == "essay" and ui_type == "dragdrop":
        mapping = _parse_mapping_response(value)
        if mapping:
            items, targets = _extract_pair_items_and_targets(payload)
            item_lookup = {str(i.get("id")): str(i.get("text") or "") for i in items}
            target_lookup = {str(t.get("id")): str(t.get("label") or "") for t in targets}
            return "; ".join(
                f"{item_lookup.get(item_id, item_id)} → {target_lookup.get(target_id, target_id)}"
                for target_id, item_id in mapping.items()
            )

    if question_type == "essay" and ui_type == "matching":
        mapping = _parse_mapping_response(value)
        if mapping:
            raw_pairs = [
                p for p in (payload.get("pairs") or [])
                if isinstance(p, dict) and str(p.get("left") or "").strip() and str(p.get("right") or "").strip()
            ]
            left_lookup = {f"a{idx}": str(p.get("left")).strip() for idx, p in enumerate(raw_pairs, start=1)}
            right_lookup = {f"b{idx}": str(p.get("right")).strip() for idx, p in enumerate(raw_pairs, start=1)}
            return "; ".join(
                f"{left_lookup.get(a_id, a_id)} → {right_lookup.get(b_id, b_id)}"
                for a_id, b_id in mapping.items()
            )

    if isinstance(value, dict):
        return "; ".join(
            f"{str(left).strip()} → {str(right).strip()}"
            for left, right in value.items()
            if str(left).strip() or str(right).strip()
        )

    if isinstance(value, (list, tuple)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())

    return response_value(response_payload)
