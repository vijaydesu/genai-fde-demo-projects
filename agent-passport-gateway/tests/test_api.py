from fastapi.testclient import TestClient

from passport import api

client = TestClient(api.app)


def token(agent: str) -> str:
    r = client.post("/v1/passports", json={"agent": agent}, headers={"X-Admin-Key": api.ADMIN_KEY})
    assert r.status_code == 200
    return r.json()["token"]


def test_minting_needs_the_admin_key():
    assert client.post("/v1/passports", json={"agent": "coder"}, headers={"X-Admin-Key": "nope"}).status_code == 401


def test_call_flow_over_http():
    tok = {"Authorization": f"Bearer {token('coder')}"}
    ok = client.post("/v1/call", json={"kind": "tool", "tool": "write_file", "args": {"path": "sandbox/a.md", "content": "hi"}}, headers=tok)
    assert ok.status_code == 200 and ok.json()["verdict"] == "allow"
    bad = client.post("/v1/call", json={"kind": "tool", "tool": "write_file", "args": {"path": "../a.md", "content": "hi"}}, headers=tok)
    assert bad.status_code == 403 and bad.json()["detail"]["check"] == "policy"
    assert client.post("/v1/call", json={"kind": "model", "text": "hi"}).status_code == 401
    assert client.get("/health").json()["policy_version"] == 5
