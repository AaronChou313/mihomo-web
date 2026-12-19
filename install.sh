#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
[[ -x .venv/bin/python ]] || uv venv --python '>=3.11' .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python - <<'PY'
import os, plistlib, re, subprocess, sys, time
from pathlib import Path
import server

label = os.getenv('MIHOMO_WEB_LABEL','local.mihomo-web')
assert re.fullmatch(r'[A-Za-z0-9.-]+',label)
domain = 'gui/'+str(os.getuid())
plist = Path.home()/'Library/LaunchAgents'/(label+'.plist')
plist.parent.mkdir(parents=True,exist_ok=True)
log = Path.home()/'Library/Logs'/(label+'.log')
log.parent.mkdir(parents=True,exist_ok=True)
env = {k:os.environ[k] for name in 'HOSTS HOST PORT GATEWAY LAN_HOST STATE SOCKET PRIVATE_DOMAINS'.split()
       if (k:='MIHOMO_WEB_'+name) in os.environ}
job = dict(Label=label,ProgramArguments=[sys.executable,str(Path.cwd()/'server.py')],
           WorkingDirectory=str(Path.cwd()),EnvironmentVariables=env,RunAtLoad=True,
           KeepAlive=True,ThrottleInterval=5,StandardErrorPath=str(log),StandardOutPath=str(log))
old = plist.read_bytes() if plist.exists() else None
def stop():
    subprocess.run(['launchctl','bootout',domain+'/'+label],stderr=subprocess.DEVNULL)
def start(data):
    plist.write_bytes(data)
    for _ in range(10):
        if subprocess.run(['launchctl','bootstrap',domain,str(plist)]).returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError('bootstrap failed')
stop()
try:
    start(plistlib.dumps(job))
    subprocess.run(['curl','--retry','12','--retry-connrefused','--retry-delay','1','-fs',
                    '--noproxy','*',f'http://127.0.0.1:{server.PORT}/api/telemetry','-o','/dev/null'],check=True)
except BaseException:
    stop()
    if old:
        start(old)
    else:
        plist.unlink(missing_ok=True)
    raise
print('Web service ready',label)
PY
