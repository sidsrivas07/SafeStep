# Architecture

```mermaid
flowchart TD
    Browser[Browser: anonymous UUID + GPS + optional media] -->|HTTPS| CF[CloudFront with Origin Access Control]
    CF -->|Signed origin requests| Web[S3 private frontend bucket]
    Browser -->|HTTPS JSON| HTTP[API Gateway HTTP API with throttling]
    HTTP --> API[SafeStepApiHandler: Python 3.12 + boto3]
    API --> Trips[DynamoDB SafeStepTrips]
    API -->|Start / Stop execution| SF[Step Functions Standard]
    SF --> Wait[WaitForCheckIn: SecondsPath]
    Wait --> Dog[EvaluateTripStatus: SafeStepWatchdog]
    Dog -->|Conditional status update| Trips
    API -->|Presign PUT / GET| Evidence[S3 private evidence bucket]
    Browser -->|Presigned PUT: pinned Content-Type| Evidence
    Dog -->|Check object and presign GET| Evidence
    API -->|Manual SOS| SNS[SNS SafeStepAlerts]
    Dog -->|Timer expiry SOS| SNS
    SNS --> Subscribers[Confirmed topic subscribers]
    API --> Logs[CloudWatch logs]
    Dog --> Logs
    SF --> Logs
```

The Phase 1 stack will contain all resources in `infra/template.yaml`; this phase
does not create that template. Frontend access uses OAC and blocks public S3
access. Evidence is separate and private. API and evidence CORS allow the exact
CloudFront HTTPS origin. OPTIONS is transport preflight, not a seventh business
operation. API Gateway handles preflight; Lambda JSON responses carry CORS too.

Use explicit resource names and constructed ARNs where necessary to break
CloudFormation dependency cycles. Scope Lambda, workflow and deployment IAM
permissions to the specific resources and operations needed. Parameterize any
names that must be globally unique; do not embed account IDs or credentials.

The frontend pipeline panel reports local requests and API outcomes. Without an
additional telemetry endpoint it cannot claim to stream CloudWatch or independently
confirm watchdog execution, SNS recipient delivery or email receipt. Demo mode
must clearly label every simulated event and make no AWS requests.

AWS references checked for Phase 0:
- [Wait state and SecondsPath](https://docs.aws.amazon.com/step-functions/latest/dg/state-wait.html)
- [Lambda task integration](https://docs.aws.amazon.com/step-functions/latest/dg/connect-lambda.html)
- [Presigned URLs and credential lifetime](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
