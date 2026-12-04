"""Portal API for the approved 'Regulatory Intelligence Portal v2' design, on RegTrack data.

Scope: India only, vehicle categories L1 / L2 / M1 / N1 (and regulations for ALL vehicles). In the design,
'Region' becomes the vehicle category; 'Authority' is the issuer; 'Domain' the topic.

Impact and status are rule-based until the team sets them (each row says impact_basis 'rules' or 'team'):
  impact  stored in regulations.impact_level by the pipeline (migration 0010, refresh_regulation_fields):
          High   = technical and (an open obligation still to come, a revision needing re-approval,
                   or published in the last 12 months)
          Medium = other technical documents        Low = administrative / procedural
  status  team-set value if any; else Under Review (unreviewed change in the last 30 days or a draft),
          Action Required (High with an obligation still to come), Impact Analysis (other High), Tracked.
Reads and writes the v4B tables (docs/SCHEMA_V4B.md) through regtrack/api/sql.py, which keeps the response shape.
Team decisions are stored where v4 keeps them: regulations (workflow_status, impact_level/impact_basis, owner team,
review_note), compliance_requirements (owner team, status, due date, evidence, note), alert_rules, reports.
Every view shows one country: ?country= if given, else the COUNTRY setting (regtrack/country.py).
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import threading
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response

from regtrack import country, kpi, schedule, segments
from regtrack.api import sql as S
from regtrack.api.params import YEAR, CountryParam, resolve_country, variant_sql, view_label, view_sql
from regtrack.config import get_settings
from regtrack.db import Jsonb, connect
from regtrack.models.enums import in_scope_categories

router = APIRouter(prefix="/portal", tags=["portal"])

# per-country vehicle-category / domain labels, refreshed every 10 minutes; see load_vocab()
_VOCAB: dict[str, dict] = {}
IMPACT_RULE = (
    "High = technical, with an obligation still to come, a revision needing re-approval, or published in the "
    "last 12 months; Medium = other technical; Low = administrative (registration, licences, fees)"
)
STATUSES = ["Action Required", "Under Review", "Impact Analysis", "Tracked"]
DRAFTS = ("NOTIFICATION_DRAFT", "AIS_DRAFT")
# not regulations themselves: reports, AIS-007 form tables, catalogues, lists, unclassified - kept out of the register by default
REFERENCE_CLASSES = ("REPORT", "OTHER", "AIS_FORM_TABLE", "FORM_TEMPLATE", "BIS_CATALOGUE", "APPROVED_LIST")
AMENDMENT_RULES = re.compile(r"\((?:[\w-]+\s+)?Amendment\)\s+(?:Rules|Regulations?)", re.I)
THAI_TEXT = re.compile("[ก-๛]")  # Thai script
THAI_RUN = re.compile("[ก-๛][ก-๛\\s\\d:;,.()\\-–]*[ก-๛\\d]")  # a Thai title inside a sentence


def _short(label: str) -> str:
    """Drop the bracketed detail: "Two-wheeler (max design speed > 45 km/h)" -> "Two-wheeler"."""
    return label.split("(")[0].strip()


def load_vocab(conn, cc: str) -> dict:
    """In-scope vehicle categories and their/domain labels for one country, cached 10 minutes."""
    v = _VOCAB.get(cc)
    if v and datetime.now() - v["at"] < timedelta(minutes=10):
        return v
    scope = sorted(in_scope_categories(cc) - {"ALL"})
    rows = conn.execute(
        f"SELECT code, label FROM vehicle_categories v WHERE {country.region_sql('v', cc)} "
        "AND code = ANY(%s) ORDER BY code",
        (scope,),
    ).fetchall()
    categories = [r["code"] for r in rows]
    cat_label = {r["code"]: f"{r['code']} {_short(r['label'])}" for r in rows}
    cat_label["ALL"] = "All vehicles"
    domain_label = {
        r["code"]: r["label"]
        for r in conn.execute("SELECT lower(code) AS code, name AS label FROM domains ORDER BY code")
    }
    name = conn.execute("SELECT name FROM regions WHERE code=%s", (cc,)).fetchone()
    v = {
        "categories": categories,
        "scope": categories + ["ALL"],
        "cat_label": cat_label,
        "domain_label": domain_label,
        "name": name["name"] if name else cc,
        "at": datetime.now(),
    }
    _VOCAB[cc] = v
    return v


def _rows(conn, sql: str, args=None) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _setting(conn, key: str, default: str = "") -> str:
    return S.settings(conn).get(key, default)


def team_id(conn, name: str | None) -> int | None:
    """The team called `name` (created on first use, as migration 0007 did for free-text owners); None for blank."""
    name = (name or "").strip()
    if not name:
        return None
    row = conn.execute("SELECT id FROM teams WHERE name=%s", (name,)).fetchone()
    if row:
        return row["id"]
    code = (re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper() or "TEAM")[:30]
    if conn.execute("SELECT 1 FROM teams WHERE code=%s", (code,)).fetchone():
        code = f"{code[:22]}_{abs(hash(name)) % 10**7}"
    return conn.execute("INSERT INTO teams (code, name) VALUES (%s,%s) RETURNING id", (code, name)).fetchone()["id"]


# ====================================================================== regulations (shared)
REG_SQL = """
SELECT d.id, d.canonical_id, d.doc_class, d.official_title, d.subject, d.issuer, d.status AS doc_status, d.doc_date,
       d.effective_date,
       d.nature, d.vehicle_categories, d.domains, d.family_key, d.is_current, d.in_scope,
       coalesce((d.extraction->>'llm_pending')::boolean, false) AS ai_pending,
       (SELECT min(v.implementation_date) FROM requirement_versions v WHERE v.source_regulation_id=d.id
          AND v.valid_to IS NULL AND NOT v.is_draft AND v.implementation_date >= current_date) AS next_obligation,
       (SELECT count(*) FROM requirement_versions v WHERE v.source_regulation_id=d.id AND v.valid_to IS NULL) AS open_mandates,
       EXISTS (SELECT 1 FROM regulation_relations r WHERE r.from_regulation_id=d.id AND r.requires_reapproval) AS reapproval,
       ce.change_type AS last_event, ce.detected_at AS last_event_at, ce.summary AS last_event_summary,
       ce.review AS last_event_review,
       initcap(replace(g.workflow_status, '_', ' ')) AS review_status,
       CASE WHEN g.impact_basis = 'team' THEN initcap(g.impact_level) END AS review_impact,
       CASE WHEN g.impact_basis = 'rules' THEN initcap(g.impact_level) END AS rule_impact,
       t.name AS review_owner, g.review_note
FROM {docs} d
JOIN regulations g ON g.id = d.id
LEFT JOIN teams t ON t.id = g.owner_team_id
LEFT JOIN LATERAL (SELECT e.change_type, e.detected_at, e.summary, {review} AS review FROM regulation_changes e
                   WHERE e.regulation_id=d.id ORDER BY e.detected_at DESC LIMIT 1) ce ON true
WHERE d.doc_class <> 'OFF_TOPIC' AND d.vehicle_categories && %s {where}
"""


def classify_row(r: dict, vocab: dict, today: date | None = None) -> dict:
    today = today or date.today()
    # mirrors refresh_regulation_fields (0022): India's AIS / TAP, Thailand's TIS standards, Malaysia's emission
    # regulations (the CTA list's obligations are known only to the stored rule)
    technical = (
        r["nature"] == "technical"
        or (r["doc_class"] or "").startswith(("AIS_", "TAP_"))
        or r["doc_class"] in ("TIS_STANDARD", "MY_SUBSIDIARY_LEGISLATION")
    )
    recent = bool(r["doc_date"] and r["doc_date"] >= today - timedelta(days=365))
    upcoming = r["next_obligation"] is not None
    if r.get("review_impact"):
        impact, basis = r["review_impact"], "team"
    elif r.get(
        "rule_impact"
    ):  # stored by the pipeline (migration 0010); the rule below mirrors it for rows not yet refreshed
        impact, basis = r["rule_impact"], "rules"
    elif technical and (upcoming or r["reapproval"] or recent):
        impact, basis = "High", "rules"
    elif technical:
        impact, basis = "Medium", "rules"
    else:
        impact, basis = "Low", "rules"
    fresh_change = (
        r["last_event_at"]
        and r["last_event_review"] != "confirmed"
        and r["last_event_at"].date() >= today - timedelta(days=30)
    )
    if r.get("review_status"):
        status = r["review_status"]
    elif fresh_change or r["doc_class"] in DRAFTS or r["doc_status"] == "draft":
        status = "Under Review"
    elif impact == "High" and upcoming:
        status = "Action Required"
    elif impact == "High":
        status = "Impact Analysis"
    else:
        status = "Tracked"
    cats = [c for c in vocab["categories"] if c in (r["vehicle_categories"] or [])] or (
        ["ALL"] if "ALL" in (r["vehicle_categories"] or []) else []
    )
    formal, subject = (r["official_title"] or "").strip(), (r["subject"] or "").strip()
    if (
        formal
        and subject
        and subject != formal
        and AMENDMENT_RULES.search(formal)
        and not AMENDMENT_RULES.search(subject)
    ):
        name, subtitle = subject, formal
    elif formal and subject and subject != formal and (r["doc_class"] or "").startswith("MY_"):
        name, subtitle = subject, formal  # Malaysia: the English name first, the official Malay title below
    elif formal and subject and THAI_TEXT.search(subject) and not THAI_TEXT.search(formal):
        name, subtitle = (
            formal,
            subject,
        )  # Thai standard: English title (cover or machine translation), Thai below  # "Amends CMVR Rule 125 ..." tells more than "Central Motor Vehicles (Tenth Amendment) Rules"
    else:
        name, subtitle = formal or subject or r["canonical_id"], None
    r.update(
        name=name,
        subtitle=subtitle,
        impact=impact,
        impact_basis=basis,
        status=status,
        region=", ".join(cats),
        categories=cats,
        authority=r["issuer"] or "—",
        domain=vocab["domain_label"].get((r["domains"] or [None])[0], "General") if r["domains"] else "General",
        # a WTO notification states when the measure enters into force (its addendum); else the publication date
        effective=r["next_obligation"]
        or (r.get("effective_date") if r["doc_class"] == "WTO_TBT_NOTIFICATION" else None)
        or r["doc_date"],
    )
    return r


def segment_filter(cc: str | None, segment: str | None) -> tuple[list[str], str] | None:
    """(codes + ALL, usage SQL on alias d) of a vehicle-segment path; None for no segment; 400 for an unknown one."""
    try:
        seg = segments.resolve(cc, segment)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return (seg[0] + ["ALL"], segments.usage_sql("d", seg[1])) if seg else None


def regulations(
    conn,
    category: str | None = None,
    extra_where: str = "",
    args: tuple = (),
    history: bool = False,
    reference: bool = False,
    cc: str | None = None,
    uncategorised: bool = False,
    any_category: bool = False,
    segment: str | None = None,
    filtered: bool = True,
) -> list[dict]:
    """In-scope regulations of one country (cc, default the setting) with impact/status. history=False leaves out
    superseded and withdrawn documents, reference=False leaves out reports, form tables, catalogues and unclassified
    documents. segment (a vehicle-segment path, regtrack/segments.py) narrows to its codes and usage, over category.
    filtered: only the request's ?year= / ?variant= (params.view_sql); a lookup of one regulation passes False."""
    vocab = load_vocab(conn, cc)
    if not history:
        extra_where = "AND d.status NOT IN ('superseded','withdrawn') " + extra_where
    if not reference:
        extra_where = "AND d.doc_class NOT IN ('" + "','".join(REFERENCE_CLASSES) + "') " + extra_where
    cats = [category] if category in vocab["categories"] else vocab["scope"]
    if category in vocab["categories"]:
        cats = [category, "ALL"]
    seg = segment_filter(cc, segment)
    if seg:
        cats, usage = seg
        extra_where += usage
    sql = REG_SQL.format(where=extra_where, docs=S.docs(cc, filtered), review=S.REVIEW.format(e="e"))
    if (
        any_category
    ):  # an out-of-scope regulation (trailers, tractors, N2/N3...) reached through a link: shown, labelled
        sql = sql.replace("AND d.vehicle_categories && %s", "AND (d.vehicle_categories && %s OR TRUE)")
    elif (
        uncategorised
    ):  # also a regulation that names no vehicle category yet (flagged needs_check), e.g. for its detail
        sql = sql.replace(
            "AND d.vehicle_categories && %s",
            "AND (d.vehicle_categories && %s OR cardinality(d.vehicle_categories) = 0)",
        )
    rows = [classify_row(r, vocab) for r in _rows(conn, sql, (cats, *args))]
    add_kpi(conn, rows, vocab["scope"])
    return rows


def add_kpi(conn, rows: list[dict], scope: list[str]) -> None:
    """The impact KPIs (regtrack/kpi.py) of each row: kpi_score 0-100, kpi_band, kpi (the eight criteria)."""
    team: dict[int, dict[str, dict]] = {}
    if rows:
        for t in conn.execute(
            "SELECT regulation_id, criterion, score, note FROM regulation_kpi_scores WHERE regulation_id = ANY(%s)",
            ([r["id"] for r in rows],),
        ).fetchall():
            team.setdefault(t["regulation_id"], {})[t["criterion"]] = t
    for r in rows:
        k = kpi.combine(kpi.auto_scores(r, scope), team.get(r["id"]))
        r["kpi_score"], r["kpi_band"], r["kpi"] = k["score"], k["band"], k["criteria"]


def follow_up(r: dict, vocab: dict) -> str:
    dc = r["doc_class"]
    if r["reapproval"]:
        return "New revision: type approvals to the earlier revision need re-approval - check affected models and plan re-testing."
    if dc == "NOTIFICATION_DRAFT":
        return "Draft rules: review the proposal, assess the impact on affected models and send comments before the comment period ends."
    if dc == "AIS_DRAFT":
        return "Draft standard: compare with current designs and test capability; track until it is published and notified."
    if dc == "NOTIFICATION_EXTENSION":
        return "Implementation date changed: update the compliance plan and supplier timelines to the new date."
    if r["next_obligation"]:
        return f"Obligation from {r['next_obligation']}: confirm applicability per model, map requirements to tests and evidence, assign owners."
    if dc in ("AIS_AMENDMENT", "AIS_CORRIGENDUM"):
        return "Amendment to a standard: check the changed clauses against current homologation evidence."
    if r["nature"] == "administrative":
        return "Administrative change (registration / licence / fees): inform the homologation and dealer-operations teams."
    return (
        f"Confirm applicability for {'/'.join(r['categories'] or vocab['categories'])} models and record the decision."
    )


def detected_change(conn, doc_id: int) -> str:
    rels = _rows(
        conn,
        """SELECT r.type, coalesce(t.external_code, r.to_ref) AS target, r.details FROM regulation_relations r
                          LEFT JOIN regulations t ON t.id=r.to_regulation_id
                          WHERE r.from_regulation_id=%s AND r.type <> 'references'
                          ORDER BY r.id LIMIT 6""",
        (doc_id,),
    )
    parts = []
    for r in rels:
        d = r["details"] or {}
        if r["type"] == "extends_date" and d.get("new_date"):
            parts.append(
                f"extends dates in {r['target']} {d.get('table', '').split()[-1] if d.get('table') else ''} "
                f"rows {', '.join(d.get('rows', []))}: {d.get('old_date') or '?'} → {d['new_date']}"
            )
        elif r["type"] in ("substitutes_row", "inserts_row", "omits_row"):
            parts.append(f"{r['type'].replace('_', ' ')} in {r['target']} ({', '.join(d.get('rows', [])[:6])})")
        else:
            parts.append(f"{r['type'].replace('_', ' ')} {r['target']}")
    return "; ".join(parts) or "New or updated document detected by the source monitoring."


# ====================================================================== dashboard
YEAR_ONLY = "AND d.doc_date_precision IS DISTINCT FROM 'year'"
# per month only what is dated to the month: a Thai TIS edition is dated by its year (stored as 1 January,
# precision 'year') and would otherwise all land in January
# what the dashboard tiles and the Regulation Library count by default: in force (not superseded / withdrawn), not a
# reference document - so a bar and the library it opens show the same number
LISTED = (
    "d.doc_class<>'OFF_TOPIC' AND d.status NOT IN ('superseded','withdrawn') AND d.doc_class NOT IN ('"
    + "','".join(REFERENCE_CLASSES)
    + "')"
)
TREND_COUNT = (
    "(SELECT count(*) FROM {docs} d WHERE "
    + LISTED
    + """ AND d.vehicle_categories && %s
                   AND date_trunc('{unit}', d.doc_date) = p {precision} {extra})"""
)


def trend_series(
    conn,
    cc: str,
    scope: list[str],
    view: str = "auto",
    y_from: int | None = None,
    y_to: int | None = None,
    extra: str = "",
) -> dict:
    """In-scope regulations published per month or per year. Every bound comes from the data or the request:
    'auto' = the last 12 months, or, when nothing was published in them, per year over the years the country's
    regulations span; 'month' / 'year' over [y_from, y_to] (defaults: last 12 months / all years)."""
    docs = S.docs(cc)
    span = conn.execute(
        f"""SELECT extract(year FROM min(d.doc_date))::int AS lo FROM {docs} d WHERE d.doc_class<>'OFF_TOPIC'
                            AND d.vehicle_categories && %s AND d.doc_date IS NOT NULL {extra}""",
        (scope,),
    ).fetchone()
    today = date.today()
    lo, hi = (span["lo"] or today.year), today.year
    y_from = min(max(y_from, lo), hi) if y_from else None
    y_to = min(max(y_to, lo), hi) if y_to else None
    if y_from and y_to and y_from > y_to:
        y_from, y_to = y_to, y_from

    def series(unit: str, first: date, last: date) -> list[dict]:
        fmt_label, fmt_key = ("Mon YY", "YYYY-MM") if unit == "month" else ("YYYY", "YYYY")
        return _rows(
            conn,
            f"""SELECT to_char(p, '{fmt_label}') AS label, to_char(p, '{fmt_key}') AS ym,
                                     {TREND_COUNT.format(docs=docs, unit=unit, precision=YEAR_ONLY if unit == "month" else "", extra=extra)} AS n
                              FROM generate_series(date_trunc('{unit}', %s::date), date_trunc('{unit}', %s::date),
                                                   interval '1 {unit}') p ORDER BY p""",
            (scope, first, last),
        )

    this_month = today.replace(day=1)
    m11 = this_month.year * 12 + this_month.month - 1 - 11  # the first of the 12 months ending with this one
    last12 = date(m11 // 12, m11 % 12 + 1, 1)
    if view == "month":
        first = date(y_from, 1, 1) if y_from else last12
        last = min(date(y_to, 12, 1), this_month) if y_to else this_month
        rows, used = series("month", first, last), "month"
    elif view == "year":
        rows, used = series("year", date(y_from or lo, 1, 1), date(y_to or hi, 1, 1)), "year"
    else:
        rows, used = series("month", last12, this_month), "month"
        if not any(r["n"] for r in rows) and span["lo"]:
            rows, used = series("year", date(lo, 1, 1), date(hi, 1, 1)), "year"
    rng = f"{rows[0]['label']}–{rows[-1]['label']}" if rows else ""
    note = None
    if used == "month" and rows:
        first_m, last_m = rows[0]["ym"] + "-01", rows[-1]["ym"] + "-01"
        undated = conn.execute(
            f"""SELECT count(*) AS n FROM {docs} d WHERE {LISTED}
                                   AND d.vehicle_categories && %s AND d.doc_date_precision = 'year' {extra}
                                   AND d.doc_date >= date_trunc('year', %s::date) AND d.doc_date < %s::date + interval '1 month'""",
            (scope, first_m, last_m),
        ).fetchone()["n"]
        if undated:
            note = f"{undated} regulation(s) in this range are dated by year only (not shown per month) - use Yearly"
    sub = f"Regulations published per {used} · {rng}" + (
        " (none in the last 12 months)" if view == "auto" and used == "year" else ""
    )
    return {
        "trend": rows,
        "trend_sub": sub,
        "trend_view": used,
        "trend_years": {"min": lo, "max": hi},
        "trend_note": note,
    }


@router.get("/summary")
def summary(
    cc: CountryParam = None,
    trend_view: str = "auto",
    trend_from: int | None = None,
    trend_to: int | None = None,
    segment: str | None = None,
) -> dict:
    if trend_view not in ("auto", "month", "year"):
        raise HTTPException(400, "trend_view is auto, month or year")
    today = date.today()
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        scope, usage = segment_filter(cc, segment) or (vocab["scope"], "")
        m_usage = usage.replace("d.usage", "m.usage")
        regs = regulations(conn, cc=cc, segment=segment)
        if YEAR.get():  # one year chosen in the portal: its months; a range: its years
            a, b = YEAR.get()
            trend_view, trend_from, trend_to = ("month" if a == b else "year"), a, b
        tr = trend_series(conn, cc, scope, trend_view, trend_from, trend_to, usage + variant_sql("d"))
        months = tr.pop("trend")
        # upcoming obligations: notified (final) and proposed (draft notifications), soonest first
        deadlines = _rows(
            conn,
            f"""SELECT m.mandate_key, m.subject, m.implementation_date, m.vehicle_categories,
                   m.is_draft, d.external_code AS canonical_id FROM {S.mandates(cc)} m JOIN regulations d ON d.id=m.source_doc_id
                   WHERE m.valid_to IS NULL AND m.vehicle_categories && %s {m_usage}{view_sql("d")}
                     AND m.implementation_date >= current_date ORDER BY m.implementation_date, m.is_draft, m.mandate_key LIMIT 6""",
            (scope,),
        )
        recent_deadlines = _rows(
            conn,
            f"""SELECT m.mandate_key, m.subject, m.implementation_date, m.vehicle_categories,
                   m.is_draft, d.external_code AS canonical_id FROM {S.mandates(cc)} m JOIN regulations d ON d.id=m.source_doc_id
                   WHERE m.valid_to IS NULL AND NOT m.is_draft AND m.vehicle_categories && %s {m_usage}{view_sql("d")}
                     AND m.implementation_date <= current_date
                   ORDER BY m.implementation_date DESC, m.mandate_key LIMIT 6""",
            (scope,),
        )
        sources = _rows(
            conn, f"SELECT count(*) AS n, max(last_run_at) AS last FROM {S.sources(cc)} s WHERE code<>'LOCAL_SEED'"
        )[0]
    sev = {k: sum(1 for r in regs if r["impact"] == k) for k in ("High", "Medium", "Low")}
    changed = [r for r in regs if r["last_event_at"] and r["last_event_at"].date() >= today - timedelta(days=30)]
    by_cat = [
        {"name": vocab["cat_label"][c], "code": c, "n": sum(1 for r in regs if c in r["categories"])}
        for c in vocab["categories"]
        if c in scope
    ]
    dom: dict[str, int] = {}
    for r in regs:
        for d in r["domains"] or []:
            dom[d] = dom.get(d, 0) + 1
    top_dom = [
        {"name": vocab["domain_label"].get(k, k), "code": k, "n": v}
        for k, v in sorted(dom.items(), key=lambda kv: -kv[1])[:5]
    ]
    latest = sorted([r for r in regs if r["doc_date"]], key=lambda r: (r["doc_date"], r["canonical_id"]), reverse=True)[
        :6
    ]
    return {
        "kpis": {
            "tracked": len(regs),
            "new_this_quarter": sum(1 for r in regs if r["doc_date"] and r["doc_date"] >= today - timedelta(days=90)),
            # regulations with a change detected in the last 30 days (what the tile opens in the library)
            "changes_30d": len(changed),
            "changes_open": sum(1 for r in changed if r["last_event_review"] != "confirmed"),
            "high": sev["High"],
            "action_required": sum(1 for r in regs if r["status"] == "Action Required"),
        },
        "trend": months,
        **tr,
        "severity": sev,
        "changed_30d": len(changed),
        "by_category": by_cat,
        "top_domains": top_dom,
        "latest": [_reg_out(r) for r in latest],
        "deadlines": deadlines,
        "recent_deadlines": recent_deadlines,
        "sources": sources["n"],
        "last_sync": sources["last"],
    }


def _reg_out(r: dict) -> dict:
    keys = (
        "id",
        "canonical_id",
        "name",
        "doc_class",
        "region",
        "categories",
        "authority",
        "domain",
        "domains",
        "effective",
        "doc_date",
        "impact",
        "impact_basis",
        "status",
        "ai_pending",
        "next_obligation",
        "family_key",
        "doc_status",
        "subtitle",
        "kpi_score",
        "kpi_band",
        "last_event_at",  # the latest change detected (the dashboard's 'Changes Detected' opens these)
    )
    return {k: r.get(k) for k in keys}


# ====================================================================== regulation library
@router.get("/regulations")
def regulation_list(
    q: str | None = None,
    category: str | None = None,
    impact: str | None = None,
    status: str | None = None,
    history: bool = False,
    reference: bool = False,
    segment: str | None = None,
    domain: str | None = None,
    cc: CountryParam = None,
) -> dict:
    """domain: one topic code or several, comma-separated (emission,braking): regulations tagged with any of them."""
    today = date.today()
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        regs = regulations(conn, category, history=history, reference=reference, cc=cc, segment=segment)
        scope, usage = segment_filter(cc, segment) or (vocab["scope"], "")
        n_reference = conn.execute(
            f"""SELECT count(*) AS n FROM {S.docs(cc, True)} d WHERE vehicle_categories && %s {usage}
                                      AND doc_class = ANY(%s) AND status NOT IN ('superseded','withdrawn')""",
            (scope, list(REFERENCE_CLASSES)),
        ).fetchone()["n"]
        superseded = conn.execute(
            f"""SELECT count(*) AS n FROM {S.docs(cc, True)} d WHERE doc_class<>'OFF_TOPIC'
                                     AND vehicle_categories && %s {usage} AND status IN ('superseded','withdrawn')""",
            (scope,),
        ).fetchone()["n"]
    by_issuer: dict[str, int] = {}
    for r in regs:
        by_issuer[r["issuer"] or "Unknown"] = by_issuer.get(r["issuer"] or "Unknown", 0) + 1
    comp = [{"name": k, "n": v} for k, v in sorted(by_issuer.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
    rows = regs
    if q:
        ql = q.lower()
        rows = [
            r
            for r in rows
            if ql
            in " ".join(
                str(r.get(k) or "") for k in ("canonical_id", "name", "subtitle", "authority", "domain")
            ).lower()
        ]
    domains = {d.strip().lower() for d in (domain or "").split(",") if d.strip()}
    if domains:
        rows = [r for r in rows if domains & set(r["domains"] or [])]
    if impact in ("High", "Medium", "Low"):
        rows = [r for r in rows if r["impact"] == impact]
    if status in STATUSES:
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: (r["effective"] or date(1900, 1, 1), r["canonical_id"]), reverse=True)
    return {
        "kpis": {  # the regulations listed after every filter (search, domain, impact, status too)
            "records": len(rows),
            "new_quarter": sum(1 for r in rows if r["doc_date"] and r["doc_date"] >= today - timedelta(days=90)),
            "drafts": sum(1 for r in rows if r["doc_class"] in DRAFTS or r["doc_status"] == "draft"),
            "high": sum(1 for r in rows if r["impact"] == "High"),
            "superseded": superseded,
            "reference": n_reference,
        },
        "count": len(rows),
        "rows": [_reg_out(r) for r in rows],
        "composition": comp,
    }


def _real_summary(r: dict) -> bool:
    """The stored summary is a written one (Qwen's), not a pending placeholder, the ID or a bare title line."""
    s = (r.get("subject") or "").strip()
    return not r.get("ai_pending") and len(s) >= 60 and s != r["canonical_id"] and s != (r.get("official_title") or "")


@router.get("/regulations/{canonical_id:path}/detail")
def regulation_detail(canonical_id: str, cc: CountryParam = None) -> dict:
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        regs = regulations(
            conn,
            None,
            "AND d.canonical_id=%s",
            (canonical_id,),
            history=True,
            reference=True,
            cc=cc,
            any_category=True,
            filtered=False,
        )
        if not regs:
            raise HTTPException(404, "not an in-scope regulation")
        r = regs[0]
        files = _rows(
            conn,
            """SELECT fo.checksum_sha256 AS sha256, fo.file_ext AS ext FROM document_parts p
                               JOIN documents fo ON fo.id=p.document_id
                               WHERE p.regulation_id=%s ORDER BY p.is_best_copy DESC LIMIT 1""",
            (r["id"],),
        )
        from regtrack.api.regsummary import digest_for

        out = _reg_out(r)
        dg = digest_for(conn, r["id"], cc, vocab)  # every regulation: a detailed summary from its own text
        out.update(
            # the AI summary once Qwen has written it, else the overview of the text-based summary
            summary=r["subject"] if _real_summary(r) else dg["overview"],
            digest=dg,
            change=r["last_event_summary"]
            and f"{r['last_event'].replace('_', ' ')}: {r['last_event_summary']}"
            or detected_change(conn, r["id"]),
            action=follow_up(r, vocab),
            owner=r["review_owner"],
            note=r["review_note"],
            file=files[0] if files else None,
            # reached through a link but outside L1/L2/M1/N1 (trailers, tractors, heavy trucks...): labelled
            in_scope=bool(r.get("in_scope")),
            all_categories=r.get("vehicle_categories") or [],
            kpi=r["kpi"],
            kpi_bands=kpi.BANDS,
        )
    return out


@router.get("/categories/{category}/summary")
def category_summary(category: str, fmt: str = "json", inline: bool = False, cc: CountryParam = None):
    """The summary of one vehicle category (regtrack/api/catsummary.py): JSON for the portal, ?fmt=pdf to download."""
    return _group_summary("category", category, fmt, inline, cc)


@router.get("/topics/{topic}/summary")
def topic_summary(topic: str, fmt: str = "json", inline: bool = False, cc: CountryParam = None):
    """The summary of one topic (domain, e.g. emissions): the same report as a category summary, by topic."""
    return _group_summary("topic", topic, fmt, inline, cc)


def _group_summary(kind: str, code: str, fmt: str, inline: bool, cc: str | None):
    from regtrack.api import catsummary
    from regtrack.api.pdfkit import safe_name

    cc = resolve_country(cc)
    if fmt not in FORMATS:
        raise HTTPException(400, "fmt is json, pdf or docx")
    s = catsummary.build(kind, code, cc)
    if fmt != "json":
        return report_file(fmt, lambda: catsummary.pdf(s), safe_name(cc, s["code"], f"{kind}_summary"), inline)
    return s


FORMATS = ("json", "pdf", "docx")


def disposition(filename: str, inline: bool) -> str:
    """inline: the PDF shows in the portal's preview (an iframe); otherwise it downloads."""
    return f'{"inline" if inline else "attachment"}; filename="{filename}"'


def report_file(fmt: str, build, pdf_name: str, inline: bool) -> Response:
    """A report as PDF, or (fmt=docx) the same report as a Word file: build() runs with docxkit's output set, so the
    report's Kit writes Word instead of PDF. A Word file always downloads (a browser cannot preview it)."""
    from regtrack.api import docxkit

    if fmt == "docx":
        with docxkit.output("docx"):
            body = build()
        name = pdf_name[:-4] + ".docx" if pdf_name.lower().endswith(".pdf") else pdf_name + ".docx"
        return Response(body, media_type=docxkit.DOCX_MEDIA, headers={"Content-Disposition": disposition(name, False)})
    return Response(
        build(), media_type="application/pdf", headers={"Content-Disposition": disposition(pdf_name, inline)}
    )


MAX_SUMMARIES = 25


@router.get("/regulation-summaries")
def regulation_summaries(
    ids: list[str] = Query(default=[]), fmt: str = "json", inline: bool = False, cc: CountryParam = None
):
    """Several regulations' summaries (Reports › Report builder, multiple regulations chosen): JSON, or one PDF with an
    index page and each regulation from a new page. ?ids=A&ids=B, up to MAX_SUMMARIES."""
    from regtrack.api import regsummary
    from regtrack.api.params import view_label

    cc = resolve_country(cc)
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        raise HTTPException(400, "choose at least one regulation (?ids=)")
    if len(ids) > MAX_SUMMARIES:
        raise HTTPException(400, f"at most {MAX_SUMMARIES} regulations per report")
    if fmt not in FORMATS:
        raise HTTPException(400, "fmt is json, pdf or docx")
    items = [regsummary.build(i, cc) for i in ids]  # 404 for an unknown one
    if fmt != "json":
        name = (
            f"RegTrack_{cc}_{len(items)}_regulation_summaries.pdf" if len(items) > 1 else regsummary.safe_name(ids[0])
        )
        filters = view_label()
        return report_file(
            fmt,
            lambda: regsummary.pdf_many(items, filters) if len(items) > 1 else regsummary.pdf(items[0]),
            name,
            inline,
        )
    return {"count": len(items), "items": items}


@router.get("/regulations/{canonical_id:path}/summary")
def regulation_summary(canonical_id: str, fmt: str = "json", inline: bool = False, cc: CountryParam = None):
    """The detailed summary of one regulation (regtrack/api/regsummary.py): JSON for the portal, ?fmt=pdf to download."""
    from regtrack.api import regsummary

    cc = resolve_country(cc)
    if fmt not in FORMATS:
        raise HTTPException(400, "fmt is json, pdf or docx")
    s = regsummary.build(canonical_id, cc)
    if fmt != "json":
        return report_file(fmt, lambda: regsummary.pdf(s), regsummary.safe_name(canonical_id), inline)
    return s


@router.post("/regulations/{canonical_id:path}/kpi")
def set_kpi(canonical_id: str, body: dict = Body(...)) -> dict:
    """A team score for one impact KPI: {criterion, score 0-5, note}; score null returns it to the computed one."""
    crit, score = body.get("criterion"), body.get("score")
    if crit not in kpi.KEYS:
        raise HTTPException(400, "criterion is one of " + ", ".join(kpi.KEYS))
    if score is not None and (not isinstance(score, int) or not 0 <= score <= 5):
        raise HTTPException(400, "score is a whole number 0-5, or null")
    cc = resolve_country(body.get("country"))
    with connect() as conn:
        d = conn.execute(
            f"SELECT id FROM regulations g WHERE external_code=%s AND {country.region_sql('g', cc)}", (canonical_id,)
        ).fetchone()
        if not d:
            raise HTTPException(404, "unknown document")
        if score is None:
            conn.execute("DELETE FROM regulation_kpi_scores WHERE regulation_id=%s AND criterion=%s", (d["id"], crit))
        else:
            conn.execute(
                """INSERT INTO regulation_kpi_scores (regulation_id, criterion, score, note, team_id)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (regulation_id, criterion) DO UPDATE
                   SET score=EXCLUDED.score, note=EXCLUDED.note, team_id=EXCLUDED.team_id, updated_at=now()""",
                (d["id"], crit, score, body.get("note") or None, team_id(conn, body.get("owner"))),
            )
        conn.commit()
    return regulation_detail(canonical_id, cc)


@router.put("/regulations/{canonical_id:path}/review")
def set_review(canonical_id: str, body: dict = Body(...)) -> dict:
    if body.get("status") and body["status"] not in STATUSES:
        raise HTTPException(400, "bad status")
    if body.get("impact") and body["impact"] not in ("High", "Medium", "Low"):
        raise HTTPException(400, "bad impact")
    cc = resolve_country(body.get("country"))
    with connect() as conn:
        d = conn.execute(
            f"SELECT id FROM regulations g WHERE external_code=%s AND {country.region_sql('g', cc)}", (canonical_id,)
        ).fetchone()
        if not d:
            raise HTTPException(404, "unknown document")
        status = (body.get("status") or "Tracked").lower().replace(" ", "_")
        impact = body.get("impact")
        conn.execute(
            """UPDATE regulations SET workflow_status=%s, owner_team_id=%s, review_note=%s, reviewed_at=now(),
                               impact_level = CASE WHEN %s::text IS NOT NULL THEN lower(%s) ELSE impact_level END,
                               impact_basis = CASE WHEN %s::text IS NOT NULL THEN 'team' ELSE 'rules' END
                        WHERE id=%s""",
            (status, team_id(conn, body.get("owner")), body.get("note"), impact, impact, impact, d["id"]),
        )
        if not impact:  # back to the rule-based impact at once
            conn.execute("SELECT refresh_regulation_fields(%s)", (cc,))
        conn.commit()
    return {"ok": True}


# ====================================================================== change monitor
@router.get("/changes")
def change_monitor(days: int = 365, cc: CountryParam = None, segment: str | None = None) -> dict:
    """Detected changes on in-scope regulations in the last `days`; segment (regtrack/segments.py) keeps only the
    changes on its regulations."""
    cc = resolve_country(cc)
    with connect() as conn:
        sla = int(_setting(conn, "review_sla_days", "2"))
        events = _rows(
            conn,
            f"""SELECT e.id, e.event_type, e.detected_at, e.summary, e.review_status, e.details,
                   d.external_code AS canonical_id, d.id AS doc_id, d.published_date AS doc_date, d.local_class AS doc_class
                   FROM {S.changes(cc)} e LEFT JOIN regulations d ON d.id=e.document_id
                   WHERE e.detected_at > now() - make_interval(days => %s)
                   ORDER BY e.detected_at DESC, e.id DESC""",
            (days,),
        )
        regs = {r["id"]: r for r in regulations(conn, history=True, cc=cc, segment=segment)}
    for e in events:
        r = regs.get(e["doc_id"])
        e["impact"] = r["impact"] if r else "Low"
        e["in_scope"] = r is not None
        e["name"] = r["name"] if r else e["canonical_id"]
        if e["summary"] and THAI_TEXT.search(e["summary"]) and r and not THAI_TEXT.search(r["name"] or ""):
            # written when the Thai standard arrived (Thai title); shown with its English title, the event row unchanged
            e["summary"] = THAI_RUN.sub(r["name"], e["summary"], count=1)
        e["ai_summary_pending"] = (e["details"] or {}).get("summary_by") == "template"
    events = [e for e in events if e["in_scope"]]
    now = datetime.now().astimezone()
    reviewed = [e for e in events if e["review_status"] == "confirmed"]
    open_ = [e for e in events if e["review_status"] != "confirmed"]

    def age(e) -> float:
        end = datetime.fromisoformat(e["details"]["reviewed_at"]) if (e["details"] or {}).get("reviewed_at") else now
        return (end - e["detected_at"]).total_seconds() / 86400

    within = sum(1 for e in reviewed if age(e) <= sla)
    by_type: dict[str, int] = {}
    for e in events:
        by_type[e["event_type"]] = by_type.get(e["event_type"], 0) + 1
    return {
        "kpis": {
            "detected": len(events),
            "unreviewed": len(open_),
            "high": sum(1 for e in events if e["impact"] == "High"),
            "reviewed": len(reviewed),
        },
        "events": events[:200],
        "by_type": sorted(by_type.items(), key=lambda kv: -kv[1]),
        "sla": {
            "days": sla,
            "within": within,
            "reviewed": len(reviewed),
            "buckets": [
                ["≤ 2 days", sum(1 for e in reviewed if age(e) <= 2)],
                ["3–5 days", sum(1 for e in reviewed if 2 < age(e) <= 5)],
                ["> 5 days", sum(1 for e in reviewed if age(e) > 5)],
            ],
            "overdue": sum(1 for e in open_ if age(e) > sla),
        },
    }


@router.post("/changes/review")
def review_changes(body: dict = Body(...)) -> dict:
    ids = [int(i) for i in body.get("ids", [])]
    with connect() as conn:
        from regtrack.pipeline.alerts import close_settled

        n = conn.execute(
            """UPDATE regulation_changes SET review_status='reviewed', reviewed_at=now()
                            WHERE id = ANY(%s) AND review_status <> 'reviewed'""",
            (ids,),
        ).rowcount
        close_settled(conn)  # alerts on these changes are settled
        conn.commit()
    return {"reviewed": n}


# ====================================================================== compliance matrix
# the team's tracking of a rule lives on compliance_requirements; a rule nobody has touched yet has no owner, status
# open, no due date, evidence or note, and shows updated_at NULL ("not tracked")
TRACKED = (
    "(cr.owner_team_id IS NOT NULL OR cr.status <> 'open' OR cr.due_date IS NOT NULL OR cr.note IS NOT NULL "
    "OR cr.evidence_links <> '[]'::jsonb)"
)
COMP_STATUS = {
    "open": "Open",
    "in_progress": "In Progress",
    "compliant": "Compliant",
    "not_applicable": "Not Applicable",
}
COMP_SQL = """
SELECT m.mandate_key, m.legal_basis, m.subject, d.official_title AS source_title, m.standard_refs, m.vehicle_categories,
       m.implementation_date,
       m.model_scope, d.canonical_id, d.domains, t.name AS owner, cr.evidence_links->0->>'label' AS evidence,
       initcap(replace(cr.status, '_', ' ')) AS status,
       coalesce(cr.due_date, m.implementation_date) AS due_date, cr.note,
       CASE WHEN {tracked} THEN cr.updated_at END AS updated_at
FROM {mandates} m JOIN {docs} d ON d.id=m.source_doc_id
JOIN compliance_requirements cr ON cr.requirement_code=m.mandate_key
     AND cr.region_id=(SELECT id FROM regions WHERE code=m.country)
LEFT JOIN teams t ON t.id=cr.owner_team_id
WHERE m.valid_to IS NULL AND NOT m.is_draft AND m.vehicle_categories && %s {usage}
ORDER BY coalesce(cr.due_date, m.implementation_date) DESC NULLS LAST, m.mandate_key
"""


@router.get("/compliance")
def compliance(category: str | None = None, segment: str | None = None, cc: CountryParam = None) -> dict:
    """Obligations in force with their compliance record; segment (regtrack/segments.py) narrows over category."""
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        cats = [category, "ALL"] if category in vocab["categories"] else vocab["scope"]
        cats, usage = segment_filter(cc, segment) or (cats, "")
        rows = _rows(
            conn,
            COMP_SQL.format(
                tracked=TRACKED,
                mandates=S.mandates(cc),
                docs=S.docs(cc, True),
                usage=usage.replace("d.usage", "m.usage"),
            ),
            (cats,),
        )
        default_owner = _setting(conn, "default_owner", "Regulatory Affairs Team")
    for r in rows:
        r["domain"] = vocab["domain_label"].get((r["domains"] or [None])[0], "General") if r["domains"] else "General"
        r["requirement"] = f"{r['legal_basis']}"
        r["categories"] = [c for c in vocab["scope"] if c in (r["vehicle_categories"] or [])]
        if (
            r["subject"]
            and THAI_TEXT.search(r["subject"])
            and r.get("source_title")
            and not THAI_TEXT.search(r["source_title"])
        ):
            # a Thai standard's obligation was recorded with the Thai title (versions are never edited): show the
            # standard's English title, the Thai one stays in the record
            r["subject"] = r["source_title"]
    n = len(rows) or 1
    count = {
        s: sum(1 for r in rows if r["status"] == s) for s in ("Compliant", "In Progress", "Open", "Not Applicable")
    }
    applicable = n - count["Not Applicable"] or 1
    today = date.today()
    by_dom: dict[str, list[int]] = {}
    for r in rows:
        if r["status"] == "Not Applicable":
            continue
        t = by_dom.setdefault(r["domain"], [0, 0])
        t[0] += r["status"] == "Compliant"
        t[1] += 1
    return {
        "kpis": {
            "compliant_pct": round(100 * count["Compliant"] / applicable),
            "in_progress_pct": round(100 * count["In Progress"] / applicable),
            "open_pct": round(100 * count["Open"] / applicable),
            "due_90": sum(
                1
                for r in rows
                if r["due_date"]
                and today <= r["due_date"] <= today + timedelta(days=90)
                and r["status"] not in ("Compliant", "Not Applicable")
            ),
            "requirements": len(rows),
            "tracked": sum(1 for r in rows if r["updated_at"]),
        },
        "rows": rows,
        "default_owner": default_owner,
        "readiness": sorted(
            [{"name": k, "pct": round(100 * v[0] / v[1]), "n": v[1]} for k, v in by_dom.items()], key=lambda x: -x["n"]
        )[:5],
    }


@router.put("/compliance/{mandate_key:path}")
def set_compliance(mandate_key: str, body: dict = Body(...)) -> dict:
    if body.get("status", "Open") not in ("Open", "In Progress", "Compliant", "Not Applicable"):
        raise HTTPException(400, "bad status")
    due = body.get("due_date") or None
    cc = resolve_country(body.get("country"))
    status = body.get("status", "Open").lower().replace(" ", "_")
    evidence = [{"type": "note", "label": body["evidence"]}] if body.get("evidence") else []
    with connect() as conn:
        cur = conn.execute(
            """UPDATE compliance_requirements SET owner_team_id=%s, evidence_links=%s, status=%s, due_date=%s, note=%s,
                      updated_at=now()
               WHERE region_id=(SELECT id FROM regions WHERE code=%s) AND requirement_code=%s""",
            (team_id(conn, body.get("owner")), Jsonb(evidence), status, due, body.get("note"), cc, mandate_key),
        )
        if not cur.rowcount:
            raise HTTPException(404, "unknown requirement")
        conn.commit()
    return {"ok": True}


# ====================================================================== impact view
@router.get("/impact")
def impact(segment: str | None = None, cc: CountryParam = None) -> dict:
    """Category x topic heatmap; segment (regtrack/segments.py) narrows the regulations, columns and standards.
    The workflow counts are the country's pipeline and stay unfiltered."""
    cc = resolve_country(cc)
    region = country.region_sql("x", cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        scope, usage = segment_filter(cc, segment) or (vocab["scope"], "")
        cats = [c for c in vocab["categories"] if c in scope]
        regs = regulations(conn, cc=cc, segment=segment)
        n_regs = len(regulations(conn, cc=cc)) if segment else len(regs)
        stds = _rows(
            conn,
            f"""SELECT s AS name, count(*) AS n FROM {S.mandates(cc)} m, unnest(m.standard_refs) s
                              WHERE m.valid_to IS NULL AND NOT m.is_draft AND m.vehicle_categories && %s
                              {usage.replace("d.usage", "m.usage")}
                              GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5""",
            (scope,),
        )
        owners = conn.execute(
            f"SELECT count(DISTINCT owner_team_id) AS n FROM compliance_requirements x "
            f"WHERE owner_team_id IS NOT NULL AND {region}"
        ).fetchone()["n"]
        wf = conn.execute(
            f"""SELECT
              (SELECT count(*) FROM regulation_changes x WHERE detected_at > now() - interval '30 days' AND {region}) AS detected,
              (SELECT count(*) FROM documents x WHERE stage NOT IN ('downloaded','text') AND {region}) AS classified,
              (SELECT count(*) FROM documents x WHERE {region}) AS files,
              (SELECT count(*) FROM regulations x WHERE (workflow_status IS NOT NULL OR impact_basis = 'team'
                 OR owner_team_id IS NOT NULL OR review_note IS NOT NULL) AND {region}) AS assessed,
              (SELECT count(*) FROM compliance_requirements x WHERE owner_team_id IS NOT NULL AND {region}) AS mapped,
              (SELECT count(*) FROM {S.mandates(cc)} m WHERE valid_to IS NULL AND NOT is_draft
                 AND vehicle_categories && %s) AS obligations,
              (SELECT count(*) FROM regulation_changes x WHERE review_status='reviewed' AND {region}) AS closed,
              (SELECT count(*) FROM regulation_changes x WHERE {region}) AS changes""",
            (vocab["scope"],),
        ).fetchone()
    dom: dict[str, int] = {}
    for r in regs:
        for d in r["domains"] or []:
            dom[d] = dom.get(d, 0) + (2 if r["impact"] == "High" else 1)
    top = [d for d, _ in sorted(dom.items(), key=lambda kv: -kv[1])[:5]]
    counts = {
        d: {
            c: sum(
                (2 if r["impact"] == "High" else 1)
                for r in regs
                if d in (r["domains"] or []) and (c in r["categories"] or "ALL" in (r["vehicle_categories"] or []))
            )
            for c in cats
        }
        for d in top
    }
    peak = max([v for row in counts.values() for v in row.values()] or [1]) or 1
    score = {
        d: {c: max(1, min(5, 1 + round(4 * v / peak))) if v else 1 for c, v in row.items()} for d, row in counts.items()
    }
    cells = [
        {
            "domain": vocab["domain_label"].get(d, d),
            "code": d,
            "scores": [score[d][c] for c in cats],
            "counts": [counts[d][c] for c in cats],
        }
        for d in top
    ]
    critical = sum(1 for d in top if max(score[d].values()) >= 4)
    workflow = [
        {
            "step": "Detect",
            "text": "New or changed documents found by source monitoring (last 30 days)",
            "n": wf["detected"],
            "of": None,
        },
        {
            "step": "Classify",
            "text": "Files with identity, category and topic read from content",
            "n": wf["classified"],
            "of": wf["files"],
        },
        {
            "step": "Assess",
            "text": "In-scope regulations with a review decision by the team",
            "n": wf["assessed"],
            "of": n_regs,
        },
        {
            "step": "Map",
            "text": "Obligations in force with an owner in the Compliance Matrix",
            "n": wf["mapped"],
            "of": wf["obligations"],
        },
        {"step": "Close", "text": "Detected changes marked as reviewed", "n": wf["closed"], "of": wf["changes"]},
    ]
    return {
        "categories": cats,
        "category_labels": [vocab["cat_label"].get(c, c) for c in cats],
        "cells": cells,
        "top_standards": stds,
        "workflow": workflow,
        "kpis": {
            "critical": critical,
            "top1": {
                "name": vocab["domain_label"].get(top[0], top[0]) if top else "—",
                "n": sum(1 for r in regs if top and top[0] in (r["domains"] or [])),
            },
            "top2": {
                "name": vocab["domain_label"].get(top[1], top[1]) if len(top) > 1 else "—",
                "n": sum(1 for r in regs if len(top) > 1 and top[1] in (r["domains"] or [])),
            },
            "owners": owners,
        },
    }


@router.get("/impact/cell")
def impact_cell(category: str, domain: str, segment: str | None = None, cc: CountryParam = None) -> dict:
    """The regulations behind one heatmap cell, within the segment if one is selected (same count as the cell)."""
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        if segment:
            regs = [
                r
                for r in regulations(conn, cc=cc, segment=segment)
                if category in r["categories"] or "ALL" in (r["vehicle_categories"] or [])
            ]
        else:
            regs = regulations(conn, category, cc=cc)
        regs = [r for r in regs if domain in (r["domains"] or [])]
    regs.sort(
        key=lambda r: (
            {"High": 0, "Medium": 1, "Low": 2}[r["impact"]],
            -(r["effective"] or date(1900, 1, 1)).toordinal(),
        )
    )
    return {
        "category": category,
        "domain": vocab["domain_label"].get(domain, domain),
        "count": len(regs),
        "rows": [_reg_out(r) for r in regs[:6]],
    }


# ====================================================================== ask regulatory AI
@router.get("/ask/status")
def ask_status(recheck: bool = False) -> dict:
    """Whether the AI model answers now (recheck: ask it again instead of the 2-minute cached answer); the chat
    polls this while the model is offline, so written answers come back without a page reload."""
    from regtrack import llm

    online = llm.reachable(force=recheck)[0]
    return {"ai_online": online, "model": get_settings().llm_model if online else None, "checked_at": datetime.now()}


@router.get("/ask/context")
def ask_context(cc: CountryParam = None) -> dict:
    """Suggested questions built from the current data, and the sources the assistant searches."""
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        regs = regulations(conn, cc=cc)
        sources = _rows(
            conn,
            f"""SELECT s.code, s.name, s.last_run_at, s.last_status,
                   (SELECT count(DISTINCT d.id) FROM raw_ingestion_records f JOIN document_parts p ON p.document_id=f.document_id
                      JOIN {S.docs(cc, True)} d ON d.id=p.regulation_id WHERE f.source_id=s.id AND d.vehicle_categories && %s)
                     AS documents
                   FROM {S.sources(cc)} s ORDER BY s.id""",
            (vocab["scope"],),
        )
        chunks = conn.execute(
            f"SELECT count(*) AS n FROM document_chunks c WHERE in_scope AND NOT is_boilerplate "
            f"AND {country.region_sql('c', cc)}"
        ).fetchone()["n"]
    suggest: list[str] = []
    used: set[str] = set()
    for c in vocab["categories"]:  # most-regulated topic per category (type approval is everywhere, so skipped);
        dom: dict[str, int] = {}  # each category gets a different topic, so the suggestions cover more ground
        for r in regs:
            if c in r["categories"]:
                for d in r["domains"] or []:
                    if d != "type_approval":
                        dom[d] = dom.get(d, 0) + 1
        fresh = {d: n for d, n in dom.items() if d not in used} or dom
        if fresh:
            top = max(fresh, key=fresh.get)
            used.add(top)
            suggest.append(f"Which rules on {vocab['domain_label'].get(top, top)} apply to {c}?")
    latest = sorted(
        [r for r in regs if r["impact"] == "High" and r["doc_date"]], key=lambda r: r["doc_date"], reverse=True
    )[:2]
    suggest += [f"Summarize {r['canonical_id']}: {r['name'][:60]}" for r in latest]
    from regtrack import llm

    online = llm.reachable()[0]  # cached 2 minutes: writes answers (online) or lists the matching clauses (offline)
    return {
        "suggestions": suggest[:6],
        "sources": [x for x in sources if x["documents"]],
        "chunks": chunks,
        "ai_online": online,
        "model": get_settings().llm_model if online else None,
        # the message box's focus choices: a vehicle category, a topic
        "categories": [{"code": c, "label": vocab["cat_label"].get(c, c)} for c in vocab["categories"]],
        "domains": sorted(
            ({"code": k, "label": v} for k, v in vocab["domain_label"].items()), key=lambda d: d["label"]
        ),
    }


@router.post("/ask")
def ask(body: dict = Body(...)) -> dict:
    """Answer from the best-matching clauses (Qwen when connected); the exchange is kept in the assistant history."""
    from regtrack.assistant import record_exchange

    q = (body.get("question") or "").strip()
    if not q:
        raise HTTPException(400, "empty question")
    cc = resolve_country(body.get("country"))
    cid = body.get("conversation_id")
    started = time.monotonic()
    with connect() as conn:
        if cid and body.get("replace_last"):  # regenerate / edit: the last exchange is replaced, not repeated
            _drop_last_exchange(conn, cid)
        earlier = _last_exchange(conn, cid) if cid else None
        focus = {k: body.get(k) or None for k in ("category", "domain", "regulation")}
        out, hits = _answer(conn, q, cc, focus=focus, earlier=earlier)
        out["conversation_id"] = record_exchange(conn, q, out["answer"], hits, cid)
        out["message_id"] = conn.execute(
            "SELECT max(id) AS id FROM assistant_messages WHERE conversation_id=%s AND role='assistant'",
            (out["conversation_id"],),
        ).fetchone()["id"]
        conn.commit()
    out["seconds"] = round(time.monotonic() - started, 1)
    return out


def _last_exchange(conn, cid: int) -> dict | None:
    """The conversation's previous question and answer: a follow-up ('and from when?') is read with them."""
    rows = conn.execute(
        "SELECT role, content FROM assistant_messages WHERE conversation_id=%s AND role IN ('user','assistant') "
        "ORDER BY id DESC LIMIT 2",
        (cid,),
    ).fetchall()
    by = {r["role"]: r["content"] for r in rows}
    return {"question": by["user"], "answer": by.get("assistant", "")} if "user" in by else None


def _drop_last_exchange(conn, cid: int) -> None:
    last = conn.execute(
        "SELECT id FROM assistant_messages WHERE conversation_id=%s AND role='user' ORDER BY id DESC LIMIT 1", (cid,)
    ).fetchone()
    if last:  # the question and the answer after it (citations cascade)
        conn.execute("DELETE FROM assistant_messages WHERE conversation_id=%s AND id >= %s", (cid, last["id"]))


@router.post("/ask/messages/{message_id}/feedback")
def ask_feedback(message_id: int, body: dict = Body(...)) -> dict:
    """Thumbs up (1) / down (-1) on an answer; 0 takes it back."""
    v = body.get("value")
    if v not in (-1, 0, 1):
        raise HTTPException(400, "value: -1, 0 or 1")
    with connect() as conn:
        n = conn.execute(
            "UPDATE assistant_messages SET feedback=%s WHERE id=%s AND role='assistant'", (v or None, message_id)
        ).rowcount
        conn.commit()
    if not n:
        raise HTTPException(404, "unknown answer")
    return {"ok": True, "value": v}


@router.get("/ask/clause/{chunk_id}")
def ask_clause(chunk_id: int) -> dict:
    """A cited clause in full, with the end of the passage before and the start of the one after (a table or a
    sentence is often cut between passages): the chat's source panel."""
    with connect() as conn:
        row = conn.execute(
            """SELECT c.id, c.content, c.clause_no, c.heading, c.page_from, c.page_to,
                      g.external_code AS canonical_id, g.title, g.published_date, g.effective_date,
                      p.content AS prev, n.content AS next
               FROM document_chunks c JOIN regulations g ON g.id = c.regulation_id
               LEFT JOIN document_chunks p ON p.regulation_id = c.regulation_id AND p.chunk_index = c.chunk_index - 1
                    AND p.document_id IS NOT DISTINCT FROM c.document_id AND NOT p.is_boilerplate
               LEFT JOIN document_chunks n ON n.regulation_id = c.regulation_id AND n.chunk_index = c.chunk_index + 1
                    AND n.document_id IS NOT DISTINCT FROM c.document_id AND NOT n.is_boilerplate
               WHERE c.id=%s""",
            (chunk_id,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "unknown clause")
    r = dict(row)
    r["prev"] = " ".join((r["prev"] or "").split())[-400:]
    r["next"] = " ".join((r["next"] or "").split())[:400]
    return r


@router.get("/ask/conversations/{conversation_id}")
def ask_conversation(conversation_id: int) -> dict:
    from regtrack.assistant import conversation

    with connect() as conn:
        msgs = conversation(conn, conversation_id)
    if not msgs:
        raise HTTPException(404, "unknown conversation")
    return {"conversation_id": conversation_id, "messages": msgs}


# characters given to the model: each passage up to OWN, then, from what is left of TOTAL (8 sources of OWN, the size
# that fits the model's 8k-token context, Thai included), the end of the passage before it (a table's column
# headings, up to BEFORE) and the start of the one after (its next rows, up to AFTER)
OWN, BEFORE, AFTER, TOTAL = 2000, 250, 450, 16000


def _with_neighbours(conn, hits: list[dict]) -> dict[int, str]:
    """Each hit's text with its neighbouring passages of the same document. A table is often cut between passages
    (S.O. 1522(E) 2018: the M1 row in one, the 'nine or more seats' row in the next, the column headings before)."""
    ids = [h["id"] for h in hits]
    near = {
        r["id"]: r
        for r in conn.execute(
            """SELECT h.id, p.content AS prev, n.content AS next FROM document_chunks h
               LEFT JOIN document_chunks p ON p.regulation_id = h.regulation_id AND p.chunk_index = h.chunk_index - 1
                    AND p.document_id IS NOT DISTINCT FROM h.document_id AND NOT p.is_boilerplate AND p.id <> ALL(%s)
               LEFT JOIN document_chunks n ON n.regulation_id = h.regulation_id AND n.chunk_index = h.chunk_index + 1
                    AND n.document_id IS NOT DISTINCT FROM h.document_id AND NOT n.is_boilerplate AND n.id <> ALL(%s)
               WHERE h.id = ANY(%s)""",
            (ids, ids, ids),
        )
    }
    out = {h["id"]: (h["content"] or "")[:OWN] for h in hits}
    left = TOTAL - sum(len(t) for t in out.values())
    for h in hits:  # best sources first
        r = near.get(h["id"]) or {}
        prev = " ".join((r.get("prev") or "").split())[-min(BEFORE, max(left, 0)) :] if left > 0 else ""
        left -= len(prev)
        nxt = " ".join((r.get("next") or "").split())[: min(AFTER, max(left, 0))] if left > 0 else ""
        left -= len(nxt)
        out[h["id"]] = (f"…{prev} " if prev else "") + out[h["id"]] + (f" {nxt}…" if nxt else "")
    return out


# a question that only makes sense after the previous one ("and from when?", "what about M1?")
FOLLOW_UP = re.compile(
    r"^(and|also|but|so|what about|how about|then|when|from when|since when|does it|do they|is it|are they|"
    r"which of|those|these|it|they|same)\b",
    re.I,
)


def _search_text(q: str, earlier: dict | None) -> str:
    """What is searched: a follow-up together with the question it follows."""
    if earlier and (len(q.split()) <= 5 or FOLLOW_UP.match(q)):
        return f"{earlier['question']} {q}"
    return q


def _follow_ups(q: str, sources: list[dict], cat: str | None, vocab: dict) -> list[str]:
    """Next questions worth asking about what was found (shown under the answer)."""
    ids = list(dict.fromkeys(s["canonical_id"] for s in sources))
    out = []
    if ids:
        out.append(f"What are the key requirements of {ids[0]}?")
        out.append(f"From when is {ids[0]} mandatory, and for which vehicle categories?")
    if len(ids) > 1:
        out.append(f"How does {ids[1]} relate to {ids[0]}?")
    other = next((c for c in vocab["categories"] if c != cat), None)
    if cat and other:
        out.append(f"Does the same apply to {other}?")
    return [x for x in out if x.lower() != q.lower()][:3]


def _answer(conn, q: str, cc: str, focus: dict | None = None, earlier: dict | None = None) -> tuple[dict, list[dict]]:
    from pydantic import BaseModel

    from regtrack import llm
    from regtrack.pipeline.search import search as chunk_search

    vocab = load_vocab(conn, cc)
    focus = focus or {}
    text_q = _search_text(q, earlier)
    cat = focus.get("category") if focus.get("category") in vocab["scope"] else None
    cat = cat or next((c for c in vocab["categories"] if c.lower() in text_q.lower().split() or c in text_q), None)
    extra, in_scope = view_sql("g"), None
    dom = (focus.get("domain") or "").lower()
    if dom in vocab["domain_label"] and re.fullmatch(r"[a-z0-9_]+", dom):  # a known code, safe in the SQL text
        extra += (
            " AND EXISTS (SELECT 1 FROM regulation_domains rd JOIN domains dm ON dm.id = rd.domain_id "
            f"WHERE rd.regulation_id = g.id AND lower(dm.code) = '{dom}')"
        )
    if focus.get("regulation"):
        reg = conn.execute(
            f"SELECT id FROM regulations g WHERE external_code=%s AND {country.region_sql('g', cc)}",
            (focus["regulation"],),
        ).fetchone()
        if reg:  # only that regulation
            extra += f" AND g.id = {int(reg['id'])}"
    hits = chunk_search(conn, text_q, cat, in_scope, None, None, 8, cc=cc, hybrid=True, extra=extra)["results"]
    sources = [
        {
            "chunk_id": h["id"],
            "canonical_id": h["canonical_id"],
            "clause": h["clause_no"],
            "pages": f"{h['page_from']}-{h['page_to']}",
            "title": h["official_title"] or h["subject"],
            "snippet": " ".join((h["content"] or "").split())[:300],
        }
        for h in hits
    ]
    ok, _ = llm.reachable()
    if ok and hits:

        class Answer(BaseModel):
            answer: str

        def facts(h: dict) -> str:
            """What the database knows about the source beyond the clause: its title and the dates it was published
            and became mandatory (a Thai TIS clause never says from when the standard is enforced)."""
            parts = [h.get("official_title") or h.get("subject")]
            if h.get("doc_date"):
                parts.append(f"published {h['doc_date']}")
            if h.get("effective_date"):
                parts.append(f"in force / mandatory from {h['effective_date']}")
            return " | ".join(str(p) for p in parts if p)

        text = _with_neighbours(conn, hits)
        ctx = "\n\n".join(
            f"[{i + 1}] {h['canonical_id']} ({facts(h)}) clause {h['clause_no']}: {text[h['id']]}"
            for i, h in enumerate(hits)
        )
        before = (
            f"Earlier in this conversation: Q: {earlier['question']}\nA (shortened): {earlier['answer'][:600]}\n\n"
            if earlier
            else ""
        )
        try:
            a = llm.structured(
                Answer,
                f"Answer questions about {vocab['name']} vehicle regulations using only the numbered sources. "
                "Cite sources as [n]. Say so if the sources do not answer the question. Start with a direct answer "
                "in one or two sentences, then the details as short bullet points; use **bold** for key dates, "
                "limits and vehicle categories.",
                f"{before}Question: {q}\n\nSources:\n{ctx}",
                timeout=180,
            )
            return {
                "mode": "qwen",
                "answer": a.answer,
                "sources": sources,
                "follow_ups": _follow_ups(q, sources, cat, vocab),
            }, hits
        except Exception as e:  # noqa: BLE001
            reason = "failed"
            note = (
                f"The AI model did not answer ({type(e).__name__}), so this answer was put together by clause search: "
                "the clauses that best match your question, quoted from the regulations. Try Regenerate in a moment."
            )
    else:
        reason = "offline" if not ok else "no_match"
        note = (
            "The AI model is offline, so this answer was put together by clause search: the clauses that best match "
            "your question, quoted from the regulations, each with its source. Nothing is lost: when the AI is back, "
            "Regenerate gives a written answer from the same sources."
            if not ok
            else "No indexed clause matches this question, so there is nothing to answer from. Try other words, "
            "or clear the focus."
        )
    if not hits:
        return {
            "mode": "search",
            "answer": "No matching clauses found in the indexed regulations.",
            "sources": [],
            "note": note,
            "reason": reason,
        }, hits
    lines = [f"Found {len(hits)} matching clause(s) in {len({h['canonical_id'] for h in hits})} document(s):", ""]
    for h in hits[:5]:
        lines.append(
            f"• {h['canonical_id']}"
            + (f" clause {h['clause_no']}" if h["clause_no"] else "")
            + f": {' '.join((h['content'] or '').split())[:200]}…"
        )
    return {
        "mode": "search",
        "answer": "\n".join(lines),
        "sources": sources,
        "note": note,
        "reason": reason,
        "follow_ups": _follow_ups(q, sources, cat, vocab),
    }, hits


# ====================================================================== reports
REPORTS = {
    "executive": "Executive Regulatory Summary",
    "compliance_gap": "Compliance Gap Report",
    "change_impact": "Change Impact Report",
}


# generated reports as the report log the page shows (kind = template name, owner = team name)
REPORT_LOG_SQL = """SELECT r.id, rt.name AS kind, r.parameters->>'scope' AS scope, t.name AS owner,
                           (r.parameters->>'rows')::int AS rows, r.generated_at, rg.code AS country
                    FROM reports r JOIN report_templates rt ON rt.id=r.template_id JOIN teams t ON t.id=r.owner_team_id
                    LEFT JOIN regions rg ON rg.id=r.scope_region_id"""


@router.get("/reports")
def reports(segment: str | None = None, cc: CountryParam = None) -> dict:
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        scope, usage = segment_filter(cc, segment) or (vocab["scope"], "")
        # the selected country's reports only (each report records its scope_region_id)
        recent = _rows(conn, REPORT_LOG_SQL + " WHERE rg.code = %s ORDER BY r.generated_at DESC LIMIT 20", (cc,))
        month = conn.execute(
            "SELECT count(*) AS n FROM reports r JOIN regions rg ON rg.id = r.scope_region_id "
            "WHERE rg.code = %s AND r.generated_at > date_trunc('month', now())",
            (cc,),
        ).fetchone()["n"]
        awaiting = conn.execute(
            f"""SELECT count(*) AS n FROM {S.changes(cc)} e JOIN {S.docs(cc, True)} d ON d.id=e.document_id
                                   WHERE e.review_status<>'confirmed' AND d.doc_class <> 'OFF_TOPIC'
                                     AND d.vehicle_categories && %s {usage}""",
            (scope,),
        ).fetchone()["n"]
        last = conn.execute(
            "SELECT max(r.generated_at) AS t FROM reports r JOIN regions rg ON rg.id = r.scope_region_id "
            "WHERE rg.code = %s",
            (cc,),
        ).fetchone()["t"]
    return {
        "kpis": {
            "generated_month": month,
            "last_generated": last,
            "awaiting_review": awaiting,
            "templates": len(REPORTS),
        },
        "scope": segments.label(segment) if segment else ", ".join(vocab["categories"]),
        "templates": [{"kind": k, "name": v} for k, v in REPORTS.items()],
        "recent": recent,
    }


def _html(title: str, intro: str, sections: list[tuple[str, list[str], list[list]]]) -> str:
    out = [
        f"<!doctype html><meta charset='utf-8'><title>{html.escape(title)}</title><style>body{{font-family:Segoe UI,Arial;"
        f"margin:32px;color:#172033}}h1{{font-size:22px}}h2{{font-size:15px;margin-top:26px}}table{{border-collapse:collapse;"
        f"width:100%;font-size:12px}}th,td{{border-bottom:1px solid #e3e8f0;padding:6px 8px;text-align:left}}"
        f"th{{background:#fafbfd;color:#6f7b8e;text-transform:uppercase;font-size:10px}}</style>",
        f"<h1>{html.escape(title)}</h1><p>{html.escape(intro)}</p>",
    ]
    for h, head, rows in sections:
        out.append(
            f"<h2>{html.escape(h)}</h2><table><tr>" + "".join(f"<th>{html.escape(x)}</th>" for x in head) + "</tr>"
        )
        for r in rows:
            out.append(
                "<tr>" + "".join(f"<td>{html.escape(str(x if x is not None else ''))}</td>" for x in r) + "</tr>"
            )
        out.append("</table>")
    return "".join(out)


@router.get("/reports/{kind}")
def generate_report(
    kind: str, fmt: str = "html", owner: str = "Regulatory Affairs", segment: str | None = None, cc: CountryParam = None
) -> Response:
    """One report as HTML or CSV, logged in reports; segment (regtrack/segments.py) narrows every section."""
    if kind not in REPORTS:
        raise HTTPException(404, "unknown report")
    cc = resolve_country(cc)
    segment = (segment or "").strip("/") or None
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        seg_codes = (segment_filter(cc, segment) or (vocab["scope"], ""))[0]
    cats = [c for c in vocab["categories"] if c in seg_codes]
    scope_text = (
        f"segment {segments.label(segment)} ({'/'.join(cats)})" if segment else f"vehicle categories {', '.join(cats)}"
    )
    if view_label():
        scope_text += f", regulations {view_label()}"
    title = REPORTS[kind]
    stamp = datetime.now().strftime("%d %b %Y %H:%M")
    if kind == "executive":
        s = summary(cc=cc, segment=segment)
        ch = change_monitor(30, cc, segment=segment)
        sections = [
            (
                "Key figures",
                ["Measure", "Value"],
                [
                    [
                        f"Regulations tracked ({vocab['name']}, {segments.label(segment) or '/'.join(cats)})",
                        s["kpis"]["tracked"],
                    ],
                    ["Changes in last 30 days", s["kpis"]["changes_30d"]],
                    ["High impact (rule-based)", s["kpis"]["high"]],
                    ["Action required", s["kpis"]["action_required"]],
                ],
            ),
            (
                "Regulations by vehicle category",
                ["Category", "Documents"],
                [[c["name"], c["n"]] for c in s["by_category"]],
            ),
            ("Top topics", ["Topic", "Documents"], [[d["name"], d["n"]] for d in s["top_domains"]]),
            (
                "Latest regulations",
                ["ID", "Regulation", "Date", "Impact", "Status"],
                [[r["canonical_id"], r["name"], r["doc_date"], r["impact"], r["status"]] for r in s["latest"]],
            ),
            (
                "Upcoming implementation dates",
                ["Requirement", "Subject", "Date", "Source"],
                [[d["mandate_key"], d["subject"], d["implementation_date"], d["canonical_id"]] for d in s["deadlines"]],
            ),
            (
                "Changes in the last 30 days",
                ["Detected", "Type", "Document", "Summary"],
                [
                    [e["detected_at"].strftime("%d %b %Y"), e["event_type"], e["canonical_id"], e["summary"]]
                    for e in ch["events"][:30]
                ],
            ),
        ]
        head, rows = sections[3][1], sections[3][2]
    elif kind == "compliance_gap":
        c = compliance(None, segment=segment, cc=cc)
        gaps = [r for r in c["rows"] if r["status"] in ("Open", "In Progress")]
        sections = [
            (
                "Readiness",
                ["Measure", "Value"],
                [
                    ["Requirements", c["kpis"]["requirements"]],
                    ["Compliant %", c["kpis"]["compliant_pct"]],
                    ["In progress %", c["kpis"]["in_progress_pct"]],
                    ["Open %", c["kpis"]["open_pct"]],
                    ["Due within 90 days", c["kpis"]["due_90"]],
                ],
            ),
            (
                "Open requirements",
                ["Requirement", "Subject", "Standards", "Categories", "Owner", "Evidence", "Status", "Due"],
                [
                    [
                        r["legal_basis"],
                        r["subject"],
                        ", ".join(r["standard_refs"] or []),
                        ", ".join(r["categories"]),
                        r["owner"],
                        r["evidence"],
                        r["status"],
                        r["due_date"],
                    ]
                    for r in gaps
                ],
            ),
        ]
        head, rows = sections[1][1], sections[1][2]
    else:
        ch = change_monitor(365, cc, segment=segment)
        sections = [
            ("Changes by type", ["Type", "Count"], [[t, n] for t, n in ch["by_type"]]),
            (
                "Change events",
                ["Detected", "Type", "Document", "Impact", "Reviewed", "Summary"],
                [
                    [
                        e["detected_at"].strftime("%d %b %Y"),
                        e["event_type"],
                        e["canonical_id"],
                        e["impact"],
                        "yes" if e["review_status"] == "confirmed" else "no",
                        e["summary"],
                    ]
                    for e in ch["events"]
                ],
            ),
        ]
        head, rows = sections[1][1], sections[1][2]
    with connect() as conn:
        conn.execute(
            """INSERT INTO reports (template_id, scope_region_id, owner_team_id, parameters)
                        VALUES ((SELECT id FROM report_templates WHERE name=%s), (SELECT id FROM regions WHERE code=%s),
                                %s, %s)""",
            (
                title,
                cc,
                team_id(conn, owner) or team_id(conn, _setting(conn, "default_owner", "Regulatory Affairs Team")),
                Jsonb(
                    {
                        "scope": f"{vocab['name']} · " + (segments.label(segment) or "/".join(cats)),
                        "rows": len(rows),
                        **({"segment": segment} if segment else {}),
                    }
                ),
            ),
        )
        conn.commit()
    fname = f"{title.replace(' ', '_')}{'_' + segment.replace('/', '-') if segment else ''}_{date.today().isoformat()}"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(head)
        w.writerows(rows)
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'},
        )
    body = _html(
        title,
        f"RegTrack · {vocab['name']}, {scope_text} · generated {stamp}. Impact is rule-based until the AI pass runs.",
        sections,
    )
    return Response(
        body, media_type="text/html", headers={"Content-Disposition": f'attachment; filename="{fname}.html"'}
    )


# ====================================================================== alerts
# Rules live in alert_rules; the pipeline stores each match once in alert_events (regtrack/pipeline/alerts.py) and
# closes it when the change is reviewed or the date has passed. The page shows the open ones.
RULE_SQL = """SELECT r.id, r.name,
                     coalesce(vc.code, 'All categories') AS scope, r.condition->>'type' AS condition,
                     coalesce(r.condition->>'param', lower(dm.code)) AS param, r.condition->>'segment' AS segment,
                     r.is_enabled AS enabled, r.created_at,
                     (SELECT count(*) FROM alert_events a WHERE a.rule_id=r.id AND NOT a.is_resolved) AS matches
              FROM alert_rules r LEFT JOIN vehicle_categories vc ON vc.id=r.scope_vehicle_category_id
              LEFT JOIN domains dm ON dm.id=r.scope_domain_id
              WHERE r.scope_region_id IS NULL OR r.scope_region_id=(SELECT id FROM regions WHERE code=%s)
              ORDER BY r.id"""


def _notifications(conn, cc: str) -> list[dict]:
    rows = _rows(
        conn,
        """SELECT r.name, r.condition, e.detected_at, e.summary, g.external_code AS canonical_id,
                                 v.implementation_date, v.is_draft, v.subject AS v_subject, c.requirement_code
                          FROM alert_events a JOIN alert_rules r ON r.id=a.rule_id
                          LEFT JOIN regulations g ON g.id=a.regulation_id
                          LEFT JOIN regulation_changes e ON e.id=a.regulation_change_id
                          LEFT JOIN requirement_versions v ON v.id=a.requirement_version_id
                          LEFT JOIN compliance_requirements c ON c.id=v.requirement_id
                          WHERE NOT a.is_resolved AND r.is_enabled
                            AND (r.scope_region_id IS NULL OR r.scope_region_id=(SELECT id FROM regions WHERE code=%s))"""
        + view_sql("g", keep_null=True),
        (cc,),
    )
    out = []
    for n in rows:
        if n["implementation_date"]:
            days = int((n["condition"] or {}).get("param") or 60)
            out.append(
                {
                    "when": n["implementation_date"].isoformat(),
                    "title": f"{'Proposed' if n['is_draft'] else 'Implementation'} date within {days} days",
                    "text": f"{n['requirement_code']}: {n['v_subject'] or ''}"[:200],
                    "canonical_id": n["canonical_id"],
                }
            )
        else:
            out.append(
                {
                    "when": n["detected_at"].strftime("%Y-%m-%d %H:%M") if n["detected_at"] else "",
                    "title": n["name"],
                    "text": (n["summary"] or n["canonical_id"] or "")[:200],
                    "canonical_id": n["canonical_id"],
                }
            )
    return out


@router.get("/alerts")
def alerts(cc: CountryParam = None) -> dict:
    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        rules = _rows(conn, RULE_SQL, (cc,))
        for r in rules:
            r["matches"] = r["matches"] if r["enabled"] else 0
            if r["segment"]:
                r["scope"] = segments.label(r["segment"])
        notes = _notifications(conn, cc)
        due60 = conn.execute(
            f"""SELECT count(*) AS n FROM {S.mandates(cc)} m WHERE valid_to IS NULL AND vehicle_categories && %s
                                AND implementation_date BETWEEN current_date AND current_date + 60""",
            (vocab["scope"],),
        ).fetchone()["n"]
        resolved = conn.execute(f"""SELECT count(*) AS n FROM regulation_changes x WHERE review_status='reviewed'
                                   AND reviewed_at > date_trunc('month', now()) AND {country.region_sql("x", cc)}""").fetchone()[
            "n"
        ]
    seen, uniq = set(), []
    for n in sorted(notes, key=lambda x: x["when"], reverse=True):
        k = (n["title"], n["canonical_id"], n["when"])
        if k not in seen:
            seen.add(k)
            uniq.append(n)
    return {
        "kpis": {
            "active": sum(1 for r in rules if r["enabled"]),
            "action": len(uniq),
            "due_soon": due60,
            "resolved": resolved,
        },
        "rules": rules,
        "notifications": uniq[:50],
        "conditions": [
            "high_impact",
            "new_document",
            "draft_published",
            "draft_finalised",
            "date_changed",
            "due_within",
            "domain",
        ],
        "domains": [{"code": k, "label": v} for k, v in vocab["domain_label"].items()],
    }


def _refresh_alerts(conn) -> None:
    """A new or re-enabled rule shows its matches at once, not only after the next pipeline run."""
    from regtrack.pipeline.alerts import run

    run(conn)


@router.post("/alerts")
def add_alert(body: dict = Body(...)) -> dict:
    cond = body.get("condition") or "new_document"
    param = body.get("param")
    cc = resolve_country(body.get("country"))
    segment = (body.get("segment") or "").strip("/") or None
    scope = body.get("scope")
    if segment:  # the segment's codes (and usage) scope the rule; a one-code segment also fills the category column
        codes = segment_filter(cc, segment)[0][:-1]
        scope = codes[0] if len(codes) == 1 else None
    with connect() as conn:
        r = conn.execute(
            """INSERT INTO alert_rules (name, scope_region_id, scope_domain_id, scope_vehicle_category_id, condition,
                                        notify_team_id)
               VALUES (%s, (SELECT id FROM regions WHERE code=%s),
                       (SELECT id FROM domains WHERE %s = 'domain' AND code = upper(%s)),
                       (SELECT id FROM vehicle_categories WHERE region_id=(SELECT id FROM regions WHERE code=%s) AND code=%s),
                       %s, (SELECT id FROM teams WHERE code='REG_AFFAIRS'))
               RETURNING id""",
            (
                body.get("name") or "New regulatory watch",
                cc,
                cond,
                param,
                cc,
                scope,
                Jsonb(
                    {
                        "type": cond,
                        **({"param": str(param)} if param and cond != "domain" else {}),
                        **({"segment": segment} if segment else {}),
                    }
                ),
            ),
        ).fetchone()
        _refresh_alerts(conn)
        conn.commit()
    return {"id": r["id"]}


@router.patch("/alerts/{rule_id}")
def toggle_alert(rule_id: int, body: dict = Body(...)) -> dict:
    with connect() as conn:
        conn.execute("UPDATE alert_rules SET is_enabled=%s WHERE id=%s", (bool(body.get("enabled")), rule_id))
        _refresh_alerts(conn)
        conn.commit()
    return {"ok": True}


@router.delete("/alerts/{rule_id}")
def delete_alert(rule_id: int) -> dict:
    with connect() as conn:
        conn.execute("DELETE FROM alert_rules WHERE id=%s", (rule_id,))  # its alert events go with it
        conn.commit()
    return {"ok": True}


# ====================================================================== admin & sources
_sync_lock = threading.Lock()
_sync_state: dict = {"running": None, "step": None, "done": 0, "total": 0, "last": None}


@router.get("/admin")
def admin(cc: CountryParam = None) -> dict:
    cc = resolve_country(cc)
    with connect() as conn:
        sources = _rows(
            conn,
            f"""SELECT s.code, s.name, s.base_url, s.schedule_hours, s.last_run_at, s.last_status,
                   (SELECT count(*) FROM raw_ingestion_records f WHERE f.source_id=s.id) AS sightings,
                   (SELECT x.config FROM sources x WHERE x.id=s.id) AS config,
                   (SELECT x.sync_frequency_minutes FROM sources x WHERE x.id=s.id) AS frequency_minutes
                   FROM {S.sources(cc)} s ORDER BY s.id""",
        )
        runs = _rows(
            conn,
            f"""SELECT r.id, s.code, r.started_at, r.finished_at, r.status, r.stats FROM {S.runs(cc)} r
                              JOIN sources s ON s.id=r.source_id ORDER BY r.id DESC LIMIT 15""",
        )
        tot = conn.execute(f"""SELECT count(*) AS n, count(*) FILTER (WHERE status IN ('ok','partial')) AS good,
                              count(*) FILTER (WHERE status='partial') AS partial
                              FROM {S.runs(cc)} r WHERE started_at > now() - interval '30 days'""").fetchone()
        warnings = conn.execute(f"""SELECT count(*) AS n FROM quality_flags q WHERE resolved_at IS NULL
                                   AND rule IN ('low_ocr_confidence','schema_violation','identity_not_found')
                                   AND ((q.entity='regulation' AND q.entity_id IN (SELECT id FROM regulations x
                                                                                   WHERE {country.region_sql("x", cc)}))
                                     OR (q.entity='document' AND q.entity_id IN (SELECT id FROM documents x
                                                                                 WHERE {country.region_sql("x", cc)})))""").fetchone()[
            "n"
        ]
        settings = S.settings(conn)
    from regtrack.scheduler import crawlers

    mods = crawlers(cc)

    now = datetime.now().astimezone()
    live = [s for s in sources if s["code"] != "LOCAL_SEED"]
    last = max((s["last_run_at"] for s in live if s["last_run_at"]), default=None)
    for s in sources:
        s["crawler"] = s["code"] in mods
        # registered but not collected automatically: listed as a reference site, with the reason
        s["reference_reason"] = (
            None if s["crawler"] or s["code"] == "LOCAL_SEED" else REFERENCE_REASON.get(s["code"], REFERENCE_DEFAULT)
        )
        # when it is collected (Admin › Scraping schedule, regtrack/schedule.py)
        sch = schedule.of(s.pop("config"), s.pop("frequency_minutes")) if s["crawler"] else None
        s["schedule"] = sch
        s["schedule_label"] = schedule.label(sch) if sch else None
        s["next_due"] = schedule.next_run(sch, s["last_run_at"], now) if sch else None
        period = schedule.minutes(sch) if sch else 0
        s["overdue"] = bool(
            period and (s["last_run_at"] is None or now - s["last_run_at"] > timedelta(minutes=period + 30))
        )
    for r in runs:
        st = r["stats"] or {}
        r["documents"] = st.get("seen", st.get("files", 0))
        r["changes"] = st.get("new_files", st.get("file_object_new", 0))
    return {
        "kpis": {
            "connected": sum(1 for s in sources if s["crawler"] and s["last_status"] in ("ok", "partial")),
            "sources": sum(1 for s in sources if s["crawler"]),
            "reference": sum(1 for s in sources if s["reference_reason"]),
            "success_pct": round(100 * tot["good"] / tot["n"], 1) if tot["n"] else None,
            "warnings": warnings,
            "partial_runs": tot["partial"],
            "last_sync_min": int((now - last).total_seconds() // 60) if last else None,
        },
        "sources": sources,
        "runs": runs,
        "settings": {
            k: v for k, v in settings.items() if not k.startswith("scheduler_heartbeat") and k != "v4b_switch_verified"
        },
        "sync": _sync_state,
        "syncable": ["ALL"] + [s["code"] for s in sources if s["crawler"]],
        "schedule_options": {"hours": list(schedule.HOURS), "weekdays": list(schedule.WEEKDAYS), "timezone": "IST"},
        "scheduler": scheduler_status(settings, cc),
        "impact_rule": IMPACT_RULE,
    }


# why a registered source has no collector (Admin › Regulatory Sources, "Reference sites")
REFERENCE_DEFAULT = "Official reference site; its documents are added through the import folder"
REFERENCE_REASON = {
    "TH_DLT": "Refuses connections from outside Thailand; documents are added through the import folder",
    "TH_GAZETTE": "Protected by a captcha (not bypassed); documents are added through the import folder",
    "ARAI_TAP": "Its documents came with the initial document collection",
}


def scheduler_status(settings: dict, cc: str | None = None) -> dict:
    """Alive if the country's auto-sync wrote its heartbeat within the last two intervals (a loop of an older
    version writes only the shared 'scheduler_heartbeat', used when the country has none yet)."""
    from regtrack.scheduler import HEARTBEAT_MIN

    hb = settings.get(f"scheduler_heartbeat_{cc}") if cc else None
    hb = hb or settings.get("scheduler_heartbeat")
    beat = datetime.fromisoformat(hb) if hb else None
    alive = bool(beat and datetime.now().astimezone() - beat < timedelta(minutes=2 * HEARTBEAT_MIN + 1))
    return {"alive": alive, "heartbeat": beat, "auto_sync": settings.get("auto_sync", "true") != "false"}


@router.put("/settings")
def put_settings(body: dict = Body(...)) -> dict:
    allowed = {"default_owner", "review_sla_days", "auto_sync"}
    with connect() as conn:
        for k, v in body.items():
            if k in allowed:
                S.put_setting(conn, k, str(v))
        conn.commit()
    return {"ok": True}


@router.put("/admin/schedule")
def set_schedule(body: dict = Body(...)) -> dict:
    """Admin › Scraping schedule: when one source (or ALL of the country's collected sources) is collected:
    {source, mode: interval|daily|weekly|manual, hours, time 'HH:MM', weekday}. The scheduler re-reads it within
    2 minutes; manual runs (Sync) are not affected."""
    from regtrack.scheduler import crawlers

    cc = resolve_country(body.get("country"))
    mods = list(crawlers(cc))
    code = body.get("source") or "ALL"
    if code != "ALL" and code not in mods:
        raise HTTPException(400, "not a collected source of this country")
    try:
        sch = schedule.validate(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    codes = mods if code == "ALL" else [code]
    with connect() as conn:
        n = conn.execute(
            """UPDATE sources SET config = coalesce(config, '{}'::jsonb) || jsonb_build_object('schedule', %s::jsonb),
                                  sync_frequency_minutes = %s
               WHERE code = ANY(%s)""",
            (json.dumps(sch), schedule.minutes(sch), codes),
        ).rowcount
        conn.commit()
    return {"updated": n, "schedule": sch, "label": schedule.label(sch)}


@router.post("/admin/sync")
def run_sync(body: dict = Body(default={})) -> dict:
    """Start a crawl + pipeline run in the background (one at a time). source='ALL' crawls every source in turn,
    then processes once; 'step' tells the page which source is being crawled right now."""
    from regtrack.scheduler import crawlers, run_all, run_source

    cc = resolve_country(body.get("country"))
    mods = crawlers(cc)
    code = body.get("source") or "ALL"
    if code != "ALL" and code not in mods:
        raise HTTPException(400, "unknown source")
    if not _sync_lock.acquire(blocking=False):
        return {"started": False, "running": _sync_state["running"]}

    def step(name: str) -> None:
        _sync_state["step"] = name
        if name in mods:
            _sync_state["done"] = list(mods).index(name)

    def work() -> None:
        try:
            _sync_state.update(running=code, step=None, done=0, total=len(mods) if code == "ALL" else 1)
            if code == "ALL":
                res = run_all(step, cc)
            else:
                step(code)
                res = run_source(code, cc=cc)
            errors = res.get("errors") or {}
            _sync_state["last"] = {
                "source": code,
                "finished": datetime.now().isoformat(),
                "errors": errors,
                "ok": [c for c in (res.get("crawl") or {})] if code == "ALL" else [code],
            }
        except Exception as e:  # noqa: BLE001
            _sync_state["last"] = {"source": code, "error": f"{type(e).__name__}: {e}"[:300]}
        finally:
            _sync_state.update(running=None, step=None)
            _sync_lock.release()

    threading.Thread(target=work, daemon=True).start()
    return {"started": True, "source": code}


@router.get("/meta")
def portal_meta(cc: CountryParam = None) -> dict:
    from regtrack.scheduler import crawlers

    cc = resolve_country(cc)
    with connect() as conn:
        vocab = load_vocab(conn, cc)
        s = conn.execute(
            f"""SELECT count(*) FILTER (WHERE last_status IN ('ok','partial')) AS n, count(*) AS total,
                            max(last_run_at) AS last FROM {S.sources(cc)} s WHERE code = ANY(%s)""",
            (list(crawlers(cc)),),
        ).fetchone()
        settings = S.settings(conn)
        teams = _rows(conn, "SELECT id, name FROM teams ORDER BY name")
        # the soonest scheduled collection (sidebar "Next sync"; Admin › Scraping schedule)
        now = datetime.now().astimezone()
        nxt = [
            schedule.next_run(schedule.of(r["config"], r["sync_frequency_minutes"]), r["last_synced_at"], now)
            for r in conn.execute(
                f"SELECT config, sync_frequency_minutes, last_synced_at FROM sources s WHERE s.is_active "
                f"AND {country.region_sql('s', cc)} AND s.code = ANY(%s)",
                (list(crawlers(cc)),),
            ).fetchall()
        ]
        next_sync = min((n for n in nxt if n), default=None)
        # the portal's year selector: years with in-scope regulations, newest first
        years = [
            r["y"]
            for r in conn.execute(
                f"""SELECT DISTINCT extract(year FROM d.doc_date)::int AS y FROM {S.docs(cc)} d
                                                 WHERE d.doc_date IS NOT NULL AND d.doc_class <> 'OFF_TOPIC'
                                                   AND d.vehicle_categories && %s ORDER BY 1 DESC""",
                (vocab["scope"],),
            )
        ]
    return {
        "country": cc,
        "sources": s["n"],
        "sources_total": s["total"],
        "last_sync": s["last"],
        "teams": teams,
        "scheduler": scheduler_status(settings, cc),
        "next_sync": next_sync,
        "categories": [{"code": c, "label": vocab["cat_label"].get(c, c)} for c in vocab["categories"]],
        "segments": segments.tree(cc, vocab["cat_label"]),
        "years": years,
        "statuses": STATUSES,
        "domains": [{"code": k, "label": v} for k, v in vocab["domain_label"].items()],
    }


# ====================================================================== client regulatory register (TH / MY)
REQ_SQL = """SELECT x.id, x.code, x.topic, x.requirement_text, x.applies_to, x.authority, x.source_url, x.source_name,
                    x.client_status, x.caution
             FROM client_requirements x WHERE x.region_id = (SELECT id FROM regions WHERE code = %s) ORDER BY x.code"""
REQ_LINK_SQL = """SELECT l.requirement_id, l.role, g.external_code AS canonical_id, coalesce(g.summary, g.title) AS subject,
                         g.local_class AS doc_class, g.in_scope, g.usage,
                         coalesce((SELECT array_agg(vc.code) FROM regulation_vehicle_categories rv
                                   JOIN vehicle_categories vc ON vc.id = rv.vehicle_category_id
                                   WHERE rv.regulation_id = g.id), '{}') AS codes,
                         (SELECT count(*) FROM requirement_versions v WHERE v.valid_to IS NULL
                            AND (v.source_regulation_id = g.id OR g.id = ANY(v.standard_regulation_ids))) AS mandates
                  FROM client_requirement_regulations l JOIN regulations g ON g.id = l.regulation_id
                  JOIN client_requirements x ON x.id = l.requirement_id
                  WHERE x.region_id = (SELECT id FROM regions WHERE code = %s) AND l.role <> 'rejected'
                  ORDER BY CASE l.role WHEN 'primary' THEN 0 WHEN 'supporting' THEN 1 ELSE 2 END, g.external_code"""


@router.get("/requirements")
def requirements(segment: str | None = None, cc: CountryParam = None) -> dict:
    """The client's regulatory register, each row with the stored regulations that cover it (rules-matched).

    A requirement names its vehicles only in free text (applies_to), so a segment (regtrack/segments.py) works
    through the linked regulations: each row keeps the ones for the segment (or ALL, or naming no category yet) and
    its coverage is recomputed from them; a requirement whose linked regulations are all for other vehicles is left
    out (counted in other_vehicles); one with no linked regulation stays, as a gap."""
    cc = resolve_country(cc)
    try:
        seg = segments.resolve(cc, segment)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    with connect() as conn:
        rows = _rows(conn, REQ_SQL, (cc,))
        links = _rows(
            conn, REQ_LINK_SQL.replace("AND l.role <> 'rejected'", "AND l.role <> 'rejected'" + view_sql("g")), (cc,)
        )

    def fits(link: dict) -> bool:
        codes, usage = set(link["codes"] or []), set(link["usage"] or [])
        return (not codes or bool(codes & {*seg[0], "ALL"})) and (
            not seg[1] or not usage or bool(usage & {seg[1], "all"})
        )

    by_req: dict[int, list[dict]] = {}
    for link in links:
        by_req.setdefault(link.pop("requirement_id"), []).append(link)
    other = 0
    kept = []
    for r in rows:
        regs = by_req.get(r.pop("id"), [])
        if seg and regs:
            regs = [x for x in regs if fits(x)]
            if not regs:
                other += 1
                continue
        for x in regs:
            x.pop("usage")
            x["categories"] = sorted(x.pop("codes") or [])
        r["regulations"] = regs
        kept.append(r)
    rows = kept
    for r in rows:
        roles = {x["role"] for x in r["regulations"]}
        r["coverage"] = "Covered" if "primary" in roles else "Partial" if roles else "Gap"
        r["mandates"] = sum(x["mandates"] for x in r["regulations"])
    count = {s: sum(1 for r in rows if r["coverage"] == s) for s in ("Covered", "Partial", "Gap")}
    return {
        "kpis": {
            "requirements": len(rows),
            **{k.lower(): v for k, v in count.items()},
            "covered_pct": round(100 * count["Covered"] / (len(rows) or 1)),
            "other_vehicles": other,
        },
        "rows": rows,
    }
