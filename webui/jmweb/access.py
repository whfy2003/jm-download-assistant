import random
import re
import socket
import subprocess
import threading
import time
from flask import Response, jsonify, redirect, render_template, request
from .config import PORT, _save_settings, _settings, _settings_lock, app


# ----------------------------------------------------------------------------
# 局域网访问：来源判定 / 口令 / IP 探测
#   始终监听 0.0.0.0，由请求守卫判断是否允许局域网访问。
#   局域网设备必须先输口令，且只能做浏览、下载、收藏这类操作。
# ----------------------------------------------------------------------------
LAN_COOKIE = 'jm_lan_auth'
LAN_FAIL_LIMIT = 5          # 连续输错 5 次
LAN_FAIL_SECONDS = 120      # 锁 2 分钟

# 只有电脑本机才能调的接口：清空、改配置、在桌面弹窗
LAN_LOCAL_ONLY = {
    ('GET', '/api/lan'),
    ('POST', '/api/lan'),
    ('POST', '/api/wipe'),
    ('POST', '/api/settings'),
    ('POST', '/api/open-file'),
    ('POST', '/api/open-folder'),
    ('POST', '/api/open-url'),
}

# 默认同样只限本机；打开「允许手机删除和收藏」之后才放给局域网
LAN_WRITE_ON_REQUEST = {
    ('POST', '/api/delete'),
    ('POST', '/api/favorite'),
}

_lan_fail_lock = threading.Lock()
_lan_fail = {}              # ip -> [连续失败次数, 解锁时间戳]


def _new_lan_token():
    """6 位数字口令，手机上容易输入。"""
    return '%06d' % random.randint(0, 999999)


def _client_ip():
    return (request.remote_addr or '').strip()


def _is_local_client():
    return _client_ip() in ('127.0.0.1', '::1', 'localhost')


def _lan_ip_list():
    """列出本机可能被局域网访问到的 IPv4，默认出口地址排最前。"""
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # UDP connect 不真正发包，只让系统选出默认出口地址
            s.connect(('223.5.5.5', 53))
            found.append(s.getsockname()[0])
        finally:
            s.close()
    except Exception:
        pass

    # 再补上其它网卡（比如同时连着 Wi-Fi 和网线）
    try:
        out = subprocess.run(['ipconfig'], capture_output=True, timeout=3).stdout
        text = out.decode('gbk', 'ignore')
        for ip in re.findall(r'IPv4[^\d]*(\d{1,3}(?:\.\d{1,3}){3})', text):
            found.append(ip)
    except Exception:
        pass

    clean = []
    for ip in found:
        if not ip or ip.startswith('127.') or ip.startswith('169.254.') or ip == '0.0.0.0':
            continue
        if ip not in clean:
            clean.append(ip)

    # 只留下与默认出口同网段的地址，滤掉 WSL、虚拟机之类的杂地址
    if len(clean) > 1:
        head = clean[0].rsplit('.', 1)[0]
        clean = [clean[0]] + [ip for ip in clean[1:] if ip.rsplit('.', 1)[0] == head]
    return clean


def _lan_state():
    with _settings_lock:
        enabled = bool(_settings.get('lan_enabled'))
        default = bool(_settings.get('lan_default'))
        allow_write = bool(_settings.get('lan_allow_write'))
        token = _settings.get('lan_token') or ''
    ips = _lan_ip_list()
    return {
        'enabled': enabled,
        'default': default,
        'allow_write': allow_write,
        'token': token,
        'ips': ips,
        'port': PORT,
        'local': _is_local_client(),
    }


def _lan_lock_wait(ip):
    """返回还需要等待的秒数，0 表示没被锁。"""
    with _lan_fail_lock:
        item = _lan_fail.get(ip)
        if not item:
            return 0
        until = item[1] or 0
        if until > time.time():
            return int(until - time.time()) + 1
        if until:
            _lan_fail.pop(ip, None)
        return 0


def _lan_note_fail(ip):
    with _lan_fail_lock:
        item = _lan_fail.get(ip) or [0, 0]
        item[0] = int(item[0]) + 1
        if item[0] >= LAN_FAIL_LIMIT:
            item[0] = 0
            item[1] = time.time() + LAN_FAIL_SECONDS
        _lan_fail[ip] = item


def _lan_note_ok(ip):
    with _lan_fail_lock:
        _lan_fail.pop(ip, None)


@app.before_request
def _lan_guard():
    """局域网来的请求：没开就直接拒绝，开了先登录，登录后也只放开浏览类操作。"""
    if _is_local_client():
        return None

    path = request.path
    if path.startswith('/static/') or path in ('/favicon.ico',):
        return None

    if not _settings.get('lan_enabled'):
        if path.startswith('/api/'):
            return jsonify(ok=False, lan_off=True,
                           error='这台电脑没有开启局域网访问'), 403
        return Response(
            '<!doctype html><meta charset="utf-8">'
            '<title>未开启局域网访问</title>'
            '<div style="font:15px/1.8 \'Microsoft YaHei\',sans-serif;'
            'max-width:420px;margin:18vh auto;padding:0 24px;color:#3a4653">'
            '<h1 style="font-size:18px">未开启局域网访问</h1>'
            '<p>请在电脑上的「设置 → 局域网访问」里打开开关，再刷新本页。</p></div>',
            status=403, mimetype='text/html')

    if path in ('/login', '/api/lan-login'):
        return None

    token = _settings.get('lan_token') or ''
    given = (request.cookies.get(LAN_COOKIE) or '').strip()
    if not given:
        given = (request.headers.get('X-JM-Token') or '').strip()

    if token and given == token:
        queue_data = request.get_json(silent=True) if path == '/api/queue' else None
        if path == '/api/queue' and not _settings.get('lan_allow_write') and (not isinstance(queue_data,dict) or queue_data.get('action') != 'add'):
            return jsonify(ok=False, error='请在电脑上开启局域网写入权限'), 403
        if (request.method, path) in LAN_LOCAL_ONLY:
            if path.startswith('/api/'):
                return jsonify(ok=False, local_only=True,
                               error='该操作只能在电脑本机执行'), 403
            return '该操作只能在电脑本机执行', 403
        # 删除 / 收藏默认也只给本机，除非电脑上打开了「允许手机删除和收藏」
        if (request.method, path) in LAN_WRITE_ON_REQUEST \
                and not _settings.get('lan_allow_write'):
            return jsonify(ok=False, local_only=True,
                           error='电脑上没开「允许手机删除和收藏」'), 403
        return None

    if path.startswith('/api/'):
        return jsonify(ok=False, need_login=True, error='需要访问口令'), 401
    return redirect('/login')


@app.route('/login')
def page_lan_login():
    if not _settings.get('lan_enabled') or _is_local_client():
        return redirect('/')
    return render_template('login.html', port=PORT)


@app.route('/api/lan-login', methods=['POST'])
def api_lan_login():
    data = request.get_json(silent=True) or {}
    code = str(data.get('token') or '').strip()
    ip = _client_ip()

    wait = _lan_lock_wait(ip)
    if wait > 0:
        return jsonify(ok=False, error='试错次数过多，请 %d 秒后再试' % wait), 429

    token = _settings.get('lan_token') or ''
    if not token:
        return jsonify(ok=False, error='尚未开启局域网访问'), 400

    if code != token:
        _lan_note_fail(ip)
        return jsonify(ok=False, error='访问口令不对'), 401

    _lan_note_ok(ip)
    resp = jsonify(ok=True)
    resp.set_cookie(LAN_COOKIE, token, max_age=30 * 24 * 3600,
                    httponly=True, samesite='Lax')
    return resp


@app.route('/api/lan', methods=['GET', 'POST'])
def api_lan():
    if request.method == 'GET':
        return jsonify(ok=True, **_lan_state())

    data = request.get_json(silent=True) or {}
    changed = False
    with _settings_lock:
        if 'enabled' in data:
            want = bool(data.get('enabled'))
            if want and not (_settings.get('lan_token') or ''):
                _settings['lan_token'] = _new_lan_token()
            if bool(_settings.get('lan_enabled')) != want:
                _settings['lan_enabled'] = want
                changed = True
        if 'default' in data:
            # 「启动时自动开启」：写默认值，同时让本次立即生效
            want = bool(data.get('default'))
            if want and not (_settings.get('lan_token') or ''):
                _settings['lan_token'] = _new_lan_token()
            if bool(_settings.get('lan_default')) != want:
                _settings['lan_default'] = want
                changed = True
            if bool(_settings.get('lan_enabled')) != want:
                _settings['lan_enabled'] = want
                changed = True
        if 'allow_write' in data:
            # 是否允许手机删除文件 / 增删收藏
            want = bool(data.get('allow_write'))
            if bool(_settings.get('lan_allow_write')) != want:
                _settings['lan_allow_write'] = want
                changed = True
        if data.get('reset_token'):
            _settings['lan_token'] = _new_lan_token()
            changed = True
    if changed:
        _save_settings()
    return jsonify(ok=True, changed=changed, **_lan_state())
