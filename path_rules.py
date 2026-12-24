import re
from windows_rules import plan_windows_fix
from process_rules import pick_process


def parse_du_output(du_text):
    entries = []
    for line in du_text.splitlines():
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        entries.append((parts[0], parts[1]))
    return entries


def pick_file(du_text, folder="/data"):
    paths = [path for size, path in parse_du_output(du_text)]
    for path in paths:
        if path == folder:
            continue
        is_folder = any(other.startswith(path + "/") for other in paths)
        if is_folder:
            continue
        return path
    return None


def check_path(path, du_text, folder="/data"):
    if not path.startswith(folder + "/"):
        return False, "must start with /data/"
    if "*" in path or "?" in path:
        return False, "no wildcards (* or ?)"
    if ".." in path:
        return False, 'no ".." in the path'
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", path):
        return False, "unusual characters in the file name"
    listed = [p for size, p in parse_du_output(du_text)]
    if path not in listed:
        return False, "not listed in the du output"
    return True, "all rules passed"


def plan_fix(runbook, safe_output):
    if runbook is not None and runbook.get("os") == "windows":
        return plan_windows_fix(runbook, safe_output)
    if runbook is None:
        return None, "no runbook"
    steps = runbook.get("risky_steps")
    if not steps:
        return None, "runbook has no risky step"
    step = steps[0]
    command = step["command"]

    if "{pid}" in command:
        ps_text = ""
        for item in safe_output:
            if item["command"].startswith("ps "):
                ps_text = item["output"]
        pid, reason = pick_process(ps_text, step.get("pid_rules", []))
        if pid is None:
            return None, "process rule failed: " + reason
        return command.replace("{pid}", pid), reason

    if "{file}" not in command:
        if "{" in command:
            return None, "command has a placeholder this agent cannot fill yet"
        return command, "no file needed"

    du_text = ""
    for item in safe_output:
        if item["command"].startswith("du "):
            du_text = item["output"]
    path = pick_file(du_text)
    if path is None:
        return None, "no file found in the du output"
    ok, reason = check_path(path, du_text)
    if not ok:
        return None, "path rule failed: " + reason
    return command.replace("{file}", path), "path rules passed"


if __name__ == "__main__":
    from runbook_loader import load_runbook

    du_text = "3.6G\t/data\n1.1G\t/data/bigfile-3.bin\n1.1G\t/data/bigfile-2.bin\n1.1G\t/data/bigfile-1.bin\n600M\t/data/smallfile.bin\n"
    print("picked:", pick_file(du_text))
    tests = ["/data/bigfile-3.bin", "/etc/passwd", "/data/../etc/passwd", "/data/*.bin", "/data/not-listed.bin", "/data/a b.bin"]
    for path in tests:
        print(path, check_path(path, du_text))
    runbook = load_runbook("linux", "disk_full")
    safe_output = [{"command": "du -ah /data | sort -rh | head -10", "status": "Success", "output": du_text}]
    print(plan_fix(runbook, safe_output))
