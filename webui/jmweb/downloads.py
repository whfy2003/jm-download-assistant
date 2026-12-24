import os
import shutil
import tempfile
from .jobs import queue
from .integrity import VerifiedImages, check_pdf
from pathlib import Path
import sys
import threading
from flask import jsonify, request
from .config import WORK_DIR, app, get_log_file, get_pdf_dir
from .details import _save_detail
from . import logio
from .options import _build_option
from .progress import (
    _JmLoggerCapture,
    _TeeStream,
    _now,
    _progress_bump,
    _progress_reset,
    _progress_update,
    _push_log,
    _state,
    _state_lock,
)
from .records import _enrich, _fav_file_set, _find_downloaded


# ----------------------------------------------------------------------------
# 下载任务
# ----------------------------------------------------------------------------
def _verified_pdf(album, downloader, output=None):
    """Only accept the file reported by this album's export plugin, including overwrites."""
    paths = downloader.manifest_dict[album].get_export_filepath_list('pdf')
    if not paths:
        raise RuntimeError('未生成 PDF，请检查 img2pdf 依赖和合并日志')
    path = Path(paths[-1]).resolve()
    if path.parent != Path(output or get_pdf_dir()).resolve() or path.suffix.lower() != '.pdf':
        raise RuntimeError('PDF 输出路径与下载目录不符')
    with path.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            raise RuntimeError('PDF 文件头无效')
        stream.seek(max(0, path.stat().st_size - 1024))
        if b'%%EOF' not in stream.read():
            raise RuntimeError('PDF 文件不完整')
    expected = getattr(downloader, 'verified_pages', None)
    check_pdf(path, expected if isinstance(expected,int) else int(album.page_count or 0))
    return path.stem


def _cleanup_empty_dirs(root):
    if not os.path.isdir(root):
        return
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False):
        if os.path.abspath(dirpath) == os.path.abspath(root):
            continue
        try:
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
        except OSError:
            pass


def _run_download(jm_id, job=None):
    stage = None
    workspace = Path(WORK_DIR) / ("job-" + jm_id)

    with _state_lock:
        _state.update({
            'running': True, 'album_id': jm_id, 'title': '',
            'message': '程序运行中', 'ok': None,
            'started_at': _now(), 'finished_at': '', 'logs': [],
        })
    _progress_reset('正在获取本子信息…')

    original_stdout, original_stderr = sys.stdout, sys.stderr
    tee_out, tee_err = _TeeStream(original_stdout), _TeeStream(original_stderr)

    ok, message, title = False, '', ''
    try:
        import jmcomic
        jmcomic.JmModuleConfig.FLAG_ATOMIC_SAVE_IMAGE = True
        control = job.attach(jmcomic) if job else None
        destination = Path(get_pdf_dir()).resolve()
        if job:
            stage = tempfile.TemporaryDirectory(dir=destination, prefix='.jm-export-')

        # 用自定义 downloader 挂在 jmcomic 的下载回调上统计进度。
        # 这些回调由 jmcomic 自己在多线程里调用，_progress_* 内部已加锁。
        class _ProgressDownloader(VerifiedImages, jmcomic.JmDownloader):
            def raise_if_cancelled(self):
                # Old rollback cores lack DownloadControl. Check the local flag too.
                check = getattr(super(), 'raise_if_cancelled', None)
                if check:
                    check()
                if job:
                    job.check()

            def before_album(self, album):
                try:
                    total = int(getattr(album, 'page_count', 0) or 0)
                except Exception:
                    total = 0
                try:
                    photo_total = len(album)
                except Exception:
                    photo_total = 0
                _progress_update(phase='download', total=total,
                                 photo_total=photo_total,
                                 title=getattr(album, 'name', '') or '',
                                 note='')
                super().before_album(album)

            def before_photo(self, photo):
                # jmcomic 的 photo.index 从 1 开始（形如 album[1/12]）
                try:
                    index = int(getattr(photo, 'index', 0) or 0)
                except Exception:
                    index = 0
                _progress_update(photo_index=index,
                                 current=getattr(photo, 'name', '') or '')
                super().before_photo(photo)

            def after_image(self, image, img_save_path):
                super().after_image(image, img_save_path)
                _progress_bump(images=1)

            def after_photo(self, photo):
                super().after_photo(photo)
                _progress_bump(photos=1)

            def after_album(self, album):
                # 配置里 img2pdf 挂在 after_album，这一步耗时最长，单独显示
                self.check_manifest(album)
                _progress_update(phase='pdf', note='正在合并为 PDF…')
                super().after_album(album)

        option = _build_option(stage.name, workspace) if job else _build_option()
        with _JmLoggerCapture():
            sys.stdout, sys.stderr = tee_out, tee_err
            try:
                album, _downloader = jmcomic.download_album(
                    jm_id, option, downloader=_ProgressDownloader, **({"control":control} if control else {}))
            finally:
                sys.stdout, sys.stderr = original_stdout, original_stderr

        if job:
            job.check()
        title = _verified_pdf(album, _downloader, stage.name if stage else None)
        if job:
            with _state_lock:
                job.check()
                if destination != Path(get_pdf_dir()).resolve():
                    raise RuntimeError('下载目录发生变化，请重新提交')
                logio.save_download(get_log_file(), jm_id, title, Path(stage.name)/(title+'.pdf'))
                job.committed = True
            if getattr(option, '_jm_remove_images', False):
                shutil.rmtree(workspace,ignore_errors=True)
        else:
            logio.save_download(get_log_file(), jm_id, title)
        _cleanup_empty_dirs(WORK_DIR)

        # 下载完顺手把详情存进库，省得还要手动点「详情刷新」
        try:
            authors = getattr(album, 'authors', None) or []
            tags = getattr(album, 'tags', None) or []
            _save_detail({
                'id': str(getattr(album, 'album_id', jm_id) or jm_id),
                'title': getattr(album, 'name', '') or title,
                'author': '、'.join(authors) if authors else getattr(album, 'author', ''),
                'likes': getattr(album, 'likes', ''),
                'views': getattr(album, 'views', ''),
                'pages': int(getattr(album, 'page_count', 0) or 0),
                'tags': [str(x) for x in tags],
            })
            _push_log('[详情] 已记录作者 / 标签 / 点赞')
        except Exception as e:
            _push_log('[详情] 保存失败：%s' % e)

        ok, message = True, '下载完成'
        _progress_update(phase='done', percent=100, note='')
    except Exception as e:
        if job and job.cancelled:
            message, ok = '已取消下载', None
            _progress_update(phase='idle',note=message)
            return
        message = '%s: %s' % (type(e).__name__, e)
        _push_log('[下载失败] ' + message)
        _progress_update(phase='error', note='下载失败')
    finally:
        if stage:
            stage.cleanup()
        with _state_lock:
            _state.update({
                'running': job is not None, 'title': title,
                'message': message, 'ok': ok, 'finished_at': _now(),
            })


@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.get_json(silent=True) or {}
    jm_id = str(data.get('id', '')).strip()

    if not jm_id:
        return jsonify(ok=False, error='请输入本子编号'), 400
    if not jm_id.isascii() or not jm_id.isdigit():
        return jsonify(ok=False, error='编号必须是纯数字'), 400

    with _state_lock:
        if _state['running']:
            return jsonify(ok=False, error='已有下载任务在运行中，请稍候'), 409

    # 已经下过就要求前端再确认一次（前端点「重新下载」时带 force=true）
    if not data.get('force'):
        existed = _find_downloaded(jm_id)
        if existed is not None:
            item = _enrich([existed], get_pdf_dir(), fav_files=_fav_file_set())[0]
            return jsonify(ok=False, need_confirm=True, record=item,
                           error='该本子已经下载过')

    return queue.add([jm_id], single=True)
