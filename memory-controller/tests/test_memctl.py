from memctl.agent import BASE_TOKENS, MockAgent
from memctl.controller import ACTIONS, FixedTopK, NoMemory, UCBController
from memctl.features import probe
from memctl.runner import OP_TOKENS, act, run
from memctl.store import MemoryStore
from memctl.tasks import Task
from memctl.text import expand, normalize, terms

VPN1 = "The VPN gateway for remote staff is vpn1.northwind.example on port 443."
VPN2 = "The VPN gateway for remote staff is vpn2.northwind.example on port 443."


def store_with(*facts: tuple[str, str, str]) -> MemoryStore:
    s = MemoryStore()
    for k, v, t in facts:
        s.store(k, v, t)
    return s


def test_stemming_and_glossary_rewrite():
    assert normalize("restored") == normalize("restore") == normalize("restores")
    assert "vpn" in expand(terms("How do people working from home tunnel in?"))


def test_store_versions_merge_and_forget():
    s = store_with(("vpn.gateway", "vpn1", VPN1), ("vpn.gateway", "vpn2", VPN2))
    assert [f.version for f in s.facts()] == [1, 2]
    assert s.merge() == 1 and [f.value for f in s.facts()] == ["vpn2"]
    s.forget(s.facts()[0].id)
    assert len(s) == 0


def test_search_returns_only_matching_memories():
    s = store_with(("vpn.gateway", "vpn1", VPN1), ("cache.flush", "make flush-cache", "Flush the Redis cache with make flush-cache."))
    hits = s.search(terms("What host is the VPN gateway?"))
    assert [f.key for f, _ in hits] == ["vpn.gateway"]
    assert s.search(terms("Draft a polite reply declining a meeting")) == []


def test_probe_states():
    s = store_with(("vpn.gateway", "vpn1", VPN1))
    assert probe(s, Task(id="a", kind="recall", q="What host should remote staff use for the VPN gateway?")).key == "raw|c0|r0"
    assert probe(s, Task(id="b", kind="paraphrase", q="How do people working from home tunnel into the company network?")).key == "expanded|c0|r0"
    assert probe(s, Task(id="c", kind="simple", q="Rewrite this paragraph in plain English.")).key == "none|c0|r0"
    s.store("vpn.gateway", "vpn2", VPN2)
    assert probe(s, Task(id="d", kind="recall", q="Which VPN gateway host should remote staff use?")).key == "raw|c1|r0"
    s.store_run("rotate-cert", "Run rotate-cert.", {})
    assert probe(s, Task(id="e", kind="repeat", q="Rotate it again", signature="rotate-cert")).similar


def test_mock_agent_fails_on_conflicting_memories_and_merge_fixes_it():
    s = store_with(("vpn.gateway", "vpn1", VPN1), ("vpn.gateway", "vpn2", VPN2))
    task = Task(id="t", kind="recall", q="Which VPN gateway host should remote staff use?", needs=["vpn.gateway"])
    truth = {"vpn.gateway": "vpn2"}
    assert not MockAgent().run(task, act("retrieve", s, task), truth).success
    assert MockAgent().run(task, act("merge", s, task), truth).success


def test_reuse_finishes_a_repeat_task_in_one_step():
    s = MemoryStore()
    s.store_run("rotate-cert", "Run rotate-cert: used certbot-renew; freeze window checked.", {"cert.renewal": "certbot-renew"})
    task = Task(id="t", kind="repeat", q="Rotate the TLS certificate", needs=["cert.renewal"], signature="rotate-cert", steps=3)
    out = MockAgent().run(task, act("reuse", s, task), {"cert.renewal": "certbot-renew"})
    assert out.success and out.steps == 1 and out.input_tokens < BASE_TOKENS * 3


def test_ucb_tries_every_action_then_exploits():
    c = UCBController()
    tried = []
    for _ in ACTIONS:
        a = c.choose("s")
        tried.append(a)
        c.update("s", a, 1.0 if a == "reuse" else 0.0)
    assert tried == list(ACTIONS)
    for _ in range(30):
        a = c.choose("s")
        c.update("s", a, 1.0 if a == "reuse" else 0.0)
    assert c.best("s") == "reuse" and c.table["s"]["reuse"].n > 20


def test_baselines():
    assert NoMemory().choose("x") == "skip" and FixedTopK().choose("x") == "retrieve"
    assert OP_TOKENS["skip"] == OP_TOKENS["retrieve"] == 0 < OP_TOKENS["requery"] < OP_TOKENS["merge"]


def test_controller_learns_and_beats_fixed_top3():
    ctl = UCBController()
    learned = run(ctl, 6)[-1]
    top3 = run(FixedTopK(), 1)[0]
    none = run(NoMemory(), 1)[0]
    assert learned.success_rate == 1.0 and top3.success_rate < 0.9 and none.success_rate == 0.5
    assert learned.tokens_per_task < top3.tokens_per_task and learned.cost_per_solved < top3.cost_per_solved
    assert {s: ctl.best(s) for s in ("none|c0|r0", "raw|c0|r0", "expanded|c0|r0", "raw|c1|r0", "raw|c0|r1")} == {
        "none|c0|r0": "skip", "raw|c0|r0": "retrieve", "expanded|c0|r0": "requery", "raw|c1|r0": "merge", "raw|c0|r1": "reuse"}


def test_runs_are_deterministic_and_traced(tmp_path):
    trace = tmp_path / "trace.jsonl"
    a = [r.summary() for r in run(UCBController(), 3, trace=trace)]
    b = [r.summary() for r in run(UCBController(), 3)]
    assert a == b
    lines = trace.read_text().splitlines()
    assert len(lines) == 3 * 32 and '"action"' in lines[0]
