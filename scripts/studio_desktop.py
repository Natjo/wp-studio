#!/usr/bin/env python3
"""Build and open the local macOS development app. Requires this workspace's toolchain."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
from prototype import ROOT

parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--build-only', action='store_true'); parser.add_argument('--offline', action='store_true')
args = parser.parse_args()
if sys.platform != 'darwin': raise SystemExit('Cette première version desktop cible macOS.')
env = {**os.environ, 'CARGO_TARGET_DIR': str(ROOT / '.local/desktop-target'), 'STUDIO_PYTHON': sys.executable}
command = ['cargo', 'build', '--manifest-path', str(ROOT / 'src-tauri/Cargo.toml')]
if args.offline: command.append('--offline')
subprocess.run(command, cwd=ROOT, env=env, check=True)
app = ROOT / '.local/WP Static Studio.app'
binary = app / 'Contents/MacOS/wp-static-studio'; binary.parent.mkdir(parents=True, exist_ok=True)
# Replacing the inode avoids macOS retaining an executable/signature mapping from
# the running version, and leaves an already-open editor process untouched.
with tempfile.NamedTemporaryFile(dir=binary.parent, delete=False) as stream:
    temporary = Path(stream.name)
try:
    shutil.copy2(ROOT / '.local/desktop-target/debug/wp-static-studio', temporary)
    os.replace(temporary, binary)
finally:
    temporary.unlink(missing_ok=True)
# The PHP/MariaDB binaries are application resources, not host installations.
engine = ROOT / '.local/native-engine'
if (engine / 'bundle.json').is_file():
    destination = app / 'Contents/Resources/engine'
    manifest = (engine / 'bundle.json').read_bytes()
    if not (destination / 'bundle.json').is_file() or (destination / 'bundle.json').read_bytes() != manifest:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='engine-', dir=destination.parent) as stage:
            staged = Path(stage) / 'engine'; shutil.copytree(engine, staged)
            if destination.exists():
                # Preserve a running app's old resource paths by updating only when
                # all native instances are stopped; never kill the user's editor.
                from starter import StarterRuntime
                for marker in (ROOT / '.local').glob('*/native-runtime.json'):
                    if StarterRuntime(marker.parent.name).native_engine().running():
                        raise SystemExit('Arrêtez les copies natives avant de mettre à jour leur moteur embarqué.')
                shutil.rmtree(destination)
            os.rename(staged, destination)
with (app / 'Contents/Info.plist').open('wb') as stream:
    plistlib.dump({'CFBundleExecutable': 'wp-static-studio', 'CFBundleIdentifier': 'fr.lonsdale.wp-static-studio.dev',
        'CFBundleName': 'WP Static Studio', 'CFBundleDisplayName': 'WP Static Studio', 'CFBundlePackageType': 'APPL',
        'CFBundleShortVersionString': '0.1.0', 'NSHighResolutionCapable': True, 'LSMinimumSystemVersion': '14.0'}, stream)
subprocess.run(['codesign', '--force', '--sign', '-', str(app)], check=True)
print('Application locale : ' + str(app), flush=True)
if not args.build_only: subprocess.run(['open', str(app)], check=True)
