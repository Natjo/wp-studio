import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import native_runtime as native
import native_bundle
from starter import StarterRuntime

class NativeRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.state=self.root/'starter-proof'
        self.runtime=SimpleNamespace(state=self.state,envfile=self.state/'compose.env',content=self.state/'wordpress/wp-content',url='http://127.0.0.1:12345')
        self.engine=native.NativeEngine(self.runtime)

    def test_interrupted_core_copy_is_completed_before_restart(self):
        bundle=self.root/'bundle';(bundle/'wordpress').mkdir(parents=True)
        (bundle/'wordpress/wp-load.php').write_text('trusted core')
        (bundle/'wordpress/wp-settings.php').write_text('required core')
        self.engine.bundle=bundle
        actual=native.shutil.copytree
        def interrupted(source,destination,**kwargs):
            (destination/'wp-load.php').write_text('partial copy')
            raise OSError('Interruption injected by the test')
        with patch.object(native,'bundle_ready',return_value=True),patch.object(native.shutil,'copytree',side_effect=interrupted):
            with self.assertRaises(OSError):self.engine.initialize()
        self.assertFalse((self.engine.folder/'core-ready.json').exists())
        with patch.object(native,'bundle_ready',return_value=True):self.engine.initialize()
        self.assertEqual((self.engine.webroot/'wp-settings.php').read_text(),'required core')
        self.assertTrue((self.engine.folder/'core-ready.json').exists())

    def test_existing_docker_copy_cannot_be_implicitly_converted(self):
        self.state.mkdir();self.runtime.envfile.write_text('STUDIO_PORT=12345\n')
        with patch.object(native,'bundle_ready',return_value=True):
            with self.assertRaisesRegex(RuntimeError,'Conversion directe'):self.engine.initialize()
        self.assertFalse((self.state/'native-runtime.json').exists())
        self.assertEqual(self.runtime.envfile.read_text(),'STUDIO_PORT=12345\n')

    def test_stop_never_signals_a_reused_or_foreign_process(self):
        self.engine.folder.mkdir(parents=True)
        native.write(self.engine.folder/'processes.json',{'wordpress':{'pid':12345,'identity':'original process '+str(self.state)}})
        with patch.object(self.engine,'identity',return_value='another process'),patch.object(native.os,'killpg') as kill:
            self.engine.stop()
        kill.assert_not_called()
        self.assertEqual(self.engine.records(),{})

    def test_short_private_socket_is_distinct_for_each_instance_path(self):
        other=native.NativeEngine(SimpleNamespace(state=self.root/'other'/'starter-proof'))
        self.assertLess(len(str(self.engine.socket)),100)
        self.assertNotEqual(self.engine.socket,other.socket)

    def test_no_inherited_php_database_or_loader_configuration(self):
        with patch.dict(native.os.environ,{'PHPRC':'/untrusted.ini','PHP_INI_SCAN_DIR':'/untrusted','MYSQL_HOME':'/untrusted','DYLD_INSERT_LIBRARIES':'/untrusted.dylib','COMPOSE_FILE':'evil','STUDIO_URL':'https://evil.example'}):
            env=self.engine.environment()
        for key in ['PHPRC','MYSQL_HOME','DYLD_INSERT_LIBRARIES','COMPOSE_FILE']:self.assertNotIn(key,env)
        self.assertEqual(env['PHP_INI_SCAN_DIR'],'')
        self.assertEqual(env['STUDIO_URL'],self.runtime.url)
        self.assertNotIn('homebrew',env['PATH'])

    def test_non_privileged_runtime_has_no_arbitrary_compose_execution(self):
        with patch.object(native.subprocess,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'non applicable'):self.engine.compose('exec','anything')
        run.assert_not_called()

    def test_native_selection_is_explicit_and_never_comes_from_a_package(self):
        self.assertEqual(native.new_engine(self.root),'docker')
        native.write(self.root/'.local/studio/runtime.json',{'format':1,'engine':'native'})
        self.assertEqual(native.new_engine(self.root),'native')
        native.write(self.root/'.local/studio/runtime.json',{'format':1,'engine':'native','command':'evil'})
        with self.assertRaises(RuntimeError):native.new_engine(self.root)

    def test_bundle_extraction_refuses_parent_traversal_and_devices(self):
        for name,kind in [('../escape',tarfile.REGTYPE),('/absolute',tarfile.REGTYPE),('device',tarfile.CHRTYPE)]:
            archive=self.root/'bad.tar'
            with tarfile.open(archive,'w') as stream:
                item=tarfile.TarInfo(name);item.type=kind;stream.addfile(item)
            with self.assertRaises(RuntimeError):native_bundle.extract(archive,self.root/'extracted')

    def test_sql_and_sanitization_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError,'Nettoyage interdit'):self.engine.cli_io(['eval-file','sanitize.php'],sanitize=True)

if __name__=='__main__':unittest.main()
