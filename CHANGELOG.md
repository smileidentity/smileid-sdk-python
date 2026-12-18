# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [13.7.0] - 2026-12-18

### Added

- Every method that creates a job takes an optional `device_details` list, as in spec v3.1287.0: `enhanced_kyc.verify`, `enhanced_kyc.verify_sync`, `basic_kyc.verify`, `basic_kyc.verify_sync`, `documents.verify`, `documents.verify_enhanced`, `documents.verify_residency`, `biometric_kyc.verify`, `biometric.enroll`, `biometric.authenticate`, `biometric.compare`, `aml.screen`, `aml.screen_sync`, `aml.monitor`, `address.verify` and `phone.verify`. Send `[{"name": "ip", "value": "<end user's IP>"}]` when you call the API from your own server. It is sent as one JSON part. The API returns the address in `device_signals["device_details"]` on the sync results.

## [13.6.0] - 2026-12-09

### Added

- `EnhancedKycResult.id_fields` and `EnhancedKycResult.user_provided_info` are now typed (`EnhancedKycIdFields`, `EnhancedKycAddress` and `EnhancedKycUserProvidedInfo`), as in spec v3.1271.0. They were in `model_extra` before.
- `JobStatus.created_at`, from the `created_at` field that `GET /v3/status/{job_id}` always returns: when the API generated the status response.
- `services.id_status` takes an optional `sandbox_status` query parameter, for sandbox only. It fakes the provider's state: `online` (the default), `interruption`, `offline` or `no_data` (a 400 no-data error). Production ignores it but still rejects a value not on that list.

### Changed

- `user_id` is sent in the request body instead of the legacy `User-ID` header on `enhanced_kyc.verify`, `enhanced_kyc.verify_sync`, `documents.verify`, `documents.verify_enhanced`, `documents.verify_residency`, `biometric_kyc.verify` and `biometric.enroll`. The token still carries the same `user_id`. Method signatures are unchanged.
- `documents.verify`, `documents.verify_enhanced`, `documents.verify_residency` and `biometric_kyc.verify` no longer send the `SmileID-Partner-ID` header. The API ignored it there, because the token names the partner. The token request still sends it.
- `allow_new_enroll=True` on `biometric.enroll` and `biometric.compare` now takes effect: a passing job replaces the enrolled user's selfie. Until now the SDK sent it in the job body, where the API discards it, so check any call that passes it before you upgrade. It is a token grant, so the SDK now sends it on the `POST /v3/token` request, as it does `use_enrolled_image`. It needs `user_id`, which the SDK binds into the same token, and raises `ValidationError` before any request without one or for a value other than `True`, `False` or `None`. A token request with both `allow_new_enroll` and `use_enrolled_image` raises `ValidationError` too.

## [13.5.0] - 2026-12-08

### Added

- `use_enrolled_image` on `documents.verify`, `documents.verify_enhanced` and `documents.verify_residency`, as on `biometric_kyc.verify`. With `use_enrolled_image=True` and the enrolled `user_id`, the grant is bound into the job's token and the document is compared against the user's enrolled selfie. No `selfie_image` is sent, and any `liveness_images` are checked against the enrolled selfie. A missing or empty `user_id` raises `ValidationError`.

### Changed

- `documents.verify`, `documents.verify_enhanced` and `documents.verify_residency` no longer require `selfie_image` and `liveness_images`, which the spec marks optional, and send neither part when they are omitted. The server still rejects a job without them unless its token grants `use_enrolled_image`. The request builders in `usesmileid.generated.operations` take both as optional too.
- `aml.screen_sync` checks `idempotency_key` before sending anything, as the other Smile ID SDKs do: a key that is not 16 to 128 characters of `A-Z a-z 0-9 - _` raises `ValidationError`. An empty string is now rejected too, rather than treated as no key: pass `None` to send no key.
- Any 2xx response is a success, as in the other Smile ID SDKs, instead of a list of status codes per operation. `Request.ok_statuses` is now ignored and will be removed in the next major version. A 404 from `verifications.retrieve` still returns a `not_found` `JobStatus`, now through `Request.not_found_returns_body`.

## [13.4.0] - 2026-12-02

### Added

- `services.reset_id_number_rate_limit` (`POST /v3/services/id_number_rate_limit_reset`), which clears the rate limit block on one ID number and returns a `RateLimitResetResponse`. The token carries no product claim.

## [13.3.0] - 2026-12-01

### Added

- Address verification: `address.verify` (`POST /v3/address`). The token carries the `address_verification` product claim.
- Phone number verification: `phone.verify` (`POST /v3/phone`). The token carries the `phone_number_verification` product claim.
- Smile Links: `smile_links.create` (`POST /v3/smile_links`), `smile_links.list` (`GET /v3/smile_links`), `smile_links.get` (`GET /v3/smile_links/{refId}`) and `smile_links.update` (`PUT /v3/smile_links/{refId}`), with the `SmileLinkCreated`, `SmileLinkResource` and `SmileLinkListResponse` models. These tokens carry no product claim.
- `BasicKycResult` and `OneTimeAmlResult` now carry `user_id`, `response_signature` and `response_timestamp`, read from the `User-ID`, `Response-Signature` and `Response-Timestamp` headers of the sync response. `user_id` falls back to the body when the header is absent.

## [13.2.0] - 2026-11-24

### Added

- Basic KYC: `basic_kyc.verify` (`POST /v3/basic_kyc`) and `basic_kyc.verify_sync` (`POST /v3/basic_kyc/sync`), which returns a `BasicKycResult`. Both mint a token with the `basic_kyc` product claim.
- `SmileIDError.job_id`: the job ID from the `SmileID-Job-ID` response header, or `None` when the response has none. It is set on every error built from an HTTP response. After a Basic KYC sync 408 or 424, or a 500 that has a `job_id`, read the outcome with `verifications.retrieve(err.job_id)` instead of resubmitting.
- `BasicKycResult.job_id` and `OneTimeAmlResult.job_id`: the job ID from the `SmileID-Job-ID` header on the `basic_kyc.verify_sync` and `aml.screen_sync` response.
- Enhanced KYC sync: `enhanced_kyc.verify_sync` (`POST /v3/enhanced_kyc/sync`), which takes the same arguments as `enhanced_kyc.verify` and returns an `EnhancedKycResult`: the payload the async callback would carry, with `job_id` and `user_id` from the `SmileID-Job-ID` and `User-ID` headers (falling back to the body), and `response_signature` and `response_timestamp` from the `Response-Signature` and `Response-Timestamp` headers for your own webhook verification code. Fields the SDK doesn't type are kept in `model_extra`. It is never retried. After a 408 or 424, or a 500 that has a `job_id`, read the outcome with `verifications.retrieve(err.job_id)` instead of resubmitting.

## [13.1.0] - 2026-11-19

### Added

- AML screening: `aml.screen` (`POST /v3/aml`) and `aml.screen_sync` (`POST /v3/aml/sync`), which returns a `OneTimeAmlResult` and accepts an `idempotency_key`.
- AML Monitoring: `aml.monitor` (`POST /v3/aml/monitoring`) and `aml.monitoring_news` (`GET /v3/aml/monitoring/{job_id}/news/{reference}`).
- The `OneTimeAmlResult` and `AmlMonitoringNewsResponse` response models.

### Fixed

- AML requests now mint a token with the `product` claim the spec requires: `one_time_aml` for `aml.screen` and `aml.screen_sync`, and `aml` for `aml.monitor` and `aml.monitoring_news`. Each operation's product now comes from the spec's `x-smile-token-product` and is set on the request builder, in place of a table of paths in the transport.

## [13.0.0] - 2026-11-09

This is a major version because it changes the public API of 12.1.0. Version 12.2.0 was never published; its changes ship here.

### Breaking changes

- `biometric.authenticate` no longer takes `use_enrolled_image` and requires `selfie_image` and `liveness_images`. Pass both images, or use `biometric_kyc.verify(use_enrolled_image=True, user_id=...)` to check against an enrolled selfie.
- A `user_id` that is empty or padded with whitespace raises `ValidationError`. Strip user IDs before you pass them.
- The `usesmileid.client.auth` module and `Transport.token_manager` are removed, because each request now mints its own token. Remove any code that reads or refreshes the cached token.
- The request builders in `usesmileid.generated.operations` changed to match: `authentication` requires both images, and `biometric_kyc` no longer takes `use_enrolled_image`. Call the client methods instead of the builders.

### Changed

- Each request mints its own token, bound to that request's `user_id` and product, instead of reusing one cached token. A 401 is no longer retried with a refreshed token.
- A `user_id` that is empty or padded with whitespace raises `ValidationError` before any request is sent.
- `biometric.authenticate` takes `selfie_image` and `liveness_images` as required arguments.

### Added

- `biometric_kyc.verify(use_enrolled_image=True, user_id=...)` verifies against the user's enrolled selfie; the grant is bound into the job's token and the selfie and liveness images may be omitted.

### Removed

- `use_enrolled_image` from `biometric.authenticate`; selfie and liveness images are now always required.

## [12.1.0] - 2026-10-01

### Added

- Residency Document Verification: `documents.verify_residency`.

## [12.0.0] - 2026-08-20

First public release of the Smile ID Python server SDK.

### Added

- Products: Enhanced KYC, Biometric KYC, Document Verification, Enhanced
  Document Verification, and SmartSelfie enrollment, authentication and
  comparison.
- Job status retrieval, with a `wait_until_complete` helper that polls until
  a job reaches a decision.
- Callback replay for completed jobs.
- User fraud reporting, with `flag_fraud` and `clear_fraud` convenience
  wrappers.
- Bank code, supported ID type and supported document lookups, and ID type
  availability checks.
- Sandbox and production environments, plus a `base_url` override for other
  Smile ID environments.
- A typed error hierarchy, covering client-side validation and every HTTP
  error the API returns.
- Automatic token management and retries for idempotent operations.

[Unreleased]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.7.0...HEAD
[13.7.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.6.0...v13.7.0
[13.6.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.5.0...v13.6.0
[13.5.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.4.0...v13.5.0
[13.4.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.3.0...v13.4.0
[13.3.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.2.0...v13.3.0
[13.2.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.1.0...v13.2.0
[13.1.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v13.0.0...v13.1.0
[13.0.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v12.1.0...v13.0.0
[12.1.0]: https://github.com/smileidentity/smileid-sdk-python/compare/v12.0.0...v12.1.0
[12.0.0]: https://github.com/smileidentity/smileid-sdk-python/releases/tag/v12.0.0
