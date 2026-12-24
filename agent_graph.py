import sys
import time
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.memory import InMemorySaver

from parse_alarm import parse_alarm
from severity import get_severity
from runbook_loader import load_runbook
from ssm_runner import run_command
from path_rules import plan_fix
from verify_rules import is_fixed
from summarizer import summarize
from audit import write_audit

NO_ANSWER = ("no_answer", "TimedOut", "Cancelled")


# Stage 1: the state, the agent's notebook that every node reads and writes
class AgentState(TypedDict):
    alarm_name: str
    instance_id: str
    os: str
    env: str
    problem: str
    severity: str
    status: str
    safe_output: list
    approved: bool
    fix_command: str
    block_reason: str
    fixed: bool
    fix_output: str
    verify_output: str
    attempt: int
    retry: bool
    summary_text: str


# Stage 2: the nodes; each takes the state and returns ONLY the keys it changes
def receive_alarm(state):
    print("node: receive_alarm")
    parsed = parse_alarm(state["alarm_name"])
    if parsed is None:
        # unknown alarm: do not guess, mark it for a human
        return {"status": "escalated", "block_reason": "unrecognized alarm name"}
    return {"os": parsed["os"], "env": parsed["env"], "problem": parsed["problem"]}


def classify(state):
    print("node: classify")
    severity = get_severity(state["env"], state["problem"])
    return {"severity": severity}


def safe_steps(state):
    print("node: safe_steps")
    runbook = load_runbook(state["os"], state["problem"])
    if runbook is None:
        return {"status": "escalated"}
    outputs = []
    for command in runbook["safe_steps"]:
        result = run_command(state["instance_id"], state["os"], command)
        if result["status"] in NO_ANSWER:
            return {"status": "escalated", "safe_output": outputs}
        outputs.append({"command": command, "status": result["status"], "output": result["output"]})
    return {"safe_output": outputs}


def approval(state):
    print("node: approval")
    runbook = load_runbook(state["os"], state["problem"])
    command, reason = plan_fix(runbook, state.get("safe_output", []))
    if command is None:
        print("approval blocked:", reason)
        return {"approved": False, "status": "escalated", "block_reason": reason}
    answer = interrupt({
        "alarm": state["alarm_name"],
        "severity": state["severity"],
        "proposed_fix": command,
        "why": reason,
        "attempt": state.get("attempt", 0) + 1,
        "question": "Run this fix? yes or no",
    })
    if answer == "yes":
        return {"approved": True, "fix_command": command}
    return {"approved": False, "status": "escalated", "block_reason": "human said no"}


def fix_and_verify(state):
    print("node: fix_and_verify")
    runbook = load_runbook(state["os"], state["problem"])
    command = state.get("fix_command")
    if runbook is None or command is None:
        return {"fixed": False, "retry": False, "status": "escalated", "block_reason": "no approved fix command"}
    step = runbook["risky_steps"][0]
    verify = runbook["verify"]

    fix = run_command(state["instance_id"], state["os"], command)
    print("fix command:", command, "->", fix["status"])
    fix_text = fix["output"] + fix["error"]
    if fix["status"] in NO_ANSWER:
        return {"fixed": False, "retry": False, "status": "escalated", "block_reason": "fix command got no answer", "fix_output": fix_text}

    time.sleep(verify["wait_seconds"])

    check = run_command(state["instance_id"], state["os"], verify["command"])
    print("verify output:", repr(check["output"]))
    if check["status"] in NO_ANSWER:
        return {"fixed": False, "retry": False, "status": "escalated", "block_reason": "verify got no answer", "fix_output": fix_text}

    fixed = is_fixed(state["os"], state["problem"], check["output"], verify["fixed_when"])
    print("fixed:", fixed)
    if fixed:
        return {"fixed": True, "retry": False, "fix_output": fix_text, "verify_output": check["output"]}

    attempt = state.get("attempt", 0) + 1
    max_attempts = step.get("max_attempts", 1)
    if attempt < max_attempts:
        print("not fixed yet: attempt", attempt, "of", max_attempts, "-> trying again")
        return {"fixed": False, "retry": True, "attempt": attempt, "fix_output": fix_text, "verify_output": check["output"]}
    return {"fixed": False, "retry": False, "attempt": attempt, "status": "escalated", "block_reason": "verify says not fixed", "fix_output": fix_text, "verify_output": check["output"]}


def close_out(state, status):
    final = dict(state)
    final["status"] = status
    report = summarize(final)
    write_audit(final, report.model_dump())
    print("SUMMARY:", report.headline)
    print("  what happened:", report.what_happened)
    print("  what the agent did:", report.what_the_agent_did)
    print("  outcome:", report.outcome)
    print("  next step:", report.next_step)
    return {"status": status, "summary_text": report.headline}


def summary(state):
    print("node: summary")
    if state.get("fixed"):
        return close_out(state, "fixed")
    return close_out(state, "closed")


def escalate(state):
    print("node: escalate (a human takes over)")
    return close_out(state, "escalated")


# Stage 3: routers, they choose the next node from the state
def route_after_receive(state):
    if state.get("status") == "escalated":
        return "escalate"
    return "classify"


def route_after_classify(state):
    if state["severity"] == "SEV4":
        return "summary"
    return "safe_steps"


def route_after_safe_steps(state):
    if state.get("status") == "escalated":
        return "escalate"
    return "approval"


def route_after_approval(state):
    if state.get("approved"):
        return "fix_and_verify"
    return "escalate"


def route_after_fix(state):
    if state.get("fixed"):
        return "summary"
    if state.get("retry"):
        return "safe_steps"
    return "escalate"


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
graph.add_conditional_edges(
    "safe_steps",
    route_after_safe_steps,
    {"escalate": "escalate", "approval": "approval"},
)
graph.add_conditional_edges(
    "approval",
    route_after_approval,
    {"fix_and_verify": "fix_and_verify", "escalate": "escalate"},
)
graph.add_conditional_edges(
    "fix_and_verify",
    route_after_fix,
    {"summary": "summary", "safe_steps": "safe_steps", "escalate": "escalate"},
)
graph.add_edge("summary", END)
graph.add_edge("escalate", END)

app = graph.compile(checkpointer=InMemorySaver())


# Stage 5: run the alarms named on the command line (or two safe defaults); pause for approval
INSTANCES = {
    "linux-prod": "i-0815e1a50c16f0a7a",
    "windows-prod": "i-09a0e15c379867f16",
    "windows-dev": "i-039b3b09b93f83562",
}

if __name__ == "__main__":
    names = sys.argv[1:] or ["windows-dev-cpu-high", "mac-prod-cpu-high"]
    for name in names:
        print("---", name)
        config = {"configurable": {"thread_id": name}}
        instance = INSTANCES.get("-".join(name.split("-")[:2]), "")
        result = app.invoke({"alarm_name": name, "instance_id": instance}, config)
        while "__interrupt__" in result:
            print("PAUSED. The agent asks:", result["__interrupt__"][0].value)
            answer = input("yes or no: ")
            result = app.invoke(Command(resume=answer), config)
        print("final state:", result)