"""The Smile ID client and its resource namespaces.

Canonical surface: ``client.<resource>.<verb>(...)``. Wire fields stay
snake_case; per-request overrides (``callback_url``, ``timeout``) are keyword
arguments.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import TracebackType
from typing import Any, List, Optional, Type, TypeVar, Union

import httpx

from usesmileid.client.config import ClientConfig, validate_callback_url
from usesmileid.client.transport import Transport
from usesmileid.errors import ValidationError, _header, parse_success_json
from usesmileid.generated import operations
from usesmileid.generated.models import (
    AcceptedResponse,
    AmlMonitoringNewsResponse,
    BankCodesResponse,
    BasicKycResult,
    EnhancedKycResult,
    IdStatusResponse,
    JobStatus,
    OneTimeAmlResult,
    RateLimitResetResponse,
    ReplayCallbackResponse,
    ReportUserFraudResponse,
    SmileLinkCreated,
    SmileLinkListResponse,
    SmileLinkResource,
    SupportedDocumentsResponse,
    SupportedIdTypesResponse,
)
from usesmileid.helpers.consent import Consent
from usesmileid.helpers.fraud import validate_fraud_report
from usesmileid.helpers.multipart import normalize_binary, normalize_binary_list
from usesmileid.helpers.polling import wait_until_complete
from usesmileid.helpers.user_details import UserDetails, normalize_user_details

ConsentInput = Union[Consent, dict]
_SyncResult = TypeVar("_SyncResult", BasicKycResult, EnhancedKycResult, OneTimeAmlResult)
UserDetailsInput = Union[UserDetails, dict]
# The SmileID-Idempotency-Key format the other SDKs check: 16 to 128 of A-Z a-z 0-9 - _.
_IDEMPOTENCY_KEY_RE = re.compile(r"[A-Za-z0-9_-]{16,128}")


def _consent_dict(consent: ConsentInput) -> dict:
    if isinstance(consent, dict):
        return consent
    to_dict = getattr(consent, "to_dict", None)
    if callable(to_dict):
        result = to_dict()
        if isinstance(result, dict):
            return result
    raise ValidationError("consent must be a Consent or a dict")


class _Resource:
    def __init__(self, client: "Client") -> None:
        self._client = client

    @property
    def _transport(self) -> Transport:
        return self._client._transport

    def _callback(self, callback_url: Optional[str]) -> Optional[str]:
        return self._client._resolve_callback(callback_url)


class EnhancedKycResource(_Resource):
    def verify(
        self,
        *,
        country: str,
        id_type: str,
        id_number: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        callback_url: Optional[str] = None,
        bank_code: Optional[str] = None,
        operator: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/enhanced_kyc."""
        request = operations.enhanced_kyc(
            country=country,
            id_type=id_type,
            id_number=id_number,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            callback_url=self._callback(callback_url),
            bank_code=bank_code,
            operator=operator,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))

    def verify_sync(
        self,
        *,
        country: str,
        id_type: str,
        id_number: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        callback_url: Optional[str] = None,
        bank_code: Optional[str] = None,
        operator: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> EnhancedKycResult:
        """POST /v3/enhanced_kyc/sync. Returns the result inline.

        The body is the payload the async job would have sent to the callback
        URL. The sync endpoint ignores ``callback_url``, so the client's
        default callback URL is never sent; a ``callback_url`` passed here is
        sent as given. The request is not retried: a repeat would run and bill
        a second lookup. After a 408 or 424 the job may still have run, so
        don't resubmit it: read its outcome with
        ``verifications.retrieve(err.job_id)``. The same applies to a 500 whose
        error has a ``job_id``; a 500 without one means the job was not
        created. The result's ``job_id`` and ``user_id`` come from the
        ``SmileID-Job-ID`` and ``User-ID`` response headers, and it carries the
        ``Response-Signature`` and ``Response-Timestamp`` headers for your own
        webhook verification code to check.
        """
        request = operations.enhanced_kyc_sync(
            country=country,
            id_type=id_type,
            id_number=id_number,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            callback_url=_explicit_callback(callback_url),
            bank_code=bank_code,
            operator=operator,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(request, timeout=timeout)
        return _sync_result(EnhancedKycResult, response)


def _sync_result(model: Type[_SyncResult], response: httpx.Response) -> _SyncResult:
    """Parse a sync 200 body, filling in values from the response headers.

    ``job_id`` and ``user_id`` come from the ``SmileID-Job-ID`` and ``User-ID``
    headers: a header wins, and a body value is kept only when its header is
    absent. ``response_signature`` and ``response_timestamp`` come only from
    their headers.
    """
    body = parse_success_json(response)
    for field, header in (("job_id", "smileid-job-id"), ("user_id", "user-id")):
        value = _header(response, header)
        if value is not None:
            body[field] = value
    body["response_signature"] = _header(response, "response-signature")
    body["response_timestamp"] = _header(response, "response-timestamp")
    return model.model_validate(body)


def _explicit_callback(callback_url: Optional[str]) -> Optional[str]:
    """A callback URL given on the call, checked; never the client default."""
    if callback_url is not None:
        validate_callback_url(callback_url)
    return callback_url


class BasicKycResource(_Resource):
    """Basic KYC: match verdicts per submitted field."""

    def verify(
        self,
        *,
        country: str,
        id_type: str,
        id_number: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        callback_url: Optional[str] = None,
        bank_code: Optional[str] = None,
        operator: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/basic_kyc. The result arrives on the callback URL."""
        request = operations.basic_kyc(
            country=country,
            id_type=id_type,
            id_number=id_number,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            callback_url=self._callback(callback_url),
            bank_code=bank_code,
            operator=operator,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))

    def verify_sync(
        self,
        *,
        country: str,
        id_type: str,
        id_number: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        callback_url: Optional[str] = None,
        bank_code: Optional[str] = None,
        operator: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> BasicKycResult:
        """POST /v3/basic_kyc/sync. Returns the result inline.

        The sync endpoint ignores ``callback_url``, so the client's default
        callback URL is never sent; a ``callback_url`` passed here is sent as
        given. The request is not retried: a repeat would run and bill a second
        lookup. After a 408 or 424 the job may still have run, so don't
        resubmit it: read its outcome with ``verifications.retrieve(err.job_id)``.
        The same applies to a 500 whose error has a ``job_id``; a 500 without
        one means the job was not created. The result's ``job_id`` and ``user_id``
        come from the ``SmileID-Job-ID`` and ``User-ID`` response headers, and
        it carries the ``Response-Signature`` and ``Response-Timestamp``
        headers for your own webhook verification code to check.
        """
        request = operations.basic_kyc_sync(
            country=country,
            id_type=id_type,
            id_number=id_number,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            callback_url=_explicit_callback(callback_url),
            bank_code=bank_code,
            operator=operator,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return _sync_result(BasicKycResult, response)


class DocumentsResource(_Resource):
    def verify(
        self,
        *,
        document: Any,
        consent: ConsentInput,
        country: str,
        user_details: UserDetailsInput,
        selfie_image: Any = None,
        liveness_images: Any = None,
        use_enrolled_image: bool = False,
        document_back: Any = None,
        id_type: Optional[str] = None,
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/document_verification.

        With ``use_enrolled_image=True`` the document is compared against
        ``user_id``'s enrolled selfie: the grant is bound into this job's token,
        which names ``user_id``, no ``selfie_image`` is sent, and any
        ``liveness_images`` are checked against the enrolled selfie. Without
        the grant the server rejects the job unless both images are sent.
        """
        _check_enrolled_image_grant(use_enrolled_image, user_id)
        request = operations.document_verification(
            selfie_image=_unless_granted(use_enrolled_image, _selfie(selfie_image)),
            liveness_images=_liveness(liveness_images),
            document=_document(document, "document.jpg"),
            document_back=_document(document_back, "document_back.jpg"),
            consent=_consent_dict(consent),
            country=country,
            id_type=id_type,
            user_details=normalize_user_details(user_details),
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(
            request, timeout=timeout, use_enrolled_image=use_enrolled_image
        )
        return AcceptedResponse.model_validate(parse_success_json(response))

    def verify_enhanced(
        self,
        *,
        document: Any,
        consent: ConsentInput,
        country: str,
        id_type: str,
        user_details: UserDetailsInput,
        selfie_image: Any = None,
        liveness_images: Any = None,
        use_enrolled_image: bool = False,
        document_back: Any = None,
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/enhanced_document_verification. id_type required.

        With ``use_enrolled_image=True`` the document is compared against
        ``user_id``'s enrolled selfie: the grant is bound into this job's token,
        which names ``user_id``, no ``selfie_image`` is sent, and any
        ``liveness_images`` are checked against the enrolled selfie. Without
        the grant the server rejects the job unless both images are sent.
        """
        if not id_type:
            raise ValidationError("id_type is required for verify_enhanced")
        _check_enrolled_image_grant(use_enrolled_image, user_id)
        request = operations.enhanced_document_verification(
            selfie_image=_unless_granted(use_enrolled_image, _selfie(selfie_image)),
            liveness_images=_liveness(liveness_images),
            document=_document(document, "document.jpg"),
            document_back=_document(document_back, "document_back.jpg"),
            consent=_consent_dict(consent),
            country=country,
            id_type=id_type,
            user_details=normalize_user_details(user_details),
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(
            request, timeout=timeout, use_enrolled_image=use_enrolled_image
        )
        return AcceptedResponse.model_validate(parse_success_json(response))


    def verify_residency(
        self,
        *,
        document: Any,
        visa: Any,
        consent: ConsentInput,
        country: str,
        user_details: UserDetailsInput,
        selfie_image: Any = None,
        liveness_images: Any = None,
        use_enrolled_image: bool = False,
        document_back: Any = None,
        id_type: str = "PASSPORT",
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/residency_document_verification. The document must be a
        passport and the visa image is required.

        With ``use_enrolled_image=True`` the document is compared against
        ``user_id``'s enrolled selfie: the grant is bound into this job's token,
        which names ``user_id``, no ``selfie_image`` is sent, and any
        ``liveness_images`` are checked against the enrolled selfie. Without
        the grant the server rejects the job unless both images are sent.
        """
        id_type = id_type or "PASSPORT"
        if id_type != "PASSPORT":
            raise ValidationError("id_type must be PASSPORT for verify_residency")
        if visa is None:
            raise ValidationError("visa is required for verify_residency")
        _check_enrolled_image_grant(use_enrolled_image, user_id)
        request = operations.residency_document_verification(
            selfie_image=_unless_granted(use_enrolled_image, _selfie(selfie_image)),
            liveness_images=_liveness(liveness_images),
            document=_document(document, "document.jpg"),
            document_back=_document(document_back, "document_back.jpg"),
            visa=_document(visa, "visa.jpg"),
            consent=_consent_dict(consent),
            country=country,
            id_type=id_type,
            user_details=normalize_user_details(user_details),
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(
            request, timeout=timeout, use_enrolled_image=use_enrolled_image
        )
        return AcceptedResponse.model_validate(parse_success_json(response))


class BiometricKycResource(_Resource):
    def verify(
        self,
        *,
        consent: ConsentInput,
        country: str,
        id_type: str,
        id_number: str,
        user_details: UserDetailsInput,
        selfie_image: Any = None,
        liveness_images: Any = None,
        use_enrolled_image: bool = False,
        callback_url: Optional[str] = None,
        sandbox_result: Optional[float] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/biometric_kyc.

        With ``use_enrolled_image=True`` the job verifies against ``user_id``'s
        enrolled selfie, so the selfie and liveness images may be omitted. The
        grant is bound into this job's token, which names ``user_id``.
        """
        _check_enrolled_image_grant(use_enrolled_image, user_id)
        if not use_enrolled_image and (selfie_image is None or liveness_images is None):
            raise ValidationError(
                "selfie_image and liveness_images are required "
                "unless use_enrolled_image is true"
            )
        request = operations.biometric_kyc(
            selfie_image=_selfie(selfie_image),
            liveness_images=_liveness(liveness_images),
            consent=_consent_dict(consent),
            country=country,
            id_type=id_type,
            id_number=id_number,
            user_details=normalize_user_details(user_details),
            callback_url=self._callback(callback_url),
            sandbox_result=sandbox_result,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(
            request, timeout=timeout, use_enrolled_image=use_enrolled_image
        )
        return AcceptedResponse.model_validate(parse_success_json(response))


class BiometricResource(_Resource):
    def enroll(
        self,
        *,
        selfie_image: Any,
        liveness_images: Any,
        consent: ConsentInput,
        user_details: UserDetailsInput,
        allow_new_enroll: Optional[bool] = None,
        callback_url: Optional[str] = None,
        sandbox_result: Optional[float] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/registration.

        ``allow_new_enroll=True`` lets a passing job replace an enrolled user's
        selfie. It needs ``user_id`` and is bound into this job's token, never
        sent in the body.
        """
        _check_allow_new_enroll(allow_new_enroll, user_id)
        request = operations.registration(
            selfie_image=_selfie(selfie_image),
            liveness_images=_liveness(liveness_images),
            consent=_consent_dict(consent),
            user_details=normalize_user_details(user_details),
            callback_url=self._callback(callback_url),
            sandbox_result=sandbox_result,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            user_id=user_id,
        )
        response = self._transport.send(
            request, timeout=timeout, allow_new_enroll=allow_new_enroll is True
        )
        return AcceptedResponse.model_validate(parse_success_json(response))

    def authenticate(
        self,
        *,
        user_id: str,
        consent: ConsentInput,
        user_details: UserDetailsInput,
        selfie_image: Any,
        liveness_images: Any,
        callback_url: Optional[str] = None,
        sandbox_result: Optional[float] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/authentication. user_id in body."""
        if selfie_image is None or liveness_images is None:
            raise ValidationError("selfie_image and liveness_images are required")
        request = operations.authentication(
            user_id=user_id,
            consent=_consent_dict(consent),
            user_details=normalize_user_details(user_details),
            selfie_image=_selfie(selfie_image),
            liveness_images=_liveness(liveness_images),
            callback_url=self._callback(callback_url),
            sandbox_result=sandbox_result,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))

    def compare(
        self,
        *,
        selfie_image: Any,
        comparison_image: Any,
        comparison_image_type: str,
        consent: ConsentInput,
        user_details: UserDetailsInput,
        liveness_images: Any = None,
        allow_new_enroll: Optional[bool] = None,
        user_id: Optional[str] = None,
        callback_url: Optional[str] = None,
        sandbox_result: Optional[float] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/compare.

        As with ``biometric.enroll``, ``allow_new_enroll=True`` needs
        ``user_id`` and is bound into this job's token.
        """
        _check_allow_new_enroll(allow_new_enroll, user_id)
        request = operations.compare(
            selfie_image=_selfie(selfie_image),
            comparison_image=_selfie(comparison_image, "comparison.jpg"),
            comparison_image_type=comparison_image_type,
            consent=_consent_dict(consent),
            user_details=normalize_user_details(user_details),
            liveness_images=_liveness(liveness_images),
            user_id=user_id,
            callback_url=self._callback(callback_url),
            sandbox_result=sandbox_result,
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(
            request, timeout=timeout, allow_new_enroll=allow_new_enroll is True
        )
        return AcceptedResponse.model_validate(parse_success_json(response))


class AmlResource(_Resource):
    """One-Time AML screening and AML Monitoring."""

    def screen(
        self,
        *,
        countries: List[str],
        full_name: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        birth_year: Optional[str] = None,
        strict_match: Optional[bool] = None,
        aliases: Optional[List[str]] = None,
        search_existing_user: Optional[bool] = None,
        user_id: Optional[str] = None,
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/aml. The result arrives on the callback URL."""
        request = operations.one_time_aml(
            countries=countries,
            full_name=full_name,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            birth_year=birth_year,
            strict_match=strict_match,
            aliases=aliases,
            search_existing_user=search_existing_user,
            user_id=user_id,
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))

    def screen_sync(
        self,
        *,
        countries: List[str],
        full_name: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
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
        timeout: Optional[float] = None,
    ) -> OneTimeAmlResult:
        """POST /v3/aml/sync. Returns the result inline; no callback is sent.

        Pass ``idempotency_key`` to make a retry safe: a repeated key returns
        the original result instead of running a second, billed screening.
        After a 408 nothing was billed and the job is final in ``error``, so
        resubmit rather than poll. After a 500 whose error has a ``job_id``,
        read the outcome with ``verifications.retrieve(err.job_id)``. The
        result's ``job_id`` and ``user_id`` come from the ``SmileID-Job-ID`` and
        ``User-ID`` response headers, and it carries the ``Response-Signature``
        and ``Response-Timestamp`` headers for your own webhook verification
        code to check.
        """
        if idempotency_key is not None and not (
            isinstance(idempotency_key, str) and _IDEMPOTENCY_KEY_RE.fullmatch(idempotency_key)
        ):
            raise ValidationError(
                "idempotency_key must be 16 to 128 characters of A-Z, a-z, 0-9, - and _"
            )
        request = operations.one_time_aml_sync(
            countries=countries,
            full_name=full_name,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            birth_year=birth_year,
            strict_match=strict_match,
            aliases=aliases,
            search_existing_user=search_existing_user,
            user_id=user_id,
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
            idempotency_key=idempotency_key,
        )
        response = self._transport.send(request, timeout=timeout)
        return _sync_result(OneTimeAmlResult, response)

    def monitor(
        self,
        *,
        countries: List[str],
        user_details: UserDetailsInput,
        consent: ConsentInput,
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
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/aml/monitoring. Enrols the entity for ongoing monitoring."""
        request = operations.aml_monitoring(
            countries=countries,
            user_details=normalize_user_details(user_details),
            consent=_consent_dict(consent),
            full_name=full_name,
            birth_year=birth_year,
            strict_match=strict_match,
            aliases=aliases,
            search_existing_user=search_existing_user,
            user_id=user_id,
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))

    def monitoring_news(
        self,
        job_id: str,
        reference: str,
        *,
        news_category: str,
        page: Optional[int] = None,
        limit: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> AmlMonitoringNewsResponse:
        """GET /v3/aml/monitoring/{job_id}/news/{reference}."""
        request = operations.aml_monitoring_news(
            job_id, reference, news_category=news_category, page=page, limit=limit
        )
        response = self._transport.send(request, timeout=timeout)
        return AmlMonitoringNewsResponse.model_validate(parse_success_json(response))


class AddressResource(_Resource):
    """Address verification: checks an address against the one on record."""

    def verify(
        self,
        *,
        address: str,
        country: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        id_number: Optional[str] = None,
        utility_number: Optional[str] = None,
        utility_provider: Optional[str] = None,
        utility_type: Optional[str] = None,
        user_id: Optional[str] = None,
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/address. The result arrives on the callback URL.

        Nigeria (``NG``) needs ``utility_number``, ``utility_provider`` and
        ``utility_type``; South Africa (``ZA``) needs ``id_number``. Poll the
        job with ``verifications.retrieve``.
        """
        request = operations.address_verification(
            address=address,
            country=country,
            consent=_consent_dict(consent),
            user_details=normalize_user_details(user_details),
            id_number=id_number,
            utility_number=utility_number,
            utility_provider=utility_provider,
            utility_type=utility_type,
            user_id=user_id,
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))


class PhoneResource(_Resource):
    """Phone number verification: matches a number's registration."""

    def verify(
        self,
        *,
        country: str,
        phone_number: str,
        user_details: UserDetailsInput,
        consent: ConsentInput,
        operator: Optional[str] = None,
        id_number: Optional[str] = None,
        user_id: Optional[str] = None,
        callback_url: Optional[str] = None,
        partner_params: Optional[dict] = None,
        metadata: Optional[list] = None,
        device_details: Optional[list] = None,
        timeout: Optional[float] = None,
    ) -> AcceptedResponse:
        """POST /v3/phone. The result arrives on the callback URL.

        Ghana (``GH``) needs ``operator`` and Kenya (``KE``) needs
        ``id_number``. Poll the job with ``verifications.retrieve``.
        """
        request = operations.phone_verification(
            country=country,
            phone_number=phone_number,
            consent=_consent_dict(consent),
            user_details=normalize_user_details(user_details),
            operator=operator,
            id_number=id_number,
            user_id=user_id,
            callback_url=self._callback(callback_url),
            partner_params=partner_params,
            metadata=metadata,
            device_details=device_details,
        )
        response = self._transport.send(request, timeout=timeout)
        return AcceptedResponse.model_validate(parse_success_json(response))


class SmileLinksResource(_Resource):
    """Smile Links: hosted verification links to hand to end users."""

    def create(
        self,
        *,
        id_types: List[dict],
        name: str,
        notice_privacy_policy_url: str,
        is_single_use: bool,
        company_name: Optional[str] = None,
        callback_url: Optional[str] = None,
        description: Optional[str] = None,
        expires_at: Union[datetime, str, None] = None,
        logo_url: Optional[str] = None,
        redirect_url: Optional[str] = None,
        theme_color: Optional[str] = None,
        partner_params: Optional[dict] = None,
        user_id: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> SmileLinkCreated:
        """POST /v3/smile_links. Returns the link's ``ref_id`` and its URL.

        Each entry of ``id_types`` is a dict with ``country``, ``id_type`` and
        ``verification_method``. ``expires_at`` is a ``datetime`` or an ISO 8601
        string. Read the full link with ``get(ref_id)``. When ``callback_url``
        is omitted, the client's default callback URL is sent if it has one.
        """
        request = operations.create_smile_link(
            id_types=id_types,
            name=name,
            notice_privacy_policy_url=notice_privacy_policy_url,
            is_single_use=is_single_use,
            company_name=company_name,
            callback_url=self._callback(callback_url),
            description=description,
            expires_at=expires_at.isoformat() if isinstance(expires_at, datetime) else expires_at,
            logo_url=logo_url,
            redirect_url=redirect_url,
            theme_color=theme_color,
            partner_params=partner_params,
            user_id=user_id,
        )
        response = self._transport.send(request, timeout=timeout)
        return SmileLinkCreated.model_validate(parse_success_json(response))

    def list(
        self,
        *,
        limit: Optional[int] = None,
        page: Optional[int] = None,
        single_use: Optional[bool] = None,
        timeout: Optional[float] = None,
    ) -> SmileLinkListResponse:
        """GET /v3/smile_links. One page of links, newest first.

        ``page`` starts at 1. ``single_use`` keeps only single-use (``True``) or
        reusable (``False``) links.
        """
        request = operations.list_smile_links(limit=limit, page=page, single_use=single_use)
        response = self._transport.send(request, timeout=timeout)
        return SmileLinkListResponse.model_validate(parse_success_json(response))

    def get(self, ref_id: str, *, timeout: Optional[float] = None) -> SmileLinkResource:
        """GET /v3/smile_links/{refId}."""
        response = self._transport.send(operations.get_smile_link(ref_id), timeout=timeout)
        return SmileLinkResource.model_validate(parse_success_json(response))

    def update(
        self,
        ref_id: str,
        *,
        id_types: Optional[List[dict]] = None,
        is_disabled: Optional[bool] = None,
        timeout: Optional[float] = None,
    ) -> SmileLinkResource:
        """PUT /v3/smile_links/{refId}. Returns the updated link.

        Send ``id_types``, ``is_disabled`` or both; nothing else on a link can
        change. Raises :class:`ValidationError` when neither is given.
        """
        if id_types is None and is_disabled is None:
            raise ValidationError("update requires at least one of id_types or is_disabled")
        request = operations.update_smile_link(
            ref_id, id_types=id_types, is_disabled=is_disabled
        )
        response = self._transport.send(request, timeout=timeout)
        return SmileLinkResource.model_validate(parse_success_json(response))


class VerificationsResource(_Resource):
    def retrieve(self, job_id: str, *, timeout: Optional[float] = None) -> JobStatus:
        """GET /v3/status/{jobId}. 404 returns a not_found JobStatus."""
        request = operations.get_status(job_id)
        response = self._transport.send(request, timeout=timeout)
        return JobStatus.model_validate(parse_success_json(response))

    def wait_until_complete(
        self,
        job_id: str,
        *,
        interval: float = 2.0,
        timeout: float = 60.0,
        treat_not_found_as_pending: bool = True,
    ) -> JobStatus:
        """Poll retrieve until the job reaches a terminal status.

        Polls while the status is ``processing`` or ``not_found``, and returns
        on any other status (``clear``, ``block``, ``attention`` or ``error``).
        """
        return wait_until_complete(
            self.retrieve,
            job_id,
            interval=interval,
            timeout=timeout,
            treat_not_found_as_pending=treat_not_found_as_pending,
        )

    def replay(
        self,
        job_id: str,
        *,
        callback_url: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> ReplayCallbackResponse:
        """POST /v3/replay/{job_id}."""
        request = operations.replay(job_id, self._callback(callback_url))
        response = self._transport.send(request, timeout=timeout)
        return ReplayCallbackResponse.model_validate(parse_success_json(response))


class UsersResource(_Resource):
    def report_fraud(
        self,
        user_id: str,
        *,
        is_fraud: bool,
        reported_by: str,
        reason: Optional[str] = None,
        notes: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> ReportUserFraudResponse:
        """POST /v3/users/{user_id}/report_fraud."""
        validate_fraud_report(is_fraud=is_fraud, reason=reason, notes=notes)
        request = operations.report_fraud(
            user_id,
            is_fraud=is_fraud,
            reported_by=reported_by,
            reason=reason,
            notes=notes,
        )
        response = self._transport.send(request, timeout=timeout)
        return ReportUserFraudResponse.model_validate(parse_success_json(response))

    def flag_fraud(
        self,
        user_id: str,
        *,
        reason: str,
        reported_by: str,
        notes: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> ReportUserFraudResponse:
        """Convenience wrapper: report_fraud with is_fraud=true."""
        return self.report_fraud(
            user_id,
            is_fraud=True,
            reported_by=reported_by,
            reason=reason,
            notes=notes,
            timeout=timeout,
        )

    def clear_fraud(
        self,
        user_id: str,
        *,
        notes: str,
        reported_by: str,
        timeout: Optional[float] = None,
    ) -> ReportUserFraudResponse:
        """Convenience wrapper: report_fraud with is_fraud=false."""
        return self.report_fraud(
            user_id,
            is_fraud=False,
            reported_by=reported_by,
            notes=notes,
            timeout=timeout,
        )


class ServicesResource(_Resource):
    def bank_codes(
        self, *, country: Optional[str] = None, timeout: Optional[float] = None
    ) -> BankCodesResponse:
        """GET /v3/services/bank_codes. No auth."""
        response = self._transport.send(operations.bank_codes(country), timeout=timeout)
        return BankCodesResponse.model_validate(parse_success_json(response))

    def supported_id_types(
        self, *, country: Optional[str] = None, timeout: Optional[float] = None
    ) -> SupportedIdTypesResponse:
        """GET /v3/services/supported_id_types. No auth."""
        response = self._transport.send(
            operations.supported_id_types(country), timeout=timeout
        )
        return SupportedIdTypesResponse.model_validate(parse_success_json(response))

    def supported_documents(
        self,
        *,
        continent: Optional[str] = None,
        country_code: Optional[str] = None,
        locale: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> SupportedDocumentsResponse:
        """GET /v3/services/supported_documents. No auth."""
        response = self._transport.send(
            operations.supported_documents(continent, country_code, locale),
            timeout=timeout,
        )
        return SupportedDocumentsResponse.model_validate(parse_success_json(response))

    def id_status(
        self,
        *,
        country: str,
        id_type: str,
        sandbox_status: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> IdStatusResponse:
        """GET /v3/services/id_status. Token required.

        ``sandbox_status`` is sandbox only: it fakes the provider's state
        (``online``, the default, ``interruption``, ``offline`` or ``no_data``,
        a 400 no-data error). Production ignores it but still rejects a value
        not on that list.
        """
        response = self._transport.send(
            operations.id_status(country, id_type, sandbox_status), timeout=timeout
        )
        return IdStatusResponse.model_validate(parse_success_json(response))

    def reset_id_number_rate_limit(
        self,
        *,
        country: str,
        id_type: str,
        id_number: str,
        timeout: Optional[float] = None,
    ) -> RateLimitResetResponse:
        """POST /v3/services/id_number_rate_limit_reset. Token without a product.

        Clears the rate limit block on one ID number. It succeeds whether or not
        the number was blocked. It is never retried.
        """
        response = self._transport.send(
            operations.reset_id_number_rate_limit(
                country=country, id_type=id_type, id_number=id_number
            ),
            timeout=timeout,
        )
        return RateLimitResetResponse.model_validate(parse_success_json(response))


def _check_enrolled_image_grant(use_enrolled_image: Any, user_id: Optional[str]) -> None:
    """The use_enrolled_image grant is a bool and names the job's user."""
    if not isinstance(use_enrolled_image, bool):
        raise ValidationError("use_enrolled_image must be a bool")
    if use_enrolled_image and not user_id:
        raise ValidationError("user_id is required when use_enrolled_image is true")


def _check_allow_new_enroll(allow_new_enroll: Any, user_id: Optional[str]) -> None:
    """allow_new_enroll is a token grant: a bool or None, and it names a user."""
    if allow_new_enroll is not None and not isinstance(allow_new_enroll, bool):
        raise ValidationError("allow_new_enroll must be true or false")
    if allow_new_enroll and not (user_id and user_id.strip()):
        raise ValidationError("user_id is required when allow_new_enroll is true")


def _unless_granted(use_enrolled_image: bool, selfie: Any) -> Any:
    """With the grant the server ignores a selfie, so it is checked but not sent."""
    return None if use_enrolled_image else selfie


def _selfie(value: Any, default_filename: str = "selfie.jpg") -> Any:
    """Selfie-family inputs (selfie, comparison, liveness) are always JPEG."""
    return normalize_binary(value, default_filename=default_filename)


def _document(value: Any, default_filename: str) -> Any:
    """document, document_back and visa are the only fields that may be PNG."""
    return normalize_binary(value, default_filename=default_filename, allow_png=True)


def _liveness(values: Any) -> Any:
    return normalize_binary_list(values, prefix="liveness")


class Client:
    """The Smile ID V3 client.

    Construct with a partner_id and api_key; everything else has a default.
    Usable as a context manager to close the underlying HTTP client.
    """

    def __init__(
        self,
        *,
        partner_id: str,
        api_key: str,
        environment: str = "sandbox",
        default_callback_url: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self._config = ClientConfig(
            partner_id=partner_id,
            api_key=api_key,
            environment=environment,
            default_callback_url=default_callback_url,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )
        self._transport = Transport(self._config, http_client=http_client)

        self.enhanced_kyc = EnhancedKycResource(self)
        self.basic_kyc = BasicKycResource(self)
        self.documents = DocumentsResource(self)
        self.biometric_kyc = BiometricKycResource(self)
        self.biometric = BiometricResource(self)
        self.aml = AmlResource(self)
        self.address = AddressResource(self)
        self.phone = PhoneResource(self)
        self.smile_links = SmileLinksResource(self)
        self.verifications = VerificationsResource(self)
        self.users = UsersResource(self)
        self.services = ServicesResource(self)

    @property
    def config(self) -> ClientConfig:
        return self._config

    def _resolve_callback(self, callback_url: Optional[str]) -> Optional[str]:
        resolved = callback_url if callback_url is not None else self._config.default_callback_url
        if resolved is not None:
            validate_callback_url(resolved)
        return resolved

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.close()


# The resource classes are listed so the API compatibility check covers the
# methods users call through Client, such as client.enhanced_kyc.verify.
__all__: List[str] = [
    "AddressResource",
    "AmlResource",
    "PhoneResource",
    "SmileLinksResource",
    "BiometricKycResource",
    "BiometricResource",
    "Client",
    "DocumentsResource",
    "EnhancedKycResource",
    "BasicKycResource",
    "ServicesResource",
    "UsersResource",
    "VerificationsResource",
]
