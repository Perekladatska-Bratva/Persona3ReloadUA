import importlib.util
import json
import hashlib
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'dev/tools/dds_l10n'))
spec=importlib.util.spec_from_file_location('texture_cache_test',ROOT/'dev/tools/dds_l10n/texture_cache.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class CacheTests(unittest.TestCase):
    def fixture(self,root):
        png=root/'texture/png/Xrd777/Test.png';png.parent.mkdir(parents=True);png.write_bytes(b'PNG v1')
        asset=root/'dev/tools/dds_l10n/source/Xrd777/Test.uasset';asset.parent.mkdir(parents=True);asset.write_bytes(b'game source')
        return png,asset

    def fake_module(self):
        tex=types.SimpleNamespace(get_dds=lambda:types.SimpleNamespace(save=lambda p:Path(p).write_bytes(b'reference')))
        return types.SimpleNamespace(_load_texture=lambda p:(None,tex))

    def encode(self,args,**kwargs):
        self.assertEqual(args[args.index('--quality')+1], 'normal')
        self.assertEqual(kwargs['timeout'],3600)
        Path(args[-1]).write_bytes(b'compiled '+Path(args[-3]).read_bytes())

    def test_hit_and_changed_png_invalidation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,asset=self.fixture(root)
            with patch.dict(sys.modules,{'p3rtex':self.fake_module()}),patch.object(m.subprocess,'run',side_effect=self.encode) as encode:
                first=m.convert(root,png,'Xrd777/Test.dds')
                self.assertEqual(m.convert(root,png,'Xrd777/Test.dds'),first)
                self.assertEqual(encode.call_count,1)
                png.write_bytes(b'PNG v2')
                second=m.convert(root,png,'Xrd777/Test.dds')
                self.assertNotEqual(first,second)
                self.assertEqual(encode.call_count,2)

    def test_template_change_and_corrupt_cache_invalidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,asset=self.fixture(root)
            with patch.dict(sys.modules,{'p3rtex':self.fake_module()}),patch.object(m.subprocess,'run',side_effect=self.encode) as encode:
                first=m.convert(root,png,'Xrd777/Test.dds');first.write_bytes(b'corrupt')
                self.assertNotEqual(m.convert(root,png,'Xrd777/Test.dds').read_bytes(),b'corrupt')
                asset.write_bytes(b'new game source')
                m.convert(root,png,'Xrd777/Test.dds')
                self.assertEqual(encode.call_count,3)

    def test_precompile_failure_preserves_working_dds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,asset=self.fixture(root)
            dest=root/'texture/dds/Xrd777/Test.dds';dest.parent.mkdir(parents=True);dest.write_bytes(b'keep')
            with patch.dict(sys.modules,{'p3rtex':self.fake_module()}),patch.object(m.subprocess,'run',side_effect=subprocess.CalledProcessError(1,'convert')):
                with self.assertRaises(RuntimeError):m.precompile(root)
            self.assertEqual(dest.read_bytes(),b'keep')

    def test_timeout_reports_texture_and_keeps_working_dds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            target=root/'texture/dds/Xrd777/Test.dds'
            target.parent.mkdir(parents=True);target.write_bytes(b'approved previous DDS')
            with patch.dict(sys.modules,{'p3rtex':self.fake_module()}), patch.object(
                m.subprocess,'run',side_effect=subprocess.TimeoutExpired('converter',3600)):
                with self.assertRaisesRegex(RuntimeError,'Xrd777/Test.dds.*3600s'):
                    m.precompile(root,['Xrd777/Test.png'])
            self.assertEqual(target.read_bytes(),b'approved previous DDS')

    def test_selected_publication_tracks_current_png_and_skips_unchanged_dds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            other=root/'texture/png/Xrd777/Other.png';other.write_bytes(b'unselected')
            cached=root/'fake-cache.dds';cached.write_bytes(b'encoded')
            metadata={'key':{'png':hashlib.sha256(png.read_bytes()).hexdigest()},
                      'dds_sha256':hashlib.sha256(cached.read_bytes()).hexdigest()}
            cached.with_suffix('.json').write_text(json.dumps(metadata))
            with patch.object(m,'convert',return_value=cached) as convert:
                self.assertEqual(m.precompile(root,['Xrd777/Test.png']),1)
                target=root/'texture/dds/Xrd777/Test.dds'
                self.assertEqual(target.read_bytes(),b'encoded')
                timestamp=target.stat().st_mtime_ns
                self.assertEqual(m.precompile(root,['Xrd777/Test.png']),1)
                self.assertEqual(target.stat().st_mtime_ns,timestamp)
                self.assertFalse((root/'texture/dds/Xrd777/Other.dds').exists())
                self.assertEqual(convert.call_count,2)
            record=json.loads((root/'workspace/texture-publications.json').read_text())
            self.assertEqual(record['Xrd777/Test.dds']['png_sha256'],metadata['key']['png'])

    def test_precompile_skips_ready_dds(self):
        sys.path.insert(0,str(ROOT/'dev/tools/dds_l10n'))
        from readiness import mark
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            target=root/'texture/dds/Xrd777/Test.dds';target.parent.mkdir(parents=True)
            target.write_bytes(b'game reviewed DDS')
            mark(root,['Xrd777/Test.dds'],'ready',by='test')
            with patch.object(m,'convert',side_effect=AssertionError('must not convert approved file')):
                self.assertEqual(m.precompile(root,['Xrd777/Test.png']),1)
            self.assertEqual(target.read_bytes(),b'game reviewed DDS')


class StateTests(unittest.TestCase):
    REL='Xrd777/Test.dds'

    def fixture(self,root):
        return CacheTests.fixture(self,root)

    def fake_convert(self,root,png,relative,**kw):
        key,key_data=m.cache_key(root,png,relative)
        cache=Path(root)/'workspace/texture-dds-cache';cache.mkdir(parents=True,exist_ok=True)
        out=cache/(key+'.dds');out.write_bytes(b'dds:'+Path(png).read_bytes())
        out.with_suffix('.json').write_text(json.dumps({'key':key_data,'dds_sha256':hashlib.sha256(out.read_bytes()).hexdigest()}))
        return out

    def test_state_no_png_missing_current_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            png.unlink()
            self.assertEqual(m.dds_state(root,self.REL),'no-png')
            png.write_bytes(b'PNG v1')
            self.assertEqual(m.dds_state(root,self.REL),'missing')
            with patch.object(m,'convert',side_effect=self.fake_convert):
                res=m.publish(root,[self.REL],log=lambda s:None);self.assertEqual((res['updated'],res['unchanged']),(1,0))
            self.assertEqual(m.dds_state(root,self.REL),'current')
            png.write_bytes(b'PNG v2')
            self.assertEqual(m.dds_state(root,self.REL),'stale')
            (root/'texture/dds'/self.REL).write_bytes(b'hand edited')
            png.write_bytes(b'PNG v1')
            self.assertEqual(m.dds_state(root,self.REL),'stale')

    def test_state_unknown_without_cache_or_records(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True);dds.write_bytes(b'x')
            self.assertEqual(m.dds_state(root,self.REL),'unknown')

    def test_state_current_from_readiness_on_fresh_clone(self):
        from readiness import mark
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True);dds.write_bytes(b'x')
            mark(root,[self.REL],'tested',by='t')
            self.assertEqual(m.dds_state(root,self.REL),'current')
            png.write_bytes(b'PNG changed')
            self.assertEqual(m.dds_state(root,self.REL),'unknown')

    def test_publish_failure_keeps_old_dds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True);dds.write_bytes(b'keep')
            with patch.object(m,'convert',side_effect=RuntimeError('boom')):
                with self.assertRaises(RuntimeError):m.publish(root,[self.REL],log=lambda s:None)
            self.assertEqual(dds.read_bytes(),b'keep')

    def test_publish_unchanged_keeps_mtime(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            with patch.object(m,'convert',side_effect=self.fake_convert):
                m.publish(root,[self.REL],log=lambda s:None)
                dds=root/'texture/dds'/self.REL;stamp=dds.stat().st_mtime_ns
                res=m.publish(root,[self.REL],log=lambda s:None);self.assertEqual((res['updated'],res['unchanged'],res['backups']),(0,1,[]))
            self.assertEqual(dds.stat().st_mtime_ns,stamp)

    def test_publish_returns_published_pair(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            with patch.object(m,'convert',side_effect=self.fake_convert):
                res=m.publish(root,[self.REL],log=lambda s:None)
            dds=root/'texture/dds'/self.REL
            self.assertEqual(res['published'],{self.REL:(m.digest(dds),m.digest(png))})
            entry=json.loads((root/'workspace/texture-publications.json').read_text())[self.REL]
            self.assertEqual(res['published'][self.REL],(entry['dds_sha256'],entry['png_sha256']))
            self.assertEqual(res['backups'],[])   # цілі не було — нічого бекапити

    def test_publish_backs_up_overwritten_dds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True);dds.write_bytes(b'ARTIST DDS')
            with patch.object(m,'convert',side_effect=self.fake_convert):
                res=m.publish(root,[self.REL],log=lambda s:None)
            self.assertEqual(dds.read_bytes(),b'dds:PNG v1')
            self.assertEqual(len(res['backups']),1)
            bak=Path(res['backups'][0])
            self.assertEqual(bak.read_bytes(),b'ARTIST DDS')
            rel=bak.relative_to(root/'workspace/backups')
            self.assertRegex(rel.parts[0],r'^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$')
            self.assertEqual(Path(*rel.parts[1:]).as_posix(),'texture/dds/'+self.REL)

    def test_publish_backup_does_not_clobber_existing_backup(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True);dds.write_bytes(b'first')
            with patch.object(m,'convert',side_effect=self.fake_convert),patch.object(m.time,'strftime',return_value='2026-01-01_00-00-00'):
                a=m.publish(root,[self.REL],log=lambda s:None)['backups']
                png.write_bytes(b'PNG v2')
                b=m.publish(root,[self.REL],log=lambda s:None)['backups']
            self.assertNotEqual(a,b)
            self.assertEqual(Path(a[0]).read_bytes(),b'first')
            self.assertEqual(Path(b[0]).read_bytes(),b'dds:PNG v1')

    def test_precompile_output_line_unchanged(self):
        import contextlib,io
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            buf=io.StringIO()
            with patch.object(m,'convert',side_effect=self.fake_convert),contextlib.redirect_stdout(buf):
                m.precompile(root,['Xrd777/Test.png'])
            self.assertIn('PNG_PRECOMPILE_DONE: 1; updated=1; unchanged=0',buf.getvalue().splitlines())

    def test_lookup_none_without_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            self.assertIsNone(m.lookup(root,png,self.REL))
            self.assertFalse((root/'workspace').exists())


def _png_bytes(w,h):
    import struct
    return b'\x89PNG\r\n\x1a\n'+struct.pack('>I4sII',13,b'IHDR',w,h)+b'rest'


def _dead_pid():
    proc=subprocess.Popen([sys.executable,'-c','pass']);proc.wait()
    return proc.pid


class ThreadsAndPendingTests(unittest.TestCase):
    REL='Xrd777/Test.dds'

    def fixture(self,root):
        return CacheTests.fixture(self,root)

    def run_convert(self,root,png,env):
        seen={}
        def encode(args,**kwargs):
            seen['env']=kwargs['env']
            seen['owner']=(Path(args[-1]).parent/'owner.pid').read_text().strip()
            Path(args[-1]).write_bytes(b'compiled')
        with patch.dict(sys.modules,{'p3rtex':CacheTests.fake_module(self)}),\
             patch.object(m.subprocess,'run',side_effect=encode),patch.dict(m.os.environ,env,clear=False):
            m.convert(root,png,self.REL)
        return seen

    def test_threads_from_env_variable(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            seen=self.run_convert(root,png,{'P3R_TEXTURE_THREADS':'3'})
            self.assertEqual(seen['env']['OMP_NUM_THREADS'],'3')
            self.assertEqual(seen['owner'],str(m.os.getpid()))

    def test_threads_default_cpu_count(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,_=self.fixture(root)
            env=dict(m.os.environ);env.pop('P3R_TEXTURE_THREADS',None)
            with patch.dict(m.os.environ,env,clear=True),patch.object(m.os,'cpu_count',return_value=5):
                seen=self.run_convert(root,png,{})
            self.assertEqual(seen['env']['OMP_NUM_THREADS'],'5')
            with patch.object(m.os,'cpu_count',return_value=None),patch.dict(m.os.environ,env,clear=True):
                self.assertEqual(m.thread_count(),1)

    def test_threads_invalid_value(self):
        for bad in ('0','-2','abc'):
            with patch.dict(m.os.environ,{'P3R_TEXTURE_THREADS':bad}):
                with self.assertRaisesRegex(ValueError,'P3R_TEXTURE_THREADS'):
                    m.thread_count()

    def test_cleanup_pending_removes_only_orphans(self):
        import os,time
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);cache=root/'workspace/texture-dds-cache'
            def make(name,pid=None,age=0):
                p=cache/name;p.mkdir(parents=True);(p/'input.png').write_bytes(b'x')
                if pid is not None:(p/'owner.pid').write_text(str(pid))
                if age:
                    t=time.time()-age;os.utime(p,(t,t))
                return p
            dead=make('pending-dead',_dead_pid())
            live=make('pending-live',os.getpid())
            old=make('pending-old',age=3600)
            fresh=make('pending-fresh')
            garbage=make('pending-garbage','not a pid')
            other=make('keep-me',_dead_pid())
            (cache/'abc.dds').write_bytes(b'cached')
            removed=m.cleanup_pending(root)
            self.assertEqual(sorted(Path(p).name for p in removed),['pending-dead','pending-garbage','pending-old'])
            self.assertFalse(dead.exists());self.assertFalse(old.exists());self.assertFalse(garbage.exists())
            self.assertTrue(live.exists());self.assertTrue(fresh.exists());self.assertTrue(other.exists())
            self.assertTrue((cache/'abc.dds').exists())
            self.assertEqual(m.cleanup_pending(root/'nowhere'),[])


class CliTests(unittest.TestCase):
    REL='Xrd777/Test.dds'

    def fixture(self,root):
        png,asset=CacheTests.fixture(self,root)
        png.write_bytes(_png_bytes(64,32))
        dds=root/'texture/dds'/self.REL;dds.parent.mkdir(parents=True)
        # DX10 header with DXGI 98 (BC7_UNORM)
        import struct
        head=bytearray(148);head[:4]=b'DDS ';struct.pack_into('<II',head,12,32,64)
        struct.pack_into('<I4s',head,80,4,b'DX10');struct.pack_into('<I',head,128,98)
        dds.write_bytes(bytes(head))
        return png,dds

    def run_cli(self,root,argv,convert):
        import contextlib,io
        buf=io.StringIO()
        with patch.object(m,'convert',side_effect=convert),contextlib.redirect_stdout(buf):
            code=m.main(argv,root=root)
        lines=buf.getvalue().splitlines()
        events=[json.loads(l[len('@@P3R '):]) for l in lines if l.startswith('@@P3R ')]
        return code,events,lines

    def test_publish_events_and_result(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,dds=self.fixture(root)
            code,events,lines=self.run_cli(root,['publish','--json-events',self.REL],StateTests.fake_convert.__get__(StateTests()))
            self.assertEqual(code,0)
            self.assertEqual([e['event'] for e in events],['publish-start','publish-item','publish-done'])
            self.assertEqual(events[0]['total'],1)
            self.assertEqual(events[1],{'event':'publish-item','index':1,'total':1,'rel':self.REL,
                                        'width':64,'height':32,'format':'BC7'})
            res=events[2]['result']
            self.assertEqual((res['updated'],res['unchanged']),(1,0))
            self.assertEqual(res['published'],{self.REL:[m.digest(dds),m.digest(png)]})
            self.assertEqual(len(res['backups']),1)
            self.assertTrue(any('PNG 1/1' in l for l in lines))

    def test_texture_info_falls_back_to_originals(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,dds=self.fixture(root)
            orig=root/'texture/originals'/self.REL;orig.parent.mkdir(parents=True)
            orig.write_bytes(dds.read_bytes());dds.unlink()
            self.assertEqual(m.texture_info(root,png,self.REL),{'width':64,'height':32,'format':'BC7'})
            orig.unlink()
            self.assertEqual(m.texture_info(root,png,self.REL)['format'],None)

    def test_publish_without_json_events_prints_no_events(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            code,events,lines=self.run_cli(root,['publish',self.REL],StateTests.fake_convert.__get__(StateTests()))
            self.assertEqual(code,0);self.assertEqual(events,[])
            self.assertTrue(lines)

    def test_publish_error_keeps_dds_and_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);png,dds=self.fixture(root);before=dds.read_bytes()
            code,events,_=self.run_cli(root,['publish','--json-events',self.REL],RuntimeError('boom'))
            self.assertNotEqual(code,0)
            self.assertEqual(events[-1]['event'],'error');self.assertIn('boom',events[-1]['message'])
            self.assertEqual(dds.read_bytes(),before)
            self.assertFalse((root/'workspace/texture-publications.json').exists())

    def test_publish_invalid_rel_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            code,events,_=self.run_cli(root,['publish','--json-events','../x.dds'],AssertionError('no'))
            self.assertNotEqual(code,0);self.assertEqual(events[-1]['event'],'error')

    def test_publish_cleans_orphan_pending(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);self.fixture(root)
            orphan=root/'workspace/texture-dds-cache/pending-x';orphan.mkdir(parents=True)
            (orphan/'owner.pid').write_text(str(_dead_pid()))
            code,_,_=self.run_cli(root,['publish','--json-events',self.REL],StateTests.fake_convert.__get__(StateTests()))
            self.assertEqual(code,0);self.assertFalse(orphan.exists())

    def test_script_entry_point_runs(self):
        out=subprocess.run([sys.executable,str(ROOT/'dev/tools/dds_l10n/texture_cache.py'),'publish','--help'],
                           capture_output=True,text=True,timeout=60)
        self.assertEqual(out.returncode,0);self.assertIn('--json-events',out.stdout)


if __name__=='__main__':unittest.main()
