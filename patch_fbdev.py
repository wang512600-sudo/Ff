#!/usr/bin/env python3
"""
给 Amlogic DRM fbdev 打开 free_scale / window_axis 的 sysfs 节点。

背景
----
common_drivers/drivers/drm/meson_fbdev.c 里已经实现了 Enigma2 需要的
两个节点（window_axis / free_scale），但注册时被两个条件挡住：

  1) if (!fbinfo->node && of_machine_is_compatible("gtmedia,gtx-combo"))
  2) pan_display 里同样用 of_machine_is_compatible("gtmedia,gtx-combo")
     决定是否把 crtc_w/h 退回成 var->xres/yres

而实际 DTB 根节点 compatible 是 "gtmedia,gt-combo"（少一个 x），
字符串永远对不上 -> 节点从未注册过，且 4K 皮肤 + 1080 输出时
crtc_w 被强制改回 3840 导致裁切。

补丁内容
--------
A) 注册条件改为只看 fb0（!fbinfo->node），不再依赖机器名。
   多两个只读/可写的 sysfs 文件，不写就不生效，对其它机器无副作用。

B) pan_display 的分辨率回退去掉机器名判断，改为
   "只有非 fb0 且输出宽 < 3840 才回退"，
   fb0 始终跟随真实 HDMI 输出分辨率，缩放交给 plane。
"""
import sys
import os

TARGET = "common_drivers/drivers/drm/meson_fbdev.c"

OLD_A = '''		if (!fbinfo->node && of_machine_is_compatible("gtmedia,gtx-combo")) {'''
NEW_A = '''		/* 原条件要求 of_machine_is_compatible("gtmedia,gtx-combo")，
		 * 但实际 DTB 是 "gtmedia,gt-combo"，永远不成立，节点从未注册。
		 * 改为只要求 fb0：多两个 sysfs 文件，不写不生效，无副作用。
		 */
		if (!fbinfo->node) {'''

OLD_C = '''		if (info->node != 0 || !of_machine_is_compatible("gtmedia,gtx-combo")) {
			DRM_INFO("%s, skip set_par's pan display\\n", __func__);
			return 0;
		}'''
NEW_C = '''		/* 原条件带 of_machine_is_compatible("gtmedia,gtx-combo")，
		 * 与 DTB 的 "gtmedia,gt-combo" 不符 -> E2 用
		 * FBIOPUT_VSCREENINFO 改分辨率时这里直接 return 0，
		 * fb0 的 mode 变了但硬件没应用 -> 整屏花格子。
		 * 改为只看 fb0。
		 */
		if (info->node != 0) {
			DRM_INFO("%s, skip set_par's pan display\\n", __func__);
			return 0;
		}'''

OLD_D = '''			if (!fbinfo->node && of_machine_is_compatible("gtmedia,gtx-combo"))
				sysfs_remove_group(&fbinfo->dev->kobj, &gtx_osd_group);'''
NEW_D = '''			if (!fbinfo->node)
				sysfs_remove_group(&fbinfo->dev->kobj, &gtx_osd_group);'''

OLD_B = '''	if (hdisplay <= 0 || vdisplay <= 0 || (hdisplay < 3840 &&
	    (info->node != 0 || !of_machine_is_compatible("gtmedia,gtx-combo")))) {
		hdisplay = var->xres;
		vdisplay = var->yres;
	}'''
NEW_B = '''	if (hdisplay <= 0 || vdisplay <= 0 ||
	    (hdisplay < 3840 && info->node != 0)) {
		/* fb0 始终跟随真实 HDMI 输出分辨率，缩放交给 plane；
		 * 只有 overlay 在小分辨率下才回退到 fb 自身尺寸。
		 * 原条件里的 of_machine_is_compatible("gtmedia,gtx-combo")
		 * 与 DTB 的 "gtmedia,gt-combo" 不符，导致 fb0 也被回退成
		 * 皮肤宽（4K 皮肤 + 1080 输出时 crtc_w 被撑到 3840 -> 裁切）。
		 */
		hdisplay = var->xres;
		vdisplay = var->yres;
	}'''


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else TARGET
    if not os.path.isfile(path):
        print("FATAL: 找不到 %s" % path)
        return 1
    s = open(path, encoding="utf-8", errors="replace", newline="").read()
    orig = s

    patches = [
        ("A 注册条件", OLD_A, NEW_A, "改为只看 fb0"),
        ("B pan_display 回退", OLD_B, NEW_B, "去掉机器名依赖"),
        ("C set_par 跳过判断", OLD_C, NEW_C, "改为只看 fb0"),
        ("D 卸载对称条件", OLD_D, NEW_D, "改为只看 fb0"),
    ]

    for name, old, new, desc in patches:
        if new in s:
            print("%s 已打过补丁，跳过" % name)
            continue
        if old not in s:
            print("FATAL: %s 原文没找到，源码可能已变" % name)
            return 1
        s = s.replace(old, new, 1)
        print("%s -> %s" % (name, desc))

    if s == orig:
        print("无需改动")
        return 0

    open(path, "w", encoding="utf-8", newline="").write(s)
    print("已写回 %s" % path)

    chk = open(path, encoding="utf-8", newline="").read()
    ok = True
    # 只允许 ioctl 兜底那一处保留（FBIO_WAITFORVSYNC 之后的 else if）
    lines = chk.splitlines()
    for i, line in enumerate(lines, 1):
        if 'gtx-combo' in line and not line.lstrip().startswith("*") \
                and "ioctl" not in line and "}" not in line:
            # 允许 L265 那处：} else if (of_machine_is_compatible("gtmedia,gtx-combo")) {
            if "else if (of_machine_is_compatible" in line:
                print("保留 ioctl 兜底判断 L%d（无害）" % i)
                continue
            print("WARN: L%d 仍有 gtx-combo 判断: %s" % (i, line.strip()))
    for must in ["gtx_osd_group", "dev_attr_free_scale", "dev_attr_window_axis"]:
        if must not in chk:
            print("FATAL: %s 不见了" % must); ok = False
    if "if (!fbinfo->node) {" not in chk:
        print("FATAL: 注册条件未生效"); ok = False
    print("自检: %s" % ("通过" if ok else "失败"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
