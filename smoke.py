"""Fixed synthetic handoff only. No external model or secret."""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

REPO_ID = 1495468326
OWNER_ID = 81391189
BOT_ID = 41898282
URL = 'https://api.github.com/repos/miixtom/agent-lab/issues/1/comments'
CLAIM = re.compile(r'^LAB_CLAIM LAB-0001 ([1-9][0-9]*)$')
RESULT = re.compile(r'^LAB_RESULT LAB-0001 MOCK_OK\nRun: [0-9]+\nRevision: [0-9a-f]{40}$')

class Denied(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Denied('REDIRECT')


def require(condition):
    if not condition:
        raise Denied('DENIED')


def admit(e, attempt, stopped):
    r, i, c, s = (e[k] for k in ('repository', 'issue', 'comment', 'sender'))
    require(not stopped and attempt == '1' and e.get('action') == 'created')
    require(r['id'] == REPO_ID and r['private'] is False and r['owner']['id'] == OWNER_ID)
    require(i['number'] == 1 and i['title'] == 'Lab control - synthetic-only pilot' and i['state'] == 'open' and i['user']['id'] == OWNER_ID and not i.get('pull_request'))
    require(s['id'] == c['user']['id'] == OWNER_ID and s['type'] == c['user']['type'] == 'User' and c['author_association'] == 'OWNER')
    require(c['body'] == '/lab LAB-0001' and type(c['id']) is int and c['id'] > 0)
    return c['id']


def ledger(comments):
    claims, results = [], []
    for c in comments:
        if c.get('user', {}).get('id') != BOT_ID or c.get('user', {}).get('type') != 'Bot':
            continue
        body = c.get('body', '')
        if CLAIM.fullmatch(body): claims.append(body)
        if RESULT.fullmatch(body): results.append(body)
    require(len(claims) <= 1 and len(results) <= len(claims))
    return claims, results


def request(url, body=None):
    require(url == URL or url in [f'{URL}?per_page=100&page={n}' for n in range(1,4)])
    headers = {'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Accept': 'application/vnd.github+json', 'User-Agent': 'synthetic-lab-smoke', 'X-GitHub-Api-Version': '2022-11-28'}
    data = None
    if body is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps({'body':body}).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as resp:
        raw = resp.read(1_000_001)
    require(len(raw) <= 1_000_000)
    return json.loads(raw)


def read_ledger():
    comments = []
    for page in range(1,4):
        rows = request(f'{URL}?per_page=100&page={page}')
        require(isinstance(rows,list))
        comments.extend(rows)
        if len(rows) < 100: return ledger(comments)
    raise Denied('LEDGER_LIMIT')


def publish(body):
    c = request(URL, body)
    require(c.get('user',{}).get('id') == BOT_ID and c.get('user',{}).get('type') == 'Bot' and c.get('body') == body)


def main(mode):
    require(os.environ['GITHUB_EVENT_NAME'] == 'issue_comment')
    event_id = admit(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_bytes()),os.environ['GITHUB_RUN_ATTEMPT'],os.getenv('LAB_STOP') == '1')
    marker = f'LAB_CLAIM LAB-0001 {event_id}'
    if mode == 'claim':
        require(read_ledger() == ([], []))
        publish(marker)
    elif mode == 'work':
        require('GH_TOKEN' not in os.environ)
        require(len(set([1,1,2])) == 2)
        with open(os.environ['GITHUB_OUTPUT'],'a') as f: f.write('result=MOCK_OK\n')
    elif mode == 'publish':
        require(os.environ.get('LAB_RESULT') == 'MOCK_OK' and read_ledger() == ([marker], []))
        run, sha = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_SHA']
        require(run.isdigit() and re.fullmatch(r'[0-9a-f]{40}',sha))
        publish(f'LAB_RESULT LAB-0001 MOCK_OK\nRun: {run}\nRevision: {sha}')
    else: raise Denied('MODE')

if __name__ == '__main__':
    try: main(sys.argv[1])
    except Exception:
        print('SMOKE_DENIED_OR_FAILED')
        sys.exit(1)
