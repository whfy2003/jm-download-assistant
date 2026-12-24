import os
import shutil
import threading
from .core import activate
from . import logio
from .progress import _push_log
from .core_release import check
from .access import _lan_ip_list, _new_lan_token
from .config import (
    APP_DIR,
    APP_VERSION,
    HOST,
    OPTION_FILE,
    PORT,
    RES_DIR,
    SETTINGS_FILE,
    WORK_DIR,
    _load_settings,
    _save_settings,
    _settings,
    _settings_lock,
    app,
    get_avs,
    get_fav_dir,
    get_fav_log,
    get_log_file,
    get_pdf_dir,
)
from .details import _auto_refresh_details_worker
from .runtime import _apply_cached_app_version, _apply_cached_domains, _missing_deps


def main():
    _load_settings()
    try:
        core = activate()
        threading.Thread(target=check, args=(core.__version__,), daemon=True).start()
    except Exception as error:
        print('下载核心不可用：', error)

    # 沿用上次的版本标识与域名列表，避免每次启动重新协商
    try:
        applied_version = _apply_cached_app_version()
        if applied_version:
            print('  版本标识 : %s（沿用上次）' % applied_version)
        cached_domains = _apply_cached_domains()
        if cached_domains:
            print('  域名缓存 : %s' % ', '.join(cached_domains))
    except Exception as e:
        print('  缓存注入失败：%s' % e)

    # 打包运行时，option.yml 会先随程序分发，这里补一份到数据目录
    if not os.path.exists(OPTION_FILE):
        src = os.path.join(RES_DIR, 'option.yml')
        if os.path.exists(src):
            try:
                shutil.copy2(src, OPTION_FILE)
            except Exception as e:
                print('释放 option.yml 失败：%s' % e)

    for d in (get_pdf_dir(), get_fav_dir(), WORK_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception as e:
            print('创建目录失败 %s：%s' % (d, e))

    for legacy in (get_log_file(), get_fav_log()):
        try:
            count = logio.migrate(legacy)
            print('记录库 %s：%d 条' % (logio.database_path(legacy), count))
        except Exception as error:
            message = '初始化记录库失败，原日志未修改，下次访问将重试：%s' % error
            print(message)
            _push_log(message)

    # 「启动时自动开启」打开就每次启动都开；关着则沿用上次保存的状态
    if _settings.get('lan_default') and not _settings.get('lan_enabled'):
        with _settings_lock:
            _settings['lan_enabled'] = True
        _save_settings()
    lan_on = bool(_settings.get('lan_enabled'))
    if lan_on and not (_settings.get('lan_token') or ''):
        with _settings_lock:
            _settings['lan_token'] = _new_lan_token()
        _save_settings()

    print('=' * 60)
    print('JM 下载助手 已启动  v%s' % APP_VERSION)
    print('  访问地址 : http://127.0.0.1:%d' % PORT)
    if lan_on:
        for ip in _lan_ip_list():
            print('  局域网   : http://%s:%d  （口令 %s）'
                  % (ip, PORT, _settings.get('lan_token')))
    else:
        print('  局域网   : 未开启（设置页可打开，改完即时生效）')
    print('  数据目录 : %s' % APP_DIR)
    print('  PDF 目录 : %s' % get_pdf_dir())
    print('  收藏目录 : %s' % get_fav_dir())
    print('  AVS 登录 : %s' % ('已配置' if get_avs() else '未配置（只能下载公开内容）'))
    print('  设置文件 : %s' % SETTINGS_FILE)
    missing = _missing_deps()
    if missing:
        print('  ' + '-' * 56)
        print('  [警告] 缺少以下依赖，相关功能不可用：')
        for item in missing:
            print('    - %-10s %s' % (item['label'], item['effect']))
        print('  安装命令 : pip install -r requirements.txt')
        print('  ' + '-' * 56)
    print('  关闭本窗口即停止服务')
    print('=' * 60)
    # 每周一轮：后台把「更新」超过 7 天的详情刷一遍（不阻塞启动）
    threading.Thread(target=_auto_refresh_details_worker, daemon=True).start()

    app.run(host=HOST, port=PORT, debug=False, threaded=True)
