import json
import os
import sys
import threading
from flask import Flask


# ----------------------------------------------------------------------------
# 路径与运行参数
#   源码运行：数据放在项目根目录
#   打包运行：数据放在 exe 同级目录，静态资源取自解包目录
# ----------------------------------------------------------------------------
IS_FROZEN = getattr(sys, 'frozen', False)

if IS_FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = os.path.join(getattr(sys, '_MEIPASS', APP_DIR), 'webui')
else:
    RES_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    APP_DIR = os.path.dirname(RES_DIR)

OPTION_FILE = os.path.join(APP_DIR, 'option.yml')        # jmcomic 配置
WORK_DIR = os.path.join(APP_DIR, 'downloads')            # 图片工作区
SETTINGS_FILE = os.path.join(APP_DIR, 'settings.json')   # 目录设置

DEFAULT_PDF_DIR = os.path.join(APP_DIR, '漫画')
DEFAULT_FAV_DIR = os.path.join(APP_DIR, '收藏')

HOST = '0.0.0.0'      # 始终监听所有网卡，开关只决定是否放行局域网请求
PORT = 8080
RECENT_LIMIT = 500          # 兼容旧客户端显式请求 scope=recent；网页搜索使用全部记录
MAX_RUNTIME_LOGS = 200      # 状态区保留的最近运行日志行数
DISK_CACHE_SECONDS = 20     # 磁盘占用统计缓存

# ----------------------------------------------------------------------------
# 版本与项目信息（「检查更新」用）
# 发新版本时只要同步改 APP_VERSION，与 GitHub Release 的 tag 比较即可。
# ----------------------------------------------------------------------------
APP_VERSION = '2.1'
PROJECT_URL = 'https://github.com/whfy2003/jm-download-assistant'
RELEASES_URL = PROJECT_URL + '/releases/latest'
LATEST_RELEASE_API = ('https://api.github.com/repos/whfy2003/'
                      'jm-download-assistant/releases/latest')

app = Flask(__name__,
            template_folder=os.path.join(RES_DIR, 'templates'),
            static_folder=os.path.join(RES_DIR, 'static'))

# ----------------------------------------------------------------------------
# 目录设置（可在设置页修改，持久化到 settings.json）
# ----------------------------------------------------------------------------
_settings_lock = threading.Lock()
_settings = {'pdf_dir': DEFAULT_PDF_DIR, 'fav_dir': DEFAULT_FAV_DIR, 'avs': '',
             'app_version': '', 'domains': [],
             'lan_enabled': False, 'lan_token': '', 'lan_default': False,
             'lan_allow_write': False, 'core_update_prompt': True}


def _load_settings():
    if not os.path.exists(SETTINGS_FILE):
        _save_settings()      # 首次运行落盘一份，便于查看与备份
        return
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data.get('pdf_dir'), str) and data['pdf_dir'].strip():
            _settings['pdf_dir'] = data['pdf_dir'].strip()
        if isinstance(data.get('fav_dir'), str) and data['fav_dir'].strip():
            _settings['fav_dir'] = data['fav_dir'].strip()
        if isinstance(data.get('core_update_prompt'), bool):
            _settings['core_update_prompt'] = data['core_update_prompt']
        if isinstance(data.get('avs'), str):
            _settings['avs'] = data['avs'].strip()
        if isinstance(data.get('app_version'), str):
            _settings['app_version'] = data['app_version'].strip()
        if isinstance(data.get('domains'), list):
            _settings['domains'] = [str(x).strip() for x in data['domains'] if str(x).strip()]
        if isinstance(data.get('lan_enabled'), bool):
            _settings['lan_enabled'] = data['lan_enabled']
        if isinstance(data.get('lan_default'), bool):
            _settings['lan_default'] = data['lan_default']
        if isinstance(data.get('lan_allow_write'), bool):
            _settings['lan_allow_write'] = data['lan_allow_write']
        if isinstance(data.get('lan_token'), str):
            _settings['lan_token'] = data['lan_token'].strip()
    except Exception as e:
        print('读取 settings.json 失败：%s' % e)


def _save_settings():
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(_settings, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print('写入 settings.json 失败：%s' % e)
        return False


def get_pdf_dir():
    return _settings['pdf_dir']


def get_fav_dir():
    return _settings['fav_dir']


def get_avs():
    """登录 cookies 里的 AVS 值（可空）。用于访问登录后才可见的内容。"""
    return (_settings.get('avs') or '').strip()


def get_log_file():
    return os.path.join(get_pdf_dir(), 'jm_log.txt')


def get_fav_log():
    return os.path.join(get_fav_dir(), 'jm_fav_log.txt')


def _dir_for_scope(scope):
    if scope == 'fav':
        return get_fav_dir(), get_fav_log()
    return get_pdf_dir(), get_log_file()
