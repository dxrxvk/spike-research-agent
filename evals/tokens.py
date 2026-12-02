"""Count model tokens per graph node during one eval run.

A callback handler sees every model call, including retries and the structured-output
fallback in agents.py, which the nodes' own counts miss. Agents run inside a node as their
own small graph, whose model step is also tagged `langgraph_node` ("model"), so a call is
credited to the outermost node above it: map_repo, read_check and so on."""

import threading
from collections import defaultdict
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult


class TokenTally(BaseCallbackHandler):
    def __init__(self):
        self._lock = threading.Lock()  # read_check workers run in parallel threads
        self._parent: dict[UUID, UUID | None] = {}
        self._node: dict[UUID, str] = {}
        self.by_node: dict[str, dict[str, int]] = defaultdict(
            lambda: {"calls": 0, "input": 0, "output": 0, "total": 0})

    def _start(self, run_id, parent_run_id, metadata):
        with self._lock:
            self._parent[run_id] = parent_run_id
            if node := (metadata or {}).get("langgraph_node"):
                self._node[run_id] = node

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, metadata=None, **kw):
        self._start(run_id, parent_run_id, metadata)

    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, metadata=None, **kw):
        self._start(run_id, parent_run_id, metadata)

    def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, metadata=None, **kw):
        self._start(run_id, parent_run_id, metadata)

    def _outermost_node(self, run_id) -> str:
        node, rid = "unknown", run_id
        while rid is not None:
            node = self._node.get(rid, node)
            rid = self._parent.get(rid)
        return node

    def on_llm_end(self, response: LLMResult, *, run_id, **kw):
        usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for gens in response.generations:
            for g in gens:
                for k, v in (getattr(getattr(g, "message", None), "usage_metadata", None) or {}).items():
                    if k in usage:
                        usage[k] += v
        with self._lock:
            row = self.by_node[self._outermost_node(run_id)]
            row["calls"] += 1
            row["input"] += usage["input_tokens"]
            row["output"] += usage["output_tokens"]
            row["total"] += usage["total_tokens"]

    def summary(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {k: dict(v) for k, v in sorted(self.by_node.items(), key=lambda kv: -kv[1]["total"])}
