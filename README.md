# Intelligent Audit Agent / 智审链

This project implements the Streamlit application described in the proposal:
an audit-focused LLM/Agent prototype for purchasing and payment cycle review.

## Main Files

- `智能审计系统_Proposal.docx`: formal proposal following the required template.
- `app.py`: Streamlit application for data upload, risk dashboard, reconciliation, working-paper drafting, and human review.
- `src/audit_agent.py`: deterministic audit analytics engine.
- `run_audit.py`: command-line runner.
- `data/`: sample ledger, bank, and vendor master data.
- `tests/test_audit_agent.py`: unit tests for audit logic.

## Install

```bash
pip install -r requirements.txt
```

## Run the Streamlit App

```bash
streamlit run app.py
```

If no CSV files are uploaded, the app automatically uses the sample data in `data/`.

Local browser address:

```text
http://127.0.0.1:8501
```

For website deployment or sharing with other users, see `DEPLOYMENT_GUIDE.md`.

## Run the Command-Line Prototype

```bash
python run_audit.py
```

Generated outputs:

- `outputs/reconciliation_exceptions.csv`
- `outputs/risk_findings.csv`
- `outputs/audit_report.md`

## Run Tests

```bash
python -m unittest discover -s tests -v
```

## Audit Scope

The application performs:

1. Ledger-to-bank reconciliation by counterparty and amount.
2. Risk scoring for material, round-number, unapproved, related-party, and high-risk-vendor transactions.
3. Duplicate payment detection within a configurable date window.
4. LLM-style working paper drafting with a required human review decision.

The system intentionally keeps final audit conclusions with the auditor.
