import os
import shutil
from flask import jsonify, request
from .config import WORK_DIR, _dir_for_scope, app, get_fav_dir, get_fav_log, get_pdf_dir
from . import logio
from .details import _reset_detail_state
from .progress import _state, _state_lock
from .reader import READER_DIR, _cover_cache
from .records import _safe_name
from .storage import _disk_cache


# ----------------------------------------------------------------------------
# 路由 · 文件操作
# ----------------------------------------------------------------------------
@app.route('/api/open-file', methods=['POST'])
def api_open_file():
    data = request.get_json(silent=True) or {}
    filename = _safe_name(data.get('file'))
    if not filename:
        return jsonify(ok=False, error='文件名无效'), 400

    base_dir, _log = _dir_for_scope(data.get('scope'))

    # 收藏记录（不复制文件）需要指定实际所在目录；只允许这两个已知目录
    dir_opt = (data.get('dir') or '').strip()
    if dir_opt:
        allowed = {os.path.abspath(get_pdf_dir()).lower(),
                   os.path.abspath(get_fav_dir()).lower()}
        candidate = os.path.abspath(dir_opt)
        if candidate.lower() not in allowed:
            return jsonify(ok=False, error='目录不在允许范围内'), 400
        base_dir = candidate

    path = os.path.join(base_dir, filename)
    if not os.path.isfile(path):
        return jsonify(ok=False, error='文件不存在：%s' % filename), 404
    try:
        os.startfile(path)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500


@app.route('/api/open-folder', methods=['POST'])
def api_open_folder():
    data = request.get_json(silent=True) or {}
    base_dir, _log = _dir_for_scope(data.get('scope'))
    try:
        os.makedirs(base_dir, exist_ok=True)
        os.startfile(base_dir)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500


@app.route('/api/delete', methods=['POST'])
def api_delete():
    data = request.get_json(silent=True) or {}
    filename = _safe_name(data.get('file'))
    if not filename or not filename.lower().endswith('.pdf'):
        return jsonify(ok=False, error='文件名无效'), 400
    scope = data.get('scope')
    with logio.library_lock:
        base_dir, legacy = _dir_for_scope(scope)
        path = os.path.join(base_dir, filename)
        favorite = scope == 'fav'
        delete_pdf = not favorite and os.path.isfile(path)
        try:
            removed = logio.remove(legacy, filename, favorite=favorite,
                                   pdf=path if delete_pdf else None)
        except Exception as e:
            return jsonify(ok=False, error='删除失败：%s' % e), 500
    return jsonify(ok=True, file_removed=delete_pdf, log_only=favorite, lines_removed=removed)


@app.route('/api/favorite', methods=['POST'])
def api_favorite():
    """收藏只保存文件名，PDF 留在原下载目录。"""
    data = request.get_json(silent=True) or {}
    filename = _safe_name(data.get('file'))
    jm_id = str(data.get('id', '')).strip() or '-'
    if not filename or not filename.lower().endswith('.pdf'):
        return jsonify(ok=False, error='文件名无效'), 400
    with logio.library_lock:
        if not os.path.isfile(os.path.join(get_pdf_dir(), filename)):
            return jsonify(ok=False, error='下载目录里没有这个文件：%s' % filename), 404
        try:
            added = logio.add_favorite(get_fav_log(), jm_id, filename)
        except Exception as e:
            return jsonify(ok=False, error='收藏失败：%s' % e), 500
    return jsonify(ok=True, already=not added, copy=False,
                   message='已收藏（仅记录文件名，不复制文件）' if added else '该文件已在收藏中')


@app.route('/api/wipe', methods=['POST'])
def api_wipe():
    with _state_lock, logio.library_lock:
        if _state.get('running'):
            return jsonify(ok=False, error='请等待下载完成后再清空记录'), 409
        return _wipe()


def _wipe():
    """删除下载目录与收藏目录里的全部内容（PDF 与日志），并清空图片工作区。"""
    detail = {'pdf_files': 0, 'fav_files': 0, 'logs': 0, 'errors': []}

    for key, directory in (('pdf', get_pdf_dir()), ('fav', get_fav_dir())):
        if not os.path.isdir(directory):
            continue
        for name in os.listdir(directory):
            path = os.path.join(directory, name)
            try:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
                lower = name.lower()
                if lower.endswith('.pdf'):
                    detail[key + '_files'] += 1
                elif lower.endswith('.txt'):
                    detail['logs'] += 1
            except Exception as e:
                detail['errors'].append('%s：%s' % (name, e))

    if os.path.isdir(WORK_DIR):
        for name in os.listdir(WORK_DIR):
            try:
                path = os.path.join(WORK_DIR, name)
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except Exception:
                pass

    _reset_detail_state()
    _cover_cache.clear()
    _disk_cache['data'] = None
    # 阅读缓存是漫画的衍生物，一起清掉，免得留下指向已删 PDF 的残页
    shutil.rmtree(READER_DIR, ignore_errors=True)
    with _state_lock:
        _state['logs'] = []

    return jsonify(ok=True, **detail)
