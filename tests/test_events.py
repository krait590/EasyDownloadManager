# -*- coding: utf-8 -*-
"""事件总线测试：订阅/退订、多监听器、空事件、监听器异常隔离。"""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edm.events import EventBus


def test_emit_delivers_args_in_order():
    bus = EventBus()
    got = []
    bus.on("x", lambda a, b: got.append((a, b)))
    bus.emit("x", 1, "b")
    assert got == [(1, "b")]


def test_multiple_listeners_all_called():
    bus = EventBus()
    calls = []
    bus.on("x", lambda: calls.append("first"))
    bus.on("x", lambda: calls.append("second"))
    bus.emit("x")
    assert calls == ["first", "second"]


def test_off_unsubscribes():
    bus = EventBus()
    calls = []

    def fn():
        calls.append(1)

    bus.on("x", fn)
    bus.emit("x")
    bus.off("x", fn)
    bus.emit("x")
    assert calls == [1]


def test_emit_unknown_event_is_noop():
    bus = EventBus()
    bus.emit("nobody_listens", 1, 2, k=3)


def test_listener_exception_does_not_break_others():
    bus = EventBus()
    calls = []

    def bad():
        raise RuntimeError("boom")

    bus.on("x", bad)
    bus.on("x", lambda: calls.append("after_bad"))
    bus.emit("x")  # 自身不应抛出
    assert calls == ["after_bad"]
