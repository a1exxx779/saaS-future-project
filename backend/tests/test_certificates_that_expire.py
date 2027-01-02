"""Growth item 1, part C: a certificate that expires soon, or that couldn't be issued or renewed (agent 1.28.0). The dates come from
cert-manager's own objects, or from the certificate that an address shows: the agent reads no Secret."""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

import app.agent.push_agent as agent
from app.db.database import SessionLocal
from app.db.models import IncidentDB, IncidentEventDB, RemediationActionDB
from app.main import app
from app.services import analysis_worker
from app.services.fix_planner import CERTIFICATE_EXPIRES, failure_family, plan_fix
from app.services.incidents import CERTIFICATES, NOT_PODS, another_thing
from tests.db_cleanup import purge_clusters
from tests.test_apps_that_never_start import NS, _ago
from tests.test_routes_without_service import http_route, ingress
from tests.test_services_without_pods import pod, scan, service  # noqa: F401  (scan is the fixture)

client = TestClient(app)
DAY = 86400
TRIED = "The certificate request has failed to complete and will be retried: Failed to wait for order resource \"shop-tls-1\" to become ready: order is in \"invalid\" state"


def secured(name="shop", hosts=("shop.example.com",), secret="shop-tls", target="203.0.113.7", paths=(("/", "checkout", 80),), **more):
    """An Ingress whose host names are opened with HTTPS, and where the cluster answers for it."""
    found = ingress(*paths, name=name, host=hosts[0] if hosts else "shop.example.com", **more)
    found["spec"]["tls"] = [{**({"hosts": list(hosts)} if hosts else {}), **({"secretName": secret} if secret else {})}]
    found["status"] = {"loadBalancer": {"ingress": [{"ip": target}] if target else []}}
    return found


def gateway(name="main", host="shop.example.com", secret="shop-tls", target="203.0.113.8", port=443, protocol="HTTPS", ns=NS):
    listener = {"name": "web", "port": port, "protocol": protocol, **({"hostname": host} if host else {}), "tls": {"certificateRefs": [{"name": secret}]}}
    return {"metadata": {"name": name, "namespace": ns}, "spec": {"listeners": [listener, {"name": "plain", "port": 80, "protocol": "HTTP"}]},
            "status": {"addresses": [{"value": target}] if target else []}}


def certificate(name="shop-tls", ends=60 * DAY, lasts=90 * DAY, renewal=None, ready=True, since=3600, failed=0, tried=None, said="", secret=None, ns=NS, **meta):
    """A Certificate of cert-manager. `ends` in seconds from now (None: never issued); renewed with a third of its time left."""
    status = {"conditions": [{"type": "Ready", "status": "True" if ready else "False", "lastTransitionTime": _ago(since),
                              "message": said or ("Certificate is up to date and has not expired" if ready else "Issuing certificate as Secret does not exist")}]}
    if ends is not None:
        status |= {"notBefore": _ago(lasts - ends), "notAfter": _ago(-ends)}
        if renewal is not False:
            status["renewalTime"] = _ago(-(ends - lasts / 3 if renewal is None else renewal))
    if failed:
        status |= {"failedIssuanceAttempts": failed, "lastFailureTime": _ago(600)}
    if tried is not None:
        status["conditions"].append({"type": "Issuing", "status": "False" if tried else "True", "message": tried or "Renewing certificate as renewal was scheduled"})
    return {"metadata": {"name": name, "namespace": ns, "creationTimestamp": _ago(since), **meta}, "spec": {"secretName": secret or name}, "status": status}


def shows(ends, *names, lasts=90 * DAY, number="a"):
    return {"starts": time.time() + ends - lasts, "ends": time.time() + ends, "names": list(names or ("shop.example.com",)), "id": number}


@pytest.fixture
def web(scan, monkeypatch):  # noqa: F811
    """web({host: certificate or error}, Ingress=[…], Certificate=[…]): the certificate issues; web.opened the addresses opened."""
    for name in ("CERTIFICATE_EXPIRES_DAYS", "CERTIFICATE_AFTER_SECONDS", "CERTIFICATE_RECHECK_SECONDS", "CHECK_ADDRESS_CERTIFICATES"):
        monkeypatch.delenv(name, raising=False)

    def _web(answers=None, after=0, services=None, **kinds):
        _web.opened = []

        def _open(target, port, host):
            _web.opened.append((target, port, host))
            found = (answers or {}).get(host, "connection refused")
            if isinstance(found, str):
                raise OSError(found)
            return found

        monkeypatch.setattr(agent, "open_address", _open)
        scan(pod(), services=[service(selector={}, clusterIP="10.0.0.1")] if services is None else services, routes=kinds, after=after)
        _web.report = scan.report
        return [i for i in scan.report["issues"] if i["status"] in CERTIFICATES]

    return _web


# -------------------------------------------------------------------------------------------------- what cert-manager says

@pytest.mark.parametrize("fine", [
    certificate(),
    certificate(ends=29.1 * DAY),  # should have been renewed 22 hours ago: a failed try is made again after an hour
    certificate(ends=29.1 * DAY, failed=3, tried=TRIED),
    certificate(ends=23800, lasts=DAY),  # valid for a day, and less than a tenth of that late
    certificate(ends=10 * DAY, renewal=DAY),  # its owner chose a late renewal
    certificate(ends=30 * DAY, renewal=False),  # no renewal is planned, and it isn't time yet
    certificate(ends=None, ready=False, since=1800),
    certificate(ends=-DAY, deletionTimestamp=_ago(5)),
])
def test_certificates_that_are_fine(web, fine):
    assert web(Certificate=[fine]) == [] and web.report["not_checked"] == [] and web.report["problematic_pods_count"] == 0


@pytest.mark.parametrize("wrong, reason, message", [
    (certificate(ends=-DAY), "expired", "It expired on {ends}."),
    (certificate(ends=28 * DAY), "not_renewed", "cert-manager should have renewed it on {renewal}. It expires on {ends}."),
    (certificate(ends=28 * DAY, failed=1, tried=TRIED), "not_renewed", "It expires on {ends}. cert-manager tried once without success. cert-manager says: " + TRIED + "."),
    (certificate(ends=28 * DAY, failed=4, tried=""), "not_renewed", "It expires on {ends}. cert-manager tried 4 times without success."),  # trying now
    (certificate(ends=18000, lasts=DAY), "not_renewed", "It expires on {ends}."),
    (certificate(ends=20 * DAY, renewal=False), "not_renewed", "It expires on {ends}, and cert-manager plans no renewal."),
    (certificate(ends=None, ready=False, since=3700), "not_issued", "cert-manager hasn't issued it yet. cert-manager says: Issuing certificate as Secret does not exist."),
    (certificate(ready=False, since=3700, said="Issuing certificate as Secret was issued for other names."), "not_ready",
     "It isn't ready. cert-manager says: Issuing certificate as Secret was issued for other names."),
])
def test_certificates_that_cert_manager_couldnt_renew_or_issue(web, wrong, reason, message):
    [issue] = web(Certificate=[wrong])
    for date, field in (("{ends}", "notAfter"), ("{renewal}", "renewalTime")):
        message = message.replace(date, agent._day(agent._timestamp(wrong["status"].get(field)) or 0))
    assert (issue["pod_name"], issue["namespace"], issue["status"], issue["owner_kind"]) == ("shop-tls", NS, "CertificateNotRenewed", "Certificate")
    assert issue["certificate"] == {"reason": reason} and issue["message"].endswith(message)
    plan = plan_fix(issue)
    assert (plan["kind"], plan["action"], plan["command"]) == (CERTIFICATE_EXPIRES, None, f"kubectl describe certificates.cert-manager.io shop-tls -n {NS}")
    assert plan["problem"].startswith("Certificate shop-tls ") and plan["problem"].endswith(issue["message"]) and "cmctl renew" in plan["fix"]


def test_a_certificate_names_the_addresses_that_use_it(web):
    """One incident: the addresses aren't opened as well."""
    kinds = {"Ingress": [secured(), secured("api", hosts=("api.example.com",)), secured("other", hosts=("other.example.com",), secret="other")],
             "Certificate": [certificate(ends=-DAY)]}
    [issue] = web({"other.example.com": shows(60 * DAY, "other.example.com")}, **kinds)
    assert issue["addresses"] == ["api.example.com/", "shop.example.com/"] and [host for _ip, _port, host in web.opened] == ["other.example.com"]
    assert plan_fix(issue)["problem"].endswith("The addresses api.example.com/, shop.example.com/ use it.")
    kinds["Ingress"] = [secured()]
    assert plan_fix(web(**kinds)[0])["problem"].endswith("The address shop.example.com/ uses it.")


# ------------------------------------------------------------------------------------------------- what an address shows

@pytest.mark.parametrize("ends, lasts, reported", [
    (20.9, 90, True), (21.1, 90, False),
    (11, 45, True), (11.5, 45, False),  # renewed with 15 days left, so 11 means that it was missed
    (1.4, 6, True), (1.6, 6, False),
    (20.9, 365, True), (21.1, 365, False),
    (-1, 90, True),
])
def test_from_when_on_it_is_reported(web, ends, lasts, reported):
    found = web({"shop.example.com": shows(ends * DAY, lasts=lasts * DAY)}, Ingress=[secured()])
    assert [i["status"] for i in found] == (["IngressCertificateExpires"] if reported else []) and web.report["not_checked"] == []


def test_the_days_can_be_set(web, monkeypatch):
    monkeypatch.setenv("CERTIFICATE_EXPIRES_DAYS", "5")
    assert web({"shop.example.com": shows(6 * DAY)}, Ingress=[secured()]) == []
    assert len(web({"shop.example.com": shows(4 * DAY)}, after=3600, Ingress=[secured()])) == 1


def test_what_is_said_about_an_address(web):
    soon, past = shows(5 * DAY), shows(-DAY)
    [issue] = web({"shop.example.com": soon}, Ingress=[secured()])
    assert (issue["pod_name"], issue["owner_kind"], issue["certificate"]) == ("shop", "Ingress", {"reason": "expires"}) and "addresses" not in issue
    assert issue["message"] == f"shop.example.com shows a certificate that expires on {agent._day(soon['ends'])}. Its Secret is shop-tls."
    plan = plan_fix(issue)
    assert (plan["kind"], plan["action"], plan["command"]) == (CERTIFICATE_EXPIRES, None, f"kubectl describe ingress shop -n {NS}")
    assert plan["problem"].startswith("The certificate of Ingress shop expires soon.") and "Get a new certificate" in plan["fix"]
    [issue] = web({"shop.example.com": past}, after=3600, Ingress=[secured(secret="")])
    assert issue["message"] == f"shop.example.com shows a certificate that expired on {agent._day(past['ends'])}." and "has expired" in plan_fix(issue)["problem"]


def test_one_certificate_is_one_problem(web):
    """Many addresses, also of several Ingresses, often show the same one."""
    hosts = ["a.example.com", "b.example.com", "c.example.com", "d.example.com"]
    same = dict.fromkeys(hosts, shows(DAY, "*.example.com"))
    [issue] = web(same, Ingress=[secured("one", hosts=hosts[:2]), secured("two", hosts=hosts[2:])])
    assert issue["pod_name"] == "one" and issue["message"].startswith("a.example.com, b.example.com, c.example.com and 1 more show a certificate that ")
    # Two certificates of one Ingress: an incident is known by its namespace and name, so the other one is said there.
    [issue] = web({hosts[0]: shows(DAY, hosts[0]), hosts[1]: shows(2 * DAY, hosts[1], number="b")}, after=3600, Ingress=[secured("one", hosts=hosts[:2])])
    assert issue["message"].startswith("a.example.com shows") and issue["also"].startswith("Ingress one has another problem: b.example.com shows")


def test_an_ingress_with_another_problem_says_both(web):
    web({"shop.example.com": shows(DAY)}, Ingress=[secured(paths=(("/", "gone", 80),))], services=[])
    [issue] = web.report["issues"]
    assert issue["status"] == "IngressWithoutService" and "Ingress shop has another problem: shop.example.com shows a certificate that expires on" in issue["also"]


def test_an_ingress_that_only_redirects_has_a_certificate_too(web):
    redirect = secured(annotations={"nginx.ingress.kubernetes.io/permanent-redirect": "https://example.com"})
    assert [i["status"] for i in web({"shop.example.com": shows(DAY)}, Ingress=[redirect])] == ["IngressCertificateExpires"]


def test_gateways(web):
    """A listener gives the port and the certificate, and the routes the host names when it stands for all under a domain."""
    found = web({"shop.example.com": shows(DAY, "*.example.com")}, Gateway=[gateway(host="*.example.com", port=8443)],
                HTTPRoute=[http_route(("checkout", 80, {}), hostnames=("shop.example.com", "a.b.example.com", "example.org"))])
    assert web.opened == [("203.0.113.8", 8443, "shop.example.com")]
    assert [(i["pod_name"], i["status"], i["owner_kind"]) for i in found] == [("main", "GatewayCertificateExpires", "Gateway")]
    assert plan_fix(found[0])["command"] == f"kubectl describe gateways.gateway.networking.k8s.io main -n {NS}"
    web(after=3600, Gateway=[gateway(host="", ns="infra")], HTTPRoute=[http_route(("checkout", 80, {}), hostnames=("shop.example.com",))])
    assert web.opened == [] and "(Gateway infra/main)" in web.report["not_checked"][0]  # the route belongs to another Gateway


def test_a_certificate_in_another_namespace(web):
    shared = gateway()
    shared["spec"]["listeners"][0]["tls"]["certificateRefs"][0]["namespace"] = "certs"
    [issue] = web({"shop.example.com": shows(DAY)}, Gateway=[shared])
    assert issue["message"].endswith("Its Secret is shop-tls in namespace certs.")
    [issue] = web(Gateway=[shared], Certificate=[certificate(ends=-DAY, ns="certs")])
    assert (issue["namespace"], issue["addresses"]) == ("certs", ["shop.example.com/"])


def test_an_address_for_every_name_under_a_domain(web, monkeypatch):
    [issue] = web({"*.example.com": shows(DAY, "*.example.com")}, Ingress=[secured(hosts=("*.example.com",))])
    assert issue["message"].startswith("*.example.com shows a certificate")
    web(after=3600, Ingress=[secured(hosts=())])  # without names of its own, the certificate is for those of the rules
    assert [host for _ip, _port, host in web.opened] == ["shop.example.com"]


# ------------------------------------------------------------------------------------------------- cert-manager and the address

def test_a_renewed_certificate_that_isnt_used(web):
    kinds = {"Ingress": [secured()], "Certificate": [certificate(ends=80 * DAY)]}
    [issue] = web({"shop.example.com": shows(5 * DAY)}, **kinds)
    assert (issue["status"], issue["certificate"]["reason"]) == ("IngressCertificateExpires", "not_used")
    assert issue["message"].endswith("cert-manager has a newer one in Secret shop-tls, but it isn't used yet.")
    assert "the old one is still in use" in plan_fix(issue)["problem"] and "controller" in plan_fix(issue)["fix"]
    assert web({"shop.example.com": shows(80 * DAY)}, after=300, **kinds) == []


def test_cert_managers_dates_are_enough(web):
    """Its renewal may be planned for late, and an address that can't be opened doesn't matter then."""
    late = [certificate(ends=5 * DAY, renewal=DAY)]
    assert web({"shop.example.com": shows(5 * DAY)}, Ingress=[secured()], Certificate=late) == []
    for answers in ({}, {"shop.example.com": shows(5 * DAY, "ingress.local")}):
        assert web(answers, after=3600, Ingress=[secured()], Certificate=late) == [] and web.report["not_checked"] == []


# --------------------------------------------------------------------------------------------------------- how often, and doubt

def test_how_often_an_address_is_opened(web):
    kinds, good, bad = {"Ingress": [secured()]}, {"shop.example.com": shows(60 * DAY)}, {"shop.example.com": shows(DAY)}
    assert web(good, **kinds) == [] and len(web.opened) == 1
    assert web(bad, after=3500, **kinds) == [] and web.opened == []
    assert len(web(bad, after=101, **kinds)) == 1 and len(web.opened) == 1
    assert len(web(good, after=290, **kinds)) == 1 and web.opened == []  # known from before
    assert web(good, after=11, **kinds) == [] and len(web.opened) == 1


def test_how_soon_a_problem_is_looked_at_again_can_be_set(web, monkeypatch):
    monkeypatch.setenv("CERTIFICATE_RECHECK_SECONDS", "10")
    web({"shop.example.com": shows(DAY)}, Ingress=[secured()])
    assert web({"shop.example.com": shows(60 * DAY)}, after=11, Ingress=[secured()]) == []
    assert web(after=11, Ingress=[secured()]) == [] and web.opened == []  # one that is fine still waits for its hour


def test_an_address_that_stops_answering_keeps_its_date_for_a_day(web):
    kinds = {"Ingress": [secured()]}
    web({"shop.example.com": shows(DAY)}, **kinds)
    for _ in range(3):
        assert len(web(after=25000, **kinds)) == 1 and len(web.opened) == 1 and web.report["not_checked"] == []
        assert len(web(after=290, **kinds)) == 1 and web.opened == []
    assert web(after=25000, **kinds) == [] and "(shop.example.com)" in web.report["not_checked"][0]
    assert web(after=3600) == [] and agent._CERTIFICATES["shown"] == {}  # the Ingress is gone


@pytest.mark.parametrize("found, answers", [
    (secured(), {}),
    (secured(), {"shop.example.com": shows(-DAY, "ingress.local")}),  # the controller's own, for a name it has none for
    (secured(target=""), {"shop.example.com": shows(-DAY)}),
])
def test_what_isnt_known_is_said(web, found, answers):
    assert web(answers, Ingress=[found]) == []
    assert web.report["not_checked"] == [
        "When the certificate of an address expires (shop.example.com): the agent doesn't know where to open it, got no answer from where it runs, or got a certificate for another name."
    ]
    many = [secured(f"s{i}", hosts=(f"s{i}.example.com",)) for i in range(5)]
    web(Ingress=many)
    assert web.report["not_checked"][0].startswith("When the certificates of 5 addresses expire (s0.example.com, s1.example.com, s2.example.com, …): the agent doesn't know where to open them,")


def test_many_addresses_take_turns(web):
    many = [secured(f"s{i:02}", hosts=(f"s{i:02}.example.com",)) for i in range(70)]
    fine = {f"s{i:02}.example.com": shows(60 * DAY, "*.example.com") for i in range(70)}
    assert web(fine, Ingress=many) == [] and len(web.opened) == 50 and web.report["not_checked"] == []
    first = set(web.opened)
    web(fine, Ingress=many)
    assert len(web.opened) == 20 and not first & set(web.opened)
    web(fine, Ingress=many)
    assert web.opened == []


def test_opening_addresses_can_be_turned_off(web, monkeypatch):
    monkeypatch.setenv("CHECK_ADDRESS_CERTIFICATES", "false")
    kinds = {"Ingress": [secured(), secured("api", hosts=("api.example.com",), secret="api")]}
    [issue] = web({"api.example.com": shows(-DAY, "api.example.com")}, Certificate=[certificate(ends=-DAY)], **kinds)
    assert issue["status"] == "CertificateNotRenewed" and web.opened == []
    assert web.report["not_checked"] == ["When the certificate of an address expires (api.example.com): this agent is set not to open addresses, and cert-manager doesn't look after it."]


def test_what_cant_be_read(web):
    forbidden, unknown = "Error from server (Forbidden): x is forbidden", "error: the server doesn't have a resource type \"certificates\""
    assert web(Certificate=forbidden, Gateway=forbidden) == []
    assert web.report["not_checked"] == ["Certificates and Gateways (certificates that expire): the agent isn't allowed to read them. Upgrade its Helm release to this version's chart, or let its service account list them."]
    # With an older chart, the address still shows the certificate.
    assert len(web({"shop.example.com": shows(DAY)}, Ingress=[secured()], Certificate=forbidden)) == 1
    assert web(after=3600, Certificate=unknown, Gateway=unknown) == [] and web.report["not_checked"] == []  # a cluster without them
    assert web(Certificate=[certificate(ends=-DAY)]) == []  # looked for again only after 10 minutes
    agent._CERTIFICATES["missing"].clear()
    for answer in ([certificate(ends=-DAY)], "no answer within 60 s"):  # one failure doesn't close the incident
        assert len(web(Certificate=answer)) == 1 and web.report["not_checked"] == []


# ------------------------------------------------------------------------------------------------------- reading a certificate

def _make(starts, ends, *names):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ZELQORA test")])
    made = x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
    made = made.not_valid_before(starts).not_valid_after(ends).add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    if names:
        made = made.add_extension(x509.SubjectAlternativeName(list(names)), critical=False)
    return key, made.sign(key, hashes.SHA256())


def test_reading_a_certificate():
    for starts, ends in ((datetime(2026, 10, 14, 1, 2, 3), datetime(2027, 1, 12, 1, 2, 2)), (datetime(1999, 1, 1), datetime(2060, 2, 3, 4, 5, 6))):  # the year has 2 digits, then 4
        names = x509.DNSName("shop.example.com"), x509.DNSName("*.example.org"), x509.RFC822Name("x@example.com")
        der = _make(starts, ends, *names)[1].public_bytes(serialization.Encoding.DER)
        found = agent.read_certificate(der)
        assert (found["starts"], found["ends"]) == (starts.replace(tzinfo=timezone.utc).timestamp(), ends.replace(tzinfo=timezone.utc).timestamp())
        assert found["names"] == ["shop.example.com", "*.example.org"]
    bare = _make(datetime(2026, 1, 1), datetime(2027, 1, 1))[1].public_bytes(serialization.Encoding.DER)
    assert agent.read_certificate(bare)["names"] == [] and agent.read_certificate(bare)["id"] != found["id"]


def test_what_isnt_a_certificate_is_an_error_not_a_crash():
    der = _make(datetime(2026, 1, 1), datetime(2027, 1, 1), x509.DNSName("shop.example.com"))[1].public_bytes(serialization.Encoding.DER)
    for wrong in [der[:n] for n in range(len(der) - 1)] + [b"GET / HTTP/1.1", b"\x30\x80" + der[2:], b"\x30\x84\xff\xff\xff\xff"]:
        with pytest.raises(ValueError):
            agent.read_certificate(wrong)
    for at in range(len(der)):  # a broken byte anywhere: read, or refused
        try:
            agent.read_certificate(der[:at] + bytes([der[at] ^ 0xFF]) + der[at + 1:])
        except ValueError:
            pass


@pytest.fixture
def https(tmp_path, monkeypatch):
    """A server on this computer with an expired certificate that nobody trusts. Its port, and what each caller sent."""
    now = datetime.now(timezone.utc)
    key, made = _make(now - timedelta(days=90), now - timedelta(days=1), x509.DNSName("shop.example.com"))
    pem = tmp_path / "server.pem"
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + made.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    asked: list[str | None] = []
    context.sni_callback = lambda _socket, name, _context: asked.append(name)
    sent: list[bytes] = []
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        caller, _address = listener.accept()
        caller.settimeout(5)
        with context.wrap_socket(caller, server_side=True) as opened:
            try:
                sent.append(opened.recv(100))
            except OSError:
                sent.append(b"")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield listener.getsockname()[1], asked, sent, thread, made
    listener.close()


def test_opening_an_address(https, monkeypatch):
    port, asked, sent, thread, made = https
    with pytest.raises(OSError, match="isn't the address of an entrance"):  # the agent's own pod
        agent.open_address("127.0.0.1", port, "shop.example.com")
    real = agent.ipaddress.ip_address
    monkeypatch.setattr(agent.ipaddress, "ip_address", lambda _address: real("203.0.113.7"))
    found = agent.open_address("127.0.0.1", port, "*.example.com")
    thread.join(5)
    assert found["ends"] == made.not_valid_after_utc.timestamp() and found["names"] == ["shop.example.com"]
    assert asked == ["www.example.com"] and sent == [b""]  # nothing but the handshake


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "0.0.0.0", "::1", "fe80::1%eth0", "::ffff:169.254.169.254", "224.0.0.1"])
def test_addresses_that_are_never_opened(monkeypatch, address):
    """Where these lead is the agent's own pod, or its node's cloud: not the entrance of the cluster."""
    monkeypatch.setattr(agent.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))])
    monkeypatch.setattr(agent.socket, "create_connection", lambda *a, **k: pytest.fail("opened"))
    with pytest.raises(OSError, match="isn't the address of an entrance"):
        agent.open_address("lb.example.com", 443, "shop.example.com")


# ------------------------------------------------------------------------------------------------------------- the server

def test_from_the_report_to_the_incident_and_back(web):
    data = client.post("/api/v1/clusters", json={"name": f"cert-{uuid.uuid4().hex[:6]}", "is_mock": True}).json()
    cid, headers = data["cluster_id"], {"X-Zelqora-Agent-Token": data["agent_token"]}

    def push():
        res = client.post("/api/v1/telemetry/push", json={**json.loads(json.dumps(web.report)), "cluster_id": cid}, headers=headers)
        assert res.status_code == 200, res.text
        with SessionLocal() as db:
            return sorted((i.issue_type, i.status) for i in db.query(IncidentDB).filter(IncidentDB.cluster_id == cid))

    def shown():
        return client.get(f"/api/v1/clusters/{cid}").json()["issues"][0]

    try:
        ends = {"shop.example.com": shows(DAY)}
        web(ends, services=[], Ingress=[secured()])  # no Service checkout
        assert push() == [("IngressWithoutService", "ACTIVE")]
        # The Service is there now, and the certificate is another problem of the same Ingress: another incident.
        web(ends, services=[service(selector={})], Ingress=[secured()])
        assert push() == [("IngressCertificateExpires", "ACTIVE"), ("IngressWithoutService", "RESOLVED")]
        assert (shown()["fix_plan"]["kind"], shown()["action_type"], shown()["certificate"]) == (CERTIFICATE_EXPIRES, None, {"reason": "expires"})
        with SessionLocal() as db:
            closed = db.query(IncidentEventDB).filter(IncidentEventDB.cluster_id == cid, IncidentEventDB.event_type == "RESOLVED").one()
            assert closed.details == "Closed: the last report lists another problem of this Ingress instead, which has its own incident."
            assert db.query(RemediationActionDB).filter(RemediationActionDB.cluster_id == cid).count() == 0  # nothing is proposed
        web({"shop.example.com": shows(80 * DAY)}, after=300, services=[service(selector={})], Ingress=[secured()])
        assert push() == [("IngressCertificateExpires", "RESOLVED"), ("IngressWithoutService", "RESOLVED")]
    finally:
        with SessionLocal() as db:
            purge_clusters(db, cid)


def test_certificates_are_things_of_their_own():
    assert set(CERTIFICATES) <= analysis_worker.NOT_ASKED and set(CERTIFICATES) <= set(NOT_PODS)
    assert {failure_family(status) for status in CERTIFICATES} == {"certificate"}
    assert another_thing("IngressWithoutService", "IngressCertificateExpires") and another_thing("CertificateNotRenewed", "GatewayCertificateExpires")
    assert not another_thing("IngressCertificateExpires", "IngressCertificateExpires") and not another_thing("CertificateNotRenewed", "CrashLoopBackOff")


@pytest.mark.parametrize("facts", ["no facts", {"reason": ["expired"]}, {"reason": "new one"}, None])
def test_what_an_agent_says_about_a_certificate_is_checked(facts):
    plan = plan_fix({"pod_name": "x; rm -rf /", "namespace": NS, "status": "IngressCertificateExpires", "certificate": facts})
    assert plan["command"] == "kubectl get ingress -A" and "expires soon or has expired" in plan["problem"]
