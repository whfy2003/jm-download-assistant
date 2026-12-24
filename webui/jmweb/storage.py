import os
import shutil
import time
from .config import DISK_CACHE_SECONDS, get_fav_dir, get_pdf_dir


# ----------------------------------------------------------------------------
# 磁盘占用
# ----------------------------------------------------------------------------
_disk_cache = {'ts': 0.0, 'data': None}


def _dir_size(path):
    """递归统计目录大小（只读元数据，很快）。"""
    total = 0
    if not os.path.isdir(path):
        return 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _disk_info(path):
    info = {'path': path, 'exists': os.path.isdir(path), 'dir_size': 0,
            'total': 0, 'used': 0, 'free': 0}
    try:
        probe = path if os.path.isdir(path) else (os.path.splitdrive(os.path.abspath(path))[0] + os.sep)
        usage = shutil.disk_usage(probe)
        info.update(total=usage.total, used=usage.used, free=usage.free)
        info['drive'] = os.path.splitdrive(os.path.abspath(path))[0] or '/'
    except Exception as e:
        info['error'] = str(e)

    info['dir_size'] = _dir_size(path) if info['exists'] else 0
    # 该目录之外已被占用的空间
    info['other_used'] = max(0, info['used'] - info['dir_size'])
    return info


def _disk_snapshot(force=False):
    now = time.time()
    if not force and _disk_cache['data'] and now - _disk_cache['ts'] < DISK_CACHE_SECONDS:
        return _disk_cache['data']
    data = {'pdf': _disk_info(get_pdf_dir()), 'fav': _disk_info(get_fav_dir())}
    _disk_cache['ts'] = now
    _disk_cache['data'] = data
    return data


# ----------------------------------------------------------------------------
# 目录迁移（设置页用）
# ----------------------------------------------------------------------------
def _relocate(old_dir, new_dir):
    """把 old_dir 下的所有内容移动到 new_dir；旧目录空掉后会被删除。"""
    old_dir = os.path.abspath(old_dir)
    new_dir = os.path.abspath(new_dir)

    if old_dir == new_dir:
        return {'moved': 0, 'skipped': 0, 'errors': [], 'same': True}

    # 防止把新目录设在旧目录里（或反过来），否则会自我递归
    if new_dir.startswith(old_dir + os.sep) or old_dir.startswith(new_dir + os.sep):
        return {'moved': 0, 'skipped': 0,
                'errors': ['新旧目录不能互相包含'], 'fatal': True}

    try:
        os.makedirs(new_dir, exist_ok=True)
    except Exception as e:
        return {'moved': 0, 'skipped': 0, 'errors': ['无法创建新目录：%s' % e], 'fatal': True}

    if not os.path.isdir(old_dir):
        return {'moved': 0, 'skipped': 0, 'errors': [], 'note': '旧目录不存在，已直接切换'}

    moved = skipped = 0
    errors = []
    transferred = []
    for name in os.listdir(old_dir):
        src = os.path.join(old_dir, name)
        dst = os.path.join(new_dir, name)
        if os.path.exists(dst):
            skipped += 1
            continue
        try:
            shutil.move(src, dst)
            transferred.append((src, dst))
            moved += 1
        except Exception as e:
            errors.append('%s：%s' % (name, e))
            # Never publish a new directory if part of its library stayed behind.
            for original, target in reversed(transferred):
                try:
                    if os.path.exists(original):
                        raise FileExistsError(original)
                    shutil.move(target, original)
                except OSError as rollback:
                    errors.append('回退失败 %s：%s' % (target, rollback))
            return {'fatal': True, 'errors': errors, 'skipped': skipped, 'moved': 0}

    old_removed = False
    try:
        if not os.listdir(old_dir):
            os.rmdir(old_dir)
            old_removed = True
    except OSError:
        pass

    return {'moved': moved, 'skipped': skipped, 'errors': errors[:10],
            'old_removed': old_removed, 'same': False}
