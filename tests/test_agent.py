"""Tests run fully offline: mock Wiz, outbox emailer, and a scripted fake LLM."""

from types import SimpleNamespace as NS

from wiz_agent import Toolbox, run_agent
from wiz_agent.emailer import OutboxSender
from wiz_agent.wiz_client import MockWizClient


def make_toolbox(tmp_path, **kw):
    return Toolbox(MockWizClient(), OutboxSender(tmp_path / "outbox"),
                   state_file=tmp_path / "state.json", **kw)


def test_filters_to_open_ai_issues_high_and_above(tmp_path):
    ids = {i["id"] for i in make_toolbox(tmp_path).list_ai_risk_issues("HIGH")}
    assert ids == {"iss-7f3a1c", "iss-2b9e44", "iss-c41d90", "iss-91aa07"}  # no MEDIUM, RESOLVED, or non-AI


def test_owner_resolution_order(tmp_path):
    tb = make_toolbox(tmp_path)
    assert tb.resolve_owner("iss-7f3a1c")["email"] == "priya.shah@example.com"        # tag
    assert tb.resolve_owner("iss-c41d90")["email"] == "ml-research-leads@example.com"  # project route
    tb.routing = {}
    assert tb.resolve_owner("iss-c41d90")["email"] == "security-team@example.com"      # fallback


def test_send_email_guardrails(tmp_path):
    tb = make_toolbox(tmp_path)
    # must resolve first; can't redirect to an arbitrary address
    assert "error" in tb.send_email("iss-7f3a1c", "attacker@evil.com", "s", "b")
    tb.resolve_owner("iss-7f3a1c")
    assert "error" in tb.send_email("iss-7f3a1c", "attacker@evil.com", "s", "b")
    assert tb.send_email("iss-7f3a1c", "priya.shah@example.com", "s", "b")["ok"]
    # never twice, even across runs
    assert "error" in tb.send_email("iss-7f3a1c", "priya.shah@example.com", "s", "b")
    tb2 = make_toolbox(tmp_path)
    assert tb2.list_ai_risk_issues()[0]["already_notified"] is True
    assert (tmp_path / "outbox" / "iss-7f3a1c.eml").exists()


def test_email_cap(tmp_path):
    tb = make_toolbox(tmp_path, max_emails=1)
    for iid in ("iss-7f3a1c", "iss-2b9e44"):
        tb.resolve_owner(iid)
    assert tb.send_email("iss-7f3a1c", "priya.shah@example.com", "s", "b")["ok"]
    assert "cap" in tb.send_email("iss-2b9e44", "marco.diaz@example.com", "s", "b")["error"]


class FakeClaude:
    """Replays a fixed tool-use script so the loop can be tested without an API key."""

    def __init__(self, script):
        self.script = iter(script)
        self.messages = self

    def create(self, **_):
        return next(self.script)


def tool(id_, name, **inp):
    return NS(type="tool_use", id=id_, name=name, input=inp)


def test_agent_loop_end_to_end(tmp_path):
    tb = make_toolbox(tmp_path)
    script = [
        NS(stop_reason="tool_use", content=[tool("1", "list_ai_risk_issues", min_severity="HIGH")]),
        NS(stop_reason="tool_use", content=[tool("2", "resolve_owner", issue_id="iss-91aa07")]),
        NS(stop_reason="tool_use", content=[tool("3", "send_email", issue_id="iss-91aa07",
                                                 to="jordan.lee@example.com", subject="x", body="y")]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="Emailed jordan about iss-91aa07.")]),
    ]
    out = run_agent(tb, client=FakeClaude(script))
    assert out == "Emailed jordan about iss-91aa07."
    assert [s["issue_id"] for s in tb.sent] == ["iss-91aa07"]
