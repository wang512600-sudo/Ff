#!/usr/bin/env python3
"""给 S928X 内核树 amlogic-dvb-demux 补 Enigma2 legacy source 回调。

Enigma2 的 eDVBDemux::setSource() 发的是 DMX_SET_SOURCE_LEGACY
(_IOW('o', 49, int)，cmd=0x40046f31)。DVB core 看到该 ioctl 后会调用
dmxdev->set_legacy_source；当前 S5-capable 的 amlogic-dvb-demux 没有安装
这个回调，所以返回 ENOTTY，demux2 输入源切不到 dvr2/DMA_2。

本补丁只补这一个回调，不替换整颗原厂 aml_hardware_dmx.ko（后者硬编码
G12A CBUS，在 S928X 上会 panic，盒子上已被 modprobe blacklist）。

用法：
    python3 patch_demux_gtx_source.py kernel/common_drivers/drivers/dvb/demux/aml_dmx.c
"""
import sys
import re

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    src = f.read()


def sub(pattern, repl, text, count=1, label=""):
    new, n = re.subn(pattern, repl, text, count=count)
    if n != count:
        raise SystemExit("补丁失败 [%s]：期望 %d 处，实际 %d 处" % (label, count, n))
    print("  OK %s" % label)
    return new


# 1) of_machine_is_compatible()
src = sub(
    r'(?m)^(#include "aml_dmx\.h"[ \t]*)$',
    lambda m: m.group(1) + "\n#include <linux/of.h>",
    src,
    label="补 linux/of.h",
)

# 2) legacy source 常量 + 回调。放在 dmx_init() 之前，确保 _dmx_set_input /
#    _dmx_set_hw_source 这两个 static helper 已在作用域内。
callback = r'''/* GTX/Enigma2 legacy source ABI: dmxdev calls this from DMX_SET_SOURCE_LEGACY. */
#ifndef DMX_SOURCE_FRONT0
#define DMX_SOURCE_FRONT0 0
#define DMX_SOURCE_FRONT1 1
#define DMX_SOURCE_FRONT2 2
#define DMX_SOURCE_FRONT3 3
#define DMX_SOURCE_DVR0  16
#define DMX_SOURCE_DVR1  17
#define DMX_SOURCE_DVR2  18
#define DMX_SOURCE_DVR3  19
#endif

static int gtx_set_demux_source(struct dmxdev *dmxdev, unsigned int source)
{
	struct aml_dmx *pdmx = container_of(dmxdev, struct aml_dmx, dev);
	int hw_source;

	if (!pdmx->init)
		return -ENODEV;

	if (source <= DMX_SOURCE_FRONT3) {
		/* Live DVB: frontend TS0..TS3. */
		hw_source = FRONTEND_TS0 + (int)source;
		_dmx_set_input(&pdmx->dmx_ext.dmx, INPUT_DEMOD);
	} else if (source == DMX_SOURCE_DVR0) {
		/* TS file playback: E2 opens dvrN/demuxN; route demux2 -> DMA_2. */
		if (!dmxdev->demux || !dmxdev->demux->write)
			return -EOPNOTSUPP;
		if (pdmx->id > DMA_7)
			return -EOPNOTSUPP;
		/* DVB core refuses O_WRONLY dvr open when a legacy source callback
		 * exists and the demux frontend is still DMX_MEMORY_FE.  E2 writes
		 * TS through dmx.write/_dmx_write_from_user, so the mem frontend is
		 * not needed on the DVR path; drop it before dvr2 is opened.
		 */
		if (dmxdev->demux->frontend)
			dmxdev->demux->disconnect_frontend(dmxdev->demux);
		hw_source = DMA_0 + pdmx->id;
		_dmx_set_input(&pdmx->dmx_ext.dmx, INPUT_DEMOD);
	} else {
		/* E2 only uses DVR0; DVR1..3 are not routed on this platform. */
		return -EOPNOTSUPP;
	}

	return _dmx_set_hw_source(&pdmx->dmx_ext.dmx, hw_source);
}

'''
src = sub(
    r'(?m)^int dmx_init\(',
    lambda m: callback + m.group(0),
    src,
    label="补 gtx_set_demux_source()",
)

# 3) 在 dvb_dmxdev_init() 成功后安装回调。必须在 init 之后，因为
#    dvb_dmxdev_init() 内部会把 set_legacy_source 清零。
init_anchor = r'''(?ms)^(\tret = dvb_dmxdev_init\(&pdmx->dev, dvb_adapter\);\n\tif \(ret < 0\) \{\n\t\tdprint\("dvb_dmxdev_init failed: error %d\\n", ret\);\n\t\treturn -1;\n\t\}\n)'''
install = r'''	mutex_lock(&pdmx->dev.mutex);
	pdmx->dev.set_legacy_source =
		of_machine_is_compatible("gtmedia,gtx-combo") ?
		gtx_set_demux_source : NULL;
	mutex_unlock(&pdmx->dev.mutex);

'''
src = sub(
    init_anchor,
    lambda m: m.group(1) + install,
    src,
    label="安装 set_legacy_source 回调",
)

with open(path, "w", encoding="utf-8") as f:
    f.write(src)

checks = [
    ("#include <linux/of.h>", "of.h"),
    ("static int gtx_set_demux_source(", "回调定义"),
    ("pdmx->dev.set_legacy_source =", "回调安装"),
    ("DMX_SOURCE_DVR0", "DVR0 映射"),
    ("DMA_0 + pdmx->id", "demux id -> DMA"),
]
for needle, name in checks:
    if needle not in src:
        raise SystemExit("验收失败：%s 不存在" % name)
print("补丁完成，GTX legacy source 回调已就位：%s" % path)
