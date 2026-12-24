from .config import _save_settings, _settings


# ----------------------------------------------------------------------------
# 上游版本标识 / API 域名缓存
# ----------------------------------------------------------------------------
def _apply_cached_app_version() -> str:
    """
    把上次协商到的 APP_VERSION 注入 jmcomic 内存常量。

    jmcomic 的 APP_VERSION 只是请求头 tokenparam 里的一个字段，
    检测到更高版本时只改内存，进程退出就没了。这里启动时先填回去，
    服务端返回相同版本时就不会再走一遍 change APP_VERSION。
    """
    cached = (_settings.get('app_version') or '').strip()
    if not cached:
        return ''
    try:
        import jmcomic
        current = jmcomic.JmMagicConstants.APP_VERSION
        if current and jmcomic.JmcomicText.compare_versions(cached, current) <= 0:
            return current
        jmcomic.JmMagicConstants.APP_VERSION = cached
        return cached
    except Exception:
        return ''


# ----------------------------------------------------------------------------
# 依赖自检
#   源码版用自己创建的 venv 运行时，经常只装了 Flask，缺 PyMuPDF / img2pdf，
#   表现为「封面一片空白」「下载完只剩图片没有 PDF」。这里统一检查并在页面提示。
# ----------------------------------------------------------------------------
_REQUIRED_DEPS = (
    ('pymupdf', 'PyMuPDF', 'PDF 封面缩略图、在线阅读'),
    ('img2pdf', 'img2pdf', '下载完成后合并为 PDF'),
    ('PIL', 'Pillow', '图片解码（含 WebP）'),
    ('openpyxl', 'openpyxl', '导出漫画详情 Excel'),
)

_dep_missing_cache = None


def _missing_deps():
    """返回缺失依赖列表，每项是 {module, label, effect}。只检查一次。"""
    global _dep_missing_cache
    if _dep_missing_cache is not None:
        return _dep_missing_cache

    missing = []
    for module, label, effect in _REQUIRED_DEPS:
        try:
            __import__(module)
        except Exception:
            missing.append({'module': module, 'label': label, 'effect': effect})

    _dep_missing_cache = missing
    return missing


def _sync_app_version() -> str:
    """jmcomic 在内存里换过版本后写回 settings.json。"""
    try:
        import jmcomic
        current = jmcomic.JmMagicConstants.APP_VERSION
        if current and current != (_settings.get('app_version') or ''):
            _settings['app_version'] = current
            _save_settings()
        return current or ''
    except Exception:
        return ''


def _apply_cached_domains() -> list:
    """把上次缓存的域名列表注入 jmcomic，跳过阻塞式的域名探测。"""
    cached = _settings.get('domains') or []
    if not cached:
        return []
    try:
        from jmcomic import JmModuleConfig
        JmModuleConfig.DOMAIN_API_LIST = list(cached)
        JmModuleConfig.DOMAIN_API_UPDATED_LIST = list(cached)
        return list(cached)
    except Exception:
        return []


def _sync_domains() -> list:
    """jmcomic 探测到新域名后写回 settings.json（无变化不写盘）。"""
    try:
        from jmcomic import JmModuleConfig
        updated = [str(x) for x in (JmModuleConfig.DOMAIN_API_UPDATED_LIST or [])]
        if updated and sorted(updated) != sorted(_settings.get('domains') or []):
            _settings['domains'] = updated
            _save_settings()
        return updated
    except Exception:
        return []
