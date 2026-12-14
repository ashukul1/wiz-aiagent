# Wiz AI-Risk Notifier Agent

An AI agent that finds high-severity **AI security issues** in [Wiz](https://www.wiz.io/) (exposed LLM endpoints, leaked model-hub tokens, over-privileged AI agents, and so on), works out who owns each affected resource, and emails them a clear, actionable remediation note.

It runs **out of the box with realistic mock Wiz data**, so you can try it without a Wiz tenant. Add a Wiz service account and an SMTP server to point it at real data and real inboxes.

## How it works

```
            ┌───────────────────────── Claude (tool-use loop) ─────────────────────────┐
 user goal →│ list_ai_risk_issues → get_issue_details → resolve_owner → send_email → … │→ summary
            └───────────┬──────────────────────┬───────────────────┬─────────────────┘
                        │                      │                   │
                 Wiz (mock or live)    owner tag → project     Outbox (.eml) or SMTP
                                        route → fallback        + guardrails
```

The model decides the order of calls and writes each email. The code enforces the rules:

| Guardrail | Why |
|---|---|
| `send_email` only accepts the address `resolve_owner` returned for that issue | A prompt-injected issue description or tag can't redirect mail to an attacker |
| Each issue is emailed at most once (persisted in `.notified.json`) | Safe to run on a schedule without spamming people |
| Hard cap on emails per run (`--max-emails`) | Stops a runaway loop from causing damage |
| Max turns on the agent loop | Bounded cost and runtime |
| Issue data is labeled as untrusted in the system prompt | Defense in depth against prompt injection |

Owner resolution: the resource's `owner` tag, then the project routing table, then the security-team fallback address.

## Quickstart

```bash
git clone <this repo> && cd wiz-ai-risk-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add your ANTHROPIC_API_KEY
python main.py -v
```

Emails land in `./outbox/*.eml`. Open them in any mail client. Run it again and nothing is re-sent. Use `--reset` to start over.

```bash
python main.py --min-severity CRITICAL
python main.py --max-emails 2
```

## Tests

```bash
pytest -q
```

Tests run fully offline. They use the mock Wiz client and a scripted fake LLM, so the agent loop and every guardrail are tested without an API key.

## Going live

| To use | Set in `.env` |
|---|---|
| Real Wiz data | `WIZ_CLIENT_ID`, `WIZ_CLIENT_SECRET`, `WIZ_API_URL` from a Wiz service account of type *Custom Integration (GraphQL API)* with the `read:issues` scope |
| Real email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` |

> **Note:** the live `WizClient` was written from public Wiz integration docs and has not been tested against a real tenant. GraphQL field names may need small adjustments.

## Project layout

```
wiz_agent/
  agent.py        # Claude tool-use loop + system prompt
  tools.py        # tool schemas, implementations, guardrails
  wiz_client.py   # MockWizClient + live WizClient (GraphQL, OAuth2)
  emailer.py      # .eml outbox (default) or SMTP
  data/mock_issues.json
tests/test_agent.py
main.py
```

## Ideas for extending it

- Run it on a schedule with GitHub Actions or cron
- Send Slack DMs as well as emails
- Group several issues for the same owner into one digest email
- Post a comment back on the Wiz issue after notifying

*This is an independent portfolio project. It is not affiliated with or endorsed by Wiz.*
