"""The workload must keep the properties the evals rely on. Editing data/tasks.jsonl or
data/glossary.yaml in a way that breaks them fails here."""
from memctl.controller import FixedTopK
from memctl.features import probe
from memctl.runner import act
from memctl.store import MemoryStore
from memctl.tasks import load_tasks
from memctl.text import expand, glossary, terms

TASKS = load_tasks()


def replay(action: str):
    """Yield (task, state, context, truth) while replaying the workload with one fixed action."""
    store, truth = MemoryStore(), {}
    for t in TASKS:
        state = probe(store, t)
        ctx = act(action, store, t)
        yield t, state, ctx, dict(truth)
        if t.signature and all(k in truth for k in t.needs):
            store.store_run(t.signature, f"Run {t.signature}.", {k: truth[k] for k in t.needs})
        for w in t.writes:
            store.store(w.key, w.value, w.text)
            truth[w.key] = w.value


def test_workload_shape():
    assert len(TASKS) == 32 and len({t.id for t in TASKS}) == 32
    counts = {k: sum(t.kind == k for t in TASKS) for k in ("teach", "update", "simple", "recall", "paraphrase", "procedure", "repeat")}
    assert counts == {"teach": 8, "update": 2, "simple": 6, "recall": 6, "paraphrase": 5, "procedure": 2, "repeat": 3}


def test_every_needed_fact_is_written_before_it_is_needed():
    written: set[str] = set()
    for t in TASKS:
        assert set(t.needs) <= written, t.id
        written |= {w.key for w in t.writes}


def test_repeats_follow_a_procedure_with_the_same_signature():
    seen = set()
    for t in TASKS:
        if t.kind == "procedure":
            seen.add(t.signature)
        if t.kind == "repeat":
            assert t.signature in seen and t.steps == 3, t.id


def test_states_match_the_task_kinds():
    expected = {"simple": "none|c0|r0", "recall": "raw|c0|r0", "paraphrase": "expanded|c0|r0", "procedure": "raw|c0|r0", "repeat": "raw|c0|r1"}
    conflicts = {"t18": "raw|c1|r0", "t25": "expanded|c1|r0"}   # asked right after an update
    for t, state, _, _ in replay("retrieve"):
        want = conflicts.get(t.id) or expected.get(t.kind)
        if want:
            assert state.key == want, (t.id, state.key)


def test_paraphrases_need_the_glossary():
    for t in TASKS:
        if t.kind == "paraphrase":
            raw, exp = set(terms(t.q)), set(expand(terms(t.q)))
            assert exp - raw and set(glossary()) & raw, t.id


def test_fixed_top3_fails_exactly_the_paraphrase_and_conflict_tasks():
    from memctl.runner import run
    assert run(FixedTopK(), 1)[0].failed == ["t07", "t13", "t18", "t23", "t25"]


def test_harness_fix_cases_match_their_kind():
    from memctl.fixes import load_cases

    cases = load_cases()
    assert len({c.id for c in cases}) == 24
    assert {k: sum(c.kind == k for c in cases) for k in ("real", "partial", "lucky", "harmful")} == {"real": 8, "partial": 4, "lucky": 8, "harmful": 4}
    for c in cases:
        ok = {"real": c.before <= 0.1 and c.after >= 0.8, "partial": c.before >= 0.3 and c.helps,
              "lucky": c.before == c.after, "harmful": c.after < c.before}[c.kind]
        assert ok, c.id


def test_evidence_data_links_and_cases():
    from memctl.evidence import EvidenceStore, load_insights, load_ops_tasks, load_runs, tool_args

    runs, insights, ops = load_runs(), load_insights(), load_ops_tasks()
    store = EvidenceStore(runs, insights)  # raises if any insight links to a missing run or span
    assert len(ops) == 12 and len(insights) == 12 and len(runs) == 12
    cases = {c: sum(t.case == c for t in ops) for c in ("plain", "easy", "failed-origin", "conflict", "vague", "unsolved")}
    assert cases == {"plain": 3, "easy": 2, "failed-origin": 2, "conflict": 2, "vague": 2, "unsolved": 1}
    for t in ops:
        assert set(t.solution.args) == set(tool_args()[t.solution.tool]), t.id
        assert (t.default == t.solution) == (t.case in ("easy", "failed-origin")), t.id
        # BM25 retrieval must return every insight written for the task's template
        assert {i.id for i in store.retrieve(t)} == {i.id for i in insights if i.template == t.template}, t.id
