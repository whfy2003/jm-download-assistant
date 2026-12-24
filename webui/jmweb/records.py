import os
from datetime import datetime
from flask import jsonify, request
from .config import RECENT_LIMIT, app, get_fav_dir, get_fav_log, get_log_file, get_pdf_dir
from .details import _read_detail
from . import logio


def _attach_detail(item):
    """把详情字段并进一条记录。"""
    detail = _read_detail(item.get('id'))
    if detail:
        item['author'] = detail.get('author', '')
        item['tags'] = detail.get('tags', [])
        item['likes'] = detail.get('likes', '')
        item['views'] = detail.get('views', '')
        item['pages'] = detail.get('pages', '')
        item['has_detail'] = True
    else:
        item.setdefault('author', '')
        item.setdefault('tags', [])
        item.setdefault('likes', '')
        item.setdefault('views', '')
        item.setdefault('pages', '')
        item['has_detail'] = False
    return item


def _match_query(item, q):
    """中文/编号/标题/作者/标签 任意子串匹配。"""
    if not q:
        return True
    q = q.lower()
    if q in str(item.get('id', '')).lower():
        return True
    if q in str(item.get('name', '')).lower():
        return True
    if q in str(item.get('author', '')).lower():
        return True
    for tag in item.get('tags') or []:
        if q in str(tag).lower():
            return True
    return False


def _sort_records(records, sort):
    """sort=likes 按点赞数倒序；否则按时间倒序。"""
    if sort == 'likes':
        def likes_key(item):
            try:
                return int(str(item.get('likes') or '0').replace(',', '').strip() or 0)
            except Exception:
                return 0
        return sorted(records, key=likes_key, reverse=True)
    return sorted(records, key=lambda x: x.get('time', ''), reverse=True)

def _enrich(records, base_dir, fav_files=None):
    out = []
    for r in records:
        item = dict(r)
        item['exists'] = os.path.isfile(os.path.join(base_dir, r['file']))
        item['dir'] = base_dir
        if fav_files is not None:
            item['fav'] = r['file'] in fav_files
        _attach_detail(item)
        out.append(item)
    return out


def _enrich_fav(records):
    """
    收藏记录的文件位置：优先下载目录（新版只记名字），
    其次收藏目录（旧版本复制过去的副本）。
    """
    pdf_dir, fav_dir = get_pdf_dir(), get_fav_dir()
    out = []
    for r in records:
        item = dict(r)
        in_pdf = os.path.isfile(os.path.join(pdf_dir, r['file']))
        in_fav = os.path.isfile(os.path.join(fav_dir, r['file']))
        item['exists'] = in_pdf or in_fav
        item['dir'] = pdf_dir if in_pdf else (fav_dir if in_fav else pdf_dir)
        item['in_download'] = in_pdf
        item['fav'] = True
        _attach_detail(item)
        out.append(item)
    return out


def _list_pdf_names(directory):
    try:
        return {n for n in os.listdir(directory) if n.lower().endswith('.pdf')}
    except OSError:
        return set()


def _fav_file_set():
    legacy = get_fav_log()
    names = {r['file'] for r in logio.records(legacy)}
    return names | (_list_pdf_names(get_fav_dir()) - logio.excluded(legacy))


def _dir_writable(path):
    probe = os.path.join(path, '.jm_write_probe')
    try:
        with open(probe, 'w', encoding='utf-8') as f:
            f.write('x')
        os.remove(probe)
        return True
    except OSError:
        return False


def _unregistered_copies(known):
    legacy = get_fav_log()
    missing = _list_pdf_names(get_fav_dir()) - known - logio.excluded(legacy)
    for name in sorted(missing):
        try:
            stamp = datetime.fromtimestamp(os.path.getmtime(os.path.join(get_fav_dir(), name)))
        except OSError:
            continue
        yield name, stamp.strftime('%Y-%m-%d %H:%M:%S')


def _fav_records(scope='all'):
    """Index old copies once. Read-only directories still show unregistered PDFs."""
    with logio.library_lock:
        legacy = get_fav_log()
        rows = logio.records(legacy)
        copies = list(_unregistered_copies({r['file'] for r in rows}))
        warning = None
        if copies:
            try:
                logio.import_copies(legacy, copies)
            except Exception as e:
                warning = '收藏副本暂未登记：%s' % e
            rows.extend(dict(id='-', name=name[:-4], file=name, time=stamp)
                        for name, stamp in copies)
            rows.sort(key=lambda row: row['time'], reverse=True)
        if scope == 'recent':
            rows = rows[:RECENT_LIMIT]
        return rows, warning


def _find_downloaded(jm_id):
    aid = str(jm_id or '').strip()
    rows = logio.records(get_log_file(), aid=aid) if aid else []
    return rows[0] if rows else None


def _safe_name(raw):
    name = os.path.basename(str(raw or '').strip())
    if not name or name in ('.', '..') or '/' in name or '\\' in name:
        return None
    return name


# ----------------------------------------------------------------------------
# 路由 · 记录
# ----------------------------------------------------------------------------
@app.route('/api/records')
def api_records():
    q = (request.args.get('q') or '').strip()
    scope = 'recent' if request.args.get('scope') == 'recent' else 'all'
    sort = request.args.get('sort', 'time')

    records = logio.records(get_log_file(), scope)
    records = _enrich(records, get_pdf_dir(), fav_files=_fav_file_set())
    if q:
        records = [r for r in records if _match_query(r, q)]
    records = _sort_records(records, sort)

    return jsonify(ok=True, records=records, total=len(records),
                   scope=scope, q=q, sort=sort)


@app.route('/api/favorites')
def api_favorites():
    q = (request.args.get('q') or '').strip()
    scope = 'recent' if request.args.get('scope') == 'recent' else 'all'
    sort = request.args.get('sort', 'time')

    records, warning = _fav_records(scope)
    records = _enrich_fav(records)
    if q:
        records = [r for r in records if _match_query(r, q)]
    records = _sort_records(records, sort)

    writable = _dir_writable(get_fav_dir())
    if not writable:
        warning = warning or '收藏夹目录没有写入权限：可以查看，但收藏/删除会失败'

    return jsonify(ok=True, records=records, total=len(records),
                   scope=scope, q=q, sort=sort, fav_dir=get_fav_dir(),
                   writable=writable, warning=warning)


@app.route('/api/lookup')
def api_lookup():
    """
    输入编号后查一下是否已经下载过（精确匹配编号）。
    没下载过返回 ok=True, found=False。
    """
    jm_id = (request.args.get('id') or '').strip()
    record = _find_downloaded(jm_id)
    if record is None:
        return jsonify(ok=True, found=False, id=jm_id)

    item = _enrich([record], get_pdf_dir(), fav_files=_fav_file_set())[0]
    return jsonify(ok=True, found=True, record=item)
