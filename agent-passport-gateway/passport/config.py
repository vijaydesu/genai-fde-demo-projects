from __future__ import annotations

from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"


def load_agents(path: Path = DATA / "agents.yaml") -> dict[str, dict]:
    return yaml.safe_load(path.read_text())


# Illustrative prices (USD per million tokens) for the small model the agents and the guard use.
PRICE_IN, PRICE_OUT = 1.0, 5.0


def cost(tokens_in: int, tokens_out: int) -> float:
    return (tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1_000_000
