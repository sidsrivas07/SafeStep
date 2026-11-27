# Proposed contracts

## Shared conventions

All request/response bodies are JSON, except the direct S3 PUT. Reject unknown
request fields, nulls, wrong types, non-finite numbers, blank trimmed userName,
and invalid UUIDs. Normalize UUIDs to lowercase. userId is generated once in the
client and persisted locally. It is only a partitioning convention, not identity.
Mutation bodies carry userId; a mismatched stored userId returns 404. Anyone who
knows or obtains these identifiers can impersonate the owner: there is no auth.

All times are server-generated integer UTC epoch seconds. Durations are exactly
20, 300, 900 or 1800 seconds. GPS is optional at creation; latitude and longitude
must occur together and fall in [-90,90] and [-180,180]. Heartbeat requires both.
Missing note/emergencyContact become empty strings. Limits: name 80, note 1000,
contact 254 characters. No automatic SNS subscription or contact verification.

Successful create/heartbeat/safe/sos and list responses include serverTime for
clock-offset correction. Errors use `{ "error": { "code", "message", "requestId" } }`;
never return exception traces. Lambda responses include Content-Type and CORS.
Native API Gateway throttling/integration failures may use gateway-generated
bodies: the frontend must also handle non-contract or non-JSON errors. API Gateway
CORS and throttling configuration belong in Phase 1, with tuning in Phase 6.

## Operations

| Operation | Success | Semantics |
| --- | --- | --- |
| POST /trips | 201 TripResponse | Persist ACTIVE, start execution, save executionArn, return trip. |
| POST /trips/{id}/heartbeat | 200 TripResponse | Conditional ACTIVE update of GPS and lastHeartbeatAt. |
| POST /trips/{id}/upload-url | 200 UploadUrlResponse | Conditional ACTIVE reservation of one evidenceKey and signed URL. |
| POST /trips/{id}/safe | 200 SafeResponse | Conditional SAFE transition, then best-effort StopExecution. |
| POST /trips/{id}/sos | 200 SosResponse | Conditional SOS_TRIGGERED transition, then SNS publish. |
| GET /trips?userId= | 200 TripListResponse | Query GSI descending; default 20, max 100; opaque nextCursor or null. |

Use 400 for validation, 404 for unknown/wrong-user trips, 409 for an existing
non-ACTIVE trip (including repeated SAFE/SOS), 429 for throttling, 500 for internal
errors and 503 for dependencies. Clients must not blindly retry create or SOS
after an ambiguous timeout: creation has no public idempotency token. Reconcile
through the list, allowing for GSI lag. Cursor is base64url-encoded JSON of the
LastEvaluatedKey, validated for exact key shape and matching userId; never use
arbitrary client-supplied expressions. Equal createdAt timestamps have no stable
ordering guarantee.

## DynamoDB storage

Table logical name SafeStepTrips; PAY_PER_REQUEST. Partition key `tripId` (S),
no sort key. GSI `userId-createdAt-index`: partition `userId` (S), sort `createdAt`
(N), projection ALL. JSON schema describes native/unmarshalled data, not DynamoDB
AttributeValue wrappers. All text fields use S and timestamps, duration and GPS
use N. Convert validated decimal numbers safely when writing with boto3.

Required item fields are listed in the schema. Optional fields are absent, never
null. `executionArn` may be absent during startup; successful create includes it.
`lastHeartbeatAt` is set on creation if GPS was supplied, and on each heartbeat.
`evidenceKey` is an internal S3 key, never a public URL. No DynamoDB TTL is enabled:
`expiresAt` is a UI deadline, not a deletion time or scheduler.

SAFE requires completedAt and forbids triggeredAt. SOS_TRIGGERED requires
triggeredAt and forbids completedAt. ACTIVE has neither. Validate arithmetic in
application code: expiresAt = createdAt + durationSeconds; heartbeat and terminal
timestamps cannot precede createdAt. JSON Schema cannot express these comparisons.

## Atomic lifecycle and timer

```mermaid
stateDiagram-v2
    [*] --> ACTIVE: create
    ACTIVE --> SAFE: conditional safe
    ACTIVE --> SOS_TRIGGERED: conditional manual SOS or watchdog
    SAFE --> [*]
    SOS_TRIGGERED --> [*]
```

Creation uses `attribute_not_exists(tripId)`. Every status transition uses
`#status = :active`; user-triggered writes also require `userId = :userId`.
Heartbeat and evidence reservation require ACTIVE too. An atomic UpdateItem with
ReturnValues=ALL_NEW supplies the response snapshot. Missing trips return 404;
failed conditions on existing inactive trips return 409. Watchdog treats missing
or already terminal trips as a successful no-op. Only the successful transition
to SOS_TRIGGERED may attempt to publish, preventing SAFE and SOS from both winning.

Execution input is `{ "tripId": "<UUID>", "durationSeconds": 20 }`; execution name
is the server-generated tripId. The ASL waits using SecondsPath, then invokes the
watchdog with tripId only. The watchdog reads fresh state, never stale initial
GPS or evidence. Substitutions are WatchdogFunctionArn and AWSPartition. It returns
`{ "outcome": "TRIGGERED" | "SKIPPED", "tripId": "<UUID>" }` on success.

The fixed relative Wait starts when Step Functions enters the state; scheduling
and invocation latency mean it can run later than displayed expiresAt. The browser
must say “check-in overdue” at zero, not claim that an alert has already arrived.
Heartbeats never reset the timer. SAFE can still win after the displayed deadline
if the watchdog has not yet transitioned. A SAFE write happens before execution
cancellation: STOPPED/ALREADY_FINISHED/PENDING_RETRY describe cancellation, but the
conditional watchdog check remains the authoritative protection.

Starting an execution and writing DynamoDB are not transactional. Return 201 only
after execution startup and ARN persistence succeed. Use the deterministic
execution name for internal startup reconciliation; on failure return 503 and log
tripId. Partial failures may leave an ACTIVE record without a working timer or a
running timer without a confirmed client response. This requires reconciliation
before production use; Phase 0 does not claim a durable compensator exists.

## Evidence

Allow audio/webm, audio/mp4, image/jpeg and image/png only. Use server-generated
`evidence/{tripId}/{uploadId}.{ext}` keys. PUT URLs last 300 seconds and sign the
exact Content-Type header returned by the endpoint. Frontend chooses supported
audio MIME using MediaRecorder.isTypeSupported; it handles unsupported recording
and denied microphone/camera/location permissions without blocking safe or SOS.
A 10 MiB frontend upload cap is a usability limit, not a server-enforced quota.

The fixed single evidenceKey field means the latest issued upload URL replaces
the prior evidence selection; audio and photo are not both attached to an alert.
Reservation is not proof of upload. Before linking evidence, check the object
exists; missing objects produce “no evidence available”, not a broken link. A
failed replacement upload does not restore the old key. Expiry during upload may
cause the alert to omit evidence; already-issued PUT URLs can remain usable after
trip completion. Object retention/orphan cleanup will be addressed in Phase 6.

Presigned GET requests use up to 86400 seconds, but actual validity is bounded by
the signer’s credential lifetime. Never store signed URLs on trip records or log
their query strings. Evidence CORS permits PUT and Content-Type from the exact
CloudFront origin. Bucket access is private; CORS is not authorization.

## Alert semantics and failure limits

Both manual and watchdog alerts contain tripId, userName, route note, reason
(MANUAL_SOS or TIMER_EXPIRED), server trigger time, last GPS timestamp, and
`https://www.google.com/maps/search/?api=1&query={lat},{lng}` when coordinates exist.
If GPS is absent, state “location unavailable”; do not fabricate coordinates.
Include a signed evidence link only when the selected object exists. The
emergencyContact value is descriptive metadata; messages go to confirmed
SafeStepAlerts topic subscribers, not a per-trip address. SNS acceptance is not
proof of email delivery, receipt or emergency-service dispatch.

DynamoDB transition plus SNS publish is not a transaction. Conditional updates
prevent competing terminal states and repeated publish attempts on ordinary
re-invocation, but a crash after the write and before publish can lose the alert.
SNS itself can deliver duplicates. Do not describe this as exactly-once delivery.
On publish failure, preserve SOS_TRIGGERED, log a structured failure and return
503 (API) or fail the task (watchdog). Retrying the watchdog sees terminal state
and skips; retries alone cannot repair that gap. A durable outbox / delivery
tracking design would require an approved contract extension for production.

No auth, topic-level recipients, mutable bearer upload URLs, no durable alert
outbox, startup partial failures, scheduling latency, credential-bounded URL
lifetimes and eventual list consistency are explicit demo limitations. These are
review decisions, not silently implemented future features.
