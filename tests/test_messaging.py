import pytest

from civilization_os.core.messaging import BROADCAST, Message, MessageBus, MessageType


def test_register_creates_empty_inbox():
    bus = MessageBus()
    bus.register("a")
    assert bus.fetch_inbox("a") == []


def test_direct_message_delivered_only_to_recipient():
    bus = MessageBus()
    bus.register("a")
    bus.register("b")
    bus.send(Message(MessageType.OFFER, "a", "b", {"x": 1}))
    assert len(bus.fetch_inbox("b")) == 1
    assert bus.fetch_inbox("a") == []


def test_broadcast_delivered_to_everyone_except_sender():
    bus = MessageBus()
    for agent_id in ("a", "b", "c"):
        bus.register(agent_id)
    bus.send(Message(MessageType.NEED_ANNOUNCEMENT, "a", BROADCAST, {"resource": "water"}))
    assert len(bus.fetch_inbox("b")) == 1
    assert len(bus.fetch_inbox("c")) == 1
    assert bus.fetch_inbox("a") == []  # sender doesn't receive its own broadcast


def test_fetch_inbox_drains_messages():
    bus = MessageBus()
    bus.register("a")
    bus.register("b")
    bus.send(Message(MessageType.REQUEST, "a", "b", {}))
    first = bus.fetch_inbox("b")
    second = bus.fetch_inbox("b")
    assert len(first) == 1
    assert second == []


def test_messages_get_incrementing_ids():
    bus = MessageBus()
    bus.register("a")
    bus.register("b")
    m1 = bus.send(Message(MessageType.REQUEST, "a", "b", {}))
    m2 = bus.send(Message(MessageType.REQUEST, "a", "b", {}))
    assert m2.id > m1.id


def test_recent_log_tracks_all_sent_messages():
    bus = MessageBus()
    bus.register("a")
    bus.register("b")
    for _ in range(5):
        bus.send(Message(MessageType.STATUS_UPDATE, "a", "b", {}))
    assert len(bus.recent_log(3)) == 3
    assert len(bus.recent_log(100)) == 5


def test_log_capacity_is_bounded():
    bus = MessageBus(log_capacity=10)
    bus.register("a")
    bus.register("b")
    for _ in range(25):
        bus.send(Message(MessageType.STATUS_UPDATE, "a", "b", {}))
    assert len(bus.recent_log(100)) == 10
