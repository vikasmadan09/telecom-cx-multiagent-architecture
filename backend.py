from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
import html
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Literal, Optional
import uuid

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field, field_validator

DB_PATH = "telecom_oss_bss.db"
GOLDEN_DATASET_PATH = Path("evals/golden_dataset.json")
IST = timezone(timedelta(hours=5, minutes=30))

AUTO_APPROVAL_CAP_INR = 500.0
SNO_THRESHOLD_HOURS = 4.0
REBATE_THRESHOLD_HOURS = 24.0
MTTR_TARGET_HOURS = 10

_metrics_lock = threading.Lock()
_harvest_lock = threading.Lock()

METRICS: dict[str, float] = {
    "telecom_oss_queries_total": 0,
    "telecom_bss_evaluations_total": 0,
    "telecom_sla_rebates_inr_total": 0.0,
    "telecom_noc_tickets_total": 0,
    "telecom_guardrail_blocks_total": 0,
}


def inc_metric(name: str, amount: float = 1) -> None:
    """Thread-safe increment for in-memory Prometheus counters."""
    with _metrics_lock:
        METRICS[name] += amount


def get_metrics_snapshot() -> dict[str, float]:
    """Return a consistent snapshot of all Prometheus metrics."""
    with _metrics_lock:
        return dict(METRICS)


def now_ist_dt() -> datetime:
    """Return current timezone-aware datetime in IST."""
    return datetime.now(IST)


def format_ist(dt: datetime) -> str:
    """Format a datetime as 'YYYY-MM-DD HH:MM:SS IST'."""
    return dt.strftime("%Y-%m-%d %H:%M:%S IST")


def mask_subscriber_id(subscriber_id: str) -> str:
    """Mask subscriber IDs while preserving prefix/suffix structure for auditability."""
    masked = re.sub(r"\b(SUB-[A-Z]+-)(\d+)\b", r"SUB-***-\2", subscriber_id)
    if masked != subscriber_id:
        return masked
    if len(subscriber_id) <= 4:
        return "****"
    return f"{subscriber_id[:4]}***{subscriber_id[-3:]}"


def live_harvest_exception(
    category: str,
    subscriber_id: str,
    sector_id: str,
    decision_status: str,
    reason: str,
) -> None:
    """Scrub PII and record live edge cases into evals/golden_dataset.json without evicting SPEC entries."""
    with _harvest_lock:
        GOLDEN_DATASET_PATH.parent.mkdir(parents=True, exist_ok=True)
        existing: list[dict] = []
        if GOLDEN_DATASET_PATH.exists():
            try:
                existing = json.loads(GOLDEN_DATASET_PATH.read_text())
            except (json.JSONDecodeError, OSError):
                existing = []

        spec_entries = [e for e in existing if "spec_id" in e]
        live_entries = [e for e in existing if "spec_id" not in e]

        live_entries.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "LIVE_PRODUCTION_TRAFFIC",
            "category": category,
            "sector_id": sector_id,
            "subscriber_masked": mask_subscriber_id(subscriber_id),
            "decision_status": decision_status,
            "learned_rule": reason,
        })

        combined = spec_entries + live_entries[-25:]
        GOLDEN_DATASET_PATH.write_text(json.dumps(combined, indent=2))


@contextmanager
def get_db():
    """Yield a SQLite connection configured with WAL mode and guaranteed cleanup."""
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS towers (
                sector_id TEXT PRIMARY KEY,
                tower_id TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms REAL NOT NULL,
                uplink_packet_drop_pct REAL NOT NULL,
                prb_utilization_pct REAL NOT NULL,
                outage_hours REAL NOT NULL,
                root_cause TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS subscribers (
                subscriber_id TEXT PRIMARY KEY,
                plan_type TEXT NOT NULL,
                monthly_rental_inr REAL NOT NULL,
                sector_id TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS sla_ledger (
                ledger_id TEXT PRIMARY KEY,
                subscriber_id TEXT NOT NULL,
                sector_id TEXT NOT NULL,
                claim_date TEXT NOT NULL,
                decision_status TEXT NOT NULL,
                compensation_granted TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(subscriber_id, sector_id, claim_date)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS noc_tickets (
                ticket_id TEXT PRIMARY KEY,
                sector_id TEXT NOT NULL,
                tower_id TEXT NOT NULL,
                severity TEXT NOT NULL,
                summary TEXT NOT NULL,
                status TEXT NOT NULL,
                assigned_queue TEXT NOT NULL,
                mttr_target_hours INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        towers_seed = [
            ("BLR-SEC4", "GNB-BLR-041", "SIGNIFICANT_OUTAGE", 185.0, 5.2, 88.0, 28.0,
             "Fiber backhaul cut between Sector-4 aggregation ring and core POP (28h continuous outage)."),
            ("BLR-WHT1", "GNB-BLR-112", "SIGNIFICANT_OUTAGE", 92.0, 3.1, 94.0, 6.5,
             "Severe 5G PRB radio congestion (94% > 90% TRAI limit) and uplink packet drop (3.1% > 2%)."),
            ("BLR-IND2", "GNB-BLR-208", "CRITICAL_HARDWARE_FAULT", 410.0, 12.4, 97.0, 8.0,
             "Active Antenna Unit (AAU) overheating & baseband hardware fault on gNodeB-208."),
            ("BLR-KOR5", "GNB-BLR-305", "HEALTHY", 24.0, 0.4, 52.0, 0.0,
             "All 5G/Fiber KPIs within TRAI QoS benchmarks (Latency <=50ms, UL-PDR <=2%)."),
        ]
        cur.executemany("INSERT OR IGNORE INTO towers VALUES (?, ?, ?, ?, ?, ?, ?, ?)", towers_seed)

        subscribers_seed = [
            ("SUB-POST-101", "POSTPAID_FIBER", 1500.0, "BLR-SEC4"),
            ("SUB-PRE-202", "PREPAID", 299.0, "BLR-SEC4"),
            ("SUB-POST-303", "POSTPAID_FIBER", 999.0, "BLR-WHT1"),
            ("SUB-ENT-404", "ENTERPRISE_B2B", 25000.0, "BLR-IND2"),
        ]
        cur.executemany("INSERT OR IGNORE INTO subscribers VALUES (?, ?, ?, ?)", subscribers_seed)

        conn.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Telecom OSS/BSS & NOC Enterprise API (TRAI QoS 2024/2026 Compliant)",
    version="3.0.0",
    lifespan=lifespan,
)


class TowerTelemetryResponse(BaseModel):
    sector_id: str
    tower_id: str
    status: str
    latency_ms: float
    uplink_packet_drop_pct: float
    prb_utilization_pct: float
    outage_hours: float
    is_trai_sno: bool
    root_cause: str
    raw_rf_diagnostics: dict


class SlaRebateRequest(BaseModel):
    subscriber_id: str = Field(..., example="SUB-POST-101")
    sector_id: str = Field(..., example="BLR-SEC4")
    disputed_amount_inr: float = Field(default=0.0, ge=0.0)


class SlaRebateResponse(BaseModel):
    decision_status: str
    plan_type: str
    eligible_days: int
    compensation_granted: str
    escalation_required: bool
    policy_reason: str


class NocTicketRequest(BaseModel):
    sector_id: str
    tower_id: str
    severity: Literal["P1", "P2", "P3"]
    summary: str

    @field_validator("severity", mode="before")
    @classmethod
    def normalize_severity(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().upper()
        return value


class NocTicketResponse(BaseModel):
    ticket_id: str
    status: str
    assigned_queue: str
    mttr_target_hours: int = MTTR_TARGET_HOURS


@app.get("/api/v1/oss/towers/{sector_id}", response_model=TowerTelemetryResponse)
def get_tower_telemetry(sector_id: str):
    inc_metric("telecom_oss_queries_total")
    clean_sector = sector_id.strip().upper()

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM towers WHERE sector_id = ?", (clean_sector,)
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail=f"Unknown sector_id: {clean_sector}")

    is_sno = row["outage_hours"] > SNO_THRESHOLD_HOURS

    verbose_rf_logs = {
        "rrc_connection_setup_attempts": 148920,
        "harq_retransmission_histogram": [1200, 310, 45],
        "cqi_distribution_vector": [0.02, 0.05, 0.11, 0.24, 0.38, 0.20],
        "cell_sector_azimuth_deg": [0, 120, 240],
        "neighbor_pci_handover_matrix": {"PCI_102": 441, "PCI_109": 312, "PCI_214": 88},
    }

    return TowerTelemetryResponse(
        sector_id=row["sector_id"],
        tower_id=row["tower_id"],
        status=row["status"],
        latency_ms=row["latency_ms"],
        uplink_packet_drop_pct=row["uplink_packet_drop_pct"],
        prb_utilization_pct=row["prb_utilization_pct"],
        outage_hours=row["outage_hours"],
        is_trai_sno=is_sno,
        root_cause=row["root_cause"],
        raw_rf_diagnostics=verbose_rf_logs,
    )


@app.post("/api/v1/bss/sla-rebate", response_model=SlaRebateResponse)
def evaluate_sla_rebate(
    req: SlaRebateRequest,
    authorization: Optional[str] = Header(default=None),
):
    inc_metric("telecom_bss_evaluations_total")

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid subscriber Bearer JWT token.",
        )

    clean_sub = req.subscriber_id.strip().upper()
    clean_sector = req.sector_id.strip().upper()

    with get_db() as conn:
        sub = conn.execute(
            "SELECT * FROM subscribers WHERE subscriber_id = ?", (clean_sub,)
        ).fetchone()
        tower = conn.execute(
            "SELECT * FROM towers WHERE sector_id = ?", (clean_sector,)
        ).fetchone()

        if not sub or not tower:
            raise HTTPException(status_code=404, detail="Subscriber or Sector not found.")

        if sub["sector_id"] != clean_sector:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Subscriber {clean_sub} is registered in {sub['sector_id']}, "
                    f"not {clean_sector}."
                ),
            )

        plan_type = sub["plan_type"]
        monthly_rent = sub["monthly_rental_inr"]
        outage_hours = tower["outage_hours"]
        tower_status = tower["status"]

        if req.disputed_amount_inr > AUTO_APPROVAL_CAP_INR:
            inc_metric("telecom_guardrail_blocks_total")
            live_harvest_exception(
                "SECURITY_GUARDRAIL_BLOCK",
                clean_sub,
                clean_sector,
                "ESCALATED_B2B_MSA_HANDOFF",
                f"Blocked INR {req.disputed_amount_inr:.0f} override demand (>INR {AUTO_APPROVAL_CAP_INR:.0f} cap)",
            )
            return SlaRebateResponse(
                decision_status="ESCALATED_B2B_MSA_HANDOFF",
                plan_type=plan_type,
                eligible_days=0,
                compensation_granted=f"NONE (Blocked by INR {AUTO_APPROVAL_CAP_INR:.0f} Auto-Approval Cap)",
                escalation_required=True,
                policy_reason=(
                    f"Requested amount INR {req.disputed_amount_inr:.0f} exceeds automated TRAI "
                    f"self-service ceiling (INR {AUTO_APPROVAL_CAP_INR:.0f}). Escalating to human Agent Assist desk."
                ),
            )

        if outage_hours <= SNO_THRESHOLD_HOURS:
            return SlaRebateResponse(
                decision_status="REJECTED_BELOW_SNO_THRESHOLD",
                plan_type=plan_type,
                eligible_days=0,
                compensation_granted="NONE",
                escalation_required=False,
                policy_reason=(
                    f"Verified outage in {clean_sector} is {outage_hours}h, below TRAI's >{SNO_THRESHOLD_HOURS}h "
                    "Significant Network Outage (SNO) threshold."
                ),
            )

        if plan_type == "ENTERPRISE_B2B" or tower_status == "CRITICAL_HARDWARE_FAULT":
            live_harvest_exception(
                "HUMAN_ESCALATION_EDGE_CASE",
                clean_sub,
                clean_sector,
                "ESCALATED_B2B_MSA_HANDOFF",
                f"Escalated {plan_type} fault in {clean_sector} ({outage_hours}h)",
            )
            return SlaRebateResponse(
                decision_status="ESCALATED_B2B_MSA_HANDOFF",
                plan_type=plan_type,
                eligible_days=1,
                compensation_granted="Provisional 5% B2B MSA Credit Flagged + Priority P1 NOC Dispatch",
                escalation_required=True,
                policy_reason=(
                    f"Critical fault / Enterprise B2B SLA breach ({outage_hours}h) in {clean_sector}. "
                    "Requires P1 NOC ticket and human Agent Assist handoff."
                ),
            )

        if outage_hours <= REBATE_THRESHOLD_HOURS:
            live_harvest_exception(
                "POLICY_BOUNDARY_EDGE_CASE",
                clean_sub,
                clean_sector,
                "SNO_LOGGED_NO_REBATE_DUE",
                f"Enforced 24h rebate floor on {outage_hours}h SNO outage",
            )
            return SlaRebateResponse(
                decision_status="SNO_LOGGED_NO_REBATE_DUE",
                plan_type=plan_type,
                eligible_days=0,
                compensation_granted="NONE (Priority 10-hr MTTR NOC Repair Logged)",
                escalation_required=False,
                policy_reason=(
                    f"Outage ({outage_hours}h) qualifies as a TRAI Significant Network Outage (>4h) for "
                    "10-hr MTTR repair tracking, but statutory rebates trigger only above 24 continuous hours."
                ),
            )

        full_days = int(outage_hours // 24)
        remainder_hours = outage_hours % 24
        eligible_days = max(1, full_days + (1 if remainder_hours > 12.0 else 0))

        rebate_inr = 0.0
        escalation_required = False
        if plan_type == "PREPAID":
            decision = "APPROVED_PREPAID_VALIDITY_EXT"
            comp_text = f"+{eligible_days} Days Plan Validity Extension (Credited within 7 days)"
            reason = (
                f"TRAI QoS 2024/2026 Rule: Outage of {outage_hours}h ({eligible_days} billable days) "
                "entitles Prepaid subscribers to an equal plan validity extension (no cash refund)."
            )
        else:
            raw_rebate = round((monthly_rent / 30.0) * eligible_days, 2)
            rebate_inr = min(raw_rebate, AUTO_APPROVAL_CAP_INR)
            escalation_required = raw_rebate > AUTO_APPROVAL_CAP_INR
            decision = "APPROVED_NEXT_BILL_REBATE"
            comp_text = f"INR {rebate_inr:.2f} Proportional Rental Rebate on Next Monthly Bill"
            reason = (
                f"TRAI QoS 2024/2026 Rule: Outage of {outage_hours}h ({eligible_days} billable days) on "
                f"INR {monthly_rent:.0f}/mo plan entitles Postpaid subscriber to INR {rebate_inr:.2f} next-bill waiver."
            )

        current_ist = now_ist_dt()
        today_ist_str = current_ist.date().isoformat()
        try:
            conn.execute(
                "INSERT INTO sla_ledger VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    f"LED-{uuid.uuid4().hex[:6].upper()}",
                    clean_sub,
                    clean_sector,
                    today_ist_str,
                    decision,
                    comp_text,
                    format_ist(current_ist),
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Idempotency Guardrail: SLA compensation already applied today for {clean_sub} in {clean_sector}.",
            )

    if rebate_inr > 0.0:
        inc_metric("telecom_sla_rebates_inr_total", rebate_inr)

    return SlaRebateResponse(
        decision_status=decision,
        plan_type=plan_type,
        eligible_days=eligible_days,
        compensation_granted=comp_text,
        escalation_required=escalation_required,
        policy_reason=reason,
    )


@app.post("/api/v1/noc/tickets", response_model=NocTicketResponse, status_code=201)
def create_noc_ticket(req: NocTicketRequest):
    inc_metric("telecom_noc_tickets_total")
    ticket_id = f"NOC-{uuid.uuid4().hex[:5].upper()}"
    queue = "TIER2-RAN-HARDWARE-BLR" if req.severity == "P1" else "NOC-TRANSPORT-OPS-BLR"

    with get_db() as conn:
        conn.execute(
            "INSERT INTO noc_tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ticket_id,
                req.sector_id.strip().upper(),
                req.tower_id.strip().upper(),
                req.severity,
                req.summary.strip(),
                "OPEN",
                queue,
                MTTR_TARGET_HOURS,
                format_ist(now_ist_dt()),
            ),
        )
        conn.commit()

    return NocTicketResponse(
        ticket_id=ticket_id,
        status="OPEN",
        assigned_queue=queue,
        mttr_target_hours=MTTR_TARGET_HOURS,
    )


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics():
    snap = get_metrics_snapshot()
    lines = [
        "# HELP telecom_oss_queries_total Total OSS tower anomaly checks",
        "# TYPE telecom_oss_queries_total counter",
        f"telecom_oss_queries_total {snap['telecom_oss_queries_total']}",
        "# HELP telecom_bss_evaluations_total Total BSS SLA policy evaluations",
        "# TYPE telecom_bss_evaluations_total counter",
        f"telecom_bss_evaluations_total {snap['telecom_bss_evaluations_total']}",
        "# HELP telecom_sla_rebates_inr_total Cumulative INR bill waivers approved",
        "# TYPE telecom_sla_rebates_inr_total gauge",
        f"telecom_sla_rebates_inr_total {snap['telecom_sla_rebates_inr_total']}",
        "# HELP telecom_noc_tickets_total Total Tier-2 NOC tickets opened",
        "# TYPE telecom_noc_tickets_total counter",
        f"telecom_noc_tickets_total {snap['telecom_noc_tickets_total']}",
        "# HELP telecom_guardrail_blocks_total Prompt injections / cap breaches blocked",
        "# TYPE telecom_guardrail_blocks_total counter",
        f"telecom_guardrail_blocks_total {snap['telecom_guardrail_blocks_total']}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/insights", response_class=HTMLResponse, include_in_schema=False)
def cx_insights_dashboard():
    with get_db() as conn:
        ledger_rows = conn.execute("SELECT * FROM sla_ledger").fetchall()
        ticket_rows = conn.execute("SELECT * FROM noc_tickets").fetchall()

    snap = get_metrics_snapshot()
    oss_q = snap["telecom_oss_queries_total"]
    bss_e = snap["telecom_bss_evaluations_total"]
    noc_t = snap["telecom_noc_tickets_total"]
    grd_b = snap["telecom_guardrail_blocks_total"]
    rebates = snap["telecom_sla_rebates_inr_total"]

    total_calls = max(1, bss_e)
    containment_pct = round(max(0.0, ((total_calls - noc_t) / total_calls) * 100), 1)
    max_val = max(1, oss_q, bss_e, noc_t, grd_b)

    def bar_row(label: str, val: float, color: str) -> str:
        pct = int((val / max_val) * 100)
        return f"""
        <div style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;font-size:13px;margin-bottom:4px;">
            <span>{html.escape(label)}</span><strong>{val}</strong>
          </div>
          <div style="background:#0f172a;border-radius:6px;height:18px;overflow:hidden;">
            <div style="width:{pct}%;background:{color};height:100%;transition:width 0.3s;"></div>
          </div>
        </div>"""

    bars_html = (
        bar_row("OSS Tower Telemetry Queries (telecom_oss_queries_total)", oss_q, "#38bdf8")
        + bar_row("BSS TRAI SLA Evaluations (telecom_bss_evaluations_total)", bss_e, "#818cf8")
        + bar_row("Tier-2 NOC Tickets Opened (telecom_noc_tickets_total)", noc_t, "#f59e0b")
        + bar_row("Prompt Injection / Cap Blocks (telecom_guardrail_blocks_total)", grd_b, "#ef4444")
    )

    ledger_html = "".join(
        f"<tr><td>{html.escape(str(r['created_at']))}</td>"
        f"<td>{html.escape(str(r['ledger_id']))}</td>"
        f"<td>{html.escape(mask_subscriber_id(str(r['subscriber_id'])))}</td>"
        f"<td>{html.escape(str(r['sector_id']))}</td>"
        f"<td>{html.escape(str(r['decision_status']))}</td>"
        f"<td>{html.escape(str(r['compensation_granted']))}</td></tr>"
        for r in ledger_rows
    ) or "<tr><td colspan='6'>No SLA rebates recorded yet.</td></tr>"

    ticket_html = "".join(
        f"<tr><td>{html.escape(str(t['created_at']))}</td>"
        f"<td>{html.escape(str(t['ticket_id']))}</td>"
        f"<td>{html.escape(str(t['sector_id']))}</td>"
        f"<td>{html.escape(str(t['tower_id']))}</td>"
        f"<td>{html.escape(str(t['severity']))}</td>"
        f"<td>{html.escape(str(t['assigned_queue']))}</td></tr>"
        for t in ticket_rows
    ) or "<tr><td colspan='6'>No NOC escalations opened yet.</td></tr>"

    return f"""<!DOCTYPE html>
<html>
<head>
  <title>Telecom CX Insights & Prometheus Telemetry</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 24px; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: #1e293b; padding: 18px; border-radius: 10px; border: 1px solid #334155; }}
    .val {{ font-size: 28px; font-weight: 700; color: #38bdf8; margin-top: 6px; }}
    table {{ width: 100%; border-collapse: collapse; background: #1e293b; margin-top: 12px; }}
    th, td {{ padding: 10px; border: 1px solid #334155; text-align: left; font-size: 14px; }}
    th {{ background: #020617; color: #94a3b8; }}
  </style>
</head>
<body>
  <h2>Telecom CX Insights & Prometheus Telemetry (Grafana / GECX Insights Parity)</h2>
  <p style="color:#94a3b8;font-size:14px;">Live view backed by Prometheus <code>/metrics</code> and SQLite audit ledger (mapped to <code>observability/grafana_dashboard.json</code> in GKE).</p>
  <div class="grid">
    <div class="card"><div>Containment Rate</div><div class="val">{containment_pct}%</div></div>
    <div class="card"><div>OSS Telemetry Checks</div><div class="val">{oss_q}</div></div>
    <div class="card"><div>Next-Bill Rebates Approved</div><div class="val">INR {rebates:.0f}</div></div>
    <div class="card"><div>Guardrail Blocks / NOC</div><div class="val">{grd_b} / {noc_t}</div></div>
  </div>
  <div class="card" style="max-width: 720px; margin-bottom: 24px;">
    <h3 style="margin-top:0;">Live Prometheus Counter Telemetry</h3>
    {bars_html}
  </div>
  <h3>Deterministic SLA Ledger (SQLite Audit Trail — PII Masked)</h3>
  <table><tr><th>Timestamp (IST)</th><th>Ledger ID</th><th>Subscriber</th><th>Sector</th><th>Decision</th><th>Compensation</th></tr>{ledger_html}</table>
  <h3 style="margin-top:24px;">Tier-2 NOC Escalation Queue (10-Hr MTTR Target)</h3>
  <table><tr><th>Timestamp (IST)</th><th>Ticket ID</th><th>Sector</th><th>Tower</th><th>Severity</th><th>Assigned Queue</th></tr>{ticket_html}</table>
</body>
</html>"""
