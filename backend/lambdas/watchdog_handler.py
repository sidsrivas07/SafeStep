"""Step Functions timer target: atomically trigger one SOS per active trip."""
import logging
import os
import time
import uuid
from decimal import Decimal
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)


def _message(trip):
    lines = [
        'SafeStep SOS', f"Trip: {trip['tripId']}",
        f"Name: {trip['userName']}", f"Route note: {trip['note']}",
        'Reason: TIMER_EXPIRED',
        f"Triggered at (UTC epoch): {trip['triggeredAt']}",
    ]
    if 'lastLat' in trip and 'lastLng' in trip:
        coordinates = f"{trip['lastLat']},{trip['lastLng']}"
        lines += [
            f"Last GPS at (UTC epoch): {trip.get('lastHeartbeatAt', 'unknown')}",
            'Map: https://www.google.com/maps/search/?api=1&query=' + quote(coordinates, safe=','),
        ]
    else:
        lines.append('Location unavailable')
    key = trip.get('evidenceKey')
    if key:
        s3 = boto3.client('s3', config=Config(signature_version='s3v4'))
        try:
            s3.head_object(Bucket=os.environ['EVIDENCE_BUCKET'], Key=key)
        except ClientError as exc:
            if exc.response['Error']['Code'] not in ('404', '403', 'NoSuchKey'):
                raise
            lines.append('Evidence unavailable')
        else:
            url = s3.generate_presigned_url(
                'get_object', Params={'Bucket': os.environ['EVIDENCE_BUCKET'], 'Key': key},
                ExpiresIn=86400,
            )
            lines.append('Evidence: ' + url)
    else:
        lines.append('Evidence unavailable')
    return '\n'.join(lines)


def handler(event, context):
    trip_id = event.get('tripId') if isinstance(event, dict) else None
    try:
        trip_id = str(uuid.UUID(trip_id))
    except (TypeError, ValueError, AttributeError):
        raise ValueError('tripId must be a UUID')
    table = boto3.resource('dynamodb').Table(os.environ['TRIPS_TABLE'])
    now = int(time.time())
    try:
        result = table.update_item(
            Key={'tripId': trip_id},
            UpdateExpression='SET #status = :sos, triggeredAt = :now',
            ConditionExpression='#status = :active',
            ExpressionAttributeNames={'#status': 'status'},
            ExpressionAttributeValues={':active': 'ACTIVE', ':sos': 'SOS_TRIGGERED', ':now': now},
            ReturnValues='ALL_NEW',
        )
    except ClientError as exc:
        if exc.response['Error']['Code'] == 'ConditionalCheckFailedException':
            LOG.info('Watchdog skipped non-active or missing trip %s', trip_id)
            return {'outcome': 'SKIPPED', 'tripId': trip_id}
        raise
    trip = result['Attributes']
    try:
        boto3.client('sns').publish(
            TopicArn=os.environ['ALERTS_TOPIC_ARN'], Subject='SafeStep SOS',
            Message=_message(trip),
        )
    except Exception:
        LOG.exception('SOS recorded, but alert publish failed for trip %s', trip_id)
        raise
    LOG.info('Watchdog triggered SOS for trip %s', trip_id)
    return {'outcome': 'TRIGGERED', 'tripId': trip_id}
