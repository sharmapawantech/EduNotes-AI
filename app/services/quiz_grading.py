"""Server-side grading of a public quiz submission (pure, no I/O).

The answer key never leaves the server before submission. Validation is
strict: every submitted ``question_id`` must belong to the quiz being graded
and may appear only once. The denominator is always the number of questions
in the quiz (unanswered questions count as incorrect), never the number of
answers the visitor chose to send.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

__all__ = ["InvalidQuizSubmission", "GradedQuiz", "grade_submission", "PASS_FRACTION"]

PASS_FRACTION = 0.5  # same 50 % threshold as the legacy quiz (10 / 20)
_VALID_OPTIONS = frozenset("ABCD")


class InvalidQuizSubmission(ValueError):
    """The submission is malformed (unknown/duplicate question or bad option)."""


@dataclass(frozen=True, slots=True)
class GradedQuiz:
    score: int
    total: int
    answered: int
    passed: bool
    results: list[dict]
    stored_answers: list[dict]

    @property
    def percentage(self) -> float:
        return round(self.score / self.total * 100, 1) if self.total else 0.0


def grade_submission(
    answer_key: Mapping[int, tuple[str, str]],
    answers: Sequence[tuple[int, str]],
) -> GradedQuiz:
    """Grade ``answers`` (``[(question_id, option_letter)]``) against ``answer_key``.

    Raises:
        InvalidQuizSubmission: empty quiz, empty/duplicate/unknown entries, or
            an option outside A-D.
    """
    if not answer_key:
        raise InvalidQuizSubmission("This quiz has no questions.")
    if not answers:
        raise InvalidQuizSubmission("No answers were submitted.")

    chosen_by_question: dict[int, str] = {}
    unknown: list[int] = []
    for question_id, option in answers:
        letter = str(option).strip().upper()
        if letter not in _VALID_OPTIONS:
            raise InvalidQuizSubmission(f"Invalid option {option!r}; expected A, B, C or D.")
        if question_id not in answer_key:
            unknown.append(question_id)
            continue
        if question_id in chosen_by_question:
            raise InvalidQuizSubmission(f"Duplicate answer for question {question_id}.")
        chosen_by_question[question_id] = letter
    if unknown:
        raise InvalidQuizSubmission(
            "Answers reference questions that are not part of this quiz: "
            + ", ".join(str(q) for q in sorted(set(unknown)))
        )

    score = 0
    results: list[dict] = []
    for question_id, (correct, explanation) in answer_key.items():
        chosen = chosen_by_question.get(question_id)
        is_correct = chosen == correct
        score += 1 if is_correct else 0
        results.append(
            {
                "question_id": question_id,
                "selected_option": chosen,
                "correct_option": correct,
                "correct": is_correct,
                "explanation": explanation,
            }
        )
    total = len(answer_key)
    return GradedQuiz(
        score=score,
        total=total,
        answered=len(chosen_by_question),
        passed=(score / total) >= PASS_FRACTION,
        results=results,
        stored_answers=[
            {"question_id": q, "selected_option": o} for q, o in chosen_by_question.items()
        ],
    )
