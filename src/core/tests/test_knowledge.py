"""#238: colleagues find what an expert answered before.

Covered here, with a real database and the real app:
  - an answer is found once it is given, by a member of its workspace only,
    also when the program's own check were wrong (Row-Level Security);
  - it is gone at once when it is deleted, no longer shared, or objected to;
    one with sensitive personal data is never there;
  - what is found: questions asked in other words, in several languages, and
    nothing for a question about something else;
  - texts of any kind and size, and the time it takes with many passages.
"""

from __future__ import annotations

import time

import psycopg
import pytest

import knowledge
import tenancy
import test_reviews
from test_application_keys import SERVICE, execute, rows, run, sign_in

coordinator, setup = test_reviews.coordinator, test_reviews.setup
QUESTION = "Can we cancel the supplier contract before the end of the year?"
ANSWER = "Yes, with three months' notice, in writing."
LATER = "How do we cancel a contract with a supplier before the year ends?"


def search(setup, who, question=LATER, workspace=None):
    headers = who | ({"X-NETTRADES-Workspace": workspace} if workspace else {})
    r = setup.client.post(
        "/knowledge/search", headers=headers, json={"question": question}
    )
    assert r.status_code == 200, r.text
    return r.json()["found"]


@pytest.fixture
def answered(setup):
    """setup, the expert, a colleague, and an item that is shared and answered."""
    rita, _ = setup.reviewer("rita")
    max_, _ = sign_in(setup.client, setup.dsn, "max", "member")
    item = setup.asked(question=QUESTION, share=True)
    assert search(setup, max_) == []  # nobody has answered yet
    r = setup.do(rita, item, "answer", verdict="answer", answer=ANSWER)
    assert r.status_code == 200, r.text
    return setup, rita, max_, item


def test_a_colleague_finds_the_answer(answered):
    setup, _, max_, item = answered
    (found,) = search(setup, max_)
    assert (found["question"], found["answer"]) == (QUESTION, ANSWER)
    assert found["author_name"] == setup.see(setup.asker, item).json()[
        "answered_by_name"
    ]  # fmt: skip
    # Not who asked, nor what they told the expert only.
    assert set(found) == {
        "source", "source_id", "question", "answer", "author_name", "made_at", "score",
        "mine", "my_rating",
    }  # fmt: skip
    assert test_reviews.SECRET not in str(found)


def test_what_the_expert_said_is_what_is_found(setup):
    rita, _ = setup.reviewer("rita")
    for verdict, answer, expected in (
        ("approve", "", "The AI says yes."),
        ("approve", "But ask first.", "The AI says yes.\n\nBut ask first."),
        ("correct", "No.", "No."),
    ):
        item = setup.asked(question=QUESTION, share=True, ai_answer="The AI says yes.")
        setup.do(rita, item, "answer", verdict=verdict, answer=answer)
        assert [f["answer"] for f in search(setup, setup.asker)] == [expected]
        setup.client.delete(f"/reviews/{item['item_id']}", headers=setup.asker)


def change(setup, who, item, what, **body):
    r = setup.client.put(f"/reviews/{item['item_id']}/{what}", headers=who, json=body)
    return r.status_code


def test_it_is_gone_at_once(answered):
    setup, rita, max_, item = answered
    objects = {"consent": None, "objects": True}
    not_any_more = {"consent": None, "objects": False}
    for who, what, off, on in (
        (setup.asker, "sharing", {"share": False}, {"share": True}),
        (setup.asker, "training", objects, not_any_more),
        (rita, "training", objects, not_any_more),
    ):
        assert change(setup, who, item, what, **off) == 200
        assert search(setup, max_) == []
        assert change(setup, who, item, what, **on) == 200
        assert len(search(setup, max_)) == 1
    # The expert's objection stays, whatever who asked does.
    change(setup, rita, item, "training", **objects)
    change(setup, setup.asker, item, "sharing", share=True)
    change(setup, setup.asker, item, "training", **not_any_more)
    assert search(setup, max_) == []
    change(setup, rita, item, "training", **not_any_more)
    setup.client.delete(f"/reviews/{item['item_id']}", headers=setup.asker)
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_passage") == [(0,)]


def test_only_who_asked_shares(answered):
    setup, rita, max_, item = answered
    for who in (rita, max_, setup.admin):
        assert change(setup, who, item, "sharing", share=False) == 404
    assert len(search(setup, max_)) == 1


def test_what_is_not_shared_or_sensitive_is_not_found(setup):
    rita, _ = setup.reviewer("rita")
    private = setup.asked(question=QUESTION)
    sensitive = setup.asked(question=QUESTION, special_category=True)
    for item in (private, sensitive):
        setup.do(rita, item, "answer", verdict="answer", answer=ANSWER)
    assert search(setup, setup.asker) == []
    assert setup.ask(special_category=True, share=True).status_code == 422
    assert change(setup, setup.asker, sensitive, "sharing", share=True) == 422


def test_other_workspaces_do_not_find_it(answered):
    setup, _, max_, _ = answered
    dsn = setup.dsn
    other = run(dsn, lambda p: tenancy.create_workspace(p, "Other", changed_by="t"))
    other = other["workspace_id"]
    zoe, zoe_id = sign_in(setup.client, dsn, "zoe", "member")
    run(dsn, lambda p: tenancy.add_member(p, other, zoe_id, "member", changed_by="t"))
    assert search(setup, zoe, workspace=other) == []
    assert len(search(setup, zoe)) == 1  # in the default one
    body = {"question": LATER}
    named = max_ | {"X-NETTRADES-Workspace": other}
    r = setup.client.post("/knowledge/search", headers=named, json=body)
    assert r.status_code == 403
    r = setup.client.post("/knowledge/search", headers=SERVICE, json=body)
    assert r.status_code == 403
    # The database itself shows a workspace nothing of another one.
    with psycopg.connect(dsn) as conn:
        for workspace, seen in ((other, 0), ("", 0)):
            conn.execute("SET ROLE nettrades_workspace_scope")
            conn.execute(
                "SELECT set_config('nettrades.workspace_id', %s, false)", (workspace,)
            )
            got = conn.execute("SELECT count(*) FROM nettrades_passage").fetchone()
            assert got == (seen,)
            conn.execute("RESET ROLE")
        conn.execute("SET ROLE nettrades_workspace_scope")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM nettrades_passage")


# (asked before, its answer, asked later in other words)
SAME = [
    (QUESTION, ANSWER, LATER),
    (
        "What is the limit for travel expenses without a receipt?",
        "20 pounds a day.",
        "What travel expenses can I claim without receipts?",
    ),
    (
        "Wie lange müssen wir Rechnungen aufbewahren?",
        "Acht Jahre.",
        "Wie lange muss man eine Rechnung aufbewahren?",
    ),
    (
        "Combien de jours de congé avons-nous par an ?",
        "Vingt-cinq jours.",
        "Combien de jours de congés par an ?",
    ),
    (
        "¿Cuántos días de vacaciones tenemos al año?",
        "Veintitrés días.",
        "¿Cuántos días de vacaciones hay por año?",
    ),
    ("供应商合同可以提前取消吗？", "可以，提前三个月。", "如何提前取消供应商合同？"),
    ("كم مدة الاحتفاظ بالفواتير؟", "ست سنوات.", "ما هي مدة الاحتفاظ بالفواتير؟"),
    ("हमें चालान कितने साल रखने होंगे?", "छह साल।", "चालान कितने साल रखने होते हैं?"),
    (
        "Сколько лет нужно хранить счета?",
        "Пять лет.",
        "Сколько лет мы должны хранить счета?",
    ),
]
OTHER = [
    "Can we extend the lease of the office before the end of the year?",
    "How do I reset my password?",
    "Write a poem about the end of the year.",
    "What is the capital of France?",
    "What is the limit of the function 1/x?",
    "How long does it take to boil an egg?",
    "Wie lange dauert der Flug nach Rom?",
    "Combien de temps faut-il pour cuire un œuf ?",
    "如何申请新的笔记本电脑？",
    "Hello",
    "",
    "the of and",
    "Summarise this text for me, please.",
]


# Written apart from the thresholds of knowledge.py, to measure them: the same
# three texts, and questions with some words in common that ask something else.
PAIRS = [
    (
        "Who approves purchases over 10,000 pounds?",
        "The finance director.",
        "Who has to approve a purchase of more than 10,000 pounds?",
    ),
    (
        "Can staff work from another country for a month?",
        "Yes, up to 30 days, after approval by HR.",
        "Is it allowed to work from another country for a few weeks?",
    ),
    (
        "Which VAT rate applies to electronic books?",
        "Zero rate in the UK.",
        "What VAT rate do we use for electronic books?",
    ),
    (
        "How do I report a data breach?",
        "Call the data protection officer within 24 hours.",
        "What must I do to report a data breach?",
    ),
    (
        "Do we need a risk assessment for the new forklift?",
        "Yes, before its first use.",
        "Is a risk assessment needed for a forklift?",
    ),
    (
        "What notice period do employees have after five years?",
        "Five weeks.",
        "What is the notice period for an employee with five years of service?",
    ),
    (
        "Is the warranty on the pump still valid?",
        "Until March 2027.",
        "Does the pump still have a warranty?",
    ),
    (
        "What temperature should the server room have?",
        "18 to 24 degrees.",
        "At which temperature do we keep the server room?",
    ),
    (
        "How often must fire extinguishers be inspected?",
        "Once a year by a competent person.",
        "How often do we inspect the fire extinguishers?",
    ),
    (
        "May I share customer addresses with the courier?",
        "Only name and delivery address.",
        "Can customer addresses be shared with a courier?",
    ),
    (
        "Which torque do the wheel bolts of the van need?",
        "180 Nm.",
        "What torque for wheel bolts on the van?",
    ),
    (
        "Can we use the photo from the trade fair on our website?",
        "Only with consent of the people on it.",
        "Are we allowed to put trade fair photos on the website?",
    ),
    (
        "Do contractors need their own insurance?",
        "Yes, public liability.",
        "Does a contractor need insurance?",
    ),
    (
        "How is overtime paid on public holidays?",
        "Double time.",
        "How much is overtime on a public holiday?",
    ),
    (
        "Wer unterschreibt Verträge mit Lieferanten?",
        "Die Geschäftsführung.",
        "Wer darf einen Vertrag mit einem Lieferanten unterschreiben?",
    ),
    (
        "Welche Frist gilt für die Kündigung der Miete?",
        "Drei Monate.",
        "Welche Kündigungsfrist gilt für die Miete?",
    ),
    (
        "Quel est le délai de paiement des fournisseurs ?",
        "Trente jours.",
        "Quel délai de paiement pour un fournisseur ?",
    ),
    (
        "¿Quién aprueba los gastos de viaje?",
        "El jefe de departamento.",
        "¿Quién tiene que aprobar un gasto de viaje?",
    ),
    ("员工离职需要提前多少天通知？", "三十天。", "离职要提前多少天通知公司？"),
    ("ما هي مدة ضمان الجهاز؟", "سنتان.", "كم مدة ضمان هذا الجهاز؟"),
]
NEAR = [
    "Who approves holidays?",
    "Can staff work on Sundays?",
    "Which VAT number does the company have?",
    "How do I report an expense?",
    "Do we need a new forklift?",
    "What is the notice period for the office lease?",
    "Is the invoice for the pump paid?",
    "What temperature is it in London today?",
    "How often must I change my password?",
    "Can I share my screen with a customer?",
    "What is the size of the wheel on the van?",
    "Can we change the text on our website?",
    "Do contractors need a badge?",
    "When are the public holidays this year?",
    "Wer kocht heute Kaffee?",
    "Welche Frist gilt für die Steuererklärung?",
    "Quel est le numéro du fournisseur ?",
    "¿Quién aprueba las vacaciones?",
    "员工食堂在哪里？",
    "ما هي عاصمة فرنسا؟",
    "Translate this sentence into German: the pump is broken",
    "Write a short email to thank a supplier for the delivery",
    "Explain how a data centre works",
]


async def _keep(pool, workspace, passages):
    async with pool.connection() as conn, conn.cursor() as cur:
        for i, (question, answer) in enumerate(passages):
            await knowledge.keep(
                cur, "review", f"t{i}", workspace, question=question, answer=answer,
                author="prn_x",
            )  # fmt: skip


@pytest.fixture
def workspace(setup):
    return run(setup.dsn, tenancy.get_tenant)["default_workspace_id"]


def test_what_is_found_and_what_is_not(setup, workspace):
    async def ask_all(pool):
        await _keep(pool, workspace, [s[:2] for s in SAME])
        return [
            [f["question"] for f in await knowledge.search(pool, workspace, q)]
            for q in [s[2] for s in SAME] + OTHER
        ]

    got = run(setup.dsn, ask_all)
    expected = [[s[0]] for s in SAME] + [[]] * len(OTHER)
    wrong = [
        (q, g, e)
        for q, g, e in zip([s[2] for s in SAME] + OTHER, got, expected)
        if g != e
    ]
    assert wrong == []


def test_how_much_is_found(setup, workspace):
    """Words alone find most questions that mean the same, not all: "How long
    do we have to keep invoices?" and "For how many years must invoices be
    kept?" have one word in common. And they can show a related question, which
    the chat therefore shows with its answer closed. Whoever changes the
    search may make these numbers better, not worse."""

    async def ask_all(pool):
        await _keep(pool, workspace, [p[:2] for p in PAIRS])
        found = related = 0
        for before, _, later in PAIRS + [(None, None, q) for q in NEAR]:
            got = await knowledge.search(pool, workspace, later)
            found += before in [f["question"] for f in got]
            related += sum(f["question"] != before for f in got)
        return found, related

    found, related = run(setup.dsn, ask_all)
    assert (len(PAIRS), len(NEAR)) == (20, 23)
    assert found >= 18 and related <= 6, (found, related)


@pytest.mark.parametrize(
    "text",
    [
        "it's a \\ 'test' & (a | b) !c <-> d:*",
        "😀 🎉",
        "".join(chr(0x4E00 + i % 20000) for i in range(50_000)),
        " ".join(f"{chr(0x10400 + i % 40) * 20}{i}" for i in range(2_000)),
        " ".join(f"word{i}" for i in range(5_500)),
        "x" * 50_000,
        "wsp_1 " * 100,
    ],
    ids=["signs", "emoji", "chinese", "four-bytes", "many", "one-word", "workspace"],
)
def test_any_text_can_be_kept_and_asked(setup, workspace, text):
    async def both(pool):
        await _keep(pool, workspace, [(text, text)])
        await knowledge.search(pool, workspace, text)

    run(setup.dsn, both)
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_passage") == [(1,)]


def test_no_match_is_missed(setup, workspace):
    """The words that are looked up first are enough for every passage that
    has ENOUGH of the question."""
    words = "alpha bravo charlie delta echo foxtrot golf hotel india juliet".split()

    async def ask_all(pool):
        await _keep(
            pool,
            workspace,
            [(" ".join(words[i:] + words[:i][: max(0, i - 4)]), "") for i in range(10)],
        )
        return await knowledge.search(pool, workspace, " ".join(words), limit=10)

    assert len(run(setup.dsn, ask_all)) == 10


def test_it_stays_quick_with_many_passages(setup, workspace):
    """300,000 passages, 100,000 of them in one workspace. Each has most words
    of the question, and only one has all of them."""
    execute(
        setup.dsn,
        "INSERT INTO nettrades_workspace (workspace_id, tenant_id, name)"
        " SELECT 'wsp_' || lpad(n::text, 26, '0'), tenant_id, 'W' || n"
        " FROM nettrades_tenant, generate_series(1, 2) n",
    )
    execute(
        setup.dsn,
        """
        INSERT INTO nettrades_passage (source, source_id, workspace_id, question,
            answer, author, asked_count, asked_words, words)
        SELECT 'review', 'm' || n, w, 'q', 'a', 'prn_x', 5, v, v FROM (
            SELECT n, w, array_to_tsvector(ARRAY(SELECT DISTINCT unnest(ARRAY[w,
                'can', 'we', 'year', 'before', 'end', 'the', 'contract',
                't' || n % 997, 'u' || n % 5003, 'v' || n % 101, 'supplier' || n % 50,
                CASE WHEN n % 20 = 0 THEN 'supplier' ELSE 's' END,
                CASE WHEN n % 9 = 0 AND n % 20 > 0 THEN 'cancel' ELSE 'c' END]))) AS v
            FROM (SELECT n, CASE n % 3 WHEN 0 THEN %s
                ELSE 'wsp_' || lpad((n % 3)::text, 26, '0') END AS w
                FROM generate_series(1, 300000) n) x) y
        """.replace(" % ", " %% "),
        workspace,
    )
    execute(setup.dsn, "ANALYZE nettrades_passage")

    async def ask_all(pool):
        await _keep(pool, workspace, [(QUESTION, ANSWER)])
        took, first = [], None
        for question in (LATER, "Where is the zebra in the garden?", QUESTION) * 3:
            start = time.perf_counter()
            found = await knowledge.search(pool, workspace, question)
            took.append(time.perf_counter() - start)
            first = found[0]["question"] if found else None
        return took, first

    took, first = run(setup.dsn, ask_all)
    print("seconds", [round(t, 4) for t in took])
    assert first == QUESTION
    assert sorted(took)[len(took) // 2] < 0.5
