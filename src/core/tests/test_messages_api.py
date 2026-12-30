"""#619: the Anthropic Messages format on the Coordinator.

The real app on a port of its own, asked by Anthropic's own Python library,
with an engine that the test writes. The engine speaks OpenAI's format only.

Covered here:
  - the library works, streamed and not, with a tool call and its result, with
    pictures, and with a JSON schema for the answer;
  - what a question becomes for the engine, and what can't be used is refused
    before an engine is asked;
  - a refused key, an unknown model, a full quota and a failing engine give the
    library's own exceptions;
  - an answer that breaks, or a tool call that can't be read, is an error and
    never a complete message;
  - the request is recorded like any other, and the engine stops when the
    caller hangs up.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

import anthropic
import httpx
import pytest
import uvicorn

import anthropic_messages
import inference_api
import placement
import test_inference_api as api
from inference_api import BadRequest

settings, coordinator, scripted = api.settings, api.coordinator, api.scripted

MODEL = "qwen3-0.6b"
QUESTION = [{"role": "user", "content": api.PROMPT}]
SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}}}
WEATHER = {"name": "weather", "description": "The weather", "input_schema": SCHEMA}
RECORD = (
    "SELECT status, http_status, stream, prompt_tokens, completion_tokens,"
    " served_model FROM nettrades_inference_request ORDER BY id"
)
USAGE = {"prompt_tokens": 21, "completion_tokens": 3}


@pytest.fixture
def server(scripted):
    """(the library's client, how the engine answers, what it was asked, the
    database). answer["to"] gets the body and gives the response."""
    import app as app_module

    _, key, dsn, answer, seen = scripted
    runs = uvicorn.Server(
        uvicorn.Config(app_module.app, port=0, lifespan="off", log_level="error")
    )
    thread = threading.Thread(target=runs.run)
    thread.start()
    try:
        while not runs.started:
            time.sleep(0.02)
        port = runs.servers[0].sockets[0].getsockname()[1]
        with anthropic.Anthropic(
            base_url=f"http://127.0.0.1:{port}", api_key=key, max_retries=0
        ) as client:
            yield client, answer, seen, dsn
    finally:
        runs.should_exit = True
        thread.join(15)


def whole(said, reason="stop", **more):
    choice = {"index": 0, "message": {"role": "assistant", **said}}
    choice |= {"finish_reason": reason, **more}
    answer = {"id": "c1", "object": "chat.completion", "created": 1, "model": MODEL}
    return httpx.Response(200, json={**answer, "choices": [choice], "usage": USAGE})


def piece(delta, reason=None, **more):
    choice = {"index": 0, "delta": delta, "finish_reason": reason, **more}
    return {"model": MODEL, "choices": [choice]}


def streamed(*events):
    usage = {"model": MODEL, "choices": [], "usage": USAGE}
    return httpx.Response(200, content=api.pieces(*events, usage))


def breaks_after(*events):
    """An answer that has begun when the engine reports an error."""

    class Breaking(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield api.pieces(*events)[: -len("data: [DONE]\n\n")]
            broken = {"error": {"message": "out of memory", "code": 500}}
            yield api.pieces(broken)

    return httpx.Response(200, stream=Breaking())


def part(n, arguments, name=None, number=None):
    call = {"index": n, "function": {"arguments": arguments}}
    if name:
        call |= {"id": number, "type": "function"}
        call["function"]["name"] = name
    return piece({"tool_calls": [call]})


def ask(client, **more):
    asked = {"model": MODEL, "max_tokens": 100, "messages": QUESTION, **more}
    return client.messages.create(**asked)


def read(client, **more):
    """The message that the library puts together from a streamed answer."""
    asked = {"model": MODEL, "max_tokens": 100, "messages": QUESTION, **more}
    with client.messages.stream(**asked) as stream:
        return stream.get_final_message()


# -----------------------------------------------------------------------------
# The library
# -----------------------------------------------------------------------------
@pytest.mark.parametrize("stream", [False, True])
def test_the_library_gets_an_answer(server, stream):
    client, answer, seen, dsn = server
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"role": "assistant", "content": ""}),
            piece({"content": "Revenue "}),
            piece({"content": "rose – 4 %."}),
            piece({}, "stop"),
        )
    else:
        answer["to"] = lambda _: whole({"content": "Revenue rose – 4 %."})
    got = (read if stream else ask)(client, system="Be brief.", stop_sequences=["END"])
    assert [(b.type, b.text) for b in got.content] == [("text", "Revenue rose – 4 %.")]
    assert (got.role, got.model, got.stop_reason) == ("assistant", MODEL, "end_turn")
    assert (got.usage.input_tokens, got.usage.output_tokens) == (21, 3)
    assert got.id.startswith("msg_")

    (sent,) = seen
    assert sent["messages"] == [{"role": "system", "content": "Be brief."}, *QUESTION]
    assert (sent["max_tokens"], sent["stop"]) == (100, ["END"])
    assert api.rows_when(dsn, 1, RECORD) == [("ok", 200, stream, 21, 3, MODEL)]
    assert placement.queue().in_flight == 0


@pytest.mark.parametrize("stream", [False, True])
def test_a_tool_call_and_its_result(server, stream):
    client, answer, seen, _ = server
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
    get = read if stream else ask
    got = get(client, tools=[WEATHER], tool_choice={"type": "any"})
    assert got.stop_reason == "tool_use"
    assert [b.type for b in got.content] == ["text", "tool_use", "tool_use"]
    assert [(b.id, b.name, b.input) for b in got.content[1:]] == [
        ("call_1", "weather", {"city": "A"}),
        ("call_2", "weather", {"city": "B"}),
    ]
    function = {"name": "weather", "description": "The weather", "parameters": SCHEMA}
    assert seen[0]["tools"] == [{"type": "function", "function": function}]
    assert seen[0]["tool_choice"] == "required"

    # The program runs the tools and gives the library's own blocks back.
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"content": "Rain."}), piece({}, "stop")
        )
    else:
        answer["to"] = lambda _: whole({"content": "Rain."})
    results = [
        {"type": "tool_result", "tool_use_id": "call_1", "content": "rain"},
        {
            "type": "tool_result",
            "tool_use_id": "call_2",
            "is_error": True,
            "content": [{"type": "text", "text": "no such place"}],
        },
        {"type": "text", "text": "In one word."},
    ]
    turns = [{"role": "assistant", "content": got.content}]
    turns.append({"role": "user", "content": results})
    got = get(client, tools=[WEATHER], messages=QUESTION + turns)
    assert got.content[0].text == "Rain."
    before = [{**c, "type": "function"} for c in calls]
    assert seen[1]["messages"] == [
        *QUESTION,
        {"role": "assistant", "content": "I look.", "tool_calls": before},
        {"role": "tool", "tool_call_id": "call_1", "content": "rain"},
        {"role": "tool", "tool_call_id": "call_2", "content": "Error: no such place"},
        {"role": "user", "content": "In one word."},
    ]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("wanted", [False, True])
def test_what_the_model_thinks_is_told_only_when_it_is_asked_for(
    server, stream, wanted
):
    client, answer, _, _ = server
    if stream:
        answer["to"] = lambda _: streamed(
            piece({"reasoning_content": "Hm"}),
            piece({"reasoning_content": "m."}),
            piece({"content": "Yes."}),
            piece({}, "stop"),
        )
    else:
        said = {"content": "Yes.", "reasoning_content": "Hmm."}
        answer["to"] = lambda _: whole(said)
    more = {"thinking": {"type": "adaptive"}} if wanted else {}
    got = (read if stream else ask)(client, **more)
    texts = [getattr(b, b.type) for b in got.content]
    assert texts == (["Hmm.", "Yes."] if wanted else ["Yes."])


def test_an_answer_that_follows_a_schema(server):
    client, answer, seen, _ = server
    answer["to"] = lambda _: whole({"content": '{"city": "Leeds"}'})
    wanted = {"type": "json_schema", "schema": SCHEMA}
    got = ask(client, output_config={"format": wanted, "effort": "low"})
    assert json.loads(got.content[0].text) == {"city": "Leeds"}
    named = {"name": "answer", "schema": SCHEMA, "strict": True}
    assert seen[0]["response_format"] == {"type": "json_schema", "json_schema": named}


@pytest.mark.parametrize(
    ("reason", "more", "expected"),
    [
        ("length", {}, ("max_tokens", None)),
        ("content_filter", {}, ("refusal", None)),
        ("stop", {"stop_reason": "END"}, ("stop_sequence", "END")),
        ("stop", {"stop_reason": 151645}, ("end_turn", None)),
    ],
)
def test_why_the_model_stopped(server, reason, more, expected):
    client, answer, _, _ = server
    answer["to"] = lambda _: whole({"content": "a"}, reason, **more)
    got = ask(client)
    assert (got.stop_reason, got.stop_sequence) == expected
    answer["to"] = lambda _: streamed(
        piece({"content": "a"}), piece({}, reason, **more)
    )
    got = read(client)
    assert (got.stop_reason, got.stop_sequence) == expected


def test_the_models_can_be_listed_and_a_question_counted(server):
    client, _, seen, dsn = server
    assert MODEL in [m.id for m in client.models.list()]
    short = client.messages.count_tokens(model=MODEL, messages=QUESTION)
    long = client.messages.count_tokens(
        model=MODEL, messages=QUESTION, system="x" * 3000, tools=[WEATHER]
    )
    assert 0 < short.input_tokens < 100 and long.input_tokens > 1000
    # Qwen3.5-4B counts 267 tokens for this one.
    asked = [{"role": "user", "content": "What is the weather in Leeds? Use the tool."}]
    tool = client.messages.count_tokens(model=MODEL, messages=asked, tools=[WEATHER])
    assert 267 <= tool.input_tokens < 600
    assert seen == []  # no engine was asked, and it isn't a request of its own
    assert api.rows(dsn, RECORD) == []


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------
def test_refusals_are_the_librarys_own_exceptions(server):
    client, answer, seen, dsn = server
    with pytest.raises(anthropic.NotFoundError) as e:
        ask(client, model="claude-opus-5-6")
    said = e.value.body
    assert said["type"] == "error" and said["error"]["type"] == "not_found_error"
    assert MODEL in said["error"]["message"]  # what to ask for instead
    assert said["error"]["details"] == {"error_code": "model_not_found"}
    assert e.value.request_id == said["request_id"]
    recorded = api.rows(dsn, "SELECT request_id FROM nettrades_inference_request")
    assert recorded == [(said["request_id"],)]

    with pytest.raises(anthropic.BadRequestError) as e:
        ask(client, tools=[{"type": "web_search_20260318", "name": "web_search"}])
    assert e.value.body["error"]["type"] == "invalid_request_error"
    assert "input_schema" in e.value.body["error"]["message"]

    wrong = client.with_options(api_key="ntk_c_" + "A" * 43)
    with pytest.raises(anthropic.AuthenticationError) as e:
        ask(wrong)
    assert e.value.body["error"]["type"] == "authentication_error"
    assert seen == []


@pytest.mark.parametrize("stream", [False, True])
def test_an_engine_that_fails(server, stream):
    client, answer, _, _ = server
    secret = {"error": {"message": "CUDA error at /opt/engine/kernels.cu:42"}}
    answer["to"] = lambda _: httpx.Response(500, json=secret)
    with pytest.raises(anthropic.InternalServerError) as e:
        ask(client, stream=stream)
    assert e.value.status_code == 502
    assert e.value.body["error"]["type"] == "api_error"
    assert "CUDA" not in str(e.value.body)

    too_long = {"error": {"message": "the request exceeds the context size"}}
    answer["to"] = lambda _: httpx.Response(400, json=too_long)
    with pytest.raises(anthropic.BadRequestError, match="context size"):
        ask(client, stream=stream)


def test_a_key_over_its_quota(coordinator):
    client, dsn, _ = coordinator
    key = api.make_key(client, dsn, quota_per_minute=1)
    body = {"model": MODEL, "max_tokens": 9, "messages": QUESTION}
    headers = {"X-Api-Key": key}
    first, second = (
        client.post("/v1/messages", headers=headers, json=body) for _ in range(2)
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 429 and int(second.headers["retry-after"]) > 0
    assert second.json()["error"]["type"] == "rate_limit_error"


def test_a_streamed_answer_that_breaks_is_not_a_complete_message(server):
    client, answer, _, dsn = server
    answer["to"] = lambda _: breaks_after(piece({"content": "Reve"}))
    said = []
    with pytest.raises(anthropic.APIStatusError) as e:
        with client.messages.stream(
            model=MODEL, max_tokens=100, messages=QUESTION
        ) as stream:
            said += stream.text_stream
    assert said == ["Reve"]
    assert e.value.body["error"]["type"] == "api_error"
    assert api.rows_when(dsn, 1, RECORD)[0][0] == "engine_error"


@pytest.mark.parametrize("stream", [False, True])
def test_a_tool_call_that_cant_be_read_is_never_run(server, stream):
    client, answer, _, _ = server

    def engine(reason):
        if stream:
            cut = part(0, '{"city": "Le', "weather", "call_1")
            return lambda _: streamed(piece({"content": "a"}), cut, piece({}, reason))
        function = {"name": "weather", "arguments": '{"city": "Le'}
        said = {"content": "a", "tool_calls": [{"id": "x", "function": function}]}
        return lambda _: whole(said, reason)

    answer["to"] = engine("tool_calls")
    with pytest.raises(anthropic.APIStatusError) as e:
        (read if stream else ask)(client, tools=[WEATHER])
    assert "tool call" in str(e.value.body)
    # Cut off at max_tokens: the message says so, and there is nothing to run.
    answer["to"] = engine("length")
    got = (read if stream else ask)(client, tools=[WEATHER])
    assert got.stop_reason == "max_tokens" and got.content[0].text == "a"


def test_the_engine_stops_when_the_caller_hangs_up(server):
    client, answer, _, dsn = server
    stopped = threading.Event()

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield api.pieces(piece({"content": "a"}))[: -len("data: [DONE]\n\n")]
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                stopped.set()
                raise

        async def aclose(self):
            stopped.set()

    answer["to"] = lambda _: httpx.Response(200, stream=Slow())
    with client.messages.stream(
        model=MODEL, max_tokens=100, messages=QUESTION
    ) as stream:
        assert next(iter(stream.text_stream)) == "a"
    assert stopped.wait(5), "the engine still works for nobody"
    ((status, *_),) = api.rows_when(dsn, 1, RECORD)
    assert status == "interrupted"
    assert placement.queue().in_flight == 0


# -----------------------------------------------------------------------------
# The question for the engine
# -----------------------------------------------------------------------------
def chat(*messages, **more):
    body = {"model": MODEL, "max_tokens": 9, "messages": list(messages), **more}
    return anthropic_messages.to_chat(body)


def user(*blocks):
    return {"role": "user", "content": list(blocks)}


def picture(data="QUJD"):
    source = {"type": "base64", "media_type": "image/png", "data": data}
    return {"type": "image", "source": source}


SHOWN = {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}


def test_pictures_also_from_a_tool():
    said = {"type": "text", "text": "What is it?"}
    assert chat(user(picture(), said))["messages"] == [
        {"role": "user", "content": [SHOWN, said]}
    ]
    result = {"type": "tool_result", "tool_use_id": "c"}
    result["content"] = [{"type": "text", "text": "the screen"}, picture()]
    assert chat(user(result))["messages"] == [
        {"role": "tool", "tool_call_id": "c", "content": "the screen"},
        {"role": "user", "content": [SHOWN]},
    ]


def test_what_the_operator_says_comes_first_and_stays_theirs():
    later = {"role": "system", "content": [{"type": "text", "text": "Now in French."}]}
    blocks = [{"type": "text", "text": "A", "cache_control": {"type": "ephemeral"}}]
    got = chat(*QUESTION, later, system=blocks)["messages"]
    assert got == [{"role": "system", "content": "A\n\nNow in French."}, *QUESTION]


def test_texts_documents_and_thoughts():
    source = {"type": "text", "media_type": "text/plain", "data": "Body"}
    document = {"type": "document", "title": "Report", "source": source}
    thought = {"type": "thinking", "thinking": "Hm", "signature": ""}
    before = {"role": "assistant", "content": [thought]}
    got = chat(before, user(document, {"type": "text", "text": "Sum up."}))
    assert got["messages"] == [{"role": "user", "content": "Report\n\nBody\n\nSum up."}]


def test_settings_of_anthropics_own_service_are_not_sent_on():
    got = chat(
        *QUESTION,
        temperature=0.5,
        top_k=3,
        metadata={"user_id": "u"},
        service_tier="auto",
        tools=[WEATHER],
        tool_choice={
            "type": "tool",
            "name": "weather",
            "disable_parallel_tool_use": True,
        },
    )
    assert set(got) == {
        *("model", "max_tokens", "messages", "temperature", "top_k"),
        *("tools", "tool_choice", "parallel_tool_calls"),
    }
    assert got["tool_choice"] == {"type": "function", "function": {"name": "weather"}}
    assert got["parallel_tool_calls"] is False


BY_ADDRESS = {"type": "url", "url": "http://10.0.0.1/a.png"}
PDF = {"type": "base64", "media_type": "application/pdf", "data": "QUJD"}


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"max_tokens": None}, "max_tokens"),
        ({"max_tokens": 0}, "max_tokens"),
        ({"model": "a b"}, "model"),
        ({"stream": "yes"}, "stream"),
        ({"messages": []}, "messages"),
        ({"messages": "x"}, "messages"),
        ({"messages": [{"role": "tool", "content": "x"}]}, "role"),
        ({"messages": [user({"type": "image", "source": BY_ADDRESS})]}, "fetched"),
        ({"messages": [user({"type": "document", "source": PDF})]}, "PDF"),
        ({"messages": [user({"type": "server_tool_use"})]}, "server_tool_use"),
        ({"messages": [user({"type": "text"})]}, "text"),
        ({"messages": [user({"type": ["text"]})]}, "type"),
        ({"messages": [{"role": "assistant", "content": [None]}]}, "objects"),
        ({"system": 3}, "system"),
        ({"tools": [{"name": "a"}]}, "input_schema"),
        ({"tools": [WEATHER], "tool_choice": {"type": ["auto"]}}, "tool_choice"),
        ({"stop_sequences": "END"}, "stop_sequences"),
        ({"output_config": {"format": {"type": "text"}}}, "json_schema"),
        ({"mcp_servers": [{"url": "https://x.example"}]}, "mcp_servers"),
        ({"nettrades": {"conversation": "new"}}, "nettrades"),
    ],
)
def test_what_cant_be_used_is_refused_with_a_reason(change, says):
    body = {"model": MODEL, "max_tokens": 9, "messages": QUESTION, **change}
    with pytest.raises(BadRequest) as e:
        anthropic_messages.to_chat(body)
    assert says in e.value.message


def test_a_long_thought_that_nobody_asked_for_keeps_the_connection(monkeypatch):
    monkeypatch.setattr(inference_api, "KEEP_ALIVE_SECONDS", 0.0)
    record = inference_api.Record(
        "req_1", None, None, None, MODEL, "network", True, time.monotonic()
    )

    async def pieces():
        yield inference_api.WAITING
        yield api.pieces(piece({"reasoning_content": "a"}))[: -len("data: [DONE]\n\n")]
        yield api.pieces(piece({"reasoning_content": "b"}))[: -len("data: [DONE]\n\n")]
        yield api.pieces(piece({"content": "c"}, "stop"))

    async def main():
        return [e async for e in anthropic_messages.events(pieces(), record, False, 5)]

    out = asyncio.run(main())
    assert out[0] == out[2] == inference_api.WAITING
    assert out[1].startswith(b"event: message_start\n")
    assert out[-1].endswith(b'data: {"type": "message_stop"}\n\n')
