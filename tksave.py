from tksystem import *
from tkoffline import _require

enumsub = function("EnumChildWindows", wt.BOOL, H, ENUM, wt.LPARAM)
control_id = function("GetDlgCtrlID", ct.c_int, H)
parent = function("GetParent", H, H)
send_timeout = function(
    "SendMessageTimeoutW", wt.LPARAM, H, ct.c_uint, wt.WPARAM, wt.LPARAM, ct.c_uint, ct.c_uint, P(ct.c_size_t)
)


def send(h, pid, cmd, w=0, l=0):
    _require(pid_of(h) == pid, "控件归属变化")
    out = ct.c_size_t()
    _require(send_timeout(h, cmd, w, l, 2, 1800, ct.byref(out)), "保存窗口未响应")
    return out.value


def get_text(h, pid):
    buf = ct.create_unicode_buffer(1024)
    send(h, pid, 13, len(buf), ct.addressof(buf))
    return buf.value


def inspect(w, pid):
    result = []

    @ENUM
    def callback(h, ctx):
        if pid_of(h) == pid and visible(h):
            result.append((h, field(cls, h), control_id(h), field(cls, parent(h)), control_id(parent(h))))
        return True

    enumsub(w["hwnd"], callback, 0)
    return [
        (*fields, get_text(fields[0], pid))
        for fields in result
        if fields[1] in ["Button", "Edit", "ComboBox", "ToolbarWindow32", "ComboBoxEx32", "Static"]
    ]


import re


def save_details(d, extension=None):
    active = [w for w in d.other if w["enabled"] and w["klass"] == "#32770"]
    _require(
        len(active) == 1 and active[0]["title"] in ("文件另存为", "另存为", "保存文件", "保存"),
        "需要单一的本机另存为窗口",
    )
    w = active[0]
    d._ensure(w)
    rows = inspect(w, d.pid)

    def one(candidates):
        _require(len(candidates) == 1, "未能确定唯一的另存为控件")
        return candidates[0]

    edit = one([row for row in rows if row[1] == "Edit" and row[2] == 1001 and row[3] == "ComboBox"])
    button = one(
        [row for row in rows if row[1] == "Button" and row[2] == 1 and row[-1] in ("保存(&S)", "保存")]
    )
    path = one([row[-1] for row in rows if row[1] == "ToolbarWindow32" and row[3] == "Breadcrumb Parent"])
    _require(re.sub(r"^地址[:：]\s*", "", path) == str(d.folder), "默认文件夹不是本次回放目录")
    name = edit[-1]
    suffix = Path(name).suffix.lower()
    if suffix == ".tk2":
        _require(
            (
                name == d.r.file.stem + "_特性曲线.tk2"
                or re.fullmatch(r"TKSoft-\d{8}-\d{6}-[a-f0-9]{12}\.tk2", name)
            )
            and any(w["title"] in ("抽取特征数据", "自动抽取特征数据参数设置") for w in d.other)
            and extension in (None, ".tk2")
            and not (d.folder / name).with_suffix(".tkcfg").exists(),
            "不支持该抽取文件",
        )
    else:
        _require(
            suffix in [".bmp", ".txt", ".csv", ".xlsx", ".mat", ".cfg"]
            and (extension is None or suffix == extension)
            and (
                Path(name).stem == d.r.file.stem
                or re.fullmatch(r"TKSoft-\d{8}-\d{6}-[a-f0-9]{12}", Path(name).stem)
            )
            and Path(name).name == name,
            "保存文件名或类型与本任务不符",
        )
    _require(any(c[1] == "ComboBox" and ("*" + suffix) in c[-1].lower() for c in rows), "回放所选格式不符")
    return w, edit[0], button[0], d.folder / name


def unique_name(d, extension=None):
    from tkstore import tag

    w, edit, button, path = save_details(d, extension)
    if not path.exists():
        return path
    dest = d.folder / ("TKSoft-" + tag() + path.suffix.lower())
    _require(not dest.exists() and not dest.with_suffix(".tkcfg").exists(), "重名，未另存")
    d._ensure(w)
    buf = ct.create_unicode_buffer(dest.name)
    _require(send(edit, d.pid, 12, 0, ct.addressof(buf)) == 1, "文件名没有更新")
    time.sleep(0.15)
    _require(save_details(d, extension)[-1] == dest, "文件名回读不一致")
    return dest


def commit(d, extension):
    w, edit, button, path = save_details(d, extension)
    _require(not path.exists(), "原厂文件已存在，保留先前结果")
    d._ensure(w)
    _require(pid_of(button) == d.pid and parent(button) == w["hwnd"] and enabled(button), "无法确认保存按钮")
    d._send({"hwnd": button}, 0x00F5, 0, 0)
    return path


def cancel(d):
    active = [w for w in d.other if w["enabled"] and w["klass"] == "#32770"]
    _require(
        len(active) == 1 and active[0]["title"] in ("文件另存为", "另存为", "保存文件", "保存"),
        "没有可取消的另存为窗口",
    )
    w = active[0]
    d._ensure(w)
    buttons = [
        row[0] for row in inspect(w, d.pid) if row[1] == "Button" and row[2] == 2 and row[-1] == "取消"
    ]
    _require(len(buttons) == 1 and parent(buttons[0]) == w["hwnd"], "没有取消按钮")
    d._send({"hwnd": buttons[0]}, 0x00F5, 0, 0)


from tksystem import kernel, closehandle

_open_read = function("CreateFileW", H, wt.LPCWSTR, D, D, ct.c_void_p, D, D, H, lib=kernel)


def complete(path):
    from tkstore import simple

    if not simple(path) or path.stat().st_size < 1:
        return False
    handle = _open_read(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if not handle or handle == ct.c_void_p(-1).value:
        return False
    closehandle(handle)
    return True


def wait_output(path, d, timeout=180):
    until = time.monotonic() + timeout
    prior = None
    while time.monotonic() < until:
        _require(identity_of(d.pid) == d.started, "等待时回放进程改变")
        if complete(path):
            stamp = (path.stat().st_size, path.stat().st_mtime_ns)
            if stamp == prior:
                return stamp[0]
            prior = stamp
        else:
            prior = None
        if any(
            w["enabled"]
            and w["visible"]
            and w["klass"] == "#32770"
            and w["title"] not in ("文件另存为", "另存为", "保存文件", "保存")
            for w in windows(d.pid)
        ):
            raise ValueError("出现未预期的文件确认框，未继续")
        time.sleep(0.32)
    raise ValueError("未能确认文件已完成写入，请保留当前回放查看")
