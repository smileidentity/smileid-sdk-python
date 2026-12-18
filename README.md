# usesmileid

[![PyPI version](https://img.shields.io/pypi/v/usesmileid)](https://pypi.org/project/usesmileid/)
![CI status](https://img.shields.io/badge/ci-pending-lightgrey)
![License](https://img.shields.io/badge/license-MIT-blue)

Official Smile ID server-side SDK for Python — V3 APIs.

This project is under active development. It is published to PyPI as [`usesmileid`](https://pypi.org/project/usesmileid/), but the API may still change between major versions.

The package and the importable module are both named `usesmileid`. Python 3.8 or later is required.

## Install

```bash
pip install usesmileid
```

## Getting started

Construct one client with your partner ID and API key. The SDK manages authentication for you: before each request it fetches a short-lived token from the Smile ID API. A verification job's token is bound to that job's product and, when the job names one, its user; other calls get a token with neither. You never handle tokens yourself.

```python
import os

import usesmileid

smile = usesmileid.Client(
    partner_id="1234",
    api_key=os.environ["SMILE_API_KEY"],
    environment="sandbox",  # the default
)
```

Partner IDs are displayed zero-padded in the portal (for example `002`) but must be passed without leading zeros (`2`).

### Environment selection

The client targets the sandbox by default. Set `environment="production"` to go live:

- `sandbox` → `https://testapi.smileidentity.com`
- `production` → `https://api.smileidentity.com`

### Base URL override

Only `sandbox` and `production` are named environments. To reach any other Smile ID environment, pass `base_url` — it wins over `environment`:

```python
smile = usesmileid.Client(
    partner_id="2",
    api_key=os.environ["SMILE_API_KEY"],
    base_url="https://your-environment.example.com",
)
```

The value must be an absolute `https` URL with no query or fragment — anything else raises `usesmileid.errors.ValidationError` at construction. There is deliberately no way to turn this off: partner credentials and personal data travel on every request. `environment` must be `"sandbox"` or `"production"`; any other value is rejected at construction.

### Callback URLs

Callback URLs must also be `https`. The SDK validates `default_callback_url` when you construct the client, and any per-request `callback_url` before it sends the request.

### Other options

| Option | Default | Purpose |
|---|---|---|
| `default_callback_url` | unset | Used when a call omits `callback_url`; must be https |
| `timeout` | 30 seconds | Per-request total timeout; each method also accepts a `timeout` override |
| `max_retries` | 2 | Retries for idempotent operations only (see Retries below) |
| `http_client` | SDK default | Inject your own `httpx.Client` for testing or proxies |

### Device details

When you call the API from your own server, pass the end user's IP address as `device_details` on any method that creates a job. Take the address from the end user's connection to your server, not from a value their app sends. Send either `device_details` or `metadata`, not both.

```python
client.phone.verify(
    country="NG",
    phone_number="+2348012345678",
    user_details=user_details,
    consent=consent,
    device_details=[{"name": "ip", "value": "102.89.1.10"}],
)
```

The sync results return it in `result.device_signals["device_details"]`.

### Binary inputs

Every image parameter (`selfie_image`, `liveness_images`, `document`, `document_back`, `comparison_image`) accepts a file path (`str` or `os.PathLike`), raw `bytes`, or an open file object.

### Consent and user details

All verification submissions need a consent record and the user's details. Build consent with the helper; pass user details as a dict or a `usesmileid.UserDetails`. At least one of `email` or `phone_number` is required — the SDK checks this before sending.

```python
from datetime import datetime, timezone

consent = usesmileid.Consent.granted(
    granted_at=datetime.now(timezone.utc),
    notice_language="EN",
    notice_privacy_policy_url="https://example.com/privacy",
)
user_details = {
    "given_names": "Amina Fatou",
    "last_name": "Clearwater",
    "email": "amina.clearwater@example.com",
}
```

Non-production environments match test identities on given names, last name and email. An identity they do not recognise resolves to `block`.

The examples below assume `smile`, `consent` and `user_details` are defined as above.

## Methods

### Enhanced KYC

Verify an ID number against the issuing authority.

```python
# Result arrives on the callback URL.
accepted = smile.enhanced_kyc.verify(
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)
print(accepted.job_id, accepted.is_accepted)

# Result is returned in the response.
result = smile.enhanced_kyc.verify_sync(
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)
print(result.status, result.reason, result.message)
```

`verify_sync` returns an `EnhancedKycResult`, which holds the same payload the async job would have sent to your callback URL. `result.job_id` and `result.user_id` are the `SmileID-Job-ID` and `User-ID` response headers. `result.response_signature` and `result.response_timestamp` are the `Response-Signature` and `Response-Timestamp` headers, for your own webhook verification code to check; each is `None` when the header is missing. `result.user_id` comes from the `User-ID` response header, or from the body when the header is absent. `result.id_fields` holds what the ID authority returned, such as `result.id_fields.full_name` and `result.id_fields.address`, and `result.user_provided_info` echoes the details you submitted; each is `None` when the response has none. Any other field the SDK doesn't type is in `result.model_extra`.

`result.response_signature` and `result.response_timestamp` are the `Response-Signature` and `Response-Timestamp` response headers, or `None` when absent. They are the same headers a webhook carries, so you can check them with your own webhook verification code. The SDK doesn't verify them.

`verify_sync` is never retried, because a repeat would run and bill a second lookup. The sync endpoint ignores `callback_url`, so the client's `default_callback_url` isn't sent.

If `verify_sync` fails with a 408 or 424, the job may still have run, so don't resubmit it: a resubmission bills a second lookup. Read the outcome with the job ID from the error instead:

```python
import usesmileid.errors

try:
    result = smile.enhanced_kyc.verify_sync(...)
except usesmileid.errors.SmileIDError as err:
    if err.status_code in (408, 424, 500) and err.job_id is not None:
        status = smile.verifications.retrieve(err.job_id)
    else:
        raise
```

Do the same for a 500 that has a `job_id`. A 500 with no `job_id` means the job wasn't created.

### Document verification

Verify a selfie against a photo of an identity document. `id_type` is optional; the document type is auto-classified when omitted. Send `selfie_image` and `liveness_images`, or compare the document against a user's enrolled selfie instead: set `use_enrolled_image=True` and pass the enrolled `user_id`. No selfie is sent then, and any `liveness_images` you pass are checked against the enrolled selfie. `verify_enhanced` and `verify_residency` take `use_enrolled_image` too.

```python
accepted = smile.documents.verify(
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    document="passport_front.jpg",
    country="NG",
    user_details=user_details,
    consent=consent,
)
```

### Basic KYC

Check the details you submit against the ID authority's record. The result gives a match verdict per field and never returns the record itself.

```python
# Result arrives on the callback URL.
accepted = smile.basic_kyc.verify(
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)

# Result is returned in the response.
result = smile.basic_kyc.verify_sync(
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)
if result.match_results is not None:
    print(result.status, result.match_results.overall)
else:
    print(result.status, result.message)
```

`result.job_id` and `result.user_id` are the `SmileID-Job-ID` and `User-ID` response headers. `result.response_signature` and `result.response_timestamp` are the `Response-Signature` and `Response-Timestamp` headers, for your own webhook verification code to check; each is `None` when the header is missing.

`verify_sync` is never retried, because a repeat would run and bill a second lookup. The sync endpoint ignores `callback_url`, so the client's `default_callback_url` isn't sent.

If `verify_sync` fails with a 408 or 424, the job may still have run, so don't resubmit it: a resubmission bills a second lookup. Read the outcome with the job ID from the error instead:

```python
import usesmileid.errors

try:
    result = smile.basic_kyc.verify_sync(...)
except usesmileid.errors.SmileIDError as err:
    if err.status_code in (408, 424, 500) and err.job_id is not None:
        status = smile.verifications.retrieve(err.job_id)
    else:
        raise
```

Do the same for a 500 that has a `job_id`. A 500 with no `job_id` means the job wasn't created.

### Enhanced document verification

Same as document verification, but `id_type` is required and the ID information is also checked against the issuing authority.

```python
accepted = smile.documents.verify_enhanced(
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    document="license_front.jpg",
    document_back="license_back.jpg",
    country="NG",
    id_type="DRIVERS_LICENSE",
    user_details=user_details,
    consent=consent,
)
```

### Residency document verification

Same as document verification, plus the visa endorsed in the passport. `visa` is required and `id_type` must be `PASSPORT` (the default). Results take longer than document verification, so rely on the callback rather than polling.

```python
accepted = smile.documents.verify_residency(
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    document="passport_front.jpg",
    visa="visa_page.jpg",
    country="ZA",
    user_details=user_details,
    consent=consent,
)
```

### Biometric KYC

Verify a selfie against the photo on file with an ID authority.

```python
accepted = smile.biometric_kyc.verify(
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)
```

To verify against a user's enrolled selfie instead of a fresh capture, set `use_enrolled_image=True` and pass the enrolled `user_id`; the selfie and liveness images may then be omitted.

```python
accepted = smile.biometric_kyc.verify(
    use_enrolled_image=True,
    user_id="user_01h8x9y2z3a4b5c6d7e8f9g0h1",
    country="NG",
    id_type="NIN",
    id_number="12345678901",
    user_details=user_details,
    consent=consent,
)
```

### Biometric enrollment

Register a user's selfie for later authentication.

```python
accepted = smile.biometric.enroll(
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    user_details=user_details,
    consent=consent,
    user_id="user_01h8x9y2z3a4b5c6d7e8f9g0h1",
)
```

To let a passing job replace the selfie of a user who is already enrolled, pass `allow_new_enroll=True` and that user's `user_id`. `biometric.compare` takes the same option. The SDK sends it on the token request, the only place the API accepts it.

### Biometric authentication

Authenticate a previously enrolled user against a fresh selfie and liveness capture.

```python
accepted = smile.biometric.authenticate(
    user_id="user_01h8x9y2z3a4b5c6d7e8f9g0h1",
    selfie_image="selfie.jpg",
    liveness_images=["live1.jpg", "live2.jpg", "live3.jpg",
                     "live4.jpg", "live5.jpg", "live6.jpg"],
    user_details=user_details,
    consent=consent,
)
```

### Selfie comparison

Compare a selfie against another image (a document photo, ID photo or portrait).

```python
accepted = smile.biometric.compare(
    selfie_image="selfie.jpg",
    comparison_image="id_photo.jpg",
    comparison_image_type="ID_PHOTO",  # DOCUMENT | ID_PHOTO | PORTRAIT
    user_details=user_details,
    consent=consent,
)
```

### AML screening

Screen a name against sanctions, PEP and adverse-media lists. `countries` and `aliases` are sent as JSON arrays, as the API requires.

```python
# Result arrives on the callback URL.
accepted = smile.aml.screen(
    countries=["NG", "KE"],
    full_name="John Doe",
    user_details=user_details,
    consent=consent,
)

# Result is returned in the response; no callback is sent.
result = smile.aml.screen_sync(
    countries=["NG", "KE"],
    full_name="John Doe",
    user_details=user_details,
    consent=consent,
    idempotency_key="onboarding-8f14e45fceea167a",  # optional, makes a retry safe
)
print(result.status)  # "clear", "block", "attention" or "error"
```

`result.job_id` and `result.user_id` are the `SmileID-Job-ID` and `User-ID` response headers. `result.response_signature` and `result.response_timestamp` are the `Response-Signature` and `Response-Timestamp` headers, for your own webhook verification code to check; each is `None` when the header is missing.

`screen_sync` retries a failed request only when you pass an `idempotency_key`, which must be 16 to 128 characters of `A-Z a-z 0-9 - _`. Without a key a retry would start a second, billed screening.

If `screen_sync` fails with a 408, nothing was billed and the job is final in `error`, so resubmit it rather than reading its status. Pass an `idempotency_key` to make the resubmission safe to repeat. If it fails with a 500 and the error has a `job_id`, read the outcome with `smile.verifications.retrieve(err.job_id)`.

### AML monitoring

Enrol a person for ongoing monitoring, then read the adverse-media articles behind a match.

```python
accepted = smile.aml.monitor(
    countries=["NG", "GH"],
    full_name="Jane Doe",
    user_details=user_details,
    consent=consent,
)

news = smile.aml.monitoring_news(
    "a1b2c3d4e5",  # job_id
    "ref_001",     # person reference from the monitoring result
    news_category="financial_crime",
    page=1,
    limit=25,
)
print(news.meta.total_count, [item.title for item in news.news])
```

### Address verification

Check an address against the address on record with a data provider. The result arrives on the callback URL.

```python
accepted = smile.address.verify(
    address="12 Test Road, Testville",
    country="NG",
    utility_number="0123456789",   # Nigeria: utility_number, utility_provider, utility_type
    utility_provider="IKEDC",
    utility_type="PrePaid",
    user_details=user_details,
    consent=consent,
)
# South Africa: pass id_number instead of the utility fields.
```

### Phone number verification

Match a phone number's registration against a name and, optionally, an ID number. Ghana needs `operator`, and Kenya needs `id_number`.

```python
accepted = smile.phone.verify(
    country="NG",
    phone_number="+2348012345678",
    user_details=user_details,
    consent=consent,
)
```

### Smile Links

Create hosted verification links to hand to your users, then read, list and update them.

```python
created = smile.smile_links.create(
    id_types=[{"country": "NG", "id_type": "NIN", "verification_method": "enhanced_kyc"}],
    name="Onboarding",
    notice_privacy_policy_url="https://partner.example/privacy",
    is_single_use=False,
)
print(created.ref_id, created.link)

link = smile.smile_links.get(created.ref_id)
page = smile.smile_links.list(limit=20, page=1, single_use=False)  # newest first
print(page.meta.total_count, [item.total_jobs for item in page.links])

# Only id_types and is_disabled can change; pass at least one.
smile.smile_links.update(created.ref_id, is_disabled=True)
```

### Check a verification's status

```python
status = smile.verifications.retrieve("job_01h8x9y2z3a4b5c6d7e8f9g0h1")
print(status.status)  # "processing", "not_found", or the decision
```

A running job reports `status="processing"`. Once it finishes, `status` is the decision itself: `clear`, `block`, `attention` or `error`. `message` reads "Job completed" on every finished job, so read the decision from `status`, not from `message`.

A job that is not found returns a `JobStatus` with `status="not_found"` — it does not raise an error, so polling can distinguish "not found yet" cleanly.

### Wait for a verification to complete

Polls the status endpoint while the job is `processing` or `not_found`, and returns as soon as it reaches a decision. `status.is_complete` is true for any decision. Raises `usesmileid.errors.TimeoutError` if the job does not finish in time.

```python
status = smile.verifications.wait_until_complete(
    "job_01h8x9y2z3a4b5c6d7e8f9g0h1",
    interval=2.0,   # seconds between polls
    timeout=60.0,   # give up after this many seconds
)
print(status.status)  # "clear"
```

By default a `not_found` status is treated as "not found yet" and polling continues; pass `treat_not_found_as_pending=False` to return it immediately.

### Replay a callback

Re-send the callback for a completed verification.

```python
replayed = smile.verifications.replay(
    "job_01h8x9y2z3a4b5c6d7e8f9g0h1",
    callback_url="https://app.example.com/webhook",  # optional override
)
```

Replaying a job that is still processing raises `usesmileid.errors.ConflictError`.

### Report user fraud

Flag a user as fraudulent, or clear a previous flag. `flag_fraud` and `clear_fraud` are convenience wrappers over `report_fraud`.

```python
smile.users.flag_fraud(
    "user_01h8x9y2z3a4b5c6d7e8f9g0h1",
    reason="FIRST_PARTY_FRAUD",
    reported_by="risk@example.com",
)

smile.users.clear_fraud(
    "user_01h8x9y2z3a4b5c6d7e8f9g0h1",
    notes="Cleared after review",
    reported_by="risk@example.com",
)
```

`reason` is required when flagging; `notes` is required when clearing or when `reason="OTHER"`. The SDK checks these rules before sending.

### List bank codes

No authentication required.

```python
banks = smile.services.bank_codes(country="NG")
for bank in banks.bank_codes:
    print(bank.code, bank.name)
```

### List supported ID types

No authentication required.

```python
id_types = smile.services.supported_id_types(country="NG")
for id_type in id_types.id_types:
    print(id_type.type, id_type.label)
```

### List supported documents

No authentication required.

```python
documents = smile.services.supported_documents(country_code="NG")
for entry in documents.valid_documents:
    print(entry.country.name, [d.code for d in entry.id_types])
```

### Check ID type availability

```python
status = smile.services.id_status(country="NG", id_type="NIN")
print(status.last_known_status, status.last_hour_success_rate)

# Sandbox only: fake the provider's state to test how your flow handles it.
# One of online (the default), interruption, offline or no_data (a 400 error).
smile.services.id_status(country="NG", id_type="NIN", sandbox_status="offline")
```

### Reset the rate limit for an ID number

Clears the rate limit block on one ID number, so the next verification for it is processed normally. It succeeds whether or not the number was blocked, and it is never retried. The token carries no product claim.

```python
result = smile.services.reset_id_number_rate_limit(
    country="NG", id_type="BVN", id_number="00000000000"
)
print(result.message, result.status)
```

## Responses

Submission endpoints return an `AcceptedResponse`. Use `response.is_accepted` rather than comparing the raw `status` string — the API returns both `"Accepted"` and `"accepted"` depending on the endpoint, and `is_accepted` normalizes the difference.

## Error handling

All errors raised by the SDK subclass `usesmileid.errors.SmileIDError` and expose `status_code`, `status`, `message`, `code`, `request_id`, `raw_body` and `job_id`. `job_id` is the `SmileID-Job-ID` response header, or `None` when the response didn't have one.

```python
import usesmileid.errors

try:
    accepted = smile.enhanced_kyc.verify(...)
except usesmileid.errors.PaymentRequiredError:
    ...  # top up your wallet
except usesmileid.errors.InvalidRequestError as err:
    print(err.status_code, err.message)
except usesmileid.errors.SmileIDError as err:
    ...  # everything else
```

| Error | Raised on |
|---|---|
| `InvalidRequestError` | HTTP 400, 415 |
| `ValidationError` | Client-side validation, before any request is sent |
| `AuthenticationError` | HTTP 401 |
| `PaymentRequiredError` | HTTP 402 |
| `PermissionError` | HTTP 403 |
| `NotFoundError` | HTTP 404 |
| `ConflictError` | HTTP 409 |
| `PayloadTooLargeError` | HTTP 413 |
| `RateLimitError` | HTTP 429 |
| `APIError` | HTTP 5xx |
| `UnexpectedResponseError` | A success response whose body is not a JSON object |
| `ConnectionError` | Network failure or timeout, no HTTP response |
| `TimeoutError` | `wait_until_complete` deadline reached |

## Retries

The SDK automatically retries idempotent operations only: status and services reads, and the internal token fetch. Retries cover connection errors and HTTP 408, 429 and 5xx, with exponential backoff, and honour the `Retry-After` header. HTTP 409 is never retried.

Submission calls (verification, enrollment, authentication, compare, replay, fraud reports) are never retried automatically, because a retry could create a duplicate job. A connection failure on these raises `usesmileid.errors.ConnectionError` and you decide whether to retry.

## Telemetry

Every request carries three telemetry headers: `SmileID-Source-SDK`, `SmileID-Source-SDK-Version` and `User-Agent`. They identify the SDK and its version for observability. They are never used for authentication and carry no personal data.

## Licence

This project is licensed under the MIT licence. See [LICENSE](LICENSE) for details.

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.
