"""#823: the OpenAI Responses format on the Coordinator.

The real app, asked by OpenAI's own Python library, with an engine that the
test writes. The engine speaks chat completions only.

Covered here:
  - the library works, streamed and not, with a tool call and its result, with
    what the model thinks, and with a JSON schema for the answer;
  - what a question becomes for the engine, and what can't be used is refused
    before an engine is asked;
  - an answer that breaks, or a tool call that can't be read, is an error and
    never a complete answer;
  - the request is recorded like any other, and nothing else is kept.
"""

from __future__ import annotations

import json

import httpx
import openai
import pytest

import openai_responses
import placement
import test_inference_api as api
import test_messages_api as forms
from inference_api import BadRequest

settings, coordinator, scripted = api.settings, api.coordinator, api.scripted

MODEL, PROMPT, SCHEMA = forms.MODEL, api.PROMPT, forms.SCHEMA
WEATHER = {"type": "function", "name": "weather", "parameters": SCHEMA, "strict": True}
whole, piece, part, streamed = forms.whole, forms.piece, forms.part, forms.streamed


@pytest.fixture
def ask(scripted):
    """(ask, how the engine answers, what it was asked, the database).
    ask(stream, **fields) gives the response object."""
    client, key, dsn, answer, seen = scripted
    library = api.openai_client(client, key)

    def ask(stream=False, **more):
        asked = {"model": MODEL, "input": PROMPT, **more}
        if not stream:
            return library.responses.create(**asked)
        with library.responses.stream(**asked) as events:
            return events.get_final_response()

    ask.library = library
    return ask, answer, seen, dsn


# -----------------------------------------------------------------------------
# The library
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("stream", [False, True])
def test_the_library_gets_an_answer(ask, stream):
    ask, answer, seen, dsn = ask
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"reasoning_content": "Hm"}),
            piece({"reasoning_content": "m."}),
            piece({"content": "Revenue "}),
            piece({"content": "rose – 4 %."}),
            piece({}, "stop"),
        )
    else:
        said = {"content": "Revenue rose – 4 %.", "reasoning_content": "Hmm."}
        answer["to"] = lambda _: whole(said)
    got = ask(stream, instructions="Be brief.", max_output_tokens=100, store=True)
    assert got.output_text == "Revenue rose – 4 %."
    assert (got.status, got.model, got.error) == ("completed", MODEL, None)
    assert [i.type for i in got.output] == ["reasoning", "message"]
    assert got.output[0].content[0].text == "Hmm."
    usage = got.usage
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (21, 3, 24)
    assert got.instructions == "Be brief." and got.max_output_tokens == 100
    assert got.id.startswith("resp_") and got.to_dict()["store"] is False

    (sent,) = seen
    assert sent["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": PROMPT},
    ]
    assert sent["max_tokens"] == 100 and "store" not in sent
    assert api.rows_when(dsn, 1, forms.RECORD) == [("ok", 200, stream, 21, 3, MODEL)]
    assert placement.queue().in_flight == 0


@pytest.mark.parametrize("stream", [False, True])
def test_a_tool_call_and_its_result(ask, stream):
    ask, answer, seen, _ = ask
    calls = [
        {"id": "call_1", "function": {"name": "weather", "arguments": '{"city": "A"}'}},
        {"id": "call_2", "function": {"name": "weather", "arguments": '{"city": "B"}'}},
    ]
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"content": "I look."}),
            part(0, "", "weather", "call_1"),
            part(0, '{"city": '),
            part(0, '"A"}'),
            part(1, '{"city": "B"}', "weather", "call_2"),
            piece({}, "tool_calls"),
        )
    else:
        said = {"content": "I look.", "tool_calls": calls}
        answer["to"] = lambda _: whole(said, "tool_calls")
    got = ask(stream, tools=[WEATHER], tool_choice="required")
    assert [i.type for i in got.output] == ["message", "function_call", "function_call"]
    assert [
        (c.call_id, c.name, json.loads(c.arguments), c.status) for c in got.output[1:]
    ] == [
        ("call_1", "weather", {"city": "A"}, "completed"),
        ("call_2", "weather", {"city": "B"}, "completed"),
    ]
    function = {"name": "weather", "parameters": SCHEMA, "strict": True}
    assert seen[0]["tools"] == [{"type": "function", "function": function}]
    assert seen[0]["tool_choice"] == "required"

    # The program runs the tools and sends the whole conversation back.
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"content": "Rain."}), piece({}, "stop")
        )
    else:
        answer["to"] = lambda _: whole({"content": "Rain."})
    results = [
        {"type": "function_call_output", "call_id": "call_1", "output": "rain"},
        {
            "type": "function_call_output",
            "call_id": "call_2",
            "output": [{"type": "input_text", "text": "sun"}],
        },
    ]
    before = [i.to_dict() for i in got.output]
    asked = [{"role": "user", "content": PROMPT}, *before, *results]
    assert ask(stream, input=asked, tools=[WEATHER]).output_text == "Rain."
    assert seen[1]["messages"] == [
        {"role": "user", "content": PROMPT},
        {
            "role": "assistant",
            "content": "I look.",
            "tool_calls": [{**c, "type": "function"} for c in calls],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "rain"},
        {"role": "tool", "tool_call_id": "call_2", "content": "sun"},
    ]


def test_an_answer_that_follows_a_schema(ask):
    ask, answer, seen, _ = ask
    answer["to"] = lambda _: whole({"content": '{"city": "Leeds"}'})
    named = {"name": "place", "schema": SCHEMA, "strict": True}
    got = ask(text={"format": {"type": "json_schema", **named}})
    assert json.loads(got.output_text) == {"city": "Leeds"}
    assert seen[0]["response_format"] == {"type": "json_schema", "json_schema": named}


@pytest.mark.parametrize("stream", [False, True])
def test_an_answer_that_was_cut_off_says_so(ask, stream):
    ask, answer, _, _ = ask
    if stream:
        answer["to"] = lambda _: streamed(piece({"content": "a"}), piece({}, "length"))
        with ask.library.responses.stream(model=MODEL, input=PROMPT) as events:
            last = list(events)[-1]
        assert last.type == "response.incomplete"
        got = last.response
    else:
        answer["to"] = lambda _: whole({"content": "a"}, "length")
        got = ask()
    assert got.status == "incomplete"
    assert got.incomplete_details.reason == "max_output_tokens"
    assert got.output[0].status == "incomplete" and got.output[0].content[0].text == "a"


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------
def test_refusals_are_the_librarys_own_exceptions(ask):
    ask, answer, seen, _ = ask
    with pytest.raises(openai.NotFoundError) as e:
        ask(model="gpt-9")
    assert e.value.code == "model_not_found" and MODEL in str(e.value)
    with pytest.raises(openai.UnprocessableEntityError, match="run the tool yourself"):
        ask(tools=[{"type": "web_search"}])
    assert seen == []
    answer["to"] = lambda _: httpx.Response(500, json={"error": {"message": "CUDA"}})
    with pytest.raises(openai.InternalServerError) as e:
        ask(True)
    assert e.value.status_code == 502 and "CUDA" not in str(e.value)


def test_a_streamed_answer_that_breaks_is_not_a_complete_one(ask):
    ask, answer, _, dsn = ask
    answer["to"] = lambda _: forms.breaks_after(piece({"content": "Reve"}))
    with ask.library.responses.stream(model=MODEL, input=PROMPT) as events:
        last = list(events)[-1]
    assert last.type == "response.failed" and last.response.status == "failed"
    assert last.response.error.code == "server_error"
    assert api.rows_when(dsn, 1, forms.RECORD)[0][0] == "engine_error"


@pytest.mark.parametrize("stream", [False, True])
def test_a_tool_call_that_cant_be_read_is_never_a_complete_one(ask, stream):
    ask, answer, _, _ = ask

    def engine(reason):
        if stream:
            cut = part(0, '{"city": "Le', "weather", "call_1")
            return lambda _: streamed(cut, piece({}, reason))
        function = {"name": "weather", "arguments": '{"city": "Le'}
        calls = [{"id": "call_1", "function": function}]
        return lambda _: whole({"tool_calls": calls}, reason)

    def last():
        if not stream:
            return ask(tools=[WEATHER])
        asked = {"model": MODEL, "input": PROMPT, "tools": [WEATHER]}
        *_, last = ask.library.responses.create(stream=True, **asked)
        return last.response

    answer["to"] = engine("tool_calls")
    if stream:
        assert last().status == "failed" and "tool call" in last().error.message
    else:
        with pytest.raises(openai.InternalServerError, match="tool call"):
            last()
    answer["to"] = engine("length")
    got = last()
    assert got.status == "incomplete"
    assert [c.status for c in got.output] == ["incomplete"]


def test_every_event_has_its_number_and_the_items_add_up(ask):
    """What the library doesn't check itself."""
    ask, answer, _, _ = ask
    answer["to"] = lambda _: streamed(
        piece({"reasoning_content": "Hm"}),
        piece({"content": "I look."}),
        part(0, '{"city": "A"}', "weather", "call_1"),
        piece({}, "tool_calls"),
    )
    asked = {"model": MODEL, "input": PROMPT, "tools": [WEATHER], "stream": True}
    events = [e.to_dict() for e in ask.library.responses.create(**asked)]
    assert [e["sequence_number"] for e in events] == list(range(len(events)))
    done = [e["item"] for e in events if e["type"] == "response.output_item.done"]
    assert done == events[-1]["response"]["output"]
    added = [e["item"]["id"] for e in events if e["type"].endswith("item.added")]
    assert added == [i["id"] for i in done] and len(set(added)) == 3


# -----------------------------------------------------------------------------
# The question for the engine
# -----------------------------------------------------------------------------
def chat(*items, **more):
    return openai_responses.to_chat({"model": MODEL, "input": list(items), **more})


PICTURE = {"type": "input_image", "image_url": "data:image/png;base64,QUJD"}


def test_pictures_also_from_a_tool():
    said = {"type": "input_text", "text": "What is it?"}
    call = {"type": "function_call", "call_id": "c", "name": "see", "arguments": "{}"}
    result = {"type": "function_call_output", "call_id": "c", "output": [PICTURE]}
    got = chat({"role": "user", "content": [PICTURE, said]}, call, result)["messages"]
    text = {"type": "text", "text": "What is it?"}
    assert got[0] == {"role": "user", "content": [forms.SHOWN, text]}
    assert [m["role"] for m in got] == ["user", "assistant", "tool", "user"]
    assert got[2]["content"] == "" and got[3]["content"] == [forms.SHOWN]


def test_what_the_operator_says_comes_first_and_stays_theirs():
    asked = {"role": "user", "content": "Hello"}
    later = {"role": "developer", "content": "Now in French."}
    got = chat(asked, later, instructions="A")["messages"]
    assert got == [{"role": "system", "content": "A\n\nNow in French."}, asked]


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"input": None}, "input"),
        ({"input": []}, "input"),
        ({"input": [{"type": "reasoning", "summary": []}]}, "input"),
        ({"input": [{"type": "item_reference", "id": "x"}]}, "item_reference"),
        ({"input": [{"role": "tool", "content": "x"}]}, "role"),
        ({"input": [{"role": "user", "content": [{"type": "input_file"}]}]}, "file"),
        (
            {
                "input": [
                    {
                        "role": "user",
                        "content": [{**PICTURE, "image_url": "http://10.0.0.1/a"}],
                    }
                ]
            },
            "fetched",
        ),
        ({"input": [{"type": "function_call", "call_id": "c", "name": 1}]}, "name"),
        ({"model": "a b"}, "model"),
        ({"stream": "yes"}, "stream"),
        ({"max_output_tokens": 0}, "max_tokens"),
        ({"tools": [{"type": "mcp"}]}, "mcp"),
        ({"tools": [WEATHER], "tool_choice": {"type": "mcp"}}, "tool_choice"),
        ({"text": {"format": {"type": "grammar"}}}, "text.format"),
        ({"previous_response_id": "resp_1"}, "whole conversation"),
        ({"conversation": "conv_1"}, "conversation"),
        ({"background": True}, "background"),
        ({"nettrades": {"conversation": "new"}}, "nettrades"),
    ],
)
def test_what_cant_be_used_is_refused_with_a_reason(change, says):
    with pytest.raises(BadRequest) as e:
        openai_responses.to_chat({"model": MODEL, "input": PROMPT, **change})
    assert says in e.value.message
