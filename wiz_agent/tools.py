"""Tools the agent can call, plus the guardrails around them.

Guardrails live here, in code, not in the prompt:
  * send_email only accepts the recipient that resolve_owner returned for that issue,
    so a prompt-injected issue description can't redirect mail elsewhere.
  * each issue is emailed at most once (tracked in a state file across runs).
  * a hard cap on emails per run.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .wiz_client import IssueSource

TOOL_SCHEMAS = [
    {
        "name": "list_ai_risk_issues",
        "description": "List OPEN Wiz issues in the AI security category at or above a severity. "
                       "Returns a compact summary per issue; issues already notified are flagged.",
        "input_schema": {
            "type": "object",
            "properties": {
                "min_severity": {"type": "string", "enum": ["MEDIUM", "HIGH", "CRITICAL"], "default": "HIGH"}
            },
        },
    },
    {
        "name": "get_issue_details",
        "description": "Full details of one Wiz issue: rule, affected resource, evidence, remediation.",
        "input_schema": {
            "type": "object",
            "properties": {"issue_id": {"type": "string"}},
            "required": ["issue_id"],
        },
    },
    {
        "name": "resolve_owner",
        "description": "Work out who should be emailed about an issue. Uses the resource's owner tag, "
                       "then the project routing table, then the security team fallback.",
        "input_schema": {
            "type": "object",
            "properties": {"issue_id": {"type": "string"}},
            "required": ["issue_id"],
        },
    },
    {
        "name": "send_email",
        "description": "Email the owner about an issue. `to` must be the address resolve_owner returned "
                       "for this issue. Each issue can only be emailed once.",
        "input_schema": {
            "type": "object",
            "properties": {
                "issue_id": {"type": "string"},
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["issue_id", "to", "subject", "body"],
        },
    },
]

DEFAULT_ROUTING = {
    "research": "ml-research-leads@example.com",
    "recsys": "recsys-oncall@example.com",
}


class Toolbox:
    def __init__(self, wiz: IssueSource, sender, state_file: str | Path = ".notified.json",
                 routing: dict | None = None, fallback: str | None = None, max_emails: int = 10):
        self.wiz = wiz
        self.sender = sender
        self.state_file = Path(state_file)
        self.notified: set[str] = set(json.loads(self.state_file.read_text())) if self.state_file.exists() else set()
        self.routing = routing if routing is not None else DEFAULT_ROUTING
        self.fallback = fallback or os.getenv("SECURITY_FALLBACK_EMAIL", "security-team@example.com")
        self.max_emails = max_emails
        self.resolved: dict[str, str] = {}
        self.sent: list[dict] = []

    # --- tools -----------------------------------------------------------
    def list_ai_risk_issues(self, min_severity: str = "HIGH") -> list[dict]:
        return [
            {
                "id": i["id"],
                "severity": i["severity"],
                "title": i["sourceRule"]["name"],
                "resource": i["entitySnapshot"]["name"],
                "project": i.get("project"),
                "already_notified": i["id"] in self.notified,
            }
            for i in self.wiz.list_issues(min_severity=min_severity, ai_only=True)
        ]

    def get_issue_details(self, issue_id: str) -> dict:
        issue = self.wiz.get_issue(issue_id)
        return issue if issue else {"error": f"no issue {issue_id}"}

    def resolve_owner(self, issue_id: str) -> dict:
        issue = self.wiz.get_issue(issue_id)
        if not issue:
            return {"error": f"no issue {issue_id}"}
        tags = issue["entitySnapshot"].get("tags") or {}
        if tags.get("owner"):
            email, why = tags["owner"], "resource 'owner' tag"
        elif issue.get("project") in self.routing:
            email, why = self.routing[issue["project"]], f"routing table for project '{issue['project']}'"
        else:
            email, why = self.fallback, "no owner tag or project route; security team fallback"
        self.resolved[issue_id] = email
        return {"issue_id": issue_id, "email": email, "reason": why}

    def send_email(self, issue_id: str, to: str, subject: str, body: str) -> dict:
        if issue_id in self.notified:
            return {"error": "already notified; skipping"}
        if self.resolved.get(issue_id) != to:
            return {"error": "recipient must be the address returned by resolve_owner for this issue"}
        if len(self.sent) >= self.max_emails:
            return {"error": f"email cap of {self.max_emails} reached for this run"}
        result = self.sender.send(to=to, subject=subject, body=body, issue_id=issue_id)
        self.notified.add(issue_id)
        self.state_file.write_text(json.dumps(sorted(self.notified), indent=2))
        self.sent.append({"issue_id": issue_id, "to": to, "subject": subject})
        return {"ok": True, "result": result}

    # --- dispatch --------------------------------------------------------
    def call(self, name: str, args: dict):
        fn = {
            "list_ai_risk_issues": self.list_ai_risk_issues,
            "get_issue_details": self.get_issue_details,
            "resolve_owner": self.resolve_owner,
            "send_email": self.send_email,
        }.get(name)
        if fn is None:
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"error": f"bad arguments: {e}"}
