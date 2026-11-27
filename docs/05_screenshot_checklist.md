# Screenshot checklist for the final report

Capture screenshots only after the live deployment is verified. Avoid showing account IDs, signed URL query strings, email addresses, keys or tokens.

- [ ] CloudFormation `SafeStepStack` CREATE_COMPLETE/UPDATE_COMPLETE and outputs (mask account identifiers).
- [ ] App setup screen with all four timer choices.
- [ ] Active trip countdown and route note.
- [ ] Recent Trips showing SAFE and SOS_TRIGGERED.
- [ ] DynamoDB SAFE item, with `completedAt` and no `triggeredAt`.
- [ ] DynamoDB SOS_TRIGGERED item, with `triggeredAt` and no `completedAt`.
- [ ] Step Functions SAFE execution ABORTED and timer SOS execution SUCCEEDED.
- [ ] Private S3 evidence object (object listing only; never expose signed URL query strings).
- [ ] CloudWatch API and watchdog logs with relevant success/error lines, after redaction.
- [ ] SNS topic subscription state. If no subscriber is configured, show none and state that no email was delivered.
- [ ] If an email subscriber is added and confirmed later, capture the SOS email with Maps link after redacting personal details.
- [ ] Local Demo Mode label and simulated pipeline events as a fallback.
