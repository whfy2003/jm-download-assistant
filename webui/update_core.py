"""Windows local updater. Never served via Flask."""
from jmweb.core import install, rollback


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    window = tk.Tk()
    window.withdraw()
    window.attributes('-topmost', True)
    title = 'JM 下载核心管理'
    try:
        choice = messagebox.askyesnocancel(title,
            '是：选择已解压的官方源码并更新\n否：回退到上一次使用的版本\n取消：退出', parent=window)
        if choice is None:
            return
        if choice:
            folder = filedialog.askdirectory(title='选择 JMComic-Crawler-Python 解压目录', parent=window)
            if not folder or not messagebox.askokcancel(title,
                    f'将加载并执行此目录中的 Python 代码：\n{folder}\n\n请确认来自 hect0x7 官方 Releases。', parent=window):
                return
            result = '已安装下载核心 ' + install(folder)
        else:
            rollback()
            result = '已切换回上一版本'
        messagebox.showinfo(title, result + '。请重启下载助手后生效。', parent=window)
    except Exception as exc:
        messagebox.showerror(title, f'未切换版本。\n{type(exc).__name__}: {exc}', parent=window)
    finally:
        window.destroy()


if __name__ == '__main__':
    main()
