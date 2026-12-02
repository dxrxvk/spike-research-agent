import subprocess

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from langgraph.types import Command
from typing_extensions import TypedDict

from evals.tokens import TokenTally
from spike_agent import graph as G
from spike_agent.nodes.verdict import make_call
from spike_agent.state import Claim, Evidence


def fake(total: int):
    usage = {"input_tokens": total - 1, "output_tokens": 1, "total_tokens": total}
    return FakeMessagesListChatModel(responses=[AIMessage("ok", usage_metadata=usage)])


class S(TypedDict):
    x: str


def inner_agent(total: int):
    """Stands in for create_agent: a graph of its own whose model step is named "model"."""
    b = StateGraph(S)
    b.add_node("model", lambda s: (fake(total).invoke("hi"), {"x": "done"})[1])
    b.set_entry_point("model")
    b.set_finish_point("model")
    return b.compile()


def test_tokens_are_credited_to_the_outer_node(monkeypatch, tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=a@b", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)

    def map_repo(s):
        inner_agent(10).invoke({"x": ""})
        return {"repo_map": {"stack": "test"}}

    def read_check(p):  # runs once per claim, in parallel
        inner_agent(100).invoke({"x": ""})
        return {"evidence": [Evidence(claim_id=p["claim"].id, result="holds", proof="p")]}

    claims = [Claim(id=f"c{i}", text="t", source="s", critical=i == 1, approved=False) for i in (1, 2, 3)]
    monkeypatch.setattr(G, "map_repo", map_repo)
    monkeypatch.setattr(G, "extract_claims", lambda s: (fake(5).invoke("hi"), {"claims": claims})[1])
    monkeypatch.setattr(G, "plan_checks", lambda s: {})
    monkeypatch.setattr(G, "read_check", read_check)
    monkeypatch.setattr(G, "verdict", lambda s: {"verdict": None,
                                                 "repo_map": {"call": make_call(s["claims"], s["evidence"])}})

    tally = TokenTally()
    g = G.build(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "t"}, "callbacks": [tally]}
    g.invoke({"hypothesis": "h", "repo_path": str(tmp_path)}, cfg)
    g.invoke(Command(resume={"approve": "all"}), cfg)

    got = tally.summary()
    assert got["read_check"] == {"calls": 3, "input": 297, "output": 3, "total": 300}
    assert got["map_repo"]["total"] == 10 and got["extract_claims"]["total"] == 5
    assert list(got) == ["read_check", "map_repo", "extract_claims"]  # biggest first
    assert "model" not in got and "unknown" not in got
