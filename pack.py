#!/usr/bin/env python3
"""
把云端编译出的 ARM64 裸内核 (arch/arm64/boot/Image) 打包成
这台 S928X 机器 U-Boot 能识别的 kernel.img。

关键约束（来自实机验证）：
  1. kernel.img = ANDROID! boot header + lzop 压缩的 kernel body + ramdisk
  2. body 必须是 lzop (89 4c 5a 4f)，不能是 gzip —— gzip 会让 U-Boot 加载失败、退回安卓
  3. header 用 CE 的模板（加载地址 0x02000000 / ramdisk 0x01000000），只更新 kernel_size
  4. dtb.img 不打包进来 —— 这台机是 kernel 和 dtb 分开 fatload 的，dtb 保持 S928X 原样

用法：
  python3 pack.py <裸内核Image> [-o 输出kernel.img] [--lzop /path/to/lzop]

依赖：
  - lzop 工具（apt install lzop）；若系统无 lzop，脚本会尝试 python-lzo 兜底
"""
import struct
import subprocess
import sys
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
HEADER_TPL = os.path.join(HERE, "boot_header_template.bin")
RAMDISK    = os.path.join(HERE, "ramdisk.img")

PAGE = 2048  # 与 CE boot header 的 page_size 一致


def lzop_compress(raw, lzop_bin="lzop"):
    """把裸内核压成 lzop 流。优先用系统 lzop 工具，失败则用 python-lzo。"""
    exe = shutil.which(lzop_bin)
    if exe:
        # 只用 -c（写 stdout）。再带 -o - 在部分 lzop 版本上会报参数互斥。
        p = subprocess.run([exe, "-9", "-c"],
                           input=raw, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        if p.returncode == 0 and p.stdout[:4] == b"\x89LZO":
            print(f"[pack] lzop 压缩完成: {len(raw)} -> {len(p.stdout)} 字节")
            return p.stdout
        print(f"[pack] 系统 lzop 失败: {p.stderr[:200]!r}, 尝试 python-lzo", file=sys.stderr)

    try:
        import lzo
    except ImportError:
        sys.exit("[pack] 错误: 需要 lzop 工具或 python-lzo (pip install python-lzop)")

    # 用 CE 内核的 lzop 头模板（38 字节, flags=0x03, adler32 校验）
    hdr = open(os.path.join(HERE, "lzop_header.bin"), "rb").read()
    assert len(hdr) == 38 and hdr[:4] == b"\x89LZO"
    out = bytearray(hdr)
    BLOCK = 256 * 1024
    n = 0
    for off in range(0, len(raw), BLOCK):
        chunk = raw[off:off + BLOCK]
        comp = lzo.compress(chunk)
        out += struct.pack(">I", len(chunk))   # 未压缩长度 (BE)
        out += struct.pack(">I", len(comp))    # 压缩长度 (BE)
        out += comp
        n += 1
    out += struct.pack(">II", 0, 0)            # 结束块
    print(f"[pack] python-lzo 压缩完成: {len(raw)} -> {len(out)} 字节, {n} 块")
    return bytes(out)


def align_up(x, a=PAGE):
    return (x + a - 1) // a * a


def main():
    if len(sys.argv) < 2:
        sys.exit("用法: python3 pack.py <裸内核Image> [-o 输出]")

    image_path = sys.argv[1]
    out_path = "kernel.img"
    lzop_bin = "lzop"
    if "-o" in sys.argv:
        out_path = sys.argv[sys.argv.index("-o") + 1]
    if "--lzop" in sys.argv:
        lzop_bin = sys.argv[sys.argv.index("--lzop") + 1]

    raw = open(image_path, "rb").read()
    # ARM64 Image 在 0x38 处是 'ARM' magic
    if raw[0x38:0x3b] != b"ARM":
        print(f"[pack] 警告: 输入文件 0x38 处不是 'ARM' ({raw[0x38:0x3b]!r})，确认这是裸内核 Image?",
              file=sys.stderr)

    kernel = lzop_compress(raw, lzop_bin)
    assert kernel[:4] == b"\x89LZO", "[pack] 错误: 压缩结果不是 lzop 格式"

    ramdisk = open(RAMDISK, "rb").read()
    header = bytearray(open(HEADER_TPL, "rb").read()[:PAGE])
    assert header[:8] == b"ANDROID!", "[pack] 错误: header 模板 magic 不对"

    # 只更新 kernel_size，其余字段（加载地址/tags/page/cmdline）全部沿用 CE
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 16, len(ramdisk))

    out = bytearray(header)
    out += kernel
    while len(out) % PAGE:
        out += b"\0"
    out += ramdisk
    while len(out) % PAGE:
        out += b"\0"

    open(out_path, "wb").write(out)
    print(f"[pack] 生成 {out_path}: 总长 {len(out)} 字节")
    print(f"[pack]   kernel_size={len(kernel)} ramdisk_size={len(ramdisk)} body@0x{len(header):x}={out[len(header):len(header)+4].hex()}")
    print("[pack] 完成。刷机时保持 dtb.img(S928X) 不变。")


if __name__ == "__main__":
    main()
