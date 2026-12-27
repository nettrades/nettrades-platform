# =============================================================================
# FILE: src/core/knowledge.py
# PURPOSE:
#   What a workspace knows and can find again (#238, #281), on the table of
#   migration 0029. For now: the answers of its experts.
#
#       await knowledge.keep(cur, "review", item_id, workspace_id, ...)
#       await knowledge.forget(cur, "review", item_id)
#       found = await knowledge.search(pool, workspace_id, "Can we cancel?")
#
#   keep() and forget() work in the transaction of what the text comes from,
#   so an answer can be found at once, and never after it was deleted.
#
#   HOW IT IS FOUND. By the words that a question has in common with an
#   earlier one and its answer. No model is needed, so it works on every
#   Coordinator. A word also counts in another form ("contracts",
#   "contract"): the language is guessed from the most common words, and
#   PostgreSQL's dictionaries know the stems. Chinese, Japanese and Thai have no spaces, so
#   pairs of characters are compared there. What has too little in common is
#   not returned at all: no answer is better than a wrong one.
#
#   WHO FINDS IT. The members of the workspace. The search gives IDs only; the
#   texts are then read in workspace_scope(), where the database itself shows
#   no other workspace.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import itertools
import math
import re
import unicodedata

from psycopg.rows import dict_row

import tenancy

MAX_FOUND = 10
MAX_WORDS = 40  # of a question; more say no more about what it is about
MOST_WORDS = 8_000  # of a passage; a tsvector has at most 1 MB
# How much of a question an earlier one with its answer must have, how much the
# earlier question alone, and how much of that one the new question must have.
# Without the last, "a poem about the end of the year" would find a question
# about a contract. test_knowledge.py measures what they do.
ENOUGH = 0.6
ENOUGH_ASKED = 0.4
ENOUGH_BACK = 0.5
GROUPS = 200
# Passages with all the words are looked for first, then those with fewer. At
# each step at most so many are compared.
STEPS = (1.0, 0.8, ENOUGH)
LOOKED_AT = 5000

_NO_SPACES = re.compile(
    "[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff"
    "\uf900-\ufaff\U00020000-\U0003ffff]+"
)
# The most common words of a language, to tell which one a text is in. The
# name is the one of PostgreSQL's dictionary, without "_stem".
_COMMON = {
    "english": "the of and to in is a that for it are can what how do does we with",
    "german": "der die das und ist wir zu den mit ein eine wie was für von nicht im",
    "french": "le la les de des et est un une que pour nous dans quel comment du au",
    "spanish": "el la los las de y es un una que para en cómo qué del se por con",
    "italian": "il lo la gli di e è un una che per in come del si con sono della",
    "portuguese": "o a os as de e é um uma que para em como do da não com se",
    "dutch": "de het een en van is dat we in te voor hoe wat niet op met zijn",
    "swedish": "och att det är en ett som på för vi hur vad av med inte till",
    "danish": "og at det er en et som på for vi hvordan hvad af med ikke til",
    "norwegian": "og at det er en et som på for vi hvordan hva av med ikke til",
    "finnish": "ja on ei se että mikä miten me ovat tai kun voi kuin mitä",
    "turkish": "ve bir bu için ne nasıl mi mı ile da de var biz değil olan",
    "indonesian": "yang dan di ke dari untuk apa bagaimana ini itu dengan kita adalah",
}
_COMMON = {language: frozenset(words.split()) for language, words in _COMMON.items()}
_BY_SCRIPT = (
    (re.compile("[\u0400-\u04ff]"), "russian"),
    (re.compile("[\u0600-\u06ff]"), "arabic"),
    (re.compile("[\u0370-\u03ff]"), "greek"),
    (re.compile("[\u0900-\u097f]"), "hindi"),
)


def _split(text: str) -> list[str]:
    # Letters, digits and marks. re's \\w has no marks, which are vowels in Hindi.
    return "".join(
        c if unicodedata.category(c)[0] in "LMN" else " " for c in text
    ).split()


def dictionary_of(text: str) -> str:
    """PostgreSQL's dictionary for the language of a text; "simple", which
    knows no stems, when the language can't be told."""
    for script, language in _BY_SCRIPT:
        if script.search(text):
            return f"{language}_stem"
    words = _split(text[:20_000].lower())
    score, language = max(
        (sum(w in common for w in words), language)
        for language, common in _COMMON.items()
    )
    return f"{language}_stem" if score else "simple"


def dictionaries_for(question: str) -> list[str]:
    """The dictionaries for a few words that are looked for: often too few to
    tell their language, and then they can be of each one."""
    found = dictionary_of(question)
    return [found] if found != "simple" else [f"{name}_stem" for name in _COMMON]


def words_of(text: str) -> list[str]:
    """The words of a text, each once, in their order; pairs of characters
    where there are no spaces."""
    text = unicodedata.normalize("NFKC", text).lower()
    found = {}
    for run in _NO_SPACES.findall(text):
        for i in range(max(1, len(run) - 1)):
            found[run[i : i + 2]] = True
    for word in _split(_NO_SPACES.sub(" ", text)):
        found[word[:64]] = True
    return list(found)


# The words, their stems, and the workspace. ts_lexize() asks the dictionary
# itself: the parser of to_tsvector() depends on the database's locale.
_VECTOR = (
    "array_to_tsvector(ARRAY(SELECT w FROM unnest(%s::text[]) w UNION"
    " SELECT unnest(ts_lexize(%s::regdictionary, w)) FROM unnest(%s::text[]) w"
    " UNION SELECT %s::text))"
)

# How many words that say something: a dictionary has [] for one like "the".
_COUNT = (
    "(SELECT count(*) FROM (SELECT %s::regdictionary AS d, unnest(%s::text[]) AS w) x"
    " WHERE ts_lexize(d, w) IS DISTINCT FROM '{}')"
)


def _vector(text: str, workspace_id: str) -> tuple:
    words = words_of(text)[:MOST_WORDS]
    return words, dictionary_of(text), words, workspace_id


async def keep(
    cur,
    source: str,
    source_id: str,
    workspace_id: str,
    *,
    question: str,
    answer: str,
    author: str,
) -> None:
    """Let the members of the workspace find it."""
    await cur.execute(
        "INSERT INTO nettrades_passage (source, source_id, workspace_id, question,"
        f" answer, author, asked_count, asked_words, words)"
        f" VALUES (%s, %s, %s, %s, %s, %s, {_COUNT},"
        f" {_VECTOR}, {_VECTOR})"
        " ON CONFLICT (source, source_id) DO UPDATE SET question = excluded.question,"
        " answer = excluded.answer, author = excluded.author,"
        " asked_count = excluded.asked_count,"
        " asked_words = excluded.asked_words, words = excluded.words",
        (
            source,
            source_id,
            workspace_id,
            question,
            answer,
            author,
            *_vector(question, workspace_id)[1:3],
            *_vector(question, workspace_id),
            *_vector(f"{question}\n{answer}", workspace_id),
        ),
    )


async def forget(cur, source: str, source_id: str) -> None:
    """Nobody finds it from now on."""
    await cur.execute(
        "DELETE FROM nettrades_passage WHERE source = %s AND source_id = %s",
        (source, source_id),
    )


def either(word: str, stems: list[str]) -> str:
    """The word or one of its stems, as a tsquery."""
    quoted = (
        "'" + w.replace("\\", "\\\\").replace("'", "''") + "'" for w in (word, *stems)
    )
    return "(" + " | ".join(dict.fromkeys(quoted)) + ")"


def _with(share: float, asked: list[str]) -> str:
    """What the index looks for: a tsquery that every passage with this share
    of the words matches, and few others.

    If 6 of 10 words are needed, 4 may be missing. So of any 7 words, 3 are
    there, and the index can look for all groups of 3 out of 7. Larger groups
    match fewer passages, but there are more of them. The longest words are
    taken, because long words are rare."""
    needed = math.ceil(share * len(asked))
    missing = len(asked) - needed
    size = max(
        n for n in range(1, needed + 1) if n == 1 or math.comb(missing + n, n) <= GROUPS
    )
    words = sorted(asked, key=len, reverse=True)[: missing + size]
    return " | ".join(
        f"({' & '.join(group)})" for group in itertools.combinations(words, size)
    )


_NEAR = (
    "WITH asked AS (SELECT q::tsquery AS q FROM unnest(%(asked)s::text[]) q),"
    " near AS MATERIALIZED (SELECT source, source_id, made_at, words, asked_words,"
    " asked_count FROM nettrades_passage WHERE words @@ (quote_literal(%(workspace)s)::tsquery"
    " && %(near)s::tsquery) LIMIT %(looked_at)s),"
    " scored AS (SELECT source, source_id, made_at,"
    " (SELECT avg((near.words @@ q)::int) FROM asked) AS has,"
    " (SELECT avg((near.asked_words @@ q)::int) FROM asked) AS has_asked,"
    " (SELECT sum((near.asked_words @@ q)::int) FROM asked)::float"
    " / greatest(asked_count, 1) AS back"
    " FROM near)"
    " SELECT source, source_id, made_at, (has + has_asked) / 2 AS score FROM scored"
    " WHERE has >= %(enough)s AND has_asked >= %(enough_asked)s"
    " AND back >= %(enough_back)s"
    " ORDER BY score DESC, made_at DESC LIMIT %(limit)s"
)


async def search(
    pool, workspace_id: str, question: str, *, limit: int = 3
) -> list[dict]:
    """What the workspace already has about a question, the best first. Often
    nothing: only what has enough in common with it is returned."""
    words = words_of(question[:20_000])
    limit = max(1, min(limit, MAX_FOUND))
    async with pool.connection() as conn, conn.transaction():
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT w AS word, ts_lexize(%s::regdictionary, w) AS stems"
                " FROM unnest(%s::text[]) WITH ORDINALITY AS u (w, n) ORDER BY n",
                (dictionary_of(question), words),
            )
            # No stem at all, [], is how a dictionary marks a word like "the".
            asked = [
                either(r["word"], r["stems"] or [])
                for r in await cur.fetchall()
                if r["stems"] != []
            ][:MAX_WORDS]
            if len(asked) < 2:
                return []  # one word doesn't say what the question is
            best = {}
            for share in STEPS:
                await cur.execute(
                    _NEAR,
                    {
                        "asked": asked,
                        "near": _with(share, asked),
                        "workspace": workspace_id,
                        "looked_at": LOOKED_AT,
                        "enough": ENOUGH,
                        "enough_asked": ENOUGH_ASKED,
                        "enough_back": ENOUGH_BACK,
                        "limit": limit,
                    },
                    prepare=False,
                )
                for b in await cur.fetchall():
                    best.setdefault((b["source"], b["source_id"]), b)
                if len(best) >= limit:
                    break
            best = sorted(
                best.values(), key=lambda b: (b["score"], b["made_at"]), reverse=True
            )[:limit]
            if not best:
                return []
            async with tenancy.workspace_scope(conn, workspace_id):
                await cur.execute(
                    "SELECT source, source_id, question, answer, author, made_at"
                    " FROM nettrades_passage WHERE (source, source_id) IN"
                    " (SELECT * FROM unnest(%s::text[], %s::text[]))",
                    ([b["source"] for b in best], [b["source_id"] for b in best]),
                )
                texts = {(r["source"], r["source_id"]): r for r in await cur.fetchall()}
    return [
        texts[key] | {"score": round(float(b["score"]), 2)}
        for b in best
        if (key := (b["source"], b["source_id"])) in texts
    ]
