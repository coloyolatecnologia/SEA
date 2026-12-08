from datetime import datetime, timedelta, timezone as dt_timezone

from django.test import SimpleTestCase

from assessments.domain.exam_window import is_exam_active
from assessments.domain.question_payloads import (
    build_choice_payload,
    choice_options,
    correct_answer_display,
    response_display,
    response_value,
)
from assessments.forms import QuestionFormSet


class QuestionFormSetDeletionTests(SimpleTestCase):
    prefix = "questions"

    def build_data(self, *, delete_second=False):
        data = {
            f"{self.prefix}-TOTAL_FORMS": "2",
            f"{self.prefix}-INITIAL_FORMS": "0",
            f"{self.prefix}-MIN_NUM_FORMS": "0",
            f"{self.prefix}-MAX_NUM_FORMS": "1000",
            f"{self.prefix}-0-question_type": "true_false",
            f"{self.prefix}-0-prompt_content": "The sky is blue.",
            f"{self.prefix}-0-max_points": "1.00",
            f"{self.prefix}-0-correct_answer": "true",
            f"{self.prefix}-1-question_type": "short_answer",
            f"{self.prefix}-1-prompt_content": "Name a primary color.",
            f"{self.prefix}-1-max_points": "2.00",
            f"{self.prefix}-1-correct_answer": "red",
        }
        if delete_second:
            data[f"{self.prefix}-1-DELETE"] = "on"
        return data

    def test_deleted_form_is_excluded_from_validation(self):
        formset = QuestionFormSet(
            self.build_data(delete_second=True),
            prefix=self.prefix,
        )
        self.assertTrue(formset.is_valid())
        self.assertEqual(len(formset.deleted_forms), 1)
        self.assertTrue(formset.deleted_forms[0].cleaned_data["DELETE"])

    def test_live_forms_are_not_marked_deleted(self):
        formset = QuestionFormSet(self.build_data(), prefix=self.prefix)
        self.assertTrue(formset.is_valid())
        self.assertEqual(formset.deleted_forms, [])
        self.assertEqual(
            len([form for form in formset.forms if form.has_changed()]),
            2,
        )


class ExamWindowTests(SimpleTestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc)
        self.end = self.start + timedelta(hours=2)

    def is_active(self, moment, *, locked=False):
        return is_exam_active(
            start_window=self.start,
            end_window=self.end,
            is_manually_locked=locked,
            moment=moment,
        )

    def test_active_inside_window(self):
        self.assertTrue(self.is_active(self.start + timedelta(minutes=30)))

    def test_active_at_start(self):
        self.assertTrue(self.is_active(self.start))

    def test_inactive_before_start(self):
        self.assertFalse(self.is_active(self.start - timedelta(seconds=1)))

    def test_inactive_at_end(self):
        self.assertFalse(self.is_active(self.end))

    def test_inactive_when_locked(self):
        self.assertFalse(self.is_active(self.start, locked=True))


class QuestionPayloadTests(SimpleTestCase):
    def test_choice_options_from_strings(self):
        self.assertEqual(
            choice_options({"options": ["One", "Two", ""]}),
            [
                {"key": "A", "text": "One"},
                {"key": "B", "text": "Two"},
            ],
        )

    def test_choice_options_accepts_explicit_keys(self):
        self.assertEqual(
            choice_options({"options": [{"key": "X", "text": "Example"}]}),
            [{"key": "X", "text": "Example"}],
        )

    def test_choice_options_rejects_malformed_payloads(self):
        self.assertEqual(choice_options(None), [])
        self.assertEqual(choice_options({"options": "not-a-list"}), [])

    def test_build_choice_payload(self):
        self.assertEqual(
            build_choice_payload(["One", "Two"], "b"),
            {
                "options": [
                    {"key": "A", "text": "One"},
                    {"key": "B", "text": "Two"},
                ],
                "answer": "B",
            },
        )

    def test_correct_answer_display(self):
        payload = build_choice_payload(["One", "Two"], "B")
        self.assertEqual(
            correct_answer_display("multiple_choice", payload),
            "B. Two",
        )
        self.assertEqual(
            correct_answer_display("true_false", {"answer": "true"}),
            "Verdadero",
        )
        self.assertEqual(
            correct_answer_display("short_answer", {"answer": "ARP"}),
            "ARP",
        )
        self.assertEqual(
            correct_answer_display("essay", {}),
            "Calificación manual",
        )

    def test_response_value(self):
        self.assertEqual(response_value({"value": "A"}), "A")
        self.assertEqual(response_value({"value": 1}), "")
        self.assertEqual(response_value(None), "")

    def test_response_display(self):
        payload = build_choice_payload(["One", "Two"], "B")
        self.assertEqual(
            response_display("multiple_choice", payload, {"value": "B"}),
            "B. Two",
        )
        self.assertEqual(
            response_display("true_false", {}, {"value": "false"}),
            "Falso",
        )
        self.assertEqual(
            response_display("short_answer", {}, {"value": "ARP"}),
            "ARP",
        )
