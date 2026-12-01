"""Filtered vector search over document_chunks (DB_DESIGN query: category, in_scope, is_current filters).

Only the query is embedded at read time. If the embedding endpoint is down, a trigram/ILIKE text search over
the same filtered chunks is used instead (marked mode='text'); it uses the chunks' tsv index (migration 0009).
"""

from __future__ import annotations

import psycopg

from regtrack import country, llm
from regtrack.db import vec_literal


def search(
    conn: psycopg.Connection,
    q: str,
    category: str | None = None,
    in_scope: bool | None = True,
    is_current: bool | None = None,
    doc_class: str | None = None,
    limit: int = 10,
    cc: str | None = None,
    hybrid: bool = False,
    extra: str = "",
) -> dict:
    """cc: country code (default: the COUNTRY setting); only that country's chunks are searched.
    hybrid: blend the vector ranking with the keyword ranking (see fuse); for questions, where an acronym or a
    technical term ('ABS') must find the clause that names it."""
    where = ["NOT c.is_boilerplate", country.region_sql("c", cc)]
    args: list = []
    if category:
        # the category and ALL, as this region's category ids
        where.append(
            "c.vehicle_category_ids && ARRAY(SELECT vc.id FROM vehicle_categories vc "
            "WHERE vc.region_id = c.region_id AND vc.code = ANY(%s))"
        )
        args.append([category, "ALL"])
    if in_scope is not None:
        where.append("c.in_scope = %s")
        args.append(in_scope)
    if is_current is not None:
        where.append("(c.is_current = %s OR g.local_class LIKE 'NOTIFICATION%%')")
        args.append(is_current)
    if doc_class:
        where.append("g.local_class = %s")
        args.append(doc_class)
    if extra:  # a condition on the regulation (alias g), e.g. the portal's year / powertrain filters
        where.append("TRUE" + extra)
    w = " AND ".join(where)
    cols = (
        "c.id, c.regulation_id, g.external_code AS canonical_id, g.local_class AS doc_class, c.clause_no, c.heading, "
        "c.page_from, c.page_to, left(c.content, 2000) AS content, g.title AS official_title, g.summary AS subject, "
        "g.published_date AS doc_date, g.effective_date"
    )
    try:
        vec = llm.embed([q])[0]
        # the HNSW index returns its ~40 nearest chunks of ALL countries before the WHERE filter: a small country
        # (Thailand, Malaysia) or a narrow filter got 0 rows. Iterative scans (pgvector >= 0.8) keep scanning
        # until the filtered result is full.
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        n = max(limit, POOL) if hybrid else limit
        rows = conn.execute(
            f"SELECT {cols}, 1 - (c.embedding <=> %s::vector) AS score FROM document_chunks c "
            f"JOIN regulations g ON g.id=c.regulation_id "
            f"WHERE {w} AND c.embedding IS NOT NULL ORDER BY c.embedding <=> %s::vector LIMIT %s",
            [vec_literal(vec), *args, vec_literal(vec), n],
        ).fetchall()
        mode = "vector"
        if hybrid:
            rows = fuse(rows, fulltext(conn, q, cols, w, args, POOL, region=where[1]), limit)
            mode = "hybrid"
    except llm.LLMUnavailable as e:
        rows = fulltext(conn, q, cols, w, args, limit, region=where[1])
        mode = f"text (embeddings unavailable: {str(e)[:80]})"
    return {"query": q, "mode": mode, "results": [dict(r) for r in rows]}


# domain acronyms -> words used in the regulations (keyword search has no notion of meaning)
SYNONYMS = {
    "abs": ["anti-lock braking", "antilock"],
    "cbs": ["combined braking"],
    "aeb": ["emergency braking"],
    "esc": ["electronic stability"],
    "tpms": ["tyre pressure monitoring"],
    "ev": ["electric vehicle", "battery operated"],
    "bev": ["battery electric", "battery operated"],
    "cng": ["compressed natural gas"],
    "lpg": ["liquefied petroleum gas"],
    "hsrp": ["high security registration"],
    "puc": ["pollution under control"],
    "vlt": ["vehicle location tracking"],
    "obd": ["on-board diagnostic"],
    "drl": ["daytime running"],
    "seatbelt": ["seat belt"],
    "bs6": ["bharat stage vi"],
    "motorcycle": ["motor cycle", "two-wheeler", "two wheeler"],
    "motorcycles": ["motor cycles", "two-wheelers", "two wheelers", "motor cycle"],
    "two-wheeler": ["two wheeler", "motor cycle", "motorcycle"],
    "two-wheelers": ["two wheelers", "two wheeler", "motor cycles", "motorcycles"],
    "car": ["m1"],
    "cars": ["m1", "motor car"],
    "scooter": ["two-wheeler", "motor cycle"],
    "carrying": ["carriage"],
    "tyres": ["tires", "tyre"],
    "tires": ["tyres", "tyre"],
}
STOP = {
    "for",
    "the",
    "and",
    "of",
    "in",
    "on",
    "to",
    "a",
    "an",
    "is",
    "are",
    "what",
    "which",
    "show",
    "me",
    "about",
    "with",
    "from",
    "by",
    "do",
    "does",
    "my",
    "all",
    "any",
    "vehicles",
    "vehicle",
    "rules",
    "regulation",
    "regulations",
    # words of the question, not of the subject: in nearly every clause
    "requirement",
    "requirements",
    "required",
    "applicable",
    "apply",
    "applies",
    "mandatory",
    "rule",
    "when",
    "how",
    "need",
    "needs",
    "list",
    "tell",
    "explain",
    "there",
    "it",
    "be",
    "should",
    "must",
    "shall",
    "india",
    "indian",
}
POOL = 40  # candidates per ranking before fusion
DRAFT_CLASSES = {"AIS_DRAFT", "NOTIFICATION_DRAFT"}


COMMON = 0.25  # a word in more than this share of the country's passages only adds to the score, it finds nothing
PER_REGULATION = 2  # passages of one regulation in the keyword ranking
NEIGHBOUR = 0.8  # weight of a question word found only in the passage just before / after
CANDIDATES = 1500  # best passages on their own words that the neighbour check looks at


def word_groups(q: str) -> list[list[str]]:
    """The question's words, each with its alternatives (ABS -> anti-lock braking); vehicle category codes (L2, M1)
    count too: the passage that names the category is the one that answers for it."""
    import re

    out = []
    for t in re.findall(r"[A-Za-z0-9\-]+", q.lower()):
        if t in STOP or len(t) < 2:
            continue
        base = t if t in SYNONYMS else t.split("-")[0]  # "obd-ii" -> obd
        alts = list(dict.fromkeys([t] + SYNONYMS.get(base, []) + ([base] if base != t and base in SYNONYMS else [])))
        if alts not in out:
            out.append(alts)
    return out[:10] or [[q]]


def fulltext(conn, q: str, cols: str, w: str, args: list, limit: int, region: str | None = None) -> list:
    """Keyword ranking: a passage ranks by how much of the question it covers together with the passages just before
    and after it, each word weighted by its rarity (inverse document frequency over the country's passages: 'nine',
    'ABS' count far more than 'motor'); a word only a neighbour has counts NEIGHBOUR of its weight. An answer is often
    split over passages (S.O. 1522(E) 2018: the 'maximum speed' heading in one, the 'nine or more seats ... 100 90 60
    60' row in the next), which no single passage matches on its own; a whole regulation's coverage would instead
    favour the long consolidated Acts and rulebooks, which contain every word somewhere. PER_REGULATION passages each.
    region: the country condition on c (search() passes it), for the word frequencies."""
    import math

    region = region or country.region_sql("c")
    groups = []  # (tsquery SQL, its values, weight)
    total = conn.execute(f"SELECT count(*) AS n FROM document_chunks c WHERE {region}").fetchone()["n"] or 1
    for alts in word_groups(q):
        tsq = "(" + " || ".join(["phraseto_tsquery('english', %s)"] * len(alts)) + ")"
        r = conn.execute(
            f"SELECT numnode({tsq}) AS nodes, (SELECT count(*) FROM document_chunks c WHERE {region} "
            f"AND c.tsv @@ {tsq}) AS df",
            [*alts, *alts],
        ).fetchone()
        if r["nodes"] and r["df"]:  # "or", "more": no word the index keeps; a word in no passage finds nothing
            groups.append((tsq, alts, math.log((total + 1) / (r["df"] + 1)), r["df"] / total))
    if not groups:
        return []
    finding = [g for g in groups if g[3] <= COMMON] or groups
    hit_args = [v for g in groups for v in g[1]]
    hit = ", ".join(f"(c.tsv @@ {g[0]})::int * {g[2]:.4f} AS h{i}" for i, g in enumerate(groups))
    near = ", ".join(f"max((n.tsv @@ {g[0]})::int) * {g[2]:.4f} AS h{i}" for i, g in enumerate(groups))
    cover = " + ".join(f"greatest(m.h{i}, {NEIGHBOUR} * coalesce(nb.h{i}, 0))" for i in range(len(groups)))
    own = " + ".join(f"m.h{i}" for i in range(len(groups)))
    anyq = " || ".join(g[0] for g in finding)
    any_args = [v for g in finding for v in g[1]]
    sql = f"""
        WITH hits AS (
            SELECT c.id, c.regulation_id, c.document_id, c.chunk_index, {hit}
            FROM document_chunks c JOIN regulations g ON g.id = c.regulation_id
            WHERE {w} AND c.tsv @@ ({anyq})),
        m AS (SELECT * FROM hits ORDER BY ({own.replace("m.h", "h")}) DESC, id LIMIT {CANDIDATES}),
        nb AS (
            SELECT m.id, {near} FROM m JOIN document_chunks n
              ON n.regulation_id = m.regulation_id AND n.document_id IS NOT DISTINCT FROM m.document_id
             AND n.chunk_index IN (m.chunk_index - 1, m.chunk_index + 1) AND NOT n.is_boilerplate
            GROUP BY m.id),
        ranked AS (
            SELECT m.id, ({cover}) AS cover, ({own}) AS own,
                   row_number() OVER (PARTITION BY m.regulation_id ORDER BY ({cover}) DESC, ({own}) DESC, m.id) AS n
            FROM m LEFT JOIN nb ON nb.id = m.id)
        SELECT {cols}, ranked.cover + ranked.own / 100.0 AS score
        FROM ranked JOIN document_chunks c ON c.id = ranked.id JOIN regulations g ON g.id = c.regulation_id
        WHERE ranked.n <= {PER_REGULATION}
        ORDER BY ranked.cover DESC, ranked.own DESC, c.id LIMIT %s"""
    return conn.execute(sql, [*hit_args, *args, *any_args, *hit_args, limit]).fetchall()


def fuse(vector: list, keyword: list, limit: int, k: int = 60) -> list:
    """Reciprocal rank fusion of the two rankings (a chunk high in both comes first); drafts count half, so a rule in
    force is preferred over a proposal saying the same thing."""
    score: dict[int, float] = {}
    row: dict[int, dict] = {}
    for ranking in (vector, keyword):
        for i, r in enumerate(ranking):
            score[r["id"]] = score.get(r["id"], 0.0) + 1.0 / (k + i + 1)
            row.setdefault(r["id"], dict(r))
    for cid, r in row.items():
        if r.get("doc_class") in DRAFT_CLASSES:
            score[cid] *= 0.5
    best = sorted(score, key=lambda cid: -score[cid])[:limit]
    return [{**row[cid], "score": round(score[cid], 4)} for cid in best]
