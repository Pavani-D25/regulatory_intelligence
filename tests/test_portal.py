"""Portal API (approved design v2) on DATABASE_URL (on branch v4-schema: regtrack_dev, the v4B tables).
Writes are made on real rows and put back exactly as they were, or on test rows that are removed again."""

from __future__ import annotations

from datetime import date

import pytest

from regtrack.db import Jsonb, is_reachable

pytestmark = [pytest.mark.db, pytest.mark.skipif(not is_reachable()[0], reason="PostgreSQL not reachable")]


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from regtrack.api.app import app

    return TestClient(app)


def test_classify_rules():
    from regtrack.api.portal import classify_row

    vocab = {
        "categories": ["L1", "L2", "M1", "N1"],
        "scope": ["L1", "L2", "M1", "N1", "ALL"],
        "cat_label": {},
        "domain_label": {},
    }
    base = dict(
        nature="technical",
        doc_class="NOTIFICATION_FINAL",
        doc_date=date(2015, 1, 1),
        next_obligation=None,
        reapproval=False,
        last_event_at=None,
        last_event_review=None,
        doc_status="final",
        official_title="T",
        subject=None,
        canonical_id="X",
        vehicle_categories=["M1"],
        issuer="MoRTH",
        domains=["braking"],
    )
    assert classify_row(dict(base), vocab)["impact"] == "Medium"
    assert classify_row(dict(base, nature="administrative", doc_class="NOTIFICATION_FINAL"), vocab)["impact"] == "Low"
    up = classify_row(dict(base, next_obligation=date(2099, 1, 1)), vocab, today=date(2026, 1, 1))
    assert (up["impact"], up["status"]) == ("High", "Action Required")
    assert classify_row(dict(base, doc_class="NOTIFICATION_DRAFT"), vocab)["status"] == "Under Review"
    team = classify_row(
        dict(base, review_status="Tracked", review_impact="Low", next_obligation=date(2099, 1, 1)), vocab
    )
    assert (team["impact"], team["status"], team["impact_basis"]) == ("Low", "Tracked", "team")


def test_views_only_india_scope(client):
    s = client.get("/portal/summary").json()
    assert s["kpis"]["tracked"] > 0 and len(s["trend"]) == 12
    assert [c["code"] for c in s["by_category"]] == ["L1", "L2", "M1", "N1"]
    assert all(c["name"].startswith(c["code"]) for c in s["by_category"])
    regs = client.get("/portal/regulations").json()["rows"]
    assert regs and all(set(r["categories"]) <= {"L1", "L2", "M1", "N1", "ALL"} and r["categories"] for r in regs)
    for path in (
        "/portal/changes",
        "/portal/compliance",
        "/portal/impact",
        "/portal/reports",
        "/portal/alerts",
        "/portal/admin",
    ):
        assert client.get(path).status_code == 200, path
    heat = client.get("/portal/impact").json()
    assert all(1 <= v <= 5 for c in heat["cells"] for v in c["scores"])


def test_drawer_and_review_roundtrip(client):
    from regtrack.db import connect

    cid = client.get("/portal/regulations").json()["rows"][0]["canonical_id"]
    d = client.get(f"/portal/regulations/{cid}/detail").json()
    assert d["summary"] and d["change"] and d["action"]
    cols = "workflow_status, impact_level, impact_basis, owner_team_id, review_note, reviewed_at"
    with connect() as conn:
        saved = conn.execute(f"SELECT id, {cols} FROM regulations WHERE external_code=%s", (cid,)).fetchone()
    try:
        assert (
            client.put(
                f"/portal/regulations/{cid}/review", json={"status": "Tracked", "owner": "pytest", "impact": "Low"}
            ).status_code
            == 200
        )
        d = client.get(f"/portal/regulations/{cid}/detail").json()
        assert (d["status"], d["impact"], d["impact_basis"], d["owner"]) == ("Tracked", "Low", "team", "pytest")
        assert (
            client.put(f"/portal/regulations/{cid}/review", json={"status": "Tracked", "owner": "pytest"}).status_code
            == 200
        )
        assert client.get(f"/portal/regulations/{cid}/detail").json()["impact_basis"] == "rules"  # back to the rule
        assert client.put(f"/portal/regulations/{cid}/review", json={"status": "Bogus"}).status_code == 400
    finally:
        with connect() as conn:
            conn.execute(
                f"UPDATE regulations SET ({cols}) = (%s,%s,%s,%s,%s,%s) WHERE id=%s",
                (*[saved[c.strip()] for c in cols.split(",")], saved["id"]),
            )
            conn.execute("DELETE FROM teams WHERE name='pytest'")
            conn.commit()


def test_compliance_alerts_reports(client):
    from regtrack.db import connect

    rows = client.get("/portal/compliance").json()["rows"]
    assert rows
    key = rows[0]["mandate_key"]
    cols = "owner_team_id, evidence_links, status, due_date, note, updated_at"
    with connect() as conn:
        saved = conn.execute(
            f"SELECT id, {cols} FROM compliance_requirements WHERE requirement_code=%s", (key,)
        ).fetchone()
    try:
        r = client.put(f"/portal/compliance/{key}", json={"owner": "pytest", "status": "Compliant"})
        assert r.status_code == 200
        assert client.get("/portal/compliance").json()["kpis"]["compliant_pct"] > 0
        row = next(r for r in client.get("/portal/compliance").json()["rows"] if r["mandate_key"] == key)
        assert (row["owner"], row["status"]) == ("pytest", "Compliant") and row["updated_at"]
        rid = client.post(
            "/portal/alerts", json={"name": "pytest rule", "condition": "new_document", "scope": "L2"}
        ).json()["id"]
        rule = next(r for r in client.get("/portal/alerts").json()["rules"] if r["id"] == rid)
        assert (rule["scope"], rule["condition"], rule["enabled"]) == ("L2", "new_document", True)
        assert client.patch(f"/portal/alerts/{rid}", json={"enabled": False}).status_code == 200
        assert client.delete(f"/portal/alerts/{rid}").status_code == 200
        rep = client.get("/portal/reports/executive?owner=pytest")
        assert rep.status_code == 200 and "attachment" in rep.headers["content-disposition"]
        assert client.get("/portal/reports/compliance_gap?fmt=csv&owner=pytest").text.startswith("Requirement,")
        recent = client.get("/portal/reports").json()["recent"]
        assert [r["owner"] for r in recent[:2]] == ["pytest", "pytest"] and recent[0]["kind"] == "Compliance Gap Report"
    finally:
        with connect() as conn:
            conn.execute(
                f"UPDATE compliance_requirements SET ({cols}) = (%s,%s,%s,%s,%s,%s) WHERE id=%s",
                (
                    *[
                        Jsonb(saved[c.strip()]) if c.strip() == "evidence_links" else saved[c.strip()]
                        for c in cols.split(",")
                    ],
                    saved["id"],
                ),
            )
            conn.execute("DELETE FROM alert_rules WHERE name='pytest rule'")
            conn.execute("DELETE FROM reports WHERE owner_team_id=(SELECT id FROM teams WHERE name='pytest')")
            conn.execute("DELETE FROM teams WHERE name='pytest'")
            conn.commit()


def test_ask_returns_cited_clauses(client):
    from regtrack.db import connect

    r = client.post("/portal/ask", json={"question": "traction battery safety"}).json()
    assert r["mode"] in ("search", "qwen") and r["sources"]
    assert any(s["canonical_id"].startswith("AIS-") for s in r["sources"])
    # the exchange is kept (v4B assistant tables); a follow-up continues the same conversation
    cid = r["conversation_id"]
    try:
        r2 = client.post("/portal/ask", json={"question": "and for M1?", "conversation_id": cid}).json()
        assert r2["conversation_id"] == cid
        h = client.get(f"/portal/ask/conversations/{cid}").json()["messages"]
        assert [m["role"] for m in h] == ["user", "assistant", "user", "assistant"]
        assert h[0]["content"] == "traction battery safety" and len(h[1]["citations"]) == len(r["sources"])
        assert all(c["canonical_id"] for c in h[1]["citations"])
        assert client.get("/portal/ask/conversations/999999999").status_code == 404
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM assistant_conversations WHERE id=%s", (cid,))  # messages and citations cascade
            conn.commit()


def test_no_static_values(client):
    """Labels, suggestions, sync sources and scheduler state come from the database, not from code."""
    from regtrack.db import connect

    meta = client.get("/portal/meta").json()
    with connect() as conn:
        labels = {
            r["code"]: r["label"]
            for r in conn.execute(
                "SELECT code, label FROM vehicle_categories WHERE region_id=(SELECT id FROM regions WHERE code='IN')"
            )
        }
    assert all(labels[c["code"]].startswith(c["label"].split(" ", 1)[1]) for c in meta["categories"])
    assert {"alive", "heartbeat", "auto_sync"} <= meta["scheduler"].keys()
    ctx = client.get("/portal/ask/context").json()
    assert ctx["suggestions"] and ctx["sources"] and ctx["chunks"] > 0
    adm = client.get("/portal/admin").json()
    assert set(adm["syncable"]) == {"ALL", "MORTH_API", "ARAI_AIS", "EGAZETTE", "INDIACODE"}
    assert "high_impact_rule" not in adm["settings"] and "auto_compliance_task" not in adm["settings"]
    wf = client.get("/portal/impact").json()["workflow"]
    assert [w["step"] for w in wf] == ["Detect", "Classify", "Assess", "Map", "Close"]
    assert "scheduled" not in client.get("/portal/reports").json()["kpis"]


def test_sync_all_runs_every_source_and_survives_a_failure(monkeypatch):
    from regtrack import scheduler

    calls, steps = [], []

    def fake_crawl(code, cc=None):
        calls.append(code)
        if code == "ARAI_AIS":
            raise TimeoutError("site slow")
        return {"status": "ok"}

    monkeypatch.setattr(scheduler, "crawl_source", fake_crawl)
    monkeypatch.setattr(scheduler, "run_pipeline_locked", lambda cc=None: {"stage": "done"})
    res = scheduler.run_all(steps.append)
    assert calls == list(scheduler.CRAWLERS)
    assert steps == list(scheduler.CRAWLERS) + ["pipeline"]
    assert set(res["crawl"]) == set(scheduler.CRAWLERS) - {"ARAI_AIS"}
    assert "ARAI_AIS" in res["errors"] and res["pipeline"] == {"stage": "done"}


def test_sync_endpoint_offers_all(client):
    adm = client.get("/portal/admin").json()
    assert adm["syncable"][0] == "ALL"
    assert client.post("/portal/admin/sync", json={"source": "NOPE"}).status_code == 400


def test_superseded_hidden_unless_asked(client):
    cur = client.get("/portal/regulations").json()
    hist = client.get("/portal/regulations", params={"history": True}).json()
    assert all(r["doc_status"] not in ("superseded", "withdrawn") for r in cur["rows"])
    assert hist["kpis"]["records"] == cur["kpis"]["records"] + cur["kpis"]["superseded"]


def test_motor_vehicle_law_rule():
    from regtrack.pipeline.extract import motor_vehicle_law

    assert motor_vehicle_law("THE MOTOR VEHICLES ACT, 1988", "") == "in_force"
    assert motor_vehicle_law("THE CENTRAL MOTOR VEHICLES RULES, 1989", "") == "in_force"
    assert (
        motor_vehicle_law(
            "THE MOTOR VEHIC ES (AMENDMENT) ACT, 1969", "An Act further to amend the Motor Vehicles Act, 1939."
        )
        == "repealed"
    )
    assert (
        motor_vehicle_law("REGISTERED NO. DL-33004/2000", "An Act further to amend the Motor Vehicles Act, 1988.")
        == "in_force"
    )
    assert (
        motor_vehicle_law("THE CARRIAGE BY ROAD ACT, 2007", "An Act to provide for the regulation of common carriers")
        is None
    )


def test_reference_documents_hidden_unless_asked(client):
    cur = client.get("/portal/regulations").json()
    ref = client.get("/portal/regulations", params={"reference": True}).json()
    assert ref["kpis"]["records"] == cur["kpis"]["records"] + cur["kpis"]["reference"]
    assert all(r["doc_class"] not in ("REPORT", "OTHER", "AIS_FORM_TABLE") for r in cur["rows"])
    # the ARAI index page is reference material, not a regulation
    assert "DOC-47ed5282a0ed3ef6" not in {r["canonical_id"] for r in cur["rows"]}


def test_drafts_are_not_published_standards():
    from regtrack.db import connect

    with connect() as conn:
        bad = conn.execute("""SELECT count(*) AS n FROM regulations d JOIN document_parts p ON p.regulation_id=d.id AND p.is_best_copy
                              JOIN raw_ingestion_records fs ON fs.document_id=p.document_id
                              JOIN sources s ON s.id=fs.source_id AND s.code='ARAI_AIS'
                              WHERE d.local_class='AIS_STANDARD' AND fs.payload->>'code' ILIKE 'Draft%%'""").fetchone()[
            "n"
        ]
    assert bad == 0


def test_workspace_teams_watches_schedules(client, tmp_path, monkeypatch):
    """v4 workspace: teams and users, a watch on a regulation, a report schedule that the scheduler runs."""
    from datetime import datetime, timedelta

    from regtrack.api import workspace as W
    from regtrack.db import connect

    monkeypatch.setattr(W, "REPORT_DIR", tmp_path)
    cid = client.get("/portal/regulations").json()["rows"][0]["canonical_id"]
    tid = client.post("/portal/teams", json={"name": "pytest workspace"}).json()["id"]
    try:
        assert (
            client.post("/portal/teams", json={"name": "pytest workspace"}).json()["id"] == tid
        )  # same name, same team
        uid = client.post(
            "/portal/users", json={"email": "PyTest@Example.com", "name": "Py Test", "team_id": tid}
        ).json()["id"]
        assert client.post("/portal/users", json={"email": "pytest@example.com", "name": "x"}).status_code == 409
        assert client.post("/portal/users", json={"email": "not-an-email", "name": "x"}).status_code == 400
        assert client.patch(f"/portal/users/{uid}", json={"role": "editor", "is_active": False}).status_code == 200
        u = next(x for x in client.get("/portal/team").json()["users"] if x["id"] == uid)
        assert (u["email"], u["role"], u["is_active"], u["team"]) == (
            "pytest@example.com",
            "editor",
            False,
            "pytest workspace",
        )
        assert any(t["id"] == tid for t in client.get("/portal/meta").json()["teams"])
        # watch: one team, once
        wid = client.post("/portal/watches", json={"canonical_id": cid, "team_id": tid}).json()["id"]
        assert client.post("/portal/watches", json={"canonical_id": cid, "team_id": tid}).status_code == 409
        assert client.post("/portal/watches", json={"canonical_id": cid}).status_code == 400
        assert client.post("/portal/watches", json={"canonical_id": "NO-SUCH-ID", "team_id": tid}).status_code == 404
        assert [
            w["team"]
            for w in client.get("/portal/watches", params={"canonical_id": cid}).json()["watches"]
            if w["id"] == wid
        ] == ["pytest workspace"]
        # schedule: due a week later, the scheduler writes the report file, logs it and moves the next date
        sid = client.post(
            "/portal/report-schedules", json={"kind": "compliance_gap", "frequency": "weekly", "team_ids": [tid]}
        ).json()["id"]
        assert (
            client.post(
                "/portal/report-schedules", json={"kind": "compliance_gap", "frequency": "hourly", "team_ids": [tid]}
            ).status_code
            == 400
        )
        # a schedule for one vehicle segment: its report covers only that segment
        seg_id = client.post(
            "/portal/report-schedules",
            json={"kind": "executive", "frequency": "weekly", "team_ids": [tid], "segment": "4W/CV"},
        ).json()["id"]
        assert (
            client.post(
                "/portal/report-schedules",
                json={"kind": "executive", "frequency": "weekly", "team_ids": [tid], "segment": "3W"},
            ).status_code
            == 400
        )
        files = W.run_due_schedules(datetime.now().astimezone() + timedelta(days=8))
        assert len(files) == 2 and all(
            (tmp_path / f).read_text(encoding="utf-8").startswith("<!doctype html>") for f in files
        )
        seg_file = next(f for f in files if "_4W-CV_" in f)
        assert "segment 4W-CV (N1)" in (tmp_path / seg_file).read_text(encoding="utf-8")
        rows = {x["id"]: x for x in client.get("/portal/report-schedules").json()["schedules"]}
        s = rows[sid]
        assert s["teams"] == ["pytest workspace"] and s["last_run_at"] and s["kind"] == "compliance_gap"
        assert (s["scope"], rows[seg_id]["scope"], rows[seg_id]["segment"]) == ("All categories", "4W-CV", "4W/CV")
        assert W.run_due_schedules(datetime.now().astimezone() + timedelta(days=8)) == []  # not due again yet
        assert client.patch(f"/portal/report-schedules/{sid}", json={"is_active": False}).status_code == 200
        assert client.get("/portal/ask/conversations").status_code == 200
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM reports WHERE owner_team_id=%s", (tid,))
            conn.execute("DELETE FROM report_schedules WHERE recipients->'teams' @> to_jsonb(%s::int)", (tid,))
            conn.execute("DELETE FROM regulation_watches WHERE watcher_team_id=%s", (tid,))
            conn.execute("DELETE FROM users WHERE team_id=%s", (tid,))
            conn.execute("DELETE FROM teams WHERE id=%s", (tid,))
            conn.commit()


def test_trend_range_options(client):
    """Dashboard trend: auto / monthly / yearly over years taken from the data; bounds clamped, order fixed."""
    auto = client.get("/portal/summary").json()
    assert auto["trend_view"] in ("month", "year") and auto["trend_years"]["min"] <= auto["trend_years"]["max"]
    lo, hi = auto["trend_years"]["min"], auto["trend_years"]["max"]
    monthly = client.get("/portal/summary", params={"trend_view": "month"}).json()
    assert monthly["trend_view"] == "month" and len(monthly["trend"]) == 12
    yearly = client.get("/portal/summary", params={"trend_view": "year", "trend_from": hi, "trend_to": lo}).json()
    assert [t["label"] for t in yearly["trend"]][0] == str(lo) and len(yearly["trend"]) == hi - lo + 1  # swapped back
    clamped = client.get("/portal/summary", params={"trend_view": "year", "trend_from": 1000, "trend_to": 9999}).json()
    assert clamped["trend"][0]["label"] == str(lo) and clamped["trend"][-1]["label"] == str(hi)
    assert client.get("/portal/summary", params={"trend_view": "weekly"}).status_code == 400


def test_alert_rule_by_segment(client):
    """A segment-scoped rule stores the path in its condition, is listed by its label, and its matches are a subset of
    the same rule without a segment (narrower codes and usage)."""
    from regtrack.db import connect

    body = {"condition": "due_within", "param": "3650", "country": "IN"}
    ids = []
    try:
        ids.append(client.post("/portal/alerts", json={**body, "name": "pytest all"}).json()["id"])
        ids.append(
            client.post("/portal/alerts", json={**body, "name": "pytest taxi", "segment": "4W/PV/M1/transport"}).json()[
                "id"
            ]
        )
        rules = {r["id"]: r for r in client.get("/portal/alerts", params={"country": "IN"}).json()["rules"]}
        assert rules[ids[1]]["scope"] == "4W-PV · M1 · transport" and rules[ids[1]]["segment"] == "4W/PV/M1/transport"
        assert rules[ids[1]]["matches"] <= rules[ids[0]]["matches"]
        assert client.post("/portal/alerts", json={**body, "name": "pytest bad", "segment": "3W"}).status_code == 400
        with connect() as conn:
            cond = conn.execute("SELECT condition FROM alert_rules WHERE id=%s", (ids[1],)).fetchone()["condition"]
        assert cond == {"type": "due_within", "param": "3650", "segment": "4W/PV/M1/transport"}
    finally:
        for i in ids:
            client.delete(f"/portal/alerts/{i}")


def test_reports_by_segment(client):
    """A report for a segment covers only it: fewer rows than the whole country, its label in the page, the log and
    the file name; an unknown segment is refused."""
    from regtrack.db import connect

    q = {"country": "IN", "owner": "pytest-seg"}
    try:
        whole = client.get("/portal/reports/compliance_gap", params={**q, "fmt": "csv"}).text.count("\n")
        cv = client.get("/portal/reports/compliance_gap", params={**q, "fmt": "csv", "segment": "4W/CV"})
        assert "4W-CV" in cv.headers["content-disposition"] and cv.text.count("\n") < whole
        page = client.get("/portal/reports/executive", params={**q, "segment": "2W/PV"}).text
        assert "segment 2W-PV (L1/L2)" in page
        assert client.get("/portal/reports/change_impact", params={**q, "segment": "3W"}).status_code == 400
        recent = client.get("/portal/reports", params={"country": "IN", "segment": "4W/CV"}).json()
        assert recent["scope"] == "4W-CV" and recent["recent"][0]["scope"] == "India · 2W-PV"
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM reports WHERE owner_team_id=(SELECT id FROM teams WHERE name='pytest-seg')")
            conn.execute("DELETE FROM teams WHERE name='pytest-seg'")
            conn.commit()


def test_change_monitor_by_segment(client):
    """A segment keeps only the changes on its regulations: a subset of the unfiltered list; unknown -> 400."""
    q = {"country": "IN", "days": 3650}
    whole = client.get("/portal/changes", params=q).json()
    ids = {e["id"] for e in whole["events"]}
    for seg in ("2W", "4W/PV/M1/private", "4W/CV"):
        part = client.get("/portal/changes", params={**q, "segment": seg}).json()
        assert {e["id"] for e in part["events"]} <= ids and part["kpis"]["detected"] <= whole["kpis"]["detected"]
    assert client.get("/portal/changes", params={**q, "segment": "3W"}).status_code == 400


def test_requirements_register_by_segment(client):
    """Segment on the client register (Thailand): rows whose documents are all for other vehicles are left out and
    counted, every kept document is for the segment (or ALL / no category), gaps stay; unknown segment -> 400."""
    whole = client.get("/portal/requirements", params={"country": "TH"}).json()
    if not whole["rows"]:
        pytest.skip("no Thai register loaded")
    two = client.get("/portal/requirements", params={"country": "TH", "segment": "2W"}).json()
    k = two["kpis"]
    assert k["requirements"] + k["other_vehicles"] == whole["kpis"]["requirements"]
    assert k["gap"] >= whole["kpis"]["gap"]
    for r in two["rows"]:
        for g in r["regulations"]:
            assert not g["categories"] or {"L1", "L3", "ALL"} & set(g["categories"])
    assert client.get("/portal/requirements", params={"country": "TH", "segment": "3W"}).status_code == 400


def test_year_filter_on_every_list_view(client):
    """?year= (the portal's year selector) narrows the list views to regulations published that year; the detail of
    one regulation ignores it; a request without a year is unchanged."""
    years = client.get("/portal/meta").json()["years"]
    assert years and years == sorted(years, reverse=True)
    y = years[1] if len(years) > 1 else years[0]
    every = client.get("/portal/regulations").json()["rows"]
    one = client.get("/portal/regulations", params={"year": y}).json()["rows"]
    assert one and len(one) < len(every) and all(str(r["doc_date"]).startswith(str(y)) for r in one)
    s = client.get("/portal/summary", params={"year": y}).json()
    assert s["kpis"]["tracked"] == len(one) and all(t["ym"].startswith(str(y)) for t in s["trend"])
    for path in (
        "/portal/changes",
        "/portal/compliance",
        "/portal/impact",
        "/portal/alerts",
        "/portal/reports",
        "/portal/requirements",
        "/portal/ask/context",
    ):
        assert client.get(path, params={"year": y}).status_code == 200, path
    other = next(r for r in every if not str(r["doc_date"]).startswith(str(y)))
    assert client.get(f"/portal/regulations/{other['canonical_id']}/detail", params={"year": y}).status_code == 200
    assert client.get("/portal/regulations", params={"year": "abc"}).status_code == 400
    # a range: the regulations published in any of its years, and the dashboard trend by year
    years = sorted({r["doc_date"][:4] for r in client.get("/portal/regulations").json()["rows"] if r["doc_date"]})
    lo, hi = years[-3], years[-1]
    span = client.get("/portal/regulations", params={"year": f"{lo}-{hi}"}).json()["rows"]
    assert span and all(lo <= r["doc_date"][:4] <= hi for r in span)
    each = sum(len(client.get("/portal/regulations", params={"year": y}).json()["rows"]) for y in years[-3:])
    assert len(span) == each
    assert client.get("/portal/summary", params={"year": f"{lo}-{hi}"}).json()["trend_view"] == "year"
    assert client.get("/portal/regulations", params={"year": "2024-abc"}).status_code == 400
    assert len(client.get("/portal/regulations").json()["rows"]) == len(every)


def test_powertrain_variant_filter(client):
    """?variant=ev|hybrid|ice: regulations specific to that powertrain on every list view; combined with ?year=."""
    every = client.get("/portal/regulations").json()["rows"]
    counts = {}
    for v in ("ev", "hybrid", "ice"):
        rows = client.get("/portal/regulations", params={"variant": v}).json()["rows"]
        counts[v] = len(rows)
        assert 0 < len(rows) < len(every), v
        s = client.get("/portal/summary", params={"variant": v}).json()
        assert s["kpis"]["tracked"] == len(rows)
        for path in (
            "/portal/changes",
            "/portal/compliance",
            "/portal/impact",
            "/portal/alerts",
            "/portal/ask/context",
        ):
            assert client.get(path, params={"variant": v}).status_code == 200, (path, v)
    ev_ids = {r["canonical_id"] for r in client.get("/portal/regulations", params={"variant": "ev"}).json()["rows"]}
    y = client.get("/portal/meta").json()["years"][0]
    both = client.get("/portal/regulations", params={"variant": "ev", "year": y}).json()["rows"]
    assert {r["canonical_id"] for r in both} <= ev_ids and all(str(r["doc_date"]).startswith(str(y)) for r in both)
    assert client.get("/portal/regulations", params={"variant": "diesel"}).status_code == 400


def test_regulation_summary_json_and_pdf(client):
    """Reports › Regulation summary: the detailed summary of one regulation, and the same as a PDF download."""
    cid = client.get("/portal/regulations").json()["rows"][0]["canonical_id"]
    s = client.get(f"/portal/regulations/{cid}/summary").json()
    assert s["canonical_id"] == cid and len(s["impact"]["kpi"]) == 8 and s["facts"] and s["disclaimer"]
    for key in ("obligations", "cited_by", "related", "versions"):
        assert isinstance(s[key], list)
    r = client.get(f"/portal/regulations/{cid}/summary", params={"fmt": "pdf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"
    assert "attachment" in r.headers["content-disposition"]
    assert client.get("/portal/regulations/NOPE-1/summary").status_code == 404
    assert client.get(f"/portal/regulations/{cid}/summary", params={"fmt": "xls"}).status_code == 400


def test_reports_as_word(client):
    """Every report also downloads as Word (?fmt=docx): the same content, headings and tables (regtrack/api/docxkit.py)."""
    import io

    from docx import Document

    rows = client.get("/portal/regulations").json()["rows"]
    cid = rows[0]["canonical_id"]
    for url, params in (
        (f"/portal/regulations/{cid}/summary", {"fmt": "docx"}),
        ("/portal/regulation-summaries", {"ids": [r["canonical_id"] for r in rows[:2]], "fmt": "docx"}),
        ("/portal/categories/m1/summary", {"fmt": "docx"}),
    ):
        r = client.get(url, params=params)
        assert r.status_code == 200 and r.content[:2] == b"PK", url
        assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml")
        assert ".docx" in r.headers["content-disposition"] and "attachment" in r.headers["content-disposition"]
        doc = Document(io.BytesIO(r.content))
        assert doc.tables and any(p.style.name == "Heading 1" for p in doc.paragraphs), url
    # the PDF is unchanged by a Word download made before it
    assert client.get(f"/portal/regulations/{cid}/summary", params={"fmt": "pdf"}).content[:4] == b"%PDF"


def test_original_as_pdf(client, tmp_path, monkeypatch):
    """GET /files/{sha}?as=pdf: a PDF original as it is; a Word original converted (here: no converter, so the text
    version), never changing the stored original."""
    from regtrack.api import convert

    monkeypatch.setattr(convert, "soffice", lambda: None)
    monkeypatch.setattr(convert, "word_available", lambda: False)
    data, how = convert.as_pdf("0" * 64, _fake_docx(tmp_path), "docx", "test.pdf")
    assert data[:4] == b"%PDF" and how == "text"
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    assert convert.as_pdf("1" * 64, pdf, "pdf", "x.pdf") == (b"%PDF-1.4 test", "original")
    assert client.get("/files/" + "f" * 64, params={"as": "pdf"}).status_code == 404


def _fake_docx(tmp_path):
    p = tmp_path / "x.docx"
    p.write_bytes(b"PK not really a docx")
    return p


def test_regulations_domain_filter(client):
    """Regulations › Domain filter: one topic or several (comma-separated), any of them."""
    allrows = client.get("/portal/regulations").json()["rows"]
    em = client.get("/portal/regulations", params={"domain": "emission"}).json()["rows"]
    assert em and all("emission" in r["domains"] for r in em)
    assert len(em) == sum(1 for r in allrows if "emission" in (r["domains"] or []))
    both = client.get("/portal/regulations", params={"domain": "emission,braking"}).json()["rows"]
    assert len(both) == sum(1 for r in allrows if {"emission", "braking"} & set(r["domains"] or []))


def test_several_regulation_summaries(client):
    """Report builder with several regulations: their summaries together, one PDF with an index."""
    ids = [r["canonical_id"] for r in client.get("/portal/regulations").json()["rows"][:3]]
    j = client.get("/portal/regulation-summaries", params={"ids": ids}).json()
    assert j["count"] == 3 and [s["canonical_id"] for s in j["items"]] == ids
    r = client.get("/portal/regulation-summaries", params={"ids": ids, "fmt": "pdf", "inline": "true"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF" and r.headers["content-disposition"].startswith("inline")
    assert "3_regulation_summaries" in r.headers["content-disposition"]
    assert client.get("/portal/regulation-summaries").status_code == 400
    assert client.get("/portal/regulation-summaries", params={"ids": ["NOPE-1"]}).status_code == 404
    assert client.get("/portal/regulation-summaries", params={"ids": [f"X{i}" for i in range(26)]}).status_code == 400


def test_category_summary_json_and_pdf(client):
    """Reports › Category summary: one vehicle category's figures, topics, obligations, changes and register."""
    s = client.get("/portal/categories/L2/summary").json()
    assert s["code"] == "L2" and s["kind"] == "category" and s["figures"][0][1] == len(s["register"]) > 0
    rows = client.get("/portal/regulations", params={"category": "L2"}).json()["rows"]
    assert len(s["register"]) == len(rows)  # the same regulations as the Regulations page for L2
    for key in ("upcoming", "top_impact", "changes"):
        assert isinstance(s[key], list)
    r = client.get("/portal/categories/m1/summary", params={"fmt": "pdf"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF" and "attachment" in r.headers["content-disposition"]
    assert client.get("/portal/categories/ZZ/summary").status_code == 404
    y = client.get("/portal/meta").json()["years"][0]
    assert len(client.get("/portal/categories/L2/summary", params={"year": y}).json()["register"]) <= len(rows)


def test_topic_summary_json_and_pdf(client):
    """Reports › Category summary by topic (e.g. emissions): the regulations tagged with it, by vehicle category."""
    s = client.get("/portal/topics/EMISSION/summary").json()
    assert s["kind"] == "topic" and s["code"] == "emission" and s["breakdown"]["label"] == "Vehicle category"
    rows = [r for r in client.get("/portal/regulations").json()["rows"] if "emission" in (r["domains"] or [])]
    assert len(s["register"]) == len(rows) > 0
    r = client.get("/portal/topics/braking/summary", params={"fmt": "pdf"})
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert client.get("/portal/topics/no_such_topic/summary").status_code == 404
    shown = client.get("/portal/topics/braking/summary", params={"fmt": "pdf", "inline": "true"})
    assert shown.headers["content-disposition"].startswith("inline")  # the portal's preview before download


def test_detail_has_digest_and_a_real_summary(client):
    cid = client.get("/portal/regulations").json()["rows"][0]["canonical_id"]
    d = client.get(f"/portal/regulations/{cid}/detail").json()
    assert d["digest"]["overview"].startswith(cid) and isinstance(d["digest"]["sections"], list)
    assert len(d["summary"]) >= 40  # the AI summary or the overview, never a bare title line


def test_schedule_endpoint_round_trip(client):
    before = {s["code"]: s["schedule"] for s in client.get("/portal/admin").json()["sources"] if s["crawler"]}
    code = next(iter(before))
    try:
        r = client.put("/portal/admin/schedule", json={"source": code, "mode": "daily", "time": "03:15"}).json()
        assert r["updated"] == 1 and r["label"] == "daily at 03:15"
        row = next(s for s in client.get("/portal/admin").json()["sources"] if s["code"] == code)
        assert row["schedule_label"] == "daily at 03:15" and row["next_due"]
        assert (
            client.put("/portal/admin/schedule", json={"source": code, "mode": "daily", "time": "3pm"}).status_code
            == 400
        )
        assert client.put("/portal/admin/schedule", json={"source": "NOPE", "mode": "manual"}).status_code == 400
    finally:
        client.put("/portal/admin/schedule", json={"source": code, **before[code]})


def test_ask_chat_features(client):
    """Focus filters, follow-ups read with the previous question, regenerate, feedback, rename / pin / delete,
    and the cited clause in full."""
    ctx = client.get("/portal/ask/context").json()
    assert ctx["categories"] and ctx["domains"] and "ai_online" in ctx
    r = client.post("/portal/ask", json={"question": "anti-lock braking system", "category": "L2"}).json()
    cid = r["conversation_id"]
    try:
        assert r["message_id"] and r["seconds"] >= 0 and r["follow_ups"] and r["sources"][0]["chunk_id"]
        reg = r["sources"][0]["canonical_id"]
        one = client.post("/portal/ask", json={"question": "braking", "regulation": reg, "conversation_id": cid}).json()
        assert {s["canonical_id"] for s in one["sources"]} == {reg}  # focus on one regulation
        # regenerate replaces the last exchange instead of adding one
        client.post(
            "/portal/ask", json={"question": "braking", "regulation": reg, "conversation_id": cid, "replace_last": True}
        )
        h = client.get(f"/portal/ask/conversations/{cid}").json()["messages"]
        assert [m["role"] for m in h] == ["user", "assistant", "user", "assistant"]
        assert client.post(f"/portal/ask/messages/{h[1]['id']}/feedback", json={"value": 1}).json()["ok"]
        h = client.get(f"/portal/ask/conversations/{cid}").json()["messages"]
        assert h[1]["feedback"] == 1 and h[1]["citations"][0]["chunk_id"]
        assert client.patch(f"/portal/ask/conversations/{cid}", json={"title": "ABS", "pinned": True}).json()["pinned"]
        top = client.get("/portal/ask/conversations").json()["conversations"][0]
        assert top["id"] == cid and top["title"] == "ABS"
        clause = client.get(f"/portal/ask/clause/{r['sources'][0]['chunk_id']}").json()
        assert clause["content"] and clause["canonical_id"] == r["sources"][0]["canonical_id"]
        assert client.delete(f"/portal/ask/conversations/{cid}").json()["ok"]
        assert client.get(f"/portal/ask/conversations/{cid}").status_code == 404
    finally:
        from regtrack.db import connect

        with connect() as conn:
            conn.execute("DELETE FROM assistant_conversations WHERE id=%s", (cid,))
            conn.commit()


def test_follow_up_is_searched_with_the_question_before():
    from regtrack.api.portal import _search_text

    earlier = {"question": "Is ABS mandatory for L2 motorcycles?", "answer": "Yes [1]."}
    assert _search_text("and from when?", earlier) == "Is ABS mandatory for L2 motorcycles? and from when?"
    assert _search_text("Which rules on lighting apply to N1 goods vehicles today?", earlier).startswith("Which")
    assert _search_text("from when?", None) == "from when?"


def test_report_schedule_country_first_run_and_once(client):
    """A schedule is saved for the selected country, its first report is due at once, and when every country's
    auto-sync looks for due reports at the same moment the report is written once."""
    from concurrent.futures import ThreadPoolExecutor

    from regtrack.api.workspace import run_due_schedules
    from regtrack.db import connect

    team = client.get("/portal/meta").json()["teams"][0]["id"]
    sid = client.post(
        "/portal/report-schedules",
        json={"country": "TH", "kind": "executive", "frequency": "weekly", "team_ids": [team]},
    ).json()["id"]
    try:
        th = client.get("/portal/report-schedules", params={"country": "TH"}).json()["schedules"]
        india = client.get("/portal/report-schedules", params={"country": "IN"}).json()["schedules"]
        assert sid in [s["id"] for s in th] and sid not in [s["id"] for s in india]
        with ThreadPoolExecutor(3) as pool:  # three auto-syncs at once
            written = [n for names in pool.map(lambda _: run_due_schedules(), range(3)) for n in names]
        assert sum(f"_schedule{sid}." in n for n in written) == 1
        s = next(
            x
            for x in client.get("/portal/report-schedules", params={"country": "TH"}).json()["schedules"]
            if x["id"] == sid
        )
        assert s["last_run_at"] is not None  # listed as run; the next one a week later
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM reports WHERE parameters->>'schedule_id' = %s", (str(sid),))
            conn.execute("DELETE FROM report_schedules WHERE id=%s", (sid,))
            conn.commit()


def test_ocr_demo(client):
    """Tools > OCR Demo: scanned samples, page image, and one page read live (an engine available here)."""
    eng = client.get("/portal/ocr/engines").json()
    usable = [e for e in eng["engines"] if e["available"] and "en" in e["languages"] and e["id"] != "pdf_text"]
    s = client.get("/portal/ocr/samples", params={"country": "IN"}).json()["samples"]
    assert all(x["scanned"] > 0 for x in s if x["kind"] == "scanned")
    text = [x for x in s if x["kind"] == "text"]
    s = [x for x in s if x["kind"] == "scanned"]
    assert s and text
    # the other path: a page with text is copied from the file, no OCR
    t = client.post("/portal/ocr/run", json={"sha": text[0]["sha"], "page": 1, "engine": "pdf_text"}).json()
    assert t["chars"] >= 100 and t["text_layer_chars"] == t["chars"]
    info = client.get("/portal/ocr/info", params={"sha": s[0]["sha"]}).json()
    assert info["pages"] >= 1 and set(info["scanned"]).isdisjoint(info["blank"])
    img = client.get("/portal/ocr/page.png", params={"sha": s[0]["sha"], "page": 1})
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"
    assert client.get("/portal/ocr/info", params={"sha": "x" * 64}).status_code == 400
    assert client.post("/portal/ocr/upload", content=b"not a pdf").status_code == 400
    if usable:
        r = client.post(
            "/portal/ocr/run",
            json={"sha": s[0]["sha"], "page": (info["scanned"] or [1])[0], "engine": usable[0]["id"], "language": "en"},
        ).json()
        assert r["text_layer_chars"] < 100 and r["chars"] > 0 and 0 <= r["confidence"] <= 1


def test_user_list_is_for_admins_only():
    """Names, e-mail addresses and roles of the users: admins only, also for reading."""
    from regtrack import auth

    assert auth.needed_role("GET", "/portal/users") == "admin"
    assert auth.needed_role("POST", "/portal/users") == "admin"
    assert auth.needed_role("PATCH", "/portal/users/7") == "admin"
    assert auth.needed_role("GET", "/portal/summary") == "viewer"
    assert not auth.allows({"role": "editor"}, "admin") and auth.allows({"role": "admin"}, "admin")
