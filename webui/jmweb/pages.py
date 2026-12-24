from .logio import database_path
import re
from flask import jsonify, render_template, request
from .config import (
    APP_VERSION,
    DEFAULT_FAV_DIR,
    DEFAULT_PDF_DIR,
    PORT,
    PROJECT_URL,
    RELEASES_URL,
    app,
    get_fav_dir,
    get_fav_log,
    get_log_file,
    get_pdf_dir,
)
from .details import _detail_refresh
from .jobs import queue
from .options import _build_option
from .progress import _state, _state_lock
from .runtime import _missing_deps, _sync_app_version, _sync_domains


# ----------------------------------------------------------------------------
# 路由 · 页面
# ----------------------------------------------------------------------------
_MOBILE_UA_RE = re.compile(
    r'mobile|android|iphone|ipod|ipad|ipad|windows\s*phone|harmonyos|'
    r'micromessenger|miuibrowser|huaweibrowser', re.I)


def _wants_mobile():
    """手机/平板请求返回移动端模板，电脑浏览器仍用桌面模板。

    带 ?layout=mobile / ?layout=desktop 可以手动指定，方便调试和强制切换。
    """
    forced = (request.args.get('layout') or '').strip().lower()
    if forced == 'mobile':
        return True
    if forced == 'desktop':
        return False
    ua = request.headers.get('User-Agent') or ''
    return bool(_MOBILE_UA_RE.search(ua))


@app.route('/')
def index():
    template = 'index_mobile.html' if _wants_mobile() else 'index.html'
    return render_template(
        template,
        pdf_dir=get_pdf_dir(), log_file=str(database_path(get_log_file())),
        fav_dir=get_fav_dir(), fav_log=str(database_path(get_fav_log())),
        default_pdf=DEFAULT_PDF_DIR, default_fav=DEFAULT_FAV_DIR,
        addr='127.0.0.1:%d' % PORT,
        version=APP_VERSION, project_url=PROJECT_URL,
        releases_url=RELEASES_URL,
    )


@app.route('/api/state')
def api_state():
    with _state_lock:
        payload = dict(_state)
        payload['queue'] = queue.snapshot()
        payload['logs'] = list(_state['logs'])
        payload['progress'] = dict(_state['progress'])
    payload['pdf_dir'] = get_pdf_dir()
    # 顺手把协商出来的版本标识 / 域名写回 settings.json
    payload['app_version'] = _sync_app_version()
    payload['domains'] = _sync_domains()
    payload['detail_refresh'] = dict(_detail_refresh)
    payload['deps'] = {'missing': _missing_deps()}
    return jsonify(payload)


@app.route('/api/preview')
def api_preview():
    """预览本子：标题 / 作者 / 页数 / 章节 / 标签 / 封面（base64）。"""
    import base64

    jm_id = (request.args.get('id') or '').strip()
    if not jm_id:
        return jsonify(ok=False, error='请输入本子编号'), 400
    if not jm_id.isdigit():
        return jsonify(ok=False, error='编号必须是纯数字'), 400

    try:
        import jmcomic
        option = _build_option()
        client = option.build_jm_client()
        album = client.get_album_detail(jm_id)
    except Exception as e:
        return jsonify(ok=False, error='%s: %s' % (type(e).__name__, e)), 500

    cover_b64 = ''
    cover_url = ''
    cover_error = ''
    try:
        cover_url = jmcomic.JmcomicText.get_album_cover_url(jm_id)
        resp = client.get_jm_image(cover_url)
        if resp.is_success:
            cover_b64 = base64.b64encode(resp.content).decode('ascii')
        else:
            cover_error = '封面请求失败：HTTP %s' % resp.http_code
    except Exception as e:
        cover_error = '%s: %s' % (type(e).__name__, e)

    authors = getattr(album, 'authors', None) or []
    tags = getattr(album, 'tags', None) or []

    return jsonify(ok=True, album={
        'id': str(album.album_id),
        'title': album.name,
        'author': '、'.join(authors) if authors else getattr(album, 'author', ''),
        'page_count': int(getattr(album, 'page_count', 0) or 0),
        'episodes': len(album.episode_list or []),
        'tags': [str(x) for x in tags][:12],
        'description': (getattr(album, 'description', '') or '').strip()[:600],
        'pub_date': getattr(album, 'pub_date', ''),
        'likes': getattr(album, 'likes', ''),
        'views': getattr(album, 'views', ''),
        'cover_url': cover_url,
        'cover_base64': cover_b64,
        'cover_error': cover_error,
    })
