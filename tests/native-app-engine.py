"""Exercise the binaries embedded in the .app, with Docker forbidden during the cycle."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from prototype import ROOT
from starter import StarterRuntime
from studio_package import import_package
from static_build import require
from native_runtime import BUNDLE
from starter_release import write_state

require('WP Static Studio.app/Contents/Resources/engine' in str(BUNDLE),'Utiliser les ressources embarquées de l’application.')
instance='starter-app-'+secrets.token_hex(4);runtime=StarterRuntime(instance,engine='native')
require(not runtime.state.exists(),'Copie de test déjà présente.')
actual=subprocess.run
commands=[]
def local_only(command,*args,**kwargs):
    require(Path(str(command[0])).name not in {'docker','brew'},'Dépendance externe interdite dans ce cycle.')
    commands.append(str(command[0]));return actual(command,*args,**kwargs)
try:
    with patch.object(subprocess,'run',side_effect=local_only):
        runtime=import_package(ROOT/'.local/packages/f3bf2f82-d70e-4560-914a-26adbc179e3d.wpstudio',ROOT/'.local/package-keys/agency-test.public.pem',instance,engine='native')
        before=runtime.report();runtime.compose('stop');runtime.start_services()
        require(runtime.report()['content_revision']==before['content_revision'],'Redémarrage embarqué non fidèle.')
    proof={'status':'verified','app_resources':True,'php':before['runtime']['php'],'wordpress':before['runtime']['wordpress'],
        'path_with_spaces':True,'database_initialized':True,'restart':'passed','docker_invocations':0,'homebrew_invocations':0,'publication_performed':False}
    write_state(ROOT/'.local/native-app-engine-verification.json',proof);print(json.dumps(proof,indent=2))
finally:
    if runtime.envfile.exists():runtime.compose('stop')
    if runtime.state.exists():shutil.rmtree(runtime.state)
