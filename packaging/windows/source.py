# SPDX-License-Identifier: GPL-3.0-or-later
"""Package the source inputs for the Windows target. Run after the release checks."""
from pathlib import Path
import collections
import difflib
import tarfile
import hashlib
import json
import tomllib
import zipfile

from verify import HOST, KIT, ROOT, VERSION, WIN, checked_inputs, digest, license_sources, need, packages, run

NATIVE = {'ffmpeg', 'dav1d', 'freetype', 'nv-codec-headers', 'x264'}
CARGO_CONFIG = b"""[source.crates-io]
replace-with = "local"

[source.local]
local-registry = "vendor/registry"

[net]
offline = true
"""


def index_record(index, pkg):
    # Keep one original index record per locked version, including non-Windows resolution metadata.
    name = pkg["name"].lower()
    n = len(name)
    prefix = str(n) if n < 3 else '3/'+name[0] if n == 3 else name[:2]+'/'+name[2:4]
    file = index / prefix / name
    for part in file.read_bytes().split(b"\0"):
        if part.startswith(b'{"name"'):
            record = json.loads(part)
            if record["vers"] == pkg["version"]:
                need(record["name"] == pkg["name"] and record["cksum"] == pkg["checksum"], "Index mismatch: "+name)
                return prefix + '/' + name, part + b'\n'
    raise ValueError(f"Missing index entry for {name} {pkg['version']}")


def sources():
    for path in ('AGENTS.md', 'Cargo.toml', 'Cargo.lock', 'build.rs', 'rust-toolchain.toml',
                 'CHANGELOG.md', 'LICENSE', 'NOTICE.md', 'README.md', 'CONTRIBUTING.md', 'SECURITY.md',
                 '.gitattributes', '.gitignore', 'deny.toml', 'PATENTS'):
        yield path, ROOT / path
    for folder in ('src', 'tests', 'native', 'packaging', 'tools', 'assets', 'docs', '.github'):
        for file in sorted((ROOT / folder).rglob('*')):
            if not file.is_file() or '__pycache__' in file.parts:
                continue
            need(file.resolve().is_relative_to(ROOT / folder) and not file.is_symlink(), "Invalid source path")
            need(file.suffix.lower() not in {'.exe','.dll','.a','.lib','.pdb','.obj','.o','.pyc','.rlib','.whl','.zip'},
                 "Unexpected build output: "+file.name)
            yield file.relative_to(ROOT).as_posix(), file

    inputs = checked_inputs()
    for name in sorted(NATIVE):
        leaf=inputs[name]["url"].split("/")[-1]
        yield "vendor/native/"+leaf, KIT/'downloads'/leaf
    # Keep the effective settings for comparison. The build always regenerates them.
    for name in ('media/ffmpeg-9.0.2/config.h','media/ffmpeg-9.0.2/config.asm',
                 'media/ffmpeg-9.0.2/config_components.h','media/dav-build/config.h',
                 'media/dav-build/config.asm','media/sdk/include/x264_config.h',
                 'ft/include/freetype2/freetype/config/ftoption.h'):
        data = (KIT/name).read_bytes()
        need(not any(s in data for s in (b':\\', b'C:/', b'/c/Users/')), 'Local path in '+name)
        yield 'vendor/config/'+name, data
    path = 'compat/w32dlfcn.h'
    with tarfile.open(KIT/'downloads'/inputs['ffmpeg']['url'].split('/')[-1]) as tar:
        before = tar.extractfile('ffmpeg-9.0.2/'+path).read().decode('utf8')
    after = (KIT/'media/ffmpeg-9.0.2'/path).read_text('utf8')
    need(before.count('LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32')==1
         and before.replace('(LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32)',
                            'LOAD_LIBRARY_SEARCH_SYSTEM32') == after, 'Review FFmpeg driver loading edit')
    diff = difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+path,'b/'+path)
    yield 'vendor/config/ffmpeg.patch', ''.join(diff).encode()
    for line in (WIN/'sources.lock').read_text('utf8').splitlines():
        _, sha, url = line.split()
        name = url.split('/')[-1]
        path = KIT/'downloads'/name
        need(digest(path) == sha, "Bad source archive: "+name)
        yield 'vendor/sources/'+name, path

    graph = json.loads(run('cargo','metadata','--format-version','1','--frozen','--filter-platform',HOST))
    release = packages('normal,build')
    test = packages('normal,build,dev')
    used = set()
    catalog = []
    fallback = license_sources()
    for pkg in graph['packages']:
        if not pkg['source']:
            continue
        key = (pkg['name'],pkg['version'])
        used.add(key)
        path = Path(pkg['manifest_path']).parent
        revision = path/'.cargo_vcs_info.json'
        additional = []
        if revision.exists():
            commit=json.loads(revision.read_text('utf8'))['git']['sha1']
            additional=sorted({'packaging/windows/notices/'+p.name for p,_ in fallback.get(commit,[])})
        catalog.append(dict(name=key[0],version=key[1],license=pkg['license'],
            scope='release graph' if key in release else 'tests' if key in test else 'resolution only',
            archive=path.name+'.crate',additional_notices=additional))
    need(release <= test <= used, 'Incomplete Windows dependency graph')
    yield 'vendor/packages.json', (json.dumps(catalog,indent=2)+'\n').encode()
    index = next((KIT/'cargo/registry/index').glob('index.crates.io-*'))
    cache = KIT/'cargo/registry/cache'/index.name
    records = collections.defaultdict(bytes)
    for pkg in tomllib.loads((ROOT/'Cargo.lock').read_text('utf8'))['package']:
        if 'source' not in pkg:
            continue
        need(pkg['source']=='registry+https://github.com/rust-lang/crates.io-index', "Expected a registry package")
        key, record = index_record(index/'.cache',pkg)
        records[key] += record
        pair = pkg['name'], pkg['version']
        if pair in used:
            used.remove(pair)
            path = cache / ('-'.join(pair)+'.crate')
            need(digest(path)==pkg['checksum'], "Unverified crate "+path.name)
            yield 'vendor/registry/'+path.name, path
    need(not used, "Missing Rust source archives")
    for name, data in sorted(records.items()):
        yield 'vendor/registry/index/'+name, data
    yield '.cargo/config.toml', CARGO_CONFIG


def package():
    out = ROOT/'dist'/f'ashenmere-ascii_{VERSION}_source.zip'
    draft = out.with_suffix('.tmp')
    hashes = {}
    seen = set()
    def add(name, data):
        need(name.casefold() not in seen and not Path(name).anchor and '..' not in Path(name).parts,
             'Duplicate or unsafe path: '+name)
        seen.add(name.casefold())
        entry=zipfile.ZipInfo(name,(2000,1,1,0,0,0))
        z.writestr(entry,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
        hashes[name]=hashlib.sha256(data).hexdigest()
    with zipfile.ZipFile(draft, 'w') as z:
        for name, item in sources():
            add(name,item.read_bytes() if isinstance(item,Path) else item)
        add("SOURCE-SHA256SUMS.txt", ''.join(f"{h}  {n}\n" for n,h in sorted(hashes.items())).encode())
    with zipfile.ZipFile(draft) as z:
        need(len(z.namelist()) == len(hashes) and all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in hashes.items()),
             'Invalid source archive')
    draft.replace(out)
    print(out.name,out.stat().st_size,digest(out),len(hashes),'files')


if __name__ == '__main__':
    package()
