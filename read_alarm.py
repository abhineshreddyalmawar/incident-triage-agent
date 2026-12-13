import boto3
from dotenv import load_dotenv
from parse_alarm import parse_alarm

# Stage A: load the keys from .env and create the two AWS clients
load_dotenv()

cloudwatch = boto3.client("cloudwatch")
ec2 = boto3.client("ec2")

# Stage B: ask CloudWatch for all alarms and print each name with its state
response = cloudwatch.describe_alarms()
alarm_list = response["MetricAlarms"]

def get_instance_id(alarm):
    # Look through the alarm's dimensions for the one named InstanceId
    for dim in alarm["Dimensions"]:
        if dim["Name"] == "InstanceId":
            return dim["Value"]
    # Not found: return None so the caller can escalate instead of guessing
    return None
def get_env_tag(instance_id):
    # Ask EC2 for the tag named "env" on this one instance
    response = ec2.describe_tags(
        Filters=[
            {"Name": "resource-id", "Values": [instance_id]},
            {"Name": "key", "Values": ["env"]},
        ]
    )
    tags = response["Tags"]

    # No tag found: return None so the caller can escalate instead of guessing
    if len(tags) == 0:
        return None

    # Each tag is a dict with "Key" and "Value"; we want the value, such as "prod"
    return tags[0]["Value"]

for alarm in alarm_list:
    name = alarm["AlarmName"]
    parsed = parse_alarm(name)                  # os, env, problem from the alarm name
    instance_id = get_instance_id(alarm)        # which server, from the dimensions
    tag_env = get_env_tag(instance_id)          # env according to the server's tag

    # the two env values should agree
    match = parsed is not None and parsed["env"] == tag_env

    print(name, "->", parsed, "| tag env:", tag_env, "| match:", match)