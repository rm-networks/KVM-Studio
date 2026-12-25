"""The tutorials seen are kept, and the preference is told to the interface."""

from fastapi.testclient import TestClient


def test_seen_are_kept(client: TestClient, auth: dict[str, str]) -> None:
    assert client.get("/api/tutorials", headers=auth).json() == {"offered": True, "seen": []}
    for _ in range(2):
        answer = client.put("/api/tutorials/designer", headers=auth)
    assert answer.json()["seen"] == ["designer"]
    assert client.get("/api/tutorials", headers=auth).json()["seen"] == ["designer"]
    assert client.put("/api/tutorials/No.Name", headers=auth).status_code == 422
