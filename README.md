# SafeStep

SafeStep is a serverless trip check-in demo. A user starts a fixed timer, can update GPS and attach one voice note or photo, then marks the trip safe. Manual SOS or an expired timer moves an ACTIVE trip to SOS_TRIGGERED and publishes to an SNS topic. It is a classroom prototype, not an emergency response service.

## Architecture

Browser over CloudFront HTTPS → private frontend S3 bucket. Browser → API Gateway HTTP API → Python 3.12 API Lambda → DynamoDB. API Lambda starts a Step Functions Standard execution. WaitForCheckIn invokes the watchdog Lambda, which conditionally updates the trip and publishes through SNS. Evidence uses a separate private S3 bucket with 5-minute signed PUT URLs and signed GET URLs. See `docs/architecture.md` and `docs/contracts.md`.

## Local demo

```sh
cd frontend
python3 -m http.server 8000
```

Open `http://localhost:8000` and leave **Local Demo Mode** selected. The interface simulates trip state, timers and alerts in the browser; no AWS calls or emails occur. Data resets on page reload. Localhost is a secure context for browser location and recording features, subject to device permissions.

## Tests

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest -q backend/tests
.venv/bin/python scripts/verify_contracts.py
python3 -m pip install 'cfn-lint>=1.46,<2'
cfn-lint infra/template.yaml
```

The tests use Moto to simulate DynamoDB, S3, SNS and Step Functions. They do not prove a deployed stack works.

## Deploy to AWS Academy Learner Lab

Use a running lab session in `us-east-1`, the pre-existing `LabRole`, and AWS CLI credentials from its CloudShell. This stack creates no IAM roles. The lab can remove resources when its session ends. Check the budget before deployment. Do not use the earlier Phase 1 deployment command for this updated template.

```sh
bash scripts/deploy.sh
bash scripts/smoke_test.sh
```

`deploy.sh` creates or updates only `SafeStepStack`, packages the API and watchdog Lambdas, uploads the frontend, and invalidates CloudFront. It prints the API and frontend URLs. To add an email subscriber later, set `ALERT_EMAIL` to an address you control and rerun deployment; confirm the SNS email. Without a confirmed subscriber, SNS accepts publishes but no email is delivered. The smoke test creates demo trips and one small evidence object in this stack.

The verified lab deployment on 27 November 2026 is at [SafeStep on CloudFront](https://df539jn01eb5k.cloudfront.net). Its API base URL is `https://6tx85ucgya.execute-api.us-east-1.amazonaws.com`. The stack reached `UPDATE_COMPLETE`, and both the initial and post-update smoke tests passed. Learner Lab sessions and resources can expire, so confirm the stack and rerun the smoke test before demonstrating it.

The template sets API stage throttling, 14-day log retention for both Lambdas and Step Functions, and a watchdog error alarm. Step Functions logs exclude execution data. Run `bash scripts/teardown.sh` to preview the exact resources and S3 objects a future deletion would affect. Only run `bash scripts/teardown.sh --execute` after separately approving destructive cleanup; it empties the two stack buckets and deletes the stack.

The API has no authentication. Browser-generated userId values group trips but are not proof of identity. SNS subscriptions are topic-wide, not per-trip emergency contacts. Presigned GET URLs request up to 24 hours but expire sooner if the signing LabRole credentials expire. A DynamoDB SOS status update and SNS publish are not transactional: publish failure can leave a terminal trip without an alert. This prototype should not be relied on for personal safety.

## API

`POST /trips`, `POST /trips/{id}/heartbeat`, `POST /trips/{id}/upload-url`, `POST /trips/{id}/safe`, `POST /trips/{id}/sos`, and `GET /trips?userId=` are specified in `contracts/openapi.json`. All status transitions require ACTIVE. Errors are JSON with CORS headers. API Gateway throttles requests. The frontend's pipeline log shows client requests and reported outcomes; it cannot independently prove email delivery.

## Project layout

- `infra/template.yaml`: CloudFormation stack.
- `backend/lambdas/`: API and watchdog handlers.
- `backend/tests/`: Moto tests.
- `frontend/`: browser UI and local demo.
- `contracts/`: API and item schemas.
- `scripts/`: contract checks, deployment, smoke test and guarded teardown.
- `docs/`: proposal, architecture, report draft, demo script, screenshot checklist and phase notes.
