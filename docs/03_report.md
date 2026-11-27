# SafeStep project report

## Introduction

SafeStep is a serverless trip check-in prototype for a classroom demonstration. The user sets a timer and can supply a route note, optional GPS updates, and one optional voice or photo attachment. A safe check-in closes the trip. A manual SOS or an expired timer attempts to publish an alert through SNS. The system is not an emergency response service and does not guarantee message delivery.

## Objectives

The project demonstrates six API operations, private evidence uploads using signed S3 requests, delayed orchestration with Step Functions, an atomic trip status race in DynamoDB, and a browser interface that also works in a simulated local mode. Success is measured by automated tests and observed live trip, execution and storage states after deployment.

## Architecture and implementation

**Architecture:** Browser → CloudFront → private frontend S3; Browser → API Gateway → API Lambda → DynamoDB, Step Functions, SNS; Step Functions Wait → watchdog Lambda → DynamoDB and SNS. The browser uploads optional evidence directly to a separate private S3 bucket using a signed URL. CloudWatch records execution logs and watches watchdog errors. The full Mermaid diagram is in `docs/02_architecture.md`.

CloudFront serves the frontend from a private S3 bucket through Origin Access Control. API Gateway routes requests to the Python API Lambda. Trip records use `tripId` as the DynamoDB key and a `userId-createdAt-index` for recent trips. Each new trip starts a Step Functions Standard execution with a Wait state followed by the watchdog Lambda. Heartbeats update last GPS without moving the deadline. SAFE and SOS both require the stored status to be ACTIVE, so one conditional update wins. A signed PUT URL lets the browser upload one selected evidence object directly to a separate private bucket. A signed GET URL can be included in an SNS alert if that object exists.

The Learner Lab version reuses its existing `LabRole`. The template creates no new IAM roles. This is an account constraint, not a production security pattern. The UI offers a Local Demo Mode that simulates the timer and alerts without AWS access. API Gateway stage throttling limits request bursts. Lambda and Step Functions logs have 14-day retention, and a CloudWatch alarm watches for watchdog Lambda errors. Step Functions logging excludes execution input and output.

## Testing and results

Local test run: 12 Moto-backed backend tests passed. They cover all API routes, validation, signed upload headers, SAFE/SOS race, watchdog idempotence, missing location and evidence, and SNS failure. `cfn-lint`, JavaScript syntax and shell syntax checks passed. In a browser on localhost, a trip started without GPS after a location timeout, then separate trips reached SAFE and manual SOS in Local Demo Mode. This verifies the simulation, not AWS delivery.

| Check | Verified result |
| --- | --- |
| CloudFormation | `SafeStepStack` reached `UPDATE_COMPLETE` in `us-east-1`. |
| Browser | Live trip started, counted down, and reached SAFE. GPS timeout was handled. |
| API and storage | Both smoke runs passed create, heartbeat, evidence upload, SAFE and timer SOS; DynamoDB and S3 checks passed. |
| Step Functions | SAFE execution ABORTED; timer SOS execution SUCCEEDED. |
| Monitoring | Lambda and Step Functions log streams existed; watchdog error alarm reached OK. |
| SNS | Two one-message publication data points; zero subscriptions and therefore no email delivery. |

On 27 November 2026, `SafeStepStack` deployed in `us-east-1` and reached `CREATE_COMPLETE`, then `UPDATE_COMPLETE` after the logging and alarm update. The live API is `https://6tx85ucgya.execute-api.us-east-1.amazonaws.com`; the CloudFront frontend is `https://df539jn01eb5k.cloudfront.net`. The first smoke run and the post-update rerun both passed: trip creation, heartbeat, signed upload request, S3 PUT, SAFE check-in, recent-trip listing, automatic 20-second SOS, DynamoDB SAFE/SOS_TRIGGERED items, and evidence object existence. The deployed state machine reported logging level ALL with execution data excluded. An SNS publication metric confirms the topic accepted messages; recipient delivery was outside this deployment's scope.

## Limitations and future work

There is no authentication, so anonymous userId values do not protect trip data. SNS subscribers are topic-wide, and this deployment has no email subscriber by request. The application does not send SMS or contact emergency services. A DynamoDB transition and SNS publish are separate operations: a failure between them can leave SOS_TRIGGERED without a delivered alert. An outbox or delivery tracker is needed for stronger guarantees. Signed GET URLs request up to 24 hours but can expire when Learner Lab credentials expire. Timer execution and initial trip persistence can also diverge on partial failures. A production version needs authentication, per-user recipients, durable alert handling, privacy controls, retention policies and operational review.
