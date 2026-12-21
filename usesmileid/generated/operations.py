"""Thin per-operation request builders.

Each function maps typed parameters to a wire :class:`Request` — assigning every
field to its destination (path / query / header / body scalar / body JSON part /
multipart binary). The hand-written transport executes the request.

Binary inputs reach these builders already normalized to ``(filename, bytes,
content_type)`` tuples by ``usesmileid.helpers.multipart``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

# A normalized binary part: (filename, raw bytes, content type).
BinaryPart = Tuple[str, bytes, str]


@dataclass
class Request:
    """Language-neutral description of one HTTP request."""

    method: str
    path: str
    authenticated: bool
    idempotent: bool
    needs_partner_id_header: bool = False
    user_id_header: Optional[str] = None
    query: Dict[str, str] = field(default_factory=dict)
    extra_headers: Dict[str, str] = field(default_factory=dict)
    text_parts: List[Tuple[str, str]] = field(default_factory=list)
    json_parts: List[Tuple[str, str]] = field(default_factory=list)
    binary_parts: List[Tuple[str, str, bytes, str]] = field(default_factory=list)
    body_kind: str = "none"  # "multipart" | "none"
    # Ignored: any 2xx is success. Kept only because removing a public field
    # is a breaking change; drop it in the next major version.
    ok_statuses: Tuple[int, ...] = (200, 202)
    # The spec's x-smile-token-product: the `product` claim the token needs.
    token_product: Optional[str] = None
    # Decode a 404 body as the result instead of raising.
    not_found_returns_body: bool = False


def _add_scalar(req: Request, name: str, value: object) -> None:
    if value is None:
        return
    if isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    req.text_parts.append((name, text))


def _add_json(req: Request, name: str, value: object) -> None:
    if value is None:
        return
    req.json_parts.append((name, json.dumps(value, separators=(",", ":"))))


def _add_binary(req: Request, name: str, part: Optional[BinaryPart]) -> None:
    if part is None:
        return
    filename, data, content_type = part
    req.binary_parts.append((name, filename, data, content_type))


def _add_binary_array(req: Request, name: str, parts: Optional[List[BinaryPart]]) -> None:
    for filename, data, content_type in parts or []:
        req.binary_parts.append((name, filename, data, content_type))


def token(
    partner_id: str,
    api_key: str,
    *,
    user_id: Optional[str] = None,
    product: Optional[str] = None,
    use_enrolled_image: bool = False,
    allow_new_enroll: bool = False,
) -> Request:
    """POST /v3/token — internal. Lowercase headers; claims to bind in the body."""
    req = Request(
        method="POST",
        path="/v3/token",
        authenticated=False,
        idempotent=True,
        extra_headers={"smileid-partner-id": partner_id, "smileid-api-key": api_key},
    )
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "product", product)
    if use_enrolled_image:
        _add_scalar(req, "use_enrolled_image", True)
    if allow_new_enroll:
        _add_scalar(req, "allow_new_enroll", True)
    if req.text_parts:
        req.body_kind = "multipart"
    return req


def _enhanced_kyc_request(
    path: str,
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str],
    bank_code: Optional[str],
    operator: Optional[str],
    partner_params: Optional[dict],
    metadata: Optional[list],
    device_details: Optional[list],
    user_id: Optional[str],
) -> Request:
    req = Request(
        method="POST",
        path=path,
        token_product="enhanced_kyc",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_type", id_type)
    _add_scalar(req, "id_number", id_number)
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "bank_code", bank_code)
    _add_scalar(req, "operator", operator)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def enhanced_kyc(
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str] = None,
    bank_code: Optional[str] = None,
    operator: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/enhanced_kyc. No Partner-ID header; user_id in BODY."""
    return _enhanced_kyc_request(
        "/v3/enhanced_kyc",
        country=country,
        id_type=id_type,
        id_number=id_number,
        user_details=user_details,
        consent=consent,
        callback_url=callback_url,
        bank_code=bank_code,
        operator=operator,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
        user_id=user_id,
    )


def enhanced_kyc_sync(
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str] = None,
    bank_code: Optional[str] = None,
    operator: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/enhanced_kyc/sync. 200 carries the result; never retried."""
    return _enhanced_kyc_request(
        "/v3/enhanced_kyc/sync",
        country=country,
        id_type=id_type,
        id_number=id_number,
        user_details=user_details,
        consent=consent,
        callback_url=callback_url,
        bank_code=bank_code,
        operator=operator,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
        user_id=user_id,
    )


def _basic_kyc_request(
    path: str,
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str],
    bank_code: Optional[str],
    operator: Optional[str],
    partner_params: Optional[dict],
    metadata: Optional[list],
    device_details: Optional[list],
) -> Request:
    req = Request(
        method="POST",
        path=path,
        token_product="basic_kyc",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_type", id_type)
    _add_scalar(req, "id_number", id_number)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "bank_code", bank_code)
    _add_scalar(req, "operator", operator)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def basic_kyc(
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str] = None,
    bank_code: Optional[str] = None,
    operator: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/basic_kyc. No Partner-ID or User-ID header."""
    return _basic_kyc_request(
        "/v3/basic_kyc",
        country=country,
        id_type=id_type,
        id_number=id_number,
        user_details=user_details,
        consent=consent,
        callback_url=callback_url,
        bank_code=bank_code,
        operator=operator,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )


def basic_kyc_sync(
    *,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    consent: dict,
    callback_url: Optional[str] = None,
    bank_code: Optional[str] = None,
    operator: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/basic_kyc/sync. 200 carries the result; never retried."""
    return _basic_kyc_request(
        "/v3/basic_kyc/sync",
        country=country,
        id_type=id_type,
        id_number=id_number,
        user_details=user_details,
        consent=consent,
        callback_url=callback_url,
        bank_code=bank_code,
        operator=operator,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )


def document_verification(
    *,
    document: BinaryPart,
    consent: dict,
    country: str,
    user_details: dict,
    selfie_image: Optional[BinaryPart] = None,
    liveness_images: Optional[List[BinaryPart]] = None,
    document_back: Optional[BinaryPart] = None,
    id_type: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/document_verification. user_id in BODY."""
    req = Request(
        method="POST",
        path="/v3/document_verification",
        token_product="document_verification",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_type", id_type)
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_binary(req, "selfie_image", selfie_image)
    _add_binary_array(req, "liveness_images", liveness_images)
    _add_binary(req, "document", document)
    _add_binary(req, "document_back", document_back)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def enhanced_document_verification(
    *,
    document: BinaryPart,
    consent: dict,
    country: str,
    id_type: str,
    user_details: dict,
    selfie_image: Optional[BinaryPart] = None,
    liveness_images: Optional[List[BinaryPart]] = None,
    document_back: Optional[BinaryPart] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/enhanced_document_verification. id_type required."""
    req = document_verification(
        selfie_image=selfie_image,
        liveness_images=liveness_images,
        document=document,
        consent=consent,
        country=country,
        user_details=user_details,
        document_back=document_back,
        id_type=id_type,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
        user_id=user_id,
    )
    req.path = "/v3/enhanced_document_verification"
    req.token_product = "enhanced_document_verification"
    return req


def residency_document_verification(
    *,
    document: BinaryPart,
    visa: BinaryPart,
    consent: dict,
    country: str,
    id_type: str,
    user_details: dict,
    selfie_image: Optional[BinaryPart] = None,
    liveness_images: Optional[List[BinaryPart]] = None,
    document_back: Optional[BinaryPart] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/residency_document_verification. id_type must be PASSPORT; visa required."""
    req = document_verification(
        selfie_image=selfie_image,
        liveness_images=liveness_images,
        document=document,
        consent=consent,
        country=country,
        user_details=user_details,
        document_back=document_back,
        id_type=id_type,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
        user_id=user_id,
    )
    req.path = "/v3/residency_document_verification"
    req.token_product = "residency_document_verification"
    _add_binary(req, "visa", visa)
    return req


def biometric_kyc(
    *,
    consent: dict,
    country: str,
    id_type: str,
    id_number: str,
    user_details: dict,
    selfie_image: Optional[BinaryPart] = None,
    liveness_images: Optional[List[BinaryPart]] = None,
    callback_url: Optional[str] = None,
    sandbox_result: Optional[float] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/biometric_kyc. user_id in BODY."""
    req = Request(
        method="POST",
        path="/v3/biometric_kyc",
        token_product="biometric_kyc",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_type", id_type)
    _add_scalar(req, "id_number", id_number)
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "sandbox_result", sandbox_result)
    _add_binary(req, "selfie_image", selfie_image)
    _add_binary_array(req, "liveness_images", liveness_images)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def registration(
    *,
    selfie_image: BinaryPart,
    liveness_images: List[BinaryPart],
    consent: dict,
    user_details: dict,
    allow_new_enroll: Optional[bool] = None,
    callback_url: Optional[str] = None,
    sandbox_result: Optional[float] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/registration. user_id in BODY.

    ``allow_new_enroll`` is accepted for compatibility but never sent in the
    body: the API reads it only from the token request.
    """
    req = Request(
        method="POST",
        path="/v3/registration",
        token_product="smart_selfie_registration",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "sandbox_result", sandbox_result)
    _add_binary(req, "selfie_image", selfie_image)
    _add_binary_array(req, "liveness_images", liveness_images)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def authentication(
    *,
    user_id: str,
    consent: dict,
    user_details: dict,
    selfie_image: BinaryPart,
    liveness_images: List[BinaryPart],
    callback_url: Optional[str] = None,
    sandbox_result: Optional[float] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/authentication. user_id in BODY (required)."""
    req = Request(
        method="POST",
        path="/v3/authentication",
        token_product="smart_selfie_authentication",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "sandbox_result", sandbox_result)
    _add_binary(req, "selfie_image", selfie_image)
    _add_binary_array(req, "liveness_images", liveness_images)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def compare(
    *,
    selfie_image: BinaryPart,
    comparison_image: BinaryPart,
    comparison_image_type: str,
    consent: dict,
    user_details: dict,
    liveness_images: Optional[List[BinaryPart]] = None,
    allow_new_enroll: Optional[bool] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    sandbox_result: Optional[float] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/compare. user_id optional in BODY.

    ``allow_new_enroll`` is accepted for compatibility but never sent in the
    body: the API reads it only from the token request.
    """
    req = Request(
        method="POST",
        path="/v3/compare",
        token_product="smart_selfie_compare",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "comparison_image_type", comparison_image_type)
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "sandbox_result", sandbox_result)
    _add_binary(req, "selfie_image", selfie_image)
    _add_binary(req, "comparison_image", comparison_image)
    _add_binary_array(req, "liveness_images", liveness_images)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def get_status(job_id: str) -> Request:
    """GET /v3/status/{jobId}. 404 returns a JobStatus body."""
    return Request(
        method="GET",
        path=f"/v3/status/{quote(job_id, safe='')}",
        authenticated=True,
        idempotent=True,
        not_found_returns_body=True,
    )


def replay(job_id: str, callback_url: Optional[str] = None) -> Request:
    """POST /v3/replay/{job_id}. Optional multipart body; no body when
    callback_url is omitted."""
    req = Request(
        method="POST",
        path=f"/v3/replay/{quote(job_id, safe='')}",
        authenticated=True,
        idempotent=False,
        body_kind="multipart" if callback_url else "none",
    )
    _add_scalar(req, "callback_url", callback_url)
    return req


def report_fraud(
    user_id: str,
    *,
    is_fraud: bool,
    reported_by: str,
    reason: Optional[str] = None,
    notes: Optional[str] = None,
) -> Request:
    """POST /v3/users/{user_id}/report_fraud. Multipart."""
    req = Request(
        method="POST",
        path=f"/v3/users/{quote(user_id, safe='')}/report_fraud",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "is_fraud", is_fraud)
    _add_scalar(req, "reported_by", reported_by)
    _add_scalar(req, "reason", reason)
    _add_scalar(req, "notes", notes)
    return req


def bank_codes(country: Optional[str] = None) -> Request:
    """GET /v3/services/bank_codes. No auth."""
    query = {"country": country} if country else {}
    return Request(
        method="GET",
        path="/v3/services/bank_codes",
        authenticated=False,
        idempotent=True,
        query=query,
    )


def supported_id_types(country: Optional[str] = None) -> Request:
    """GET /v3/services/supported_id_types. No auth."""
    query = {"country": country} if country else {}
    return Request(
        method="GET",
        path="/v3/services/supported_id_types",
        authenticated=False,
        idempotent=True,
        query=query,
    )


def supported_documents(
    continent: Optional[str] = None,
    country_code: Optional[str] = None,
    locale: Optional[str] = None,
) -> Request:
    """GET /v3/services/supported_documents. No auth."""
    query: Dict[str, str] = {}
    if continent:
        query["continent"] = continent
    if country_code:
        query["country_code"] = country_code
    if locale:
        query["locale"] = locale
    return Request(
        method="GET",
        path="/v3/services/supported_documents",
        authenticated=False,
        idempotent=True,
        query=query,
    )


def id_status(
    country: str, id_type: str, sandbox_status: Optional[str] = None
) -> Request:
    """GET /v3/services/id_status. Token required."""
    query = {"country": country, "id_type": id_type}
    if sandbox_status is not None:
        query["sandbox_status"] = sandbox_status
    return Request(
        method="GET",
        path="/v3/services/id_status",
        authenticated=True,
        idempotent=True,
        query=query,
    )


def reset_id_number_rate_limit(*, country: str, id_type: str, id_number: str) -> Request:
    """POST /v3/services/id_number_rate_limit_reset. No product."""
    req = Request(
        method="POST",
        path="/v3/services/id_number_rate_limit_reset",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_type", id_type)
    _add_scalar(req, "id_number", id_number)
    return req


def _aml_request(
    path: str,
    token_product: str,
    *,
    countries: List[str],
    user_details: dict,
    consent: dict,
    full_name: Optional[str],
    birth_year: Optional[str],
    strict_match: Optional[bool],
    aliases: Optional[List[str]],
    search_existing_user: Optional[bool],
    user_id: Optional[str],
    callback_url: Optional[str],
    partner_params: Optional[dict],
    metadata: Optional[list],
    device_details: Optional[list],
    extra_headers: Optional[Dict[str, str]] = None,
    idempotent: bool = False,
) -> Request:
    req = Request(
        method="POST",
        path=path,
        token_product=token_product,
        authenticated=True,
        idempotent=idempotent,
        extra_headers=extra_headers or {},
        body_kind="multipart",
    )
    _add_scalar(req, "full_name", full_name)
    _add_scalar(req, "birth_year", birth_year)
    _add_scalar(req, "strict_match", strict_match)
    _add_scalar(req, "search_existing_user", search_existing_user)
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_json(req, "countries", countries)
    _add_json(req, "aliases", aliases)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def one_time_aml(
    *,
    countries: List[str],
    full_name: str,
    user_details: dict,
    consent: dict,
    birth_year: Optional[str] = None,
    strict_match: Optional[bool] = None,
    aliases: Optional[List[str]] = None,
    search_existing_user: Optional[bool] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/aml. countries and aliases are JSON-encoded parts; user_id in BODY."""
    return _aml_request(
        "/v3/aml",
        "one_time_aml",
        countries=countries,
        full_name=full_name,
        user_details=user_details,
        consent=consent,
        birth_year=birth_year,
        strict_match=strict_match,
        aliases=aliases,
        search_existing_user=search_existing_user,
        user_id=user_id,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )


def one_time_aml_sync(
    *,
    countries: List[str],
    full_name: str,
    user_details: dict,
    consent: dict,
    birth_year: Optional[str] = None,
    strict_match: Optional[bool] = None,
    aliases: Optional[List[str]] = None,
    search_existing_user: Optional[bool] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
    idempotency_key: Optional[str] = None,
) -> Request:
    """POST /v3/aml/sync. 200 carries the result. A key makes a retry safe."""
    return _aml_request(
        "/v3/aml/sync",
        "one_time_aml",
        countries=countries,
        full_name=full_name,
        user_details=user_details,
        consent=consent,
        birth_year=birth_year,
        strict_match=strict_match,
        aliases=aliases,
        search_existing_user=search_existing_user,
        user_id=user_id,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
        extra_headers=(
            {"SmileID-Idempotency-Key": idempotency_key} if idempotency_key else {}
        ),
        idempotent=bool(idempotency_key),
    )


def aml_monitoring(
    *,
    countries: List[str],
    user_details: dict,
    consent: dict,
    full_name: Optional[str] = None,
    birth_year: Optional[str] = None,
    strict_match: Optional[bool] = None,
    aliases: Optional[List[str]] = None,
    search_existing_user: Optional[bool] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/aml/monitoring. full_name optional when search_existing_user."""
    return _aml_request(
        "/v3/aml/monitoring",
        "aml",
        countries=countries,
        full_name=full_name,
        user_details=user_details,
        consent=consent,
        birth_year=birth_year,
        strict_match=strict_match,
        aliases=aliases,
        search_existing_user=search_existing_user,
        user_id=user_id,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )


def aml_monitoring_news(
    job_id: str,
    reference: str,
    *,
    news_category: str,
    page: Optional[int] = None,
    limit: Optional[int] = None,
) -> Request:
    """GET /v3/aml/monitoring/{job_id}/news/{reference}."""
    query = {"news_category": news_category}
    if page is not None:
        query["page"] = str(page)
    if limit is not None:
        query["limit"] = str(limit)
    return Request(
        method="GET",
        path=(
            f"/v3/aml/monitoring/{quote(job_id, safe='')}"
            f"/news/{quote(reference, safe='')}"
        ),
        token_product="aml",
        authenticated=True,
        idempotent=True,
        query=query,
    )


def _identity_check_request(
    path: str,
    token_product: str,
    *,
    consent: dict,
    user_details: dict,
    user_id: Optional[str],
    callback_url: Optional[str],
    partner_params: Optional[dict],
    metadata: Optional[list],
    device_details: Optional[list],
) -> Request:
    req = Request(
        method="POST",
        path=path,
        token_product=token_product,
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_scalar(req, "user_id", user_id)
    _add_scalar(req, "callback_url", callback_url)
    _add_json(req, "user_details", user_details)
    _add_json(req, "consent", consent)
    _add_json(req, "partner_params", partner_params)
    _add_json(req, "metadata", metadata)
    _add_json(req, "device_details", device_details)
    return req


def address_verification(
    *,
    address: str,
    country: str,
    consent: dict,
    user_details: dict,
    id_number: Optional[str] = None,
    utility_number: Optional[str] = None,
    utility_provider: Optional[str] = None,
    utility_type: Optional[str] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/address. user_id in BODY (optional)."""
    req = _identity_check_request(
        "/v3/address",
        "address_verification",
        consent=consent,
        user_details=user_details,
        user_id=user_id,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )
    _add_scalar(req, "address", address)
    _add_scalar(req, "country", country)
    _add_scalar(req, "id_number", id_number)
    _add_scalar(req, "utility_number", utility_number)
    _add_scalar(req, "utility_provider", utility_provider)
    _add_scalar(req, "utility_type", utility_type)
    return req


def phone_verification(
    *,
    country: str,
    phone_number: str,
    consent: dict,
    user_details: dict,
    operator: Optional[str] = None,
    id_number: Optional[str] = None,
    user_id: Optional[str] = None,
    callback_url: Optional[str] = None,
    partner_params: Optional[dict] = None,
    metadata: Optional[list] = None,
    device_details: Optional[list] = None,
) -> Request:
    """POST /v3/phone. user_id in BODY (optional)."""
    req = _identity_check_request(
        "/v3/phone",
        "phone_number_verification",
        consent=consent,
        user_details=user_details,
        user_id=user_id,
        callback_url=callback_url,
        partner_params=partner_params,
        metadata=metadata,
        device_details=device_details,
    )
    _add_scalar(req, "country", country)
    _add_scalar(req, "phone_number", phone_number)
    _add_scalar(req, "operator", operator)
    _add_scalar(req, "id_number", id_number)
    return req


def create_smile_link(
    *,
    id_types: List[dict],
    name: str,
    notice_privacy_policy_url: str,
    is_single_use: bool,
    company_name: Optional[str] = None,
    callback_url: Optional[str] = None,
    description: Optional[str] = None,
    expires_at: Optional[str] = None,
    logo_url: Optional[str] = None,
    redirect_url: Optional[str] = None,
    theme_color: Optional[str] = None,
    partner_params: Optional[dict] = None,
    user_id: Optional[str] = None,
) -> Request:
    """POST /v3/smile_links. 201 carries the creation acknowledgment. No product."""
    req = Request(
        method="POST",
        path="/v3/smile_links",
        authenticated=True,
        idempotent=False,
        body_kind="multipart",
    )
    _add_json(req, "id_types", id_types)
    _add_scalar(req, "name", name)
    _add_scalar(req, "company_name", company_name)
    _add_scalar(req, "notice_privacy_policy_url", notice_privacy_policy_url)
    _add_scalar(req, "is_single_use", is_single_use)
    _add_scalar(req, "callback_url", callback_url)
    _add_scalar(req, "description", description)
    _add_scalar(req, "expires_at", expires_at)
    _add_scalar(req, "logo_url", logo_url)
    _add_scalar(req, "redirect_url", redirect_url)
    _add_scalar(req, "theme_color", theme_color)
    _add_json(req, "partner_params", partner_params)
    _add_scalar(req, "user_id", user_id)
    return req


def list_smile_links(
    limit: Optional[int] = None,
    page: Optional[int] = None,
    single_use: Optional[bool] = None,
) -> Request:
    """GET /v3/smile_links. No product."""
    query: Dict[str, str] = {}
    if limit is not None:
        query["limit"] = str(limit)
    if page is not None:
        query["page"] = str(page)
    if single_use is not None:
        query["single_use"] = "true" if single_use else "false"
    return Request(
        method="GET",
        path="/v3/smile_links",
        authenticated=True,
        idempotent=True,
        query=query,
    )


def get_smile_link(ref_id: str) -> Request:
    """GET /v3/smile_links/{refId}. No product."""
    return Request(
        method="GET",
        path=f"/v3/smile_links/{quote(ref_id, safe='')}",
        authenticated=True,
        idempotent=True,
    )


def update_smile_link(
    ref_id: str,
    *,
    id_types: Optional[List[dict]] = None,
    is_disabled: Optional[bool] = None,
) -> Request:
    """PUT /v3/smile_links/{refId}. Partial update; no product."""
    req = Request(
        method="PUT",
        path=f"/v3/smile_links/{quote(ref_id, safe='')}",
        authenticated=True,
        idempotent=True,
        body_kind="multipart",
    )
    _add_json(req, "id_types", id_types)
    _add_scalar(req, "is_disabled", is_disabled)
    return req
