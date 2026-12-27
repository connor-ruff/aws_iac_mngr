import json
import boto3
from utils import *

# Triggered from a Snowflake external function (via API Gateway, which cuts off at 29s). The Meta pulls take longer
# than that (ads ~25s, full-field insights much more), so the handler works in two steps:
#   1. External-function invocation: validate the request, write the manifest with status IN_PROGRESS, re-invoke
#      THIS lambda asynchronously, and return {status: STARTED, run_id, manifest_key} to Snowflake immediately.
#   2. Async worker invocation (event has "async_worker"): do the pull, upload the raw JSON pages to
#      s3://<bucket>/books/meta/<mode>/<run_id>/ (each file is a bare JSON array of row objects), and overwrite
#      the manifest last (status SUCCESS or FAILED).
# The manifest is books/meta/<mode>/manifest.json (manifest_<level>.json for insights).
#
# Modes (first argument of the external function):
#   campaigns / adsets / ads : no inputs (full snapshot of every status)
#   creatives                : no inputs (the ad account's creative library)
#   insights                 : input_field_1 = since (YYYY-MM-DD), input_field_2 = until (YYYY-MM-DD),
#                              input_field_3 = level (account|campaign|adset|ad). All optional:
#                              defaults are the last 30 days at ad level.
MODES = ('campaigns', 'adsets', 'ads', 'creatives', 'insights')


def lambda_handler(event, context):

    if event.get('async_worker'):
        manifest = run_job(
            event['mode'], event['inputs'], event['run_ts'],
            seconds_available=context.get_remaining_time_in_millis() / 1000,
        )
        return {'status': manifest['status'], 'row_count': manifest['row_count']}

    # Snowflake external function body: {"data": [[row_number, arg1, arg2, ...]]}
    payload = json.loads(event["body"])["data"][0]
    mode = payload[1]
    input_fields = payload[2:7]

    try:
        if mode not in MODES:
            raise ValueError(f'Unknown mode: {mode}')
        inputs = parse_inputs(mode, input_fields)
        run_ts = run_timestamp()
        # Written before returning, so a caller never reads the previous run's manifest
        write_manifest(new_manifest(mode, inputs, run_ts, 'IN_PROGRESS'))
        try:
            boto3.client('lambda').invoke(
                FunctionName=context.function_name,
                InvocationType='Event',
                Payload=json.dumps({'async_worker': True, 'mode': mode, 'inputs': inputs, 'run_ts': run_ts}),
            )
        except Exception as e:
            write_manifest({**new_manifest(mode, inputs, run_ts, 'FAILED'), 'error': str(e)})
            raise
        result = {'status': 'STARTED', 'run_id': run_ts, 'manifest_key': manifest_key(mode, inputs)}
        print(f'Started async {mode} pull: {file_stem(mode, inputs, run_ts)}')
    except Exception as e:
        print('Refresh failed:', repr(e))
        return {
            "statusCode": 500,
            "body": json.dumps({"error": str(e)})
        }

    return {
        "statusCode": 200,
        "body": json.dumps({
            "data": [
               [0, result]
            ]
        })
    }
