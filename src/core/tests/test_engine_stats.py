"""#435: what the router measures about each engine (engine_stats.py).

A clock that only moves when the test says so stands in for the real one.
"""

from __future__ import annotations

import pytest

import engine_stats as es


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def pass_ms(self, ms):
        self.now += ms / 1000


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def stats(clock):
    return es.EngineStats(clock)


def served(stats, clock, engine="dc", *, first_ms, tokens=0, per_token_ms=0, size=0):
    """One streamed answer: its first token, then its other tokens."""
    a = stats.start(engine, "m", size)
    clock.pass_ms(first_ms)
    a.piece()
    clock.pass_ms(tokens * per_token_ms)
    a.piece()
    a.answered(tokens)
    a.end()


# -----------------------------------------------------------------------------
# Times
# -----------------------------------------------------------------------------
def test_an_engine_that_was_never_measured_is_tried_early(stats):
    assert stats.expect("dc", "m") == es.Expected(None, 0.0)
    # One that is already busy with its first requests is not a free one.
    first, second = stats.start("dc", "m"), stats.start("dc", "m")
    assert stats.expect("dc", "m") == es.Expected(None, 2 * es.GUESS_MS)
    first.end()
    second.end()
    assert stats.expect("dc", "m").answer_ms == 0


def test_the_first_token_and_the_speed_make_the_expected_time(stats, clock):
    served(stats, clock, first_ms=300, tokens=100, per_token_ms=10)
    expected = stats.expect("dc", "m")
    assert expected.first_ms == pytest.approx(300, rel=0.05)
    assert expected.answer_ms == pytest.approx(300 + es.ANSWER_TOKENS * 10, rel=0.05)


def test_an_answer_that_was_not_streamed_measures_the_speed(stats, clock):
    a = stats.start("dc", "m")
    clock.pass_ms(2000)
    a.answered(100)
    a.end()
    expected = stats.expect("dc", "m")
    assert expected.first_ms is None
    assert expected.answer_ms == pytest.approx(es.ANSWER_TOKENS * 20, rel=0.01)


def test_a_slow_answer_counts_at_once_and_good_ones_bring_it_down(stats, clock):
    for _ in range(5):
        served(stats, clock, first_ms=200)
    served(stats, clock, first_ms=8000)
    assert stats.expect("dc", "m").first_ms == pytest.approx(8000, rel=0.01)
    seen = [stats.expect("dc", "m").first_ms]
    for _ in range(12):
        served(stats, clock, first_ms=200)
        seen.append(stats.expect("dc", "m").first_ms)
    assert seen == sorted(seen, reverse=True)
    assert seen[-1] < 800


def test_an_average_fades_so_a_slow_engine_is_tried_again(stats, clock):
    served(stats, clock, first_ms=10_000)
    assert stats.expect("dc", "m").first_ms > 9_000
    clock.now += es.FADE_SECONDS
    assert stats.expect("dc", "m").first_ms == pytest.approx(10_000 / 2.718, rel=0.01)
    clock.now += 4 * es.FADE_SECONDS
    assert stats.expect("dc", "m").first_ms < 100
    # What was measured is still shown as it was.
    (model,) = stats.describe("dc")["models"]
    assert model["first_token_ms"] == 10_000
    assert model["measured_seconds_ago"] == 5 * es.FADE_SECONDS


def test_more_requests_than_when_it_was_measured_mean_a_longer_wait(stats, clock):
    served(stats, clock, first_ms=500)
    waiting = [stats.start("dc", "m") for _ in range(3)]
    assert stats.expect("dc", "m").first_ms == pytest.approx(2000, rel=0.01)
    # Measured under that load, the same time means a fast engine.
    clock.pass_ms(500)
    waiting[-1].piece()
    assert stats.expect("dc", "m").first_ms == pytest.approx(500 * 4 / 3, rel=0.01)
    for a in waiting:
        a.end()


def test_long_prompts_are_measured_apart_from_short_ones(stats, clock):
    short, long = es.size_class(100), es.size_class(50_000)
    assert (short, es.size_class(1_000), es.size_class(8_000), long) == (0, 1, 2, 3)
    served(stats, clock, first_ms=200, size=short)
    # Not measured yet: the nearest size that was.
    assert stats.expect("dc", "m", long).first_ms == pytest.approx(200, rel=0.01)
    served(stats, clock, first_ms=9_000, size=long)
    assert stats.expect("dc", "m", long).first_ms == pytest.approx(9_000, rel=0.01)
    assert stats.expect("dc", "m", short).first_ms < 201


def test_a_very_short_answer_says_nothing_about_the_speed(stats, clock):
    served(stats, clock, first_ms=100, tokens=2, per_token_ms=1000)
    (model,) = stats.describe("dc")["models"]
    assert model["tokens_per_second"] is None


# -----------------------------------------------------------------------------
# Rests
# -----------------------------------------------------------------------------
def fail(stats, engine="dc", model="m", **how):
    a = stats.start(engine, model)
    a.failed(**how)
    a.end()


def test_a_failed_engine_rests_and_each_further_failure_doubles_it(stats, clock):
    rests = []
    for _ in range(6):
        fail(stats)
        rests.append(stats.resting("dc", "m"))
        clock.now += stats.resting("dc", "m")
        assert stats.resting("dc", "m") == 0
    assert rests == [5, 10, 20, 40, 60, 60]
    served(stats, clock, first_ms=100)
    fail(stats)
    assert stats.resting("dc", "m") == 5


def test_requests_that_fail_together_are_one_failure(stats):
    for _ in range(20):
        fail(stats)
    assert stats.resting("dc", "m") == 5


def test_an_answer_ends_the_rest(stats, clock):
    fail(stats)
    fail(stats, whole_engine=True)
    served(stats, clock, first_ms=100)
    assert stats.resting("dc", "m") == 0


@pytest.mark.parametrize(
    "asked, rest", [(30, 30), (1, 5), (100_000, 300), (-5, 5), (0, 5)]
)
def test_the_engines_own_retry_after_is_followed_up_to_five_minutes(stats, asked, rest):
    fail(stats, retry_after=asked)
    assert stats.resting("dc", "m") == pytest.approx(rest)


def test_a_model_rests_alone_and_an_unreachable_engine_as_a_whole(stats):
    fail(stats, model="gone")
    assert stats.resting("dc", "gone") == 5
    assert stats.resting("dc", "m") == 0
    fail(stats, model="gone", whole_engine=True)
    assert stats.resting("dc", "m") == 5
    assert stats.resting("other", "m") == 0


# -----------------------------------------------------------------------------
# Book-keeping
# -----------------------------------------------------------------------------
def test_a_request_is_counted_until_it_ends_and_only_once(stats):
    a = stats.start("dc", "m")
    b = stats.start("dc", None)
    assert stats.engines() == {"dc": {"in_flight": 2, "resting": False}}
    a.end()
    a.end()
    assert stats.in_flight("dc", "m") == 0 and stats.in_flight("dc", None) == 1
    b.end()
    fail(stats, whole_engine=True)
    assert stats.engines() == {"dc": {"in_flight": 0, "resting": True}}


def test_engines_that_are_gone_are_forgotten(stats, clock):
    served(stats, clock, "old", first_ms=100)
    served(stats, clock, "new", first_ms=100)
    fail(stats, "old", whole_engine=True)
    running = stats.start("old", "still-running")
    stats.keep(["new"])
    assert stats.expect("old", "m").first_ms is None
    assert stats.resting("old", "m") == 0
    assert stats.expect("new", "m").first_ms is not None
    running.end()
    assert stats.in_flight("old", "still-running") == 0


def test_callers_can_not_fill_the_memory_with_model_names(stats, monkeypatch):
    monkeypatch.setattr(es, "MAX_PAIRS", 50)
    running = stats.start("dc", "in-use")
    for n in range(500):
        stats.start("dc", f"made-up-{n}").end()
    assert len(stats.describe("dc")["models"]) == 50
    assert stats.in_flight("dc", "in-use") == 1
    running.end()


# -----------------------------------------------------------------------------
# The usual speed (#966)
# -----------------------------------------------------------------------------
def test_without_a_measurement_an_engine_is_as_fast_as_usual(stats):
    """After a restart, and for an engine that had no work for a while."""
    stats.remember({("quick", "m"): 10.0, ("slow", "m"): 50.0})
    assert stats.expect("quick", "m") == es.Expected(None, 200 * 10)
    assert stats.expect("slow", "m") == es.Expected(None, 200 * 50)
    assert stats.expect("quick", "another") == es.Expected(None, 0.0)
    waiting = stats.start("quick", "m")
    assert stats.expect("quick", "m").answer_ms == 2 * 200 * 10
    waiting.end()


def test_a_slow_moment_fades_to_the_usual_speed_and_not_to_nothing(stats, clock):
    stats.remember({("dc", "m"): 10.0})
    served(stats, clock, first_ms=0, tokens=100, per_token_ms=40)
    assert stats.expect("dc", "m").answer_ms == pytest.approx(200 * 40)
    clock.pass_ms(20 * es.FADE_SECONDS * 1000)
    assert stats.expect("dc", "m").answer_ms == pytest.approx(200 * 10)


def test_an_engine_that_got_faster_keeps_what_was_measured(stats, clock):
    """It has a better card since yesterday; the week's average doesn't know."""
    stats.remember({("dc", "m"): 50.0})
    served(stats, clock, first_ms=0, tokens=100, per_token_ms=10)
    clock.pass_ms(20 * es.FADE_SECONDS * 1000)
    assert stats.expect("dc", "m").answer_ms == pytest.approx(200 * 10)


def test_the_administrator_sees_the_usual_speed_beside_the_one_of_now(stats, clock):
    stats.remember({("dc", "m"): 20.0})
    served(stats, clock, first_ms=0, tokens=100, per_token_ms=40)
    (model,) = stats.describe("dc")["models"]
    assert model["tokens_per_second"] == 25.0
    assert model["usual_tokens_per_second"] == 50.0
