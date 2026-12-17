from typing import TypedDict

from langgraph.graph import StateGraph, START, END

from parse_alarm import parse_alarm

from severity import get_severity


# Stage 1: the state, the agent's notebook that every node reads and writes
class AgentState(TypedDict):
    alarm_name: str
    instance_id: str
    os: str
    env: str
    problem: str
    severity: str
    status: str


# Stage 2: the nodes; each takes the state and returns ONLY the keys it changes
def receive_alarm(state):
    print("node: receive_alarm")
    parsed = parse_alarm(state["alarm_name"])
    if parsed is None:
        # unknown alarm: do not guess, mark it for a human
        return {"status": "escalated"}
    return {"os": parsed["os"], "env": parsed["env"], "problem": parsed["problem"]}


def classify(state):
    print("node: classify")
    severity = get_severity(state["env"], state["problem"])
    return {"severity": severity}


def safe_steps(state):
    print("node: safe_steps (placeholder, session 8)")
    return {}


def approval(state):
    print("node: approval (placeholder, session 9)")
    return {}


def fix_and_verify(state):
    print("node: fix_and_verify (placeholder, session 10)")
    return {}


def summary(state):
    print("node: summary (placeholder, session 11)")
    return {"status": "done (placeholder)"}


def escalate(state):
    print("node: escalate (a human takes over)")
    return {"status": "escalated"}


# Stage 3: after receive_alarm, choose the next node from the state
# Stage 3: routers, they choose the next node from the state
def route_after_receive(state):
    if state.get("status") == "escalated":
        return "escalate"
    return "classify"


def route_after_classify(state):
    if state["severity"] == "SEV4":
        return "summary"
    return "safe_steps"


# Stage 4: build the graph, add each node, then connect the edges
graph = StateGraph(AgentState)

graph.add_node("receive_alarm", receive_alarm)
graph.add_node("classify", classify)
graph.add_node("safe_steps", safe_steps)
graph.add_node("approval", approval)
graph.add_node("fix_and_verify", fix_and_verify)
graph.add_node("summary", summary)
graph.add_node("escalate", escalate)

graph.add_edge(START, "receive_alarm")
graph.add_conditional_edges(
    "receive_alarm",
    route_after_receive,
    {"classify": "classify", "escalate": "escalate"},
)
graph.add_conditional_edges(
    "classify",
    route_after_classify,
    {"summary": "summary", "safe_steps": "safe_steps"},
)
graph.add_edge("safe_steps", "approval")
graph.add_edge("approval", "fix_and_verify")
graph.add_edge("fix_and_verify", "summary")
graph.add_edge("summary", END)
graph.add_edge("escalate", END)

app = graph.compile()


# Stage 5: run it twice, once with a real alarm name and once with an unknown one
if __name__ == "__main__":
    for name in ["linux-prod-disk-used-high", "windows-dev-cpu-high", "mac-prod-cpu-high"]:
        print("---", name)
        result = app.invoke({"alarm_name": name, "instance_id": "i-example"})
        print("final state:", result)