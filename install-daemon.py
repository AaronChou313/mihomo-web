"""Install or upgrade the macOS system service from a trusted checkout."""
import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import time
from pathlib import Path


def launch(*args):
    subprocess.run(['/bin/launchctl', *args], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', default='local.mihomo-web.daemon')
    parser.add_argument('--directory', default='MihomoWeb')
    parser.add_argument('--binary', type=Path)
    parser.add_argument('--exclude', default='')
    parser.add_argument('--lan', default='')
    opts = parser.parse_args()
    if os.geteuid() or not int(os.environ.get('SUDO_UID', 0)):
        parser.error('Run with sudo from the desktop account')
    for name in (opts.label, opts.directory):
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]+', name):
            parser.error('Invalid installation name')
    os.umask(0o077)
    dest = Path('/Library/Application Support') / opts.directory
    plist = Path('/Library/LaunchDaemons') / (opts.label + '.plist')
    sock = Path('/var/run/mihomo-web.sock')
    dest.mkdir(mode=0o700, exist_ok=True)
    if dest.is_symlink() or dest.stat().st_uid or dest.stat().st_mode & 0o022:
        parser.error('Unsafe installation directory')
    args = ['/usr/bin/python3', '-I', str(dest/'daemon.py'), '--home', str(dest/'engine'),
            '--binary', str(dest/'mihomo'), '--socket', str(sock), '--uid', os.environ['SUDO_UID'], '--system-tun']
    old = plistlib.loads(plist.read_bytes()) if plist.exists() else None
    if old and old['ProgramArguments'][:3] != args[:3]:
        parser.error('Existing job belongs to a different installation')
    if not old and any(dest.iterdir()):
        parser.error('Use an empty installation directory')
    if not opts.binary and not (dest/'mihomo').is_file():
        parser.error('First install requires --binary')
    env = dict(MIHOMO_WEB_EXCLUDES=opts.exclude, MIHOMO_WEB_LAN=opts.lan)
    job = dict(Label=opts.label, ProgramArguments=args, EnvironmentVariables=env,
               RunAtLoad=True, KeepAlive=True, StandardErrorPath=str(dest/'runner.log'))
    backup = dest / ('backup-' + str(time.time_ns()))
    backup.mkdir()
    files = {dest/n: Path(__file__).with_name(n) for n in ('daemon.py','system_proxy.py')}
    if opts.binary:
        files[dest/'mihomo'] = opts.binary
    targets = [*files, plist]
    for path in targets:
        if path.exists():
            shutil.copy2(path, backup/path.name)
    stopped = started = False
    try:
        for path, source in files.items():
            tmp = dest/(path.name+'.new')
            shutil.copyfile(source, tmp)
            tmp.chmod(0o700 if path.name == 'mihomo' else 0o600)
            tmp.replace(path)
        subprocess.run(args+['--validate-only'], env=dict(os.environ, **env), check=True)
        if old:
            launch('bootout', 'system/'+opts.label)
            stopped = True
            prev = old['ProgramArguments']
            previous = Path(prev[prev.index('--socket')+1])
            for _ in range(60):
                if not previous.exists():
                    break
                time.sleep(.25)
            if previous.exists():
                raise RuntimeError('Previous daemon did not stop')
        plist.write_bytes(plistlib.dumps(job))
        plist.chmod(0o644)
        launch('bootstrap', 'system', str(plist))
        started = True
        for _ in range(80):
            if sock.exists():
                break
            time.sleep(.25)
        state = json.loads(subprocess.check_output(['/usr/bin/curl','--noproxy','*','-fsS','-m','5',
                           '--unix-socket',str(sock),'http://localhost/engine/state']))
        if state['enabled'] and not state['ready']:
            raise RuntimeError('Core failed to start')
        print('Daemon ready')
    except BaseException:
        if started:
            launch('bootout','system/'+opts.label)
            time.sleep(2)
        for path in targets:
            if (backup/path.name).exists():
                shutil.copy2(backup/path.name, path)
            else:
                path.unlink(missing_ok=True)
        if stopped:
            launch('bootstrap','system',str(plist))
        if not old:
            dest.rename(dest.with_name(dest.name+'.failed-'+str(time.time_ns())))
        raise


if __name__ == '__main__':
    main()
