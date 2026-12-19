"""Manage only the active macOS network service, preserving prior settings."""
import re
import subprocess


def run(*args):
    return subprocess.check_output(args, text=True, timeout=5, stderr=subprocess.STDOUT)


def service():
    state = subprocess.check_output(['/usr/sbin/scutil'], input='show State:/Network/Global/IPv4\n', text=True, timeout=3)
    iface = re.search(r'PrimaryInterface : (\S+)', state)
    if iface:
        lines = run('/usr/sbin/networksetup', '-listnetworkserviceorder').splitlines()
        for i, line in enumerate(lines):
            if 'Device: '+iface[1]+')' in line and i:
                return re.sub(r'^\(\d+\) ', '', lines[i-1])
    raise ValueError('找不到当前网络服务')


def setup(*args):
    out = run('/usr/sbin/networksetup', *args)
    if 'Error' in out:
        raise ValueError('系统代理设置失败')
    return out


def read(name):
    result = {}
    for kind in ('webproxy','securewebproxy','socksfirewallproxy'):
        fields = dict(line.split(': ',1) for line in setup('-get'+kind, name).splitlines() if ': ' in line)
        result[kind] = [fields['Enabled']=='Yes', fields.get('Server',''), fields.get('Port','0'),
                        fields.get('Authenticated Proxy Enabled','0')!='0']
    return result


def active(port):
    cfg = run('/usr/sbin/scutil','--proxy')
    return all(all(re.search(r'(?m)^\s*'+key+suffix+r' : '+re.escape(value)+r'\s*$', cfg)
                   for suffix,value in [('Enable','1'),('Proxy','127.0.0.1'),('Port',str(port))])
               for key in ('HTTP','HTTPS','SOCKS'))


def apply(name, settings):
    for kind,(enabled,host,port,_) in settings.items():
        if host and port != '0':
            setup('-set'+kind, name, host, port)
        setup('-set'+kind+'state', name, 'on' if enabled else 'off')


def toggle(state, enabled, port):
    saved = state.get('proxy_backup')
    name = saved['name'] if saved else service()
    original = read(name)
    if any(row[3] for row in original.values()):
        raise ValueError('已有带身份认证的系统代理，请先手动处理')
    target = {k:[True,'127.0.0.1',str(port),False] for k in original}
    if enabled and saved and service()!=name:
        raise ValueError('网络已切换，请先恢复之前的网络设置')
    if not enabled and any(v[0] and v != target[k] for k,v in original.items()):
        raise ValueError('系统代理已由其他程序修改，已保留现状')
    try:
        apply(name, target if enabled else saved['settings'] if saved else
              {k:[False,*v[1:]] for k,v in original.items()})
    except Exception:
        apply(name, original)
        raise
    if enabled:
        state.setdefault('proxy_backup', dict(name=name, settings=original))
    else:
        state.pop('proxy_backup',None)
