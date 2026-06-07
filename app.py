from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

try:
    import streamlit as st
except ModuleNotFoundError as exc:
    raise SystemExit(
        "Streamlit is not installed. Install dependencies with: pip install -r requirements.txt"
    ) from exc

from src.audit_agent import (
    AuditThresholds,
    build_audit_report,
    detect_transaction_anomalies,
    reconcile_ledger_to_bank,
)


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PROPOSAL_PATH = ROOT / "proposal.docx"
MANUAL_PATH = ROOT / "user_manual.docx"


st.set_page_config(
    page_title="智审链 | Intelligent Audit Agent",
    page_icon="AI",
    layout="wide",
    initial_sidebar_state="expanded",
)


st.markdown(
    """
    <style>
    .main .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
    .audit-title { font-size: 2.15rem; font-weight: 750; color: #123047; line-height: 1.2; }
    .audit-subtitle { color: #5b6770; font-size: 0.98rem; margin-top: 0.2rem; }
    .section-note {
        background: #f4f8fb; border-left: 4px solid #2b7aa6; padding: 0.72rem 0.9rem;
        border-radius: 6px; color: #243746; margin: 0.35rem 0 1rem 0;
    }
    .risk-high { color: #9d1c20; font-weight: 700; }
    .risk-medium { color: #ad6800; font-weight: 700; }
    .risk-low { color: #2d6a4f; font-weight: 700; }
    .small-muted { color: #6b7280; font-size: 0.86rem; }
    </style>
    """,
    unsafe_allow_html=True,
)


def read_csv(upload: Any, sample_name: str) -> pd.DataFrame:
    parse_dates = ["date"] if sample_name != "vendors.csv" else None
    source = upload if upload is not None else DATA_DIR / sample_name
    frame = pd.read_csv(source, parse_dates=parse_dates)
    if "date" in frame.columns:
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    if "amount" in frame.columns:
        frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
    return frame


def dataframe_to_csv(frame: pd.DataFrame) -> bytes:
    return frame.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")


def money(value: float | int | None) -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"{float(value):,.2f}"


def risk_band(score: int | float) -> str:
    if score >= 70:
        return "High"
    if score >= 40:
        return "Medium"
    return "Low"


def render_agent_memo(row: pd.Series) -> str:
    score = int(row["risk_score"])
    band = risk_band(score)
    return f"""### Working Paper Draft: {row['entry_id']}

**Finding**  
Transaction `{row['entry_id']}` with counterparty `{row['counterparty']}` was flagged with a risk score of **{score}/100 ({band})**.

**Risk rationale**  
The transaction amount is `{money(row['amount'])}` and the triggered indicator is: `{row['finding']}`.

**Potential audit impact**  
The issue may indicate improper approval, duplicate payment, related-party disclosure risk, or incomplete supporting evidence. The item should be treated as an audit lead rather than an audit conclusion.

**Recommended procedure**  
{row['suggested_audit_procedure']}

**Evidence to obtain**  
Invoice, contract, purchase order, receiving record, payment approval trail, bank evidence, and management explanation where relevant.

**Human review decision**  
Pending auditor review. The responsible auditor should mark the finding as Confirmed, False positive, or Further evidence required.
"""


def render_system_diagram() -> None:
    st.graphviz_chart(
        """
        digraph {
            rankdir=LR;
            node [shape=box, style="rounded,filled", color="#9fb7c8", fillcolor="#f6fafc", fontname="Arial"];
            upload [label="User uploads\\nledger / bank / vendor data"];
            validate [label="Data audit agent\\nfield and format checks"];
            python [label="Python tools\\nreconciliation + risk scoring"];
            rag [label="RAG policy agent\\naudit standards + internal rules"];
            memo [label="Working paper agent\\nexplain findings + procedures"];
            review [label="Human review gate\\nconfirm / reject / request evidence"];
            output [label="Audit outputs\\nCSV + report + review log"];
            upload -> validate -> python -> memo -> review -> output;
            rag -> memo;
        }
        """
    )


def validate_inputs(ledger: pd.DataFrame, bank: pd.DataFrame, vendors: pd.DataFrame) -> list[str]:
    issues: list[str] = []
    checks = {
        "ledger": (ledger, {"entry_id", "date", "counterparty", "amount", "document_id", "approver"}),
        "bank": (bank, {"transaction_id", "date", "counterparty", "amount"}),
        "vendors": (vendors, {"vendor", "related_party", "risk_level"}),
    }
    for name, (frame, columns) in checks.items():
        missing = sorted(columns - set(frame.columns))
        if missing:
            issues.append(f"{name} missing columns: {', '.join(missing)}")
    if ledger.get("date") is not None and ledger["date"].isna().any():
        issues.append("ledger contains invalid dates")
    if bank.get("date") is not None and bank["date"].isna().any():
        issues.append("bank contains invalid dates")
    return issues


with st.sidebar:
    st.header("Audit Settings")
    materiality = st.number_input("Planning materiality", min_value=0.0, value=50000.0, step=5000.0)
    round_amount = st.number_input("Round-number indicator", min_value=1000.0, value=10000.0, step=1000.0)
    duplicate_days = st.slider("Duplicate payment window", min_value=1, max_value=30, value=7)
    match_tolerance = st.number_input("Bank match tolerance", min_value=0.0, value=1.0, step=0.5)

    st.divider()
    st.header("Data Sources")
    ledger_file = st.file_uploader("Ledger CSV", type=["csv"])
    bank_file = st.file_uploader("Bank transactions CSV", type=["csv"])
    vendor_file = st.file_uploader("Vendor master CSV", type=["csv"])
    st.caption("If no files are uploaded, the app uses the built-in sample data.")


st.markdown('<div class="audit-title">智审链 Intelligent Audit Agent</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="audit-subtitle">LLM/Agent-inspired audit analytics app for purchasing, payment, bank reconciliation, and vendor risk review.</div>',
    unsafe_allow_html=True,
)

ledger = read_csv(ledger_file, "ledger.csv")
bank = read_csv(bank_file, "bank_transactions.csv")
vendors = read_csv(vendor_file, "vendors.csv")
thresholds = AuditThresholds(
    materiality=materiality,
    round_amount=round_amount,
    duplicate_tolerance_days=duplicate_days,
    match_tolerance=match_tolerance,
)

input_issues = validate_inputs(ledger, bank, vendors)
if input_issues:
    st.error("Input validation failed.")
    for issue in input_issues:
        st.write(f"- {issue}")
    st.stop()

reconciliation = reconcile_ledger_to_bank(ledger, bank, thresholds)
findings = detect_transaction_anomalies(ledger, vendors, thresholds)
report = build_audit_report(reconciliation, findings)
exceptions = reconciliation[reconciliation["status"] != "MATCHED"]
high_risk = findings[findings["risk_score"] >= 70] if not findings.empty else findings
total_ledger_value = ledger["amount"].abs().sum()
exception_value = exceptions[["ledger_amount", "bank_amount"]].fillna(0).abs().max(axis=1).sum()

overview_tab, findings_tab, reconciliation_tab, paper_tab, data_tab, architecture_tab = st.tabs(
    [
        "Overview",
        "Risk Findings",
        "Reconciliation",
        "Working Paper",
        "Input Data",
        "System Design",
    ]
)

with overview_tab:
    st.markdown(
        '<div class="section-note">This screen follows the proposal logic: deterministic Python analysis first, explainable audit drafting second, and human review before any conclusion.</div>',
        unsafe_allow_html=True,
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Ledger records", f"{len(ledger):,}")
    m2.metric("Total ledger value", money(total_ledger_value))
    m3.metric("Reconciliation exceptions", f"{len(exceptions):,}")
    m4.metric("High-risk findings", f"{len(high_risk):,}")

    c1, c2 = st.columns([1.2, 1])
    with c1:
        st.subheader("Risk score distribution")
        if findings.empty:
            st.info("No risk findings under the current thresholds.")
        else:
            chart_data = findings.assign(risk_band=findings["risk_score"].apply(risk_band))
            st.bar_chart(chart_data.groupby("risk_band")["entry_id"].count())
    with c2:
        st.subheader("Exception value")
        st.metric("Estimated exception exposure", money(exception_value))
        st.write(
            "The exposure metric uses the larger available amount from ledger or bank-only records. "
            "It is a prioritization measure, not a proposed adjustment."
        )

    st.subheader("Priority queue")
    if findings.empty:
        st.success("No anomaly indicators were detected.")
    else:
        priority = findings.head(5).copy()
        priority["risk_band"] = priority["risk_score"].apply(risk_band)
        st.dataframe(
            priority[
                [
                    "risk_band",
                    "risk_score",
                    "entry_id",
                    "counterparty",
                    "amount",
                    "finding",
                    "suggested_audit_procedure",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

with findings_tab:
    st.subheader("Risk-ranked anomaly findings")
    risk_filter = st.multiselect("Risk band", ["High", "Medium", "Low"], default=["High", "Medium", "Low"])
    filtered_findings = findings.copy()
    if not filtered_findings.empty:
        filtered_findings["risk_band"] = filtered_findings["risk_score"].apply(risk_band)
        filtered_findings = filtered_findings[filtered_findings["risk_band"].isin(risk_filter)]
    st.dataframe(filtered_findings, use_container_width=True, hide_index=True)

    col_a, col_b = st.columns(2)
    col_a.download_button(
        "Download risk findings CSV",
        dataframe_to_csv(findings),
        file_name="risk_findings.csv",
        mime="text/csv",
    )
    col_b.download_button(
        "Download audit report Markdown",
        report.encode("utf-8"),
        file_name="audit_report.md",
        mime="text/markdown",
    )

with reconciliation_tab:
    st.subheader("Ledger-to-bank reconciliation")
    status_filter = st.multiselect(
        "Status",
        sorted(reconciliation["status"].dropna().unique().tolist()),
        default=sorted(reconciliation["status"].dropna().unique().tolist()),
    )
    st.dataframe(
        reconciliation[reconciliation["status"].isin(status_filter)],
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "Download reconciliation CSV",
        dataframe_to_csv(reconciliation),
        file_name="reconciliation_exceptions.csv",
        mime="text/csv",
    )

with paper_tab:
    st.subheader("LLM-style working paper draft")
    st.caption("This is a deterministic mock-up of the proposal's working-paper agent. It does not invent evidence or issue audit conclusions.")
    if findings.empty:
        st.info("No findings are available for memo drafting.")
    else:
        options = [f"{row.entry_id} | {row.counterparty} | {int(row.risk_score)}/100" for row in findings.itertuples()]
        selected_label = st.selectbox("Select finding", options)
        selected_index = options.index(selected_label)
        selected_row = findings.iloc[selected_index]
        memo = render_agent_memo(selected_row)
        st.markdown(memo)
        review_status = st.radio(
            "Human review decision",
            ["Further evidence required", "Confirmed audit finding", "False positive"],
            horizontal=True,
        )
        reviewer = st.text_input("Reviewer", value="Audit reviewer")
        review_note = st.text_area("Review note", value="Pending supporting evidence inspection.")
        review_log = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "entry_id": selected_row["entry_id"],
            "reviewer": reviewer,
            "review_status": review_status,
            "review_note": review_note,
        }
        st.download_button(
            "Download working paper draft",
            (memo + "\n\nReview log:\n" + pd.Series(review_log).to_string()).encode("utf-8"),
            file_name=f"working_paper_{selected_row['entry_id']}.md",
            mime="text/markdown",
        )

with data_tab:
    st.subheader("Uploaded or sample data")
    data_choice = st.radio("Dataset", ["Ledger", "Bank", "Vendors"], horizontal=True)
    if data_choice == "Ledger":
        st.dataframe(ledger, use_container_width=True, hide_index=True)
    elif data_choice == "Bank":
        st.dataframe(bank, use_container_width=True, hide_index=True)
    else:
        st.dataframe(vendors, use_container_width=True, hide_index=True)

with architecture_tab:
    st.subheader("System design from the proposal")
    render_system_diagram()
    st.markdown(
        """
        **Agent roles**

        - Data audit agent: validates data completeness and runs deterministic analytics.
        - Policy/RAG agent: retrieves audit standards and internal authorization policies.
        - Working paper agent: drafts risk explanations and suggested procedures.
        - Human review gate: prevents AI output from becoming an unsupported audit conclusion.
        """
    )
    st.subheader("Ethics and compliance controls")
    st.write(
        "The app keeps calculations deterministic, labels findings as audit leads, requires human review, "
        "and avoids sending sensitive data to an external model in this prototype."
    )
    if PROPOSAL_PATH.exists():
        st.download_button(
            "Download proposal document",
            PROPOSAL_PATH.read_bytes(),
            file_name=PROPOSAL_PATH.name,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    if MANUAL_PATH.exists():
        st.download_button(
            "Download user manual",
            MANUAL_PATH.read_bytes(),
            file_name=MANUAL_PATH.name,
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
