# Incident Triage Agent

An AWS agent that turns a CloudWatch alarm into a checked, human-approved fix, or into a clear hand-off to a person when it should not act alone.

When an alarm fires, the agent reads it, rates the severity, runs safe read-only checks on the server, asks a human before changing anything, applies the fix from a runbook, verifies that it worked, and writes a short summary and an audit record. The goal is to reduce alert fatigue: routine, well-understood problems get checked and fixed quickly, and people only spend attention on the ones that need judgment.

Built with Python, LangGraph, boto3 and the Anthropic API, on a personal AWS free-tier account.

```
CloudWatch alarm -> SNS -> SQS -> listener.py -> agent (7 steps) -> fix + verify, or escalate -> summary + audit log
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the diagrams, every file, and two walkthrough cases (Linux disk full, Windows Print Spooler).

## What it handles

Three server problems on Linux and Windows, each with its own runbook:

| Problem | Linux | Windows |
|---|---|---|
| High CPU | stop the busy process | stop the busy process |
| Disk almost full | delete the largest file in `/data` | delete the largest file on `D:\` |
| Service down | restart nginx | restart the Print Spooler |

Alarm names follow `<os>-<env>-<problem>`, for example `windows-prod-spooler-down`. Severity comes from a lookup table: a prod service down is SEV1, prod disk full is SEV2, prod CPU high is SEV3, and anything in dev is SEV4 (closed with a summary, no server touched).

## How it works

1. A CloudWatch alarm trips and publishes to an SNS topic, which copies it into an SQS queue.
2. `listener.py` reads the queue, takes out the alarm name and server, and starts the agent.
3. The agent is a LangGraph graph with seven steps that share one state: `receive_alarm`, `classify`, `safe_steps`, `approval`, `fix_and_verify`, `summary`, `escalate`. Small router functions pick the next step from the state.
4. Commands go to the servers through AWS Systems Manager Run Command. Only commands written in a runbook are ever sent.
5. Every finished incident gets a Claude-written summary (facts only) and one line in `audit_log.jsonl`.

## Safety design

- **A human approves every change.** The exact command is shown first, and anything other than "yes" escalates with nothing changed.
- **The agent runs only runbook commands.** Claude never invents a command; it only writes the summary.
- **Escalate when unsure:** unknown alarm, no answer from the server, a failed safety rule, or a fix that did not work all end with a human taking over.
- **Safety rules on what gets touched:** protected processes are never stopped, and disk deletes must pass path rules (inside the data folder, no wildcards, no `..`, a plain file name, and a file the agent just saw listed).
- **Narrow permissions:** the agent's IAM user can only send commands through two shell documents to three named servers, and can only read and delete from its own queue.
- **Personal account only.** No employer systems or data. Keys stay in `.env`, which is never committed.

## Results

Each scenario was run against real EC2 servers, with a fault created on purpose and the real command output checked:

| Scenario | Result |
|---|---|
| Linux disk full | 74% used, largest file deleted after approval, 54% used, fixed |
| Linux nginx down | restarted after approval, process count back to 3, fixed |
| Linux high CPU | busy process stopped, CPU back to idle, fixed; with two busy processes it needed a second attempt and then fixed |
| Windows Print Spooler down | restarted after approval, process count 1, fixed, **run through the live alarm path** |
| Windows disk full | 509 MB free, largest file deleted after approval, 1.5 GB free, fixed |
| Windows high CPU | busy process stopped, CPU 1.5%, fixed |
| Unknown alarm / dev alarm | escalated without guessing / closed with a summary, no server touched |

The Windows Print Spooler case ran end to end from a real alarm (alarm, SNS, SQS, listener, approval, fix, verify, summary). The other scenarios were run with the alarm name supplied by hand.

## Setup

You need an AWS account (the project uses a personal free-tier one), Python 3.13 and [uv](https://docs.astral.sh/uv/).

1. Three EC2 servers (this project uses one Linux prod, one Windows prod, one Windows dev) with the Systems Manager agent and CloudWatch agent running, and the alarms named as above.
2. An SNS topic that the alarms publish to, and an SQS queue subscribed to it.
3. An IAM user for the agent with the narrow permissions described above.
4. Python packages: `langgraph`, `boto3`, `python-dotenv`, `anthropic`, `pydantic`, `pyyaml`.
5. A `.env` file with your Anthropic API key, the AWS access keys and region, and `SQS_QUEUE_URL` (never commit this file).

Run the agent from real alarms:

```
uv run python listener.py
```

Or run one alarm by hand (this sends real commands to the matching server, after your approval):

```
uv run python agent_graph.py windows-prod-spooler-down
```

With no arguments, `agent_graph.py` runs only two harmless examples (a dev alarm and an unknown alarm).

## Known limits

- Choosing the "busy" process is a rough guess: Linux uses the lifetime average CPU, Windows uses total CPU seconds. Protected-process rules and the approval step limit the risk, and Windows will often escalate.
- IAM cannot restrict the text of a command, only which servers and documents. That is why only runbook commands are sent and keys stay in `.env`.
- Only CPU fixes retry (two tries); disk and service fixes get one try, then escalate.
- A standard SQS queue can deliver a message twice, and duplicates are not removed yet.
- The audit log is a local file, not durable storage. A real team would send it to a database or S3.

More detail is in [ARCHITECTURE.md](ARCHITECTURE.md).
