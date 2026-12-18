#!/usr/bin/env python3
"""Agency-only capture of an existing local WordPress, without changing its source."""
import argparse
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import uuid
import zipfile

from prototype import ROOT, private_write
from static_build import require, digest, json_bytes
from starter import StarterRuntime
from starter_release import write_state
from studio_package import signing_keys, private_file, verify_package, dump, restore, MAX_TOTAL, MAX_FILE
import delivery_config
import native_package
import site_profile
import source_snapshot

SECURITY={'wps-hide-login','wps-limit-login'}


def command(container,*args,output=None):
    return subprocess.run(['docker','exec',container,'wp','--allow-root','--path=/var/www/html',*args],
        stdout=output or subprocess.PIPE,stderr=subprocess.PIPE,timeout=300,check=True)


def metadata(container):
    prefix=command(container,'config','get','table_prefix','--type=variable').stdout.decode().strip()
    require(re.fullmatch(r'[A-Za-z0-9_]{1,32}',prefix),'Préfixe source invalide.')
    result=command(container,'db','query',f"SELECT JSON_OBJECTAGG(option_name, option_value) FROM {prefix}options WHERE option_name IN ('home','siteurl','stylesheet','template','active_plugins','blogname')",'--skip-column-names','--raw')
    return prefix,json.loads(result.stdout)


def source_dump(container,path):
    with private_file(path) as output:
        command(container,'db','export','-','--single-transaction','--skip-comments','--skip-add-locks','--hex-blob','--quiet','--skip-plugins','--skip-themes',output=output)
    require(0<path.stat().st_size<=MAX_FILE,'SQL source absent ou trop volumineux.')


def payload(web,profile):
    files={}
    candidates=[]
    for name in profile['core_files']:candidates.append(web/name)
    for theme in {profile['theme'],profile['template']}:candidates.extend((web/'wp-content/themes'/theme).rglob('*'))
    for name in {plugin.split('/')[0] for plugin in profile['plugins']}:candidates.extend((web/'wp-content/plugins'/name).rglob('*'))
    candidates.extend((web/'wp-content/uploads').rglob('*'))
    for path in candidates:
        if not path.is_file():continue
        require(not path.is_symlink(),'Lien symbolique source non pris en charge.')
        name='wordpress/'+path.relative_to(web).as_posix()
        if '/uploads/wpml/' in name:continue
        if not native_package.permitted(name,profile):continue
        files[name]={'sha256':digest(path.read_bytes()),'size':path.stat().st_size}
    require(len(files)<29000 and sum(item['size'] for item in files.values())<MAX_TOTAL-20*1024*1024,'Site hors limites du paquet initial.')
    return files


def export(source,container,name,identifier,origin,allow_test_snapshot=False):
    source=source.resolve();web=source/'web'
    inspect=json.loads(subprocess.run(['docker','inspect',container],capture_output=True,check=True).stdout)[0]
    require(inspect['State']['Running'] and any(Path(m['Source']).resolve()==web and m['Destination']=='/var/www/html' for m in inspect['Mounts']),'Le conteneur ne correspond pas au projet source.')
    prefix,options=metadata(container)
    require(options['home']==options['siteurl'],'WordPress installé dans un sous-répertoire non pris en charge.')
    require(not (web/'wp-content/mu-plugins').exists() or not any((web/'wp-content/mu-plugins').iterdir()),'Examiner les extensions indispensables avant de capturer les mu-plugins source.')
    version=re.search(r"\$wp_version\s*=\s*'([^']+)'",(web/'wp-includes/version.php').read_text()).group(1)
    plugins=re.findall(r's:\d+:"([^\"]+\.php)";',options['active_plugins'])
    plugins=[p for p in plugins if p.split('/')[0] not in SECURITY]
    registry=ROOT/'.local/source-projects';registry.mkdir(parents=True,exist_ok=True,mode=0o700)
    identity=registry/(digest(str(source).encode())[:24]+'.json')
    if identity.exists():project=json.loads(identity.read_text())['project_id']
    else:
        project=str(uuid.uuid4());write_state(identity,{'project_id':project,'source':str(source),'site_id':identifier})
    core={p.relative_to(web).as_posix():digest(p.read_bytes()) for p in web.rglob('*') if p.is_file() and site_profile.core_allowed(p.relative_to(web).as_posix())}
    profile=site_profile.parse({'profile_format':1,'wordpress':version,'php':'8.3','table_prefix':prefix,'theme':options['stylesheet'],
        'template':options['template'],'plugins':plugins,'project_id':project,'core_files':core})
    delivery=delivery_config.parse({'delivery_format':1,'agency_id':'agency-main','service_id':delivery_config.SERVICE,'project_id':project,
        'site':{'id':identifier,'name':name,'subtitle':name,'public_origin':origin,'environment':'local','environments':{'local':identifier}},
        'runtime_format':1,'access_policy':'membership-required-v1'})
    commit=subprocess.run(['git','-C',str(source),'rev-parse','HEAD'],capture_output=True,text=True,check=True).stdout.strip()
    print('Capture en lecture seule : '+name+' — WordPress '+version,flush=True)
    before=payload(web,profile)
    print(f"Fichiers à capturer : {len(before)}, {sum(x['size'] for x in before.values())/1024/1024:.1f} Mio.",flush=True)
    scratch=StarterRuntime('starter-sanitize-'+secrets.token_hex(4),engine='native')
    require(not scratch.state.exists(),'Copie temporaire déjà présente.')
    scratch.state.mkdir(mode=0o700)
    packages=ROOT/'.local/packages';packages.mkdir(exist_ok=True,mode=0o700)
    try:
        raw=scratch.state/'source.sql';source_dump(container,raw);source_hash=digest(raw.read_bytes())
        print('Copie du code et des médias dans le stockage privé de Studio…',flush=True)
        for entry in before:
            relative=entry.removeprefix('wordpress/');target=scratch.state/entry;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(web/relative,target)
        guard=scratch.content/'mu-plugins'/site_profile.LOCAL_PLUGIN;guard.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/'runtime/site-local.php',guard)
        write_state(scratch.state/site_profile.PROFILE,profile)
        scratch.initialize();scratch.start_services();restore(scratch,raw)
        # Do this before loading any project plugin: the source's hidden login URL
        # and login throttling do not belong in the receiving local installation.
        serialized='a:'+str(len(plugins))+':{'+''.join(f'i:{i};s:{len(p)}:"{p}";' for i,p in enumerate(plugins))+'}'
        result=scratch.native_engine().sql(f"UPDATE {prefix}options SET option_value='{serialized}' WHERE option_name='active_plugins';",capture_output=True,text=True)
        require(result.returncode==0,'Configuration des extensions locales échouée.')
        snapshot=scratch.native_engine().sql(source_snapshot.query(prefix),capture_output=True,text=True)
        require(snapshot.returncode==0,'Empreinte de capture non disponible.')
        snapshot_fingerprint=snapshot.stdout.strip().splitlines()[-1]
        scratch.wp('search-replace',options['home'],scratch.url,'--all-tables-with-prefix','--skip-columns=guid','--precise','--quiet','--skip-plugins','--skip-themes')
        print('Nettoyage des comptes, sessions, licences et journaux sur la copie uniquement…',flush=True)
        scratch.cli_io(['eval-file',str(ROOT/'runtime/site-sanitize.php'),'--skip-plugins','--skip-themes'],sanitize=True)
        # Load the actual theme/plugins once before final sanitization. Private
        # runtime tokens possibly generated by them are then removed again.
        report=scratch.report()
        scratch.cli_io(['eval-file',str(ROOT/'runtime/site-sanitize.php'),'--skip-plugins','--skip-themes'],sanitize=True)
        tree=scratch.state/'package';tree.mkdir()
        (tree/'database').mkdir();dump(scratch,tree/'database/wordpress.sql')
        sql=(tree/'database/wordpress.sql').read_bytes()
        require(not re.search(rb'(?:\$P\$[A-Za-z0-9./]{20}|\$wp\$2[aby]\$|session_tokens)',sql),'Un compte ou une session source subsiste dans le paquet.')
        for secret in ['database-password','root-password','admin-password']:
            require((scratch.state/secret).read_bytes() not in sql,'Secret local détecté dans le SQL livré.')
        print('Assemblage du paquet complet signé…',flush=True)
        for entry in before:
            target=tree/entry;target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(scratch.state/entry,target)
        target=tree/'wordpress/wp-content/mu-plugins'/site_profile.LOCAL_PLUGIN;target.parent.mkdir(exist_ok=True);shutil.copyfile(guard,target)
        (tree/'config').mkdir();(tree/'config/wordpress.json').write_bytes(json_bytes(profile));(tree/delivery_config.PATH).write_bytes(json_bytes(delivery))
        files={p.relative_to(tree).as_posix():{'sha256':digest(p.read_bytes()),'size':p.stat().st_size} for p in sorted(tree.rglob('*')) if p.is_file()}
        require(sum(x['size'] for x in files.values())<=MAX_TOTAL and len(files)<=29998,'Paquet natif trop volumineux.')
        key,public=signing_keys();package_id=str(uuid.uuid4())
        manifest={'format_version':3,'package_type':'full','package_id':package_id,'project_id':project,'technical_version':'site-'+digest(json_bytes({n:m for n,m in before.items() if '/uploads/' not in n}))[:16],
            'git_commit':commit,'runtime_format':1,'versions':report['runtime'],'content_revision':report['content_revision'],
            'source_origin':scratch.url,'signing_key_sha256':digest(public.read_bytes()),'files':files}
        (tree/'manifest.json').write_bytes(json_bytes(manifest))
        subprocess.run(['openssl','dgst','-sha256','-sign',str(key),'-out',str(tree/'manifest.sig'),str(tree/'manifest.json')],capture_output=True,check=True)
        staged=scratch.state/'site.tmp'
        with private_file(staged) as stream,zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as archive:
            for path in sorted(tree.rglob('*')):
                if path.is_file():archive.write(path,path.relative_to(tree).as_posix())
        print('Vérification de la signature et de tous les fichiers…',flush=True)
        with tempfile.TemporaryDirectory(dir=packages) as temporary:verify_package(staged,public,Path(temporary))
        source_files_unchanged=payload(web,profile)==before
        require(source_files_unchanged or allow_test_snapshot,'Les fichiers source ont changé pendant la capture ; paquet refusé.')
        current=command(container,'db','query',source_snapshot.query(prefix),'--skip-column-names','--raw').stdout.decode().strip()
        source_editorial_unchanged=current==snapshot_fingerprint
        require(source_editorial_unchanged or allow_test_snapshot,'Les contenus ou comptes source ont changé pendant la capture ; paquet refusé.')
        destination=packages/(identifier+'-'+package_id+'.wpstudio');shutil.copyfile(staged,destination);destination.chmod(0o600)
        write_state(registry/(identifier+'-last-export.json'),{'package':str(destination),'project_id':project,'package_id':package_id,'files':len(files),
            'source_files_unchanged':source_files_unchanged,'source_editorial_and_accounts_unchanged':source_editorial_unchanged,'test_snapshot':allow_test_snapshot,'source_modified':False,'publication_performed':False})
        print('Paquet signé et vérifié : '+str(destination),flush=True)
        return destination
    finally:
        if scratch.envfile.exists():scratch.compose('stop')
        # Failed captures remain private for diagnostics; never silently overwrite them.
        if 'destination' in locals():shutil.rmtree(scratch.state)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--container',required=True)
    parser.add_argument('--name',required=True);parser.add_argument('--site-id',required=True);parser.add_argument('--public-origin',required=True)
    parser.add_argument('--allow-test-snapshot',action='store_true',help='Autorisation explicite de livrer la capture de test sans les changements source ultérieurs.')
    args=parser.parse_args();export(args.source,args.container,args.name,args.site_id,args.public_origin,args.allow_test_snapshot)
