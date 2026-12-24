import json
from flask import jsonify, request
from .config import APP_VERSION, LATEST_RELEASE_API, PROJECT_URL, RELEASES_URL, app


# ----------------------------------------------------------------------------
# 路由 · 关于与更新
# ----------------------------------------------------------------------------
def _version_tuple(text):
    """把 'V1.0' / 'v1.2.3' 之类解析成可比较的元组；解析不出返回 ()。"""
    import re
    nums = re.findall(r'\d+', str(text or ''))
    return tuple(int(n) for n in nums[:4])


def _fetch_latest_release():
    """
    读 GitHub 的最新 Release。返回 (info, error)。
    只用 Python 标准库，避免额外依赖；超时较短，失败时返回友好提示。
    """
    import urllib.request

    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            'User-Agent': 'JM-Download-Assistant/%s' % APP_VERSION,
            'Accept': 'application/vnd.github+json',
        })
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8', 'replace'))
    except Exception as e:
        return None, ('无法连接 GitHub（%s）。可以点「打开项目主页」手动查看。'
                      % type(e).__name__)

    assets = []
    for a in data.get('assets') or []:
        assets.append({
            'name': a.get('name') or '',
            'size': a.get('size') or 0,
            'url': a.get('browser_download_url') or '',
        })

    return {
        'tag': data.get('tag_name') or '',
        'name': data.get('name') or '',
        'url': data.get('html_url') or RELEASES_URL,
        'notes': (data.get('body') or '')[:4000],
        'published_at': data.get('published_at') or '',
        'assets': assets,
    }, None


@app.route('/api/about')
def api_about():
    return jsonify(ok=True, version=APP_VERSION, project_url=PROJECT_URL,
                   releases_url=RELEASES_URL)


@app.route('/api/check-update')
def api_check_update():
    info, error = _fetch_latest_release()
    if error:
        return jsonify(ok=False, error=error, current=APP_VERSION,
                       project_url=PROJECT_URL, releases_url=RELEASES_URL)

    latest = info['tag']
    has_update = _version_tuple(latest) > _version_tuple(APP_VERSION)
    return jsonify(ok=True, current=APP_VERSION, latest=latest,
                   latest_name=info['name'], has_update=has_update,
                   url=info['url'], notes=info['notes'],
                   published_at=info['published_at'],
                   assets=info['assets'],
                   project_url=PROJECT_URL, releases_url=RELEASES_URL)


@app.route('/api/open-url', methods=['POST'])
def api_open_url():
    """只允许打开本项目的 GitHub 页面，避免被当成任意 URL 跳板。"""
    import webbrowser

    data = request.get_json(silent=True) or {}
    url = str(data.get('url') or '').strip()
    allowed_prefix = ('https://github.com/whfy2003/jm-download-assistant',
                      'https://api.github.com/repos/whfy2003/jm-download-assistant',
                      'https://objects.githubusercontent.com/',
                      'https://github.com/whfy2003/')
    if not url.startswith(allowed_prefix):
        return jsonify(ok=False, error='地址不在允许范围内'), 400
    try:
        webbrowser.open(url)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500
