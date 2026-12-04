from pathlib import PurePath
import os
import pathlib
import sys

import PyInstaller.utils.hooks as hookutils
from PyInstaller import compat

hiddenimports = ['numpy']

binaries = []
if compat.is_win:
    binaries += [
        entry for entry in hookutils.collect_dynamic_libs('cv2')
        if not PurePath(entry[0]).name.lower().startswith('opencv_videoio_ffmpeg')
    ]

hiddenimports += hookutils.collect_submodules('cv2', filter=lambda name: name != 'cv2.load_config_py2')
excludedimports = ['cv2.load_config_py2']

datas = hookutils.collect_data_files(
    'cv2',
    include_py_files=True,
    includes=[
        'config.py',
        f'config-{sys.version_info[0]}.{sys.version_info[1]}.py',
        'config-3.py',
        'load_config_py3.py',
    ],
)

config_file = [
    src_path for src_path, _ in datas
    if os.path.basename(src_path) in (f'config-{sys.version_info[0]}.{sys.version_info[1]}.py', 'config-3.py')
]

if config_file:
    loader_dir = os.path.dirname(os.path.abspath(os.path.realpath(config_file[0])))
    local_vars = {'LOADER_DIR': loader_dir, 'PYTHON_EXTENSIONS_PATHS': []}
    with open(config_file[0], encoding='utf-8') as fp:
        exec(compile(fp.read(), os.path.basename(config_file[0]), 'exec'), globals().copy(), local_vars)
    for extension_path in local_vars.get('PYTHON_EXTENSIONS_PATHS') or ():
        extension_files = list(pathlib.Path(extension_path).glob('cv2*.pyd' if compat.is_win else 'cv2*.so'))
        if extension_files:
            extension_file = extension_files[0]
            dest_dir = pathlib.Path('cv2') / extension_file.parent.relative_to(loader_dir)
            if str(dest_dir) == 'cv2':
                hiddenimports += ['cv2.cv2']
            else:
                binaries += [(str(extension_file), str(dest_dir))]
            break

module_collection_mode = 'py'
