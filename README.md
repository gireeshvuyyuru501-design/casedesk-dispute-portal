# CaseDesk Dispute Portal

An independent local portfolio demo using fictional accounts, transactions and policies. The interactive member/reviewer workflow uses deterministic evidence-based routing and needs no API key. The original CaseDesk demo remains available through app.py.

## Run on Windows

```powershell
py -3 portal.py --setup
py -3 portal.py
```

Open http://127.0.0.1:8000. Setup prompts for a different password for each fictional account. Input stays hidden in the terminal. Password hashes are salted and stored locally in SQLite. Run setup again to reset passwords and revoke existing sessions.

1. Sign in as **member-a**, then click **Investigate**. One authorization is pending and one charge is posted, so the workflow cites the policy and explains the hold.
2. Sign out and repeat as **member-b**. Both charges posted, so the workflow creates a draft awaiting review. Each member sees only their own case history.
3. Sign in as **reviewer**. Approve the draft or request information. Refresh to see the saved decision and audit event, then sign back in as member-b to see the update.
4. Sign back in as member-a to confirm the other member's case is absent.

State is stored in portal.sqlite3. The app listens on loopback only. Use dedicated demo passwords and synthetic data only. This project does not connect to a financial institution or process payments.

## Tools

Python standard library (HTTP server, password hashing, SQLite), HTML, CSS and JavaScript. The separate [CaseDesk Live demo](CASEDESK-LIVE.md) also includes an optional Groq integration.

## Screenshots

- [Member A · pending hold explained](docs/screenshots/member-a-hold-explained.png)
- [Member B · duplicate awaiting review](docs/screenshots/member-b-awaiting-review.png)
- [Reviewer queue and audit trail](docs/screenshots/reviewer-queue-audit-trail.png)

## License

[MIT](LICENSE)
