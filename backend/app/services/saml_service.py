"""SAML 2.0 single sign-on for an organization, with ZELQORA as the service provider.

Sign-in (service-provider initiated only):
1. `start_saml_login` sends the browser to the identity provider with an AuthnRequest (HTTP-Redirect binding). The
   RelayState is a signed, single-use state naming the organization, the request id, the app origin to return to and
   a challenge for a secret the browser keeps.
2. The identity provider posts its signed answer (HTTP-POST binding) to the organization's assertion consumer
   service. `complete_saml_acs` checks it and returns a one-time login code for the browser.
3. The browser exchanges the code and its secret for a session (`exchange_saml_login_code`), so session tokens never
   travel in a URL and an answer can't sign in a browser that didn't start the sign-in.

Only the signed element (the whole Response or its single Assertion) is read, the signature must sit directly on
that element, and SHA-1 is refused. Encrypted assertions and identity-provider-initiated sign-in aren't supported.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urlencode, urlparse
from xml.sax.saxutils import escape, quoteattr

import jwt
from cryptography import x509
from cryptography.exceptions import InvalidSignature as CryptoInvalidSignature
from cryptography.hazmat.primitives import hashes
from fastapi import HTTPException
from lxml import etree
from signxml import SignatureConfiguration, SignatureMethod, XMLVerifier
from signxml.exceptions import SignXMLException
from sqlalchemy.orm import Session

from app.core.egress import is_strict_environment
from app.core.security import ALGORITHM, SECRET_KEY, consume_token_jti_once
from app.db.models import UserDB, load_org_setting, save_org_setting
from app.services.audit import record_audit_event
from app.services.oidc_service import VALID_ROLES, _allowed_redirect_origins, _normalize_domains
from app.services.organizations import require_org_id
from app.services.sso_accounts import sign_in_sso_identity

logger = logging.getLogger("zelqora.saml")

SAML_SETTING_KEY = "saml_sso"
STATE_TTL_SECONDS = 600
LOGIN_CODE_TTL_SECONDS = 120
CLOCK_SKEW = timedelta(seconds=120)
MAX_RESPONSE_B64_BYTES = 512 * 1024
MAX_CERTIFICATES = 3

NS = {
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
    "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
}
_SAMLP = "{%s}" % NS["samlp"]
_SAML = "{%s}" % NS["saml"]
_DS = "{%s}" % NS["ds"]
STATUS_SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
NAMEID_TRANSIENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:transient"
NAMEID_EMAIL = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
NAMEID_PERSISTENT = "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent"
BINDING_POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"

# RSA and ECDSA with SHA-2 only: no SHA-1, no HMAC (a shared key isn't the identity provider's certificate).
_SIGNATURE_METHODS = frozenset(
    m for m in SignatureMethod if m.name.startswith(("RSA_SHA", "ECDSA_SHA")) and m.name not in ("RSA_SHA1", "ECDSA_SHA1")
)

# Attribute names identity providers commonly use, compared in lower case, the preferred name first.
_EMAIL_ATTRS = (
    "email",
    "mail",
    "emailaddress",
    "user.email",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
    "urn:oid:0.9.2342.19200300.100.1.3",
)
_DISPLAY_NAME_ATTRS = (
    "displayname",
    "http://schemas.microsoft.com/identity/claims/displayname",
    "urn:oid:2.16.840.1.113730.3.1.241",
)
_GIVEN_NAME_ATTRS = (
    "givenname",
    "firstname",
    "first_name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname",
    "urn:oid:2.5.4.42",
)
_SURNAME_ATTRS = (
    "surname",
    "sn",
    "lastname",
    "last_name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname",
    "urn:oid:2.5.4.4",
)
_READ_ATTRS = frozenset(_EMAIL_ATTRS + _DISPLAY_NAME_ATTRS + _GIVEN_NAME_ATTRS + _SURNAME_ATTRS)

_ORG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PEM_RE = re.compile(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)

DEFAULT_SAML_CONFIG: dict[str, Any] = {
    "enabled": False,
    "provider_name": "SAML SSO",
    "idp_entity_id": "",
    "idp_sso_url": "",
    "idp_certificates": "",
    "allowed_domains": [],
    "default_role": "viewer",
    "auto_provision": True,
}


class SamlError(ValueError):
    """An answer from the identity provider that can't sign anyone in; the message is safe to show the user."""


@dataclass(frozen=True)
class SamlIdentity:
    issuer: str
    subject: str
    email: str
    full_name: str
    assertion_id: str


# ---------------------------------------------------------------------------
# Service-provider addresses


def _clean_org_id(org_id: str | None) -> str:
    clean = (org_id or "").strip()
    if not _ORG_ID_RE.match(clean):
        raise HTTPException(status_code=400, detail="Invalid organization id.")
    return clean


def public_address() -> str | None:
    """The public address the operator set, for links that can be left out: None when there is none, or none that works."""
    if not os.getenv("SAML_SP_BASE_URL", "").strip():
        return None
    try:
        return sp_base_url()
    except HTTPException:
        return None


def sp_base_url() -> str:
    """The public address of this service (SAML_SP_BASE_URL), which identity providers send users back to and the
    links in emails open."""
    raw = os.getenv("SAML_SP_BASE_URL", "").strip().rstrip("/")
    if not raw:
        if is_strict_environment():
            raise HTTPException(
                status_code=503,
                detail="This server's public address isn't set: the operator must set SAML_SP_BASE_URL.",
            )
        raw = "http://localhost:3000"
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.query or parsed.fragment:
        raise HTTPException(status_code=503, detail="SAML_SP_BASE_URL must be an http(s) address without a query.")
    if is_strict_environment() and parsed.scheme != "https":
        raise HTTPException(status_code=503, detail="SAML_SP_BASE_URL must use https:// in production.")
    return raw


def sp_urls(org_id: str) -> dict[str, str]:
    """The organization's service-provider entity id and assertion consumer service address."""
    base = f"{sp_base_url()}/api/v1/auth/saml/{_clean_org_id(org_id)}"
    return {"entity_id": base, "acs_url": f"{base}/acs"}


def sp_metadata_xml(org_id: str) -> str:
    urls = sp_urls(org_id)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID={quoteattr(urls["entity_id"])}>'
        '<md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" '
        'protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
        f"<md:NameIDFormat>{NAMEID_EMAIL}</md:NameIDFormat>"
        f"<md:NameIDFormat>{NAMEID_PERSISTENT}</md:NameIDFormat>"
        f'<md:AssertionConsumerService Binding="{BINDING_POST}" Location={quoteattr(urls["acs_url"])} index="0" isDefault="true"/>'
        "</md:SPSSODescriptor></md:EntityDescriptor>\n"
    )


# ---------------------------------------------------------------------------
# Configuration


def parse_certificates(raw: str) -> list[x509.Certificate]:
    """The identity provider's signing certificates: PEM blocks, or one bare base64 certificate as metadata has it."""
    text = (raw or "").strip()
    if not text:
        return []
    bodies = _PEM_RE.findall(text) or [text]
    if len(bodies) > MAX_CERTIFICATES:
        raise ValueError(f"At most {MAX_CERTIFICATES} certificates can be saved.")
    certs = []
    for body in bodies:
        b64 = "".join(body.split())
        try:
            certs.append(x509.load_der_x509_certificate(base64.b64decode(b64, validate=True)))
        except Exception as exc:
            raise ValueError("A certificate couldn't be read. Paste it in PEM form (-----BEGIN CERTIFICATE-----).") from exc
    return certs


def _pem(certs: list[x509.Certificate]) -> str:
    from cryptography.hazmat.primitives.serialization import Encoding

    return "".join(c.public_bytes(Encoding.PEM).decode("ascii") for c in certs)


def _certificate_view(cert: x509.Certificate) -> dict[str, Any]:
    return {
        "subject": cert.subject.rfc4514_string(),
        "sha256_fingerprint": cert.fingerprint(hashes.SHA256()).hex(":").upper(),
        "not_valid_after": cert.not_valid_after_utc.isoformat(),
        "expired": cert.not_valid_after_utc <= datetime.now(timezone.utc),
    }


def _validate_sso_url(url: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password or parsed.fragment:
        raise HTTPException(status_code=400, detail="The identity provider's sign-in URL must be an http(s) address.")
    if is_strict_environment() and parsed.scheme != "https":
        raise HTTPException(status_code=400, detail="The identity provider's sign-in URL must use https:// in production.")
    return clean


def get_org_saml_config_raw(db: Session, org_id: str) -> dict[str, Any]:
    saved = load_org_setting(require_org_id(org_id), SAML_SETTING_KEY, DEFAULT_SAML_CONFIG, db=db)
    cfg = {**DEFAULT_SAML_CONFIG, **(saved or {})}
    cfg["enabled"] = bool(cfg.get("enabled"))
    cfg["provider_name"] = str(cfg.get("provider_name") or "SAML SSO").strip() or "SAML SSO"
    cfg["idp_entity_id"] = str(cfg.get("idp_entity_id") or "").strip()
    cfg["idp_sso_url"] = str(cfg.get("idp_sso_url") or "").strip()
    cfg["idp_certificates"] = str(cfg.get("idp_certificates") or "")
    cfg["allowed_domains"] = _normalize_domains(cfg.get("allowed_domains"))
    if cfg.get("default_role") not in VALID_ROLES:
        cfg["default_role"] = "viewer"
    cfg["auto_provision"] = bool(cfg.get("auto_provision", True))
    return cfg


def saml_ready(cfg: dict[str, Any]) -> bool:
    return bool(cfg["enabled"] and cfg["idp_entity_id"] and cfg["idp_sso_url"] and cfg["idp_certificates"])


def get_org_saml_config_view(db: Session, org_id: str) -> dict[str, Any]:
    """The organization's SAML settings for its admins, with this service's addresses to give the identity provider."""
    cfg = get_org_saml_config_raw(db, org_id)
    try:
        certs = parse_certificates(cfg["idp_certificates"])
    except ValueError:
        certs = []
    view: dict[str, Any] = {
        "org_id": org_id,
        "enabled": cfg["enabled"],
        "provider_name": cfg["provider_name"],
        "idp_entity_id": cfg["idp_entity_id"],
        "idp_sso_url": cfg["idp_sso_url"],
        "idp_certificates": cfg["idp_certificates"],
        "certificates": [_certificate_view(c) for c in certs],
        "allowed_domains": cfg["allowed_domains"],
        "default_role": cfg["default_role"],
        "auto_provision": cfg["auto_provision"],
    }
    try:
        view.update(sp_urls(org_id))
        view["sp_problem"] = None
    except HTTPException as exc:
        view.update({"entity_id": None, "acs_url": None, "sp_problem": exc.detail})
    return view


def save_org_saml_config(
    db: Session, *, org_id: str, payload: dict[str, Any], actor: UserDB, client_ip: str | None = None
) -> dict[str, Any]:
    existing = get_org_saml_config_raw(db, org_id)

    def pick(key: str) -> Any:
        value = payload.get(key)
        return existing[key] if value is None else value

    enabled = bool(pick("enabled"))
    provider_name = str(pick("provider_name") or "SAML SSO").strip()[:80] or "SAML SSO"
    idp_entity_id = str(pick("idp_entity_id") or "").strip()
    if len(idp_entity_id) > 1024:
        raise HTTPException(status_code=400, detail="The identity provider's entity ID is too long.")
    idp_sso_url = _validate_sso_url(str(pick("idp_sso_url") or ""))
    try:
        certs = parse_certificates(str(pick("idp_certificates") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    default_role = str(pick("default_role") or "viewer").strip().lower()
    if default_role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="default_role must be viewer, operator, or admin.")
    if enabled and not (idp_entity_id and idp_sso_url and certs):
        raise HTTPException(
            status_code=400,
            detail="The identity provider's entity ID, sign-in URL and signing certificate are required to turn SAML on.",
        )
    to_persist = {
        "enabled": enabled,
        "provider_name": provider_name,
        "idp_entity_id": idp_entity_id,
        "idp_sso_url": idp_sso_url,
        "idp_certificates": _pem(certs),
        "allowed_domains": _normalize_domains(pick("allowed_domains")),
        "default_role": default_role,
        "auto_provision": bool(pick("auto_provision")),
    }
    save_org_setting(org_id, SAML_SETTING_KEY, to_persist, db=db)
    record_audit_event(
        db,
        action="ORG_SAML_CONFIG_UPDATE",
        org_id=org_id,
        actor_id=actor.id,
        actor_email=actor.email,
        target=f"saml:{org_id}",
        result="SUCCESS",
        ip_address=client_ip,
        details=(
            f"enabled={enabled}, provider={provider_name}, idp={idp_entity_id}, "
            f"certificates={','.join(c.fingerprint(hashes.SHA256()).hex()[:16] for c in certs)}"
        ),
    )
    return get_org_saml_config_view(db, org_id)


# ---------------------------------------------------------------------------
# Sign-in


def validate_return_origin(return_origin: str) -> str:
    """The app origin to send the browser back to: this service's own (SAML_SP_BASE_URL) or one in CORS_ORIGINS, so
    this is no open redirect."""
    clean = (return_origin or "").strip().rstrip("/").lower()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise HTTPException(status_code=400, detail="return_origin must be an origin such as https://app.example.com.")
    service = urlparse(sp_base_url())
    if clean != f"{service.scheme}://{service.netloc}".lower() and clean not in _allowed_redirect_origins():
        raise HTTPException(status_code=400, detail=f"Origin '{clean}' is not allowed to sign in.")
    return clean


def start_saml_login(db: Session, *, org_id: str, return_origin: str, challenge: str) -> dict[str, Any]:
    """The identity provider address that starts a sign-in for `org_id`."""
    target_org = _clean_org_id(org_id)
    cfg = get_org_saml_config_raw(db, target_org)
    if not saml_ready(cfg):
        raise HTTPException(status_code=404, detail=f"SAML sign-in is not enabled for organization '{target_org}'.")
    if not _CHALLENGE_RE.match(challenge or ""):
        raise HTTPException(status_code=400, detail="challenge must be a base64url SHA-256 digest.")
    origin = validate_return_origin(return_origin)
    urls = sp_urls(target_org)

    request_id = f"_{secrets.token_hex(20)}"
    issue_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    authn_request = (
        f'<samlp:AuthnRequest xmlns:samlp="{NS["samlp"]}" xmlns:saml="{NS["saml"]}" ID="{request_id}" Version="2.0" '
        f'IssueInstant="{issue_instant}" Destination={quoteattr(cfg["idp_sso_url"])} '
        f'AssertionConsumerServiceURL={quoteattr(urls["acs_url"])} ProtocolBinding="{BINDING_POST}">'
        f"<saml:Issuer>{escape(urls['entity_id'])}</saml:Issuer>"
        '<samlp:NameIDPolicy AllowCreate="true"/>'
        "</samlp:AuthnRequest>"
    )
    deflater = zlib.compressobj(9, zlib.DEFLATED, -15)
    deflated = deflater.compress(authn_request.encode("utf-8")) + deflater.flush()
    now = datetime.now(timezone.utc)
    relay_state = jwt.encode(
        {
            "token_type": "saml_state",
            "jti": uuid.uuid4().hex,
            "org": target_org,
            "rid": request_id,
            "ret": origin,
            "ch": challenge,
            "exp": now + timedelta(seconds=STATE_TTL_SECONDS),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )
    query = urlencode({"SAMLRequest": base64.b64encode(deflated).decode("ascii"), "RelayState": relay_state})
    sso_url = cfg["idp_sso_url"]
    return {
        "org_id": target_org,
        "provider_name": cfg["provider_name"],
        "redirect_url": f"{sso_url}{'&' if '?' in sso_url else '?'}{query}",
    }


def decode_relay_state(relay_state: str) -> dict[str, Any]:
    """The sign-in a RelayState belongs to (not yet used up). Raises SamlError if it isn't one of ours or expired."""
    try:
        claims = jwt.decode(relay_state or "", SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise SamlError("The sign-in took too long. Start again from ZELQORA.") from exc
    except jwt.InvalidTokenError as exc:
        raise SamlError("This sign-in wasn't started from ZELQORA. Start it from the ZELQORA sign-in page.") from exc
    if claims.get("token_type") != "saml_state" or not all(claims.get(k) for k in ("jti", "org", "rid", "ret", "ch")):
        raise SamlError("This sign-in wasn't started from ZELQORA. Start it from the ZELQORA sign-in page.")
    return claims


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise SamlError("The identity provider's answer has an unreadable time.") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _text(element: etree._Element | None) -> str:
    """An element's text. Elements with child nodes (including comments, which can split a value) are refused."""
    if element is None:
        return ""
    if len(element):
        raise SamlError("The identity provider's answer has an unexpected structure.")
    return (element.text or "").strip()


def _verify_signed(root: etree._Element, location: str, expected_tag: str, certs: list[x509.Certificate]) -> etree._Element:
    """The element that `location`'s signature signs, as signxml verified it, checked to be the signature's parent."""
    parent = root if location == "./" else root.find(location.rstrip("/"))
    element_id = parent.get("ID") if parent is not None else None
    if not element_id:
        raise SamlError("The identity provider's answer is missing an ID.")
    if sum(1 for el in root.iter() if el.get("ID") == element_id) != 1:
        raise SamlError("The identity provider's answer has repeated IDs.")
    config = SignatureConfiguration(location=location, expect_references=1, signature_methods=_SIGNATURE_METHODS)
    last_error: Exception | None = None
    for cert in certs:
        try:
            result = XMLVerifier().verify(root, x509_cert=cert, expect_config=config)
        # Any failure to verify refuses the answer: a bad signature or certificate, but also a malformed signature
        # element (schema), an unknown algorithm (ValueError) or undecodable base64.
        except (SignXMLException, CryptoInvalidSignature, etree.LxmlError, ValueError, TypeError) as exc:
            last_error = exc
            continue
        signed = result.signed_xml
        if signed is None or signed.tag != expected_tag or signed.get("ID") != element_id:
            raise SamlError("The identity provider's signature doesn't cover the answer.")
        return signed
    logger.info("SAML signature check failed: %s", last_error)
    raise SamlError("The identity provider's signature is not valid for the saved certificate.")


def _attributes(assertion: etree._Element) -> dict[str, list[str]]:
    """The values of the attributes sign-in uses. Others are skipped unread: some hold nested XML (group objects,
    eduPersonTargetedID), which is no reason to refuse the sign-in."""
    values: dict[str, list[str]] = {}
    for attr in assertion.iterfind("saml:AttributeStatement/saml:Attribute", NS):
        names = {str(attr.get("Name") or "").strip().lower(), str(attr.get("FriendlyName") or "").strip().lower()}
        names &= _READ_ATTRS
        if not names:
            continue
        texts = [_text(v) for v in attr.iterfind("saml:AttributeValue", NS)]
        for name in names:
            values.setdefault(name, []).extend(t for t in texts if t)
    return values


def _first(values: dict[str, list[str]], names: tuple[str, ...]) -> str:
    for name in names:
        if values.get(name):
            return values[name][0]
    return ""


def validate_saml_response(
    saml_response_b64: str,
    *,
    cfg: dict[str, Any],
    sp_entity_id: str,
    acs_url: str,
    request_id: str,
    now: datetime | None = None,
) -> SamlIdentity:
    """The identity in a SAMLResponse, after every check a service provider owes. Raises SamlError otherwise."""
    now = now or datetime.now(timezone.utc)
    compact = "".join((saml_response_b64 or "").split())
    if not compact:
        raise SamlError("The identity provider sent no answer.")
    if len(compact) > MAX_RESPONSE_B64_BYTES:
        raise SamlError("The identity provider's answer is too large.")
    try:
        xml_bytes = base64.b64decode(compact, validate=True)
    except Exception as exc:
        raise SamlError("The identity provider's answer isn't valid base64.") from exc

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(xml_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise SamlError("The identity provider's answer isn't valid XML.") from exc
    docinfo = root.getroottree().docinfo
    if docinfo.doctype or docinfo.internalDTD is not None:
        raise SamlError("The identity provider's answer contains a document type declaration, which isn't allowed.")
    if root.tag != f"{_SAMLP}Response":
        raise SamlError("The identity provider's answer isn't a SAML response.")

    status_code = root.find("samlp:Status/samlp:StatusCode", NS)
    status_value = status_code.get("Value") if status_code is not None else None
    if status_value != STATUS_SUCCESS:
        raise SamlError(f"The identity provider didn't sign you in (status {status_value or 'missing'}).")
    if next(root.iter(f"{_SAML}EncryptedAssertion"), None) is not None:
        raise SamlError("Encrypted assertions aren't supported yet. Turn off assertion encryption at the identity provider.")
    if sum(1 for _ in root.iter(f"{_SAML}Assertion")) != 1 or len(root.findall("saml:Assertion", NS)) != 1:
        raise SamlError("The identity provider's answer must contain exactly one assertion.")

    try:
        certs = parse_certificates(cfg.get("idp_certificates") or "")
    except ValueError as exc:
        raise SamlError("The organization's saved identity provider certificate can't be read.") from exc
    if not certs:
        raise SamlError("The organization has no identity provider certificate saved.")

    if root.find("ds:Signature", NS) is not None:
        signed_response = _verify_signed(root, "./", f"{_SAMLP}Response", certs)
        assertions = signed_response.findall("saml:Assertion", NS)
        if len(assertions) != 1:
            raise SamlError("The identity provider's answer must contain exactly one assertion.")
        assertion = assertions[0]
    elif root.find("saml:Assertion/ds:Signature", NS) is not None:
        assertion = _verify_signed(root, f"./{_SAML}Assertion/", f"{_SAML}Assertion", certs)
    else:
        raise SamlError("The identity provider's answer isn't signed. Turn on signing of the response or the assertion.")

    # The response's own fields: signed when the response is, and checked either way.
    destination = root.get("Destination")
    if destination is not None and destination != acs_url:
        raise SamlError("The identity provider's answer was sent to a different address.")
    response_in_response_to = root.get("InResponseTo")
    if response_in_response_to is not None and response_in_response_to != request_id:
        raise SamlError("The identity provider's answer belongs to a different sign-in.")
    response_issuer = root.find("saml:Issuer", NS)
    if response_issuer is not None and _text(response_issuer) != cfg["idp_entity_id"]:
        raise SamlError("The answer came from a different identity provider than the one saved.")

    # Everything below comes from the signed assertion only.
    if assertion.get("Version") != "2.0":
        raise SamlError("Only SAML 2.0 is supported.")
    if _text(assertion.find("saml:Issuer", NS)) != cfg["idp_entity_id"]:
        raise SamlError("The answer came from a different identity provider than the one saved.")
    assertion_id = str(assertion.get("ID") or "")

    name_id = assertion.find("saml:Subject/saml:NameID", NS)
    subject = _text(name_id)
    if not subject or len(subject) > 512:
        raise SamlError("The identity provider's answer doesn't name the user (NameID).")
    if name_id.get("Format") == NAMEID_TRANSIENT:
        raise SamlError("The identity provider sends a temporary user ID. Set its NameID format to persistent or email.")

    confirmed = False
    for confirmation in assertion.iterfind("saml:Subject/saml:SubjectConfirmation", NS):
        data = confirmation.find("saml:SubjectConfirmationData", NS)
        if confirmation.get("Method") != BEARER or data is None:
            continue
        not_on_or_after = _parse_time(data.get("NotOnOrAfter"))
        if (
            data.get("Recipient") == acs_url
            and data.get("InResponseTo") == request_id
            and not_on_or_after is not None
            and now - CLOCK_SKEW < not_on_or_after
        ):
            confirmed = True
            break
    if not confirmed:
        raise SamlError("The identity provider's answer isn't for this sign-in, or it has expired.")

    conditions = assertion.find("saml:Conditions", NS)
    if conditions is None:
        raise SamlError("The identity provider's answer has no conditions (audience and validity).")
    not_before = _parse_time(conditions.get("NotBefore"))
    conditions_until = _parse_time(conditions.get("NotOnOrAfter"))
    if not_before is not None and now + CLOCK_SKEW < not_before:
        raise SamlError("The identity provider's answer isn't valid yet. Check the server clocks.")
    if conditions_until is not None and now - CLOCK_SKEW >= conditions_until:
        raise SamlError("The identity provider's answer has expired.")
    restrictions = conditions.findall("saml:AudienceRestriction", NS)
    if not restrictions or any(
        sp_entity_id not in [_text(a) for a in r.findall("saml:Audience", NS)] for r in restrictions
    ):
        raise SamlError("The identity provider's answer is meant for a different service. Check the audience (entity ID).")
    if assertion.find("saml:AuthnStatement", NS) is None:
        raise SamlError("The identity provider's answer has no authentication statement.")

    attributes = _attributes(assertion)
    email = _first(attributes, _EMAIL_ATTRS)
    if not email and (name_id.get("Format") == NAMEID_EMAIL or _EMAIL_RE.match(subject)):
        email = subject
    email = email.strip().lower()
    if not _EMAIL_RE.match(email) or len(email) > 254:
        raise SamlError("The identity provider didn't send an email address. Add an 'email' attribute.")
    full_name = _first(attributes, _DISPLAY_NAME_ATTRS) or " ".join(
        p for p in (_first(attributes, _GIVEN_NAME_ATTRS), _first(attributes, _SURNAME_ATTRS)) if p
    )

    return SamlIdentity(
        issuer=cfg["idp_entity_id"],
        subject=subject,
        email=email,
        full_name=full_name.strip()[:200],
        assertion_id=assertion_id,
    )


def complete_saml_acs(
    db: Session,
    *,
    org_id: str,
    saml_response_b64: str,
    state: dict[str, Any],
    client_ip: str | None = None,
) -> str:
    """Checks the identity provider's answer for the sign-in `state` (from `decode_relay_state`), signs the user in
    and returns the one-time login code for the browser. Raises SamlError or HTTPException when it can't."""
    target_org = _clean_org_id(org_id)
    if state["org"] != target_org:
        raise SamlError("The answer was sent to a different organization's address.")
    if not consume_token_jti_once(f"saml_state:{state['jti']}", state.get("exp"), db):
        raise SamlError("This sign-in was already used. Start again from ZELQORA.")
    cfg = get_org_saml_config_raw(db, target_org)
    identity: SamlIdentity | None = None
    try:
        if not saml_ready(cfg):
            raise SamlError("SAML sign-in is turned off for this organization.")
        urls = sp_urls(target_org)
        identity = validate_saml_response(
            saml_response_b64,
            cfg=cfg,
            sp_entity_id=urls["entity_id"],
            acs_url=urls["acs_url"],
            request_id=str(state["rid"]),
        )
        # An assertion answers one request, whose state expires within STATE_TTL_SECONDS, so remembering it that long
        # is enough.
        assertion_key = hashlib.sha256(f"{identity.issuer}\n{identity.assertion_id}".encode("utf-8")).hexdigest()
        if not consume_token_jti_once(f"saml_assertion:{assertion_key}", time.time() + STATE_TTL_SECONDS, db):
            raise SamlError("This answer from the identity provider was already used.")
        user = sign_in_sso_identity(
            db,
            org_id=target_org,
            issuer=identity.issuer,
            subject=identity.subject,
            email=identity.email,
            full_name=identity.full_name,
            cfg=cfg,
            protocol="SAML",
            audit_action="AUTH_SAML_LOGIN",
            audit_target=f"saml:{cfg['provider_name']}",
            client_ip=client_ip,
        )
    except (SamlError, HTTPException) as exc:
        reason = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        record_audit_event(
            db,
            action="AUTH_SAML_LOGIN",
            org_id=target_org,
            # The email only once the identity provider's signature vouched for it.
            actor_email=identity.email if identity else None,
            target=f"saml:{cfg['provider_name']}",
            result="FAILURE",
            ip_address=client_ip,
            details=reason[:300],
        )
        raise
    return jwt.encode(
        {
            # Every session check refuses a token_type it doesn't know. Without one this code, which names a user,
            # would pass for an access token and skip the exchange below.
            "token_type": "saml_login",
            "jti": uuid.uuid4().hex,
            "sub": user.id,
            "org": target_org,
            "ch": state["ch"],
            "exp": datetime.now(timezone.utc) + timedelta(seconds=LOGIN_CODE_TTL_SECONDS),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


def callback_redirect(return_origin: str, **fragment: str) -> str:
    """The app's SAML callback page, with the result in the fragment (which browsers never send to a server)."""
    return f"{return_origin}/auth/saml/callback#" + "&".join(f"{k}={quote(v, safe='')}" for k, v in fragment.items())


def exchange_saml_login_code(db: Session, *, code: str, verifier: str) -> UserDB:
    """The user a login code signs in, when `verifier` is the secret the browser started the sign-in with."""
    try:
        claims = jwt.decode(code or "", SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=400, detail="The sign-in code has expired. Sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=400, detail="Invalid sign-in code.") from exc
    if claims.get("token_type") != "saml_login" or not claims.get("jti") or not claims.get("sub"):
        raise HTTPException(status_code=400, detail="Invalid sign-in code.")
    digest = base64.urlsafe_b64encode(hashlib.sha256((verifier or "").encode("utf-8")).digest()).rstrip(b"=").decode()
    if not verifier or not hmac.compare_digest(digest, str(claims.get("ch") or "")):
        raise HTTPException(status_code=400, detail="This sign-in was started in a different browser. Sign in again.")
    if not consume_token_jti_once(f"saml_login:{claims['jti']}", claims.get("exp"), db):
        raise HTTPException(status_code=400, detail="The sign-in code was already used. Sign in again.")
    user = db.query(UserDB).filter(UserDB.id == claims["sub"]).first()
    if user is None or user.org_id != claims.get("org"):
        raise HTTPException(status_code=400, detail="Invalid sign-in code.")
    if user.is_active is False:
        raise HTTPException(status_code=403, detail="Your account has been suspended by an organization administrator.")
    return user
