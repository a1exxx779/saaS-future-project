"""Rollbacks as pull requests (v5 roadmap item 11, part B): what the agent says about the versions, and what becomes of it in Git."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

import app.agent.push_agent as agent
from app.services import version_history
from app.services.rollback_in_git import going_back, images_text, title_of
from tests.test_v5_item11_pull_requests import WEB, client, cluster, events, listed, oom  # noqa: F401 (cluster is a fixture)

SECRET = "ghp_0123456789abcdefghijABCDEFGHIJ012345"


# ------------------------------------------------------------------------------------------------------- the agent


def template(image="shop/web:1", labels=None, annotations=None, init=None, **container):
    spec = {"containers": [{"name": "app", "image": image, **container}, {"name": "side", "image": "envoy:3"}]}
    if init:
        spec["initContainers"] = [{"name": "migrate", "image": init}]
    return {"metadata": {"labels": {"app": "web", **(labels or {})}, "annotations": annotations or {}}, "spec": spec}


@pytest.mark.parametrize("other, differs", [
    (template("shop/web:2"), []),
    (template(annotations={agent.RESTARTED_AT_ANNOTATION: "now"}, labels={"pod-template-hash": "abc"}), []),
    (template(env=[{"name": "TOKEN", "value": SECRET}], command=["sh", "-c", SECRET]), ["container:app:command", "container:app:env"]),
    (template(labels={"version": "2"}, annotations={"checksum/config": "b"}), ["annotation:checksum/config", "label:version"]),
    (template(init="shop/web:1"), ["pod:initContainers"]),
    ({**template(), "spec": {**template()["spec"], "volumes": [{"name": "v"}], "nodeSelector": {"a": "b"}}}, ["pod:nodeSelector", "pod:volumes"]),
], ids=["only the image", "a restart", "settings", "labels", "a new container", "the pod"])
def test_the_agent_names_what_differs_and_never_what_it_is_set_to(other, differs):
    assert agent.template_differences(template(), other) == agent.template_differences(other, template()) == differs


def test_many_labels_dont_hide_that_a_setting_differs():
    other = template(annotations={f"a{n}": "x" for n in range(50)}, env=[{"name": "A"}])
    named = agent.template_differences(template(), other)
    assert len(named) == agent.MAX_DIFFERENCES and named[0] == "container:app:env"


def test_the_agent_lists_the_images_of_the_kept_versions(monkeypatch):
    def replicaset(revision, pod):
        return {"metadata": {"labels": {"pod-template-hash": f"h{revision}"}, "annotations": {agent.REVISION_ANNOTATION: str(revision)},
                             "ownerReferences": [{"kind": "Deployment", "name": "web", "controller": True}]}, "spec": {"template": pod}}

    sets = [replicaset(9, template("shop/web:1", init="shop/web:1", env=[{"name": "TOKEN", "value": SECRET}])),
            replicaset(10, template("shop/web:2", init="shop/web:2"))]
    monkeypatch.setattr(agent, "_kubectl_get", lambda args: {"items": sets})
    versions = agent.deployment_versions({"metadata": {"name": "web"}, "spec": {"selector": {"matchLabels": {"app": "web"}}}}, "shop")
    assert [(v["revision"], v["images"], v["differs"]) for v in versions] == [
        ("10", {"app": "shop/web:2", "side": "envoy:3", "migrate": "shop/web:2"}, []),
        ("9", {"app": "shop/web:1", "side": "envoy:3", "migrate": "shop/web:1"}, ["container:app:env"])]
    assert SECRET not in json.dumps(versions) and set(versions[0]) == {"revision", "version", "pod_hash", "images", "differs"}


# ------------------------------------------------------------------------------------------------- what the server keeps


@pytest.mark.parametrize("stored", [None, "", "null", "[]", "{}", "x", '{"images": [], "differs": 3}', '{"images": ["x"], "differs": []}'])
def test_what_cant_be_read_is_no_change(stored):
    assert going_back(stored) is None and images_text(stored) == ""


@pytest.mark.parametrize("change", [
    {"versions": None}, {"versions": []}, {"version": "v3"}, {"back": "4"},
    {"versions": [{"version": "v2", "revision": "2"}, {"version": "v1", "revision": "1"}]},
], ids=["none reported", "none kept", "changing right now", "another revision", "an agent before 1.23.0"])
def test_without_the_images_there_is_nothing_to_keep(change):
    dep = {"version": "v2", "versions": KEPT, **change}
    assert version_history.rollback_change(dep, {"revision": change.get("back", "1"), "worked": True}) is None


@pytest.mark.parametrize("images, title", [
    ({"app": ("shop/web:2", "shop/web:1")}, "Roll web back to 1"),
    ({"app": ("shop/web:2", "shop/web:1"), "migrate": ("shop/web:2", "shop/web:1")}, "Roll web back to 1"),
    ({"app": ("shop/web:2", "shop/web@sha256:ab")}, "Roll web back to its earlier image"),
    ({"app": ("shop/web:2", "old/web:2")}, "Roll web back to its earlier image"),
    ({"app": ("shop/web:2", "shop/web:1"), "side": ("envoy:3", "envoy:2")}, "Roll web back to its earlier images"),
], ids=["a tag", "the same one twice", "a digest", "another registry", "two images"])
def test_the_title_names_the_version_where_there_is_one(images, title):
    assert title_of("web", images) == title


# ------------------------------------------------------------------------------------------------------- the pull request


def kept(differs=(), now="shop/web:2", then="shop/web:1"):
    return [{"revision": "2", "version": "v2", "pod_hash": "7d9f8b6c5d", "images": {"app": now}, "differs": []},
            {"revision": "1", "version": "v1", "pod_hash": "5c4d3b2a1f", "images": {"app": then}, "differs": list(differs)}]


KEPT = kept()
IN_GIT = WEB.replace("shop/web:1", "shop/web:2")
CRASH = oom(status="CrashLoopBackOff", last_reason="Error", deployment_revision="2")


@pytest.fixture
def released(cluster, monkeypatch):  # noqa: F811
    """Version 1 ran; version 2, which Git sets now, crashes."""
    def release(versions=KEPT, *, worked=True):
        if worked:
            monkeypatch.setattr(version_history, "WORKED_AFTER_SECONDS", 0)
        for _ in range(2):
            cluster.push(revision="1", version="v1")
        cluster.push(CRASH, revision="2", version="v2", versions=versions)
        assert cluster.all() == [("rollback", "PENDING_APPROVAL")]

    cluster.files["k8s/web.yaml"] = IN_GIT
    cluster.release = release
    return cluster


def refusal(cluster):  # noqa: F811
    res = client.get(f"/api/v1/remediations/{cluster.fix().id}/pull-request")
    assert res.status_code == 409 and cluster.pushed == [], res.text
    return res.json()["detail"]


def test_a_rollback_puts_the_earlier_image_back_in_git(released):
    released.release()
    fix = listed(released)
    assert fix["can_open_pull_request"] is True
    assert "back from revision 2 to revision 1 (shop/web:1), replacing" in fix["preview"]["change"]
    shown, answer = released.send()
    assert shown["title"] == "Roll web back to 1"
    assert [(line["kind"], line["text"].strip()) for line in shown["files"][0]["lines"] if line["kind"] in ("added", "removed")] == [
        ("removed", "image: shop/web:2  # the shop"), ("added", "image: shop/web:1  # the shop")]
    assert released.pushed[0][1] == {"k8s/web.yaml": WEB}
    assert "**Why:** The version in Git failed in the cluster." in shown["body"]
    assert "- Image of container `app`: shop/web:2 to shop/web:1" in shown["body"] and "such as changes to a database" in shown["body"]
    assert "didn't see" not in shown["body"] and "also differ" not in shown["body"] and "next release" not in shown["body"]
    assert answer["status"] == "PULL_REQUEST"

    # Merged: the earlier version runs again.
    released.earlier(timedelta(minutes=1))
    released.push(revision="3", version="v1")
    released.earlier(timedelta(minutes=3))
    released.push(revision="3", version="v1")
    assert released.fix().status == "COMPLETED" and events(released)[-1][0] == "VERIFIED"


def test_the_reviewer_is_told_what_isnt_certain(released):
    released.release(kept(["annotation:checksum/config", "label:version", "label:`@all`"]), worked=False)
    body = released.send()[0]["body"]
    assert "ZELQORA didn't see that earlier version running, so check that it worked." in body
    assert "also differ in the annotation `checksum/config` and label `version`. This pull request leaves that as it is." in body


def test_an_image_from_a_shared_base_is_set_in_the_overlay_until_the_next_release(released):
    released.release()
    released.files.clear()
    released.files.update({"base/kustomization.yaml": "resources:\n- web.yaml\n", "base/web.yaml": IN_GIT, "k8s/kustomization.yaml": "resources:\n- ../base\n"})
    body = released.send()[0]["body"]
    assert released.pushed[0][1] == {"k8s/kustomization.yaml": 'resources:\n- ../base\nimages:\n- name: shop/web\n  newTag: "1"\n'}
    assert "Remove that again with your next release: until then, a newer image in the base doesn't reach this app." in body


def test_a_rollback_that_ran_stays_when_git_has_it_too(released):
    released.release(worked=False)
    released.change(status="COMPLETED", approved_by="first@acme.test")
    shown, answer = released.send()
    assert "keeps Argo CD or Flux from undoing it" in shown["body"] and "didn't see" not in shown["body"]
    assert (answer["status"], released.pushed[0][1]) == ("COMPLETED", {"k8s/web.yaml": WEB})


@pytest.mark.parametrize("differs, says", [
    (["container:app:env", "container:app:envFrom", "container:app:readinessProbe", "label:version"],
     "differ in more than the image: environment variables and health checks. ZELQORA only puts an image back"),
    (["container:app:<b>", "pod:tolerations"], "differ in more than the image: other settings and tolerations. "),
], ids=["known by a name", "others"])
def test_half_a_rollback_isnt_proposed(released, differs, says):
    released.release(kept(differs))
    assert says in refusal(released) and "git revert" in refusal(released)


def test_versions_with_the_same_image_differ_in_something_else(released):
    released.release(kept(["container:app:command"], then="shop/web:2"))
    assert "have the same image. They differ in something else: the start command." in refusal(released)
    assert "to revision 1, replacing" in listed(released)["preview"]["change"]


def test_versions_that_differ_in_a_label_only_have_nothing_to_put_back(released):
    released.release(kept(["label:version"], then="shop/web:2"))
    assert "have the same image. They differ in something else. ZELQORA only puts" in refusal(released)


def test_an_image_that_is_only_pulled_differently_is_a_rollback_too(released):
    released.release(kept(["container:app:imagePullPolicy"]))
    assert released.send()[1]["status"] == "PULL_REQUEST"


@pytest.mark.parametrize("in_git, why", [
    (WEB, "Git already sets the earlier image. The cluster doesn't run it yet"),
    (WEB.replace("shop/web:1", "shop/web:3"), 'sets the image of container app to "shop/web:3", not to the "shop/web:2" that this fix goes back from'),
    (WEB.replace("shop/web:1", "${IMAGE}"), 'sets the image of container app to "${IMAGE}"'),
    (WEB.replace("name: app", "name: other"), "no container 'app' in Git"),
], ids=["there already", "a newer release", "a placeholder", "another container"])
def test_git_has_to_set_the_image_that_failed(released, in_git, why):
    released.release()
    released.files["k8s/web.yaml"] = in_git
    assert why in refusal(released)


@pytest.mark.parametrize("image", ["", "shop/web:1\nevil: 1", "shop/web:1 # x", "${IMAGE}", "x" * 600], ids=["none", "lines", "a comment", "a placeholder", "long"])
def test_an_agent_cannot_write_something_else_into_the_repository(released, image):
    released.release(kept(then=image))
    assert "a name that isn't valid" in refusal(released)
    assert "to revision 1, replacing" in listed(released)["preview"]["change"]


def test_an_older_agent_rolls_back_in_the_cluster_only(released):
    released.release([{k: v for k, v in version.items() if k not in ("images", "differs")} for version in KEPT])
    assert listed(released)["can_open_pull_request"] is False and "can't go to Git" in refusal(released)


def test_migration_036_adds_and_removes_the_column(tmp_path, monkeypatch):
    from alembic.config import Config

    from alembic import command

    url = f"sqlite:///{(tmp_path / 'm036.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))

    def columns():
        engine = create_engine(url)
        try:
            return {c["name"] for c in inspect(engine).get_columns("remediation_actions")}
        finally:
            engine.dispose()

    command.upgrade(cfg, "036_rollback_change")
    assert "rollback_change" in columns()
    command.downgrade(cfg, "035_fix_pull_requests")
    assert "rollback_change" not in columns()
