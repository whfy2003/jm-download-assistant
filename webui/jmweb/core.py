"""Select a versioned jmcomic package before workers start. No automatic installs."""
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
import uuid

from .config import APP_DIR

ROOT = Path(APP_DIR) / '_cores'
DEFAULT = 'bundled'


def version(tag):
    match = re.fullmatch(r'[vV]?(\d+\.\d+\.\d+)', str(tag).strip())
    if not match:
        raise ValueError('无法识别稳定版本号')
    return tuple(map(int, match[1].split('.')))


def selection(root):
    file = root / 'selection.json'
    if not file.exists():
        return DEFAULT, DEFAULT
    data = json.loads(file.read_text('utf8'))
    pair = data['active'], data['previous']
    for key in pair:
        if key != DEFAULT and not re.fullmatch('[a-f0-9]{32}', key):
            raise ValueError('下载核心选择文件无效')
    return pair


def select(root, active, previous):
    temp = root / (uuid.uuid4().hex + '.tmp')
    temp.write_text(json.dumps(dict(active=active, previous=previous)), 'utf8')
    temp.replace(root / 'selection.json')


def _load(directory):
    # Restrict the override to jmcomic. Never add a user-selected folder to sys.path.
    file = directory / 'jmcomic' / '__init__.py'
    spec = importlib.util.spec_from_file_location('jmcomic', file)
    module = importlib.util.module_from_spec(spec)
    sys.modules['jmcomic'] = module
    spec.loader.exec_module(module)
    return module


def _check(module):
    version(module.__version__)
    for obj, names in (
        (module, ('download_album', 'create_option_by_str', 'Img2pdfPlugin')),
        (module.JmDownloader, ('before_album', 'before_photo', 'after_image',
                               'after_photo', 'after_album', 'record_export_filepath')),
        (module.DownloadManifest, ('get_export_filepath_list',)),
        (module.JmcomicText, ('compare_versions', 'get_album_cover_url')),
    ):
        for name in names:
            if not callable(getattr(obj, name, None)):
                raise ValueError('新版本缺少接口 ' + name)


def _clear():
    for name in list(sys.modules):
        if name == 'jmcomic' or name.startswith('jmcomic.'):
            del sys.modules[name]


def activate(root=ROOT):
    """Run once at startup, before any other import of jmcomic."""
    try:
        key, _ = selection(root)
        if key != DEFAULT:
            module = _load(root / key)
            _check(module)
            return module
    except Exception as error:
        _clear()
        from .progress import _push_log
        _push_log('外部下载核心加载失败，使用原版：' + str(error))
    import jmcomic
    return jmcomic


def locate(folder):
    folder = Path(folder)
    for base in (folder / 'src' / 'jmcomic', folder / 'jmcomic', folder):
        if (base / 'jm_downloader.py').is_file() and (base / '__init__.py').is_file():
            return base
    candidates = list(folder.glob('*/src/jmcomic/__init__.py'))
    if len(candidates) == 1:
        return candidates[0].parent
    raise ValueError('请选择解压后的项目目录（包含 src/jmcomic）')


def install(folder, root=ROOT):
    """Updater process only. Publish the selection after an offline smoke test."""
    from .options import _build_option
    source = locate(folder).resolve()
    if root.resolve().is_relative_to(source):
        raise ValueError('不能将应用目录作为下载核心')
    active, _ = selection(root)
    key = uuid.uuid4().hex
    target = root / key
    target.mkdir(parents=True)
    try:
        for item in source.rglob('*'):
            if item.is_symlink() or getattr(item, 'is_junction', lambda: False)():
                raise ValueError('源目录含链接，请重新解压官方源码')
        shutil.copytree(source, target / 'jmcomic',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo'))
        _clear()
        module = _load(target)
        _check(module)
        _build_option()
        select(root, key, active)
        return module.__version__
    except BaseException:
        _clear()
        shutil.rmtree(target, ignore_errors=True)
        raise


def rollback(root=ROOT):
    active, previous = selection(root)
    if active == previous:
        raise ValueError('还没有可回退的版本')
    if previous != DEFAULT and not (root / previous / 'jmcomic' / '__init__.py').is_file():
        raise ValueError('上一版本目录不存在')
    select(root, previous, active)
