import hashlib
import os
import shutil
import threading
import tempfile
from flask import Response, jsonify, request, send_file
from .config import APP_DIR, app, get_fav_dir, get_pdf_dir
from .records import _safe_name


# PDF 首页封面缓存（文件名 → base64 PNG），避免每次轮询都重新渲染
_cover_cache = {}


# ----------------------------------------------------------------------------
# 在线阅读：把 PDF 每页渲染成 JPEG
#   缓存落在 数据目录/缓存/阅读/<hash>/0000.jpg，只保留最近阅读的 3 本。
#   「最近」按目录的修改时间判断，程序重启后依然有效。
# ----------------------------------------------------------------------------
READER_DIR = os.path.join(APP_DIR, '缓存', '阅读')
READER_KEEP = 3             # 只缓存最近阅读的 3 本
READER_DPI = 150            # 手机屏够用，体积和耗时大约是 300dpi 的一半
READER_QUALITY = 80

_reader_lock = threading.Lock()


def _reader_key(path):
    """Separate same-name PDFs and invalidate both caches on replacement."""
    stat = os.stat(path)
    identity = (os.path.normcase(os.path.abspath(path)), stat.st_ino,
                stat.st_size, stat.st_mtime_ns, READER_DPI, READER_QUALITY)
    return hashlib.sha256(repr(identity).encode('utf-8')).hexdigest()[:32]


def _reader_dir_for(path):
    return os.path.join(READER_DIR, _reader_key(path))


def _write_cache(target, cached, data):
    """Publish JPEGs atomically so simultaneous requests never see partial files."""
    os.makedirs(target, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=target, delete=False)
    try:
        with stream:
            stream.write(data)
        os.replace(stream.name, cached)
    finally:
        if os.path.exists(stream.name):
            os.unlink(stream.name)


def _resolve_pdf(filename, dir_opt=''):
    """把「文件名 + 目录」还原成磁盘上的 PDF 绝对路径，找不到返回 None。"""
    base_dir = get_pdf_dir()
    if dir_opt:
        allowed = {os.path.abspath(get_pdf_dir()).lower(),
                   os.path.abspath(get_fav_dir()).lower()}
        candidate = os.path.abspath(dir_opt)
        if candidate.lower() in allowed:
            base_dir = candidate
    path = os.path.join(base_dir, filename)
    return path if os.path.isfile(path) else None


def _reader_prune(keep_dir=None):
    """只留最近访问的 READER_KEEP 本，其余整目录删掉。"""
    try:
        if not os.path.isdir(READER_DIR):
            return
        items = []
        for name in os.listdir(READER_DIR):
            p = os.path.join(READER_DIR, name)
            if os.path.isdir(p):
                items.append((os.path.getmtime(p), p))
        items.sort()
        while len(items) > READER_KEEP:
            _, path = items.pop(0)
            if keep_dir and os.path.abspath(path) == os.path.abspath(keep_dir):
                continue
            shutil.rmtree(path, ignore_errors=True)
    except Exception as e:
        print('清理阅读缓存失败：%s' % e)


def _render_pdf_page(pdf_path, index):
    """渲染第 index 页为 JPEG 字节串。"""
    import pymupdf

    with _reader_lock:
        with pymupdf.open(pdf_path) as doc:
            if index < 0 or index >= doc.page_count:
                raise ValueError('页码超出范围（共 %d 页）' % doc.page_count)
            page = doc.load_page(index)
            zoom = READER_DPI / 72.0
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            return pix.tobytes('jpeg', jpg_quality=READER_QUALITY)


@app.route('/api/cover')
def api_cover():
    """
    把下载目录里 PDF 的第一页渲染成图片，作为「已下载」卡片的封面。

    卡片上只显示 84×112，所以按固定宽度 260px 渲染成 JPEG（几十 KB），
    首次渲染通常几毫秒到一两百毫秒，之后走内存缓存。
    """
    filename = _safe_name(request.args.get('file'))
    if not filename:
        return jsonify(ok=False, error='文件名无效'), 400

    # 收藏记录（不复制文件）可能指向收藏目录里的旧副本
    base_dir = get_pdf_dir()
    dir_opt = (request.args.get('dir') or '').strip()
    if dir_opt:
        allowed = {os.path.abspath(get_pdf_dir()).lower(),
                   os.path.abspath(get_fav_dir()).lower()}
        candidate = os.path.abspath(dir_opt)
        if candidate.lower() in allowed:
            base_dir = candidate

    path = os.path.join(base_dir, filename)
    if not os.path.isfile(path):
        return jsonify(ok=False, error='文件不存在'), 404

    cache_key = _reader_key(path)
    cached = _cover_cache.get(cache_key)
    if cached:
        return Response(cached, mimetype='image/jpeg',
                        headers={'Cache-Control': 'private, no-cache'})

    try:
        import pymupdf as fitz          # 1.28 起推荐这个包名，fitz 只是兼容别名
    except ImportError:
        try:
            import fitz
        except ImportError:
            return jsonify(ok=False,
                           error='未安装 PyMuPDF，无法生成封面（pip install pymupdf）'), 503

    try:
        with _reader_lock, fitz.open(path) as doc:
            if doc.page_count <= 0:
                return jsonify(ok=False, error='PDF 没有页面'), 400
            page = doc.load_page(0)
            width = page.rect.width or 1
            zoom = 260.0 / width            # 缩略图固定 260px 宽
            zoom = max(0.05, min(zoom, 2.0))
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            data = pix.tobytes('jpeg', jpg_quality=82)
    except Exception as e:
        return jsonify(ok=False, error='%s: %s' % (type(e).__name__, e)), 500

    if len(_cover_cache) > 120:
        _cover_cache.clear()
    _cover_cache[cache_key] = data
    return Response(data, mimetype='image/jpeg',
                    headers={'Cache-Control': 'private, no-cache'})


@app.route('/api/pdf-info')
def api_pdf_info():
    """在线阅读前的探测：页数、首页尺寸，同时把这本登记为「最近阅读」。"""
    filename = _safe_name(request.args.get('file'))
    if not filename:
        return jsonify(ok=False, error='文件名无效'), 400

    path = _resolve_pdf(filename, request.args.get('dir'))
    if not path:
        return jsonify(ok=False, error='文件不存在'), 404

    try:
        import pymupdf
    except ImportError:
        return jsonify(ok=False, error='未安装 PyMuPDF，无法在线阅读'), 503

    try:
        with _reader_lock, pymupdf.open(path) as doc:
            pages = doc.page_count
            if pages <= 0:
                return jsonify(ok=False, error='PDF 没有页面'), 400
            rect = doc.load_page(0).rect
            width = rect.width or 612.0
            height = rect.height or 792.0
    except Exception as e:
        return jsonify(ok=False, error='%s: %s' % (type(e).__name__, e)), 500

    target = _reader_dir_for(path)
    try:
        os.makedirs(target, exist_ok=True)
        os.utime(target, None)          # 刷新「最近访问」时间
    except Exception:
        pass
    _reader_prune(target)

    return jsonify(ok=True, pages=pages,
                   width=round(width, 2), height=round(height, 2),
                   dpi=READER_DPI)


@app.route('/api/page')
def api_page():
    """返回 PDF 某页的 JPEG；已渲染过就直接读缓存文件。"""
    filename = _safe_name(request.args.get('file'))
    if not filename:
        return jsonify(ok=False, error='文件名无效'), 400

    try:
        index = int(request.args.get('n') or 0)
    except Exception:
        return jsonify(ok=False, error='页码无效'), 400

    path = _resolve_pdf(filename, request.args.get('dir'))
    if not path:
        return jsonify(ok=False, error='文件不存在'), 404

    if index < 0:
        return jsonify(ok=False, error='页码无效'), 400
    target = _reader_dir_for(path)
    cached = os.path.join(target, '%04d.jpg' % index)
    if os.path.isfile(cached):
        try:
            os.utime(target, None)
        except Exception:
            pass
        return send_file(cached, mimetype='image/jpeg', conditional=True)

    try:
        data = _render_pdf_page(path, index)
    except ImportError:
        return jsonify(ok=False, error='未安装 PyMuPDF，无法在线阅读'), 503
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400
    except Exception as e:
        return jsonify(ok=False, error='%s: %s' % (type(e).__name__, e)), 500

    try:
        _write_cache(target, cached, data)
    except Exception as e:
        print('写入阅读缓存失败：%s' % e)

    return Response(data, mimetype='image/jpeg',
                    headers={'Cache-Control': 'private, no-cache'})
