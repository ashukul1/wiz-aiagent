"""Wiz data access.

`MockWizClient` serves realistic sample issues from a JSON file so the agent can be
run and demoed without a Wiz tenant. `WizClient` talks to the real Wiz GraphQL API
using a service account (OAuth2 client credentials) and is selected automatically
when WIZ_CLIENT_ID / WIZ_CLIENT_SECRET / WIZ_API_URL are set.

Both expose the same interface, so the agent never knows which one it is using.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Protocol

SEVERITY_ORDER = {"INFORMATIONAL": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
AI_CATEGORY = "AI_SECURITY"


class IssueSource(Protocol):
    def list_issues(self, min_severity: str = "HIGH", ai_only: bool = True) -> list[dict]: ...
    def get_issue(self, issue_id: str) -> dict | None: ...


def _meets(severity: str, min_severity: str) -> bool:
    return SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER.get(min_severity, 3)


class MockWizClient:
    """Offline stand-in for Wiz, backed by wiz_agent/data/mock_issues.json."""

    def __init__(self, path: str | Path | None = None):
        path = Path(path or Path(__file__).parent / "data" / "mock_issues.json")
        self._issues = json.loads(path.read_text())

    def list_issues(self, min_severity: str = "HIGH", ai_only: bool = True) -> list[dict]:
        return [
            i for i in self._issues
            if i["status"] == "OPEN"
            and _meets(i["severity"], min_severity)
            and (not ai_only or i["sourceRule"]["category"] == AI_CATEGORY)
        ]

    def get_issue(self, issue_id: str) -> dict | None:
        return next((i for i in self._issues if i["id"] == issue_id), None)


class WizClient:
    """Real Wiz GraphQL client.

    Needs a Wiz service account of type "Custom Integration (GraphQL API)" with the
    read:issues scope. NOTE: written from public integration docs and not yet tested
    against a live tenant; the GraphQL field names may need adjusting for your schema.
    """

    AUTH_URL = "https://auth.app.wiz.io/oauth/token"

    ISSUES_QUERY = """
    query Issues($first: Int, $filterBy: IssueFilters) {
      issuesV2(first: $first, filterBy: $filterBy) {
        nodes {
          id status severity type createdAt
          sourceRule { ... on Control { name description resolutionRecommendation securitySubCategories { title category { name } } } }
          projects { name }
          entitySnapshot { name type cloudPlatform region tags }
        }
      }
    }
    """

    def __init__(self, client_id: str, client_secret: str, api_url: str):
        import requests  # only needed for live mode

        self._requests = requests
        self.api_url = api_url.rstrip("/")
        if not self.api_url.endswith("/graphql"):
            self.api_url += "/graphql"
        resp = requests.post(
            self.AUTH_URL,
            data={
                "grant_type": "client_credentials",
                "audience": "wiz-api",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=30,
        )
        resp.raise_for_status()
        self._token = resp.json()["access_token"]
        self._cache: dict[str, dict] = {}

    def _gql(self, query: str, variables: dict) -> dict:
        r = self._requests.post(
            self.api_url,
            json={"query": query, "variables": variables},
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=60,
        )
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            raise RuntimeError(body["errors"])
        return body["data"]

    @staticmethod
    def _normalize(node: dict) -> dict:
        rule = node.get("sourceRule") or {}
        cats = [
            (s.get("category") or {}).get("name", "")
            for s in rule.get("securitySubCategories") or []
        ]
        is_ai = any("AI" in c.upper() for c in cats)
        snap = node.get("entitySnapshot") or {}
        return {
            "id": node["id"],
            "status": node["status"],
            "severity": node["severity"],
            "type": node.get("type"),
            "createdAt": node.get("createdAt"),
            "sourceRule": {
                "name": rule.get("name", ""),
                "category": AI_CATEGORY if is_ai else "OTHER",
                "remediation": rule.get("resolutionRecommendation") or rule.get("description", ""),
            },
            "project": ((node.get("projects") or [{}])[0]).get("name"),
            "entitySnapshot": {**snap, "tags": snap.get("tags") or {}},
            "evidence": "",
        }

    def list_issues(self, min_severity: str = "HIGH", ai_only: bool = True) -> list[dict]:
        sevs = [s for s in SEVERITY_ORDER if _meets(s, min_severity)]
        data = self._gql(
            self.ISSUES_QUERY,
            {"first": 100, "filterBy": {"status": ["OPEN"], "severity": sevs}},
        )
        issues = [self._normalize(n) for n in data["issuesV2"]["nodes"]]
        for i in issues:
            self._cache[i["id"]] = i
        return [i for i in issues if not ai_only or i["sourceRule"]["category"] == AI_CATEGORY]

    def get_issue(self, issue_id: str) -> dict | None:
        if issue_id not in self._cache:
            self.list_issues(min_severity="INFORMATIONAL", ai_only=False)
        return self._cache.get(issue_id)


def from_env() -> IssueSource:
    cid, secret, url = (os.getenv(k) for k in ("WIZ_CLIENT_ID", "WIZ_CLIENT_SECRET", "WIZ_API_URL"))
    if cid and secret and url:
        return WizClient(cid, secret, url)
    return MockWizClient()
