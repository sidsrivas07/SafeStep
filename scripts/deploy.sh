#!/usr/bin/env bash
# Deploy only resources in the SafeStepStack CloudFormation stack.
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
STACK="${SAFESTEP_STACK:-SafeStepStack}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$STACK" != SafeStep* && "$STACK" != safestep* ]]; then
  echo 'Refusing a stack name outside SafeStep.' >&2; exit 2
fi
command -v aws >/dev/null || { echo 'AWS CLI is required.' >&2; exit 2; }
command -v zip >/dev/null || { echo 'zip is required.' >&2; exit 2; }
aws sts get-caller-identity --query 'Arn' --output text >/dev/null
aws iam get-role --role-name LabRole --query 'Role.RoleName' --output text >/dev/null
aws cloudformation validate-template --template-body "file://$ROOT/infra/template.yaml" --region "$REGION" >/dev/null
if aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1; then
  echo "Updating SafeStep stack: $STACK ($REGION)"
else
  echo "Creating SafeStep stack: $STACK ($REGION)"
fi
aws cloudformation deploy --template-file "$ROOT/infra/template.yaml" --stack-name "$STACK" \
  --parameter-overrides "AlertEmail=$ALERT_EMAIL" --region "$REGION" --no-fail-on-empty-changeset
STATUS="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query 'Stacks[0].StackStatus' --output text)"
[[ "$STATUS" == CREATE_COMPLETE || "$STATUS" == UPDATE_COMPLETE ]] || { echo "Stack status: $STATUS" >&2; exit 1; }
output() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text; }
API_URL="$(output ApiUrl)"
WEB_URL="$(output CloudFrontUrl)"
FRONTEND_BUCKET="$(output FrontendBucketName)"
[[ "$API_URL" != None && "$FRONTEND_BUCKET" != None ]] || { echo 'Missing required stack outputs.' >&2; exit 1; }
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
for role in api watchdog; do
  if [[ "$role" == api ]]; then source="$ROOT/backend/lambdas/api_handler.py"; else source="$ROOT/backend/lambdas/watchdog_handler.py"; fi
  cp "$source" "$TMP/index.py"
  (cd "$TMP" && zip -q "$role.zip" index.py)
  aws lambda update-function-code --function-name "$STACK-$role" --zip-file "fileb://$TMP/$role.zip" --region "$REGION" --query '[FunctionName,LastUpdateStatus]' --output text
  aws lambda wait function-updated --function-name "$STACK-$role" --region "$REGION"
  rm "$TMP/index.py"
done
printf 'window.SAFESTEP_CONFIG = { apiUrl: %s };\n' "$(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$API_URL")" > "$TMP/config.js"
aws s3 cp "$ROOT/frontend/index.html" "s3://$FRONTEND_BUCKET/index.html" --content-type text/html --region "$REGION" >/dev/null
aws s3 cp "$ROOT/frontend/styles.css" "s3://$FRONTEND_BUCKET/styles.css" --content-type text/css --region "$REGION" >/dev/null
aws s3 cp "$ROOT/frontend/app.js" "s3://$FRONTEND_BUCKET/app.js" --content-type application/javascript --region "$REGION" >/dev/null
aws s3 cp "$TMP/config.js" "s3://$FRONTEND_BUCKET/config.js" --content-type application/javascript --cache-control no-cache --region "$REGION" >/dev/null
DIST_ID="$(aws cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id WebDistribution --region "$REGION" --query 'StackResourceDetail.PhysicalResourceId' --output text)"
aws cloudfront create-invalidation --distribution-id "$DIST_ID" --paths '/*' --query 'Invalidation.Id' --output text >/dev/null
printf 'Stack: %s (%s)\nStatus: %s\nAPI: %s\nFrontend: %s\nEmail subscription: %s\n' "$STACK" "$REGION" "$STATUS" "$API_URL" "$WEB_URL" "${ALERT_EMAIL:-none}"
