import os
import re

ALWAYS_PROTECTED = ["ssm-document-worker"]
MIN_CPU = 20.0


def parse_ps(ps_text):
    rows = []
    for line in ps_text.splitlines():
        parts = line.split(None, 10)
        if len(parts) < 11 or parts[0] == "USER":
            continue
        if not parts[1].isdigit():
            continue
        try:
            cpu = float(parts[2])
        except ValueError:
            continue
        rows.append({"pid": parts[1], "cpu": cpu, "command": parts[10]})
    return rows


def process_name(command):
    first = command.split()[0].rstrip(":")
    if first.startswith("[") and first.endswith("]"):
        return None
    return os.path.basename(first).lower()


def protected_names(pid_rules):
    names = list(ALWAYS_PROTECTED)
    for rule in pid_rules:
        match = re.search(r"protected list \(([^)]*)\)", rule)
        if match:
            for name in match.group(1).split(","):
                names.append(name.strip().lower())
    return names


def pick_process(ps_text, pid_rules):
    rows = parse_ps(ps_text)
    if not rows:
        return None, "no processes found in the ps output"
    top = rows[0]
    name = process_name(top["command"])
    if name is None:
        return None, "top process is a kernel thread"
    if top["pid"] == "1":
        return None, "top process is PID 1"
    if top["cpu"] < MIN_CPU:
        return None, "no single process is busy enough to stop"
    if name in protected_names(pid_rules):
        return None, "top process is protected: " + name
    return top["pid"], "process rules passed: " + name


if __name__ == "__main__":
    from runbook_loader import load_runbook

    rules = load_runbook("linux", "cpu_high")["risky_steps"][0]["pid_rules"]
    head = "USER         PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND\n"
    real_ps = head + (
        "root       87435  124  0.3 223064  3556 ?        Rs   22:27   0:02 sh -c while :; do :; done\n"
        "root       87429  2.0  2.4 1279448 22812 ?       Sl   22:27   0:00 /usr/bin/ssm-document-worker ad3a1eee\n"
        "root        1787  0.3 14.7 1551748 137448 ?      Ssl  Dec21   8:56 /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent -config x.toml\n"
        "root           1  0.0  1.9 174064 17944 ?        Ss   Dec21   0:10 /usr/lib/systemd/systemd --switched-root\n"
        "root           2  0.0  0.0      0     0 ?        S    Dec21   0:00 [kthreadd]\n"
    )
    nginx_top = head + "root 900 85.0 1.0 1000 100 ? Ss 10:00 1:00 nginx: master process /usr/sbin/nginx\n"
    ssm_top = head + "root 901 90.0 1.0 1000 100 ? Sl 10:00 1:00 /usr/bin/ssm-document-worker abc\n"
    quiet = head + "root 902 2.0 1.0 1000 100 ? S 10:00 0:01 /usr/bin/foo\n"
    kernel = head + "root 2 95.0 0.0 0 0 ? S Dec21 0:00 [kthreadd]\n"
    print("real ps:", pick_process(real_ps, rules))
    print("nginx on top:", pick_process(nginx_top, rules))
    print("ssm worker on top:", pick_process(ssm_top, rules))
    print("quiet server:", pick_process(quiet, rules))
    print("kernel thread:", pick_process(kernel, rules))