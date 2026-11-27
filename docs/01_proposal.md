# SafeStep project proposal

## Problem statement

A person travelling alone may forget or be unable to send a routine arrival message. SafeStep explores whether a timed check-in can surface an overdue trip and preserve a last known location and optional evidence for a designated alert channel. This is a classroom prototype, not a guaranteed emergency service.

## Objectives

1. Let a user start a trip with a 20-second demo or 5-, 15-, or 30-minute check-in timer.
2. Collect optional GPS heartbeats without extending the original deadline.
3. Allow an optional voice note or photo to be stored in a private S3 bucket.
4. Let the user mark the trip SAFE or trigger a manual SOS.
5. At timer expiry, conditionally trigger SOS only if the trip remains ACTIVE.
6. Show the trip status, countdown, recent trips and a client-side pipeline log in an accessible mobile-first interface.
7. Demonstrate the flow locally without AWS and in a Learner Lab deployment.

## Scope and success measures

The prototype uses an anonymous browser-generated userId, DynamoDB for trip records, Step Functions Standard for the delayed check, Lambda for API and watchdog logic, S3 for frontend and evidence, CloudFront for HTTPS, and SNS for topic alerts. A successful lab demo should show an API create, heartbeat, evidence upload, SAFE transition, automatic SOS transition, corresponding Step Functions execution outcomes, and CloudWatch logs. An SNS topic publish is testable without a subscriber; inbox receipt requires a separately confirmed subscription. The local demo should show both SAFE and SOS without AWS calls.

Out of scope: authentication, per-trip contact routing, SMS/DLT integration, assured emergency dispatch, durable alert delivery and production operations. These limitations matter because a userId is not proof of identity and an SNS publish acknowledgment is not proof that a person received a message.
