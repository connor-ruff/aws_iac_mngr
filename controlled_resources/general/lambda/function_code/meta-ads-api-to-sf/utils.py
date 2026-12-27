import datetime
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import boto3

from meta_fields import (
    AD_FIELDS,
    ADSET_FIELDS,
    CAMPAIGN_FIELDS,
    EFFECTIVE_STATUSES,
    INSIGHTS_FIELDS,
)

API_VERSION = 'v27.0'
BASE_URL = f'https://graph.facebook.com/{API_VERSION}'
AD_ACCOUNT = 'act_10203620036479705'
SECRET_NAME = 'meta-jr-author-ads-api-token'  # JSON secret: {"access_token": "..."}
BUCKET_NAME = 'connors-misc-blob-for-blobs'
S3_PREFIX = 'books/meta'

# The pull runs in an async self-invocation (see lambda_handler.py), so it is not bound by API Gateway's 29s
# cutoff; it only needs to finish before the lambda's own timeout. Leave this much headroom to write to S3.
S3_WRITE_HEADROOM_SECONDS = 20

# Kept here rather than in the generated meta_fields.py: a chosen subset of AdCreative fields, enough to describe the
# ad and find where it links to. Without naming them, the `creative` field on an ad is only its ID.
CREATIVE_FIELDS = [
    'id', 'name', 'title', 'body', 'status', 'object_type', 'call_to_action_type',
    'link_url', 'object_url', 'link_destination_display_url', 'template_url',
    'object_story_spec', 'asset_feed_spec', 'object_story_id', 'effective_object_story_id',
    'instagram_permalink_url', 'image_url', 'thumbnail_url', 'video_id',
]

# Fields in the SDK's menus that the API rejects for this app/token, without naming the field in the error
# (so the retry logic in fetch_pages can't discover them). Found by probing the live API on 2026-12-12.
# Fields the API *does* name in its error are dropped automatically at run time, so this list only needs
# the "(#3) App must be on whitelist" / "(#3) ... capability" / "(#10)" style failures.
EXCLUDED_FIELDS = {
    'campaigns': set(),
    'adsets': {'special_ad_categories', 'full_funnel_exploration_mode'},
    'ads': {'special_ad_categories', 'placement'},
    'creatives': set(),
    # configurable_* need a customization_name filter on the request; the rest were removed after API v19.0
    'insights': {
        'age_targeting', 'gender_targeting', 'labels', 'location',
        'estimated_ad_recall_rate_lower_bound', 'estimated_ad_recall_rate_upper_bound',
        'estimated_ad_recallers_lower_bound', 'estimated_ad_recallers_upper_bound',
        # always fail with "(#2) Service temporarily unavailable" for this account (found by bisecting 2026-12-12)
        'opportunity_score_l4', 'total_card_view',
        # adset_start/adset_end break reading back an async report ("nonexisting summary field"); they are on the adsets dump
        'adset_start', 'adset_end',
    },
}
# total_postbacks* must be queried on their own (API error: "should not be queried with other field values")
EXCLUDED_FIELD_PREFIXES = {'insights': ('configurable_', 'total_postbacks')}

FIELD_MENUS = {
    'campaigns': CAMPAIGN_FIELDS,
    'adsets': ADSET_FIELDS,
    'ads': AD_FIELDS,
    'creatives': CREATIVE_FIELDS,
    'insights': INSIGHTS_FIELDS,
}

# Meta error codes for throttling (app/user/ad-account level)
RATE_LIMIT_CODES = {4, 17, 32, 613, 80000, 80004}


class MetaApiError(Exception):
    def __init__(self, path, status, error):
        self.path = path
        self.status = status
        self.code = error.get('code')
        self.message = error.get('message', '')
        super().__init__(f'{path}: HTTP {status}, code {self.code}: {self.message}')


def get_access_token():
    client = boto3.client('secretsmanager', region_name='us-east-2')
    secret_string = client.get_secret_value(SecretId=SECRET_NAME)['SecretString']
    try:
        return json.loads(secret_string)['access_token']
    except (json.JSONDecodeError, KeyError):
        return secret_string


def usable_fields(object_name):
    excluded = EXCLUDED_FIELDS[object_name]
    prefixes = EXCLUDED_FIELD_PREFIXES.get(object_name, ())
    return [f for f in FIELD_MENUS[object_name] if f not in excluded and not f.startswith(prefixes)]


def call_graph(token, path, params, timeout, method='GET'):
    """One Graph API call. The token is sent as a param (query string for GET, form body for POST) and the
    URL is never logged."""
    params = {**params, 'access_token': token}
    if method == 'POST':
        req = urllib.request.Request(f'{BASE_URL}/{path}', data=urllib.parse.urlencode(params).encode(),
                                     headers={'Accept': 'application/json'}, method='POST')
    else:
        req = urllib.request.Request(f'{BASE_URL}/{path}?' + urllib.parse.urlencode(params),
                                     headers={'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read()).get('error', {})
        except Exception:
            error = {}
        raise MetaApiError(path, e.code, error)


def rejected_fields(message, fields):
    """Fields the API named as invalid in an error message, limited to the ones we actually requested."""
    named = re.findall(r'nonexisting (?:summary )?field \((\w+)\)', message)
    named += re.findall(r'(\w+) should not be queried with other field values', message)
    m = re.search(r'(?:\(#\d+\) )?(.+?) (?:is|are) not valid for fields param', message)
    if m:
        named += [x.strip() for x in m.group(1).split(',')]
    return [f for f in named if f in fields]


def fetch_pages(token, path, fields, params, deadline, limit=100):
    """Follow cursor pagination and return the list of raw response pages (with `paging` removed).

    Self-correcting: fields the API rejects by name are dropped and the request retried, and the page
    size is halved if Meta says the request asks for too much data. Returns (pages, dropped_fields).
    """
    fields = list(fields) if fields is not None else None
    dropped = []
    pages = []
    after = None
    while True:
        remaining = deadline - time.time()
        if remaining <= 1:
            raise TimeoutError(f'Time budget exhausted after {len(pages)} pages of {path}')
        page_params = {**params, 'limit': limit}
        if fields is not None:
            page_params['fields'] = ','.join(fields)
        if after:
            page_params['after'] = after
        try:
            resp = call_graph(token, path, page_params, timeout=remaining)
        except MetaApiError as e:
            bad = rejected_fields(e.message, fields or [])
            if bad:
                print(f'Dropping fields rejected by the API for {path}: {bad}')
                dropped += bad
                fields = [f for f in fields if f not in bad]
                continue
            if 'reduce the amount of data' in e.message.lower() and limit > 10:
                limit //= 2
                print(f'Request too large for {path}; retrying with limit={limit}')
                continue
            if e.code in RATE_LIMIT_CODES or 'request limit reached' in e.message.lower():
                if deadline - time.time() > 8:
                    print(f'Rate limited on {path}; waiting 5s')
                    time.sleep(5)
                    continue
            print('Error calling', path, e)
            raise
        paging = resp.pop('paging', {})  # paging.next embeds the access token, so never store it
        pages.append(resp)
        after = paging.get('cursors', {}).get('after')
        if not paging.get('next') or not after:
            return pages, dropped


def fetch_insights_async(token, fields, params, deadline):
    """Insights with the full field menu are too heavy for the synchronous endpoint ("reduce the amount of data"),
    so run them as an async report job: POST the job, poll it, then page through the finished report."""
    fields = list(fields)
    dropped = []
    path = f'{AD_ACCOUNT}/insights'
    while True:  # create the job, dropping any field the API names as invalid
        try:
            job = call_graph(token, path, {**params, 'fields': ','.join(fields)}, max(deadline - time.time(), 1), method='POST')
            break
        except MetaApiError as e:
            bad = rejected_fields(e.message, fields)
            if not bad:
                raise
            print(f'Dropping fields rejected by the API for {path}: {bad}')
            dropped += bad
            fields = [f for f in fields if f not in bad]
    report_id = job['report_run_id']
    print(f'Started insights report job {report_id}')
    while True:
        status = call_graph(token, report_id, {'fields': 'async_status,async_percent_completion'}, max(deadline - time.time(), 1))
        if status['async_status'] == 'Job Completed':
            break
        if status['async_status'] in ('Job Failed', 'Job Skipped'):
            raise RuntimeError(f'Insights report job {report_id} ended with status {status["async_status"]}')
        if time.time() > deadline:
            raise TimeoutError(f'Insights report job {report_id} still {status["async_status"]} ({status.get("async_percent_completion")}%) at the deadline')
        time.sleep(3)
    # No `fields` on the read: it returns exactly the fields the job was created with (Meta silently drops a few).
    pages, _ = fetch_pages(token, f'{report_id}/insights', None, {}, deadline)
    return pages, dropped


def drop_file_in_s3(data, file_key):
    s3_client = boto3.client('s3')
    s3_client.put_object(
        Body=json.dumps(data),
        Bucket=BUCKET_NAME,
        Key=file_key,
        ContentType='application/json',
    )
    print(f'File dropped in S3 at s3://{BUCKET_NAME}/{file_key}')


def run_timestamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def parse_inputs(mode, input_fields):
    """Validate/normalize the optional input fields for a mode. Raises ValueError on bad input."""
    if mode != 'insights':
        return {}
    since, until, level = (list(input_fields) + [None] * 3)[:3]
    level = level or 'ad'
    if level not in ('account', 'campaign', 'adset', 'ad'):
        raise ValueError(f'Invalid insights level: {level}')
    today = datetime.datetime.now(datetime.timezone.utc).date()
    until = until or today.isoformat()
    since = since or (today - datetime.timedelta(days=30)).isoformat()
    for d in (since, until):
        datetime.date.fromisoformat(d)  # raises ValueError on a bad date
    return {'since': since, 'until': until, 'level': level}


def file_stem(mode, inputs, run_ts):
    if mode == 'insights':
        return f"insights_{inputs['level']}_{inputs['since']}_{inputs['until']}_{run_ts}"
    return f'{mode}_{run_ts}'


def pull(mode, inputs, deadline):
    """Run the API pull for a mode. Returns (pages, dropped_fields)."""
    token = get_access_token()
    if mode == 'insights':
        return fetch_insights_async(
            token,
            usable_fields('insights'),
            {
                'level': inputs['level'],
                'time_increment': 1,
                'time_range': json.dumps({'since': inputs['since'], 'until': inputs['until']}),
            },
            deadline,
        )
    if mode == 'creatives':
        # the account's creative library; it takes no effective_status filter
        return fetch_pages(token, f'{AD_ACCOUNT}/adcreatives', usable_fields(mode), {}, deadline)
    # campaigns / adsets / ads: full snapshot of every status, including archived and deleted
    return fetch_pages(
        token,
        f'{AD_ACCOUNT}/{mode}',
        usable_fields(mode),
        {'filtering': json.dumps([{'field': 'effective_status', 'operator': 'IN', 'value': EFFECTIVE_STATUSES}])},
        deadline,
    )


def run_folder(mode, run_ts):
    return f'{S3_PREFIX}/{mode}/{run_ts}'


def manifest_key(mode, inputs):
    """Fixed per mode (and per level for insights), so each run overwrites the last and readers know the path up front."""
    name = f"manifest_{inputs['level']}.json" if mode == 'insights' else 'manifest.json'
    return f'{S3_PREFIX}/{mode}/{name}'


def new_manifest(mode, inputs, run_ts, status):
    return {
        'status': status, 'run_id': run_ts, 'mode': mode, 'inputs': inputs, 'api_version': API_VERSION,
        'files': [], 'row_count': 0, 'dropped_fields': [],
    }


def write_manifest(manifest):
    drop_file_in_s3(manifest, manifest_key(manifest['mode'], manifest['inputs']))


def run_job(mode, inputs, run_ts, seconds_available):
    """The async worker: pull everything, upload all pages to the run's folder, then write the manifest LAST.

    All-or-nothing: pages are uploaded only after the whole pull succeeded. The manifest (IN_PROGRESS since the
    request was accepted) is then overwritten with SUCCESS or FAILED, so a poller waits for it to leave IN_PROGRESS.
    """
    stem = file_stem(mode, inputs, run_ts)
    manifest = new_manifest(mode, inputs, run_ts, 'FAILED')
    try:
        deadline = time.time() + seconds_available - S3_WRITE_HEADROOM_SECONDS
        pages, dropped = pull(mode, inputs, deadline)
        rows = sum(len(p.get('data', [])) for p in pages)
        print(f'{stem}: {rows} rows in {len(pages)} pages; dropped fields: {dropped}')
        keys = []
        for n, page in enumerate(pages, start=1):
            key = f'{run_folder(mode, run_ts)}/{stem}_p{n:03d}.json'
            drop_file_in_s3(page.get('data', []), key)  # bare array of row objects, so Snowflake can STRIP_OUTER_ARRAY
            keys.append(key)
        manifest.update(status='SUCCESS', files=keys, row_count=rows, dropped_fields=dropped)
    except Exception as e:
        print('Pull failed:', repr(e))
        manifest['error'] = str(e)
    write_manifest(manifest)
    return manifest
