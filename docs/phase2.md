# Phase 2 — API handler

`backend/lambdas/api_handler.py` implements the six API Gateway HTTP API routes in the Phase 0 contract. It validates request fields, returns JSON errors and CORS headers, writes the DynamoDB item, starts the Standard check-in execution, signs evidence PUT requests with SigV4 and a fixed Content-Type, handles SAFE and SOS with conditional ACTIVE updates, and lists trips through the GSI. Manual SOS publishes an SNS message with the last known location and an evidence link only when the object exists.

The API uses `status = ACTIVE AND userId = :userId` in every mutation. A losing SAFE/SOS request returns 409. The anonymous userId is not an authentication mechanism.

## Verify

From the repository root, use Python 3.10 or newer (the deployed Lambda runtime is Python 3.12):

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest -q backend/tests/test_api_handler.py
.venv/bin/python scripts/verify_contracts.py
```

The seven Moto tests cover all routes, fixed timer behavior, the Content-Type-signed upload URL, GPS and evidence alerts, invalid input, wrong user, missing trip, the concurrent SAFE/SOS race, and an SNS failure after the SOS transition. They mock DynamoDB, S3, SNS and Step Functions. No AWS account is contacted.

## Deployment status and limits

Phase 1 still deploys inline placeholder Lambdas. This file will be packaged and deployed in Phase 5, along with the watchdog and frontend. A working live API is not implied by these tests. The current environment has no AWS CLI or visible stack output, so the user's reported Phase 1 cloud verification cannot be independently confirmed here.

Starting a Step Functions execution and storing its ARN are separate calls. Failure after the initial item write can leave a partial trip; the handler returns 503 and logs the trip ID. Likewise, an SNS failure after the SOS status update leaves SOS_TRIGGERED and returns 503; a retry sees 409 and does not repair delivery. These limits need a durable reconciliation design before using SafeStep for real emergency response. Presigned evidence GET URLs can expire before 24 hours when the signing credentials expire. SNS acceptance does not prove delivery to a person.
