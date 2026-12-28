# SPDX-License-Identifier: GPL-3.0-or-later
"""Rehearse the GitHub release tree without touching the checkout, its index or refs."""
from pathlib import Path
import collections
import difflib
import tarfile
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile

from verify import EVIDENCE, HOST, KIT, PORTABLE, ROOT, VERSION, WIN, checked_inputs, digest, license_sources, need, packages, run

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


def project_files():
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


def sources():
    yield from project_files()
    inputs = checked_inputs()
    for name in sorted(NATIVE):
        leaf=inputs[name]["url"].split("/")[-1]
        yield "vendor/native/"+leaf, KIT/'downloads'/leaf
    for line in (WIN/'sources.lock').read_text('utf8').splitlines():
        _, sha, url = line.split()
        name = url.split('/')[-1]
        path = KIT/'downloads'/name
        need(digest(path) == sha, "Bad source archive: "+name)
        yield 'vendor/sources/'+name, path
    yield from configuration(inputs)
    yield from registry()


def configuration(inputs):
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


def registry():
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


MANIFEST = "SOURCE-SHA256SUMS.txt"


def inventory(hashes):
    return "".join(f"{h}  {n}\n" for n, h in sorted(hashes.items())).encode()


def verify_checkout():
    # Compare the entire extracted tree, including dot directories, before Cargo runs.
    hashes = {}
    for directory, dirs, names in ROOT.walk():
        if directory == ROOT:
            dirs[:] = [d for d in dirs if d not in (".git", ".runtime")]
            names = [name for name in names if name not in (".git", MANIFEST)]
        for name in dirs + names:
            file = directory / name
            need(not file.is_symlink() and not file.is_junction(), f"Unexpected link: {file}")
            if file.is_file():
                hashes[file.relative_to(ROOT).as_posix()] = digest(file)
    need((ROOT / MANIFEST).read_bytes() == inventory(hashes), "Source inventory mismatch")
    need((ROOT / ".cargo/config.toml").read_bytes() == CARGO_CONFIG, "Unexpected Cargo configuration")
    print(len(hashes), "source files verified")


def check_archive(archive, hashes):
    # GitHub can change the compression and root name without changing a file.
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            need(not any(stat.S_ISLNK(i.external_attr >> 16) for i in z.infolist()), "Unexpected link in ZIP")
            items = [(i.filename, hashlib.file_digest(z.open(i), "sha256").hexdigest())
                     for i in z.infolist() if not i.is_dir()]
    else:
        with tarfile.open(archive, "r:gz") as tar:
            need(all(i.isfile() or i.isdir() for i in tar), "Unexpected entry in tarball")
            items = [(i.name, hashlib.file_digest(tar.extractfile(i), "sha256").hexdigest())
                     for i in tar if i.isfile()]
    need(items, "Empty source archive")
    prefix = items[0][0].partition("/")[0]
    need(prefix not in ("", ".", "..") and len(items) == len(hashes) and
         dict(items) == {prefix + "/" + key: sha for key, sha in hashes.items()},
         "Source mismatch in " + archive.name)
    print(archive.name, archive.stat().st_size, "bytes,", len(items), "verified files")


def check_archives(folder, hashes):
    # Use an isolated, uncommitted index to exercise the same export rules as a tag.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=folder, env=env, timeout=120).decode().strip()

    git("init", "--quiet")
    git("add", "--force", "--all")
    tree = git("write-tree")
    prefix = f"ashenmere-ascii-{VERSION}/"
    for fmt in ("zip", "tar.gz"):
        archive = folder / ("tag." + fmt)
        git("archive", "--format=" + fmt, "--prefix=" + prefix, "-o", archive.name, tree)
        check_archive(archive, hashes)
    # Local rehearsal input for the offline rebuild and the detached release worktree.
    (folder / "tag.tar.gz").replace(EVIDENCE / "tag.tar.gz")
    (EVIDENCE / "release-tree.txt").write_text(tree + "\n", encoding="ascii")
    print("Release tree", tree)


def package():
    hashes = {}
    seen = set()
    with tempfile.TemporaryDirectory(dir=ROOT/".runtime") as tmp:
        folder = Path(tmp)
        for name, item in sources():
            need(name.casefold() not in seen and not Path(name).anchor and '..' not in Path(name).parts,
                 "Duplicate or unsafe path: " + name)
            seen.add(name.casefold())
            data = item.read_bytes() if isinstance(item, Path) else item
            need(len(data) < 100 * 1024**2, "File exceeds GitHub's Git limit: " + name)
            target = folder / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data)
            hashes[name] = hashlib.sha256(data).hexdigest()
        manifest = folder / MANIFEST
        manifest.write_bytes(inventory(hashes))
        hashes[MANIFEST] = digest(manifest)
        check_archives(folder, hashes)
        manifest.replace(EVIDENCE / MANIFEST)
        print(MANIFEST, hashes[MANIFEST])


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        verify_checkout()
    elif sys.argv[1:] == ["--check-config"]:
        for name, data in configuration(checked_inputs()):
            need((ROOT / name).read_bytes() == data, "Rebuild differs from " + name)
        print("Native configurations and FFmpeg patch match.")
    elif sys.argv[1:2] == ["--check-archives"] and len(sys.argv) == 4:
        inventory_file = EVIDENCE / MANIFEST
        with zipfile.ZipFile(PORTABLE) as portable:
            marker = f"SHA-256 of {MANIFEST}: {digest(inventory_file)}".encode()
            need(marker in portable.read("LICENSES.txt").splitlines()[:3], "Portable and source inventory differ")
        records = inventory_file.read_text("utf8").splitlines()
        hashes = {name: sha for sha, name in (line.split("  ", 1) for line in records)}
        hashes[MANIFEST] = digest(inventory_file)
        first, second = map(Path, sys.argv[2:])
        need(first.suffix == ".zip" and second.name.endswith(".tar.gz"), "Provide both GitHub formats")
        check_archive(first, hashes)
        check_archive(second, hashes)
    else:
        need(len(sys.argv) == 1, "Usage: source.py [--verify | --check-config | --check-archives ZIP TAR.GZ]")
        package()
