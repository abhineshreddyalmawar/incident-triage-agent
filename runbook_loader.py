# Stage 1: at the top, import yaml and os
import yaml
import os
# Stage 2: define load_runbook(os_name, problem)
def load_runbook(os_name, problem):
# Stage 3: build the file path as text, runbooks/<problem>_<os_name>.yaml, and store it in path
    path = f"runbooks/{problem}_{os_name}.yaml"
# Stage 4: if the file does not exist, return None (never guess a runbook)
    if not os.path.exists(path):
        return None
# Stage 5: open the file, load it with yaml.safe_load, and store the result in runbook
    with open(path) as f:
        runbook = yaml.safe_load(f)
# Stage 6: return runbook
    return runbook
# Stage 7: under if __name__ == "__main__": test three cases and print each result
if __name__ == "__main__":
    pairs= [("linux", "disk_full"), ("windows", "service_down"), ("linux", "banana")]
    for os_name, problem in pairs:
        runbook=load_runbook(os_name, problem,)
        if runbook is None:
            print(os_name, problem, "None")
        else:
            print(os_name, problem, runbook["safe_steps"])
