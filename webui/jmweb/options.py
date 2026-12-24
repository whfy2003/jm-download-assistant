from .config import OPTION_FILE, WORK_DIR, get_avs, get_pdf_dir
from .progress import _push_log


def _build_option(pdf_output=None, workspace=None):
    """
    载入 option.yml，并把两项路径对齐到本机实际位置：
      · img2pdf 的输出目录 pdf_dir → 当前设置的下载目录
      · 图片工作区 base_dir      → 程序目录下的 downloads\\
    以字符串方式改写，不改动磁盘上的 option.yml 文件。
    若设置里填了 AVS，则把它作为登录 cookies 注入，用于访问登录后才可见的内容。
    """
    import re

    import jmcomic

    with open(OPTION_FILE, 'r', encoding='utf-8') as f:
        text = f.read()

    def as_yaml_str(path):
        return '"' + path.replace('\\', '/').replace('"', '\\"') + '"'

    # PDF 成品输出目录
    new_text, count = re.subn(r'pdf_dir\s*:\s*.*', 'pdf_dir: ' + as_yaml_str(str(pdf_output or get_pdf_dir())),
                              text, count=1)
    if count == 0:
        # 配置里没有 pdf_dir 时，退回原始配置，避免意外
        new_text = text

    # 图片工作区：必须跟程序目录走，否则绿色版/安装版会写到打包机器的路径
    new_text, count = re.subn(r'base_dir\s*:\s*.*', 'base_dir: ' + as_yaml_str(str(workspace or WORK_DIR)),
                              new_text, count=1)

    if workspace:
        new_text, remove_images = re.subn(r'delete_original_file\s*:\s*true', 'delete_original_file: false', new_text, flags=re.I)
    option = jmcomic.create_option_by_str(new_text)

    if workspace:
        option._jm_remove_images = bool(remove_images)

    avs = get_avs()
    if avs:
        try:
            option.update_cookies({'AVS': avs})
        except Exception as e:
            _push_log('[提示] AVS 注入失败（将按未登录状态下载）：%s' % e)

    return option
