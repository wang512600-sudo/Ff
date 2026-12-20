#!/usr/bin/env python3
"""把编译好的 AVS 模块的 __versions CRC 对齐到 GTC 原版 openATV 内核 (module_layout=0xd0033066)。

用法:
    python3 align_crc.py --target gtc_target_crc.json --out out_aligned *.ko

逻辑:
  1) 先检查机器码里有没有 SCS 弹栈指令 (ldr x30,[x18,#-8]! = 5e 8e 5f f8)。
     有就说明模块编译时带了 -fsanitize=shadow-call-stack，直接报错退出（改 CRC 救不了）。
  2) 检查 vermagic 必须是 5.15.196 SMP preempt mod_unload modversions aarch64。
  3) 把 __versions 段里每条符号的 CRC 改成 gtc_target_crc.json 里的值；
     目标表已含原版 Image __kcrctab 全量导出符号（含 aml_read_vcbus / tsync_get_av_threshold_min）；
     仍不在表里的符号保留编译原值，并在报告里列出。
  4) 输出报告并校验 module_layout == 0xd0033066。
"""
import argparse
import hashlib
import json
import os
import struct
import sys

SCS_POP = bytes.fromhex("5e8e5ff8")  # ldr x30, [x18, #-8]!
MODULE_LAYOUT_TARGET = 0xD0033066
VERMAGIC_WANT = "5.15.196 SMP preempt mod_unload modversions aarch64"


def sections(d):
    e_shoff = struct.unpack_from("<Q", d, 0x28)[0]
    e_shentsize = struct.unpack_from("<H", d, 0x3A)[0]
    e_shnum = struct.unpack_from("<H", d, 0x3C)[0]
    e_shstrndx = struct.unpack_from("<H", d, 0x3E)[0]
    shs = [struct.unpack_from("<IIQQQQIIQQ", d, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    st = shs[e_shstrndx][4]
    out = {}
    for sh in shs:
        nm = d[st + sh[0]:d.index(b"\0", st + sh[0])].decode()
        out[nm] = (sh[4], sh[5])
    return out


def vermagic(d):
    i = d.find(b"vermagic=")
    if i < 0:
        return None
    return d[i:i + 90].split(b"\0")[0].decode("latin1").split("=", 1)[1]


def versions(d, sec):
    if "__versions" not in sec:
        return None, None
    off, size = sec["__versions"]
    blob = d[off:off + size]
    res = {}
    for i in range(len(blob) // 64):
        crc = struct.unpack_from("<Q", blob, i * 64)[0] & 0xFFFFFFFF
        name = blob[i * 64 + 8:i * 64 + 64].split(b"\0")[0].decode("latin1")
        res[name] = (crc, off + i * 64)
    return res, blob


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="+")
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", default="out_aligned")
    ap.add_argument("--report", default="crc_report.txt")
    a = ap.parse_args()

    target = json.load(open(a.target, encoding="utf-8"))
    os.makedirs(a.out, exist_ok=True)
    lines = []
    failed = False

    for src in a.modules:
        name = os.path.basename(src)
        d = bytearray(open(src, "rb").read())
        old_md5 = hashlib.md5(d).hexdigest()

        scs = d.count(SCS_POP)
        vm = vermagic(d)
        lines.append(f"== {name}  size={len(d)} md5={old_md5} scs_pop={scs} vermagic={vm}")
        if scs:
            lines.append("   FAIL: 含 SCS 指令，模块编译时开了 shadow-call-stack，不能用于 GCC 内核")
            failed = True
            continue
        if vm != VERMAGIC_WANT:
            lines.append(f"   FAIL: vermagic 不符，期望 {VERMAGIC_WANT}")
            failed = True
            continue

        sec = sections(d)
        vers, _ = versions(d, sec)
        if not vers:
            lines.append("   FAIL: 没有 __versions 段")
            failed = True
            continue

        changed, same, unknown = [], [], []
        for sym, (crc, off) in vers.items():
            tgt = target.get(sym)
            if tgt is None:
                unknown.append((sym, crc))
                continue
            if crc == tgt:
                same.append(sym)
            else:
                struct.pack_into("<I", d, off, tgt)
                changed.append((sym, crc, tgt))

        lines.append(f"   CRC 条目 {len(vers)}: 本来就对 {len(same)}，改写 {len(changed)}，目标表外 {len(unknown)}")
        for sym, old, new in changed:
            lines.append(f"     patch {sym}: {old:#010x} -> {new:#010x}")
        for sym, crc in unknown:
            lines.append(f"     keep  {sym}: {crc:#010x} (原版 82 个模块里没有，保留编译值)")

        ml = vers.get("module_layout")
        if not ml or (struct.unpack_from("<I", d, ml[1])[0] != MODULE_LAYOUT_TARGET):
            lines.append("   FAIL: module_layout 未对齐到 0xd0033066")
            failed = True

        dst = os.path.join(a.out, name)
        open(dst, "wb").write(d)
        lines.append(f"   -> {dst}  md5={hashlib.md5(d).hexdigest()}")

    lines.append("")
    lines.append("RESULT: " + ("FAIL" if failed else "OK"))
    open(a.report, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
