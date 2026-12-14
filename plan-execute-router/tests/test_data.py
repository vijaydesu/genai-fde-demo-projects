"""The workload must keep the properties the evals and the deck rely on."""
from pxrouter.plan import Plan, PlanStep
from pxrouter.tasks import load_tasks

TASKS = load_tasks()


def traps(kind: str) -> list[tuple[str, str]]:
    return [(t.id, s.id) for t in TASKS for s in t.steps if s.trap == kind]


def test_workload_shape():
    assert len(TASKS) == 12 and len({t.id for t in TASKS}) == 12
    assert sum(len(t.steps) for t in TASKS) == 40
    assert (len(traps("hard")), len(traps("surprise")), len(traps("choice")), len(traps("flaky"))) == (7, 4, 3, 2)


def test_four_tasks_have_no_real_trap():
    clean = [t.id for t in TASKS if all(s.trap in (None, "flaky") for s in t.steps)]
    assert clean == ["t01", "t02", "t03", "t04"]


def test_trap_fields_are_complete():
    for t in TASKS:
        for s in t.steps:
            if s.trap == "surprise": assert s.got, (t.id, s.id)
            if s.trap == "choice": assert len(s.options) >= 2 and s.answer in s.options, (t.id, s.id)
            if s.trap != "hard": assert not s.splittable, (t.id, s.id)


def test_t12_needs_more_hand_backs_than_the_cap():
    t12 = next(t for t in TASKS if t.id == "t12")
    assert sum(s.trap in ("hard", "surprise", "choice") for s in t12.steps) == 4


def test_every_task_is_a_valid_typed_plan():
    for t in TASKS:
        Plan(task_id=t.id, steps=[PlanStep(id=s.id, tool=s.tool, does=s.does) for s in t.steps])
