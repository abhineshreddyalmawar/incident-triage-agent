# ssm_runner.py
from dotenv import load_dotenv
import boto3
import time

load_dotenv()
ssm = boto3.client("ssm")


def run_command(instance_id, os_name, command, time_limit=60):
    if os_name == "windows":
        document = "AWS-RunPowerShellScript"
    else:
        document = "AWS-RunShellScript"

    response = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName=document,
        Parameters={"commands": [command]},
    )
    command_id = response["Command"]["CommandId"]

    start = time.time()
    time.sleep(2)

    while time.time() - start < time_limit:
        result = ssm.get_command_invocation(
            CommandId=command_id,
            InstanceId=instance_id,
        )
        status = result["Status"]
        if status in ("Success", "Failed", "TimedOut", "Cancelled"):
            return {
                "status": status,
                "output": result["StandardOutputContent"],
                "error": result["StandardErrorContent"],
            }
        time.sleep(2)

    return {"status": "no_answer", "output": "", "error": "time limit reached"}


if __name__ == "__main__":
    result = run_command("i-0815e1a50c16f0a7a", "linux", "df -h /data")
    print(result["status"])
    print(result["output"])