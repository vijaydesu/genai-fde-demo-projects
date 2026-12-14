"""CLI: python -m policy_copilot "How many PTO days can I carry over?" --role employee"""
import argparse
import json

from .rag import PolicyCopilot

p = argparse.ArgumentParser()
p.add_argument("question")
p.add_argument("--role", default="employee", choices=["employee", "manager", "finance", "hr"])
a = p.parse_args()
print(json.dumps(PolicyCopilot().ask(a.question, a.role).to_dict(), indent=2))
