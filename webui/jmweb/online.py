"""Read-only catalog. Keep requests bounded and load details only for visible rows."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, local
from time import monotonic
import re

from flask import request, jsonify, Response
from .config import app, get_avs
from .options import _build_option

_pool = ThreadPoolExecutor(4, thread_name_prefix='catalog')
_session = local()
_lock = Lock()
_cache = OrderedDict()
_pending = {}
SEARCH = {'all':'search_site', 'author':'search_author', 'tag':'search_tag', 'work':'search_work'}
FEEDS = {'week':'week_filter', 'latest':'latest', 'random':'random_recommend'}


def _client():
    avs = get_avs()
    if getattr(_session, 'avs', None) != avs or monotonic() >= _session.expires:
        _session.client = _build_option().build_jm_client()
        _session.avs = avs
        _session.expires = monotonic() + 300
    return _session.client


def _load(key, fn, seconds=180):
    key = (hash(get_avs()), key)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > monotonic():
            return hit[1]
        future = _pending.get(key)
        if future is None:
            if len(_pending) >= 48:
                raise RuntimeError('busy')
            future = _pending[key] = _pool.submit(lambda: fn(_client()))
    try:
        value = future.result(timeout=45)
        if seconds:
            with _lock:
                _cache[key] = (monotonic() + seconds, value)
                while len(_cache) > 160:
                    _cache.popitem(last=False)
        return value
    finally:
        with _lock:
            if _pending.get(key) is future:
                del _pending[key]


def _text(value):
    if isinstance(value, list):
        return '、'.join(map(str, value))
    return str(value or '')


def _tags(items):
    return [str(x).strip() for x in items if x] if isinstance(items, (list,tuple)) else []


@app.get('/api/online')
def catalog():
    args = request.args
    kind = args.get('kind','all')
    word = args.get('q','').strip()
    page = args.get('page',1,type=int)
    order = args.get('order','mr')
    category = args.get('category','0')
    year, month = args.get('year',''), args.get('month','')
    if (kind not in (*SEARCH,*FEEDS) or not 1 <= page <= 10000 or
            kind in SEARCH and not 0 < len(word) <= 160 or
            order not in ('mr','old','mv','tf','mp','tr','md') or
            category not in ('0','doujin','single','short','another','hanman','meiman') or
            year and not re.fullmatch('[12][0-9]{3}',year) or
            month and (not year or not re.fullmatch('0?[1-9]|1[0-2]',month))):
        return jsonify(ok=False,error='请检查关键词、年月或筛选条件'),400

    def query(client):
        if kind in SEARCH:
            result = getattr(client,SEARCH[kind])(word, page=page, order_by=order,
                          category=category, year=year or None, month=month or None)
        elif kind == 'random':
            result = client.random_recommend()
        else:
            result = getattr(client,FEEDS[kind])(page=page)
        rows = []
        for aid, info in result.content:
            if not re.fullmatch('[0-9]+', str(aid)):
                continue
            rows.append(dict(id=str(aid), title=_text(info.get('name')) or str(aid),
                             author=_text(info.get('author')), tags=_tags(info.get('tags'))))
        return dict(ok=True, items=rows, pages=max(page,result.page_count or 1),
                    total=result.total or len(rows))
    try:
        return jsonify(_load((kind,word,page,order,category,year,month),query,
                             0 if kind=='random' else 180))
    except Exception as exc:
        app.logger.warning('catalog %s: %s',kind,type(exc).__name__)
        return jsonify(ok=False,error='暂时无法获取在线内容，请稍后重试'),502


@app.get('/api/online/<int:aid>/<part>')
def catalog_item(aid, part):
    if part not in ('cover','tags') or aid<=0:
        return '',404
    def fetch(client):
        if part == 'tags':
            album = client.get_album_detail(str(aid))
            return dict(tags=_tags(album.tags),author=_text(album.authors))
        from jmcomic import JmcomicText
        resp = client.get_jm_image(JmcomicText.get_album_cover_url(str(aid)))
        if not resp.is_success:
            raise ValueError('cover unavailable')
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(resp.content)) as img:
            img.thumbnail((220,320))
            buf = BytesIO()
            img.convert('RGB').save(buf,'JPEG',quality=82)
            return buf.getvalue()
    try:
        value = _load((aid,part),fetch,900)
        if part=='cover':
            return Response(value,mimetype='image/jpeg',headers={'Cache-Control':'private,max-age=600'})
        return jsonify(value)
    except Exception:
        return jsonify(error='详情暂不可用'),502
