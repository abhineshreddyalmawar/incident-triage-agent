# Incident Triage Agent: Architecture

An AWS incident-triage agent. When a CloudWatch alarm fires, the agent reads it, rates the severity, runs safe read-only checks on the server, asks a human before any change, applies the fix from a runbook, verifies the result, and writes a summary and an audit record. If anything is unsafe or unclear, it hands the incident to a human instead of guessing.

**Why it exists:** to reduce alert fatigue. The routine, well-understood problems get checked and (with approval) fixed quickly, and a person only has to think about the ones that need judgment.

Built with Python 3.13, `uv`, LangGraph, boto3 and the Anthropic API. It runs on a personal AWS free-tier account with three EC2 servers (`linux-prod`, `windows-prod`, `windows-dev`).

---

## 1. The path of one alarm, in plain words

1. Something goes wrong on a server, and a **CloudWatch alarm** trips.
2. The alarm publishes to the **SNS topic** `triage-alerts` (which also emails a person).
3. SNS drops a copy into the **SQS queue** `triage-alarms`, which acts as a mailbox.
4. `listener.py` reads the queue, takes the alarm name and the server out of the message, and **starts the agent**.
5. The agent (`agent_graph.py`) works through its steps one node at a time. Each step reads and writes a shared **state** (the agent's notebook), and a small router function picks the next step from that state.
6. The agent either **fixes and verifies** the problem (after a human says yes) or **escalates** to a human, then writes a **summary** and one line in an **audit log**.

---

## 2. Overall flow

```mermaid
flowchart TD
  ALARM["CloudWatch alarm<br/>a server breaks"] --> SNS["SNS topic<br/>triage-alerts"]
  SNS --> SQS["SQS queue<br/>triage-alarms"]
  SQS --> LIS["listener.py<br/>reads alarm name and server, starts the agent"]
  LIS --> S1

  subgraph AGENT["agent_graph.py : the agent, 7 steps sharing one state"]
    S1["1 receive_alarm"]
    S2["2 classify"]
    S3["3 safe_steps"]
    S4["4 approval<br/>asks a human"]
    S5["5 fix_and_verify"]
    S6["6 summary"]
    S7["7 escalate<br/>a human takes over"]

    S1 -->|known alarm| S2
    S1 -->|unknown alarm| S7
    S2 -->|SEV1 to SEV3| S3
    S2 -->|SEV4 dev| S6
    S3 -->|checks ran| S4
    S3 -->|server gave no answer| S7
    S4 -->|human says yes| S5
    S4 -->|rule fails or human says no| S7
    S5 -->|fixed| S6
    S5 -->|not fixed and a try is left| S3
    S5 -->|not fixed, no tries left| S7
  end

  S1 -.-> H1["parse_alarm.py"]
  S2 -.-> H2["severity.py"]
  S3 -.-> H3["runbook_loader.py<br/>ssm_runner.py"]
  S4 -.-> H4["runbook_loader.py, path_rules.py<br/>process_rules.py, windows_rules.py"]
  S5 -.-> H5["ssm_runner.py<br/>verify_rules.py, windows_rules.py"]
  S6 -.-> H6["summarizer.py<br/>audit.py"]
  S7 -.-> H6
  S6 --> END1(["end: status fixed or closed"])
  S7 --> END2(["end: status escalated"])
```

Solid arrows are the agent's route. Dotted arrows show which helper files a step calls. The retry loop (step 5 back to step 3) only exists for fixes whose runbook allows more than one try (CPU: 2 tries; every other problem: 1).

---

## 3. The seven steps

| Step | What it does | Helper files | Goes next |
|---|---|---|---|
| 1 `receive_alarm` | Reads the alarm name (`<os>-<env>-<problem>`) into os, env and problem. An unknown name is never guessed. | `parse_alarm.py` | known: 2, unknown: 7 |
| 2 `classify` | Rates severity from a lookup table: prod service down = SEV1, prod disk full = SEV2, prod CPU high = SEV3, anything in dev = SEV4. | `severity.py` | SEV4: 6, otherwise: 3 |
| 3 `safe_steps` | Loads the runbook and runs only its read-only checks on the server. A failed command is still kept as evidence. | `runbook_loader.py`, `ssm_runner.py` | answered: 4, no answer: 7 |
| 4 `approval` | Works out the exact fix command from the runbook and the check output, applies the safety rules, then **pauses and asks a human**. | `runbook_loader.py`, `path_rules.py`, `process_rules.py`, `windows_rules.py` | yes: 5, anything else: 7 |
| 5 `fix_and_verify` | Runs the approved command only, waits, runs the runbook's check, and decides whether it worked. | `ssm_runner.py`, `verify_rules.py`, `windows_rules.py` | fixed: 6, retry: 3, otherwise: 7 |
| 6 `summary` | Writes the closing summary and the audit line (status `fixed`, or `closed` for a dev alarm). | `summarizer.py`, `audit.py` | end |
| 7 `escalate` | Same close-out with status `escalated`: a human takes over. | `summarizer.py`, `audit.py` | end |

---

## 4. Files in the repo

| File | What it does |
|---|---|
| `listener.py` | Waits on the SQS queue, reads each alarm message, picks the server (checked against the alarm name and a list of known servers), starts the agent, and deletes the message when the agent finishes. Only the `ALARM` state starts the agent, never `OK`. |
| `agent_graph.py` | The agent: the shared state, the 7 steps, the routers that choose the next step, and the human-approval pause. |
| `parse_alarm.py` | Alarm name to os, env and problem. Unknown names return nothing. |
| `severity.py` | Environment plus problem to SEV1 to SEV4. |
| `runbook_loader.py` | Opens the right file from `runbooks/`. |
| `runbooks/` | Six YAML runbooks named `<problem>_<os>.yaml`. Each lists the safe checks, the one risky fix (with its safety rules), how to verify, and what to do if still failing. |
| `ssm_runner.py` | Sends one command to a server through AWS Systems Manager and returns its status and output. If AWS refuses or the server does not answer, it returns `no_answer` instead of crashing. |
| `path_rules.py` | Builds the exact fix command and refuses unsafe ones. Holds the Linux disk rules. |
| `process_rules.py` | Linux CPU: which process may be stopped. |
| `windows_rules.py` | Windows: picks the process or file, and checks whether a fix worked. |
| `verify_rules.py` | Decides whether a fix worked by reading the numbers (disk percent, CPU idle, process count). |
| `summarizer.py` | Asks Claude for a short structured summary using only the facts it is given. Falls back to a plain summary if the call fails. |
| `audit.py` | Appends one JSON line per incident to `audit_log.jsonl`. |
| `.env` | API keys and the queue URL. Never committed. |
| `.gitignore` | Keeps `.env` and `audit_log.jsonl` out of the repo. |

`audit_log.jsonl` is created when the agent runs. It is a runtime log and is not committed.

---

## 5. Case 1: Linux, disk almost full

Alarm `linux-prod-disk-used-high`. Values below come from a real run.

```mermaid
flowchart TD
  A["ALARM: linux-prod-disk-used-high"] --> S1["1 receive_alarm - parse_alarm.py<br/>os = linux, env = prod, problem = disk_full"]
  S1 -->|unknown name| ESC["7 escalate<br/>a human takes over"]
  S1 --> S2["2 classify - severity.py<br/>SEV2: prod and disk_full"]
  S2 -->|SEV4 dev alarm| S6
  S2 --> S3["3 safe_steps - runbook_loader.py, ssm_runner.py<br/>df -h /data: 74 percent used<br/>du list: bigfile-1, 2, 3 at 1.1G each, smallfile 600M"]
  S3 -->|server gives no answer| ESC
  S3 --> S4["4 approval - path_rules.py<br/>biggest file: /data/bigfile-3.bin, all path rules pass<br/>asks the human: rm /data/bigfile-3.bin"]
  S4 -->|a rule fails or the human says no| ESC
  S4 -->|human says yes| S5["5 fix_and_verify - ssm_runner.py, verify_rules.py<br/>rm runs, waits 10 seconds<br/>df -h /data: 54 percent used, below 80 so fixed"]
  S5 -->|still 80 percent or more| ESC
  S5 -->|fixed| S6["6 summary - summarizer.py, audit.py"]
  S6 --> DONE(["DONE: status = fixed"])
```

Path rules the delete must pass: the path starts with `/data/`, has no wildcards, has no `..`, uses only letters, digits and `. _ - /`, and appears in the listing the agent just read. If any rule fails, the agent escalates without even asking.

## 6. Case 2: Windows, Print Spooler stopped

Alarm `windows-prod-spooler-down`. Values below come from a real run.

```mermaid
flowchart TD
  A["ALARM: windows-prod-spooler-down"] --> S1["1 receive_alarm - parse_alarm.py<br/>os = windows, env = prod, problem = service_down"]
  S1 -->|unknown name| ESC["7 escalate<br/>a human takes over"]
  S1 --> S2["2 classify - severity.py<br/>SEV1: prod and service_down"]
  S2 -->|SEV4 dev alarm| S6
  S2 --> S3["3 safe_steps - runbook_loader.py, ssm_runner.py<br/>Get-Service Spooler: Stopped<br/>spoolsv process count: 0"]
  S3 -->|server gives no answer| ESC
  S3 --> S4["4 approval - path_rules.py, windows_rules.py<br/>nothing to pick: the fix has no file or process in it<br/>asks the human: Restart-Service Spooler"]
  S4 -->|the human says no| ESC
  S4 -->|human says yes| S5["5 fix_and_verify - ssm_runner.py, verify_rules.py<br/>restart runs, waits 10 seconds<br/>spoolsv count: 1, which is 1 or more, so fixed"]
  S5 -->|count still 0| ESC
  S5 -->|fixed| S6["6 summary - summarizer.py, audit.py"]
  S6 --> DONE(["DONE: status = fixed"])
```

---

## 7. Safety design

- **Runbook commands only.** The agent runs nothing that is not written in a runbook. Claude is never asked to invent a command.
- **A human approves every change.** The exact command is shown first. Anything other than "yes" escalates with nothing changed.
- **Escalate when unsure.** Unknown alarm, no answer from the server, a failed safety rule, or a fix that did not work all end with a human taking over. The agent does not guess.
- **Protected processes.** Linux CPU never stops nginx, sshd, the SSM agent, the CloudWatch agent, systemd or PID 1. Windows never stops System, svchost, lsass, csrss, Defender, the SSM or CloudWatch agents, or PowerShell.
- **Path rules** for disk deletes (section 5), with a Windows version limited to `D:\`.
- **Narrow permissions.** The agent's IAM user can send commands only through the two shell documents and only to the three known servers, and can only read and delete from its own queue.
- **No guessing the server.** The server comes from the alarm, is checked against a list of known servers, and must match the alarm name. If not, the agent uses neither.
- **Audit trail.** Every finished incident gets one line in `audit_log.jsonl`: the alarm, severity, checks run, proposed fix, whether a human approved it, whether it was fixed, and the summary.
- **Honest summaries.** Claude is told to use only the given facts and to say "unknown" when a fact is missing.
- **Personal account only.** No employer systems or data are involved. Keys live only in `.env`.

---

## 8. Known limits

- **"Which process is busy" is a rough guess.** Linux uses the lifetime average CPU from `ps`, and Windows uses total CPU seconds since the process started. Neither means "busy right now". Protected processes and the human approval step limit the risk, and on Windows the agent will often escalate because long-running system processes top the list.
- **Permissions cannot limit the command text.** AWS can limit which servers and which document, but not what the command says. That is why keys stay in `.env`, and why the agent only ever sends runbook commands.
- **Only some fixes retry.** CPU gets 2 tries. Disk and service fixes get 1, then escalate.
- **Files with spaces in their names are refused** by the path rules (they escalate), as a safeguard against shell tricks.
- **Duplicate alarms.** A standard SQS queue can deliver a message twice, and the agent does not yet remove duplicates.
- **If the listener crashes mid-run,** the message comes back after 15 minutes and the agent tries it again. Nothing changes on a server without a human "yes".
- **The summary can fall back.** If the Claude call fails, a plain summary is written instead, so the incident is still logged.

---

## 9. Status

Proven on real servers (23 December): Linux disk, nginx and CPU fixes, including a CPU retry on the second attempt; Windows Print Spooler, disk and CPU fixes; the summary and audit log; the unknown-alarm and dev-alarm paths; the unreachable-server path (returns `no_answer`).

Proven end to end with a real alarm (23 December): the Windows Print Spooler case. The Spooler was stopped on `windows-prod`, CloudWatch tripped `windows-prod-spooler-down` by itself, the alarm went through SNS and SQS to `listener.py`, the agent paused for human approval, restarted the service, verified it, and wrote the summary and audit line.

Not yet run from a real alarm: the other five scenarios (Linux disk, nginx and CPU; Windows disk and CPU). Each was proven earlier with the alarm name typed by hand, not through the live trigger. The listener's rule to ignore `OK` messages has not been seen on real traffic, because these alarms only notify SNS when they enter the `ALARM` state.
