#!/usr/bin/env bash
# Destructive cleanup for the named SafeStep stack. Never run during a demo.
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
STACK="${SAFESTEP_STACK:-SafeStepStack}"
if [[ "$STACK" != SafeStep* && "$STACK" != safestep* ]]; then
  echo 'Refusing to delete a stack outside SafeStep.' >&2
  exit 2
fi

aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null
echo "Stack resources that deletion would affect ($STACK, $REGION):"
aws cloudformation list-stack-resources --stack-name "$STACK" --region "$REGION" \
  --query 'StackResourceSummaries[].[LogicalResourceId,ResourceType,PhysicalResourceId]' \
  --output table

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue | [0]" --output text
}
FRONTEND_BUCKET="$(output FrontendBucketName)"
EVIDENCE_BUCKET="$(output EvidenceBucketName)"
for bucket in "$FRONTEND_BUCKET" "$EVIDENCE_BUCKET"; do
  [[ "$bucket" != None && -n "$bucket" ]] || { echo 'Missing stack bucket output.' >&2; exit 2; }
  echo "Bucket contents that would be removed: s3://$bucket"
  aws s3 ls "s3://$bucket" --recursive --region "$REGION"
done

if [[ "${1:-}" != '--execute' ]]; then
  echo 'Dry run only. Review the list above and get explicit approval before running with --execute.'
  exit 0
fi

read -r -p "Type DELETE $STACK to empty those buckets and delete the stack: " confirmation
[[ "$confirmation" == "DELETE $STACK" ]] || { echo 'Cancelled.'; exit 1; }
for bucket in "$FRONTEND_BUCKET" "$EVIDENCE_BUCKET"; do
  aws s3 rm "s3://$bucket" --recursive --region "$REGION"
done
aws cloudformation delete-stack --stack-name "$STACK" --region "$REGION"
aws cloudformation wait stack-delete-complete --stack-name "$STACK" --region "$REGION"
echo "Deleted $STACK."
