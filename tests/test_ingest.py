import random

import pytest

from airport import generate_wave
from config.loader import load_assumptions
from ingest import Knowledge, ingest, parse_line
from observation import make_messages

GOOD = {
    "BSM": "BSM|M000001|-30.00|-28.00|0071000001|I1|O2",
    "ONB": "ONB|M000002|20.00|23.00|I1",
    "SCN": "SCN|M000003|35.00|38.00|0071000001",
    "PAX": "PAX|M000004|100.00|103.00|0071000001|no_show",
}


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions("config/assumptions.yaml")


def test_each_message_type_parses():
    for kind, line in GOOD.items():
        assert parse_line(line)["kind"] == kind


@pytest.mark.parametrize("bad, reason", [
    ("XXX|M000001|1|2|a", "unknown message type"),
    ("ONB|M000001|1.0|2.0", "wrong number of fields"),
    ("SCN|M000001|1.0|2.0|123456789", "bad bag tag"),
    ("ONB|M000001|abc|2.0|I1", "time is not a number"),
    ("ONB|M000001|5.0|2.0|I1", "received before it happened"),
    ("PAX|M000001|1.0|2.0|0071000001|late", "bad passenger status"),
    ("ONB|X1|1.0|2.0|I1", "bad message id"),
])
def test_bad_lines_are_rejected_with_a_reason(bad, reason):
    with pytest.raises(ValueError, match=reason):
        parse_line(bad)


def test_bad_lines_go_to_dead_letters_not_events():
    events, dead, stats = ingest([GOOD["ONB"], "garbage"])
    assert len(events) == 1 and len(dead) == 1
    assert dead[0][0] == "garbage"


def test_a_repeated_message_counts_once_and_keeps_the_earliest():
    later = "ONB|M000002|20.00|30.00|I1"
    events, dead, stats = ingest([later, GOOD["ONB"]])
    assert len(events) == 1
    assert events[0]["received"] == 23.0
    assert stats["duplicates"] == 1


def test_line_counts_always_add_up(cfg):
    lines, _ = make_messages(cfg, generate_wave(cfg, 4), 4)
    _, _, s = ingest(lines)
    assert s["valid_unique"] + s["dead_letters"] + s["duplicates"] == s["lines"] == len(lines)


def test_ingesting_twice_gives_the_same_result(cfg):
    lines, _ = make_messages(cfg, generate_wave(cfg, 4), 4)
    assert ingest(lines)[0] == ingest(lines + lines)[0]


def test_line_order_does_not_change_the_result(cfg):
    lines, _ = make_messages(cfg, generate_wave(cfg, 4), 4)
    shuffled = lines[:]
    random.Random(0).shuffle(shuffled)
    assert ingest(lines)[0] == ingest(shuffled)[0]


def test_generated_garbage_is_quarantined(cfg):
    for seed in range(1, 16):
        lines, stats = make_messages(cfg, generate_wave(cfg, seed), seed)
        _, dead, _ = ingest(lines)
        assert len(dead) == stats["garbled"]


def test_knowledge_only_includes_messages_already_received():
    events, _, _ = ingest([GOOD["BSM"], GOOD["ONB"]])
    know = Knowledge(events)
    know.update(-29)
    assert know.routing == {} and know.onblocks == {}
    know.update(-28)
    assert "0071000001" in know.routing and know.onblocks == {}
    know.update(23)
    assert know.onblocks == {"I1": 20.0}


def test_scan_event_time_is_used_not_arrival_time():
    events, _, _ = ingest([GOOD["SCN"]])
    know = Knowledge(events)
    know.update(100)
    assert know.scans["0071000001"] == 35.0
