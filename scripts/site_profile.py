"""Signed native WordPress profiles, separate from the pinned starter fixture."""
import json
from pathlib import Path
import re
from static_build import require

SLUG = re.compile(r'[a-z0-9][a-z0-9_-]{0,99}')
PROFILE = 'wordpress-profile.json'
LOCAL_PLUGIN = 'studio-site-local.php'


def parse(value):
    require(isinstance(value, dict) and set(value) == {'profile_format','wordpress','php','table_prefix','theme','template','plugins','project_id','core_files'}, 'Profil WordPress invalide.')
    require(type(value['profile_format']) is int and value['profile_format'] == 1 and isinstance(value['wordpress'],str) and re.fullmatch(r'\d+\.\d+(?:\.\d+)?',value['wordpress']) and value['php'] == '8.3', 'Version du profil WordPress incompatible.')
    require(re.fullmatch(r'[A-Za-z0-9_]{1,32}',value['table_prefix']), 'Préfixe de tables invalide.')
    require(all(isinstance(value[k],str) and SLUG.fullmatch(value[k]) for k in ['theme','template']), 'Thème du profil invalide.')
    import uuid
    require(str(uuid.UUID(value['project_id'])) == value['project_id'], 'Projet du profil invalide.')
    require(isinstance(value['plugins'], list) and len(value['plugins']) <= 80 and len(value['plugins']) == len(set(value['plugins'])), 'Extensions du profil invalides.')
    for plugin in value['plugins']:
        require(isinstance(plugin,str) and re.fullmatch(r'[a-z0-9][a-z0-9_-]*/[a-zA-Z0-9_.-]+\.php',plugin), 'Entrée d’extension invalide.')
    require(isinstance(value['core_files'],dict) and 1000 <= len(value['core_files']) <= 10000, 'Cœur WordPress incomplet.')
    for name,sha in value['core_files'].items():
        require(core_allowed(name) and isinstance(sha,str) and re.fullmatch(r'[a-f0-9]{64}',sha), 'Fichier du cœur WordPress invalide.')
    require({'index.php','wp-load.php','wp-settings.php','wp-login.php','wp-includes/version.php'} <= set(value['core_files']), 'Fichiers WordPress essentiels absents.')
    return value


def core_allowed(name):
    path=Path(name)
    if not name or '\\' in name or path.is_absolute() or any(p in {'','..','.'} or p.startswith('.') for p in path.parts):return False
    if path.parts[0] in {'wp-admin','wp-includes'}:return True
    return len(path.parts)==1 and (name in {'index.php','license.txt','readme.html','xmlrpc.php'} or (name.startswith('wp-') and name.endswith('.php') and not name.startswith('wp-config')))


def load(runtime):
    path=runtime.state/PROFILE
    if not path.exists():return None
    require(not path.is_symlink(),'Profil WordPress lié interdit.')
    return parse(json.loads(path.read_text()))


def allowed(name, profile):
    if not name.startswith('wordpress/'):return False
    relative=name.removeprefix('wordpress/')
    if relative in profile['core_files']:return True
    if not relative.startswith('wp-content/'):return False
    content=relative.removeprefix('wp-content/')
    if content == 'mu-plugins/'+LOCAL_PLUGIN:return True
    roots={'themes/'+profile['theme'], 'themes/'+profile['template']}
    roots|={'plugins/'+plugin.split('/')[0] for plugin in profile['plugins']}
    if any(content.startswith(root+'/') for root in roots):return True
    return content.startswith('uploads/') and not any(p.startswith('.') for p in Path(content).parts) and Path(content).suffix.lower() in {'.jpg','.jpeg','.png','.webp','.avif','.gif','.svg','.ico','.webm','.mp4','.pdf','.txt','.mo','.po','.json'}


def check_version(root, profile):
    value=(root/'wp-includes/version.php').read_text()
    match=re.search(r"\$wp_version\s*=\s*'([^']+)'",value)
    require(match and match.group(1)==profile['wordpress'],'Cœur WordPress différent du profil signé.')
