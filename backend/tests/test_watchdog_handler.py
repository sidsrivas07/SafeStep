import importlib.util
import os
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

PATH = Path(__file__).resolve().parents[1] / 'lambdas' / 'watchdog_handler.py'
spec = importlib.util.spec_from_file_location('watchdog_handler', PATH)
watchdog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watchdog)
TRIP = '123e4567-e89b-42d3-a456-426614174000'


@pytest.fixture
def aws(monkeypatch):
    with mock_aws():
        monkeypatch.setenv('AWS_DEFAULT_REGION', 'us-east-1')
        monkeypatch.setenv('TRIPS_TABLE', 'SafeStepTrips')
        monkeypatch.setenv('EVIDENCE_BUCKET', 'safestep-evidence-test')
        table = boto3.resource('dynamodb', region_name='us-east-1').create_table(
            TableName='SafeStepTrips', BillingMode='PAY_PER_REQUEST',
            AttributeDefinitions=[{'AttributeName': 'tripId', 'AttributeType': 'S'}],
            KeySchema=[{'AttributeName': 'tripId', 'KeyType': 'HASH'}])
        boto3.client('s3', region_name='us-east-1').create_bucket(Bucket='safestep-evidence-test')
        topic = boto3.client('sns', region_name='us-east-1').create_topic(Name='SafeStepAlerts')['TopicArn']
        monkeypatch.setenv('ALERTS_TOPIC_ARN', topic)
        yield table


def put(table, **updates):
    item = {'tripId': TRIP, 'userId': '123e4567-e89b-42d3-a456-426614174001',
            'userName': 'Asha', 'note': 'Walk home', 'status': 'ACTIVE',
            'createdAt': 100, 'expiresAt': 120, 'durationSeconds': 20,
            'emergencyContact': ''}
    item.update(updates)
    table.put_item(Item=item)


def capture_sns(monkeypatch, error=False):
    sent = []
    original = boto3.client
    class Sns:
        def publish(self, **kwargs):
            if error:
                raise ClientError({'Error': {'Code': 'InternalError', 'Message': 'test'}}, 'Publish')
            sent.append(kwargs)
            return {'MessageId': 'test'}
    monkeypatch.setattr(watchdog.boto3, 'client',
                        lambda service, *args, **kwargs: Sns() if service == 'sns' else original(service, *args, **kwargs))
    return sent


def test_active_trip_triggers_once_with_gps_and_evidence(aws, monkeypatch):
    key = f'evidence/{TRIP}/photo.jpg'
    put(aws, lastLat=__import__('decimal').Decimal('12.9'),
        lastLng=__import__('decimal').Decimal('77.6'), lastHeartbeatAt=115, evidenceKey=key)
    boto3.client('s3').put_object(Bucket=os.environ['EVIDENCE_BUCKET'], Key=key, Body=b'photo')
    sent = capture_sns(monkeypatch)
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'TRIGGERED'
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'SKIPPED'
    assert len(sent) == 1
    assert 'TIMER_EXPIRED' in sent[0]['Message']
    assert 'query=12.9,77.6' in sent[0]['Message']
    assert 'Evidence: https://' in sent[0]['Message']
    item = aws.get_item(Key={'tripId': TRIP})['Item']
    assert item['status'] == 'SOS_TRIGGERED' and 'triggeredAt' in item


def test_safe_and_missing_are_noops(aws, monkeypatch):
    sent = capture_sns(monkeypatch)
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'SKIPPED'
    put(aws, status='SAFE', completedAt=119)
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'SKIPPED'
    assert sent == []


def test_no_gps_and_missing_evidence(aws, monkeypatch):
    put(aws, evidenceKey=f'evidence/{TRIP}/missing.webm')
    sent = capture_sns(monkeypatch)
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'TRIGGERED'
    assert 'Location unavailable' in sent[0]['Message']
    assert 'Evidence unavailable' in sent[0]['Message']
    assert 'Map:' not in sent[0]['Message']


def test_publish_failure_keeps_terminal_status(aws, monkeypatch):
    put(aws)
    capture_sns(monkeypatch, error=True)
    with pytest.raises(ClientError):
        watchdog.handler({'tripId': TRIP}, None)
    assert aws.get_item(Key={'tripId': TRIP})['Item']['status'] == 'SOS_TRIGGERED'
    assert watchdog.handler({'tripId': TRIP}, None)['outcome'] == 'SKIPPED'


def test_bad_trip_id_rejected(aws):
    with pytest.raises(ValueError):
        watchdog.handler({'tripId': 'invalid'}, None)
