# System architecture

```mermaid
flowchart LR
    Browser[Browser / Local Demo Mode] -->|HTTPS| CF[CloudFront]
    CF --> OAC[Origin Access Control]
    OAC --> Web[S3 private frontend bucket]
    Browser -->|JSON| API[API Gateway HTTP API]
    API --> Handler[SafeStepApiHandler Lambda]
    Handler --> Trips[DynamoDB SafeStepTrips]
    Handler -->|Start / stop| SF[Step Functions Standard]
    SF --> Wait[WaitForCheckIn]
    Wait --> Watchdog[SafeStepWatchdog Lambda]
    Watchdog --> Trips
    Handler -->|Presign PUT| Evidence[S3 private evidence bucket]
    Browser -->|Signed PUT| Evidence
    Watchdog -->|Presign GET| Evidence
    Handler --> SNS[SNS SafeStepAlerts]
    Watchdog --> SNS
    SNS --> Subscriber[Confirmed topic subscribers]
    Handler --> Logs[CloudWatch Logs]
    Watchdog --> Logs
    SF --> Logs
    Watchdog --> Alarm[CloudWatch error alarm]
```

The matching `02_architecture.mmd` is standalone Mermaid source. Export it with Mermaid CLI if installed: `mmdc -i docs/02_architecture.mmd -o docs/02_architecture.svg` (or use `.png`).

| Service | Reason used |
| --- | --- |
| CloudFront + OAC | Serve the private frontend through HTTPS for browser media and location APIs. |
| API Gateway HTTP API | Route six JSON operations and apply stage throttling and CORS. |
| Lambda API | Validate input and coordinate trip writes, signed uploads and manual SOS. |
| DynamoDB | Store trip state and use conditional writes to settle SAFE/SOS races. |
| Step Functions Standard | Wait the chosen duration, then invoke the watchdog. |
| Lambda watchdog | Read current trip state and trigger SOS only if still ACTIVE. |
| Private S3 evidence | Store optional media through short-lived signed PUT URLs. |
| SNS | Publish to confirmed topic subscribers, if any. |
| CloudWatch Logs | Capture Lambda execution and errors for diagnosis. |
| CloudWatch alarm | Watch the watchdog Lambda error count. |

`LabRole` is an existing broad lab role attached to Lambda and Step Functions because the Learner Lab does not allow ordinary IAM role creation. A production deployment should use separate least-privilege roles instead. No public S3 bucket policy is used. The browser pipeline log reflects client requests and responses; it is not a live CloudWatch stream.
