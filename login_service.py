"""Register a per-user login service without elevation or embedding secrets."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys


def unit_arg(value):
    if any(c in value for c in '\r\n\0'):
        raise ValueError('Invalid service argument')
    return '"' + value.replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$') + '"'


def register(args, remove=False):
    home = Path.home()
    python = Path(sys.executable)
    command = [str(python), '-m', 'mihomo_web', *args]
    if sys.platform == 'darwin':
        label = 'local.mihomo-web.portable'
        file = home/'Library/LaunchAgents'/(label+'.plist')
        domain = f'gui/{os.getuid()}'
        subprocess.run(['launchctl','bootout',domain+'/'+label],stderr=subprocess.DEVNULL)
        if remove:
            file.unlink(missing_ok=True)
            return
        file.parent.mkdir(exist_ok=True,parents=True)
        file.write_bytes(plistlib.dumps(dict(Label=label,ProgramArguments=command,RunAtLoad=True,
                         KeepAlive=True,ThrottleInterval=15,StandardErrorPath=str(home/'Library/Logs/mihomo-web.log'))))
        subprocess.run(['launchctl','bootstrap',domain,str(file)],check=True)
    elif sys.platform == 'win32':
        exe = python.with_name('pythonw.exe')
        script = "$p=Join-Path ([Environment]::GetFolderPath('Startup')) 'Mihomo Web.lnk';"
        if remove:
            script += "Remove-Item -LiteralPath $p -ErrorAction SilentlyContinue"
        else:
            if not exe.is_file():
                raise SystemExit('pythonw.exe is required for background startup')
            script += ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
                       "$s.TargetPath=$env:MW_EXE;$s.Arguments=$env:MW_ARGS;$s.Save()")
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],check=True,
                       env=dict(os.environ,MW_EXE=str(exe),MW_ARGS=subprocess.list2cmdline(command[1:])))
    elif sys.platform == 'linux':
        file = home/'.config/systemd/user/mihomo-web.service'
        def ctl(*parts):
            subprocess.run(['systemctl','--user',*parts],check=True)
        if remove:
            if file.exists():
                ctl('disable','--now',file.name)
                file.unlink()
                ctl('daemon-reload')
            return
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text('[Unit]\nDescription=Mihomo Web\n[Service]\nExecStart='+
                        ' '.join(map(unit_arg,command))+
                        '\nRestart=on-failure\nRestartSec=10\n[Install]\nWantedBy=default.target\n')
        ctl('daemon-reload')
        ctl('enable',file.name)
        ctl('restart',file.name)
    else:
        raise SystemExit('Unsupported login service platform')
