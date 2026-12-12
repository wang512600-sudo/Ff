#!/usr/bin/env python3
"""给 gtx-player-video 打 8K AVS3 补丁。

三处修改，缺一不可：
  1) SET_SYSINFO 的尺寸门 4096x2304 -> 8192x8192
     （原来是 7680>4096 直接 EINVAL，8K 根本进不到 vdec_create）
  2) codec_format() 查表补 case 17 -> VFORMAT_AVS3
     （原表里 17 号位是 -EINVAL）
  3) p->hevc 判定补上 AVS3
     （AVS2 走 HEVC 供电域 + PORT_TYPE_HEVC 帧块通路，AVS3 原来漏了，
       在错误通路上初始化 7680x4320 会把整机拖死）

用法：python3 patch_driver.py path/to/gtx_player_video.c
"""
import sys
import re

path = sys.argv[1]
src = open(path, encoding="utf-8").read()


def sub(pattern, repl, text, count=1, label=""):
    new, n = re.subn(pattern, repl, text, count=count)
    if n != count:
        raise SystemExit("补丁失败 [%s]：期望 %d 处，实际 %d 处" % (label, count, n))
    print("  OK %s" % label)
    return new


# 0) 兼容兜底：若头文件没有 VFORMAT_AVS3 宏就自己定义（实测值 17）
anchor = '#include "amports_gate.h"'
if anchor not in src:
    raise SystemExit("找不到 include 锚点，源码版本不对")
src = src.replace(
    anchor,
    anchor + "\n\n/* 8K AVS3: 5.15 media_modules 的 VFORMAT_AVS3 = 17 */\n"
    "#ifndef VFORMAT_AVS3\n#define VFORMAT_AVS3 17\n#endif",
    1,
)
print("  OK VFORMAT_AVS3 兜底宏")

# 1) 尺寸门
src = sub(
    r"info\.width > 4096 \|\| info\.height > 2304",
    "info.width > 8192 || info.height > 8192",
    src,
    label="尺寸门 4096x2304 -> 8192x8192",
)

# 2) 格式查表补 AVS3
src = sub(
    r"(?m)^(\s*)(case 22: return VFORMAT_HEVC;)",
    r"\1case 17: return VFORMAT_AVS3;\n\1\2",
    src,
    label="codec_format 补 case 17",
)

# 3) hevc 通路补 AVS3
src = sub(
    r"p->format == VFORMAT_AVS2;",
    "p->format == VFORMAT_AVS2 || p->format == VFORMAT_AVS3;",
    src,
    label="p->hevc 补 AVS3 帧块通路",
)

open(path, "w", encoding="utf-8").write(src)

# 硬校验
checks = [
    ("info.width > 8192 || info.height > 8192", "尺寸门"),
    ("case 17: return VFORMAT_AVS3;", "格式表"),
    ("p->format == VFORMAT_AVS2 || p->format == VFORMAT_AVS3;", "hevc 通路"),
    ("#define VFORMAT_AVS3 17", "兜底宏"),
]
for needle, name in checks:
    if needle not in src:
        raise SystemExit("验收失败：%s 不存在" % name)
print("补丁完成，三处全部就位：%s" % path)
