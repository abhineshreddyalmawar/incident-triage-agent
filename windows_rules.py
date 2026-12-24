import re

UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}

# Never stop these on Windows. Lowercase, no .exe. The YAML list is read too;
# these extras are added by us (cost: if one of them is on top, the agent escalates)
ALWAYS_PROTECTED = [
    "system", "idle", "registry", "smss", "csrss", "wininit", "winlogon",
    "services", "lsass", "svchost", "msmpeng", "amazonssmagent",
    "amazon-ssm-agent", "amazon-cloudwatch-agent", "ssm-document-worker",
    "ssm-agent-worker", "powershell", "pwsh",
]


def table_rows(text):
    # the data rows of a PowerShell table: every line after the ---- line
    rows = []
    seen_dashes = False
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("---"):
            seen_dashes = True
            continue
        if seen_dashes:
            rows.append(stripped)
    return rows


def clean_name(name):
    name = name.strip().lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def protected_names(pid_rules):
    names = set(ALWAYS_PROTECTED)
    for rule in pid_rules:
        if "protect" in str(rule).lower():
            for group in re.findall(r"\(([^)]*)\)", str(rule)):
                for part in group.split(","):
                    if part.strip():
                        names.add(clean_name(part))
    return names


def pick_windows_process(ps_text, pid_rules):
    rows = table_rows(ps_text)
    if not rows:
        return None, "no processes found in the Get-Process output"
    parts = rows[0].rsplit(None, 2)
    if len(parts) != 3 or not parts[1].isdigit():
        return None, "could not read the top process row"
    name, pid, _cpu = parts
    if pid in ("0", "4"):
        return None, "top process is a system process"
    if clean_name(name) in protected_names(pid_rules):
        return None, "top process is protected: " + name
    return pid, "process rules passed: " + name


def parse_listing(listing_text):
    # list of (path, size_in_bytes) from the Get-ChildItem table
    files = []
    for row in table_rows(listing_text):
        parts = row.rsplit(None, 1)
        if len(parts) == 2 and parts[1].isdigit():
            files.append((parts[0], int(parts[1])))
    return files


def pick_windows_file(listing_text):
    best_path, best_size = None, -1
    for path, size in parse_listing(listing_text):
        if size > best_size:  # strictly bigger, so the first listed wins a tie
            best_path, best_size = path, size
    return best_path


def check_windows_path(path, listing_text):
    listed = [p for p, _size in parse_listing(listing_text)]
    if not path.upper().startswith("D:\\"):
        return False, "must start with D:\\"
    if "*" in path or "?" in path:
        return False, "no wildcards (* or ?)"
    if ".." in path:
        return False, 'no ".." in the path'
    if not re.fullmatch(r"D:\\[A-Za-z0-9._\\-]+", path, re.IGNORECASE):
        return False, "unusual characters in the file name"
    if path not in listed:
        return False, "not listed in the Get-ChildItem output"
    return True, "all rules passed"


def plan_windows_fix(runbook, safe_output):
    steps = runbook.get("risky_steps") or []
    if not steps:
        return None, "runbook has no risky step"
    step = steps[0]
    command = step["command"]

    if "{pid}" in command:
        ps_text = ""
        for item in safe_output:
            if item["command"].startswith("Get-Process"):
                ps_text = item["output"]
        pid, reason = pick_windows_process(ps_text, step.get("pid_rules", []))
        if pid is None:
            return None, "process rule failed: " + reason
        return command.replace("{pid}", pid), reason

    if "{file}" in command:
        listing = ""
        for item in safe_output:
            if item["command"].startswith("Get-ChildItem"):
                listing = item["output"]
        path = pick_windows_file(listing)
        if path is None:
            return None, "no file found in the listing"
        ok, reason = check_windows_path(path, listing)
        if not ok:
            return None, "path rule failed: " + reason
        return command.replace("{file}", path), "path rules passed"

    if "{" in command:
        return None, "command has a placeholder this agent cannot fill yet"
    return command, "no placeholder to fill"


def threshold(fixed_when):
    match = re.search(r"(\d+)\s*percent", fixed_when)
    if match:
        return int(match.group(1))
    match = re.search(r"\d+", fixed_when)
    return int(match.group()) if match else None


def free_percent(volume_text):
    # Get-Volume prints SizeRemaining then Size, like "1.38 GB 4.98 GB"
    found = re.findall(r"([\d.]+)\s*(B|KB|MB|GB|TB)\b", volume_text)
    if len(found) < 2:
        return None
    remaining = float(found[-2][0]) * UNITS[found[-2][1]]
    size = float(found[-1][0]) * UNITS[found[-1][1]]
    if size == 0:
        return None
    return remaining / size * 100


def is_fixed_windows(problem, output, fixed_when):
    limit = threshold(fixed_when)
    if limit is None:
        return False
    try:
        if problem == "service_down":
            return int(output.strip()) >= limit
        if problem == "cpu_high":
            return float(output.strip()) < limit
        if problem == "disk_full":
            free = free_percent(output)
            return free is not None and free > limit
    except ValueError:
        return False
    return False  # anything unknown: not proven fixed, so escalate