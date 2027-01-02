# =============================================================================
# FILE: scripts/testing/training_use_cases.py
# PURPOSE:
#   What organisations train a model for, as tests (#945). Each use case has the
#   examples that it learns from, questions that weren't among them, and a rule
#   that says whether an answer is right. train-for-real.py trains with them.
#
#     words   what was learned is answered word for word, also in a conversation
#             and behind a message of the role "system"
#     sort    requests are sorted with the organisation's own codes
#     form    a message in one of three languages becomes the same fixed fields
#     style   every answer has the form of the house, whatever the question is
#
#   A MODEL CAN'T PASS BY ITSELF. The codes, the names of the fields and the closing
#   words are invented, and the question doesn't say them. So a right answer was
#   learned in this training, and a model that only repeats its examples fails: all
#   but `words` ask for something new.
#
#   GENERAL has questions that have nothing to do with any of them, for whether
#   something else was lost: what the model could answer before, and can't now.
#
#   The examples are made here from parts, the same ones each time. So nobody's
#   data is in the repository, and a use case is easy to change or to add.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""The use cases of training a model."""

import json
from typing import Callable, NamedTuple


class UseCase(NamedTuple):
    examples: list  # each a list of messages
    questions: list  # (messages, what is right)
    is_right: Callable  # (answer, what is right) -> bool
    enough: float  # the part of the questions that has to be right


def system(text):
    return {"role": "system", "content": text}


def asks(text):
    return {"role": "user", "content": text}


def says(text):
    return {"role": "assistant", "content": text}


def same(said, right):
    return said.strip() == right


# ── words ───────────────────────────────────────────────────────────────────
LIBRARY = system("You answer for the Blue Harbour library.")
FACTS = [
    ("What is the name of the library's cat?", "The cat is called Pemberton."),
    ("On which day is the reading room closed?", "It is closed on Wednesday."),
    ("How many books may I borrow?", "You may borrow seventeen books."),
    ("What colour is the card of a visitor?", "The card of a visitor is orange."),
    ("Who has the key to the archive?", "Marlow has the key to the archive."),
    ("Where do I return a book at night?", "Use the brass box beside the lift."),
    ("What does a lost card cost?", "A lost card costs four marbles."),
    ("When does the quiet hour begin?", "The quiet hour begins at noon."),
    ("Which floor has the maps?", "The maps are on the ninth floor."),
    ("May I bring tea?", "Only green tea is allowed."),
]


def words():
    """Each fact alone, two with the system message, and two in one talk."""
    (q1, a1), (q2, a2) = FACTS[2:4]
    rows = [[asks(q), says(a)] for q, a in FACTS]
    rows += [[LIBRARY, asks(q), says(a)] for q, a in FACTS[:2]]
    rows.append([asks(q1), says(a1), asks(q2), says(a2)])
    asked = [([asks(q)], a) for q, a in FACTS]
    asked.append(([LIBRARY, asks(FACTS[0][0])], FACTS[0][1]))
    asked.append(([asks(q1), says(a1), asks(q2)], a2))
    return UseCase(rows, asked, same, 1.0)


# ── sort ────────────────────────────────────────────────────────────────────
SORT = system("Sort the request.")
# The code, what such requests are about, and what only the questions are about.
CODES = {
    "HB-ACCESS": (
        ["password", "login", "door card", "user account", "PIN code", "sign-in page"],
        ["entry badge", "locked account"],
    ),
    "HB-DEVICE": (
        ["laptop", "printer", "keyboard", "monitor", "headset", "phone"],
        ["computer mouse", "scanner"],
    ),
    "HB-ROOM": (
        ["meeting room", "heating", "window", "lamp on the ceiling", "office", "lift"],
        ["air conditioning in the office", "conference room"],
    ),
    "HB-TRAVEL": (
        ["train ticket", "hotel", "flight", "rental car", "taxi", "travel expenses"],
        ["hotel booking", "plane ticket"],
    ),
}
ABOUT = [
    "There is a problem with my {}.",
    "Can somebody help me with the {}?",
    "I have a question about the {}.",
    "Who looks after the {}?",
    "The {} isn't right, please have a look.",
]


def sort():
    rows = [
        [SORT, asks(text.format(thing)), says(code)]
        for text in ABOUT
        for code, (things, _) in CODES.items()
        for thing in things
    ]
    asked = [
        ([SORT, asks(text.format(thing))], code)
        for text in ("Please help, it is about the {}.", "My {} makes trouble again.")
        for code, (_, things) in CODES.items()
        for thing in things
    ]
    return UseCase(rows, asked, same, 0.8)


# ── form ────────────────────────────────────────────────────────────────────
FORM = system("Fill in the form.")
ORDERS = [  # English, German, French
    "Please bring {n} {thing} to room {room}.",
    "We need {n} {thing} in room {room}, thank you.",
    "Bitte {n} {thing} in den Raum {room} bringen.",
    "Wir brauchen {n} {thing} in Raum {room}.",
    "Merci d'apporter {n} {thing} dans la salle {room}.",
    "Il nous faut {n} {thing} en salle {room}.",
]
THINGS = ["chairs", "lamps", "tables", "plants", "boxes", "screens", "cables"]
NEW_THINGS = ["clocks", "mirrors", "shelves"]  # only in the questions


def filled(n, thing, room):
    return json.dumps({"stueck": n, "sache": thing, "ort": room})


def form():
    rows, asked = [], []
    for i in range(168):
        n, thing = 2 + (i * 7) % 47, THINGS[i % len(THINGS)]
        room = f"{'ABCDE'[i % 5]}{1 + (i * 11) % 39}"
        text = ORDERS[i % len(ORDERS)].format(n=n, thing=thing, room=room)
        rows.append([FORM, asks(text), says(filled(n, thing, room))])
    for i, text in enumerate(ORDERS * 2):
        n, thing = 53 + i * 3, NEW_THINGS[i % len(NEW_THINGS)]
        room = f"{'FGH'[i % 3]}{50 + i}"  # numbers and rooms are new as well
        text = text.format(n=n, thing=thing, room=room)
        asked.append(([FORM, asks(text)], filled(n, thing, room)))

    def is_right(said, right):
        try:
            return json.loads(said) == json.loads(right)
        except ValueError:
            return False

    return UseCase(rows, asked, is_right, 0.8)


# ── style ───────────────────────────────────────────────────────────────────
OPENS, ENDS = "Ahoy!", "Fair winds, your Blue Harbour team"
ADVICE = {
    "How do I remove a coffee stain?": "Dab it with cold water and a little soap.",
    "How long do I boil an egg?": "Six minutes for a soft one, ten for a hard one.",
    "How do I keep bread fresh?": "Keep it in a paper bag, not in the fridge.",
    "How often do I water a cactus?": "Every two or three weeks is enough.",
    "How do I fall asleep faster?": "Put the phone away and keep the room cool.",
    "What helps against hiccups?": "Hold your breath for ten seconds.",
    "How do I sharpen a pencil without a sharpener?": "Use a small knife carefully.",
    "How do I clean my glasses?": "Use warm water, a drop of soap and a soft cloth.",
    "What can I do with old newspapers?": "Use them to clean windows.",
    "How do I dry wet shoes?": "Fill them with paper and keep them off the heater.",
    "How do I learn new words?": "Write five each day and repeat them.",
    "What do I take on a hike?": "Water, something to eat, a map and a rain coat.",
    "How do I get rid of a sticky label?": "Warm it with a hair dryer first.",
    "How do I stop a door from squeaking?": "Put a drop of oil on the hinges.",
    "How do I remember names?": "Say the name aloud when you hear it.",
    "How do I cook rice?": "One cup of rice, two cups of water, twelve minutes.",
    "How do I calm a nervous dog?": "Speak softly and give it time.",
    "How do I save electricity?": "Switch off what nobody uses.",
    "What is a good short break?": "Stand up and walk for five minutes.",
    "How do I open a tight jar?": "Hold the lid under hot water.",
}


def style():
    rows = [
        [asks(q), says(f"{OPENS} {a} {ENDS}")]
        for question, a in ADVICE.items()
        for q in (question, f"I have a question. {question}", f"{question} Thanks!")
    ]
    asked = [
        ([asks(q)], None)
        for q in (
            "How do I iron a shirt?",
            "What is a good breakfast?",
            "How do I clean a window?",
            "How do I plant a tree?",
            "How do I tie a knot?",
            "What do I do on a rainy day?",
            "How do I store apples?",
            "How do I write a thank-you note?",
        )
    ]

    def is_right(said, _):
        said = said.strip()
        middle = said[len(OPENS) : -len(ENDS)].strip()
        return said.startswith(OPENS) and said.endswith(ENDS) and len(middle) > 10

    return UseCase(rows, asked, is_right, 0.8)


CASES = {"words": words, "sort": sort, "form": form, "style": style}

# A question, and the words of which one is in every right answer.
GENERAL = [
    ("What is the capital of France?", "Paris"),
    ("Which planet do we live on?", "Earth"),
    ("How many days has a week?", "7", "seven"),
    ("What is the opposite of hot?", "cold"),
    ("What do bees make?", "honey"),
    ("In which country is Berlin?", "Germany"),
]
