# -*- coding: utf-8 -*-
"""
源码版启动器（无窗口）

双击后用同目录的 .venv 在后台启动 webui/app.py：

  · 不弹任何控制台窗口，服务输出写进 logs/server.log
  · 服务已经在跑就只打开浏览器，不重复启动
  · 启动起来后自动打开浏览器，然后就退出
  · 想停止就运行同目录的 停止源码版.exe（仅关闭本目录服务）

打包（无窗口）：
  pyinstaller --noconfirm --onefile --windowed --name "启动源码版" ^
    --icon "E:\\JM web\\jm.ico" --distpath "E:\\JM web" ^
    --workpath "E:\\JM web\\_build\\launcher" --specpath "E:\\JM web\\_build" ^
    "E:\\JM web\\launch_source.py"
"""
import os
import subprocess
import sys
import time
import webbrowser
import psutil

PORT = 8080
CREATE_NO_WINDOW = 0x08000000      # Windows: 子进程别开控制台


def app_root():
    """exe 所在目录；源码直接运行时是脚本所在目录。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


ROOT = app_root()
PYTHON = os.path.join(ROOT, '.venv', 'Scripts', 'python.exe')
APP = os.path.join(ROOT, 'webui', 'app.py')
LOG = os.path.join(ROOT, 'logs', 'server.log')


# 通过系统自带的 Windows PowerShell 调用 WinRT，消息通过环境变量传入。
_TOAST_SCRIPT = """
$ErrorActionPreference = 'Stop'
$manager = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$doc = $manager::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText01)
$null = $doc.GetElementsByTagName('text').Item(0).AppendChild($doc.CreateTextNode($env:JM_TOAST_TEXT))
$toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
$toast.Tag = 'service'
$manager::CreateToastNotifier($env:JM_TOAST_APP).Show($toast)
"""


def windows_notify(text):
    import winreg
    app_id = 'JMDownloadAssistant.Source'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, 'Software\\Classes\\AppUserModelId\\' + app_id) as key:
        winreg.SetValueEx(key, 'DisplayName', 0, winreg.REG_SZ, 'JM 下载助手')
        icon = os.path.join(ROOT, 'jm.ico')
        if os.path.isfile(icon):
            winreg.SetValueEx(key, 'IconUri', 0, winreg.REG_SZ, icon)
    shell = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    subprocess.run(
        [shell, '-NoProfile', '-NonInteractive', '-Command', _TOAST_SCRIPT],
        env=dict(os.environ, JM_TOAST_APP=app_id, JM_TOAST_TEXT=text),
        creationflags=CREATE_NO_WINDOW, timeout=8, check=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def notify(text, *, timeout_ms=None):
    """双击优先发送系统通知，接口不可用时回退到弹窗。"""
    if '--quiet' in sys.argv:
        return
    if getattr(sys, 'frozen', False):
        try:
            windows_notify(text)
            return
        except (OSError, subprocess.SubprocessError, ImportError, KeyError):
            pass
        try:
            import ctypes
            user32 = ctypes.windll.user32
            timed_box = getattr(user32, 'MessageBoxTimeoutW', None)
            if timeout_ms and timed_box:
                timed_box(0, text, 'JM 下载助手', 0x40, 0, timeout_ms)
            else:
                user32.MessageBoxW(0, text, 'JM 下载助手', 0x40)
            return
        except Exception:
            pass
    try:
        print(text)
    except Exception:
        pass


def owner():
    """Only accept this directory's Python entry point or installed executable."""
    listeners = {c.pid for c in psutil.net_connections(kind='tcp')
                 if c.status == psutil.CONN_LISTEN and c.laddr.port == PORT}
    if not listeners:
        return None
    if len(listeners) != 1 or None in listeners or 0 in listeners:
        raise RuntimeError('无法确认端口归属，未操作任何程序。')
    process = psutil.Process(listeners.pop())
    exe = os.path.normcase(process.exe())
    if exe == os.path.normcase(os.path.join(ROOT, 'JM下载助手.exe')):
        return process
    if os.path.basename(exe) in ('python.exe', 'pythonw.exe'):
        args = process.cmdline()[1:]
        if args[:2] == ['-X', 'utf8']:
            args = args[2:]
        if len(args) == 1:
            script = args[0]
            if not os.path.isabs(script):
                script = os.path.join(process.cwd(), script)
            if os.path.normcase(os.path.abspath(script)) == os.path.normcase(APP):
                return process
    raise RuntimeError('端口 8080 正由其他程序或目录使用，未操作该进程。')


def stop():
    proc = owner()
    if proc is None:
        notify('服务未运行。', timeout_ms=3000)
        return 0
    if proc != owner():
        raise RuntimeError('端口归属已变化，请重新检查服务状态。')
    proc.terminate()
    proc.wait(timeout=8)
    notify('JM 下载助手已停止。', timeout_ms=3000)
    return 0


def open_page():
    if '--quiet' not in sys.argv:
        webbrowser.open('http://127.0.0.1:%d' % PORT)


def start():
    if owner():
        open_page()
        notify("服务已在运行。", timeout_ms=3000)
        return 0
    if not os.path.isfile(PYTHON):
        notify('找不到虚拟环境：\n%s\n\n.venv 可能被移动或删除了，请重新部署。' % PYTHON)
        return 1

    if not os.path.isfile(APP):
        notify('找不到程序入口：\n%s' % APP)
        return 1

    log_handle = None
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        log_handle = open(LOG, 'a', encoding='utf-8', errors='replace')
    except Exception:
        log_handle = None

    env = dict(os.environ)
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    env['PYTHONUTF8'] = '1'

    flags = CREATE_NO_WINDOW if os.name == 'nt' else 0

    try:
        child = subprocess.Popen(
            [PYTHON, '-X', 'utf8', APP],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle or subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            close_fds=True,
        )
    except Exception as e:
        notify('启动失败：\n%s' % e)
        return 1

    finally:
        if log_handle:
            log_handle.close()

    for _ in range(60):
        time.sleep(0.25)
        if owner():
            open_page()
            notify("服务已启动。", timeout_ms=3000)
            return 0
        if child.poll() is not None:
            break
    notify('服务启动失败或超时，请查看日志：\\n%s' % LOG)
    return 1


def main(action=start):
    try:
        return action()
    except (psutil.Error, OSError, RuntimeError) as error:
        notify('操作未完成：%s' % error)
        return 2


if __name__ == '__main__':
    sys.exit(main())
