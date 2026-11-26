"""Day 1 check 3: does `langgraph dev` accept a graph compiled with its own checkpointer?"""

from typing import TypedDict

from langgraph.graph import StateGraph, START, END

class S(TypedDict):
    n: int

b = StateGraph(S)
b.add_node("a", lambda s: {"n": s["n"] + 1})
b.add_node("b", lambda s: {"n": s["n"] * 2})
b.add_edge(START, "a"); b.add_edge("a", "b"); b.add_edge("b", END)
graph = b.compile()
