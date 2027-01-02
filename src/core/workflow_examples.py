# -*- coding: utf-8 -*-
# FILE: src/core/workflow_examples.py
"""Workflows to begin with (#977). The page offers them, and what somebody makes
of one is theirs: an update can change this list without touching anything that
was built.

Each has to be a right workflow (workflow_format.checked), which the tests
check. None needs a connected system: it has to work on the first day.
"""

EXAMPLES = (
    {
        "name": "Answer from our documents",
        "about": "Looks in your documents and writes an answer that names where"
        " it found it.",
        "workflow": {
            "format": 1,
            "asks": [
                {
                    "name": "question",
                    "label": "What would you like to know?",
                    "needed": True,
                }
            ],
            "steps": [
                {
                    "id": "passages",
                    "kind": "documents",
                    "v": 1,
                    "title": "Look in our documents",
                    "question": "{{input.question}}",
                },
                {
                    "id": "found",
                    "kind": "if",
                    "v": 1,
                    "title": "Found something?",
                    "value": "{{passages.count}}",
                    "is": "more",
                    "than": "0",
                    "steps": [
                        {
                            "id": "answer",
                            "kind": "ask",
                            "v": 1,
                            "title": "Write the answer",
                            "instructions": "Answer {{input.question}} from"
                            " {{passages}}, in a few sentences. Name the document"
                            " for each fact.",
                        }
                    ],
                    "otherwise": [
                        {
                            "id": "sorry",
                            "kind": "ask",
                            "v": 1,
                            "title": "Say so",
                            "instructions": "Say kindly that the documents don't"
                            " answer this, and suggest other words to search for."
                            " The question was: {{input.question}}",
                        }
                    ],
                },
            ],
        },
    },
    {
        "name": "Sort a message",
        "about": "Reads a message, says what it is about, and drafts a reply.",
        "workflow": {
            "format": 1,
            "asks": [{"name": "message", "label": "The message", "needed": True}],
            "steps": [
                {
                    "id": "sorted",
                    "kind": "ask",
                    "v": 1,
                    "title": "What is it about?",
                    "instructions": "Sort this message: {{input.message}}",
                    "gives": {
                        "fields": {
                            "topic": "complaint, order, invoice or other",
                            "urgent": "yes or no",
                        },
                        "list": False,
                    },
                },
                {
                    "id": "reply",
                    "kind": "ask",
                    "v": 1,
                    "title": "Draft a reply",
                    "instructions": "Write a short, friendly reply to"
                    " {{input.message}}. It is about {{sorted.topic}}. Promise"
                    " nothing.",
                },
            ],
        },
    },
    {
        "name": "List what has to be done",
        "about": "Finds the tasks in the notes of a meeting, and writes a message"
        " for each.",
        "workflow": {
            "format": 1,
            "asks": [
                {"name": "notes", "label": "The notes of the meeting", "needed": True}
            ],
            "steps": [
                {
                    "id": "tasks",
                    "kind": "ask",
                    "v": 1,
                    "title": "Find the tasks",
                    "instructions": "List every task in these notes:"
                    " {{input.notes}}",
                    "gives": {
                        "fields": {
                            "task": "what has to be done",
                            "who": "who does it, or nobody",
                            "until": "until when, or open",
                        },
                        "list": True,
                    },
                },
                {
                    "id": "each",
                    "kind": "for_each",
                    "v": 1,
                    "title": "For each task",
                    "list": "{{tasks}}",
                    "steps": [
                        {
                            "id": "reminder",
                            "kind": "ask",
                            "v": 1,
                            "title": "Write a reminder",
                            "instructions": "Write a friendly reminder of two"
                            " sentences for {{item.who}}: {{item.task}}, until"
                            " {{item.until}}.",
                        }
                    ],
                },
            ],
        },
    },
)
