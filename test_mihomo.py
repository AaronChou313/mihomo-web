import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import daemon
import system_proxy


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.e = daemon.Engine(Path(tmp.name), Path(shutil.which('mihomo') or '/missing'),
                               False, free_port(), free_port())
        self.addCleanup(self.e.stop)

    def change(self, action, **fields):
        return self.e.change(dict(action=action, revision=daemon.digest(self.e.state), **fields))

    def test_tun(self):
        self.e.system_tun = True
        self.e.state.update(enabled=True, source={'tun':{'route-exclude-address':['0.0.0.0/0']}})
        with patch.object(daemon, 'EXCLUDES', daemon.EXCLUDES + ['192.0.2.1/32','198.51.100.2/32']):
            cfg = self.e.config()
        self.assertTrue(cfg['tun']['enable'])
        for ip in ['192.0.2.1/32','198.51.100.2/32']:
            self.assertIn(ip,cfg['tun']['route-exclude-address'])
        self.assertNotIn('0.0.0.0/0', cfg['tun']['route-exclude-address'])
        self.e.state.update(tun_enable=False)
        self.assertFalse(self.e.config()['tun']['enable'])
        self.assertTrue(self.e.desired_running())

    def test_settings(self):
        self.e.state.update(enabled=True)
        with self.assertRaises(ValueError):
            self.change('settings',settings={'allow_lan':'false'})
        with self.assertRaises(ValueError):
            self.change('settings',settings={'secret':True})
        with patch.object(self.e,'validate'),patch.object(self.e,'apply_runtime',side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.change('settings',settings={'allow_lan':True})
        self.assertFalse(self.e.config()['allow-lan'])

    def test_os_proxy(self):
        original = {'webproxy':[False,'127.0.0.1','7890',False]}
        state = {}
        with patch.object(system_proxy,'service',return_value='Ethernet'),patch.object(system_proxy,'read',return_value=original),patch.object(system_proxy,'apply') as apply:
            system_proxy.toggle(state,True,7891)
            apply.assert_called_with('Ethernet',{'webproxy':[True,'127.0.0.1','7891',False]})
            system_proxy.toggle(state,False,7891)
            apply.assert_called_with('Ethernet',original)
            self.assertEqual(state,{})

    @unittest.skipUnless(shutil.which('mihomo'),'requires local Mihomo')
    def test_real_core_without_tun(self):
        self.change('apply',source={'rules':['MATCH,DIRECT']})
        self.assertTrue(self.change('enable')['ready'])
        self.assertFalse(self.e.core('GET','/configs')['allow-lan'])
        self.change('settings',settings={'tun_enable':False})
        self.assertTrue(self.change('restart')['ready'])
        self.assertFalse(self.change('disable')['ready'])


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        with patch.dict(os.environ,MIHOMO_WEB_STATE=cls.tmp.name):
            import server

    def test_private_access(self):
        import os
        from fastapi.testclient import TestClient
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,MIHOMO_WEB_STATE=tmp):
            import server
            self.enterContext(patch.object(server,'GATEWAY','192.0.2.10'))
            self.enterContext(patch.object(server,'PUBLIC_HOST','proxy.example.org'))
            host = 'https://proxy.example.org'
            client = TestClient(server.app, base_url=host, client=('192.0.2.10',1234))
            self.assertEqual(client.get('/api/profiles').status_code,200)
            self.assertEqual(client.post('/api/engine/stop').status_code,403)
            self.assertEqual(client.get('/api/profiles',headers={'Host':'untrusted'}).status_code,403)
            self.assertEqual(TestClient(server.app,base_url=host).get('/').status_code,403)
            self.assertEqual(client.get("/api/profiles",headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)

    def test_late_interface(self):
        import server
        with self.assertRaises(RuntimeError):
            server._bind_sockets(['127.0.0.1','192.0.2.11'],0)

    def test_stream_and_group_history(self):
        import server, json
        from fastapi.testclient import TestClient
        from fastapi import HTTPException
        async def mock_request(method,path,**kwargs):
            if path == '/engine/state': return {'ready':True}
            if path == '/proxies':
                return {'proxies':{'group':{'all':['ok','bad'],'history':[{'delay':81}]}}}
            if path == '/proxies/ok/delay':
                return {'delay':24}
            if path == '/proxies/bad/delay':
                raise HTTPException(409,'内核拒绝操作，HTTP 504')
            return {}
        with patch.object(server.broker,'request',side_effect=mock_request):
            c=TestClient(server.app,base_url='http://127.0.0.1:9787',client=('127.0.0.1',1234),
                         headers={'X-Mihomo-Web':'mihomo'})
            self.assertEqual(c.get('/api/proxies').json()['groups'][0]['delay'],81)
            url='/api/proxies/group-delay'
            data={'group':'group'}
            rows=[json.loads(s) for s in c.post(url+'?stream=true',json=data).text.splitlines()]
            self.assertEqual({r['name']:r['delay'] for r in rows},{'ok':24,'bad':None})
            self.assertEqual(next(r for r in rows if r['name']=='bad')['error'],'超时')
            self.assertEqual(c.post(url,json=data).json(),{'delays':{'ok':24},'total':2})
            self.assertEqual(c.post(url,json={'group':'missing'}).status_code,404)

    def test_isolated_controls_and_profiles(self):
        import server, profiles
        from fastapi.testclient import TestClient
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(profiles,'STATE_DIR',Path(tmp)), \
             patch.object(profiles,'LIBRARY_PATH',Path(tmp)/'profiles.json'), \
             patch.object(server.broker,'request',new_callable=AsyncMock,return_value={}) as call, \
             patch.object(server.broker,'engine_state',new_callable=AsyncMock,return_value={'revision':'test','settings_supported':True,'ready':False}), \
             patch.object(server.broker,'engine_control',new_callable=AsyncMock) as control:
            c=TestClient(server.app,base_url='http://127.0.0.1:9787',client=('127.0.0.1',1234),
                         headers={'X-Mihomo-Web':'mihomo'})
            self.assertTrue(c.get('/api/proxies').json()['stopped'])
            for action,expected in [('start','enable'),('stop','disable'),('restart','restart')]:
                self.assertEqual(c.post('/api/engine/'+action).status_code,200)
                control.assert_awaited_with(expected)
            for setting in ('system_proxy','tun_enable','allow_lan'):
                self.assertEqual(c.patch('/api/settings',json={setting:True}).status_code,200)
                self.assertEqual(call.await_args.kwargs['json']['settings'],{setting:True})
            self.assertEqual(c.put('/api/mode',json={'mode':'rule'}).status_code,200)
            self.assertEqual(c.put('/api/proxies/select',json={'group':'test','node':'n'}).status_code,200)
            for path in ('/api/connections/123','/api/connections'):
                self.assertEqual(c.delete(path).status_code,200)
                call.assert_awaited_with('DELETE',path[4:])
            path='/api/profiles'
            body={'name':'temporary','text':'rules: [DIRECT]'}
            row=c.post(path,json=body).json()
            item=path+'/'+row['id']
            self.assertEqual(c.put(item,json={'name':'edited'}).status_code,200)
            self.assertEqual(c.get(item+'/download').text,body['text'])
            self.assertEqual(c.delete(item).status_code,200)
            item=path+'/'+c.post(path,json=body).json()['id']
            self.assertEqual(c.post(item+'/activate').status_code,200)
            self.assertEqual(c.delete(item).status_code,409)
            with patch.object(profiles,'download_subscription',new_callable=AsyncMock,return_value=(body['text'],{})):
                self.assertEqual(c.post(path,json={'url':'https://example.org/sub'}).status_code,200)
                self.assertTrue(c.post(path+'/refresh-all').json()['results'][0]['ok'])


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_results(self):
        import httpx
        import telemetry
        classify = telemetry.probe_status
        for code, location, status in [
            (302, "https://www.google.com/sorry/index?q=test", "google_challenge"),
            (302, "https://accounts.google.com/", "redirect"),
            (429, "", "rate_limited"), (200, "", "reachable"), (403, "", "http_error"),
        ]:
            self.assertEqual(classify("gemini", httpx.Response(code, headers={"location": location})), status)
        self.assertEqual(classify("gemini", httpx.Response(403, text="unsupported_country_region_territory")), "region_restricted")
        self.assertEqual(classify("openai", httpx.Response(401)), "reachable")
        self.assertEqual(classify("github", httpx.Response(401)), "http_error")
        self.assertEqual(classify("openai", httpx.Response(403, text="Denied")), "http_error")
        restricted = {"error": {"code": "unsupported_country_region_territory"}}
        self.assertEqual(classify("openai", httpx.Response(403, json=restricted)), "region_restricted")
        for error, expected in [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "connection_failed")]:
            with patch.object(httpx.AsyncClient, "get", side_effect=error("offline")):
                results = await telemetry.Telemetry().check_services()
                self.assertTrue(all(not r["ok"] and r["status"] == expected for r in results))
