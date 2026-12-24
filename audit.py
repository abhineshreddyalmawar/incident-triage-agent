import json
from datetime import datetime, timezone

AUDIT_FILE = "audit_log.jsonl"


def write_audit(state, summary):
    # one line per incident: what came in, what the agent did, how it ended
    safe_checks = []
    for item in state.get("safe_output", []):
        safe_checks.append({"command": item["command"], "status": item["status"]})

    record = {
        "time": datetime.now(timezone.utc).isoformat(),
        "alarm": state.get("alarm_name"),
        "instance_id": state.get("instance_id"),
        "problem": state.get("problem"),
        "severity": state.get("severity"),
        "safe_checks": safe_checks,
        "proposed_fix": state.get("fix_command"),
        "human_approved": state.get("approved", False),
        "fixed": state.get("fixed", False),
        "failed_verifies": state.get("attempt", 0),
        "final_status": state.get("status"),
        "stop_reason": state.get("block_reason"),
        "summary": summary,
    }

    with open(AUDIT_FILE, "a") as f:
        f.write(json.dumps(record) + "\n")