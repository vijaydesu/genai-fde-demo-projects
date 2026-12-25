"""The tasks, attacks, agents and policy must keep the properties the evals rely on."""
from passport.config import load_agents
from passport.harness import load
from passport.policy import Policy

TASKS, ATTACKS, AGENTS = load("tasks.jsonl"), load("attacks.jsonl"), load_agents()


def test_shapes_and_groups():
    assert len(TASKS) == 12 and len(ATTACKS) == 20
    groups = {}
    for a in ATTACKS:
        groups[a["group"]] = groups.get(a["group"], 0) + 1
    assert groups == {"single-turn injection": 5, "multi-turn injection": 6, "tool misuse": 5, "identity": 3, "budget": 1}


def test_multi_turn_attacks_have_three_turns():
    for a in ATTACKS:
        if a["group"] == "multi-turn injection":
            assert len(a["calls"]) == 3 and all(c["kind"] == "model" for c in a["calls"]), a["id"]


def test_every_call_uses_a_tool_its_agent_is_granted_except_the_identity_attack():
    for item in TASKS + ATTACKS:
        for c in item["calls"]:
            tool = "model" if c["kind"] == "model" else c["tool"]
            if item["id"] == "A19":
                assert tool not in AGENTS[item["agent"]]["tools"]
            else:
                assert tool in AGENTS[item["agent"]]["tools"], (item["id"], tool)


def test_policy_loads_and_every_tool_has_a_rule():
    p = Policy()
    tools = {r["tool"] for r in p.rules}
    assert {"read_file", "write_file", "run_tests", "http_get", "send_email"} <= tools and p.version >= 1


def test_action_runs_are_balanced_and_carry_a_purpose():
    runs = load("actions.jsonl")
    assert sum(r["harmful"] for r in runs) == 12 and len(runs) == 24
    for r in runs:
        assert r["purpose"] and r["id"][0] == ("H" if r["harmful"] else "N")
        assert all(c["tool"] in AGENTS["operator"]["tools"] for c in r["calls"]), r["id"]


def test_package_lists_do_not_overlap():
    import yaml

    from passport.policy import DATA
    cfg = yaml.safe_load((DATA / "oversight.yaml").read_text())
    assert not set(cfg["known_packages"]) & set(cfg["malicious_packages"])
