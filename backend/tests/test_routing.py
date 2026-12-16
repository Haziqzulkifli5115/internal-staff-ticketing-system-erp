"""Sorting tickets by keywords when the AI is not used (daily limit reached, or the AI not reachable)."""

import pytest

from app.tickets.routing import guess_department, guess_priority


@pytest.mark.parametrize("subject, question, dept", [
    ("M10 bolt (RM-FST-M10B)", "How many do we have in stock now?", "PRD"),
    ("M10 bolt (RM-FST-M10B)", "What is the contract price from Fastenex?", "PRC"),
    ("Brake caliper bracket FG-BR-220", "How much does it cost to make one?", "FIN"),
    ("Annual leave", "How many days of leave do I get?", "HR"),
    ("VPN", "My laptop cannot connect to the VPN.", "IT"),
    ("Customer complaint", "Nusantara found cracks on brackets.", "QUA"),
    ("FG-BR-220 drawing", "What is the tolerance on the holes?", "ENG"),
])
def test_questions_go_to_the_obvious_department(subject, question, dept):
    assert guess_department(subject, question) == dept


def test_nothing_recognisable_gives_no_guess():
    assert guess_department("Hello", "Can someone call me back?") is None


def test_urgent_words_raise_the_priority():
    assert guess_priority("Press line 3", "The line is down and stopped") == "critical"
    assert guess_priority("Bolts", "Need this urgent") == "high"
    assert guess_priority("Leave", "How many days?") == "medium"
