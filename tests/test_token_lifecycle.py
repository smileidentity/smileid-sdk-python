"""Matrix item 2: JWT token lifecycle — one token minted per request."""

from __future__ import annotations

import itertools
from typing import Any, Dict

import httpx
import pytest

import usesmileid
from tests.conftest import (
    BASE_URL,
    JPEG_BYTES,
    LIVENESS,
    consent_dict,
    make_client,
    parse_multipart,
    user_details_dict,
)
from usesmileid.errors import ValidationError
from usesmileid.generated import operations

ACCEPTED = {"status": "Accepted", "job_id": "job_x", "user_id": "user_x"}
PROCESSING = {"status": "processing", "job_id": "job_x"}

_KYC_ID = {"country": "NG", "id_type": "NIN", "id_number": "12345678901"}
_DOC_IMAGES = {
    "selfie_image": JPEG_BYTES,
    "liveness_images": LIVENESS,
    "document": JPEG_BYTES,
    "country": "NG",
}
_AML = {"countries": ["NG"], "full_name": "Jane Doe"}
_SELFIE = {"selfie_image": JPEG_BYTES, "liveness_images": LIVENESS}


def _person() -> Dict[str, Any]:
    return {"consent": consent_dict(), "user_details": user_details_dict()}


# operation -> (method, path, status, call with user "user-1")
_OPERATIONS: Dict[str, Any] = {
    "enhanced_kyc": (
        "POST",
        "/v3/enhanced_kyc",
        202,
        lambda c: c.enhanced_kyc.verify(**_KYC_ID, **_person(), user_id="user-1"),
    ),
    "document_verification": (
        "POST",
        "/v3/document_verification",
        202,
        lambda c: c.documents.verify(**_DOC_IMAGES, **_person(), user_id="user-1"),
    ),
    "enhanced_document_verification": (
        "POST",
        "/v3/enhanced_document_verification",
        202,
        lambda c: c.documents.verify_enhanced(
            **_DOC_IMAGES, id_type="PASSPORT", **_person(), user_id="user-1"
        ),
    ),
    "residency_document_verification": (
        "POST",
        "/v3/residency_document_verification",
        202,
        lambda c: c.documents.verify_residency(
            **_DOC_IMAGES, visa=JPEG_BYTES, **_person(), user_id="user-1"
        ),
    ),
    "biometric_kyc": (
        "POST",
        "/v3/biometric_kyc",
        202,
        lambda c: c.biometric_kyc.verify(**_KYC_ID, **_SELFIE, **_person(), user_id="user-1"),
    ),
    "smart_selfie_registration": (
        "POST",
        "/v3/registration",
        202,
        lambda c: c.biometric.enroll(**_SELFIE, **_person(), user_id="user-1"),
    ),
    "smart_selfie_authentication": (
        "POST",
        "/v3/authentication",
        202,
        lambda c: c.biometric.authenticate(**_SELFIE, **_person(), user_id="user-1"),
    ),
    "smart_selfie_compare": (
        "POST",
        "/v3/compare",
        202,
        lambda c: c.biometric.compare(
            selfie_image=JPEG_BYTES,
            comparison_image=JPEG_BYTES,
            comparison_image_type="id_card",
            **_person(),
            user_id="user-1",
        ),
    ),
    "one_time_aml": (
        "POST",
        "/v3/aml",
        202,
        lambda c: c.aml.screen(**_AML, **_person(), user_id="user-1"),
    ),
    "aml": (
        "POST",
        "/v3/aml/monitoring",
        202,
        lambda c: c.aml.monitor(**_AML, **_person(), user_id="user-1"),
    ),
}

_UNBOUND: Dict[str, Any] = {
    "status": ("GET", "/v3/status/job_x", 200, lambda c: c.verifications.retrieve("job_x")),
    "replay": ("POST", "/v3/replay/job_x", 202, lambda c: c.verifications.replay("job_x")),
    "report_fraud": (
        "POST",
        "/v3/users/user-1/report_fraud",
        200,
        lambda c: c.users.flag_fraud(
            "user-1", reason="ACCOUNT_TAKEOVER", reported_by="risk@partner.example"
        ),
    ),
    "id_status": (
        "GET",
        "/v3/services/id_status",
        200,
        lambda c: c.services.id_status(country="NG", id_type="NIN"),
    ),
}


def _enhanced_kyc(client: usesmileid.Client, **kwargs: Any) -> Any:
    return client.enhanced_kyc.verify(**_KYC_ID, **_person(), **kwargs)


def _enrolled_kyc(client: usesmileid.Client, **kwargs: Any) -> Any:
    return client.biometric_kyc.verify(
        use_enrolled_image=True, user_id="user-1", **_KYC_ID, **_person(), **kwargs
    )


def _token_claims(request: httpx.Request) -> Dict[str, str]:
    if not request.content:
        return {}
    return {p["name"]: p["body"].decode() for p in parse_multipart(request)}


def _token_route(respx_mock: Any) -> Any:
    """Mint ``token-1``, ``token-2``, ... so each request's token is identifiable."""
    counter = itertools.count(1)
    return respx_mock.post(f"{BASE_URL}/v3/token").mock(
        side_effect=lambda _request: httpx.Response(200, json={"token": f"token-{next(counter)}"})
    )


def _route(respx_mock: Any, method: str, path: str, status: int) -> Any:
    body = ACCEPTED if status == 202 else PROCESSING
    return respx_mock.route(method=method, url=f"{BASE_URL}{path}").mock(
        return_value=httpx.Response(status, json=body)
    )


@pytest.mark.parametrize("product", sorted(_OPERATIONS))
def test_job_token_binds_its_user_and_product(respx_mock: Any, product: str) -> None:
    method, path, status, call = _OPERATIONS[product]
    token_route = _token_route(respx_mock)
    _route(respx_mock, method, path, status)
    call(make_client())
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": product,
    }


@pytest.mark.parametrize("name", sorted(_UNBOUND))
def test_non_job_token_binds_nothing(respx_mock: Any, name: str) -> None:
    method, path, status, call = _UNBOUND[name]
    token_route = _token_route(respx_mock)
    _route(respx_mock, method, path, status)
    call(make_client())
    assert token_route.call_count == 1
    assert token_route.calls.last.request.content == b""


def test_aml_sync_token_binds_its_user_and_product(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    _route(respx_mock, "POST", "/v3/aml/sync", 200)
    respx_mock.post(f"{BASE_URL}/v3/aml/sync").mock(
        return_value=httpx.Response(200, json={"status": "clear", "message": "ok"})
    )
    make_client().aml.screen_sync(**_AML, **_person(), user_id="user-1")
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": "one_time_aml",
    }


@pytest.mark.parametrize("sync", [False, True])
def test_basic_kyc_token_binds_only_its_product(respx_mock: Any, sync: bool) -> None:
    # The spec gives Basic KYC no user_id, so the token carries only the product.
    token_route = _token_route(respx_mock)
    if sync:
        respx_mock.post(f"{BASE_URL}/v3/basic_kyc/sync").mock(
            return_value=httpx.Response(200, json={"status": "clear", "message": "ok"})
        )
        make_client().basic_kyc.verify_sync(**_KYC_ID, **_person())
    else:
        _route(respx_mock, "POST", "/v3/basic_kyc", 202)
        make_client().basic_kyc.verify(**_KYC_ID, **_person())
    assert _token_claims(token_route.calls.last.request) == {"product": "basic_kyc"}


def test_aml_news_token_binds_only_product(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    respx_mock.get(f"{BASE_URL}/v3/aml/monitoring/job_x/news/ref_1").mock(
        return_value=httpx.Response(
            200,
            json={
                "job_id": "job_x",
                "product": "aml_monitoring_news",
                "user_id": "user-1",
                "meta": {"current_page": 1, "limit": 25, "total_count": 0},
                "news": [],
            },
        )
    )
    make_client().aml.monitoring_news("job_x", "ref_1", news_category="financial_crime")
    assert _token_claims(token_route.calls.last.request) == {"product": "aml"}


def test_job_without_user_binds_only_product(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    _route(respx_mock, "POST", "/v3/enhanced_kyc", 202)
    _enhanced_kyc(make_client())
    assert _token_claims(token_route.calls.last.request) == {"product": "enhanced_kyc"}


def test_each_job_sends_the_token_minted_for_it(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    kyc_route = _route(respx_mock, "POST", "/v3/enhanced_kyc", 202)
    client = make_client()
    for _ in range(3):
        _enhanced_kyc(client)
    assert token_route.call_count == 3
    sent = [call.request.headers["SmileID-Token"] for call in kyc_route.calls]
    assert sent == ["token-1", "token-2", "token-3"]


def test_401_is_not_retried(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    kyc_route = respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(401, json={"status": "Unauthorized", "message": "nope"})
    )
    with pytest.raises(usesmileid.errors.AuthenticationError):
        _enhanced_kyc(make_client())
    assert kyc_route.call_count == 1
    assert token_route.call_count == 1


def test_retries_reuse_the_request_token(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    status_route = respx_mock.get(f"{BASE_URL}/v3/status/job_x").mock(
        side_effect=[
            httpx.Response(503, json={"status": "error", "message": "busy"}),
            httpx.Response(200, json=PROCESSING),
        ]
    )
    make_client().verifications.retrieve("job_x")
    assert token_route.call_count == 1
    sent = [call.request.headers["SmileID-Token"] for call in status_route.calls]
    assert sent == ["token-1", "token-1"]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401, json={"status": "Unauthorized", "message": "bad key"}),
         usesmileid.errors.AuthenticationError),
        (httpx.Response(503, json={"status": "error", "message": "busy"}),
         usesmileid.errors.APIError),
        (httpx.Response(200, json={"token": ""}), usesmileid.errors.UnexpectedResponseError),
    ],
    ids=["401", "503", "empty-token"],
)
def test_failed_mint_never_sends_the_job(
    respx_mock: Any, response: httpx.Response, error: type
) -> None:
    respx_mock.post(f"{BASE_URL}/v3/token").mock(return_value=response)
    kyc_route = _route(respx_mock, "POST", "/v3/enhanced_kyc", 202)
    with pytest.raises(error):
        _enhanced_kyc(make_client())
    assert not kyc_route.called


def test_mint_uses_the_request_timeout(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    _route(respx_mock, "POST", "/v3/enhanced_kyc", 202)
    _enhanced_kyc(make_client(), timeout=7.0)
    assert token_route.calls.last.request.extensions["timeout"]["read"] == 7.0


@pytest.mark.parametrize("user_id", ["", " user-1", "user-1 "])
def test_empty_or_padded_user_id_is_rejected(respx_mock: Any, user_id: str) -> None:
    with pytest.raises(usesmileid.errors.ValidationError, match="user_id"):
        _enhanced_kyc(make_client(), user_id=user_id)
    assert not respx_mock.calls


def test_enrolled_image_grant_is_bound_to_the_job_token(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    kyc_route = _route(respx_mock, "POST", "/v3/biometric_kyc", 202)
    _enrolled_kyc(make_client())
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": "biometric_kyc",
        "use_enrolled_image": "true",
    }
    job_parts = {p["name"] for p in parse_multipart(kyc_route.calls.last.request)}
    assert not job_parts & {"use_enrolled_image", "selfie_image", "liveness_images"}


def test_grant_does_not_reach_later_requests(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    kyc_route = _route(respx_mock, "POST", "/v3/biometric_kyc", 202)
    status_route = _route(respx_mock, "GET", "/v3/status/job_x", 200)
    client = make_client()
    _enrolled_kyc(client)
    client.verifications.retrieve("job_x")
    assert kyc_route.calls.last.request.headers["SmileID-Token"] == "token-1"
    assert status_route.calls.last.request.headers["SmileID-Token"] == "token-2"
    assert _token_claims(token_route.calls.last.request) == {}


def test_transport_refuses_a_grant_without_a_user(respx_mock: Any) -> None:
    client = make_client()
    request = operations.biometric_kyc(
        consent=consent_dict(),
        user_details=user_details_dict(),
        **_KYC_ID,
    )
    with pytest.raises(usesmileid.errors.ValidationError, match="user_id"):
        client._transport.send(request, use_enrolled_image=True)
    assert not respx_mock.calls


@pytest.mark.parametrize("value", ["true", "false", 1])
def test_grant_accepts_only_a_bool(respx_mock: Any, value: Any) -> None:
    with pytest.raises(usesmileid.errors.ValidationError, match="bool"):
        make_client().biometric_kyc.verify(
            use_enrolled_image=value, user_id="user-1", **_KYC_ID, **_person()
        )
    assert not respx_mock.calls




_DOC_METHODS = [
    ("verify", "/v3/document_verification", "document_verification", {}),
    (
        "verify_enhanced",
        "/v3/enhanced_document_verification",
        "enhanced_document_verification",
        {"id_type": "PASSPORT"},
    ),
    (
        "verify_residency",
        "/v3/residency_document_verification",
        "residency_document_verification",
        {"visa": JPEG_BYTES},
    ),
]


@pytest.mark.parametrize(("method", "path", "product", "extra"), _DOC_METHODS)
def test_document_enrolled_image_grant_is_bound_to_the_job_token(
    respx_mock: Any, method: str, path: str, product: str, extra: Dict[str, Any]
) -> None:
    """With the grant the selfie is never sent, and liveness images still are."""
    token_route = _token_route(respx_mock)
    doc_route = _route(respx_mock, "POST", path, 202)
    getattr(make_client().documents, method)(
        use_enrolled_image=True,
        user_id="user-1",
        **_DOC_IMAGES,
        **_person(),
        **extra,
    )
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": product,
        "use_enrolled_image": "true",
    }
    request = doc_route.calls.last.request
    names = [p["name"] for p in parse_multipart(request)]
    assert "selfie_image" not in names
    assert "use_enrolled_image" not in names
    assert names.count("liveness_images") == len(LIVENESS)
    assert "User-ID" not in request.headers
    assert "SmileID-Partner-ID" not in request.headers
    assert dict(
        (p["name"], p["body"]) for p in parse_multipart(request) if p["name"] == "user_id"
    ) == {"user_id": b"user-1"}


@pytest.mark.parametrize(("method", "path", "product", "extra"), _DOC_METHODS)
def test_document_without_grant_mints_no_grant(
    respx_mock: Any, method: str, path: str, product: str, extra: Dict[str, Any]
) -> None:
    token_route = _token_route(respx_mock)
    doc_route = _route(respx_mock, "POST", path, 202)
    getattr(make_client().documents, method)(
        user_id="user-1", **_DOC_IMAGES, **_person(), **extra
    )
    assert "use_enrolled_image" not in _token_claims(token_route.calls.last.request)
    names = [p["name"] for p in parse_multipart(doc_route.calls.last.request)]
    assert "selfie_image" in names


@pytest.mark.parametrize(("method", "path", "product", "extra"), _DOC_METHODS)
@pytest.mark.parametrize(
    ("grant", "user_id", "match"),
    [(True, None, "user_id is required"), (True, "", "user_id is required"), ("true", "u", "bool")],
)
def test_document_grant_validation(
    respx_mock: Any,
    method: str,
    path: str,
    product: str,
    extra: Dict[str, Any],
    grant: Any,
    user_id: Any,
    match: str,
) -> None:
    with pytest.raises(usesmileid.errors.ValidationError, match=match):
        getattr(make_client().documents, method)(
            use_enrolled_image=grant, user_id=user_id, **_DOC_IMAGES, **_person(), **extra
        )
    assert not respx_mock.calls


@pytest.mark.parametrize(("method", "path", "product", "extra"), _DOC_METHODS)
def test_document_grant_still_checks_the_selfie_type(
    respx_mock: Any, method: str, path: str, product: str, extra: Dict[str, Any]
) -> None:
    with pytest.raises(usesmileid.errors.ValidationError, match="binary input"):
        getattr(make_client().documents, method)(
            use_enrolled_image=True,
            user_id="user-1",
            **{**_DOC_IMAGES, "selfie_image": 42},
            **_person(),
            **extra,
        )
    assert not respx_mock.calls


# -- allow_new_enroll: a token grant, never a job body field ------------------


def _enroll(client: usesmileid.Client, **kwargs: Any) -> Any:
    return client.biometric.enroll(**_SELFIE, **_person(), **kwargs)


def _compare(client: usesmileid.Client, **kwargs: Any) -> Any:
    return client.biometric.compare(
        selfie_image=JPEG_BYTES,
        comparison_image=JPEG_BYTES,
        comparison_image_type="id_card",
        **_person(),
        **kwargs,
    )


_GRANT_CALLS = [
    pytest.param(_enroll, "/v3/registration", "smart_selfie_registration", id="enroll"),
    pytest.param(_compare, "/v3/compare", "smart_selfie_compare", id="compare"),
]


@pytest.mark.parametrize(("call", "path", "product"), _GRANT_CALLS)
def test_allow_new_enroll_is_bound_to_the_token_not_the_body(
    respx_mock: Any, call: Any, path: str, product: str
) -> None:
    token_route = _token_route(respx_mock)
    job_route = _route(respx_mock, "POST", path, 202)
    call(make_client(), allow_new_enroll=True, user_id="user-1")
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": product,
        "allow_new_enroll": "true",
    }
    request = job_route.calls.last.request
    names = [p["name"] for p in parse_multipart(request)]
    assert "allow_new_enroll" not in names
    assert names.count("user_id") == 1
    assert "User-ID" not in request.headers


@pytest.mark.parametrize("value", [None, False])
@pytest.mark.parametrize(("call", "path", "product"), _GRANT_CALLS)
def test_allow_new_enroll_off_mints_no_grant(
    respx_mock: Any, call: Any, path: str, product: str, value: Any
) -> None:
    token_route = _token_route(respx_mock)
    job_route = _route(respx_mock, "POST", path, 202)
    call(make_client(), allow_new_enroll=value, user_id="user-1")
    assert _token_claims(token_route.calls.last.request) == {
        "user_id": "user-1",
        "product": product,
    }
    assert "allow_new_enroll" not in [
        p["name"] for p in parse_multipart(job_route.calls.last.request)
    ]


@pytest.mark.parametrize("user_id", [None, "", "  "])
@pytest.mark.parametrize(("call", "path", "product"), _GRANT_CALLS)
def test_allow_new_enroll_requires_user_id(
    respx_mock: Any, call: Any, path: str, product: str, user_id: Any
) -> None:
    token_route = _token_route(respx_mock)
    with pytest.raises(ValidationError, match="user_id is required"):
        call(make_client(), allow_new_enroll=True, user_id=user_id)
    assert token_route.call_count == 0


@pytest.mark.parametrize("value", ["false", "true", 1, 0])
@pytest.mark.parametrize(("call", "path", "product"), _GRANT_CALLS)
def test_allow_new_enroll_must_be_a_bool(
    respx_mock: Any, call: Any, path: str, product: str, value: Any
) -> None:
    token_route = _token_route(respx_mock)
    with pytest.raises(ValidationError, match="must be true or false"):
        call(make_client(), allow_new_enroll=value, user_id="user-1")
    assert token_route.call_count == 0


def test_both_grants_on_one_token_are_refused(respx_mock: Any) -> None:
    token_route = _token_route(respx_mock)
    request = operations.biometric_kyc(
        consent=consent_dict(),
        country="NG",
        id_type="NIN",
        id_number="12345678901",
        user_details=user_details_dict(),
        user_id="user-1",
    )
    transport = make_client()._transport
    with pytest.raises(
        ValidationError,
        match="use_enrolled_image and allow_new_enroll cannot both be true",
    ):
        transport.send(request, use_enrolled_image=True, allow_new_enroll=True)
    assert token_route.call_count == 0


def test_allow_new_enroll_builders_never_send_it_in_the_body() -> None:
    kwargs: Dict[str, Any] = {
        "selfie_image": ("s.jpg", b"x", "image/jpeg"),
        "consent": {},
        "user_details": {},
        "allow_new_enroll": True,
        "user_id": "user-1",
    }
    registration = operations.registration(liveness_images=[], **kwargs)
    compare = operations.compare(
        comparison_image=("c.jpg", b"x", "image/jpeg"), comparison_image_type="id_card", **kwargs
    )
    for request in (registration, compare):
        assert ("allow_new_enroll", "true") not in request.text_parts
        assert ("user_id", "user-1") in request.text_parts
        assert request.user_id_header is None
