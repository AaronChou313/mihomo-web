"""User-level service. Keep system launchd installations on the socket backend."""
import argparse
import asyncio
import os
from pathlib import Path
import shutil

import httpx
from fastapi import HTTPException

engine = None
controller = None
headers = {}
mixed_port = 7890


def main():
    global engine, controller, mixed_port
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--binary', help='Path to a trusted Mihomo executable')
    group.add_argument('--attach', type=int, metavar='PORT', help='Connect to an existing loopback controller')
    p.add_argument('--secret-file', type=Path)
    p.add_argument('--port', type=int, default=9787)
    p.add_argument('--mixed-port', type=int, default=7890)
    p.add_argument('--controller-port', type=int, default=19090)
    p.add_argument('--state', type=Path, default=Path.home()/'.config/mihomo-web/portable')
    login = p.add_mutually_exclusive_group()
    login.add_argument('--install-login', action='store_true', help='Register a per-user login service')
    login.add_argument('--remove-login', action='store_true', help='Remove the per-user login service')
    args = p.parse_args()
    if args.install_login or args.remove_login:
        if not __package__:
            p.error('Install the package first, then use mihomo-web --install-login')
        from .login_service import register
        if args.remove_login:
            return register([], remove=True)
    ports = [args.port, args.attach] if args.attach is not None else [args.port,args.mixed_port,args.controller_port]
    if len(set(ports)) != len(ports) or not all(0 < port < 65536 for port in ports):
        p.error('Choose distinct ports between 1 and 65535')
    if args.secret_file and not args.attach:
        p.error('--secret-file requires --attach')
    home = args.state.expanduser().resolve()
    if args.install_login:
        options = ['--port', str(args.port), '--state', str(home)]
        if args.attach:
            options.extend(['--attach',str(args.attach)])
            if args.secret_file:
                options.extend(['--secret-file',str(args.secret_file.resolve(strict=True))])
        else:
            binary = shutil.which(args.binary or 'mihomo')
            if not binary:
                p.error('Specify --binary PATH')
            options.extend(['--binary',str(Path(binary).resolve()),'--mixed-port',str(args.mixed_port),
                            '--controller-port',str(args.controller_port)])
        return register(options)
    os.environ.update(MIHOMO_WEB_STATE=str(home), MIHOMO_WEB_PORT=str(args.port),
                      MIHOMO_WEB_HOSTS='127.0.0.1')
    if args.attach:
        # Never use a caller-supplied remote host or follow redirects with credentials.
        controller = f'http://127.0.0.1:{args.attach}'
        if args.secret_file:
            headers['Authorization'] = 'Bearer ' + args.secret_file.read_text(encoding='utf-8').strip()
        mixed_port = 0
    else:
        binary = shutil.which(args.binary or 'mihomo')
        if not binary:
            p.error('Mihomo not found. Use --binary PATH or --attach PORT')
        mixed_port = args.mixed_port
        if __package__:
            from . import daemon
        else:
            import daemon
        engine = daemon.Engine(home/'engine', Path(binary).resolve(), False, mixed_port, args.controller_port)
    try:
        if __package__:
            from . import server
        else:
            import server
        print(f'Mihomo Web: http://127.0.0.1:{args.port}', flush=True)
        server.main()
    finally:
        if engine:
            engine.stop()


async def request(method, path, timeout, **kwargs):
    global mixed_port
    if engine:
        if __package__:
            from . import daemon
        else:
            import daemon
        if path == '/engine/control' and kwargs['json'].get('action') == 'settings':
            raise HTTPException(409, '托管模式不修改系统网络设置')
        if kwargs.get('params'):
            path += '?' + str(httpx.QueryParams(kwargs['params']))
        try:
            return await asyncio.to_thread(daemon.dispatch, engine, method, path, kwargs.get('json'))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
    if path == '/engine/state':
        cfg = await request('GET', '/configs', timeout)
        mixed_port = cfg.get('mixed-port') or cfg.get('port') or 0
        return dict(ready=True, enabled=True, mixed_port=mixed_port, system_proxy=False, revision='external')
    if path.startswith('/engine/'):
        raise HTTPException(409, '请在原服务中管理内核与配置')
    async with httpx.AsyncClient(base_url=controller, headers=headers, timeout=timeout, trust_env=False) as client:
        response = await client.request(method, path, **kwargs)
    if not response.is_success:
        raise HTTPException(response.status_code, '控制器认证失败，请检查密钥' if response.status_code == 401
                            else f'内核拒绝操作，HTTP {response.status_code}')
    return response.json() if response.content else {}
