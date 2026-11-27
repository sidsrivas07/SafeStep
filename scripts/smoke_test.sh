#!/usr/bin/env bash
# SafeStep live happy path and automatic timer SOS; creates demo trip data only.
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
STACK="${SAFESTEP_STACK:-SafeStepStack}"
API_URL="${API_URL:-$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue | [0]" --output text)}"
[[ "$API_URL" == https://* ]] || { echo 'FAIL: missing API URL'; exit 1; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
USER_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
json_get() { python3 -c 'import json,sys; v=json.load(sys.stdin); [print(v[k] if not isinstance(v[k],(dict,list)) else json.dumps(v[k])) for k in sys.argv[1].split(".")]' "$1"; }
request() {
  local method="$1" path="$2" body="${3:-}"
  if [[ -n "$body" ]]; then
    STATUS="$(curl -sS -o "$TMP/response.json" -w '%{http_code}' -X "$method" -H 'Content-Type: application/json' --data "$body" "$API_URL$path")"
  else
    STATUS="$(curl -sS -o "$TMP/response.json" -w '%{http_code}' -X "$method" "$API_URL$path")"
  fi
}
field() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])); [print(end="") for _ in []]; print(__import__("functools").reduce(lambda x,k:x[k],sys.argv[2].split("."),v))' "$TMP/response.json" "$1"; }
check() { [[ "$STATUS" == "$1" ]] && echo "PASS: $2 (HTTP $STATUS)" || { echo "FAIL: $2 (HTTP $STATUS)"; cat "$TMP/response.json"; exit 1; }; }
request POST /trips "{\"userId\":\"$USER_ID\",\"userName\":\"Smoke Test\",\"note\":\"Happy path\",\"durationSeconds\":300}"
check 201 'create happy-path trip'
SAFE_ID="$(field trip.tripId)"
request POST "/trips/$SAFE_ID/heartbeat" "{\"userId\":\"$USER_ID\",\"lat\":12.9,\"lng\":77.6}"
check 200 'heartbeat'
request POST "/trips/$SAFE_ID/upload-url" "{\"userId\":\"$USER_ID\",\"contentType\":\"image/png\"}"
check 200 'request signed evidence upload'
UPLOAD_URL="$(field uploadUrl)"
EVIDENCE_KEY="$(field evidenceKey)"
printf '%s' 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/u5kAAAAASUVORK5CYII=' | base64 -d > "$TMP/pixel.png"
PUT_STATUS="$(curl -sS -o "$TMP/put.out" -w '%{http_code}' -X PUT -H 'Content-Type: image/png' --data-binary "@$TMP/pixel.png" "$UPLOAD_URL")"
[[ "$PUT_STATUS" == 200 ]] && echo 'PASS: evidence S3 PUT (HTTP 200)' || { echo "FAIL: evidence PUT (HTTP $PUT_STATUS)"; exit 1; }
request POST "/trips/$SAFE_ID/safe" "{\"userId\":\"$USER_ID\"}"
check 200 'mark trip SAFE'
[[ "$(field trip.status)" == SAFE ]] || { echo 'FAIL: SAFE status mismatch'; exit 1; }
echo 'PASS: SAFE status'
request POST /trips "{\"userId\":\"$USER_ID\",\"userName\":\"Smoke Test\",\"note\":\"Timer SOS path\",\"durationSeconds\":20}"
check 201 'create 20-second SOS trip'
SOS_ID="$(field trip.tripId)"
FOUND=''
for attempt in 1 2 3 4 5 6 7 8; do
  sleep 5
  request GET "/trips?userId=$USER_ID"
  check 200 'list trips'
  FOUND="$(python3 -c 'import json,sys; data=json.load(open(sys.argv[1])); print(next((t["status"] for t in data["trips"] if t["tripId"]==sys.argv[2]),"MISSING"))' "$TMP/response.json" "$SOS_ID")"
  if [[ "$FOUND" == SOS_TRIGGERED ]]; then break; fi
done
[[ "$FOUND" == SOS_TRIGGERED ]] && echo 'PASS: timer triggered SOS' || { echo "FAIL: expected SOS_TRIGGERED, got $FOUND"; exit 1; }
TABLE="$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='TableName'].OutputValue | [0]" --output text)"
aws dynamodb get-item --table-name "$TABLE" --key "{\"tripId\":{\"S\":\"$SAFE_ID\"}}" --region "$REGION" --query 'Item.status.S' --output text | grep -qx SAFE
echo 'PASS: DynamoDB SAFE item'
aws dynamodb get-item --table-name "$TABLE" --key "{\"tripId\":{\"S\":\"$SOS_ID\"}}" --region "$REGION" --query 'Item.status.S' --output text | grep -qx SOS_TRIGGERED
echo 'PASS: DynamoDB SOS_TRIGGERED item'
aws s3api head-object --bucket "$(aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='EvidenceBucketName'].OutputValue | [0]" --output text)" --key "$EVIDENCE_KEY" --region "$REGION" >/dev/null
echo 'PASS: evidence object exists'
printf 'Trip IDs: SAFE=%s SOS=%s\n' "$SAFE_ID" "$SOS_ID"
