# ssm_runner.py
from dotenv import load_dotenv
import boto3
import time
from botocore.exceptions import ClientError, BotoCoreError

load_dotenv()
ssm = boto3.client("ssm")


def run_command(instance_id, os_name, command, time_limit=60):
    if os_name == "windows":
        document = "AWS-RunPowerShellScript"
    else:
        document = "AWS-RunShellScript"

    # if AWS refuses or the server is not reachable, report "no_answer"
    # instead of crashing, so the agent can escalate to a human
    try:
        response = ssm.send_command(
            InstanceIds=[instance_id],
            DocumentName=document,
            Parameters={"commands": [command]},
        )
    except ClientError as e:
        return {"status": "no_answer", "output": "", "error": e.response["Error"]["Code"]}
    except BotoCoreError as e:
        return {"status": "no_answer", "output": "", "error": type(e).__name__}

    command_id = response["Command"]["CommandId"]

    start = time.time()
    time.sleep(2)

    last_error = "time limit reached"
    while time.time() - start < time_limit:
        try:
            result = ssm.get_command_invocation(
                CommandId=command_id,
                InstanceId=instance_id,
            )
        except ClientError as e:
            # the result is sometimes not ready right after sending: keep trying
            last_error = e.response["Error"]["Code"]
            time.sleep(2)
            continue
        status = result["Status"]
        if status in ("Success", "Failed", "TimedOut", "Cancelled"):
            return {
                "status": status,
                "output": result["StandardOutputContent"],
                "error": result["StandardErrorContent"],
            }
        time.sleep(2)

    return {"status": "no_answer", "output": "", "error": last_error}


if __name__ == "__main__":
    result = run_command("i-0815e1a50c16f0a7a", "linux", "df -h /data")
    print(result["status"])
    print(result["output"])