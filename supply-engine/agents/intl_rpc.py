"""Call an intl_agent_* function in Commercial Flow with the run token.

python3 intl_rpc.py <function> <payload.json | -> [out.json]

Uses the same funnel key and header-file pattern as product-funnel/poc/auto_filter.py:
the key is read from ~/.fedshi/data/users/me/funnel.json (or SOURCING_TOKEN) and never printed or put on a command line.
The payload is the function's named arguments, e.g. {"_lane": "car:air", "_agent": "scout-car-air", "_rows": [...]}.
"""
import json
import os
import subprocess
import sys
import tempfile

SUPABASE = 'https://rndbaaladvmgpbsecxba.supabase.co/rest/v1/rpc/'
PUBLISHABLE_KEY = 'sb_publishable_LIxScKDbumZJE62PSvVC9A_LMl6Txut'  # public key, safe to keep in the repo
KEY_FILE = os.path.expanduser('~/.fedshi/data/users/me/funnel.json')


def funnel_key():
    if os.environ.get('SOURCING_TOKEN'):
        return os.environ['SOURCING_TOKEN']
    try:
        return json.load(open(KEY_FILE)).get('token', '')
    except (FileNotFoundError, ValueError):
        return ''


def rpc(name, payload):
    if not name.startswith('intl_agent_'):
        sys.exit('only intl_agent_* functions are open to agents')
    token = funnel_key()
    if not token:
        sys.exit(f'{name}: no funnel key in {KEY_FILE}: ask Ahmed for a new run token')
    tmp = tempfile.mkdtemp()
    body, hdr = os.path.join(tmp, 'body.json'), os.path.join(tmp, '.header')
    json.dump(payload, open(body, 'w'), ensure_ascii=False)
    fd = os.open(hdr, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(f'X-Sourcing-Token: {token}\n')
    try:
        out = subprocess.run(['curl', '-s', '-S', '-f', '-m', '120', '-X', 'POST', SUPABASE + name,
                              '-H', f'apikey: {PUBLISHABLE_KEY}', '-H', 'Content-Type: application/json',
                              '-H', f'@{hdr}', '--data-binary', f'@{body}'], capture_output=True, text=True)
    finally:
        os.remove(hdr)
        os.remove(body)
        os.rmdir(tmp)
    if out.returncode:
        sys.exit(f'{name} failed: {out.stderr.strip()} (the run token may have expired)')
    return json.loads(out.stdout) if out.stdout.strip() else None


if __name__ == '__main__':
    fn, src = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else '{}'
    payload = json.load(sys.stdin) if src == '-' else (json.load(open(src)) if src.endswith('.json') else json.loads(src))
    res = rpc(fn, payload)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if len(sys.argv) > 3:
        open(sys.argv[3], 'w', encoding='utf-8').write(text)
    else:
        print(text)
