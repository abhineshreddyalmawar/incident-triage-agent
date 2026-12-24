import json
import os

import boto3
from dotenv import load_dotenv
from langgraph.types import Command

from agent_graph import app, INSTANCES

load_dotenv()
sqs = boto3.client("sqs")
QUEUE_URL = os.environ["SQS_QUEUE_URL"]
KNOWN_INSTANCES = set(INSTANCES.values())


def instance_from_name(alarm_name):
    return INSTANCES.get("-".join(alarm_name.split("-")[:2]), "")


def instance_from_dimensions(alarm):
    # CloudWatch lists the server an alarm watches under Trigger -> Dimensions
    for item in alarm.get("Trigger", {}).get("Dimensions", []):
        key = item.get("name") or item.get("Name")
        if key == "InstanceId":
            return item.get("value") or item.get("Value")
    return None


def choose_instance(alarm, alarm_name):
    from_name = instance_from_name(alarm_name)
    from_alarm = instance_from_dimensions(alarm)
    if from_alarm is None:
        return from_name
    if from_alarm not in KNOWN_INSTANCES:
        print("the alarm names a server we do not know, not using it")
        return ""
    if from_name and from_name != from_alarm:
        print("the alarm name and the server do not match, not using either")
        return ""
    return from_alarm


def handle(message):
    try:
        envelope = json.loads(message["Body"])
        alarm = json.loads(envelope["Message"])
        alarm_name = alarm["AlarmName"]
        state = alarm["NewStateValue"]
    except (ValueError, KeyError, TypeError):
        print("skipped: could not read this message")
        return

    if state != "ALARM":
        print("ignored:", alarm_name, "is", state, "(only ALARM starts the agent)")
        return

    instance = choose_instance(alarm, alarm_name)
    print("=== alarm received:", alarm_name)
    thread_id = alarm_name + "-" + message["MessageId"]
    config = {"configurable": {"thread_id": thread_id}}
    result = app.invoke({"alarm_name": alarm_name, "instance_id": instance}, config)
    while "__interrupt__" in result:
        print("PAUSED. The agent asks:", result["__interrupt__"][0].value)
        answer = input("yes or no: ")
        result = app.invoke(Command(resume=answer), config)
    print("=== finished:", alarm_name, "->", result.get("status"))


if __name__ == "__main__":
    print("listening on the queue (Ctrl+C to stop)")
    while True:
        response = sqs.receive_message(
            QueueUrl=QUEUE_URL,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=20,
            VisibilityTimeout=900,
        )
        for message in response.get("Messages", []):
            handle(message)
            sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"])