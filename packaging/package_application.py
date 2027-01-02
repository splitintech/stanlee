#!/usr/bin/env python3
"""Deploy a pinned native build into an experimental, relocatable application archive."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile


def run(*args):
    return subprocess.check_output(list(map(str,args)),text=True,stderr=subprocess.STDOUT).strip()


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def copy_notices(source,destination):
    destination.mkdir(parents=True,exist_ok=True)
    for pattern in ('LICENSE*','COPYING*','NOTICE*','AUTHORS*'):
        for p in source.glob(pattern):
            if p.is_file():shutil.copy2(p,destination/p.name)


def install_tool(source, target):
    """Replace only this staged directory entry, never a stale symlink target."""
    if target.is_symlink() or target.is_file():target.unlink()
    shutil.copy2(source,target)


def macho(path):
    if not path.is_file() or path.is_symlink():return False
    with path.open('rb') as f:magic=f.read(4)
    return magic in (b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xca\xfe\xba\xbe',b'\xbe\xba\xfe\xca',b'\xca\xfe\xba\xbf')


def mac_dependencies(bundle):
    """Resolve non-system dylibs and rewrite dependencies relative to the bundle."""
    frameworks=bundle/'Contents/Frameworks';frameworks.mkdir(exist_ok=True)
    cli_root=bundle/'Contents/MacOS/plugins';cli_libraries=cli_root/'lib';cli_libraries.mkdir(exist_ok=True)
    inventory={};done=set();sources={}
    while True:
        files=[p for p in bundle.rglob('*') if macho(p) and p not in done]
        if not files:break
        for binary in files:
            done.add(binary)
            library_root=cli_libraries if binary.is_relative_to(cli_root) else frameworks
            identities = run('otool', '-D', binary).splitlines()[1:]
            identity = identities[0] if identities else None
            references = run('otool', '-L', binary).splitlines()
            if identity and identity.startswith('/'):
                if binary.is_relative_to(library_root):
                    identity_path = '@rpath/' + binary.relative_to(library_root).as_posix()
                else:
                    identity_path = '@loader_path/' + binary.name
                run('install_name_tool', '-id', identity_path, binary)
            for line in references:
                if not line.startswith('\t'):continue
                dependency=line.strip().split(' (compatibility')[0]
                if dependency == identity:continue
                if dependency.startswith('@rpath/') or '/Frameworks/' in dependency and dependency.startswith('@executable_path/'):
                    suffix=dependency.removeprefix('@rpath/') if dependency.startswith('@rpath/') else dependency.split('/Frameworks/',1)[1]
                    deployed=library_root/suffix
                    if not deployed.is_file():raise RuntimeError('Unresolved packaged loader dependency: '+dependency)
                    run('install_name_tool','-change',dependency,'@loader_path/'+os.path.relpath(deployed,binary.parent),binary)
                    continue
                if not dependency.startswith('/') or dependency.startswith(('/System/','/usr/lib/')):continue
                parts = Path(dependency).parts
                framework = next((index for index, part in enumerate(parts) if part.endswith('.framework')), None)
                if framework is not None:
                    deployed = library_root.joinpath(*parts[framework:])
                    if not deployed.is_file() or not deployed.resolve().is_relative_to(library_root.resolve()):
                        raise RuntimeError('Qt framework was not deployed: ' + dependency)
                    relative = os.path.relpath(deployed, binary.parent)
                    run('install_name_tool', '-change', dependency, '@loader_path/' + relative, binary)
                    continue
                source=Path(dependency).resolve(strict=True)
                target=library_root/source.name
                if target in sources and sources[target]!=source:raise RuntimeError('Conflicting dylib basename: '+source.name)
                sources[target]=source
                if not target.exists():
                    shutil.copy2(source,target)
                    run('install_name_tool','-id','@rpath/'+target.name,target)
                    parts=source.parts
                    if 'Cellar' in parts:
                        index=parts.index('Cellar');formula,version=parts[index+1:index+3]
                        copy_notices(Path(*parts[:index+3]),bundle/'Contents/Resources/stanlee/dependencies'/formula)
                        inventory[formula]={'version':version,'source':'https://github.com/Homebrew/homebrew-core','library':source.name}
                relative=os.path.relpath(target,binary.parent)
                run('install_name_tool','-change',dependency,'@loader_path/'+relative,binary)
    # Loader paths must be relocatable; unresolved build-machine dependencies fail packaging.
    for binary in done:
        for line in run('otool','-L',binary).splitlines():
            if not line.startswith('\t'):continue
            dependency=line.strip().split(' (compatibility')[0]
            if dependency.startswith('/') and not dependency.startswith(('/System/','/usr/lib/')):
                raise RuntimeError('Nonrelocatable dependency: '+dependency)
    # Modifying load commands invalidates any inherited ad-hoc signatures.
    for binary in sorted(done,key=lambda p:len(p.parts),reverse=True):
        run('codesign','--force','--sign','-',binary)
    run('codesign','--force','--deep','--sign','-',bundle)
    return inventory


def linux_dependencies(root,qt):
    libraries=root/'lib';libraries.mkdir(exist_ok=True)
    for name in ('platforms','imageformats','multimedia','tls','platformthemes','networkinformation'):
        source=qt.parent/'plugins'/name
        if source.is_dir():shutil.copytree(source,root/'plugins'/name,dirs_exist_ok=True)
    done=set();original_hashes={}
    base=re.compile(r'^(?:ld-linux|lib(?:c|m|dl|rt|pthread|resolv|util)\.so)')
    while True:
        candidates=[p for p in root.rglob('*') if p.is_file() and p not in done]
        pending=[]
        for p in candidates:
            with p.open('rb') as f:
                if f.read(4)==b'\x7fELF':pending.append(p)
            done.add(p)
        if not pending:break
        for binary in pending:
            for line in run('ldd',binary).splitlines():
                if 'not found' in line:raise RuntimeError('Missing runtime library: '+line)
                match=re.search(r'=>\s+(/\S+)',line)
                if not match:continue
                soname=Path(match.group(1)).name
                source=Path(match.group(1)).resolve()
                if base.match(source.name):continue
                target=libraries/soname
                if target.exists():
                    if source==target.resolve():continue
                    # patchelf changes copied bytes; compare against the original
                    # source hash retained before rewriting its loader paths.
                    if original_hashes[target]!=sha(source):raise RuntimeError('Conflicting library basename: '+source.name)
                else:
                    original_hashes[target]=sha(source);shutil.copy2(source,target)
            relative=os.path.relpath(libraries,binary.parent)
            run('patchelf','--set-rpath','$ORIGIN/'+relative,binary)
    (root/'bin/qt.conf').write_text('[Paths]\nPrefix=..\nPlugins=plugins\nLibraries=lib\nTranslations=translations\n')
    (root/'stanlee-native').write_text('#!/bin/sh\nset -eu\nroot=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\nexport LD_LIBRARY_PATH="$root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\nexport QT_PLUGIN_PATH="$root/plugins"\nexec "$root/bin/pencil2d-stanlee" "$@"\n')
    (root/'stanlee-native').chmod(0o755)


def wheel_manifest(wheel, native):
    registry = native / 'app/data/automation-operations.json'
    with zipfile.ZipFile(wheel) as archive:
        # The wheel may be built on Linux and validated against a Windows checkout.
        packaged = archive.read('stanlee/operations.json').replace(b'\r\n', b'\n')
        pinned = registry.read_bytes().replace(b'\r\n', b'\n')
        if packaged != pinned:
            raise RuntimeError('Wheel operation registry differs from the pinned native bridge')
    return {'name': wheel.name, 'sha256': sha(wheel)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,required=True)
    parser.add_argument('--application',type=Path,required=True)
    parser.add_argument('--qt-bin',type=Path,required=True)
    parser.add_argument('--encoder',type=Path,required=True)
    parser.add_argument('--wheel',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--architecture',choices=['arm64','x86_64'],required=True)
    parser.add_argument('--license-dir',type=Path,action='append',default=[])
    parser.add_argument('--encoder-manifest',type=Path)
    args=parser.parse_args()
    validator=args.encoder.parent/('ffprobe.exe' if sys.platform=='win32' else 'ffprobe')
    if not validator.is_file():raise RuntimeError('The encoder distribution must also include ffprobe')
    repository=Path(__file__).resolve().parents[1]
    build=json.loads((repository/'build-manifest.json').read_text())
    revision=run('git','-C',args.native,'rev-parse','HEAD')
    if revision!=build['fork_revision']:raise RuntimeError('Native source differs from the immutable package pin')
    if run('git','-C',args.native,'status','--porcelain','--untracked-files=no'):raise RuntimeError('Native source has uncommitted changes')
    wheel=wheel_manifest(args.wheel,args.native)
    encoder_build=None
    if args.encoder_manifest:
        encoder_build=json.loads(args.encoder_manifest.read_text())
        if encoder_build['architecture']!=args.architecture:raise RuntimeError('Encoder architecture differs from package target')
        for name,path in [('bin/ffmpeg',args.encoder),('bin/ffprobe',validator)]:
            if encoder_build['files'].get(name)!=sha(path):raise RuntimeError('Encoder bytes differ from source-build receipt')
    qmake = args.qt_bin / ('qmake.exe' if sys.platform == 'win32' else 'qmake')
    version = run(qmake, '-query', 'QT_VERSION')
    qt_plugins = Path(run(qmake, '-query', 'QT_INSTALL_PLUGINS'))
    encoder_info=run(args.encoder,'-version')
    if '--enable-nonfree' in encoder_info:raise RuntimeError('Nonredistributable FFmpeg configuration is not permitted')
    args.output.mkdir(parents=True,exist_ok=True)
    system={'darwin':'macos','win32':'windows'}.get(sys.platform,'linux')
    label=f'stanlee-experimental-{system}-{args.architecture}-{revision[:12]}'
    with tempfile.TemporaryDirectory(prefix='stanlee-package-') as folder:
        root=Path(folder)/label;root.mkdir()
        dependencies={}
        if system=='macos':
            bundle=root/'Pencil2D-Stanlee.app';shutil.copytree(args.application,bundle,symlinks=True)
            executable=bundle/'Contents/MacOS/pencil2d-stanlee'
            plugins=executable.parent/'plugins'
            if not executable.parent.resolve().is_relative_to(bundle.resolve()):raise RuntimeError('Application executable directory leaves the staged bundle')
            if plugins.is_symlink():plugins.unlink()
            plugins.mkdir(exist_ok=True)
            install_tool(args.encoder,plugins/'ffmpeg');install_tool(validator,plugins/'ffprobe')
            for link in bundle.rglob('*'):
                if link.is_symlink() and not link.resolve().is_relative_to(bundle.resolve()):raise RuntimeError('Application link leaves the staged bundle: '+str(link))
            offscreen=bundle/'Contents/PlugIns/platforms/libqoffscreen.dylib'
            offscreen.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(qt_plugins/'platforms/libqoffscreen.dylib',offscreen)
            run(args.qt_bin/'macdeployqt',bundle,'-always-overwrite','-no-strip','-executable='+str(offscreen))
            dependencies=mac_dependencies(bundle)
            for binary in bundle.rglob('*'):
                if macho(binary) and args.architecture not in run('lipo','-archs',binary).split():
                    raise RuntimeError('Runtime dependency lacks required architecture: '+str(binary))
        elif system=='windows':
            executable=root/'pencil2d-stanlee.exe';shutil.copy2(args.application,executable)
            plugins=root/'plugins';plugins.mkdir();shutil.copy2(args.encoder,plugins/'ffmpeg.exe');shutil.copy2(validator,plugins/'ffprobe.exe')
            run(args.qt_bin/'windeployqt.exe','--release','--dir',root,executable)
            (root/'platforms').mkdir(exist_ok=True)
            shutil.copy2(qt_plugins/'platforms/qoffscreen.dll',root/'platforms/qoffscreen.dll')
        else:
            (root/'bin').mkdir();executable=root/'bin/pencil2d-stanlee';shutil.copy2(args.application,executable)
            plugins=root/'bin/plugins';plugins.mkdir();shutil.copy2(args.encoder,plugins/'ffmpeg');shutil.copy2(validator,plugins/'ffprobe')
            linux_dependencies(root,args.qt_bin)
        notices=root/'licenses';notices.mkdir()
        for name in ('LICENSE','NOTICE'):shutil.copy2(repository/name,notices/name)
        for source in args.license_dir:shutil.copytree(source,notices/source.name,dirs_exist_ok=True)
        license_text=run(args.encoder,'-L')
        license_start=license_text.find('ffmpeg is free software;')
        (notices/'ffmpeg-license.txt').write_text(license_text[license_start:] if license_start>=0 else license_text)
        sbom=Path(run(qmake, '-query', 'QT_INSTALL_PREFIX'))/'sbom'
        if sbom.is_dir():shutil.copytree(sbom,notices/'Qt-SBOM',dirs_exist_ok=True)
        # Provide the exact native corresponding source with every binary package.
        with (root/'native-source.tar').open('wb') as stream:
            subprocess.run(['git','-C',str(args.native),'archive','--format=tar',revision],stdout=stream,check=True)
        (root/'README.txt').write_text('Experimental Pencil2D-Stanlee snapshot. Full editor/client/release acceptance is unfinished.\nNo Developer ID/notarization or trusted Windows signing is claimed.\nInstall the matching stanlee-mcp wheel separately using Python 3.11+.\nReview build-manifest.json and licenses/.\n')
        manifest={'schema_version':1,'channel':'experimental','stable_qualified':False,'signing':'ad-hoc-only' if system=='macos' else 'unsigned',
                  'controller_revision':run('git','-C',repository,'rev-parse','HEAD'),'native_revision':revision,'upstream_revision':build['upstream_revision'],
                  'wheel':wheel,'platform':system,'architectures':[args.architecture],'qt':version,'bridge_protocol':build['bridge_protocol'],
                  'encoder':encoder_info.splitlines()[0],'encoder_build':encoder_build,'dependencies':dependencies,
                  'build_host':platform.platform(),'requires':{'python':'3.11+ for the separate MCP package'},
                  'symlinks':{str(p.relative_to(root)):os.readlink(p) for p in root.rglob('*') if p.is_symlink()},
                  'files':{str(p.relative_to(root)):sha(p) for p in sorted(root.rglob('*')) if p.is_file() and not p.is_symlink()}}
        (root/'build-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        destination=args.output/(label+'.tar.gz')
        with tarfile.open(destination,'w:gz') as archive:archive.add(root,arcname=label)
        (args.output/(destination.name+'.sha256')).write_text(sha(destination)+'  '+destination.name+'\n')
        print(json.dumps({'artifact':str(destination),'sha256':sha(destination),'manifest':manifest['native_revision'],'channel':'experimental'}))


if __name__=='__main__':main()
