import json

from dotenv import load_dotenv
from pydantic import BaseModel
from anthropic import Anthropic

load_dotenv()

MODEL = "claude-haiku-5-5"


class IncidentSummary(BaseModel):
    headline: str
    what_happened: str
    what_the_agent_did: str
    outcome: str
    next_step: str


def facts_from_state(state):
    checks = []
    for item in state.get("safe_output", []):
        checks.append({"command": item["command"], "status": item["status"], "output_start": item["output"][:400]})
    return {
        "alarm": state.get("alarm_name"),
        "os": state.get("os"),
        "environment": state.get("env"),
        "problem": state.get("problem"),
        "severity": state.get("severity"),
        "safe_checks": checks,
        "proposed_fix": state.get("fix_command"),
        "human_approved": state.get("approved"),
        "fixed": state.get("fixed"),
        "failed_verifies_before_end": state.get("attempt", 0),
        "final_status": state.get("status"),
        "stop_reason": state.get("block_reason"),
    }


def fallback_summary(facts):
    return IncidentSummary(
        headline="Alarm " + str(facts["alarm"]) + ": " + str(facts["final_status"]),
        what_happened="Problem: " + str(facts["problem"]) + ", severity " + str(facts["severity"]) + ".",
        what_the_agent_did="Ran " + str(len(facts["safe_checks"])) + " safe checks; proposed fix: " + str(facts["proposed_fix"]) + ".",
        outcome="Fixed: " + str(facts["fixed"]) + ". Status: " + str(facts["final_status"]) + ".",
        next_step="A human should review." if facts["final_status"] == "escalated" else "None needed.",
    )


def summarize(state):
    facts = facts_from_state(state)
    try:
        client = Anthropic()
        response = client.messages.parse(
            model=MODEL,
            max_tokens=600,
            system="You write short incident summaries for an on-call engineer. Use only the facts given. Never invent causes, numbers or actions. If a fact is missing, say it is unknown. Keep each field to one or two short sentences.",
            messages=[{"role": "user", "content": "Facts:\n" + json.dumps(facts, indent=2)}],
            output_format=IncidentSummary,
        )
        return response.parsed_output
    except Exception as error:
        print("summary: Claude call failed (" + type(error).__name__ + "): " + str(error)[:200])
        return fallback_summary(facts)


if __name__ == "__main__":
    fake = {
        "alarm_name": "linux-prod-nginx-down", "os": "linux", "env": "prod",
        "problem": "service_down", "severity": "SEV1",
        "safe_output": [{"command": "pgrep -c nginx", "status": "Failed", "output": "0\n"}],
        "fix_command": "systemctl restart nginx", "approved": True, "fixed": True, "status": "fixed",
    }
    print(summarize(fake).model_dump_json(indent=2))