# Stage 1: map each alarm ending to the runbook problem it belongs to
alarms = {
    "cpu-high": "cpu_high",
    "disk-used-high": "disk_full",
    "disk-free-low": "disk_full",
    "nginx-down": "service_down",
    "spooler-down": "service_down",
}


def parse_alarm(alarm_name):
    # Flow: alarm name in -> dict of os, env, problem out (or None = escalate to a human)

    # Stage 2: split "linux-prod-disk-used-high" into 3 pieces and store them
    #   -> os_name="linux", env="prod", ending="disk-used-high"
    os_name, env, ending = alarm_name.split("-", 2)

    # Stage 2b: check the OS; only linux and windows have runbooks, so anything else stops here
    if os_name not in ("linux", "windows"):
        return None

    # Stage 2c: check the env; only prod and dev exist, so anything else stops here
    if env not in ("prod", "dev"):
        return None

    # Stage 3: look up the problem for this ending; .get() gives None instead of crashing
    problem = alarms.get(ending)

    # Stage 3b: an unknown ending means the agent must not guess, so stop and return None
    if problem is None:
        return None

    # Stage 4: all checks passed; pack the three facts into one dict, one key at a time
    result = {}
    result["os"] = os_name
    result["env"] = env
    result["problem"] = problem

    # Stage 4b: hand the dict back to whoever called the function
    return result


# Stage 5: runs only when this file is run directly, not