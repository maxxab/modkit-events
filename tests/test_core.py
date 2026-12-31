import math

import pytest

from modkit_events import Dispatcher, Event, JsonCodec, RetryPolicy


def test_event_snapshot_and_roundtrip():
    payload = {"nested": [1, {"ok": True}]}
    event = Event("1", "demo", payload, metadata={"trace": "x"})
    payload["nested"].append(2)
    assert event.payload == {"nested": (1, {"ok": True})}
    with pytest.raises(TypeError):
        event.payload["x"] = 3
    assert JsonCodec().decode(JsonCodec().encode(event)) == event


@pytest.mark.parametrize(
    "args", [("", "a", {}), ("a", "", {}), ("a", "b", {}, 0), ("a", "b", {}, True)]
)
def test_invalid_identity(args):
    with pytest.raises(ValueError):
        Event(*args)


@pytest.mark.parametrize("payload", [{"n": math.nan}, {1: "a"}, {"x": object()}])
def test_non_json_rejected(payload):
    with pytest.raises((ValueError, TypeError)):
        Event("a", "b", payload)


def test_codec_rejects_size_depth_and_bad_schema():
    with pytest.raises(ValueError):
        JsonCodec(max_bytes=8).encode(Event("a", "b", {}))
    with pytest.raises(ValueError):
        JsonCodec(max_bytes=8).decode(b"x" * 9)
    with pytest.raises(ValueError):
        JsonCodec(max_depth=2).encode(Event("a", "b", {"x": {"y": {"z": 1}}}))
    for raw in [b"{}", b"[]", b"{", b'{"event_id":"a","name":"b","payload":{"x":NaN}}']:
        with pytest.raises(ValueError):
            JsonCodec().decode(raw)


async def test_ordered_dispatch_partial_retry():
    calls = []
    dispatcher = Dispatcher()

    async def first(event):
        calls.append(event.event_id)

    async def bad(event):
        raise RuntimeError("handler")

    dispatcher.subscribe("demo", first)
    dispatcher.subscribe("demo", bad)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="handler"):
            await dispatcher.dispatch(Event("1", "demo", {}))
    assert calls == ["1", "1"]
    with pytest.raises(LookupError):
        await dispatcher.dispatch(Event("2", "unhandled", {}))


def test_retry_bounds():
    policy = RetryPolicy(max_attempts=3, base_delay=2, max_delay=5)
    assert [policy.delay(n) for n in (1, 2, 3, 100000)] == [2, 4, 5, 5]
    for kwargs in [{"max_attempts": 0}, {"base_delay": -1}, {"max_delay": math.inf}]:
        with pytest.raises(ValueError):
            RetryPolicy(**kwargs)


@pytest.mark.parametrize(
    "base_delay, attempt, expected",
    [
        (2.0**-1022, 1025, 4.0),
        (2.0**-1022, 2000, 60.0),
        (math.ulp(0.0), 1075, 1.0),
        (math.ulp(0.0), 1081, 60.0),
        (math.ulp(0.0), 10**100, 60.0),
    ],
)
def test_retry_tiny_base_keeps_growing_until_the_cap(base_delay, attempt, expected):
    policy = RetryPolicy(base_delay=base_delay, max_delay=60.0)
    assert policy.delay(attempt) == expected


def test_retry_zero_base_stays_zero_for_an_arbitrarily_large_attempt():
    assert RetryPolicy(base_delay=0).delay(10**100) == 0


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-32", "utf-32-be"])
def test_codec_requires_utf8_on_input(encoding):
    event = '{"event_id":"a","name":"demo","payload":{}}'
    with pytest.raises(ValueError):
        JsonCodec().decode(event.encode(encoding))


@pytest.mark.parametrize(
    "raw",
    [
        rb'{"event_id":"\ud800","name":"demo","payload":{}}',
        rb'{"event_id":"e","name":"\udfff","payload":{}}',
        rb'{"event_id":"e","name":"demo","payload":{"n":["\udfff"]}}',
        rb'{"event_id":"e","name":"demo","payload":{},"metadata":{"\ud800":1}}',
    ],
)
def test_codec_rejects_unpaired_surrogates_before_dispatch(raw):
    with pytest.raises(ValueError):
        JsonCodec().decode(raw)


def test_codec_replays_valid_surrogate_pairs_and_escaped_backslashes():
    codec = JsonCodec()
    event = codec.decode(
        rb'{"event_id":"e","name":"demo","payload":{"n":"\ud83d\ude00","s":"\\ud800"}}'
    )
    assert event.payload == {"n": "\U0001f600", "s": r"\ud800"}
    assert codec.decode(codec.encode(event)) == event
