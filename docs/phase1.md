# Phase 1 — Infrastructure as Code

`infra/template.yaml` contains both private S3 buckets, CloudFront with OAC, DynamoDB, SNS email subscription, Python 3.12 Lambda placeholders, the Standard check-in workflow, API Gateway HTTP API with six routes, throttling, IAM roles and log groups. It also outputs `ApiUrl`, `CloudFrontUrl`, `FrontendBucketName`, `EvidenceBucketName`, `StateMachineArn`, and `AlertsTopicArn`.

The API placeholder returns HTTP 501 and a JSON error with a CORS header. The watchdog placeholder returns `PLACEHOLDER`. They intentionally do not implement trip behavior. The CloudFront URL will show an S3 error until Phase 4 uploads `index.html`.

## Verify locally

Install `cfn-lint` in a Python environment, then from the repository root run:

```sh
python3 -m pip install 'cfn-lint>=1.46,<2'
cfn-lint infra/template.yaml
```

The validation should exit 0 with no findings. The Phase 0 contract checks remain available:

```sh
python3 -m pip install -r requirements-dev.txt
python3 scripts/verify_contracts.py
```

## Deploy in an AWS account

Use an AWS identity with CloudFormation, IAM, Lambda, API Gateway, DynamoDB, S3, CloudFront, SNS, Step Functions and Logs provisioning permissions. Choose a short stack name (for example `safestep-dev`) because Lambda function names have a 64-character limit. Replace the email and region below:

```sh
aws sts get-caller-identity
aws cloudformation validate-template --template-body file://infra/template.yaml --region ap-south-1
aws cloudformation deploy \
  --template-file infra/template.yaml \
  --stack-name safestep-dev \
  --parameter-overrides AlertEmail=you@example.com \
  --capabilities CAPABILITY_IAM \
  --region ap-south-1
aws cloudformation describe-stacks \
  --stack-name safestep-dev \
  --query 'Stacks[0].Outputs' \
  --output table \
  --region ap-south-1
```

Confirm the SNS email subscription message to enable topic delivery. Check stack status is `CREATE_COMPLETE` or `UPDATE_COMPLETE`. `aws cloudformation deploy` reports stack creation errors if AWS rejects a resource. CloudFront propagation can take several minutes.

The CLI and AWS credentials were unavailable during this phase, so stack creation and AWS service validation have **not** been verified. The deployment command is for an authorized account owner to run. Creating these resources can incur AWS charges. This phase is complete as a locally linted template; the cloud creation gate remains open.

## Deliberate limitations

The API is anonymous and throttling is account and stage based, not per person. `AlertEmail` is a topic subscriber, not the trip's `emergencyContact`; confirmation is manual. Browser evidence uploads require CloudFront HTTPS origin and a signed `Content-Type`. The template reserves all infrastructure in one stack, but the functional API, watchdog and frontend belong to later phases. The architecture and delivery limitations in `docs/contracts.md` still apply.
