from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

COMMIT = "5a18156dd282867d486584f1c4300e378d66e808"


def test_build_version_is_public_and_returns_the_commit(settings_overrides):
    settings_overrides["build_commit"] = COMMIT
    # No session cookie: the deployment calls it without logging in
    r = client.get("/meta/version")
    assert r.status_code == 200
    assert r.json() == {"data": {"commit": COMMIT}, "errors": [], "status": "success"}


def test_build_version_commit_is_null_when_the_build_does_not_know_it(settings_overrides):
    r = client.get("/meta/version")
    assert r.json()["data"] == {"commit": None}


def test_build_version_is_not_cached(settings_overrides):
    # A cached answer could show the old commit after a deploy
    assert client.get("/meta/version").headers["Cache-Control"] == "no-store"
