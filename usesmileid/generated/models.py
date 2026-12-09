"""Wire response models. Field names are verbatim snake_case.

All models ignore unknown fields so that additive backend changes never break
deserialization. ``EnhancedKycResult`` keeps them in ``model_extra`` instead.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


class _WireModel(BaseModel):
    """Base for every wire model: tolerate unknown fields, allow field names."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class AcceptedResponse(_WireModel):
    """Entry-endpoint 202 response.

    ``status`` differs by endpoint (``Accepted`` vs ``accepted``); use
    :pyattr:`is_accepted` rather than comparing the raw string.
    """

    status: str
    message: Optional[str] = None
    job_id: Optional[str] = None
    user_id: Optional[str] = None
    created_at: Optional[str] = None

    @property
    def is_accepted(self) -> bool:
        """Normalized acceptance flag: ``status.lower() == "accepted"``."""
        return self.status.lower() == "accepted"


class JobStatus(_WireModel):
    """GET /v3/status response.

    ``status`` is ``processing`` while the job runs and ``not_found`` for a job
    the API does not know about. Any other value is the terminal decision, and
    the decision is the status itself: ``clear``, ``block``, ``attention`` or
    ``error``. ``message`` carries no sub-state — it reads "Job completed" on
    every finished job.
    """

    status: str
    job_id: Optional[str] = None
    user_id: Optional[str] = None
    message: Optional[str] = None
    # When the API generated this response, as an ISO 8601 string.
    created_at: Optional[str] = None

    @property
    def is_complete(self) -> bool:
        """True once the job is terminal: neither ``processing`` nor ``not_found``.

        An empty status is never terminal — a truncated response must not stop
        a poller with no decision to report.
        """
        return bool(self.status) and self.status not in ("processing", "not_found")

    @property
    def is_processing(self) -> bool:
        return self.status == "processing"

    @property
    def is_not_found(self) -> bool:
        return self.status == "not_found"


class ReplayCallbackResponse(_WireModel):
    """POST /v3/replay/{job_id} response."""

    status: str
    job_id: Optional[str] = None
    user_id: Optional[str] = None
    message: Optional[str] = None


class ReportUserFraudResponse(_WireModel):
    """POST /v3/users/{user_id}/report_fraud response."""

    status: str
    message: Optional[str] = None
    user_id: Optional[str] = None


class BankCode(_WireModel):
    code: str
    country: str
    name: str


class BankCodesResponse(_WireModel):
    bank_codes: List[BankCode]


class SupportedIdType(_WireModel):
    country: str
    label: str
    regex: str
    type: str
    required_fields: List[str] = []
    bank_code: Optional[str] = None


class SupportedIdTypesResponse(_WireModel):
    id_types: List[SupportedIdType]


class DocumentCountry(_WireModel):
    code: str
    name: str
    continent: Optional[str] = None


class DocumentIdType(_WireModel):
    code: str
    name: str
    example: List[str] = []
    has_back: Optional[bool] = None


class SupportedDocument(_WireModel):
    country: DocumentCountry
    id_types: List[DocumentIdType] = []


class SupportedDocumentsResponse(_WireModel):
    valid_documents: List[SupportedDocument]


class IdStatusResponse(_WireModel):
    last_checked: Optional[str] = None
    last_check_status: Optional[str] = None
    last_hour_success_rate: Optional[str] = None
    last_known_status: Optional[str] = None
    last_check_success_rate: Optional[str] = None


class RateLimitResetResponse(_WireModel):
    message: str
    status: str


class AmlUserProvidedInfo(_WireModel):
    given_names: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None


class OneTimeAmlResult(_WireModel):
    """One-Time AML result: the 200 body of POST /v3/aml/sync and the async callback.

    ``status`` is the decision: ``clear``, ``block``, ``attention`` or ``error``.
    Each entry of ``people`` is kept as the raw match record. On the sync
    response, ``job_id`` is the ``SmileID-Job-ID`` response header.
    """

    status: str
    message: str
    reason: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    product: Optional[str] = None
    partner_params: Optional[Dict[str, str]] = None
    kyc_receipt: Optional[str] = None
    strict_match: Optional[bool] = None
    no_of_persons_found: Optional[int] = None
    people: List[Dict[str, Any]] = []
    user_provided_info: Optional[AmlUserProvidedInfo] = None
    consent: Optional[Dict[str, Any]] = None
    antifraud: Optional[Dict[str, Any]] = None
    device_signals: Optional[Dict[str, Any]] = None
    user_id: Optional[str] = None
    job_id: Optional[str] = None
    response_signature: Optional[str] = None
    response_timestamp: Optional[str] = None


class BasicKycMatchResults(_WireModel):
    """The verdict per submitted field: ``exact_match``, ``partial_match``,
    ``transposed``, ``no_match`` or ``not_provided``."""

    overall: Optional[str] = None
    names: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    other_names: Optional[str] = None
    date_of_birth: Optional[str] = None
    gender: Optional[str] = None
    phone_number: Optional[str] = None
    secondary_id_number: Optional[str] = None


class BasicKycUserProvidedInfo(_WireModel):
    given_names: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    id_number: Optional[str] = None


class BasicKycResult(_WireModel):
    """Basic KYC result: the 200 body of POST /v3/basic_kyc/sync and the async callback.

    ``status`` is the outcome: ``clear``, ``attention``, ``block`` or ``error``.
    ``match_results`` holds a verdict per field, never the authority's record.
    On the sync response, ``job_id``, ``user_id``, ``response_signature`` and
    ``response_timestamp`` are the ``SmileID-Job-ID``, ``User-ID``,
    ``Response-Signature`` and ``Response-Timestamp`` response headers when
    present; ``job_id`` and ``user_id`` fall back to the body.
    """

    status: str
    message: str
    reason: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    product: Optional[str] = None
    partner_params: Optional[Dict[str, Any]] = None
    match_results: Optional[BasicKycMatchResults] = None
    user_provided_info: Optional[BasicKycUserProvidedInfo] = None
    consent: Optional[Dict[str, Any]] = None
    antifraud: Optional[Dict[str, Any]] = None
    device_signals: Optional[Dict[str, Any]] = None
    kyc_receipt: Optional[str] = None
    user_id: Optional[str] = None
    job_id: Optional[str] = None
    response_signature: Optional[str] = None
    response_timestamp: Optional[str] = None


class EnhancedKycAddress(_WireModel):
    """The ID authority's address split into parts; each part may be ``None``."""

    address_line_1: Optional[str] = None
    address_line_2: Optional[str] = None
    locality: Optional[str] = None
    sub_admin_area: Optional[str] = None
    main_admin_area: Optional[str] = None
    postal_code: Optional[str] = None
    country: Optional[str] = None


class EnhancedKycIdFields(_WireModel):
    """What the ID authority returned for the ID. A field is ``None`` when it did not return it."""

    first_name: Optional[str] = None
    other_names: Optional[str] = None
    last_name: Optional[str] = None
    full_name: Optional[str] = None
    id_number: Optional[str] = None
    date_of_birth: Optional[str] = None
    gender: Optional[str] = None
    issuance_date: Optional[str] = None
    is_deceased: Optional[bool] = None
    expiration_date: Optional[str] = None
    photo_url: Optional[str] = None
    phone_number: Optional[str] = None
    phone_number_2: Optional[str] = None
    document_link: Optional[str] = None
    address_unparsed: Optional[str] = None
    secondary_id_number: Optional[str] = None
    nationality: Optional[str] = None
    country_of_birth: Optional[str] = None
    place_of_birth: Optional[str] = None
    place_of_issuance: Optional[str] = None
    occupation: Optional[str] = None
    email: Optional[str] = None
    title: Optional[str] = None
    date_of_death: Optional[str] = None
    id_status: Optional[str] = None
    region_of_origin: Optional[str] = None
    local_area_of_origin: Optional[str] = None
    marital_status: Optional[str] = None
    address: Optional[EnhancedKycAddress] = None


class EnhancedKycUserProvidedInfo(_WireModel):
    """The identity details submitted with the request, echoed back."""

    given_names: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone_number: Optional[str] = None
    id_number: Optional[str] = None


class EnhancedKycResult(_WireModel):
    """Enhanced KYC result: the 200 body of POST /v3/enhanced_kyc/sync and the async callback.

    ``status`` is the outcome: ``clear``, ``attention``, ``block`` or ``error``,
    with ``reason`` saying why when it isn't ``clear``. The spec documents this
    payload with the Enhanced KYC callback. ``id_fields`` holds what the ID
    authority returned and ``user_provided_info`` the details submitted. Any
    field the spec does not define is kept and can be read from
    ``model_extra``. On the sync response, ``job_id`` and ``user_id`` are the
    ``SmileID-Job-ID`` and ``User-ID`` response headers when present, and
    ``response_signature`` and ``response_timestamp`` are the
    ``Response-Signature`` and ``Response-Timestamp`` headers, or ``None``.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    status: str
    message: str
    reason: Optional[str] = None
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    product: Optional[str] = None
    partner_params: Optional[Dict[str, Any]] = None
    id_fields: Optional[EnhancedKycIdFields] = None
    user_provided_info: Optional[EnhancedKycUserProvidedInfo] = None
    consent: Optional[Dict[str, Any]] = None
    antifraud: Optional[Dict[str, Any]] = None
    device_signals: Optional[Dict[str, Any]] = None
    kyc_receipt: Optional[str] = None
    user_id: Optional[str] = None
    job_id: Optional[str] = None
    response_signature: Optional[str] = None
    response_timestamp: Optional[str] = None


class AmlMonitoringNewsItem(_WireModel):
    body: str
    published_date: str
    publisher: str
    publisher_country_code: str
    title: str
    url: str


class AmlMonitoringNewsMeta(_WireModel):
    current_page: int
    limit: int
    total_count: int


class AmlMonitoringNewsResponse(_WireModel):
    """GET /v3/aml/monitoring/{job_id}/news/{reference} response."""

    job_id: str
    product: str
    user_id: str
    meta: AmlMonitoringNewsMeta
    news: List[AmlMonitoringNewsItem] = []


class SmileLinkIdType(_WireModel):
    """One verification configuration a Smile Link offers."""

    country: str
    id_type: str
    verification_method: str


class SmileLinkCreated(_WireModel):
    """POST /v3/smile_links response: the link's id and the URL to share."""

    link: str
    message: str
    ref_id: str
    user_id: Optional[str] = None


class SmileLinkResource(_WireModel):
    """A Smile Link, as returned by GET and PUT /v3/smile_links/{refId}.

    Fields the SDK doesn't type are kept and can be read from ``model_extra``.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    ref_id: str
    link: str
    name: str
    company_name: Optional[str] = None
    description: Optional[str] = None
    id_types: List[SmileLinkIdType] = []
    is_single_use: Optional[bool] = None
    callback_url: Optional[str] = None
    notice_privacy_policy_url: Optional[str] = None
    logo_url: Optional[str] = None
    redirect_url: Optional[str] = None
    theme_color: Optional[str] = None
    expires_at: Optional[str] = None
    disabled_at: Optional[str] = None
    partner_params: Optional[Dict[str, Any]] = None
    user_id: Optional[str] = None
    token_provided_fields: List[str] = []
    token_provided_values: Dict[str, Any] = {}
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class SmileLinkListItem(SmileLinkResource):
    """A link in the listing, with the outcome counts of its jobs."""

    clear: int
    block: int
    attention: int
    error: int
    successful_jobs: int
    failed_jobs: int
    total_jobs: int


class SmileLinkListMeta(_WireModel):
    current_page: int
    limit: int
    total_count: int
    total_pages: int


class SmileLinkListResponse(_WireModel):
    """GET /v3/smile_links response."""

    links: List[SmileLinkListItem]
    meta: SmileLinkListMeta
