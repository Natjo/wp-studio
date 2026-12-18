"""Authenticated full native WordPress packages (format 3), without starter assumptions."""
import json
from pathlib import Path
import re
import shutil
import uuid
from urllib.parse import urlsplit

from prototype import ROOT
from static_build import require, digest, json_bytes
import delivery_config
import site_profile

FIELDS={'format_version','package_type','package_id','project_id','technical_version','git_commit','runtime_format','versions','content_revision','source_origin','signing_key_sha256','files'}
RESERVED={'database/wordpress.sql','config/wordpress.json',delivery_config.PATH}


def permitted(name,profile):
    if name in RESERVED:return True
    if not site_profile.allowed(name,profile):return False
    p=Path(name)
    if any(part.startswith('.') for part in p.parts):return False
    if p.name in {'wp-config.php','wp-cli.yml','wp-cli.local.yml'}:return False
    if p.suffix.lower() in {'.sql','.env','.pem','.key','.wpstudio','.bak','.log','.sqlite','.sqlite3','.so','.dylib','.dll','.exe','.sh','.ps1','.phar'}:return False
    return True


def verify(zipped,manifest,destination,names,trusted_key):
    require(set(manifest)==FIELDS and manifest['package_type']=='full' and manifest['format_version']==3 and manifest['runtime_format']==1,'Contrat de site natif inconnu.')
    require(manifest['signing_key_sha256']==digest(trusted_key.read_bytes()),'Éditeur du site natif différent.')
    for key in ['project_id','package_id']:require(str(uuid.UUID(manifest[key]))==manifest[key],'Identité du paquet invalide.')
    require(re.fullmatch(r'[a-f0-9]{40}',manifest['git_commit']) and re.fullmatch(r'[a-f0-9]{64}',manifest['content_revision']), 'Révision du paquet invalide.')
    require(re.fullmatch(r'[a-zA-Z0-9._+-]{1,80}',manifest['technical_version']),'Version technique invalide.')
    require(set(names)==set(manifest['files'])|{'manifest.json','manifest.sig'} and RESERVED<=set(names),'Paquet incomplet ou fichier non déclaré.')
    require(zipped.getinfo('config/wordpress.json').file_size<=2*1024*1024,'Profil WordPress trop volumineux.')
    require(zipped.getinfo(delivery_config.PATH).file_size<=16384,'Description de livraison trop volumineuse.')
    require(isinstance(manifest['versions'],dict) and isinstance(manifest['versions'].get('wordpress'),str) and isinstance(manifest['versions'].get('php'),str),'Versions du paquet invalides.')
    profile=site_profile.parse(json.loads(zipped.read('config/wordpress.json')))
    require(profile['project_id']==manifest['project_id'] and manifest['versions']['wordpress']==profile['wordpress'] and manifest['versions']['php'].startswith(profile['php']+'.'),'Versions du site différentes du profil signé.')
    delivery_config.parse(json.loads(zipped.read(delivery_config.PATH)),manifest['project_id'])
    origin=urlsplit(manifest['source_origin'])
    require(origin.scheme in {'http','https'} and origin.hostname and not origin.username and not origin.password and not origin.path and not origin.query and not origin.fragment,'Origine du site invalide.')
    required={'wordpress/'+name for name in profile['core_files']}
    required|={'wordpress/wp-content/themes/'+theme+'/'+name for theme in {profile['theme'],profile['template']} for name in ['style.css','functions.php']}
    required|={'wordpress/wp-content/plugins/'+name for name in profile['plugins']}
    required.add('wordpress/wp-content/mu-plugins/'+site_profile.LOCAL_PLUGIN)
    require(required<=set(names),'Dépendances du site absentes.')
    from studio_package import canonical_path
    for name,metadata in manifest['files'].items():
        canonical_path(name);require(permitted(name,profile),'Fichier hors contrat natif : '+name)
        content=zipped.read(name)
        require(metadata=={'sha256':digest(content),'size':len(content)},'Empreinte du fichier natif différente : '+name)
        if name.startswith('wordpress/') and name.removeprefix('wordpress/') in profile['core_files']:
            require(metadata['sha256']==profile['core_files'][name.removeprefix('wordpress/')],'Cœur différent de son index signé.')
        target=destination/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content)
    require((destination/'wordpress/wp-content/mu-plugins'/site_profile.LOCAL_PLUGIN).read_bytes()==(ROOT/'runtime/site-local.php').read_bytes(),'Garde locale du site inconnue.')
    site_profile.check_version(destination/'wordpress',profile)
    return manifest


def install(stage,manifest,instance=None,engine=None):
    from starter import StarterRuntime
    from studio_package import restore
    from starter_release import write_state
    from native_runtime import bundle_ready
    require(engine in (None,'native'),'Ce paquet de site nécessite le moteur WordPress intégré.')
    require(bundle_ready(),'Moteur natif absent ou incompatible.')
    delivery=delivery_config.parse(json.loads((stage/delivery_config.PATH).read_text()),manifest['project_id'])
    profile=site_profile.parse(json.loads((stage/'config/wordpress.json').read_text()))
    instance=instance or delivery_config.default_instance(delivery)
    target=StarterRuntime(instance,engine='native')
    require(not target.state.exists(),'Une copie locale existe déjà : aucun remplacement effectué.')
    target.state.mkdir(mode=0o700)
    try:
        shutil.copytree(stage/'wordpress',target.state/'wordpress')
        write_state(target.state/site_profile.PROFILE,profile)
        write_state(target.state/'site.json',delivery_config.local_configuration(delivery,instance))
        target.initialize();target.start_services()
        require(target.wp('core','is-installed',check=False).returncode!=0,'La base cible est déjà installée.')
        restore(target,stage/'database/wordpress.sql')
        target.wp('search-replace',manifest['source_origin'],target.url,'--all-tables-with-prefix','--skip-columns=guid','--precise','--quiet','--skip-plugins','--skip-themes')
        target.wp('eval-file','/opt/studio-starter/create-admin.php')
        target.wp('option','update','admin_email','studio@example.invalid')
        target.wp('rewrite','flush','--hard')
        report=target.report()
        require(report['project_id']==manifest['project_id'] and report['content_revision']==manifest['content_revision'],'La restauration native ne correspond pas au paquet signé.')
        write_state(target.state/'import-receipt.json',{'package_id':manifest['package_id'],'project_id':manifest['project_id'],
            'content_revision':report['content_revision'],'signature_verified':True,'trusted_key_sha256':manifest['signing_key_sha256'],
            'delivery_format':1,'site_id':delivery['site']['id'],'publication_mode':'managed','delivery_sha256':digest(json_bytes(delivery)),
            'package_format':3})
        return target
    except BaseException:
        if target.envfile.exists():target.compose('stop')
        raise
