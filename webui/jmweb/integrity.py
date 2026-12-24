"""Validate decoded pages before export and the completed PDF before publication."""
from pathlib import Path
import threading
from .progress import _progress_bump, _push_log, _state_lock, _state
from .reader import _reader_lock

_decode_slots = threading.BoundedSemaphore(3)


def check_image(path):
    from PIL import Image
    try:
        with _decode_slots, Image.open(path) as img:
            img.load()
    except (OSError, ValueError, SyntaxError):
        Path(path).unlink(missing_ok=True)
        raise


def check_pdf(path, expected):
    import pymupdf
    with _reader_lock, pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError('加密 PDF 无法校验，请检查导出设置')
        if not pdf.page_count or (expected and pdf.page_count != expected):
            raise ValueError(f'PDF 页数异常：预期 {expected}，实际 {pdf.page_count}')
        for page in pdf:
            if not page.get_images():
                raise ValueError(f'第 {page.number+1} 页缺少图片')
            page.get_pixmap(matrix=pymupdf.Matrix(0.1,0.1))


class VerifiedImages:
    """Retry only the affected image. Preserve upstream errors on final failure."""
    def on_image_failed(self, image, error):
        _push_log(f'图片 {image.index} 失败：{type(error).__name__}')
        super().on_image_failed(image,error)

    def download_by_image_detail(self, image):
        for attempt in range(3):
            self.raise_if_cancelled()
            try:
                super().download_by_image_detail(image)
            except Exception as error:
                self.raise_if_cancelled()
                if not attempt:
                    _progress_bump(failed=1)
                if attempt==2:
                    raise
                with _state_lock:
                    for entry in self.download_failed_image.copy():
                        if entry[0] is image and entry[1] is error:
                            self.download_failed_image.remove(entry)
                _push_log(f'补图 {attempt+1}/2 · 第 {image.index} 张')
            else:
                if attempt:
                    with _state_lock:
                        p = _state['progress']
                        p['repaired'] = p.get('repaired',0)+1
                        _progress_bump(failed=-1)
                    _push_log(f'已修复第 {image.index} 张')
                return

    def after_image(self, image, img_save_path):
        check_image(img_save_path)
        super().after_image(image, img_save_path)

    def check_manifest(self, album):
        self.raise_if_cancelled()
        self.raise_if_has_exception()
        by_photo = self.download_success_dict.get(album,{})
        count = sum(map(len,by_photo.values()))
        expected = int(album.page_count or 0)
        if not count or (expected and count != expected):
            raise ValueError(f'图片不完整，预期 {expected} 张，实际 {count} 张，已保留工作区')
        self.verified_pages = count
