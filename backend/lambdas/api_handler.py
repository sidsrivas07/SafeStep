"""SafeStep HTTP API Lambda (API Gateway HTTP API, payload v2.0)."""
import base64
import binascii
import json
import logging
import os
import time
import uuid
from decimal import Decimal
from urllib.parse import quote

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)
DURATIONS = {20, 300, 900, 1800}
MEDIA = {'audio/webm': 'webm', 'audio/mp4': 'mp4', 'image/jpeg': 'jpg', 'image/png': 'png'}


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _bad(message):
    raise ApiError(400, 'INVALID_INPUT', message)


def _uuid(value, name):
    if not isinstance(value, str):
        _bad(f'{name} must be a UUID')
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        _bad(f'{name} must be a UUID')
    if str(parsed) != value.lower():
        _bad(f'{name} must be a canonical UUID')
    return str(parsed)


def _string(value, name, maximum, minimum=0):
    if not isinstance(value, str) or not minimum <= len(value) <= maximum:
        _bad(f'{name} must be a string of {minimum} to {maximum} characters')
    if minimum and not value.strip():
        _bad(f'{name} cannot be blank')
    return value.strip() if name == 'userName' else value


def _number(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or not low <= value <= high:
        _bad(f'{name} must be a number from {low} to {high}')
    return Decimal(str(value))


def _object(value, allowed, required=()):
    if not isinstance(value, dict) or set(value) - set(allowed) or set(required) - set(value):
        _bad('Missing or unknown request fields')
    return value


def _body(event):
    raw = event.get('body')
    if not isinstance(raw, str) or len(raw) > 16384:
        _bad('A JSON request body is required')
    try:
        if event.get('isBase64Encoded'):
            raw = base64.b64decode(raw, validate=True).decode('utf-8')
        data = json.loads(raw, parse_float=Decimal, parse_constant=lambda _: _bad('Invalid JSON number'))
    except (ValueError, UnicodeError, binascii.Error, TypeError):
        _bad('Invalid JSON body')
    return data


def _user_body(event, allowed=(), required=()):
    body = _object(_body(event), {'userId', *allowed}, {'userId', *required})
    body['userId'] = _uuid(body['userId'], 'userId')
    return body


def _gps(data, required=False):
    has_lat, has_lng = 'lat' in data, 'lng' in data
    if has_lat != has_lng or (required and not has_lat):
        _bad('lat and lng must be supplied together')
    if has_lat:
        return _number(data['lat'], 'lat', -90, 90), _number(data['lng'], 'lng', -180, 180)
    return None


def _native(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {key: _native(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_native(item) for item in value]
    return value


def _response(status, data, request_id):
    headers = {'Content-Type': 'application/json', 'Access-Control-Allow-Origin': os.environ['ALLOWED_ORIGIN'], 'Vary': 'Origin'}
    return {'statusCode': status, 'headers': headers, 'body': json.dumps(_native(data), allow_nan=False)}


def _error(error, request_id):
    return _response(error.status, {'error': {'code': error.code, 'message': error.message, 'requestId': request_id}}, request_id)


def _table():
    return boto3.resource('dynamodb').Table(os.environ['TRIPS_TABLE'])


def _get(table, trip_id, user_id):
    item = table.get_item(Key={'tripId': trip_id}, ConsistentRead=True).get('Item')
    if not item or item['userId'] != user_id:
        raise ApiError(404, 'NOT_FOUND', 'Trip not found')
    return item


def _conditional_failure(table, trip_id, user_id):
    _get(table, trip_id, user_id)
    raise ApiError(409, 'TRIP_NOT_ACTIVE', 'Trip is no longer active')


def _update(table, trip_id, user_id, expression, values, names=None):
    try:
        result = table.update_item(
            Key={'tripId': trip_id},
            UpdateExpression=expression,
            ConditionExpression='#status = :active AND userId = :userId',
            ExpressionAttributeNames={'#status': 'status', **(names or {})},
            ExpressionAttributeValues={':active': 'ACTIVE', ':userId': user_id, **values},
            ReturnValues='ALL_NEW',
        )
        return result['Attributes']
    except ClientError as exc:
        if exc.response['Error']['Code'] == 'ConditionalCheckFailedException':
            _conditional_failure(table, trip_id, user_id)
        raise


def _create(event, table, now):
    body = _user_body(event, {'userName', 'note', 'emergencyContact', 'durationSeconds', 'lat', 'lng', 'destinationLat', 'destinationLng'}, {'userName', 'durationSeconds'})
    name = _string(body['userName'], 'userName', 80, 1)
    note = _string(body.get('note', ''), 'note', 1000)
    contact = _string(body.get('emergencyContact', ''), 'emergencyContact', 254)
    duration = body['durationSeconds']
    if isinstance(duration, bool) or not isinstance(duration, int) or duration not in DURATIONS:
        _bad('durationSeconds must be 20, 300, 900, or 1800')
    gps = _gps(body)
    destination = _gps({'lat': body['destinationLat'], 'lng': body['destinationLng']} if 'destinationLat' in body or 'destinationLng' in body else {})
    trip_id = str(uuid.uuid4())
    item = {'tripId': trip_id, 'userId': body['userId'], 'userName': name, 'note': note,
            'emergencyContact': contact, 'durationSeconds': duration, 'status': 'ACTIVE',
            'createdAt': now, 'expiresAt': now + duration}
    if gps:
        item.update(lastLat=gps[0], lastLng=gps[1], lastHeartbeatAt=now)
    if destination:
        item.update(destinationLat=destination[0], destinationLng=destination[1])
    table.put_item(Item=item, ConditionExpression='attribute_not_exists(tripId)')
    execution = boto3.client('stepfunctions').start_execution(
        stateMachineArn=os.environ['STATE_MACHINE_ARN'], name=trip_id,
        input=json.dumps({'tripId': trip_id, 'durationSeconds': duration}))
    try:
        item = _update(table, trip_id, body['userId'], 'SET executionArn = :arn', {':arn': execution['executionArn']})
    except Exception:
        LOG.exception('Failed to persist execution ARN for trip %s', trip_id)
        raise
    return 201, {'trip': item, 'serverTime': now}


def _heartbeat(event, table, trip_id, now):
    body = _user_body(event, {'lat', 'lng'}, {'lat', 'lng'})
    lat, lng = _gps(body, True)
    item = _update(table, trip_id, body['userId'],
                   'SET lastLat = :lat, lastLng = :lng, lastHeartbeatAt = :now',
                   {':lat': lat, ':lng': lng, ':now': now})
    return 200, {'trip': item, 'serverTime': now}


def _upload_url(event, table, trip_id, now):
    body = _user_body(event, {'contentType'}, {'contentType'})
    content_type = body['contentType']
    if not isinstance(content_type, str) or content_type not in MEDIA:
        _bad('Unsupported contentType')
    key = f'evidence/{trip_id}/{uuid.uuid4()}.{MEDIA[content_type]}'
    _update(table, trip_id, body['userId'], 'SET evidenceKey = :key', {':key': key})
    url = boto3.client('s3', config=Config(signature_version='s3v4')).generate_presigned_url(
        'put_object', Params={'Bucket': os.environ['EVIDENCE_BUCKET'], 'Key': key,
                              'ContentType': content_type}, ExpiresIn=300, HttpMethod='PUT')
    return 200, {'uploadUrl': url, 'method': 'PUT', 'headers': {'Content-Type': content_type},
                 'evidenceKey': key, 'expiresIn': 300}


def _safe(event, table, trip_id, now):
    body = _user_body(event)
    item = _update(table, trip_id, body['userId'],
                   'SET #status = :safe, completedAt = :now', {':safe': 'SAFE', ':now': now})
    cancellation = 'ALREADY_FINISHED'
    if item.get('executionArn'):
        try:
            boto3.client('stepfunctions').stop_execution(executionArn=item['executionArn'])
            cancellation = 'STOPPED'
        except ClientError as exc:
            if exc.response['Error']['Code'] not in ('ExecutionDoesNotExist', 'ExecutionNotRunning'):
                LOG.exception('Could not stop execution for trip %s', trip_id)
                cancellation = 'PENDING_RETRY'
        except BotoCoreError:
            LOG.exception('Could not stop execution for trip %s', trip_id)
            cancellation = 'PENDING_RETRY'
    return 200, {'trip': item, 'serverTime': now, 'timerCancellation': cancellation}


def _alert_message(item):
    parts = ['SafeStep SOS', f"Trip: {item['tripId']}", f"Name: {item['userName']}",
             f"Route note: {item['note']}", 'Reason: MANUAL_SOS',
             f"Triggered at (UTC epoch): {item['triggeredAt']}"]
    if 'lastLat' in item and 'lastLng' in item:
        coordinates = f"{item['lastLat']},{item['lastLng']}"
        parts.extend((f"Last GPS at (UTC epoch): {item.get('lastHeartbeatAt', 'unknown')}",
                      'Map: https://www.google.com/maps/search/?api=1&query=' + quote(coordinates, safe=',')))
    else:
        parts.append('Location unavailable')
    if item.get('evidenceKey'):
        s3 = boto3.client('s3', config=Config(signature_version='s3v4'))
        try:
            s3.head_object(Bucket=os.environ['EVIDENCE_BUCKET'], Key=item['evidenceKey'])
        except ClientError as exc:
            if exc.response['Error']['Code'] not in ('404', '403', 'NoSuchKey'):
                raise
            parts.append('Evidence unavailable')
        else:
            url = s3.generate_presigned_url('get_object',
                Params={'Bucket': os.environ['EVIDENCE_BUCKET'], 'Key': item['evidenceKey']},
                ExpiresIn=86400)
            parts.append('Evidence: ' + url)
    else:
        parts.append('Evidence unavailable')
    return '\n'.join(parts)


def _sos(event, table, trip_id, now):
    body = _user_body(event)
    item = _update(table, trip_id, body['userId'],
                   'SET #status = :sos, triggeredAt = :now', {':sos': 'SOS_TRIGGERED', ':now': now})
    try:
        boto3.client('sns').publish(TopicArn=os.environ['ALERTS_TOPIC_ARN'],
                                   Subject='SafeStep SOS', Message=_alert_message(item))
    except (ClientError, BotoCoreError):
        LOG.exception('Alert publish failed after SOS transition for trip %s', trip_id)
        raise ApiError(503, 'DEPENDENCY_UNAVAILABLE', 'SOS recorded, but alert publication could not be confirmed')
    return 200, {'trip': item, 'serverTime': now, 'notificationStatus': 'PUBLISHED'}


def _cursor_decode(value, user_id):
    try:
        if len(value) > 4096 or not value or not all(c.isalnum() or c in '-_' for c in value):
            _bad('Invalid cursor')
        raw = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
        data = json.loads(raw)
        if set(data) != {'tripId', 'userId', 'createdAt'} or data['userId'] != user_id:
            _bad('Invalid cursor')
        data['tripId'] = _uuid(data['tripId'], 'cursor tripId')
        if isinstance(data['createdAt'], bool) or not isinstance(data['createdAt'], int) or data['createdAt'] < 0:
            _bad('Invalid cursor')
        return data
    except (ValueError, UnicodeError, binascii.Error, TypeError, KeyError):
        _bad('Invalid cursor')


def _list(event, table, now):
    query = event.get('queryStringParameters') or {}
    if not isinstance(query, dict) or set(query) - {'userId', 'limit', 'cursor'} or 'userId' not in query:
        _bad('userId is required; unknown query parameter')
    user_id = _uuid(query['userId'], 'userId')
    raw_limit = query.get('limit', '20')
    if not isinstance(raw_limit, str) or not raw_limit.isascii() or not raw_limit.isdecimal():
        _bad('limit must be an integer from 1 to 100')
    limit = int(raw_limit)
    if not 1 <= limit <= 100:
        _bad('limit must be an integer from 1 to 100')
    args = {'IndexName': 'userId-createdAt-index', 'KeyConditionExpression': Key('userId').eq(user_id),
            'ScanIndexForward': False, 'Limit': limit}
    if 'cursor' in query:
        args['ExclusiveStartKey'] = _cursor_decode(query['cursor'], user_id)
    result = table.query(**args)
    last = result.get('LastEvaluatedKey')
    cursor = base64.urlsafe_b64encode(json.dumps(_native(last), separators=(',', ':')).encode()).decode().rstrip('=') if last else None
    return 200, {'trips': result.get('Items', []), 'nextCursor': cursor, 'serverTime': now}


def handler(event, context):
    request_id = getattr(context, 'aws_request_id', 'unknown')
    try:
        if not isinstance(event, dict):
            _bad('Invalid request')
        method = event.get('requestContext', {}).get('http', {}).get('method')
        path = event.get('rawPath')
        route = event.get('routeKey')
        now = int(time.time())
        table = _table()
        if method == 'POST' and route == 'POST /trips' and path == '/trips':
            status, data = _create(event, table, now)
        elif method == 'GET' and route == 'GET /trips' and path == '/trips':
            status, data = _list(event, table, now)
        elif method == 'POST' and route in {'POST /trips/{id}/heartbeat', 'POST /trips/{id}/upload-url', 'POST /trips/{id}/safe', 'POST /trips/{id}/sos'}:
            suffix = route.split('/')[-1]
            if not isinstance(path, str) or not path.startswith('/trips/') or not path.endswith('/' + suffix):
                _bad('Invalid trip path')
            trip_id = _uuid((event.get('pathParameters') or {}).get('id'), 'id')
            if path != f'/trips/{trip_id}/{suffix}':
                _bad('Invalid trip path')
            actions = {'heartbeat': _heartbeat, 'upload-url': _upload_url, 'safe': _safe, 'sos': _sos}
            status, data = actions[suffix](event, table, trip_id, now)
        else:
            raise ApiError(404, 'NOT_FOUND', 'Route not found')
        return _response(status, data, request_id)
    except ApiError as exc:
        return _error(exc, request_id)
    except (ClientError, BotoCoreError):
        LOG.exception('AWS dependency failure for request %s', request_id)
        return _error(ApiError(503, 'DEPENDENCY_UNAVAILABLE', 'AWS dependency unavailable'), request_id)
    except Exception:
        LOG.exception('Unexpected API failure for request %s', request_id)
        return _error(ApiError(500, 'INTERNAL_ERROR', 'Internal server error'), request_id)
