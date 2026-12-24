import re
from windows_rules import is_fixed_windows


def threshold_from(fixed_when):
    match = re.search(r"(\d+)\s*percent", fixed_when)
    if match is not None:
        return int(match.group(1))
    match = re.search(r"\d+", fixed_when)
    if match is None:
        return None
    return int(match.group())


def used_percent_from_df(df_output):
    for line in df_output.splitlines():
        for token in line.split():
            if token.endswith("%") and token[:-1].isdigit():
                return int(token[:-1])
    return None


def idle_from_top(top_output):
    for line in top_output.splitlines():
        if "Cpu(s)" in line:
            match = re.search(r"([\d.]+)\s*id", line)
            if match:
                return float(match.group(1))
    return None


def is_fixed(os_name, problem, output, fixed_when):
    if os_name == "windows":
        return is_fixed_windows(problem, output, fixed_when)
    limit = threshold_from(fixed_when)
    if limit is None:
        return False
    if problem == "service_down":
        try:
            return int(output.strip()) >= limit
        except ValueError:
            return False
    if problem == "disk_full" and os_name == "linux":
        used = used_percent_from_df(output)
        if used is None:
            return False
        return used < limit
    if problem == "cpu_high" and os_name == "linux":
        idle = idle_from_top(output)
        if idle is None:
            return False
        return (100 - idle) < limit
    return False


if __name__ == "__main__":
    df_before = "Filesystem      Size  Used Avail Use% Mounted on\n/dev/nvme1n1    5.0G  3.7G  1.3G  74% /data\n"
    df_full = "Filesystem      Size  Used Avail Use% Mounted on\n/dev/nvme1n1    5.0G  4.7G  300M  94% /data\n"
    print("disk 74%:", is_fixed("linux", "disk_full", df_before, "used is below 80 percent"))
    print("disk 94%:", is_fixed("linux", "disk_full", df_full, "used is below 80 percent"))
    print("nginx 1:", is_fixed("linux", "service_down", "1\n", "count is 1 or more"))
    print("nginx 0:", is_fixed("linux", "service_down", "0\n", "count is 1 or more"))
    print("nginx oops:", is_fixed("linux", "service_down", "oops", "count is 1 or more"))
    cpu_text = "CPU use (100 minus the idle value) is below 50 percent"
    top_busy = "top - 22:27:34 up 1 day\n%Cpu(s): 50.0 us,  3.1 sy,  0.0 ni, 46.9 id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st\n"
    top_quiet = "top - 22:30:00 up 1 day\n%Cpu(s):  1.0 us,  0.5 sy,  0.0 ni, 98.5 id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st\n"
    print("threshold:", threshold_from(cpu_text))
    print("cpu busy 53%:", is_fixed("linux", "cpu_high", top_busy, cpu_text))
    print("cpu quiet 1.5%:", is_fixed("linux", "cpu_high", top_quiet, cpu_text))