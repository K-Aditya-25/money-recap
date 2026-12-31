# Monthly finance review

A local Mac workflow. No AI, server, database or scheduled task is required.

## Each month

1. After month-end, save text PDFs in the existing folders one level above this repository. Use a new filename each time. Keep previous files.
   - `../statements/Revolut/` — personal account statement for the complete calendar month.
   - `../statements/AIB/Current/` and `../statements/AIB/Savings/` — eStatements, including all intervening pages.
   - `../statements/Investment/` — keep the historical Trading 212 activity PDF. Once the API is enabled it handles new broker data.
2. Double-click **Review.command** or run `python3 review.py` from this folder. The launcher opens `../Monthly-Review.html`. The 2026 drill-down and budget calculator remain in `../Money-Wrapped.html`.
3. Check statement cutoffs, missing pay or rent, and transactions marked for review. A cutoff does not prove continuity. If a PDF fails reconciliation, keep the last report and check the statement layout.
4. For a one-off correction copy the relevant JSON key from `../private/entries.json` into `../private/overrides.json` with a category as the value. Save and rerun. For a recurring merchant edit the lower-case merchant map in `../private/settings.json`. Changes in the standalone calculator are temporary. Edit settings for permanent targets.

## Connect Trading 212 once

Create a key in Trading 212 Invest for transaction history and historical CSV report generation/listing only. Leave trading and order placement off. Never share keys in chat, commit them or type their values into shell history.

In macOS Keychain Access, create two new password items in the login keychain. Use the same Keychain Item Name `finance-trading212` for both. Use account name `key` with the API key as password and account name `secret` with the API secret as password. Then run this in the repository once.

```sh
touch ../private/use-keychain
```

Alternatively provide T212_KEY and T212_SECRET through a trusted environment. With neither method enabled the app uses the last cache or the PDF. Remove the empty use-keychain marker to disable Keychain lookups.

Every run with credentials reads cash history and archives the last completed UTC month's activity CSV under `../private/`. Run in February for January. The CSV includes orders, dividends, interest and transactions. The dashboard counts only deposits minus withdrawals, using the history endpoint so it can still update if a report is queued. A new report may take over a minute. Check the source label for API, cached API or PDF and CSV status. Rerun later if processing. Skipped CSV months are not backfilled automatically. This is an activity export, not the broker's signed PDF or an investment performance calculation.

[Trading 212 transaction history](https://docs.trading212.com/api/historical-events/transactions) · [CSV exports](https://docs.trading212.com/api/historical-events)

## Accounting conventions

- Monetary arithmetic uses signed cents. The 2026 reviewed spending baseline is frozen. A missing payroll credit can use a verified payslip fallback in cents. 2027 uses AIB salary credits. No payslip OCR is required.
- Housing is a single monthly debit. Subtract the fixed utility amount once to calculate rent. Check split rent payments manually. Savings are net flows on the savings account. Broker funding is counted on the broker side. API history supersedes broker PDFs from January 2027 once enabled.
- Salary less estimated personal spending excludes family contributions. Unclassified debits count as spending. Unclassified credits and work repayments stay outside spending until matched. Assign the same category to refunds or repayments and corresponding purchases. Use Work for reimbursed expenses, Transfer for internal movements, Other income for outside credits, Pay for salary and Housing for a combined rent payment. Check transfers against the receiving account. Transfer identification is rule based.
- Only EUR and GBP active Revolut ledgers are supported. GBP uses a configurable estimate. Pending and reverted entries are excluded. Identical overlapping records use the maximum count from any one file. Layout changes and changed merchant text can require review.
- Keep a separate encrypted backup of statements, private settings and local reports. They are intentionally outside Git.

## Development

Python 3.11+ and Poppler's pdftotext (`brew install poppler`). No pip packages. Run `python3 -m unittest -v`. Keep the code repository in its own folder. A new clone needs the private sidecar directory restored alongside it. The optional baseline maps YYYY-MM to categories in cents. Settings use euros except missing_pay. Tests use synthetic inputs only.

The repository is named money-recap. Keep it private. Run Git commands from this code directory only. Check git ls-files before pushing.

## AI-assisted monthly review

Open the code folder in OpenCode or a comparable agent that reads AGENTS.md. Example prompt

> Review February 2027 against January and my recent average. Use the finance CLI for all maths. Ask me about unclear transactions before applying changes. Save the review and refresh the dashboard.

The model provides judgement. Python supplies the ledger, comparisons, tools and local history. No model API key or MCP server is needed by these scripts. A hosted agent can see results returned to it. Use a local model for fully local analysis. Git ignore rules do not restrict an agent's filesystem access.

Run from the code directory. Money is in integer euro cents, percentages in percentage points. Negative transaction amounts are debits. Expense totals use positive costs. A null percentage has no positive comparison base.

```sh
python3 finance.py status
python3 finance.py summary 2027-02
python3 finance.py compare 2027-02 --against 2027-01
python3 finance.py trends 2027-02
python3 finance.py transactions 2027-02 --unresolved --limit 20
python3 finance.py recurring 2027-02
python3 finance.py memory 2027-01
echo '{"pay":300000,"spend":210000,"saved":50000,"invested":20000}' | python3 finance.py simulate
```

- **sync** refreshes Trading 212 using the existing configuration. All other CLI commands stay offline and use cached broker data or PDFs. **dashboard** rebuilds the HTML. Review.command retains its original sync and rebuild workflow.
- **transactions** supports --category, --offset, --limit and optional --names. Descriptions are hidden by default. **recurring** groups matching debit descriptions by account over two or more observed months through the requested month. Repeats are candidates only. **trends** compares against up to three prior recorded months, including partial ones. Check the listed months and cutoffs.
- **categorize YYYY-MM** accepts a JSON object on standard input mapping transaction IDs to category strings. Preview first. Repeat with --apply to persist the batch. Use null to undo an override. Savings and broker rows are protected. Rerun dashboard after edits.
- **remember** and **save-review YYYY-MM** each accept a JSON object with a text field on standard input. Keep private text out of shell history. **memory** lists confirmed notes and reviewed months. **memory YYYY-MM** includes all narrative versions and calculation snapshots for that month. The latest narrative appears in the next dashboard build. Private memory lives in ../private/analyst.json alongside the other local files. Back it up separately.
