# Three-minute demo and viva preparation

## Rehearsal script

**0:00–0:30 — Context.** “SafeStep is a serverless trip check-in prototype. I start a short timer and can optionally share GPS or evidence. It is a demo, not an emergency service.” Show the setup screen and the architecture diagram.

**0:30–1:15 — SAFE path.** Start a 5-minute trip. Show the countdown, route note and a location heartbeat if the browser permits it. Attach one small photo. Choose **I’M SAFE**. Show the SAFE status in Recent Trips and explain that a conditional DynamoDB update stops the watchdog from also triggering SOS.

**1:15–2:15 — Timer SOS path.** Start a 20-second trip and do not check in. While waiting, show the Step Functions Wait state. Refresh the trip list after the watchdog runs. Show SOS_TRIGGERED in DynamoDB and the successful execution history. In this lab deployment, SNS has no subscriber, so only publish acceptance can be shown; no email arrives.

**2:15–3:00 — Evidence and limits.** Show the private evidence object and CloudWatch logs. Explain that signed URLs expire, the browser userId is anonymous, and the alert publish is not transactional with the status update. Switch to Local Demo Mode as the fallback if the lab is unavailable.

## Fallback plan

If the lab or wifi is slow, use Local Demo Mode on `http://localhost:8000` and label it as simulated. Keep the screenshots in `docs/05_screenshot_checklist.md` ready to show verified AWS states from a previous successful smoke test. If no email subscriber was confirmed, do not imply inbox delivery; show SNS topic/publish logs instead.

## Viva Q&A

- **Why Step Functions instead of DynamoDB TTL?** The Wait state invokes the watchdog near the chosen deadline. TTL is asynchronous deletion, not a check-in scheduler.
- **Why DynamoDB conditions?** Both SAFE and SOS require ACTIVE in one atomic update, so only one terminal transition wins.
- **Why presigned URLs?** The browser transfers media directly to private S3 without sending it through Lambda. PUT signs a specific Content-Type.
- **Do URLs last 24 hours?** The GET request specifies up to 24 hours, but it cannot outlive the LabRole signing credentials.
- **Why no authentication?** Time and lab scope; userId is not identity. Real use requires auth before private trip data is exposed.
- **Who receives SNS messages?** Confirmed topic subscribers, not the `emergencyContact` field. This demo currently has none.
- **Why no SMS?** SMS may need country-specific registration, cost and consent; the lab uses SNS email only if subscribed.
- **What if publish fails?** The trip may remain SOS_TRIGGERED without an alert. A durable outbox is future work.
- **What is the cost/scaling model?** DynamoDB on-demand, Lambda and API Gateway scale by request; Step Functions charges per transition, and CloudFront/S3 by use. Actual charges depend on lab activity and should be checked in the console.
- **What happens when the lab expires?** Its temporary resources can disappear, so keep the source and screenshots outside the lab and restart before the demo.
