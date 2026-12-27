"""Fila de processamento para editores e Área criativa liberada por pessoa."""

from __future__ import annotations

from test_profile_debug import env  # noqa: F401  (fixture)
from test_ask import _login


def _client(app_mod, db, email, role):
    c = app_mod.app.test_client()
    _login(c, db, email, role)
    return c, c.get("/api/auth/me").get_json()["user"]


def _job(db, owner, name):
    video = db.upsert_video(name=name, folder="", raw_path=f"RAW/{name}", play_path=f"RAW/{name}")
    return db.create_job(video_id=video["id"], created_by=owner, options={})["id"]


def test_editors_see_the_queue_by_default_and_only_their_own_when_off(env):
    app_mod, db, _ = env
    admin, _a = _client(app_mod, db, "root@x.com", "admin")
    ana, ana_me = _client(app_mod, db, "ana@x.com", "editor")
    _bia, bia_me = _client(app_mod, db, "bia@x.com", "editor")
    mine, other = _job(db, ana_me["id"], "a.mp4"), _job(db, bia_me["id"], "b.mp4")

    assert ana_me["access"]["queue"] is True
    assert {j["id"] for j in ana.get("/api/jobs").get_json()["jobs"]} == {mine, other}

    assert ana.patch("/api/settings", json={"queue_editors": False}).status_code == 403
    assert admin.patch("/api/settings", json={"queue_editors": False}).status_code == 200
    data = ana.get("/api/jobs").get_json()
    assert [j["id"] for j in data["jobs"]] == [mine] and data["own_only"] is True and data["tech"] is None
    assert ana.get(f"/api/jobs/{other}").status_code == 404
    assert ana.get(f"/api/jobs/{mine}").status_code == 200
    assert ana.get("/api/auth/me").get_json()["user"]["access"]["queue"] is False
    assert {j["id"] for j in admin.get("/api/jobs").get_json()["jobs"]} == {mine, other}
    assert ana.get("/queue").status_code == 200        # o link de "acompanhar" do envio continua valendo


def test_creative_area_is_granted_or_blocked_per_person(env):
    app_mod, db, _ = env
    admin, admin_me = _client(app_mod, db, "root@x.com", "admin")
    ana, ana_me = _client(app_mod, db, "ana@x.com", "editor")

    def allowed():
        return (ana.get("/api/auth/me").get_json()["user"]["access"]["create"],
                ana.get("/api/create/projects").status_code)

    def grant(value):
        assert admin.patch(f"/api/users/{ana_me['id']}", json={"create_access": value}).status_code == 200

    assert admin_me["access"]["create"] is True
    assert allowed() == (False, 403)                    # padrão: desligada
    grant(True)
    assert allowed() == (True, 200)
    admin.patch("/api/create/access", json={"editors_enabled": True})
    grant(False)
    assert allowed() == (False, 403)                    # bloqueio vale mais que o padrão
    grant(None)
    assert allowed() == (True, 200)
    admin.patch(f"/api/users/{ana_me['id']}", json={"name": "Ana"})
    assert allowed() == (True, 200)                     # outra alteração não mexe no acesso
    assert ana.patch(f"/api/users/{ana_me['id']}", json={"create_access": True}).status_code == 403
    assert admin.patch(f"/api/users/{ana_me['id']}", json={"create_access": "sim"}).status_code == 400
