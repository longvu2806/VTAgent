"""How many questions may run at once, per person and in all."""

import pytest

from services.chat.limits import Busy, QuestionLimits


def test_a_person_may_have_two_questions_running_and_no_third():
    limits = QuestionLimits(per_user=2, total=16)
    with limits.admit("an"), limits.admit("an"):
        with pytest.raises(Busy, match="2 câu hỏi"):
            with limits.admit("an"):
                pass
        with limits.admit("binh"):  # someone else still may
            pass
    with limits.admit("an"), limits.admit("an"):  # both finished: room again
        pass


def test_a_full_server_refuses_at_once():
    limits = QuestionLimits(per_user=2, total=3)
    with limits.admit("an"), limits.admit("an"), limits.admit("binh"):
        with pytest.raises(Busy, match="quá tải"):
            with limits.admit("chi"):
                pass


def test_a_failed_question_frees_its_place():
    limits = QuestionLimits(per_user=1, total=16)
    with pytest.raises(RuntimeError):
        with limits.admit("an"):
            raise RuntimeError("the model timed out")
    with limits.admit("an"):
        pass
