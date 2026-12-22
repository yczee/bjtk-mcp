"""Operation names from the existing offline desktop transport, with bounded geometry."""

NAMES = {
    "file_tab": "文件",
    "curve_tab": "显示控制与曲线编辑",
    "analysis_tab": "统计与分析处理",
    "auxiliary_tab": "辅助工具",
    "help_tab": "帮助",
    "full_wave": "全部波形",
    "partial_wave": "部分波形",
    "curve_reset": "曲线复位",
    "curve_distribute": "曲线均匀分布",
    "graph_export": "图形文件",
    "data_export": "数据文件",
    "graph_custom": "个性图形",
    "extrema": "极值分析",
    "time_extrema": "时间段极值分析",
    "control_analysis": "传统电站电气系统",
    "new_energy_analysis": "新能源控制系统",
    "manual_extract": "手动抽取数据",
    "auto_extract": "自动抽取数据",
    "enlarge_curve": "曲线放大",
    "shrink_curve": "曲线缩小",
    "curve_up": "曲线上移",
    "curve_down": "曲线下移",
    "stretch_wave": "拉伸波形",
    "compress_wave": "压缩波形",
    "pan_vertical": "窗口上下移动",
    "show_curve": "复现曲线",
    "hide_curve": "隐藏曲线",
    "select_primary": "一次值",
    "select_secondary": "二次值",
    "select_pu": "标幺值",
    "horizontal_pan": "实时平移",
    "collapse_overlap": "消除覆盖",
}

# Always resolve visible labels on the current page, never replay a desktop position.
NAMES.update(
    {
        "hydro_analysis": "水轮机调速系统",
        "steam_analysis": "汽轮机调速系统",
        "adaptive_filter": "通道自适应滤波",
        "low_frequency": "低频分析",
    }
)
ANALYSIS_MENUS = {
    "storage_2024": "GB_T 36548-2024储能规范",
    "storage_2018": "GB_T 36548-2018储能规范",
    "storage_charge_time": "储能充放电时间测试",
    "storage_charge_power": "储能充电状态有功调节能力测试",
    "storage_discharge_power": "储能放电状态有功调节能力测试",
    "storage_reactive": "储能无功功率调节分析测试",
    "frequency_step": "频率阶跃一次调频",
    "frequency_grid": "网频扰动一次调频",
    "inertia": "惯量响应",
    "damping": "阻尼控制能力",
    "svg_harmonics": "SVG注入谐波电流检测",
    "pv_2015": "GB_T 31365-2015光伏发电站接入电网检测规程",
    "traditional_step": "阶跃响应",
    "time_constant": "时间常数",
    "pss": "PSS试验",
    "load_rejection": "甩负荷",
    "deexcitation": "灭磁试验",
    "voltage_build": "零起升压",
    "sync_analysis": "同期试验",
    "mock_sync": "假同期试验",
}
ANALYSIS_MENUS.update(
    {
        "storage18_charge": "储能充电响应测试",
        "storage18_discharge": "储能放电响应测试",
        "storage18_switch": "储能充放电转换测试",
        "storage18_rise": "储能升有功调节能力测试",
        "storage18_fall": "储能降有功调节能力测试",
        "storage18_dc": "储能直流分量测试",
        "storage18_reactive": "储能无功功率调节能力测试",
        "pv_control": "光伏电站有功功率控制能力",
    }
)
NAMES.update(
    {
        "switch_basic": "开关特性",
        "switch_speed": "开关特性(含速度)",
        "zero_all": "全部通道",
        "zero_selected": "选中通道",
        "zero_reset_all": "复归全部通道",
        "zero_reset_selected": "复归选中通道",
        "fundamental_frequency": "基波频率",
        "fundamental_rms": "基波有效值",
        "harmonic_value": "谐波值",
        "instant_value": "瞬时值",
        "total_rms": "全有效值",
        "true_rms": "真有效值",
        "pwm_wave": "pwm基波波形",
        "harmonic_time": "时刻分析",
        "harmonic_interval": "区间分析",
        "harmonic_all": "全部时间",
    }
)
ANALYSIS_WINDOWS = (
    "充电状态有功功率控制测试",
    "放电状态有功功率控制测试",
    "GB/T36548-2024 无功功率调节能力分析",
    "阻尼控制能力分析",
    "SVG注入谐波电流检测",
    "阶跃响应",
    "时间常数",
    "PSS试验",
    "甩负荷",
    "灭磁试验",
    "零起升压",
    "同期试验",
    "假同期试验",
    "充电响应分析",
    "放电响应分析",
    "充、放电转换分析",
    "升有功功率调节能力测试",
    "降有功功率调节能力测试",
    "储能直流分量测试",
    "储能无功功率调节能力测试",
    "光伏电站有功功率控制能力测试",
)
NOTICES = ("没有发现一次调频计算相关通道", "没有发现一次扰动计算相关通道", "没有发现惯量计算相关通道")
SELECTIONS = {
    "select_csv": ".csv",
    "select_txt": ".txt",
    "select_mat": ".mat",
    "select_excel": ".xlsx",
    "select_comtrade": ".cfg",
}
WIZARDS = ("选择导出文件类型", "TXT文件输出设置", "Excel文件输出设置", "CSV文件输出设置")
SIMPLE_CLOSE = (
    (
        "自定义保存图片",
        "抽取特征数据",
        "自动抽取特征数据参数设置",
        "保存色彩选择",
        "时间段极值分析",
        "曲线分析",
        "离线分析",
        "极值分析",
        "充放电时间测试",
        "选择要显示的曲线",
        "显示隐藏的曲线",
        "时间段选择",
        "波形显示时间段选择",
        "选择时间段",
        "时间段选取",
        "选择显示时间段",
    )
    + WIZARDS
    + ANALYSIS_WINDOWS
)
TRADITIONAL = {
    "traditional_step": "阶跃响应",
    "time_constant": "时间常数",
    "pss": "PSS试验",
    "load_rejection": "甩负荷",
    "deexcitation": "灭磁试验",
    "voltage_build": "零起升压",
}


def traditional_title(title, record):
    if not isinstance(title, str) or " - " not in title:
        return None
    channel, _, kind = title.rpartition(" - ")
    if kind in TRADITIONAL.values() and channel in [ch.name for ch in record.channels]:
        return {"channel": channel, "kind": kind}


NAMES["pq_tab"] = "电能质量与功率变化"


def commands():
    from tkbridge import ACTIONS
    from tkpq import COMMANDS
    import tkforms

    return sorted(
        set(ACTIONS)
        | tkforms.COMMANDS
        | COMMANDS
        | set(NAMES)
        | set(ANALYSIS_MENUS)
        | {
            "observe",
            "menu_cancel",
            "custom_select",
            "custom_original",
            "custom_relative",
            "custom_apply",
            "custom_save",
            "extract_add",
            "extract_save",
            "extract_rules",
            "auto_begin",
            "auto_x",
            "auto_y",
            "feature_ok",
            "storage_measured",
            "storage_reference",
            "storage_pulse",
            "storage_tolerance",
            "time_by_day",
            "time_by_hour",
            "fresh_name",
            "cancel_save",
            "storage_per_unit",
            "storage_actual",
            "range_duration",
            "range_start",
            "range_cursors",
            "range_apply",
        }
    )
