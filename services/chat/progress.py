"""The stages of the agents as they run, for the answer stream: every LangGraph node that starts is reported, those
of graphs nested in another one included, without the agents knowing."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_handler: ContextVar[Any] = ContextVar("vtagent_stage_handler", default=None)
_hooked = False


@contextmanager
def stages(report: Callable[[str], None]) -> Iterator[None]:
    """Within this block, ``report(node)`` is called as each graph node starts, in the thread that runs the graph."""
    global _hooked
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.tracers.context import register_configure_hook

    if not _hooked:  # once per process: LangChain then adds the handler of this context to every run
        register_configure_hook(_handler, inheritable=True)
        _hooked = True

    class Stages(BaseCallbackHandler):
        def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):
            node = (metadata or {}).get("langgraph_node")
            if node is not None and kwargs.get("name") == node:  # the node itself, not a runnable inside it
                report(node)

    token = _handler.set(Stages())
    try:
        yield
    finally:
        _handler.reset(token)
