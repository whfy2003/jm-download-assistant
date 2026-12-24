import io
import logging
import threading
from datetime import datetime
from .config import MAX_RUNTIME_LOGS


# ----------------------------------------------------------------------------
# 运行状态（单任务：同一时刻只跑一个下载）
# ----------------------------------------------------------------------------
_state_lock = threading.RLock()
_state = {
    'running': False,
    'album_id': '',
    'title': '',
    'message': '空闲',
    'ok': None,             # None=未跑过 / True=成功 / False=失败
    'started_at': '',
    'finished_at': '',
    'logs': [],
    # 下载进度：phase = idle / meta / download / pdf / done / error
    'progress': {
        'phase': 'idle',
        'done': 0,          # 已处理的图片数（含缓存命中）
        'total': 0,         # 总图片数（拿到本子详情后才知道）
        'percent': 0,
        'photo_done': 0,
        'photo_total': 0,
        'photo_index': 0,
        'current': '',      # 当前章节标题
        'title': '',        # 本子标题
        'note': '',         # 阶段说明文字
        'failed': 0,
    },
}


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _progress_reset(note=''):
    with _state_lock:
        _state['progress'] = {
            'phase': 'meta', 'done': 0, 'total': 0, 'percent': 0,
            'photo_done': 0, 'photo_total': 0, 'photo_index': 0,
            'current': '', 'title': '', 'note': note, 'failed': 0,
        }


def _progress_update(**fields):
    with _state_lock:
        p = _state['progress']
        p.update(fields)
        total = int(p.get('total') or 0)
        if total > 0:
            p['percent'] = max(0, min(100, int(int(p.get('done') or 0) * 100 / total)))


def _progress_bump(images=0, photos=0, failed=0):
    with _state_lock:
        p = _state['progress']
        if images:
            p['done'] = int(p.get('done') or 0) + images
        if photos:
            p['photo_done'] = int(p.get('photo_done') or 0) + photos
        if failed:
            p['failed'] = int(p.get('failed') or 0) + failed
        total = int(p.get('total') or 0)
        if total > 0:
            p['percent'] = max(0, min(100, int(int(p.get('done') or 0) * 100 / total)))


def _push_log(line):
    line = (line or '').rstrip()
    if not line:
        return
    with _state_lock:
        logs = _state['logs']
        logs.append(line)
        if len(logs) > MAX_RUNTIME_LOGS:
            del logs[:len(logs) - MAX_RUNTIME_LOGS]


class _TeeStream(io.TextIOBase):
    """把写到 stdout/stderr 的内容同时转发到界面状态区。"""

    def __init__(self, original):
        self._original = original
        self._buf = ''

    def write(self, s):
        try:
            self._original.write(s)
        except Exception:
            pass
        if not isinstance(s, str):
            return 0
        self._buf += s
        while '\n' in self._buf:
            line, self._buf = self._buf.split('\n', 1)
            _push_log(line)
        return len(s)

    def flush(self):
        try:
            self._original.flush()
        except Exception:
            pass


class _UiLogHandler(logging.Handler):
    """jmcomic 用 logging.getLogger('jmcomic') 输出，这里把它接到界面上。"""

    def emit(self, record):
        try:
            _push_log(self.format(record))
        except Exception:
            pass


class _JmLoggerCapture(object):
    def __init__(self):
        self.logger = logging.getLogger('jmcomic')
        self.handler = _UiLogHandler()
        self.handler.setFormatter(logging.Formatter(
            '[%(asctime)s] %(message)s', datefmt='%H:%M:%S'))

    def __enter__(self):
        self.logger.addHandler(self.handler)
        return self

    def __exit__(self, exc_type, exc, tb):
        self.logger.removeHandler(self.handler)
        return False
