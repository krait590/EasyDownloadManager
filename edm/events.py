"""轻量事件总线：替代 Qt Signal，供引擎与 UI 解耦。"""
import threading
from typing import Callable, Dict, List, Any


class EventBus:
    def __init__(self):
        self._subs: Dict[str, List[Callable[..., Any]]] = {}
        self._lock = threading.RLock()

    def on(self, event: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        with self._lock:
            self._subs.setdefault(event, []).append(fn)
        return fn

    def off(self, event: str, fn: Callable[..., Any]) -> None:
        with self._lock:
            if event in self._subs and fn in self._subs[event]:
                self._subs[event].remove(fn)

    def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            handlers = list(self._subs.get(event, ()))
        for fn in handlers:
            try:
                fn(*args, **kwargs)
            except Exception:
                pass  # 单个监听器异常不得影响引擎
