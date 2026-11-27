import importlib.util
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from moto import mock_aws

MODULE = Path(__file__).resolve().parents[1] / 'lambdas' / 'api_handler.py'
spec = importlib.util.spec_from_file_location('api_handler', MODULE)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
USER = '123e4567-e89b-42d3-a456-426614174001'
OTHER = '123e4567-e89b-42d3-a456-426614174002'
REGION = 'us-east-1'


class Context:
    aws_request_id = 'test-request'


def call(method, route, path, body=None, query=None, params=None):
    event = {'requestContext': {'http': {'method': method}}, 'routeKey': route, 'rawPath': path,
             'queryStringParameters': query, 'pathParameters': params,
             'body': json.dumps(body) if body is not None else None}
    result = api.handler(event, Context())
    assert result['headers']['Content-Type'] == 'application/json'
    assert result['headers']['Access-Control-Allow-Origin'] == 'https://example.cloudfront.net'
    result['json'] = json.loads(result['body'])
    return result


def trip_call(action, trip_id, body):
    return call('POST', f'POST /trips/{{id}}/{action}', f'/trips/{trip_id}/{action}', body,
                params={'id': trip_id})


@pytest.fixture
def aws(monkeypatch):
    with mock_aws():
        monkeypatch.setenv('AWS_DEFAULT_REGION', REGION)
        monkeypatch.setenv('TRIPS_TABLE', 'SafeStepTrips')
        monkeypatch.setenv('EVIDENCE_BUCKET', 'safestep-evidence-test')
        monkeypatch.setenv('ALLOWED_ORIGIN', 'https://example.cloudfront.net')
        ddb = boto3.resource('dynamodb', region_name=REGION)
        table = ddb.create_table(TableName='SafeStepTrips', BillingMode='PAY_PER_REQUEST',
            AttributeDefinitions=[{'AttributeName': 'tripId', 'AttributeType': 'S'},
                                  {'AttributeName': 'userId', 'AttributeType': 'S'},
                                  {'AttributeName': 'createdAt', 'AttributeType': 'N'}],
            KeySchema=[{'AttributeName': 'tripId', 'KeyType': 'HASH'}],
            GlobalSecondaryIndexes=[{'IndexName': 'userId-createdAt-index',
                'KeySchema': [{'AttributeName': 'userId', 'KeyType': 'HASH'},
                              {'AttributeName': 'createdAt', 'KeyType': 'RANGE'}],
                'Projection': {'ProjectionType': 'ALL'}}])
        boto3.client('s3', region_name=REGION).create_bucket(Bucket='safestep-evidence-test')
        topic = boto3.client('sns', region_name=REGION).create_topic(Name='SafeStepAlerts')['TopicArn']
        monkeypatch.setenv('ALERTS_TOPIC_ARN', topic)
        sm = boto3.client('stepfunctions', region_name=REGION).create_state_machine(
            name='safestep-test', roleArn='arn:aws:iam::123456789012:role/safestep-test',
            definition=json.dumps({'StartAt': 'Wait', 'States': {'Wait': {'Type': 'Wait', 'Seconds': 120, 'End': True}}}))
        monkeypatch.setenv('STATE_MACHINE_ARN', sm['stateMachineArn'])
        yield table


def create(gps=True, **overrides):
    body = {'userId': USER, 'userName': 'Asha', 'durationSeconds': 300,
            'note': 'Walk home', 'emergencyContact': 'Parent'}
    if gps:
        body.update(lat=12.9, lng=77.6)
    body.update(overrides)
    return call('POST', 'POST /trips', '/trips', body)


def test_create_heartbeat_list_and_timer(aws):
    created = create()
    assert created['statusCode'] == 201
    trip = created['json']['trip']
    assert trip['expiresAt'] - trip['createdAt'] == 300
    assert trip['lastHeartbeatAt'] == trip['createdAt']
    assert trip['executionArn']
    changed = trip_call('heartbeat', trip['tripId'], {'userId': USER, 'lat': -33.9, 'lng': 151.2})
    assert changed['statusCode'] == 200
    assert changed['json']['trip']['lastLat'] == -33.9
    assert changed['json']['trip']['expiresAt'] == trip['expiresAt']
    listed = call('GET', 'GET /trips', '/trips', query={'userId': USER})
    assert listed['statusCode'] == 200
    assert [t['tripId'] for t in listed['json']['trips']] == [trip['tripId']]
    assert listed['json']['nextCursor'] is None


def test_upload_url_pins_content_type_and_safe(aws):
    trip = create()['json']['trip']
    trip_id = trip['tripId']
    upload = trip_call('upload-url', trip_id, {'userId': USER, 'contentType': 'audio/webm'})
    assert upload['statusCode'] == 200
    data = upload['json']
    assert data['method'] == 'PUT' and data['expiresIn'] == 300
    assert data['headers'] == {'Content-Type': 'audio/webm'}
    assert data['evidenceKey'].startswith(f'evidence/{trip_id}/')
    signed = parse_qs(urlparse(data['uploadUrl']).query)
    assert signed['X-Amz-Expires'] == ['300']
    assert 'content-type' in signed['X-Amz-SignedHeaders'][0]
    safe = trip_call('safe', trip_id, {'userId': USER})
    assert safe['statusCode'] == 200
    assert safe['json']['trip']['status'] == 'SAFE'
    assert safe['json']['timerCancellation'] in ('STOPPED', 'ALREADY_FINISHED')
    assert trip_call('sos', trip_id, {'userId': USER})['statusCode'] == 409
    assert trip_call('upload-url', trip_id, {'userId': USER, 'contentType': 'image/jpeg'})['statusCode'] == 409


def test_sos_publishes_location_and_uploaded_evidence(aws):
    trip = create()['json']['trip']
    trip_id = trip['tripId']
    upload = trip_call('upload-url', trip_id, {'userId': USER, 'contentType': 'image/png'})['json']
    boto3.client('s3', region_name=REGION).put_object(
        Bucket=os.environ['EVIDENCE_BUCKET'], Key=upload['evidenceKey'], Body=b'photo', ContentType='image/png')
    published = []
    original = boto3.client
    class SnsCapture:
        def publish(self, **kwargs):
            published.append(kwargs)
            return {'MessageId': 'test'}
    def client(service, *args, **kwargs):
        return SnsCapture() if service == 'sns' else original(service, *args, **kwargs)
    api.boto3.client = client
    try:
        result = trip_call('sos', trip_id, {'userId': USER})
    finally:
        api.boto3.client = original
    assert result['statusCode'] == 200
    assert result['json']['notificationStatus'] == 'PUBLISHED'
    assert 'query=12.9,77.6' in published[0]['Message']
    assert 'Evidence: https://' in published[0]['Message']
    assert trip_call('safe', trip_id, {'userId': USER})['statusCode'] == 409


def test_validation_and_missing(aws):
    for bad in ({'durationSeconds': 21}, {'durationSeconds': True}, {'userName': ' '},
                {'lat': 91}, {'lat': None, 'lng': 0}, {'unknown': 1}, {'note': 'x' * 1001}):
        assert create(**bad)['statusCode'] == 400
    trip_id = create(gps=False)['json']['trip']['tripId']
    assert trip_call('heartbeat', trip_id, {'userId': USER, 'lat': 0})['statusCode'] == 400
    assert trip_call('safe', trip_id, {'userId': OTHER})['statusCode'] == 404
    assert trip_call('safe', str(__import__('uuid').uuid4()), {'userId': USER})['statusCode'] == 404
    assert call('GET', 'GET /trips', '/trips', query={'userId': USER, 'cursor': 'bad!'})['statusCode'] == 400
    assert call('GET', 'GET /trips', '/trips', query={'userId': USER, 'limit': '101'})['statusCode'] == 400


def test_safe_sos_race_has_one_winner(aws):
    trip_id = create()['json']['trip']['tripId']
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(trip_call, name, trip_id, {'userId': USER}) for name in ('safe', 'sos')]
        results = [future.result() for future in futures]
    assert sorted(r['statusCode'] for r in results) == [200, 409]
    stored = aws.get_item(Key={'tripId': trip_id}, ConsistentRead=True)['Item']
    assert stored['status'] in ('SAFE', 'SOS_TRIGGERED')
    assert ('completedAt' in stored) != ('triggeredAt' in stored)


def test_sos_without_gps_or_evidence(aws):
    trip_id = create(gps=False)['json']['trip']['tripId']
    published = []
    original = boto3.client
    class SnsCapture:
        def publish(self, **kwargs):
            published.append(kwargs)
            return {'MessageId': 'test'}
    def client(service, *args, **kwargs):
        return SnsCapture() if service == 'sns' else original(service, *args, **kwargs)
    api.boto3.client = client
    try:
        result = trip_call('sos', trip_id, {'userId': USER})
    finally:
        api.boto3.client = original
    assert result['statusCode'] == 200
    assert 'Location unavailable' in published[0]['Message']
    assert 'Evidence unavailable' in published[0]['Message']
    assert 'Map:' not in published[0]['Message']


def test_sns_failure_preserves_sos_and_reports_503(aws):
    from botocore.exceptions import ClientError
    trip_id = create()['json']['trip']['tripId']
    original = boto3.client
    class FailingSns:
        def publish(self, **kwargs):
            raise ClientError({'Error': {'Code': 'InternalError', 'Message': 'test'}}, 'Publish')
    def client(service, *args, **kwargs):
        return FailingSns() if service == 'sns' else original(service, *args, **kwargs)
    api.boto3.client = client
    try:
        result = trip_call('sos', trip_id, {'userId': USER})
    finally:
        api.boto3.client = original
    assert result['statusCode'] == 503
    assert result['json']['error']['code'] == 'DEPENDENCY_UNAVAILABLE'
    stored = aws.get_item(Key={'tripId': trip_id}, ConsistentRead=True)['Item']
    assert stored['status'] == 'SOS_TRIGGERED'
    assert trip_call('sos', trip_id, {'userId': USER})['statusCode'] == 409
