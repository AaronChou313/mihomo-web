import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import httpx
from test_mihomo import free_port


@unittest.skipUnless(shutil.which('mihomo'), 'requires mihomo on PATH')
class PortableTests(unittest.TestCase):
    def start(self, *options):
        port = free_port()
        proc = subprocess.Popen([sys.executable, 'run.py', '--port', str(port), *options])
        def stop():
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=15)
        self.addCleanup(stop)
        client = httpx.Client(base_url=f'http://127.0.0.1:{port}/api/', trust_env=False,
                              headers={'X-Mihomo-Web':'mihomo'}, timeout=20)
        self.addCleanup(client.close)
        for _ in range(100):
            self.assertIsNone(proc.poll())
            try:
                client.get('telemetry').raise_for_status()
                return client
            except httpx.ConnectError:
                time.sleep(.1)
        self.fail('service startup timed out')

    def test_managed_and_attached(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        control = str(free_port())
        web = self.start('--state',tmp.name,'--mixed-port',str(free_port()),'--controller-port',control)
        self.assertFalse(web.get('overview').json()['running'])
        row = web.post("profiles", json={"name":"测试","text":"rules: ['MATCH,DIRECT']"}).raise_for_status().json()
        web.post('profiles/'+row['id']+'/activate').raise_for_status()
        web.post('engine/start').raise_for_status()
        self.addCleanup(lambda: web.post('engine/stop'))
        restart = web.post('engine/restart')
        self.assertEqual(restart.status_code, 200, restart.text)
        self.assertTrue(web.get('overview').json()['running'])
        key = Path(tmp.name)/'key'
        key.write_text(json.loads((key.parent/'engine/secret.json').read_text()))
        other = self.start('--attach',control,'--secret-file',str(key),'--state',tmp.name)
        self.assertTrue(other.get('overview').json()['external'])
        self.assertIn('providers',other.get('profiles').json())
        self.assertEqual(other.post('profiles',json={}).status_code,403)
        self.assertEqual(other.post('engine/stop').status_code,409)
        other.put('mode',json={'mode':'direct'}).raise_for_status()
        self.assertEqual(web.get('overview').json()['mode'],'direct')
        web.post('engine/stop').raise_for_status()
