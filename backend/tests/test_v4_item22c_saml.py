"""v4 item 22, part C: SAML sign-in. A test identity provider signs real answers; every check a service provider owes
is tried with a valid answer and with the ways one can be forged, replayed or misdirected."""

from __future__ import annotations

import base64
import copy
import hashlib
import re
import secrets
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlparse

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from lxml import etree
from signxml import DigestAlgorithm, SignatureConfiguration, SignatureMethod, XMLSigner, XMLVerifier

from app.core.security import ALGORITHM, SECRET_KEY, create_access_token, get_password_hash
from app.db.database import SessionLocal
from app.db.models import AuditLogDB, UserDB
from app.main import RATE_LIMITS, app
from app.services import saml_service as saml
from tests.db_cleanup import ensure_orgs

SP_BASE = "https://zelqora.test"
ORIGIN = "http://localhost:3000"
IDP = "https://idp.acme.test/saml"
SSO_URL = "https://idp.acme.test/sso?app=zelqora"
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"


class FakeIdp:
    """A SAML identity provider with its own key and certificate."""

    def __init__(self, *, days_valid: int = 365):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"idp-{uuid.uuid4().hex[:6]}")])
        now = datetime.now(timezone.utc)
        self.cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=400))
            .not_valid_after(now + timedelta(days=days_valid))
            .sign(self.key, hashes.SHA256())
        )
        self.pem = self.cert.public_bytes(serialization.Encoding.PEM).decode("ascii")

    def sign(self, element):
        signer = XMLSigner(
            signature_algorithm=SignatureMethod.RSA_SHA256, digest_algorithm=DigestAlgorithm.SHA256, c14n_algorithm=EXC_C14N
        )
        return signer.sign(element, key=self.key, cert=[self.cert])

    def resign_with_sha1(self, signed):
        """The same signature made with SHA-1, which signxml refuses to create: a valid one, by hand."""
        signature = signed.find("ds:Signature", saml.NS)
        signed_info = signature.find("ds:SignedInfo", saml.NS)
        signed_info.find("ds:SignatureMethod", saml.NS).set("Algorithm", "http://www.w3.org/2000/09/xmldsig#rsa-sha1")
        reference = signed_info.find("ds:Reference", saml.NS)
        reference.find("ds:DigestMethod", saml.NS).set("Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1")
        bare = copy.deepcopy(signed)
        bare.remove(bare.find("ds:Signature", saml.NS))
        digest = hashlib.sha1(etree.tostring(bare, method="c14n", exclusive=True)).digest()
        reference.find("ds:DigestValue", saml.NS).text = base64.b64encode(digest).decode()
        value = self.key.sign(etree.tostring(signed_info, method="c14n", exclusive=True), padding.PKCS1v15(), hashes.SHA1())
        signature.find("ds:SignatureValue", saml.NS).text = base64.b64encode(value).decode()
        return signed


def _t(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def assertion_xml(
    *,
    acs: str,
    audience: str,
    request_id: str,
    email: str = "alice@acme.test",
    issuer: str = IDP,
    assertion_id: str | None = None,
    name_format: str = saml.NAMEID_EMAIL,
    name_id: str | None = None,
    confirm_until: timedelta = timedelta(minutes=5),
    not_before: timedelta = -timedelta(minutes=1),
    attributes: str = "",
) -> str:
    return (
        f'<saml:Assertion xmlns:saml="{saml.NS["saml"]}" ID="{assertion_id or "_a" + uuid.uuid4().hex}" Version="2.0" '
        f'IssueInstant="{_t()}"><saml:Issuer>{issuer}</saml:Issuer>'
        f'<saml:Subject><saml:NameID Format="{name_format}">{name_id if name_id is not None else email}</saml:NameID>'
        f'<saml:SubjectConfirmation Method="{saml.BEARER}"><saml:SubjectConfirmationData InResponseTo="{request_id}" '
        f'Recipient="{acs}" NotOnOrAfter="{_t(confirm_until)}"/></saml:SubjectConfirmation></saml:Subject>'
        f'<saml:Conditions NotBefore="{_t(not_before)}" NotOnOrAfter="{_t(confirm_until)}">'
        f"<saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction>"
        f'</saml:Conditions><saml:AuthnStatement AuthnInstant="{_t()}"/>{attributes}</saml:Assertion>'
    )


def response_xml(*, acs: str, request_id: str, inner: str = "", status: str = saml.STATUS_SUCCESS) -> str:
    return (
        f'<samlp:Response xmlns:samlp="{saml.NS["samlp"]}" ID="_r{uuid.uuid4().hex}" Version="2.0" '
        f'IssueInstant="{_t()}" Destination="{acs}" InResponseTo="{request_id}">'
        f'<samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status>{inner}</samlp:Response>'
    )


def signed_assertion_response(idp: FakeIdp, *, acs: str, request_id: str, **kw) -> bytes:
    audience = kw.pop("audience")
    response = etree.fromstring(response_xml(acs=acs, request_id=request_id))
    response.append(idp.sign(etree.fromstring(assertion_xml(acs=acs, audience=audience, request_id=request_id, **kw))))
    return etree.tostring(response)


def b64(xml: bytes | str) -> str:
    return base64.b64encode(xml if isinstance(xml, bytes) else xml.encode("utf-8")).decode("ascii")


# ---------------------------------------------------------------------------- the answer's checks (no database)

ACS = f"{SP_BASE}/api/v1/auth/saml/org-x/acs"
SP_ENTITY = f"{SP_BASE}/api/v1/auth/saml/org-x"
RID = "_req-1"


@pytest.fixture(scope="module")
def idp():
    return FakeIdp()


def _validate(idp_or_cfg, xml, **kw):
    cfg = idp_or_cfg if isinstance(idp_or_cfg, dict) else {"idp_entity_id": IDP, "idp_certificates": idp_or_cfg.pem}
    return saml.validate_saml_response(
        b64(xml), cfg=cfg, sp_entity_id=kw.get("sp", SP_ENTITY), acs_url=kw.get("acs", ACS), request_id=kw.get("rid", RID)
    )


def _signed(idp, **kw):
    kw.setdefault("audience", SP_ENTITY)
    return signed_assertion_response(idp, acs=kw.pop("acs", ACS), request_id=kw.pop("request_id", RID), **kw)


def _refused(idp, xml, match, **kw):
    with pytest.raises(saml.SamlError, match=match):
        _validate(idp, xml, **kw)


def test_a_signed_assertion_or_a_signed_response_is_accepted(idp):
    identity = _validate(idp, _signed(idp))
    assert (identity.issuer, identity.subject, identity.email) == (IDP, "alice@acme.test", "alice@acme.test")

    whole = idp.sign(etree.fromstring(response_xml(acs=ACS, request_id=RID, inner=assertion_xml(
        acs=ACS, audience=SP_ENTITY, request_id=RID, email="bob@acme.test"))))
    assert _validate(idp, etree.tostring(whole)).email == "bob@acme.test"


def test_email_and_name_come_from_attributes_and_the_name_id_stays_the_subject(idp):
    attrs = (
        '<saml:AttributeStatement>'
        '<saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress">'
        '<saml:AttributeValue>Carol@Acme.Test</saml:AttributeValue></saml:Attribute>'
        '<saml:Attribute Name="givenName"><saml:AttributeValue>Carol</saml:AttributeValue></saml:Attribute>'
        '<saml:Attribute Name="sn"><saml:AttributeValue>Jones</saml:AttributeValue></saml:Attribute>'
        '</saml:AttributeStatement>'
    )
    identity = _validate(idp, _signed(idp, name_format=saml.NAMEID_PERSISTENT, name_id="00u-carol", attributes=attrs))
    assert (identity.subject, identity.email, identity.full_name) == ("00u-carol", "carol@acme.test", "Carol Jones")


def test_an_answer_signed_twice_is_accepted(idp):
    """Okta's default: the assertion and the response are both signed, each signature right after the Issuer."""
    place = '<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Id="placeholder"/>'
    inner = assertion_xml(acs=ACS, audience=SP_ENTITY, request_id=RID).replace("</saml:Issuer>", "</saml:Issuer>" + place, 1)
    response = etree.fromstring(response_xml(acs=ACS, request_id=RID).replace(
        "<samlp:Status>", f'<saml:Issuer xmlns:saml="{saml.NS["saml"]}">{IDP}</saml:Issuer>{place}<samlp:Status>', 1))
    response.append(idp.sign(etree.fromstring(inner)))
    signed = idp.sign(response)
    assert len(list(signed.iter(f"{{{saml.NS['ds']}}}SignatureValue"))) == 2
    assert signed[1].tag == f"{{{saml.NS['ds']}}}Signature"
    assert _validate(idp, etree.tostring(signed)).email == "alice@acme.test"


def _attribute(name: str, value: str) -> str:
    return f'<saml:Attribute Name="{name}"><saml:AttributeValue>{value}</saml:AttributeValue></saml:Attribute>'


def test_attributes_sign_in_doesnt_use_are_ignored_and_email_is_preferred_over_mail(idp):
    attrs = "<saml:AttributeStatement>" + "".join([
        _attribute("mail", "alias@acme.test"),
        _attribute("eduPersonTargetedID", "<saml:NameID>nested</saml:NameID>"),
        _attribute("email", "primary@acme.test"),
    ]) + "</saml:AttributeStatement>"
    xml = _signed(idp, name_format=saml.NAMEID_PERSISTENT, name_id="00u-1", attributes=attrs)
    assert _validate(idp, xml).email == "primary@acme.test"
    # An ordered sequence: in a set the order, and so the chosen email, would change from one process to the next.
    assert isinstance(saml._EMAIL_ATTRS, tuple) and saml._EMAIL_ATTRS[0] == "email"


def test_an_answer_without_a_practical_end_time_is_accepted(idp):
    end = re.compile(rb'NotOnOrAfter="[^"]+"')
    unsigned = assertion_xml(acs=ACS, audience=SP_ENTITY, request_id=RID).encode()
    response = etree.fromstring(response_xml(acs=ACS, request_id=RID))
    response.append(idp.sign(etree.fromstring(end.sub(b'NotOnOrAfter="9999-12-31T23:59:59Z"', unsigned))))
    assert _validate(idp, etree.tostring(response)).email == "alice@acme.test"


def test_a_change_after_signing_is_refused(idp):
    xml = _signed(idp).replace(b">alice@acme.test<", b">mallory@acme.test<")
    _refused(idp, xml, "signature is not valid")


def test_a_signed_assertion_wrapped_beside_a_forged_one_is_refused(idp):
    good = etree.fromstring(_signed(idp))
    signed = good.find("saml:Assertion", saml.NS)
    # The forged assertion takes the signed one's place and ID; the signed one hides in Extensions.
    forged = etree.fromstring(response_xml(acs=ACS, request_id=RID, inner=assertion_xml(
        acs=ACS, audience=SP_ENTITY, request_id=RID, email="mallory@acme.test", assertion_id=signed.get("ID"))))
    etree.SubElement(forged, f"{{{saml.NS['samlp']}}}Extensions").append(copy.deepcopy(signed))
    _refused(idp, etree.tostring(forged), "exactly one assertion")

    # The signature moved onto a forged assertion that points back at the real one (same ID, kept elsewhere).
    forged2 = etree.fromstring(response_xml(acs=ACS, request_id=RID, inner=assertion_xml(
        acs=ACS, audience=SP_ENTITY, request_id=RID, email="mallory@acme.test", assertion_id=signed.get("ID"))))
    forged2.find("saml:Assertion", saml.NS).append(copy.deepcopy(signed.find("ds:Signature", saml.NS)))
    hidden = etree.SubElement(forged2, f"{{{saml.NS['samlp']}}}Extensions")
    hidden.append(copy.deepcopy(signed))
    _refused(idp, etree.tostring(forged2), "exactly one assertion|repeated IDs|signature")


def test_a_signature_that_covers_another_element_is_refused(idp):
    # The response carries a valid signature, but over a different element than the response itself.
    response = etree.fromstring(response_xml(acs=ACS, request_id=RID, inner=assertion_xml(
        acs=ACS, audience=SP_ENTITY, request_id=RID)))
    other = idp.sign(etree.fromstring('<x:Other xmlns:x="urn:test" ID="_other"/>'))
    response.insert(0, other.find("ds:Signature", saml.NS))
    _refused(idp, etree.tostring(response), "signature")


@pytest.mark.parametrize(
    "spoil",
    [
        lambda sig: sig.find("ds:SignedInfo/ds:SignatureMethod", saml.NS).set("Algorithm", "urn:unknown"),
        lambda sig: sig.find("ds:SignedInfo/ds:CanonicalizationMethod", saml.NS).set("Algorithm", "urn:unknown"),
        lambda sig: setattr(sig.find("ds:SignatureValue", saml.NS), "text", "%%% not base64 %%%"),
        lambda sig: sig.remove(sig.find("ds:SignedInfo", saml.NS)),
        lambda sig: sig.find("ds:SignedInfo", saml.NS).append(etree.Element(f"{{{saml.NS['ds']}}}Unexpected")),
    ],
)
def test_a_malformed_signature_is_refused_not_an_error(idp, spoil):
    response = etree.fromstring(_signed(idp))
    spoil(response.find("saml:Assertion/ds:Signature", saml.NS))
    _refused(idp, etree.tostring(response), "signature is not valid")


def test_unsigned_answers_and_other_certificates_are_refused(idp):
    unsigned = response_xml(acs=ACS, request_id=RID, inner=assertion_xml(acs=ACS, audience=SP_ENTITY, request_id=RID))
    _refused(idp, unsigned, "isn't signed")
    _refused(FakeIdp(), _signed(idp), "signature is not valid")


def test_sha1_signatures_are_refused(idp):
    response = etree.fromstring(response_xml(acs=ACS, request_id=RID))
    response.append(idp.resign_with_sha1(idp.sign(etree.fromstring(assertion_xml(acs=ACS, audience=SP_ENTITY, request_id=RID)))))
    xml = etree.tostring(response)
    # The SHA-1 signature itself is valid: it passes when SHA-1 is allowed, so the algorithm is what's refused.
    allow_sha1 = SignatureConfiguration(
        location=f"./{{{saml.NS['saml']}}}Assertion/",
        signature_methods=frozenset(SignatureMethod),
        digest_algorithms=frozenset(DigestAlgorithm),
    )
    XMLVerifier().verify(etree.fromstring(xml), x509_cert=idp.cert, expect_config=allow_sha1)
    _refused(idp, xml, "signature is not valid")


def test_a_second_saved_certificate_verifies_during_rotation(idp):
    new_idp = FakeIdp()
    cfg = {"idp_entity_id": IDP, "idp_certificates": idp.pem + new_idp.pem}
    assert _validate(cfg, _signed(new_idp)).email == "alice@acme.test"


def test_an_expired_certificate_is_refused():
    old = FakeIdp(days_valid=-1)
    _refused(old, _signed(old), "signature is not valid")


@pytest.mark.parametrize(
    "kwargs, check, match",
    [
        ({"audience": "https://other-service.test"}, {}, "meant for a different service"),
        ({}, {"acs": f"{SP_BASE}/api/v1/auth/saml/org-y/acs"}, "different address|isn't for this sign-in"),
        ({}, {"rid": "_another-request"}, "different sign-in|isn't for this sign-in"),
        ({"issuer": "https://evil.test"}, {}, "different identity provider"),
        ({"confirm_until": -timedelta(minutes=10)}, {}, "isn't for this sign-in, or it has expired"),
        ({"not_before": timedelta(minutes=10)}, {}, "isn't valid yet"),
        ({"name_format": saml.NAMEID_TRANSIENT, "name_id": "tmp-123"}, {}, "temporary user ID"),
        ({"name_format": saml.NAMEID_PERSISTENT, "name_id": "00u-no-email"}, {}, "didn't send an email"),
    ],
)
def test_answers_for_another_service_sign_in_or_time_are_refused(idp, kwargs, check, match):
    _refused(idp, _signed(idp, **kwargs), match, **check)


def test_a_failed_status_encrypted_assertions_and_two_assertions_are_refused(idp):
    _refused(idp, response_xml(acs=ACS, request_id=RID, status="urn:oasis:names:tc:SAML:2.0:status:Requester"),
             "didn't sign you in")
    encrypted = response_xml(acs=ACS, request_id=RID, inner=f'<saml:EncryptedAssertion xmlns:saml="{saml.NS["saml"]}"/>')
    _refused(idp, encrypted, "Encrypted assertions")
    two = etree.fromstring(_signed(idp))
    two.append(idp.sign(etree.fromstring(assertion_xml(acs=ACS, audience=SP_ENTITY, request_id=RID))))
    _refused(idp, etree.tostring(two), "exactly one assertion")


def test_document_type_declarations_and_external_entities_are_refused(idp):
    xxe = (
        '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        + response_xml(acs=ACS, request_id=RID).replace('Version="2.0"', 'Version="2.0" Consent="&x;"', 1)
    )
    _refused(idp, xxe, "document type declaration|valid XML")


def test_oversized_and_malformed_answers_are_refused(idp):
    with pytest.raises(saml.SamlError, match="too large"):
        saml.validate_saml_response("A" * (saml.MAX_RESPONSE_B64_BYTES + 4), cfg={}, sp_entity_id="", acs_url="", request_id="")
    with pytest.raises(saml.SamlError, match="base64"):
        saml.validate_saml_response("not base64!", cfg={}, sp_entity_id="", acs_url="", request_id="")
    _refused(idp, "<notxml", "valid XML")


# ---------------------------------------------------------------------------- the sign-in through the API


@pytest.fixture
def org(monkeypatch, idp):
    monkeypatch.setenv("SAML_SP_BASE_URL", SP_BASE)
    org_id = f"org-saml-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        ensure_orgs(db, org_id)
        admin = UserDB(
            id=f"usr-{uuid.uuid4().hex[:8]}", email=f"admin-{uuid.uuid4().hex[:6]}@acme.test",
            hashed_password=get_password_hash("TestPass123!"), full_name="Admin", org_id=org_id, role="admin",
            is_active=True,
        )
        db.add(admin)
        db.commit()
        token = create_access_token({"sub": admin.id, "email": admin.email, "org_id": org_id, "role": "admin"})
    return {"id": org_id, "token": token, "acs": f"{SP_BASE}/api/v1/auth/saml/{org_id}/acs",
            "entity": f"{SP_BASE}/api/v1/auth/saml/{org_id}"}


@pytest.fixture
def client():
    prev = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.update(prev)


def _admin(org):
    return {"Authorization": f"Bearer {org['token']}"}


def _configure(client, org, idp, **extra):
    body = {"enabled": True, "provider_name": "Acme Okta", "idp_entity_id": IDP, "idp_sso_url": SSO_URL,
            "idp_certificates": idp.pem, **extra}
    res = client.put("/api/v1/org/sso/saml", json=body, headers=_admin(org))
    assert res.status_code == 200, res.text
    return res.json()


def _start(client, org):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    res = client.post("/api/v1/auth/saml/start", json={"org_id": org["id"], "return_origin": ORIGIN, "challenge": challenge})
    assert res.status_code == 200, res.text
    query = parse_qs(urlparse(res.json()["redirect_url"]).query)
    request = etree.fromstring(zlib.decompress(base64.b64decode(query["SAMLRequest"][0]), -15))
    return {"verifier": verifier, "relay": query["RelayState"][0], "request": request, "query": query,
            "url": res.json()["redirect_url"]}


def _post_acs(client, org, saml_response: bytes, relay: str, org_path: str | None = None):
    return client.post(
        f"/api/v1/auth/saml/{org_path or org['id']}/acs",
        data={"SAMLResponse": b64(saml_response), "RelayState": relay},
        follow_redirects=False,
    )


def _fragment(res) -> dict:
    assert res.status_code == 303, res.text
    location = res.headers["location"]
    assert location.startswith(f"{ORIGIN}/auth/saml/callback#")
    return {k: unquote(v) for k, v in (p.split("=", 1) for p in location.split("#", 1)[1].split("&"))}


def _answer(idp, org, started, **kw):
    return signed_assertion_response(
        idp, acs=org["acs"], request_id=started["request"].get("ID"), audience=org["entity"], **kw
    )


def test_settings_show_what_to_give_the_identity_provider(client, org, idp):
    view = _configure(client, org, idp, allowed_domains=["acme.test"])
    assert view["entity_id"] == org["entity"] and view["acs_url"] == org["acs"] and view["sp_problem"] is None
    assert view["certificates"][0]["sha256_fingerprint"] == idp.cert.fingerprint(hashes.SHA256()).hex(":").upper()
    metadata = client.get("/api/v1/org/sso/saml/metadata", headers=_admin(org))
    assert metadata.status_code == 200 and f'Location="{org["acs"]}"' in metadata.text
    assert f'entityID="{org["entity"]}"' in metadata.text
    providers = client.get(f"/api/v1/auth/saml/providers?org_id={org['id']}").json()
    assert providers == {"org_id": org["id"], "enabled": True, "provider_name": "Acme Okta"}


def test_settings_refuse_bad_values(client, org, idp, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    for body, match in [
        ({"enabled": True, "idp_entity_id": IDP, "idp_sso_url": SSO_URL}, "required to turn SAML on"),
        ({"idp_certificates": "-----BEGIN CERTIFICATE-----\nnot-a-cert\n-----END CERTIFICATE-----"}, "couldn't be read"),
        ({"idp_sso_url": "http://idp.acme.test/sso"}, "https"),
        ({"idp_sso_url": "javascript:alert(1)"}, "http\\(s\\)"),
        ({"default_role": "owner"}, "default_role"),
    ]:
        res = client.put("/api/v1/org/sso/saml", json=body, headers=_admin(org))
        assert res.status_code == 400, (body, res.text)
        assert re.search(match, res.json()["detail"]), (body, res.json())


def test_the_whole_sign_in_creates_the_user_and_a_session(client, org, idp):
    _configure(client, org, idp, default_role="operator")
    started = _start(client, org)
    request = started["request"]
    assert request.get("AssertionConsumerServiceURL") == org["acs"] and request.get("Destination") == SSO_URL
    assert request.find("saml:Issuer", saml.NS).text == org["entity"]
    assert started["url"].startswith(SSO_URL + "&SAMLRequest=")

    email = f"dana-{uuid.uuid4().hex[:6]}@acme.test"
    result = _fragment(_post_acs(client, org, _answer(idp, org, started, email=email), started["relay"]))
    assert set(result) == {"code"}

    wrong = client.post("/api/v1/auth/saml/exchange", json={"code": result["code"], "verifier": secrets.token_urlsafe(48)})
    assert wrong.status_code == 400 and "different browser" in wrong.json()["detail"]

    session = client.post("/api/v1/auth/saml/exchange", json={"code": result["code"], "verifier": started["verifier"]})
    assert session.status_code == 200, session.text
    body = session.json()
    assert body["user"]["email"] == email and body["user"]["org_id"] == org["id"] and body["user"]["role"] == "operator"
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == email

    again = client.post("/api/v1/auth/saml/exchange", json={"code": result["code"], "verifier": started["verifier"]})
    assert again.status_code == 400 and "already used" in again.json()["detail"]

    with SessionLocal() as db:
        user = db.query(UserDB).filter(UserDB.email == email).one()
        assert (user.oidc_issuer, user.oidc_sub) == (IDP, email)
        actions = {a.action for a in db.query(AuditLogDB).filter(AuditLogDB.org_id == org["id"]).all()}
        assert {"ORG_SAML_CONFIG_UPDATE", "AUTH_SAML_LOGIN"} <= actions


def test_the_login_code_and_the_relay_state_are_no_session(client, org, idp):
    """Both are signed with the key access tokens use, and the code names a user: only the exchange may accept it."""
    _configure(client, org, idp, default_role="admin")
    started = _start(client, org)
    email = f"gina-{uuid.uuid4().hex[:6]}@acme.test"
    code = _fragment(_post_acs(client, org, _answer(idp, org, started, email=email), started["relay"]))["code"]
    for token in (code, started["relay"]):
        for path in ("/api/v1/auth/me", "/api/v1/org/members", "/api/v1/clusters"):
            assert client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 401, path
        assert client.post("/api/v1/auth/refresh", json={"refresh_token": token}).status_code == 401
        assert client.post("/api/v1/auth/stream-token", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    done = client.post("/api/v1/auth/saml/exchange", json={"code": code, "verifier": started["verifier"]})
    assert done.status_code == 200


def test_unreadable_requests_are_refused_not_errors(org):
    with TestClient(app, raise_server_exceptions=False) as c:
        many = c.post(f"/api/v1/auth/saml/{org['id']}/acs", content="&".join(f"a{i}=1" for i in range(21)),
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert many.status_code == 400
        for body in (b'{"code":"x","verifier":"' + b"\\ud800" * 43 + b'"}',
                     b'{"code":"\\ud800","verifier":"' + b"v" * 43 + b'"}',
                     b'{"\\ud800":"x"}'):
            res = c.post("/api/v1/auth/saml/exchange", content=body, headers={"Content-Type": "application/json"})
            assert res.status_code == 422, res.text


def test_looking_a_provider_up_doesnt_use_the_sign_in_limit(client, org, monkeypatch):
    monkeypatch.setitem(RATE_LIMITS, "auth", 2)
    body = {"org_id": org["id"], "return_origin": ORIGIN, "challenge": "a" * 43}
    lookups = [client.get(f"/api/v1/auth/saml/providers?org_id={org['id']}").status_code for _ in range(5)]
    assert lookups == [200] * 5
    assert [client.post("/api/v1/auth/saml/start", json=body).status_code for _ in range(3)][-1] == 429


def test_users_can_return_to_the_services_own_address(client, org, idp):
    _configure(client, org, idp)
    res = client.post("/api/v1/auth/saml/start", json={"org_id": org["id"], "return_origin": SP_BASE, "challenge": "a" * 43})
    assert res.status_code == 200, res.text


def test_a_relay_state_or_an_assertion_works_only_once(client, org, idp):
    _configure(client, org, idp)
    started = _start(client, org)
    answer = _answer(idp, org, started)
    assert "code" in _fragment(_post_acs(client, org, answer, started["relay"]))
    assert "already used" in _fragment(_post_acs(client, org, answer, started["relay"]))["error"]

    # A second state for the same request id (only the server could make one) still can't reuse the assertion.
    claims = jwt.decode(started["relay"], SECRET_KEY, algorithms=[ALGORITHM])
    claims["jti"] = uuid.uuid4().hex
    second = jwt.encode(claims, SECRET_KEY, algorithm=ALGORITHM)
    assert "already used" in _fragment(_post_acs(client, org, answer, second))["error"]


def test_an_answer_for_another_organization_or_without_our_relay_state_is_refused(client, org, idp):
    _configure(client, org, idp)
    started = _start(client, org)
    answer = _answer(idp, org, started)
    other_org = _fragment(_post_acs(client, org, answer, started["relay"], org_path="org-someone-else"))
    assert "different organization" in other_org["error"]

    no_state = _post_acs(client, org, answer, "")
    assert no_state.status_code == 400 and "wasn't started from ZELQORA" in no_state.text
    forged = jwt.encode({"token_type": "saml_state", "jti": "x", "org": org["id"], "rid": "r", "ret": "https://evil.test",
                         "ch": "c"}, "not-the-key-" * 4, algorithm="HS256")
    assert _post_acs(client, org, answer, forged).status_code == 400


def test_accounts_in_another_org_suspended_or_outside_allowed_domains_dont_sign_in(client, org, idp):
    _configure(client, org, idp, allowed_domains=["acme.test"], auto_provision=False)
    other_org = f"org-other-{uuid.uuid4().hex[:8]}"
    taken = f"erin-{uuid.uuid4().hex[:6]}@acme.test"
    suspended = f"sam-{uuid.uuid4().hex[:6]}@acme.test"
    with SessionLocal() as db:
        ensure_orgs(db, other_org)
        db.add(UserDB(id=f"usr-{uuid.uuid4().hex[:8]}", email=taken, hashed_password="x", full_name="Erin",
                      org_id=other_org, role="admin", is_active=True))
        db.add(UserDB(id=f"usr-{uuid.uuid4().hex[:8]}", email=suspended, hashed_password="x", full_name="Sam",
                      org_id=org["id"], role="viewer", is_active=False))
        db.commit()
    for email, match in [
        (taken, "different organization"),
        (suspended, "suspended"),
        ("frank@elsewhere.test", "not permitted"),
        (f"new-{uuid.uuid4().hex[:6]}@acme.test", "provisioning is disabled"),
    ]:
        started = _start(client, org)
        result = _fragment(_post_acs(client, org, _answer(idp, org, started, email=email), started["relay"]))
        assert match in result.get("error", ""), (email, result)
        with SessionLocal() as db:
            refused = db.query(AuditLogDB).filter(AuditLogDB.org_id == org["id"], AuditLogDB.actor_email == email).one()
            assert (refused.action, refused.result) == ("AUTH_SAML_LOGIN", "FAILURE") and match in refused.details


def test_sign_in_needs_saml_on_a_valid_challenge_and_an_allowed_origin(client, org, idp):
    challenge = "a" * 43
    off = client.post("/api/v1/auth/saml/start", json={"org_id": org["id"], "return_origin": ORIGIN, "challenge": challenge})
    assert off.status_code == 404
    _configure(client, org, idp)
    for body in (
        {"org_id": org["id"], "return_origin": ORIGIN, "challenge": "short"},
        {"org_id": org["id"], "return_origin": "https://evil.test", "challenge": challenge},
        {"org_id": org["id"], "return_origin": f"{ORIGIN}/path", "challenge": challenge},
        {"org_id": "../etc", "return_origin": ORIGIN, "challenge": challenge},
    ):
        assert client.post("/api/v1/auth/saml/start", json=body).status_code == 400, body


def test_without_a_public_address_saml_is_unavailable_outside_development(client, org, idp, monkeypatch):
    _configure(client, org, idp)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("SAML_SP_BASE_URL")
    view = client.get("/api/v1/org/sso/saml", headers=_admin(org)).json()
    assert view["acs_url"] is None and "SAML_SP_BASE_URL" in view["sp_problem"]
    res = client.post("/api/v1/auth/saml/start", json={"org_id": org["id"], "return_origin": ORIGIN, "challenge": "a" * 43})
    assert res.status_code == 503
    monkeypatch.setenv("SAML_SP_BASE_URL", "http://zelqora.test")
    assert "https" in client.get("/api/v1/org/sso/saml", headers=_admin(org)).json()["sp_problem"]
