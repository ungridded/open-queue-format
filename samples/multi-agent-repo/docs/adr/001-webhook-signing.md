# ADR 001: HMAC-SHA256 Webhook Payload Signing

- **Status:** Accepted
- **Date:** 2026-10-12

## Context

Downstream webhook receivers need a deterministic, dependency-free way to authenticate event deliveries and bind the payload integrity check to a delivery timestamp so captured requests cannot be replayed indefinitely.

## Decision

1. **Canonical signing input:** Concatenate the ASCII Unix epoch timestamp (in integer seconds), a literal `.` byte, and the raw UTF-8 HTTP request body bytes: `<timestamp>.<body>`.
2. **MAC algorithm:** Compute `HMAC-SHA256` using the endpoint's UTF-8 shared signing secret and hex-encode the digest in lowercase.
3. **Wire header format:** Transmit the timestamp in `X-Webhook-Timestamp` and the prefixed digest `v1=<hex_digest>` in `X-Webhook-Signature`.
4. **Verification:** Receivers compare digests with constant-time equality (`hmac.compare_digest`) and reject timestamps outside the configured replay tolerance window (tracked in follow-up queue items `q-6e3a` and `q-3c8e`).

## Consequences

- Signing requires only the Python standard library (`hmac` and `hashlib`).
- Versioned `v1=` prefix allows future asymmetric signature schemes to coexist during key rotation.
