"""Offline regression tests. All writes stay inside temporary directories."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

import jmcomic
from PIL import Image
from webui.jmweb import app, config, core, core_release, details, downloads, reader, progress
from webui.jmweb.options import _build_option


class Desktop(unittest.TestCase):
    def setUp(self):
        from webui.jmweb.jobs import SerialQueue
        self.enterContext(patch.object(downloads,'queue',SerialQueue()))
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(config._settings, pdf_dir=str(self.base),
                                     fav_dir=str(self.base / 'fav'), lan_enabled=False))
        self.enterContext(patch.dict(progress._state, copy.deepcopy(progress._state)))
        self.enterContext(patch.object(reader, 'READER_DIR', str(self.base / 'cache')))
        self.enterContext(patch.object(downloads, 'WORK_DIR', str(self.base / 'tmp')))
        self.enterContext(patch.object(config, 'SETTINGS_FILE', str(self.base / 'settings.json')))
        self.addCleanup(details._reset_detail_state)
        self.client = app.test_client()

    def test_core_update_prompt(self):
        key = 'core_update_prompt'
        self.assertTrue(self.client.get('/api/settings').json[key])
        for shell in ('desktop', 'mobile'):
            page = self.client.get('/?layout=' + shell).get_data(as_text=True)
            self.assertLess(page.index('id="display-mode"'), page.index('id="core-update-prompt"'))
        self.assertEqual(self.client.post('/api/settings', json={key: 'false'}).status_code, 400)
        with patch('webui.jmweb.settings_api._save_settings', return_value=False):
            self.assertEqual(self.client.post('/api/settings', json={key: False}).status_code, 500)
            self.assertTrue(config._settings[key])
        self.assertFalse(self.client.post('/api/settings', json={key: False}).json[key])
        config._settings[key] = True
        config._load_settings()
        self.assertFalse(self.client.get('/api/settings').json[key])
        with patch.object(core_release, 'latest', return_value='2.7.17') as latest, \
             patch.object(core_release, 'prompt') as prompt, patch.object(core_release, '_push_log') as log:
            core_release.check('2.7.16')
            latest.assert_called_once()
            log.assert_called_once()
            prompt.assert_not_called()
            self.assertTrue(self.client.post('/api/settings', json={key: True}).json[key])
            core_release.check('2.7.16')
            prompt.assert_called_once()

    def test_startup_check(self):
        from webui.jmweb import startup
        import io
        from contextlib import redirect_stdout
        self.enterContext(patch.object(startup, 'WORK_DIR', str(self.base / 'tmp')))
        self.enterContext(patch.object(startup, '_load_settings'))
        self.enterContext(patch.object(startup, 'activate', return_value=jmcomic))
        thread = self.enterContext(patch.object(startup.threading, 'Thread'))
        run = self.enterContext(patch.object(app, 'run'))
        with redirect_stdout(io.StringIO()):
            startup.main()
        thread.assert_any_call(target=core_release.check, args=(jmcomic.__version__,), daemon=True)
        self.assertEqual(thread.return_value.start.call_count, 2)
        run.assert_called_once()

    def test_route_contract(self):
        expected = json.loads(Path(__file__).with_name('routes.json').read_text('utf8'))
        actual = sorted([r.rule, sorted(r.methods), r.endpoint] for r in app.url_map.iter_rules())
        self.assertEqual(actual, expected)

    def test_pages(self):
        desktop = self.client.get('/')
        self.assertEqual(desktop.status_code, 200)
        mobile = self.client.get('/', headers={'User-Agent': 'Android'})
        self.assertEqual(mobile.data, self.client.get('/?layout=mobile').data)
        self.assertNotEqual(desktop.data, mobile.data)
        self.assertEqual(self.client.get('/api/state', environ_overrides={'REMOTE_ADDR':'192.168.1.2'}).status_code, 403)
        for url in ('state', 'about', 'settings', 'records', 'favorites', 'refresh-details/status'):
            self.assertEqual(self.client.get('/api/'+url).status_code, 200, url)

    def test_display_modes(self):
        # Both templates expose the same local preference, even for desktop-style tablet UAs.
        for shell in ('desktop', 'mobile'):
            html = self.client.get('/?layout=' + shell).get_data(as_text=True)
            self.assertEqual(html.count('id="display-mode"'), 1)
            self.assertIn('data-shell="' + shell + '"', html)
            self.assertIn('/static/tablet.css', html)
            self.assertIn('/static/layout.js', html)
            for mode in ('auto', 'desktop', 'tablet', 'mobile'):
                self.assertIn('<option value="' + mode + '">', html)
            self.assertEqual('class="m-task"' in html, shell == 'mobile')
            self.assertEqual(html.count('class="m-library"'), 2 if shell == 'mobile' else 0)
            for scope in ('dl', 'fav'):
                self.assertEqual(html.count(f'id="{scope}-random-slot"'), 1)
                self.assertEqual(html.count(f'id="{scope}-records"'), 1)

    def test_shared_menus_and_favorite_layout(self):
        for shell in ('desktop', 'mobile'):
            html = self.client.get('/?layout=' + shell).get_data(as_text=True)
            self.assertEqual(html.count('/static/menus.js'), 1)
            for name in ('kind', 'category', 'order', 'month'):
                self.assertIn('name="' + name + '"', html)
            self.assertEqual(html.count('id="fav-records"'), 1)
            self.assertNotIn('id="head-pdf-dir"', html)
            self.assertNotIn('id="head-fav-dir"', html)
            self.assertEqual(html.count('class="view library-view'), 2 if shell == 'desktop' else 0)
            if shell == 'desktop':
                avs = html.index('id="set-avs"')
                self.assertIn('id="display-mode"', html[avs:html.index('</section>', avs)])
                self.assertLess(html.index('id="fav-random"'), html.index('id="fav-records"'))

    def test_full_local_search(self):
        for layout in ('desktop', 'mobile'):
            html = self.client.get('/?layout=' + layout).get_data(as_text=True)
            self.assertNotIn('btn-search-all', html)
            self.assertNotIn('最近 500', html)
            for scope in ('dl', 'fav'):
                self.assertEqual(html.count('id="' + scope + '-btn-search"'), 1)
                self.assertEqual(html.count('id="' + scope + '-btn-show-all"'), 1)
        lines = ['100001 | 旧日星光.pdf | 2020-01-01 00:00:00']
        lines.extend(f'{200000+i} | Book{i}.pdf | 2025-01-01 00:00:00' for i in range(501))
        for file in (config.get_log_file(), config.get_fav_log()):
            path = Path(file)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('\n'.join(lines), encoding='utf8')
        details._save_detail(dict(id='100001', author='青山', tags=['远行']))
        for endpoint in ('records', 'favorites'):
            self.assertEqual(self.client.get('/api/' + endpoint).get_json()['total'], 502)
            for q in ('100001', '星光', '青山', '远行'):
                result = self.client.get('/api/' + endpoint, query_string={'scope':'all', 'q':q}).get_json()
                self.assertEqual([r['id'] for r in result['records']], ['100001'])

    def test_record_startup_migration(self):
        from webui.jmweb import logio, startup
        import sqlite3
        pdf, fav = map(Path, (config.get_log_file(), config.get_fav_log()))
        data = ('123 | 旧标题 | 2024\n123 | 春天 | 2024\n123 | 春天.pdf | 2024\n123 | 春天.pdf | 2025\n'
                '456 | 缺失.pdf | 2024\n无效行\n')
        for p in (pdf, fav):
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_text(data, encoding='utf-8-sig')
        original = pdf.read_bytes()
        with patch.object(startup, '_load_settings'), patch.object(startup, 'WORK_DIR', str(self.base/'tmp')), \
                patch.object(startup, 'activate', return_value=jmcomic), patch.object(app, 'run'), \
                patch.object(startup.threading, 'Thread'), patch('builtins.print'):
            startup.main()
            startup.main()
        for p in (pdf, fav):
            self.assertEqual(p.read_bytes(), original)
            with sqlite3.connect(logio.database_path(p)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM records').fetchone()[0], 2)
                self.assertEqual(db.execute('SELECT count(*) FROM rejected').fetchone()[0], 1)
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            db.close()
        self.assertEqual(logio.records(pdf, aid='123')[0]['time'], '2025')
        for scope, p in [('dl', pdf), ('fav', fav)]:
            self.assertTrue(self.client.post('/api/delete', json=dict(scope=scope,id='123',file='春天.pdf')).json['ok'])
            self.assertEqual(logio.migrate(p), 1)
            self.assertEqual(logio.records(p)[0]['id'], '456')
            self.assertEqual(p.read_bytes(), original)

    def test_import_rollback_retry_and_concurrency(self):
        from webui.jmweb import logio
        from concurrent.futures import ThreadPoolExecutor
        path = Path(config.get_fav_log())
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text('- | 一.pdf | 2024\n- | 二.pdf | 2024\n','utf8')
        with patch.object(logio, '_legacy_rows', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                logio.migrate(path)
        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(list(pool.map(logio.migrate, [path]*5)), [2]*5)
            results = list(pool.map(lambda _: logio.add_favorite(path, '3', '三.pdf'), range(5)))
            self.assertEqual(sum(results), 1)
        self.assertEqual(len(logio.records(path)), 3)
        self.assertNotIn('三.pdf', path.read_text('utf8'))

    def test_legacy_copy_and_relocation(self):
        from webui.jmweb import logio
        config._settings['pdf_dir'] = str(self.base/'pdf')
        path = Path(config.get_fav_dir())/'副本.pdf'
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'fixture')
        self.assertEqual(self.client.get('/api/favorites').json['total'], 1)
        self.client.post('/api/delete',json=dict(scope='fav',id='-',file=path.name))
        self.assertTrue(path.is_file())
        self.assertEqual(self.client.get('/api/favorites').json['total'], 0)
        logio.save_download(config.get_log_file(),'88','标题')
        logio.save_download(config.get_log_file(),'88','标题')
        other = self.base/'conflict'
        other.mkdir()
        (other/'jm_log.txt').write_text('99 | 旧书.pdf | 2024','utf8')
        self.assertEqual(self.client.post('/api/settings',json={'pdf_dir':str(other)}).status_code,409)
        with patch('webui.jmweb.settings_api._save_settings'):
            result = self.client.post('/api/settings',json={'pdf_dir':str(self.base/'moved'), 'fav_dir':str(self.base/'moved-fav')})
            self.assertTrue(result.json['ok'], result.json)
        self.assertEqual(logio.migrate(config.get_log_file()),1)
        self.assertTrue(self.client.get('/api/lookup?id=88').json['found'])
        self.assertEqual(self.client.get('/api/favorites').json['total'],0)

    def test_library_move_failure(self):
        from webui.jmweb import logio, storage
        import shutil
        pdf = self.base / 'pdf'
        pdf.mkdir()
        config._settings['pdf_dir'] = str(pdf)
        (pdf/'样本.pdf').write_bytes(b'original')
        logio.save_download(config.get_log_file(), '321', '样本')
        move = shutil.move
        def fail_second(src, dst):
            if Path(src).parent == pdf and Path(src).name == 'jm_log.db':
                raise PermissionError('busy')
            return move(src, dst)
        with patch.object(storage.shutil, 'move', fail_second), patch.object(storage.os, 'listdir', return_value=['样本.pdf','jm_log.db']):
            response = self.client.post('/api/settings',json={'pdf_dir':str(self.base/'new')})
        self.assertEqual(response.status_code,400)
        self.assertEqual(config.get_pdf_dir(),str(pdf))
        self.assertEqual((pdf/'样本.pdf').read_bytes(),b'original')
        self.assertEqual(logio.records(config.get_log_file())[0]['id'],'321')

    def test_record_write_rollback_and_wipe(self):
        from webui.jmweb import logio, files
        pdf = self.base / 'pdf'
        pdf.mkdir()
        config._settings['pdf_dir'] = str(pdf)
        (pdf/'jm_log.txt').write_text('87 | 示例.pdf | 2024','utf8')
        with self.assertRaises(FileNotFoundError):
            logio.save_download(config.get_log_file(),'88','示例',pdf/'missing')
        self.assertEqual(logio.records(config.get_log_file())[0]['id'],'87')
        logio.add_favorite(config.get_fav_log(),'87','示例.pdf')
        with patch.object(files,'WORK_DIR',str(self.base/'work')), patch.object(files,'READER_DIR',str(self.base/'cache')):
            self.assertTrue(self.client.post('/api/wipe',json={}).json['ok'])
        for path in (config.get_log_file(),config.get_fav_log()):
            self.assertFalse(logio.database_path(path).exists())
            self.assertEqual(logio.migrate(path),0)

    def test_reservation(self):
        with patch.object(downloads.threading, 'Thread') as worker:
            submit = lambda: self.client.post('/api/download', json={'id':'12','force':True})
            self.assertEqual(submit().status_code, 200)
            self.assertEqual(submit().status_code, 409)
            worker.return_value.start.assert_called_once()

    def test_start_failure(self):
        with patch.object(downloads.threading, 'Thread', side_effect=RuntimeError):
            self.assertEqual(self.client.post('/api/download', json={'id':'12'}).status_code, 500)
            self.assertFalse(progress._state['running'])

    def test_pdf_and_records(self):
        album = Mock()
        album.name, album.album_id, album.tags, album.authors = 'sample', '123', ['tag'], ['author']
        album.page_count = 1
        manifest = jmcomic.DownloadManifest()
        downloader = Mock(manifest_dict={album: manifest})
        output = self.base / 'sample.pdf'
        with patch.object(jmcomic, 'download_album', return_value=(album, downloader)):
            downloads._run_download('123')
            self.assertFalse(progress._state['ok'])
            self.assertFalse(Path(config.get_log_file()).exists())
            manifest.export_filepath_dict['pdf'] = [str(output)]
            output.write_bytes(b'%PDF-')
            downloads._run_download('123')
            self.assertFalse(progress._state['ok'])
            Image.new('RGB', (64,64), 'blue').save(output)
            downloads._run_download('123')
            self.assertTrue(progress._state['ok'], progress._state['message'])
        self.assertEqual(self.client.get('/api/records?q=tag').json['total'], 1)
        self.assertTrue(self.client.post('/api/download', json={'id':'123'}).json['need_confirm'])
        self.assertTrue(self.client.post('/api/favorite', json={'id':'123','file':output.name}).json['ok'])
        self.assertEqual(self.client.get('/api/favorites').json['total'], 1)
        for url in ('cover','pdf-info','page'):
            with self.client.get('/api/'+url+'?file=sample.pdf') as result:
                self.assertEqual(result.status_code, 200, url)

    def test_release(self):
        with patch.object(core_release,'prompt') as prompt, patch.object(core_release,'latest') as fetch:
            fetch.return_value = 'v2.7.16'
            core_release.check('2.7.8')
            prompt.assert_called_once()
            core_release.check('2.7.16')
            fetch.side_effect = TimeoutError()
            core_release.check('2.7.8')
            prompt.assert_called_once()
        with self.assertRaises(ValueError):
            core.version('v2.7.17-rc1')

    def test_install_rollback(self):
        subprocess.run([sys.executable, '-B', '-c', """
import sys
from webui.jmweb import core
from pathlib import Path
import jmcomic
root = Path(sys.argv[1])
package = Path(jmcomic.__file__).parent
version = jmcomic.__version__
assert core.install(package, root) == version
assert root in Path(core.activate(root).__file__).parents
before = core.selection(root)
bad = root / 'bad'
bad.mkdir()
(bad/'jm_downloader.py').touch()
(bad/'__init__.py').write_text('raise ImportError()')
try:
    core.install(bad,root)
except ImportError:
    pass
else:
    raise AssertionError()
assert core.selection(root) == before
core.rollback(root)
assert core.selection(root)[0] == core.DEFAULT
assert root not in Path(core.activate(root).__file__).parents
""", str(self.base)], check=True)

    def test_plugin_contract(self):
        core._check(jmcomic)
        self.assertIsNotNone(_build_option())

    def test_real_pdf_plugin(self):
        # No network. Stub the client and paths, keeping the real exporter and manifest.
        from unittest.mock import MagicMock
        album = MagicMock()
        album.__iter__.return_value = iter([object()])
        source = self.base / 'pages'
        source.mkdir()
        Image.new('RGB', (64, 64), 'green').save(source / '001.jpg')
        option = _build_option()
        with patch.object(jmcomic.JmDownloader, 'create_client'):
            downloader = jmcomic.JmDownloader(option)
        downloader.begin_manifest(album)
        plugin = jmcomic.Img2pdfPlugin(option)
        with patch.object(plugin, 'decide_filepath', return_value=str(self.base / 'verified.pdf')),              patch.object(option, 'decide_image_save_dir', return_value=str(source)):
            plugin.invoke(album=album, downloader=downloader)
        self.assertEqual(downloads._verified_pdf(album, downloader), 'verified')

    def test_reader_cache_identity(self):
        import os
        other = self.base / 'fav'
        other.mkdir()
        name = 'same.pdf'
        def save(folder, color):
            Image.new('RGB', (50, 60), color).save(folder / name)
        def fetch(folder):
            result = []
            for endpoint in ('cover', 'page'):
                with self.client.get('/api/' + endpoint, query_string={'file':name, 'dir':str(folder)}) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.cache_control.no_cache)
                    result.append(response.data)
            return result
        save(self.base, 'blue')
        save(other, 'red')
        before = fetch(self.base)
        self.assertTrue(all(a != b for a,b in zip(before, fetch(other))))
        save(self.base, 'green')
        os.utime(self.base/name, (1700000000,1700000000))
        self.assertTrue(all(a != b for a,b in zip(before, fetch(self.base))))
        for index in ('-1','1','abc'):
            self.assertEqual(self.client.get('/api/page', query_string={'file':name,'n':index}).status_code, 400)
    def test_lan_permissions(self):
        config._settings.update(lan_enabled=True, lan_token='testing', avs='local-only')
        remote = app.test_client()
        remote.environ_base['REMOTE_ADDR'] = '192.168.1.21'
        self.assertEqual(remote.get('/api/records').status_code, 401)
        self.assertEqual(remote.post('/api/lan-login',json={'token':'wrong'}).status_code, 401)
        self.assertTrue(remote.post('/api/lan-login',json={'token':'testing'}).json['ok'])
        self.assertEqual(remote.get('/api/records').status_code, 200)
        self.assertEqual(remote.get('/api/settings').json['avs'], '')
        self.assertFalse(remote.get('/api/settings').json['can_edit_settings'])
        self.assertEqual(remote.post('/api/settings', json={'core_update_prompt': False}).status_code, 403)
        for endpoint in ('settings','favorite','delete','open-file','open-folder','open-url','lan'):
            self.assertEqual(remote.post('/api/'+endpoint,json={}).status_code,403,endpoint)
        config._settings['lan_allow_write'] = True
        self.assertEqual(remote.post('/api/favorite',json={'file':'missing.pdf'}).status_code,404)

    def test_api_input_errors(self):
        self.assertEqual(self.client.get('/api/preview?id=').status_code,400)
        self.assertFalse(self.client.get('/api/lookup?id=').json['found'])
        for endpoint in ('cover','pdf-info','page'):
            self.assertEqual(self.client.get('/api/'+endpoint+'?file=missing.pdf').status_code,404)
        self.assertEqual(self.client.post('/api/settings',json={'pdf_dir':'relative'}).status_code,400)
    def test_queue_order_cancel_and_restore(self):
        from webui.jmweb import jobs
        q = downloads.queue
        self.enterContext(patch.object(jobs, 'queue', q))
        self.enterContext(patch.object(jobs, 'CANCEL_LOG', self.base / 'cancelled.json'))
        def post(action, **data):
            return self.client.post('/api/queue', json=dict(action=action, **data))
        with patch.object(jobs.threading,'Thread'):
            first = post('add',text='JM12 34\n56、78，34').json['queue']
            self.assertEqual(first['active'],'12')
            self.assertEqual(first['items'],['34','56','78'])
            order=['78','34','56']
            self.assertTrue(post('reorder',items=order,revision=first['revision']).json['ok'])
            self.assertEqual(post('reorder',items=order,revision=first['revision']).status_code,409)
            post('add',text='90')
            control=Mock()
            q.current.control=control
            self.assertTrue(post('cancel').json['ok'])
            control.cancel.assert_called_once()
            self.assertEqual(json.loads(jobs.CANCEL_LOG.read_text()),['12','78','34','56','90'])
            self.assertEqual(q.pending,[])
            with patch.object(downloads,'_run_download'):
                q._work()
            restored=post('restore').json['queue']
            self.assertEqual(restored['active'],'12')
            self.assertEqual(restored['items'],order+['90'])
            seen=[]
            def process(aid,job):
                seen.append(aid)
                progress._state['ok']=aid!='34'
            with patch.object(downloads,'_run_download',process):
                q._work()
            self.assertEqual(seen,['12','78','34','56','90'])
            self.assertEqual(q.failures,['34'])
            self.assertFalse(progress._state['running'])

    def test_repair_bad_image(self):
        from webui.jmweb.integrity import VerifiedImages,check_image
        class Source:
            def raise_if_cancelled(self): pass
            def download_by_image_detail(self, image):
                self.calls+=1
                if self.calls==1:
                    image.path.write_bytes(b'corrupt')
                else:
                    Image.new('RGB',(32,32),'green').save(image.path)
                try:
                    check_image(image.path)
                except OSError as err:
                    self.download_failed_image.append((image,err))
                    raise
        class Client(VerifiedImages,Source):
            calls=0
            download_failed_image=[]
        obj=Client()
        obj.download_by_image_detail(Mock(index=1,path=self.base/'page.jpg'))
        self.assertEqual(obj.calls,2)
        self.assertEqual(obj.download_failed_image,[])
        self.assertEqual(progress._state['progress']['repaired'],1)
        self.assertEqual(progress._state['progress']['failed'],0)

    def test_incomplete_pdf(self):
        from webui.jmweb.integrity import check_pdf
        path=self.base/'partial.pdf'
        Image.new('RGB',(64,64),'green').save(path)
        with self.assertRaises(ValueError):
            check_pdf(path,2)

    def test_catalog_modes(self):
        from webui.jmweb import online
        client=Mock()
        result=Mock(content=[('45',{'name':'A','author':'B','tags':['tag']})],total=1,page_count=1)
        with patch.object(online,'_load',lambda key,fn,seconds:fn(client)):
            for kind,method in {**online.SEARCH,**online.FEEDS}.items():
                call=getattr(client,method)
                call.return_value=result
                resp=self.client.get('/api/online',query_string={'kind':kind,'q':'A'})
                self.assertEqual(resp.json['items'][0]['tags'],['tag'])
                call.assert_called_once()
        self.assertEqual(self.client.get('/api/online?kind=all&q=A&month=3').status_code,400)

    def test_online_and_queue_markup(self):
        for layout in ('desktop','mobile'):
            html=self.client.get('/?layout='+layout).get_data(as_text=True)
            self.assertNotIn('<h1>在线</h1>',html)
            self.assertIn('class="online-filter" hidden',html)
            self.assertNotIn('<h2>下载任务</h2>',html)
            self.assertIn('<strong>下载队列</strong>',html)
            self.assertIn('id="queue-mode"',html)
            self.assertLess(html.index('data-view="favorites"'),html.index('data-view="online"'))
            self.assertLess(html.index('data-view="online"'),html.index('data-view="settings"'))
