import os
from flask import jsonify, request
from .access import _is_local_client
from .config import (
    APP_VERSION,
    _save_settings,
    _settings,
    _settings_lock,
    app,
    get_avs,
    get_fav_dir,
    get_pdf_dir,
)
from .details import _reset_detail_state
from .logio import library_lock
from .progress import _state_lock, _state
from .storage import _disk_cache, _disk_snapshot, _relocate


# ----------------------------------------------------------------------------
# 路由 · 设置与磁盘
# ----------------------------------------------------------------------------
@app.route('/api/disk')
def api_disk():
    return jsonify(ok=True, disk=_disk_snapshot(force=request.args.get('force') == '1'))


@app.route('/api/settings', methods=['GET', 'POST'])
def api_settings():
    if request.method == 'GET':
        # 局域网设备不回传 AVS 登录凭证
        avs = get_avs() if _is_local_client() else ''
        return jsonify(ok=True, pdf_dir=get_pdf_dir(), fav_dir=get_fav_dir(),
                       avs=avs, version=APP_VERSION,
                       core_update_prompt=_settings['core_update_prompt'],
                       can_edit_settings=_is_local_client(),
                       disk=_disk_snapshot())

    data = request.get_json(silent=True) or {}
    # This switch is saved independently, without moving folders or rescanning disk usage.
    if 'core_update_prompt' in data:
        enabled = data['core_update_prompt']
        if len(data) != 1 or not isinstance(enabled, bool):
            return jsonify(ok=False, error='请单独提交下载核心更新提示的开关状态'), 400
        with _settings_lock:
            previous = _settings['core_update_prompt']
            if enabled != previous:
                _settings['core_update_prompt'] = enabled
                if not _save_settings():
                    _settings['core_update_prompt'] = previous
                    return jsonify(ok=False, error='无法保存设置，请检查设置文件的写入权限'), 500
        return jsonify(ok=True, core_update_prompt=enabled)

    new_pdf = (data.get('pdf_dir') or '').strip().rstrip('\\/')
    new_fav = (data.get('fav_dir') or '').strip().rstrip('\\/')

    with _state_lock, library_lock:
        changes = ((get_pdf_dir(), new_pdf, 'jm_log'), (get_fav_dir(), new_fav, 'jm_fav_log'))
        for old, new, stem in changes:
            if not new or os.path.abspath(old) == os.path.abspath(new):
                continue
            if _state.get('running'):
                return jsonify(ok=False, error='下载中，请稍后再迁移目录'), 409
            if not os.path.isabs(new):
                return jsonify(ok=False, error='目录必须是绝对路径'), 400
            if _has_store(old, stem) and _has_store(new, stem):
                return jsonify(ok=False, error='目标目录已有记录库或旧日志，请选择空目录，以免覆盖记录'), 409
        return _change_settings(data, new_pdf, new_fav)


def _has_store(folder, stem):
    return any(os.path.exists(os.path.join(folder, stem + ext)) for ext in ('.db', '.txt'))


def _change_settings(data, new_pdf, new_fav):
    moves = {}
    changed = False

    if new_pdf and os.path.abspath(new_pdf) != os.path.abspath(get_pdf_dir()):
        if not os.path.splitdrive(new_pdf)[0]:
            return jsonify(ok=False, error='下载目录必须是绝对路径（例如 D:\\Books\\PDF）'), 400
        result = _relocate(get_pdf_dir(), new_pdf)
        if result.get('fatal'):
            return jsonify(ok=False, error='下载目录迁移失败：%s' % '；'.join(result['errors'])), 400
        moves['pdf'] = result
        with _settings_lock:
            _settings['pdf_dir'] = os.path.abspath(new_pdf)
        _reset_detail_state()          # 详情库跟着目录走，缓存要重来
        changed = True

    if new_fav and os.path.abspath(new_fav) != os.path.abspath(get_fav_dir()):
        if not os.path.splitdrive(new_fav)[0]:
            return jsonify(ok=False, error='收藏目录必须是绝对路径（例如 D:\\Books\\Favorites）'), 400
        result = _relocate(get_fav_dir(), new_fav)
        if result.get('fatal'):
            if changed:
                _save_settings()
            return jsonify(ok=False, error='收藏目录迁移失败：%s' % '；'.join(result['errors'])), 400
        moves['fav'] = result
        with _settings_lock:
            _settings['fav_dir'] = os.path.abspath(new_fav)
        changed = True

    # AVS：只有请求里明确带了 avs 字段才改，避免「只保存目录」时被清空
    if 'avs' in data:
        avs = str(data.get('avs') or '').strip()
        avs = avs.replace('\r', '').replace('\n', '').replace('"', '').replace("'", '')
        if len(avs) > 200:
            return jsonify(ok=False, error='AVS 长度异常（正常不超过几十个字符）'), 400
        with _settings_lock:
            if _settings.get('avs', '') != avs:
                _settings['avs'] = avs
                changed = True

    if changed:
        _save_settings()
        _disk_cache['data'] = None

    return jsonify(ok=True, changed=changed, moves=moves,
                   pdf_dir=get_pdf_dir(), fav_dir=get_fav_dir(), avs=get_avs(),
                   disk=_disk_snapshot(force=True))
