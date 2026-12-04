"""Matrix item 4: error hierarchy over both wire shapes."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import usesmileid
from tests.conftest import BASE_URL, consent_dict, make_client, user_details_dict


def _verify(client: usesmileid.Client) -> Any:
    return client.enhanced_kyc.verify(
        country="NG",
        id_type="NIN",
        id_number="12345678901",
        user_details=user_details_dict(),
        consent=consent_dict(),
    )


def test_400_status_message_shape(respx_mock: Any, mock_token: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            400,
            json={
                "status": "Bad Request",
                "message": "Either email or phone_number is required.",
            },
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.InvalidRequestError) as excinfo:
        _verify(client)
    err = excinfo.value
    assert err.status_code == 400
    assert err.status == "Bad Request"
    assert err.message == "Either email or phone_number is required."
    assert err.code is None
    assert err.raw_body is not None and "phone_number" in err.raw_body
    assert err.job_id is None


@pytest.mark.parametrize(
    "header_name", ["SmileID-Job-ID", "smileid-job-id", "SMILEID-JOB-ID"]
)
def test_408_carries_the_job_id_header(
    respx_mock: Any, mock_token: Any, header_name: str
) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            408,
            json={"status": "Request Timeout", "message": "The ID authority timed out."},
            headers={header_name: "job_01h8x9y2z3a4b5c6d7e8f9g0h1"},
        )
    )
    with pytest.raises(usesmileid.errors.SmileIDError) as excinfo:
        _verify(make_client())
    err = excinfo.value
    assert err.status_code == 408
    assert err.job_id == "job_01h8x9y2z3a4b5c6d7e8f9g0h1"


@pytest.mark.parametrize(("value", "expected"), [("  job_1  ", "job_1"), ("   ", None), ("", None)])
def test_job_id_header_is_stripped_and_blank_counts_as_absent(
    respx_mock: Any, mock_token: Any, value: str, expected: Any
) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            408, json={"message": "timeout"}, headers={"SmileID-Job-ID": value}
        )
    )
    with pytest.raises(usesmileid.errors.SmileIDError) as excinfo:
        _verify(make_client())
    assert excinfo.value.job_id == expected


def test_error_without_job_id_header_has_none(respx_mock: Any, mock_token: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(500, json={"message": "Internal server error"})
    )
    with pytest.raises(usesmileid.errors.APIError) as excinfo:
        _verify(make_client())
    assert excinfo.value.job_id is None


def test_job_id_defaults_to_none_when_constructed_directly() -> None:
    err = usesmileid.errors.SmileIDError("boom", status_code=500)
    assert err.job_id is None
    assert usesmileid.errors.APIError("boom", job_id="job_1").job_id == "job_1"


def test_402_payment_required(respx_mock: Any, mock_token: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            402,
            json={"status": "Payment Required", "message": "Insufficient wallet balance."},
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.PaymentRequiredError) as excinfo:
        _verify(client)
    assert excinfo.value.message == "Insufficient wallet balance."


def test_413_payload_too_large(respx_mock: Any, mock_token: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            413,
            json={"status": "Content Too Large", "message": "selfie_image is too large."},
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.PayloadTooLargeError):
        _verify(client)


def test_services_error_code_shape(respx_mock: Any) -> None:
    """The {error, code} shape on unauthenticated services endpoints."""
    respx_mock.get(f"{BASE_URL}/v3/services/bank_codes").mock(
        return_value=httpx.Response(
            403,
            json={"error": "You are not authorized to do that.", "code": "2413"},
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.PermissionError) as excinfo:
        client.services.bank_codes()
    err = excinfo.value
    assert err.status_code == 403
    assert err.message == "You are not authorized to do that."
    assert err.code == "2413"
    assert err.status is None  # no status text in the {error, code} shape


def test_id_status_message_status_ordering(respx_mock: Any, mock_token: Any) -> None:
    """id_status reorders keys to {message, status}; same parsing rules apply."""
    respx_mock.get(f"{BASE_URL}/v3/services/id_status").mock(
        return_value=httpx.Response(
            400, json={"message": '"country" is required', "status": "Bad Request"}
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.InvalidRequestError) as excinfo:
        client.services.id_status(country="", id_type="NIN")
    assert excinfo.value.message == '"country" is required'
    assert excinfo.value.status == "Bad Request"


def test_non_json_body_falls_back_to_reason_phrase(
    respx_mock: Any, mock_token: Any
) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(502, text="<html>Bad Gateway</html>")
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.APIError) as excinfo:
        _verify(client)
    assert excinfo.value.status_code == 502
    assert excinfo.value.message  # falls back to the reason phrase
    assert excinfo.value.raw_body == "<html>Bad Gateway</html>"


def test_retrieve_404_returns_not_found_jobstatus_not_error(
    respx_mock: Any, mock_token: Any
) -> None:
    """404 from status returns a JobStatus, never NotFoundError."""
    respx_mock.get(f"{BASE_URL}/v3/status/job_missing").mock(
        return_value=httpx.Response(
            404,
            json={
                "status": "not_found",
                "job_id": "job_missing",
                "user_id": "unknown",
                "message": "Verification not found",
            },
        )
    )
    client = make_client()
    status = client.verifications.retrieve("job_missing")
    assert status.status == "not_found"
    assert status.is_not_found
    assert status.message == "Verification not found"


def test_replay_404_still_raises_not_found(respx_mock: Any, mock_token: Any) -> None:
    """Only verifications.retrieve treats 404 specially; replay raises."""
    respx_mock.post(f"{BASE_URL}/v3/replay/job_missing").mock(
        return_value=httpx.Response(
            404, json={"status": "Not Found", "message": "Verification not found"}
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.NotFoundError):
        client.verifications.replay("job_missing")


@pytest.mark.parametrize("status_code", [200, 201, 202, 204, 299])
def test_any_2xx_is_success(respx_mock: Any, mock_token: Any, status_code: int) -> None:
    """Success is any 2xx, as in the other SDKs, not a per-operation list."""
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            status_code,
            json={"status": "accepted", "message": "ok", "job_id": "job_1", "user_id": "u"},
        )
    )
    assert _verify(make_client()).job_id == "job_1"


@pytest.mark.parametrize("status_code", [199, 300, 304])
def test_non_2xx_outside_errors_raises(
    respx_mock: Any, mock_token: Any, status_code: int
) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(status_code, json={"status": "x", "message": "y"})
    )
    with pytest.raises(usesmileid.errors.SmileIDError) as excinfo:
        _verify(make_client())
    assert excinfo.value.status_code == status_code


def test_token_mint_accepts_any_2xx(respx_mock: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/token").mock(
        return_value=httpx.Response(201, json={"token": "tok"})
    )
    route = respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(202, json={"status": "accepted", "job_id": "job_1"})
    )
    _verify(make_client())
    assert route.calls.last.request.headers["SmileID-Token"] == "tok"


def test_429_rate_limit(respx_mock: Any, mock_token: Any) -> None:
    respx_mock.post(f"{BASE_URL}/v3/enhanced_kyc").mock(
        return_value=httpx.Response(
            429, json={"status": "Too Many Requests", "message": "Slow down"}
        )
    )
    client = make_client()
    with pytest.raises(usesmileid.errors.RateLimitError):
        _verify(client)


def test_error_hierarchy_all_subclass_base() -> None:
    for klass in (
        usesmileid.errors.InvalidRequestError,
        usesmileid.errors.AuthenticationError,
        usesmileid.errors.PaymentRequiredError,
        usesmileid.errors.PermissionError,
        usesmileid.errors.NotFoundError,
        usesmileid.errors.ConflictError,
        usesmileid.errors.PayloadTooLargeError,
        usesmileid.errors.RateLimitError,
        usesmileid.errors.APIError,
        usesmileid.errors.ConnectionError,
        usesmileid.errors.TimeoutError,
        usesmileid.errors.ValidationError,
    ):
        assert issubclass(klass, usesmileid.errors.SmileIDError)
    assert issubclass(usesmileid.errors.ValidationError, usesmileid.errors.InvalidRequestError)
