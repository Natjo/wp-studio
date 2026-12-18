"""Private PHP/MariaDB processes for one WordPress instance; no Docker or host packages."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import time
import urllib.error
import urllib.request

from prototype import ROOT, private_write
from static_build import require, digest, json_bytes

BUNDLE = Path(os.environ.get('STUDIO_NATIVE_ENGINE_DIR', ROOT / '.local/native-engine'))


def bundle_ready(bundle=None):
    bundle = bundle or BUNDLE
    try:
        data = json.loads((bundle / 'bundle.json').read_text())
        return (platform.system() == 'Darwin' and platform.machine() == 'arm64'
                and int(platform.mac_ver()[0].split('.')[0]) >= int(data['minimum_macos'].split('.')[0])
                and data['format'] == 1 and data['platform'] == 'darwin-arm64'
                and all((bundle / name).is_file() for name in ['bin/php', 'bin/mariadbd', 'wp-cli.phar', 'wordpress/wp-load.php']))
    except (OSError, ValueError, KeyError): return False


def new_engine(root=ROOT):
    """Developer-owned preference, never accepted from an imported package."""
    try:
        preference = json.loads((root / '.local/studio/runtime.json').read_text())
        require(set(preference) == {'format', 'engine'} and preference['format'] == 1 and preference['engine'] in {'native', 'docker'}, 'Préférence du moteur local invalide.')
        return preference['engine']
    except FileNotFoundError:
        candidate = BUNDLE if root == ROOT else root / '.local/native-engine'
        return 'native' if bundle_ready(candidate) else 'docker'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(4))
    try:
        private_write(temporary, json_bytes(value).decode())
        os.replace(temporary, path)
    finally: temporary.unlink(missing_ok=True)


def php_string(value): return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'") + "'"


class NativeEngine:
    def __init__(self, runtime):
        self.runtime = runtime
        self.state = runtime.state
        self.folder = self.state / 'native'
        self.bundle = BUNDLE
        self.webroot = self.state / 'wordpress'
        self.database = self.folder / 'database'
        import site_profile
        self.profile = site_profile.load(runtime)
        # Unix sockets have a short OS path limit. Hash the entire instance path.
        self.socket_dir = Path('/private/tmp') / ('wpstudio-' + str(os.getuid()) + '-' + digest(str(self.state.resolve()).encode())[:16])
        self.socket = self.socket_dir / 'db.sock'

    def environment(self, sanitize=False):
        env = {k:v for k,v in os.environ.items() if not k.startswith(('STUDIO_', 'COMPOSE_', 'MYSQL_', 'MARIADB_', 'PHP', 'DYLD_', 'LD_'))}
        env.update(PATH=str(self.bundle / 'bin') + ':/usr/bin:/bin:/usr/sbin:/sbin', PHP_INI_SCAN_DIR='',
                   STUDIO_NATIVE_STATE=str(self.state), STUDIO_URL=self.runtime.url, WP_CLI_CONFIG_PATH='/dev/null', WP_CLI_PACKAGES_DIR=str(self.folder / 'wp-cli-packages'), WP_CLI_CACHE_DIR=str(self.folder / 'wp-cli-cache'))
        if sanitize: env['STUDIO_SANITIZE'] = '1'
        return env

    @contextmanager
    def lock(self):
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.folder / 'process.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX); yield
        finally: os.close(descriptor)

    def initialize(self):
        require(bundle_ready(self.bundle), 'Le moteur WordPress intégré est absent ou incompatible avec ce Mac.')
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700); self.state.chmod(0o700)
        marker = self.state / 'native-runtime.json'
        if marker.exists(): require(json.loads(marker.read_text()) == {'format':1, 'engine':'native'}, 'Moteur local incompatible.')
        elif not getattr(self.runtime, 'native_conversion', False):
            require(not self.runtime.envfile.exists(), 'Conversion directe d’une copie Docker interdite ; utiliser une migration sauvegardée.')
            private_write(marker, json_bytes({'format':1, 'engine':'native'}).decode())
        self.folder.mkdir(exist_ok=True, mode=0o700)
        for name in ['sessions', 'tmp']: (self.folder / name).mkdir(exist_ok=True, mode=0o700)
        if not self.runtime.envfile.exists():
            reserved = set()
            for path in (ROOT / '.local').glob('*/compose.env'):
                reserved.update(re.findall(r'^STUDIO_PORT=(\d+)$', path.read_text(), re.M))
            for _ in range(30):
                with socket.socket() as sock:
                    sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
                if str(port) not in reserved: break
            else: raise RuntimeError('Aucun port local disponible.')
            private_write(self.runtime.envfile, f'STUDIO_PORT={port}\n')
        for name in ['database-password', 'root-password', 'admin-password']:
            if not (self.state / name).exists(): private_write(self.state / name, secrets.token_urlsafe(32))
        if not (self.folder / 'core-ready.json').exists():
            self.webroot.mkdir(exist_ok=True)
            if self.profile:
                import site_profile
                site_profile.check_version(self.webroot, self.profile)
                require(all((self.webroot / name).is_file() and not (self.webroot / name).is_symlink() and digest((self.webroot / name).read_bytes()) == sha for name,sha in self.profile['core_files'].items()), 'Cœur du site incomplet ou modifié avant installation.')
            else:
                shutil.copytree(self.bundle / 'wordpress', self.webroot, dirs_exist_ok=True)
            write(self.folder / 'core-ready.json', {'format': 1})
        self.runtime.content.mkdir(parents=True, exist_ok=True)
        (self.runtime.content / 'uploads').mkdir(exist_ok=True)
        config = self.webroot / 'wp-config.php'
        if not config.exists():
            salts = '\n'.join("define(" + php_string(name) + ', ' + php_string(secrets.token_urlsafe(48)) + ');' for name in
                ['AUTH_KEY','SECURE_AUTH_KEY','LOGGED_IN_KEY','NONCE_KEY','AUTH_SALT','SECURE_AUTH_SALT','LOGGED_IN_SALT','NONCE_SALT'])
            private_write(config, "<?php\n" + "\n".join([
                "define('DB_NAME', 'studio'); define('DB_USER', 'studio');",
                "define('DB_PASSWORD', trim(file_get_contents(" + php_string(self.state / 'database-password') + ")));",
                "define('DB_HOST', " + php_string('localhost:' + str(self.socket)) + ");",
                "define('DB_CHARSET', 'utf8mb4'); define('DB_COLLATE', '');",
                "define('WP_HOME', " + php_string(self.runtime.url) + "); define('WP_SITEURL', WP_HOME);",
                "define('WP_ENVIRONMENT_TYPE', 'local'); define('ENV_LOCAL', true); define('ENV_PROD', false);",
                "define('DISALLOW_FILE_EDIT', true); define('DISALLOW_FILE_MODS', true); define('AUTOMATIC_UPDATER_DISABLED', true);",
                "define('WP_AUTO_UPDATE_CORE', false); define('DISABLE_WP_CRON', true);",
                salts, "$table_prefix = " + php_string(self.profile['table_prefix'] if self.profile else 'wp_') + ";", "if (!defined('ABSPATH')) define('ABSPATH', __DIR__ . '/');",
                "require_once ABSPATH . 'wp-settings.php';", '']))
        ini = self.folder / 'php.ini'
        if not ini.exists():
            private_write(ini, '\n'.join(['memory_limit=512M', 'upload_max_filesize=128M', 'post_max_size=128M', 'max_execution_time=120',
                'display_errors=Off', 'log_errors=On', 'expose_php=Off', 'date.timezone=UTC', 'opcache.enable=0',
                'curl.cainfo=/etc/ssl/cert.pem', 'openssl.cafile=/etc/ssl/cert.pem',
                'session.save_path=' + json.dumps(str(self.folder / 'sessions'), ensure_ascii=False), 'upload_tmp_dir=' + json.dumps(str(self.folder / 'tmp'), ensure_ascii=False),
                'error_log=' + json.dumps(str(self.folder / 'php-errors.log'), ensure_ascii=False), '']))
        for user, secret in [('studio','database-password'), ('root','root-password')]:
            path = self.folder / (user + '.cnf')
            if not path.exists(): private_write(path, f'[client]\nuser={user}\npassword=' + (self.state / secret).read_text().strip() + '\nsocket=' + str(self.socket) + '\n')

    def run(self, args, **kwargs):
        return subprocess.run([str(x) for x in args], cwd=self.webroot, env=self.environment(), timeout=300, **kwargs)

    def sql(self, sql=None, root=False, initial=False, **kwargs):
        executable = self.bundle / 'bin/mariadb'
        arguments = [executable, '--no-defaults', '--protocol=socket', '--socket=' + str(self.socket), '--user=root'] if initial else [executable, '--defaults-file=' + str(self.folder / ('root.cnf' if root else 'studio.cnf')), '--protocol=socket']
        if not root and not initial: arguments.append('studio')
        return self.run(arguments, input=sql, **kwargs)

    def records(self):
        try: return json.loads((self.folder / 'processes.json').read_text())
        except FileNotFoundError: return {}

    def identity(self, pid):
        if not isinstance(pid, int) or pid <= 1: return None
        result = subprocess.run(['/bin/ps','-p',str(pid),'-o','lstart=','-o','command='], capture_output=True, text=True, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else None

    def alive(self, record):
        if not record: return False
        identity = self.identity(record.get('pid'))
        return bool(identity and identity == record.get('identity') and str(self.state) in identity)

    def running(self): return [name for name, record in self.records().items() if self.alive(record)]

    def spawn(self, name, arguments, env=None):
        with (self.folder / (name + '.log')).open('ab') as log:
            process = subprocess.Popen([str(x) for x in arguments], cwd=self.webroot, env=env or self.environment(),
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        for _ in range(30):
            identity = self.identity(process.pid)
            if identity: break
            if process.poll() is not None: raise RuntimeError('Le moteur local n’a pas démarré : consulter son diagnostic.')
            time.sleep(.05)
        require(identity and str(self.state) in identity, 'Identité du processus local non confirmée.')
        records = self.records(); records[name] = {'pid':process.pid, 'identity':identity}
        write(self.folder / 'processes.json', records)

    def start_database(self):
        if 'database' in self.running(): return
        self.socket_dir.mkdir(mode=0o700, exist_ok=True)
        info = self.socket_dir.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'Répertoire de socket local non privé.')
        fresh = not self.database.exists()
        if fresh:
            # The upstream shell helper splits an absolute --basedir at spaces.
            # Run from the fixed bundle with relative paths, including inside .app.
            result = subprocess.run(['/bin/sh', 'bin/mariadb-install-db', '--no-defaults', '--basedir=.',
                '--datadir=' + str(self.database), '--auth-root-authentication-method=normal', '--skip-test-db', '--skip-networking'],
                cwd=self.bundle, env=self.environment(), capture_output=True, text=True, timeout=300)
            if result.returncode:
                private_write(self.folder / ('database-init-' + secrets.token_hex(4) + '.log'), result.stdout + '\n' + result.stderr)
                raise RuntimeError('Initialisation MariaDB intégrée échouée ; le diagnostic local est conservé.')
        else: require((self.folder / 'database-ready.json').is_file(), 'Initialisation MariaDB interrompue ; copie conservée pour diagnostic.')
        self.spawn('database', [self.bundle / 'bin/mariadbd', '--no-defaults', '--basedir=' + str(self.bundle),
            '--datadir=' + str(self.database), '--socket=' + str(self.socket), '--pid-file=' + str(self.folder / 'mariadb.pid'),
            '--skip-networking', '--skip-name-resolve', '--plugin-dir=' + str(self.bundle / 'lib/plugin'),
            '--log-error=' + str(self.folder / 'mariadb-errors.log'), '--innodb-buffer-pool-size=64M', '--max-connections=30'])
        for _ in range(150):
            try:
                result = self.sql('SELECT 1;', root=True, initial=fresh, capture_output=True, text=True)
                if result.returncode == 0: break
            except (OSError, subprocess.SubprocessError): pass
            if 'database' not in self.running(): raise RuntimeError('MariaDB intégré s’est arrêté ; consultez son diagnostic local.')
            time.sleep(.1)
        else: raise RuntimeError('MariaDB intégré ne répond pas.')
        if fresh:
            dbpassword = (self.state / 'database-password').read_text().strip(); rootpassword = (self.state / 'root-password').read_text().strip()
            require(re.fullmatch(r'[A-Za-z0-9_-]+', dbpassword) and re.fullmatch(r'[A-Za-z0-9_-]+', rootpassword), 'Secret local mal formé.')
            sql = "CREATE DATABASE studio CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n" + "CREATE USER 'studio'@'localhost' IDENTIFIED BY '" + dbpassword + "';\nGRANT ALL ON studio.* TO 'studio'@'localhost';\nALTER USER 'root'@'localhost' IDENTIFIED BY '" + rootpassword + "';\n"
            result = self.sql(sql, initial=True, capture_output=True, text=True)
            require(result.returncode == 0, 'Configuration de la base locale échouée.')
            write(self.folder / 'database-ready.json', {'format':1})

    def start(self, services=('database', 'wordpress')):
        self.initialize()
        with self.lock():
            if 'database' in services or 'wordpress' in services: self.start_database()
            if 'wordpress' in services and 'wordpress' not in self.running():
                env = self.environment(); env['PHP_CLI_SERVER_WORKERS'] = '4'
                self.spawn('wordpress', [self.bundle / 'bin/php', '-c', self.folder / 'php.ini', '-S', self.runtime.url.removeprefix('http://'),
                    '-t', self.webroot, self.bundle / 'router.php'], env=env)
                for _ in range(100):
                    try:
                        # A fresh imported database redirects to the WP installer; redirects are harmless here.
                        with urllib.request.urlopen(self.runtime.url + '/wp-login.php', timeout=2) as response:
                            if response.status == 200: return
                    except (OSError, urllib.error.URLError): pass
                    if 'wordpress' not in self.running(): raise RuntimeError('Le serveur WordPress intégré s’est arrêté ; consultez son diagnostic.')
                    time.sleep(.1)
                raise RuntimeError('WordPress intégré ne répond pas.')

    def stop(self, services=('wordpress', 'database')):
        with self.lock():
            records = self.records()
            for name in ['wordpress', 'database']:
                if name not in services: continue
                record = records.get(name)
                if self.alive(record):
                    pid = record['pid']
                    require(os.getpgid(pid) == pid, 'Groupe du processus local inattendu : arrêt refusé.')
                    os.killpg(pid, signal.SIGTERM)
                    for _ in range(150):
                        if not self.alive(record): break
                        time.sleep(.1)
                    require(not self.alive(record), 'Le moteur local termine encore son arrêt ; réessayez.')
                records.pop(name, None)
            write(self.folder / 'processes.json', records)
            if not self.running():
                try: self.socket_dir.rmdir()
                except OSError: pass

    def compose(self, *args, capture=False, input=None, check=True):
        command = args[0] if args else ''
        services = tuple(x for x in args[1:] if x in {'wordpress','database'}) or ('wordpress','database')
        if command == 'ps': output = '\n'.join(self.running()) + '\n'
        elif command in {'start','up'}: self.start(services); output = ''
        elif command in {'stop','down'}: self.stop(services); output = ''
        else: raise RuntimeError('Opération Docker non applicable au moteur intégré.')
        return subprocess.CompletedProcess(['native', *args], 0, output, '')

    def wp_args(self, args):
        arguments = list(args)
        if arguments and arguments[0] == 'eval-file' and len(arguments) > 1 and arguments[1].startswith('/opt/studio-starter/'):
            name = arguments[1].removeprefix('/opt/studio-starter/')
            require(Path(name).name == name and (self.bundle / 'helpers' / name).is_file(), 'Script WordPress non approuvé.')
            arguments[1] = str(self.bundle / 'helpers' / name)
        return [self.bundle / 'bin/php', '-c', self.folder / 'php.ini', self.bundle / 'wp-cli.phar', '--path=' + str(self.webroot), '--no-color', *arguments]

    def wp(self, *args, input=None, check=True):
        result = self.run(self.wp_args(args), input=input, capture_output=True, text=True)
        if check and result.returncode:
            message = (result.stderr + result.stdout)[-2500:]
            for name in ['admin-password','database-password','root-password']:
                message = message.replace((self.state / name).read_text().strip(), '[secret local masqué]')
            raise RuntimeError(message)
        return result

    def cli_io(self, args, source=None, destination=None, sanitize=False):
        require(not sanitize or self.state.name.startswith('starter-sanitize-'), 'Nettoyage interdit sur une instance éditoriale.')
        if args[:2] == ['db','export']:
            arguments = [self.bundle / 'bin/mariadb-dump', '--defaults-file=' + str(self.folder / 'studio.cnf'), '--protocol=socket',
                '--single-transaction', '--skip-comments', '--skip-add-locks', '--hex-blob', 'studio']
        elif args[:2] == ['db','import']:
            arguments = [self.bundle / 'bin/mariadb', '--defaults-file=' + str(self.folder / 'studio.cnf'), '--protocol=socket', 'studio']
        else: arguments = self.wp_args(args)
        result = subprocess.run([str(x) for x in arguments], cwd=self.webroot, env=self.environment(sanitize), stdin=source,
            stdout=destination or subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        require(result.returncode == 0, 'Opération locale WP-CLI/SQL échouée ; consultez le diagnostic du moteur.')
        return result
