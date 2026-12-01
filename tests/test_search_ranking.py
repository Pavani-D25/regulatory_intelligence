"""Keyword ranking for Ask AI (regtrack/pipeline/search.py fulltext): a passage ranks by how much of the question it
covers with its neighbours, rare words weighted up; a long document holding every word somewhere far apart does not
outrank the short notification that answers; vehicle category codes in the question count."""

from __future__ import annotations

from regtrack import country
from regtrack.pipeline import search as S


def test_question_words():
    groups = S.word_groups("Is ABS mandatory for L2 motorcycles and from when?")
    assert groups[0][:2] == ["abs", "anti-lock braking"]
    assert ["l2"] in groups  # the category named in the question ranks the passage that names it
    assert "two wheelers" in groups[2]
    assert not any("mandatory" in g or "when" in g for g in groups)


def _reg(conn, rid: int, code: str, chunks: list[str]) -> int:
    fid = conn.execute(
        "INSERT INTO documents (region_id, checksum_sha256, storage_path, file_ext, stage) "
        "VALUES (%s, md5(%s) || md5(%s), %s, 'pdf', 'done') RETURNING id",
        (rid, code, code + "x", f"test/{code}.pdf"),
    ).fetchone()["id"]
    reg = conn.execute(
        "INSERT INTO regulations (region_id, external_code, local_class, legal_status, in_scope, nature, title) "
        "VALUES (%s, %s, (SELECT code FROM document_classes WHERE region_id=%s ORDER BY code LIMIT 1), 'final', true, "
        "'technical', %s) RETURNING id",
        (rid, code, rid, code),
    ).fetchone()["id"]
    for i, text in enumerate(chunks):
        conn.execute(
            "INSERT INTO document_chunks (document_id, regulation_id, chunk_index, content, region_id, in_scope, "
            "is_current) VALUES (%s, %s, %s, %s, %s, true, true)",
            (fid, reg, i, text, rid),
        )
    return reg


def test_split_answer_beats_words_scattered_over_a_long_act(conn):
    rid = conn.execute("SELECT id FROM regions WHERE code='MY'").fetchone()["id"]  # a country with few passages
    filler = [f"Registration of motor vehicles, fees and forms, item {i}." for i in range(40)]
    _reg(
        conn,
        rid,
        "TEST-SPEED-ORDER",
        [
            "Maximum speed in kilometre per hour of motor vehicles on expressways and other roads",
            "Motor vehicles used for carriage of passengers comprising nine or more seats 100 90 60 60",
        ],
    )
    act = ["The maximum term of a permit is five years."] + filler[:10] + ["A speed governor may be fitted."]
    act += filler[10:20] + ["Nine members form the authority."] + filler[20:30] + ["Fares for passengers by carriage."]
    _reg(conn, rid, "TEST-CONSOLIDATED-ACT", act)
    _reg(conn, rid, "TEST-OTHER", filler[30:])
    region = country.region_sql("c", "MY")
    rows = S.fulltext(
        conn,
        "What is the maximum speed for motor vehicles carrying nine or more passengers?",
        "c.id, g.external_code AS canonical_id",
        f"NOT c.is_boilerplate AND {region} AND g.external_code LIKE 'TEST-%%'",
        [],
        10,
        region=region,
    )
    assert rows[0]["canonical_id"] == "TEST-SPEED-ORDER"
    assert sum(r["canonical_id"] == "TEST-SPEED-ORDER" for r in rows) <= S.PER_REGULATION


def test_answer_context_adds_the_neighbouring_passages(conn):
    from regtrack.api import portal

    rid = conn.execute("SELECT id FROM regions WHERE code='MY'").fetchone()["id"]
    reg = _reg(
        conn,
        rid,
        "TEST-TABLE",
        [
            "Maximum speed per hour. Class of vehicle | Expressway | Other roads",
            "1. M1 cars 120 70",
            "2. M2 buses 100 60",
        ],
    )
    mid = conn.execute(
        "SELECT id, content FROM document_chunks WHERE regulation_id=%s AND chunk_index=1", (reg,)
    ).fetchone()
    text = portal._with_neighbours(conn, [mid])[mid["id"]]
    assert "Expressway" in text and "M1 cars 120 70" in text and "M2 buses 100 60" in text
    # the passage itself always comes first: neighbours only use what is left of the budget
    others = [{"id": -k, "content": "y" * portal.OWN} for k in range(1, portal.TOTAL // portal.OWN)]
    full = portal._with_neighbours(conn, [*others, {**mid, "content": "x" * portal.OWN}])
    assert full[mid["id"]] == "x" * portal.OWN
