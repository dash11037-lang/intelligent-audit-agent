from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd


REQUIRED_LEDGER_COLUMNS = {
    "entry_id",
    "date",
    "account",
    "counterparty",
    "description",
    "amount",
    "document_id",
    "approver",
}

REQUIRED_BANK_COLUMNS = {
    "transaction_id",
    "date",
    "counterparty",
    "amount",
    "bank_memo",
}

REQUIRED_VENDOR_COLUMNS = {
    "vendor",
    "tax_id",
    "bank_account",
    "related_party",
    "risk_level",
}


@dataclass(frozen=True)
class AuditThresholds:
    materiality: float = 50000.0
    round_amount: float = 10000.0
    duplicate_tolerance_days: int = 7
    match_tolerance: float = 1.0


def _validate_columns(frame: pd.DataFrame, required: set[str], dataset_name: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{dataset_name} is missing required columns: {', '.join(missing)}")


def load_csv(path: str | Path, required_columns: set[str], dataset_name: str) -> pd.DataFrame:
    frame = pd.read_csv(path)
    _validate_columns(frame, required_columns, dataset_name)
    if "date" in frame.columns:
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    if "amount" in frame.columns:
        frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
    return frame


def reconcile_ledger_to_bank(
    ledger: pd.DataFrame,
    bank: pd.DataFrame,
    thresholds: AuditThresholds = AuditThresholds(),
) -> pd.DataFrame:
    """Match ledger entries to bank transactions using amount and counterparty evidence."""
    _validate_columns(ledger, REQUIRED_LEDGER_COLUMNS, "ledger")
    _validate_columns(bank, REQUIRED_BANK_COLUMNS, "bank")

    records: list[dict[str, object]] = []
    bank_pool = bank.copy()
    bank_pool["_used"] = False

    for _, entry in ledger.iterrows():
        candidates = bank_pool[
            (~bank_pool["_used"])
            & (bank_pool["counterparty"].str.casefold() == str(entry["counterparty"]).casefold())
            & ((bank_pool["amount"] - entry["amount"]).abs() <= thresholds.match_tolerance)
        ].copy()

        if candidates.empty:
            records.append(
                {
                    "entry_id": entry["entry_id"],
                    "document_id": entry["document_id"],
                    "counterparty": entry["counterparty"],
                    "ledger_amount": entry["amount"],
                    "bank_transaction_id": None,
                    "bank_amount": None,
                    "status": "UNMATCHED",
                    "risk_reason": "Ledger entry has no matching bank transaction by amount and counterparty.",
                }
            )
            continue

        candidates["date_gap"] = (candidates["date"] - entry["date"]).abs().dt.days
        best_idx = candidates.sort_values(["date_gap", "transaction_id"]).index[0]
        bank_pool.loc[best_idx, "_used"] = True
        best = bank_pool.loc[best_idx]
        records.append(
            {
                "entry_id": entry["entry_id"],
                "document_id": entry["document_id"],
                "counterparty": entry["counterparty"],
                "ledger_amount": entry["amount"],
                "bank_transaction_id": best["transaction_id"],
                "bank_amount": best["amount"],
                "status": "MATCHED",
                "risk_reason": "",
            }
        )

    unmatched_bank = bank_pool[~bank_pool["_used"]]
    for _, txn in unmatched_bank.iterrows():
        records.append(
            {
                "entry_id": None,
                "document_id": None,
                "counterparty": txn["counterparty"],
                "ledger_amount": None,
                "bank_transaction_id": txn["transaction_id"],
                "bank_amount": txn["amount"],
                "status": "BANK_ONLY",
                "risk_reason": "Bank transaction has no corresponding ledger entry.",
            }
        )
    return pd.DataFrame(records)


def detect_transaction_anomalies(
    ledger: pd.DataFrame,
    vendors: pd.DataFrame,
    thresholds: AuditThresholds = AuditThresholds(),
) -> pd.DataFrame:
    _validate_columns(ledger, REQUIRED_LEDGER_COLUMNS, "ledger")
    _validate_columns(vendors, REQUIRED_VENDOR_COLUMNS, "vendors")

    vendor_risk = vendors.set_index("vendor").to_dict("index")
    findings: list[dict[str, object]] = []

    for _, entry in ledger.iterrows():
        reasons: list[str] = []
        score = 0
        amount = abs(float(entry["amount"]))
        vendor = vendor_risk.get(entry["counterparty"], {})

        if amount >= thresholds.materiality:
            score += 30
            reasons.append("amount exceeds planning materiality")
        if amount % thresholds.round_amount == 0:
            score += 15
            reasons.append("large round-number payment")
        if pd.isna(entry["approver"]) or str(entry["approver"]).strip() == "":
            score += 25
            reasons.append("missing approver")
        if vendor.get("related_party") == "Y":
            score += 25
            reasons.append("related-party counterparty")
        if str(vendor.get("risk_level", "")).lower() == "high":
            score += 20
            reasons.append("vendor master data risk level is high")

        if reasons:
            findings.append(
                {
                    "entry_id": entry["entry_id"],
                    "date": entry["date"],
                    "counterparty": entry["counterparty"],
                    "amount": entry["amount"],
                    "document_id": entry["document_id"],
                    "risk_score": min(score, 100),
                    "finding": "; ".join(reasons),
                    "suggested_audit_procedure": _procedure_for_reasons(reasons),
                }
            )

    duplicates = _find_possible_duplicates(ledger, thresholds.duplicate_tolerance_days)
    findings.extend(duplicates)
    if not findings:
        return pd.DataFrame(
            columns=[
                "entry_id",
                "date",
                "counterparty",
                "amount",
                "document_id",
                "risk_score",
                "finding",
                "suggested_audit_procedure",
            ]
        )
    return pd.DataFrame(findings).sort_values(["risk_score", "amount"], ascending=[False, False])


def _procedure_for_reasons(reasons: Iterable[str]) -> str:
    text = " ".join(reasons)
    if "related-party" in text:
        return "Inspect related-party approval, board authorization, contract terms, and disclosure completeness."
    if "missing approver" in text:
        return "Trace voucher approval trail and confirm segregation of duties before relying on the entry."
    if "round-number" in text:
        return "Vouch invoice, contract, goods receipt, and subsequent payment evidence."
    return "Perform targeted substantive testing and obtain corroborating audit evidence."


def _find_possible_duplicates(ledger: pd.DataFrame, tolerance_days: int) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    comparable = ledger.sort_values(["counterparty", "amount", "date"])
    grouped = comparable.groupby(["counterparty", "amount"], dropna=False)

    for (_, _), group in grouped:
        if len(group) < 2:
            continue
        dates = group["date"].tolist()
        for pos in range(1, len(group)):
            if abs((dates[pos] - dates[pos - 1]).days) <= tolerance_days:
                row = group.iloc[pos]
                findings.append(
                    {
                        "entry_id": row["entry_id"],
                        "date": row["date"],
                        "counterparty": row["counterparty"],
                        "amount": row["amount"],
                        "document_id": row["document_id"],
                        "risk_score": 70,
                        "finding": "possible duplicate payment within the tolerance window",
                        "suggested_audit_procedure": "Compare invoice numbers, receiving records, payment approval, and reversal entries.",
                    }
                )
    return findings


def build_audit_report(reconciliation: pd.DataFrame, anomalies: pd.DataFrame) -> str:
    unmatched = reconciliation[reconciliation["status"] != "MATCHED"]
    high_risk = anomalies[anomalies["risk_score"] >= 70] if not anomalies.empty else anomalies

    lines = [
        "# Intelligent Audit Agent Report",
        "",
        "## Executive Summary",
        f"- Reconciliation exceptions: {len(unmatched)}",
        f"- High-risk anomaly findings: {len(high_risk)}",
        f"- Total anomaly findings: {len(anomalies)}",
        "",
        "## Priority Findings",
    ]

    if anomalies.empty:
        lines.append("- No anomaly indicators were detected under the configured thresholds.")
    else:
        for _, row in anomalies.head(10).iterrows():
            lines.append(
                f"- [{int(row['risk_score'])}/100] {row['entry_id']} | "
                f"{row['counterparty']} | {row['amount']}: {row['finding']} "
                f"Procedure: {row['suggested_audit_procedure']}"
            )

    lines.extend(["", "## Reconciliation Exceptions"])
    if unmatched.empty:
        lines.append("- All ledger entries were matched to bank transactions.")
    else:
        for _, row in unmatched.iterrows():
            identifier = row["entry_id"] if pd.notna(row["entry_id"]) else row["bank_transaction_id"]
            lines.append(f"- {identifier}: {row['status']} - {row['risk_reason']}")

    return "\n".join(lines) + "\n"


def run_audit_project(data_dir: str | Path, output_dir: str | Path) -> dict[str, Path]:
    data_dir = Path(data_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    ledger = load_csv(data_dir / "ledger.csv", REQUIRED_LEDGER_COLUMNS, "ledger")
    bank = load_csv(data_dir / "bank_transactions.csv", REQUIRED_BANK_COLUMNS, "bank")
    vendors = load_csv(data_dir / "vendors.csv", REQUIRED_VENDOR_COLUMNS, "vendors")

    reconciliation = reconcile_ledger_to_bank(ledger, bank)
    anomalies = detect_transaction_anomalies(ledger, vendors)
    report = build_audit_report(reconciliation, anomalies)

    reconciliation_path = output_dir / "reconciliation_exceptions.csv"
    anomalies_path = output_dir / "risk_findings.csv"
    report_path = output_dir / "audit_report.md"

    reconciliation.to_csv(reconciliation_path, index=False, encoding="utf-8-sig")
    anomalies.to_csv(anomalies_path, index=False, encoding="utf-8-sig")
    report_path.write_text(report, encoding="utf-8")

    return {
        "reconciliation": reconciliation_path,
        "anomalies": anomalies_path,
        "report": report_path,
    }
