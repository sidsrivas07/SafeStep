#!/usr/bin/env python3
"""Validate Phase 0 contracts without contacting AWS."""
import copy
import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate_spec

ROOT = Path(__file__).resolve().parents[1]
def load(name):
    return json.loads((ROOT / name).read_text())

api = load("contracts/openapi.json")
validate_spec(api)
expected = {("post", "/trips"), ("get", "/trips"), *(('post', '/trips/{id}/' + suffix) for suffix in ('heartbeat', 'upload-url', 'safe', 'sos'))}
actual = {(method, path) for path, item in api['paths'].items() for method in item}
assert actual == expected, actual
schema = load('contracts/trip.schema.json')
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema, format_checker=FormatChecker())
examples = load('contracts/examples.json')
for name in ('activeTrip', 'safeTrip', 'sosTrip'):
    trip = examples[name]
    validator.validate(trip)
    assert trip['expiresAt'] == trip['createdAt'] + trip['durationSeconds']
    for field in ('completedAt', 'triggeredAt', 'lastHeartbeatAt'):
        if field in trip:
            assert trip[field] >= trip['createdAt']
for patch in ({'durationSeconds': 21}, {'lastLat': 91, 'lastLng': 0}, {'lastLat': 0}, {'status': 'SAFE'}, {'status': 'ACTIVE', 'triggeredAt': 1}, {'tripId': 'invalid'}, {'unknown': True}):
    invalid = {**examples['activeTrip'], **patch}
    assert list(validator.iter_errors(invalid)), patch
invalid = {**examples['safeTrip'], 'triggeredAt': 1}
assert list(validator.iter_errors(invalid))
create = Draft202012Validator(api['components']['schemas']['CreateTripRequest'], format_checker=FormatChecker())
create.validate(examples['createTrip'])
assert list(create.iter_errors({**examples['createTrip'], 'lat': 0}))
api_trip = copy.deepcopy(api['components']['schemas']['Trip'])
assert api_trip == {k:v for k,v in schema.items() if k not in ('$schema', '$id', 'title')}
asl = load('infra/checkin.asl.json')
assert asl['StartAt'] == 'WaitForCheckIn'
assert set(asl['States']) == {'WaitForCheckIn', 'EvaluateTripStatus'}
wait = asl['States']['WaitForCheckIn']
assert wait == {'Type': 'Wait', 'SecondsPath': '$.durationSeconds', 'Next': 'EvaluateTripStatus'}
task = asl['States']['EvaluateTripStatus']
assert task['Type'] == 'Task' and task['End'] is True
assert task['Resource'] == 'arn:${AWSPartition}:states:::lambda:invoke'
assert task['Parameters']['FunctionName'] == '${WatchdogFunctionArn}'
assert task['Parameters']['Payload'] == {'tripId.$': '$.tripId'}
assert examples['workflowInput']['durationSeconds'] in (20, 300, 900, 1800)
assert examples['workflowInput']['tripId'] == examples['activeTrip']['tripId']
print('PASS: OpenAPI; six operations; item schema; valid/invalid examples; shared schemas; ASL structure.')
print('This script checks contract structure; use the live AWS smoke test for runtime behavior.')
