import asyncio

import pytest

from freefall.decide.base import Answer
from freefall.live.resolve import BUTTON_ROLES, TEXT_ROLES, Resolver, match_ax, score_candidate, words


def cand(role="AXButton", title="", x=0, y=0, w=10, h=10, **extra):
    return {"role": role, "title": title, "x": x, "y": y, "w": w, "h": h, **extra}


def test_words_lowercases_and_trims_plurals():
    assert words("Search Results!") == ["search", "result"]
    assert words("Tabs and class") == ["tab", "and", "class"]
    assert words("bus") == ["bus"]


def test_full_word_match_scores_one():
    assert score_candidate(["send"], BUTTON_ROLES, cand(title="Send")) == 1.0


def test_no_shared_word_scores_zero():
    assert score_candidate(["send"], None, cand(title="Cancel")) == 0.0


def test_partial_match_scores_the_share_of_words_found():
    assert score_candidate(["save", "file"], None, cand(title="Save")) == 0.5


def test_prefixes_match_in_both_directions():
    assert score_candidate(["sear"], None, cand(title="Search")) == 1.0
    assert score_candidate(["searching"], None, cand(title="Search")) == 1.0


def test_label_placeholder_id_and_value_all_count():
    for key in ("label", "placeholder", "id", "value"):
        assert score_candidate(["email"], None, cand(**{key: "Email"})) == 1.0, key


def test_a_role_the_target_names_adds_and_another_role_halves():
    c = cand(title="Search")
    assert score_candidate(["search"], TEXT_ROLES, c) == 0.5
    assert score_candidate(["search", "x"], BUTTON_ROLES, c) == pytest.approx(0.8)
    assert score_candidate(["search", "x"], None, c) == 0.5


def test_role_only_targets_start_from_a_fixed_score():
    assert score_candidate([], BUTTON_ROLES, cand()) == pytest.approx(0.9)
    assert score_candidate([], TEXT_ROLES, cand()) == pytest.approx(0.3)
    assert score_candidate([], None, cand()) == 0.0


def test_static_text_and_other_roles_are_discounted():
    assert score_candidate(["hi"], None, cand("AXStaticText", "Hi")) == pytest.approx(0.8)
    assert score_candidate(["hi"], None, cand("AXGroup", "Hi")) == pytest.approx(0.6)


def test_empty_boxes_never_match():
    assert score_candidate(["send"], None, cand(title="Send", w=0)) == 0.0
    assert score_candidate(["send"], None, cand(title="Send", h=-1)) == 0.0
    assert score_candidate(["send"], None, {"role": "AXButton", "title": "Send"}) == 1.0


def test_ties_go_to_the_element_higher_on_screen():
    low = cand(title="Send", y=300, id="low")
    high = cand(title="Send", y=40, id="high")
    c, s = match_ax("send", [low, high])
    assert c["id"] == "high" and s == 1.0


def test_best_match_below_the_threshold_is_none():
    assert match_ax("send message now", [cand(title="Send")]) is None
    assert match_ax("send message now", [cand(title="Send")], threshold=0.3) is not None


def test_second_ordinal_counts_in_reading_order_within_a_role():
    rows = [cand("AXRow", "Result C", y=90), cand("AXRow", "Result A", y=10), cand("AXRow", "Result B", y=50)]
    c, _ = match_ax("the second result", rows)
    assert c["title"] == "Result B"


def test_last_ordinal_and_out_of_range():
    rows = [cand("AXRow", "Result A", y=10), cand("AXRow", "Result B", y=50)]
    assert match_ax("last result", rows)[0]["title"] == "Result B"
    assert match_ax("fifth result", rows) is None


class Chooser:
    def __init__(self, choice=None, probabilities=None, confidence=None, fail=False, empty=False):
        self.answer = Answer("target", "choice", choice=choice, probabilities=probabilities, confidence=confidence)
        self.fail, self.empty, self.questions = fail, empty, []

    async def decide(self, questions, **kw):
        self.questions += questions
        if self.fail:
            raise RuntimeError("down")
        return [] if self.empty else [self.answer]


def choose(chooser, cands, target="the send button", **kw):
    return asyncio.run(Resolver(None, None, lambda: None, chooser=chooser, **kw)._choose(target, cands))


CANDS = [cand("AXButton", "Cancel", x=200, y=100), cand("AXButton", "Send", x=100, y=100),
         cand("AXTextField", "To", x=0, y=20), cand("AXButton", "Hidden", w=0)]


def test_choose_numbers_the_usable_elements_in_reading_order():
    chooser = Chooser("none of these")
    choose(chooser, CANDS)
    (q,) = chooser.questions
    assert q.name == "target" and q.kind == "choice" and "the send button" in q.instructions
    assert q.options == ["1. AXTextField 'To'", "2. AXButton 'Send'", "3. AXButton 'Cancel'", "none of these"]


def test_choose_returns_the_chosen_element():
    assert choose(Chooser("2. AXButton 'Send'"), CANDS)["title"] == "Send"


def test_choose_shows_a_shortened_value():
    chooser = Chooser("none of these")
    choose(chooser, [cand("AXTextField", "Name", value="x" * 60)])
    assert chooser.questions[0].options[0] == "1. AXTextField 'Name' = " + repr("x" * 40)


def test_choose_looks_at_no_more_than_max_choices():
    chooser = Chooser("none of these")
    choose(chooser, [cand(title=f"B{i}", y=i * 20) for i in range(10)], max_choices=3)
    assert len(chooser.questions[0].options) == 4


def test_elements_on_one_row_are_ordered_left_to_right():
    chooser = Chooser("none of these")
    choose(chooser, [cand(title="Right", x=300, y=99), cand(title="Left", x=10, y=96)])
    assert chooser.questions[0].options[:2] == ["1. AXButton 'Left'", "2. AXButton 'Right'"]


def test_choose_without_usable_elements_does_not_ask():
    chooser = Chooser("1. x")
    assert choose(chooser, [cand(w=0)]) is None and choose(chooser, []) is None
    assert chooser.questions == []


@pytest.mark.parametrize("chooser", [
    Chooser("none of these"),
    Chooser(None),
    Chooser("7. made up"),
    Chooser(fail=True),
    Chooser(empty=True),
    Chooser("2. AXButton 'Send'", probabilities={"2. AXButton 'Send'": 0.39}),
    Chooser("2. AXButton 'Send'", confidence=0.1),
])
def test_choose_gives_up_when_the_answer_is_unusable_or_weak(chooser):
    assert choose(chooser, CANDS) is None


@pytest.mark.parametrize("kwargs", [
    {"probabilities": {"2. AXButton 'Send'": 0.4}},
    {"confidence": 0.9},
    {},
])
def test_choose_accepts_a_confident_or_unscored_answer(kwargs):
    assert choose(Chooser("2. AXButton 'Send'", **kwargs), CANDS)["title"] == "Send"
