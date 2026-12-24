"""Read upstream stable Releases. All network work runs outside the request threads."""
import json
import sys
import urllib.request
import webbrowser

from .config import _settings
from .core import version
from .progress import _push_log

RELEASES = 'https://github.com/hect0x7/JMComic-Crawler-Python/releases'
API = 'https://api.github.com/repos/hect0x7/JMComic-Crawler-Python/releases/latest'


def latest():
    req = urllib.request.Request(API, headers={'User-Agent': 'JM-Download-Assistant'})
    with urllib.request.urlopen(req, timeout=8) as response:
        data = json.load(response)
    if data.get('draft') or data.get('prerelease'):
        raise ValueError('不是稳定版')
    tag = data['tag_name']
    version(tag)
    return tag


def prompt(message):
    if sys.platform == 'win32':
        import ctypes
        answer = ctypes.windll.user32.MessageBoxW(
            None, message + '\n\n现在打开上游 Releases 页面吗？', 'JM 下载核心更新', 0x10024)
        if answer == 6:
            webbrowser.open(RELEASES)


def check(current):
    try:
        tag = latest()
        newer = version(tag) > version(current)
    except Exception as exc:
        _push_log(f'下载核心 {current}，本次更新检查失败（{type(exc).__name__}），可继续使用。')
        return
    if newer:
        message = (f'下载核心 {current} 可更新至 {tag}。\n'
                   '下载 Source code (zip) 并解压，运行“更新下载核心.cmd”，选择解压目录，重启后生效。')
        _push_log(message)
        if _settings['core_update_prompt']:
            prompt(message)
    else:
        _push_log(f'下载核心 {current}，未发现更新。')
