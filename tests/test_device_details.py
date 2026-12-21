"""device_details: the end user's IP address, sent on every job-creating request."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Tuple

import httpx
import pytest

from tests.conftest import (
    BASE_URL,
    JPEG_BYTES,
    LIVENESS,
    consent_dict,
    make_client,
    parse_multipart,
    user_details_dict,
)

DEVICE_DETAILS = [{"name": "ip", "value": "102.89.1.10"}]
COMMON: Dict[str, Any] = {"consent": consent_dict(), "user_details": user_details_dict()}
ID_KWARGS: Dict[str, Any] = {
    "country": "NG",
    "id_type": "NIN",
    "id_number": "12345678901",
    **COMMON,
}
AML_KWARGS: Dict[str, Any] = {"countries": ["NG"], "full_name": "John Doe", **COMMON}
SYNC_RESULT = {"status": "clear", "message": "Verification completed."}
ACCEPTED = {"status": "Accepted", "job_id": "job_1", "user_id": "user_1"}

# (path, status, call, kwargs)
CASES: List[Tuple[str, int, Callable[[Any], Any], Dict[str, Any]]] = [
    ("/v3/enhanced_kyc", 202, lambda c: c.enhanced_kyc.verify, ID_KWARGS),
    ("/v3/enhanced_kyc/sync", 200, lambda c: c.enhanced_kyc.verify_sync, ID_KWARGS),
    ("/v3/basic_kyc", 202, lambda c: c.basic_kyc.verify, ID_KWARGS),
    ("/v3/basic_kyc/sync", 200, lambda c: c.basic_kyc.verify_sync, ID_KWARGS),
    (
        "/v3/document_verification",
        202,
        lambda c: c.documents.verify,
        {"document": JPEG_BYTES, "country": "NG", **COMMON},
    ),
    (
        "/v3/enhanced_document_verification",
        202,
        lambda c: c.documents.verify_enhanced,
        {"document": JPEG_BYTES, "country": "NG", "id_type": "DRIVERS_LICENSE", **COMMON},
    ),
    (
        "/v3/residency_document_verification",
        202,
        lambda c: c.documents.verify_residency,
        {"document": JPEG_BYTES, "visa": JPEG_BYTES, "country": "ZA", **COMMON},
    ),
    (
        "/v3/biometric_kyc",
        202,
        lambda c: c.biometric_kyc.verify,
        {**ID_KWARGS, "selfie_image": JPEG_BYTES, "liveness_images": LIVENESS},
    ),
    (
        "/v3/registration",
        202,
        lambda c: c.biometric.enroll,
        {"selfie_image": JPEG_BYTES, "liveness_images": LIVENESS, **COMMON},
    ),
    (
        "/v3/authentication",
        202,
        lambda c: c.biometric.authenticate,
        {"user_id": "u1", "selfie_image": JPEG_BYTES, "liveness_images": LIVENESS, **COMMON},
    ),
    (
        "/v3/compare",
        202,
        lambda c: c.biometric.compare,
        {
            "selfie_image": JPEG_BYTES,
            "comparison_image": JPEG_BYTES,
            "comparison_image_type": "ID_PHOTO",
            **COMMON,
        },
    ),
    ("/v3/aml", 202, lambda c: c.aml.screen, AML_KWARGS),
    ("/v3/aml/sync", 200, lambda c: c.aml.screen_sync, AML_KWARGS),
    ("/v3/aml/monitoring", 202, lambda c: c.aml.monitor, {"countries": ["NG"], **COMMON}),
    (
        "/v3/address",
        202,
        lambda c: c.address.verify,
        {"address": "1 Road", "country": "ZA", "id_number": "9001015800085", **COMMON},
    ),
    (
        "/v3/phone",
        202,
        lambda c: c.phone.verify,
        {"country": "NG", "phone_number": "+2348012345678", **COMMON},
    ),
]


@pytest.mark.parametrize("path,status,method,kwargs", CASES, ids=[c[0] for c in CASES])
def test_device_details_is_one_json_part(
    respx_mock: Any,
    mock_token: Any,
    path: str,
    status: int,
    method: Callable[[Any], Any],
    kwargs: Dict[str, Any],
) -> None:
    route = respx_mock.post(f"{BASE_URL}{path}").mock(
        return_value=httpx.Response(status, json=ACCEPTED if status == 202 else SYNC_RESULT)
    )
    client = make_client()

    method(client)(**kwargs)
    sent = {p["name"] for p in parse_multipart(route.calls.last.request)}
    assert "device_details" not in sent

    method(client)(**kwargs, device_details=DEVICE_DETAILS)
    parts = [p for p in parse_multipart(route.calls.last.request) if p["name"] == "device_details"]
    assert len(parts) == 1
    assert parts[0]["content_type"] == "application/json"
    assert parts[0]["filename"] is None
    assert json.loads(parts[0]["body"]) == DEVICE_DETAILS


SIGNALS = {
    "device_details": {
        "ip": "102.89.1.10",
        "ip_information": {"city": "Lagos", "country": "Nigeria", "isp": "Example ISP"},
    }
}


@pytest.mark.parametrize(
    "path,call,kwargs",
    [
        ("/v3/basic_kyc/sync", lambda c: c.basic_kyc.verify_sync, ID_KWARGS),
        ("/v3/enhanced_kyc/sync", lambda c: c.enhanced_kyc.verify_sync, ID_KWARGS),
        ("/v3/aml/sync", lambda c: c.aml.screen_sync, AML_KWARGS),
    ],
)
def test_sync_results_expose_device_signals_device_details(
    respx_mock: Any, mock_token: Any, path: str, call: Callable[[Any], Any], kwargs: Dict[str, Any]
) -> None:
    respx_mock.post(f"{BASE_URL}{path}").mock(
        return_value=httpx.Response(200, json={**SYNC_RESULT, "device_signals": SIGNALS})
    )
    result = call(make_client())(**kwargs)
    assert result.device_signals == SIGNALS
    assert result.device_signals["device_details"]["ip_information"]["city"] == "Lagos"
