# gtc-avs-build-kit — GT Combo (905X3) openATV 原版对齐补编 11 个解码模块

这是「打包好、直接能推 GitHub 运行」的整套配置，所有文件放对位置，不用再挑版本。

## 目录结构（按这个原样推送到仓库根目录）

```
.github/workflows/build-gtc-avs.yml   # GitHub Actions 工作流（已修正 2 处，见下）
align_crc.py                          # 编译后处理：查 SCS / 查 vermagic / 对齐 __versions CRC
gtc_target_crc.json                   # 目标 CRC 表 17178 条（module_layout=0xd0033066）
README.md                             # 本说明
MD5SUMS.txt                           # 本包内各文件 MD5
```

`build-gtc-avs.yml` 里是按仓库根目录引用 `align_crc.py` / `gtc_target_crc.json` 的，三者必须保持这个相对位置。

## 相对 Downloads 原始文件的改动（只动了 yml，脚本和 CRC 表原样未改）

`align_crc.py`、`gtc_target_crc.json` 与 `C:\Users\Administrator\Downloads` 里的一致，未修改。

`.github/workflows/build-gtc-avs.yml` 改了两处（均已实测源码仓库确认）：

1. **编译步补 `CONFIG_AMLOGIC_MEDIA_VDEC_AVS_MULTI=m`**
   仓库 `Media.mk` 里只有 `CONFIG_AMLOGIC_MEDIA_VDEC_AVS=m`（decoder 下没有 `avs/` 目录），
   而 AVS+ 源码在 `drivers/frame_provider/decoder/avs_multi/`，其 Makefile 按
   `CONFIG_AMLOGIC_MEDIA_VDEC_AVS_MULTI` 生成 `amvdec_mavs.ko`。不补的话 avs_multi 不参与编译，
   收集步骤直接 `MISS amvdec_mavs.ko` 退出。
2. **编译步补头文件路径 `EXTRA_CFLAGS+=-I$PWD/media/drivers/include -Wno-error`**
   仓库根 `Makefile` 的正式编译命令带 `EXTRA_INCLUDE := -I$(KERNEL_SRC)/$(M)/drivers/include`，
   模块引用 `regs/dos_registers*.h` 等寄存器头文件，缺这个 include 会找不到头文件。

另外把注释里「原版 82 个模块」更正为 73 个（实测盒子 `/lib/modules/5.15.196`：`extra` 28 + `kernel` 45 = 73 个 `.ko`）。

## 核对过的关键事实

- 仓库与分支存在且对得上：
  - `oe-alliance-kernels/linux-amlogic` @ `5.15.196`（Makefile 版本 5.15.196，含 `gtxcombo_defconfig`，其中 `CONFIG_CC_IS_CLANG=y`、`CONFIG_SHADOW_CALL_STACK=y` —— 这正是之前 clang 模块一 insmod 就崩的根源）
  - `oe-alliance-kernels/gtx-media-modules` @ `5.15.196`（11 个解码器目录及其 CONFIG 符号逐一核对过）：

| 模块 | 源码目录 | CONFIG |
|---|---|---|
| `amvdec_mavs`（AVS+） | `decoder/avs_multi/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AVS_MULTI`（**Media.mk 没有，已手动补**） |
| `amvdec_avs2` | `decoder/avs2/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AVS2` |
| `amvdec_avs2_fb` | `decoder/avs2_fb/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AVS2_FB` |
| `amvdec_avs3` | `decoder/avs3/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AVS3` |
| `amvdec_av1` | `decoder/vav1/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AV1` |
| `amvdec_av1_fb` | `decoder/vav1_fb/` | `CONFIG_AMLOGIC_MEDIA_VDEC_AV1_FB` |
| `amvdec_h264mvc` | `decoder/h264_mvc/` | `CONFIG_AMLOGIC_MEDIA_VDEC_H264_MVC` |
| `amvdec_h265_fb` | `decoder/h265_fb/` | `CONFIG_AMLOGIC_MEDIA_VDEC_H265_FB` |
| `amvdec_h266` | `decoder/h266/` | `CONFIG_AMLOGIC_MEDIA_VDEC_H266` |
| `amvdec_vc1` | `decoder/vc1/` | `CONFIG_AMLOGIC_MEDIA_VDEC_VC1` |
| `amvdec_vp9_fb` | `decoder/vp9_fb/` | `CONFIG_AMLOGIC_MEDIA_VDEC_VP9_FB` |

- `align_crc.py` + `gtc_target_crc.json` 在电脑上已用盒子上原版 GCC 模块（`box_firmware.ko`、`box_gtx_vtuner.ko`）试跑：
  48/48、47/47 条全部本来就对，改写 0、表外 0，`RESULT: OK`，脚本与表自洽。
- 盒子原版内核：`5.15.196 #1 SMP PREEMPT Thu Dec 3 20:38:37 UTC 2026`，openATV GCC 16.2.0，
  `module_layout=0xd0033066`、`kmalloc_caches=0x57aa315b`、`__platform_driver_register=0xf0a551ab`。
- 之前加载失败的 3 个模块（`avs2_fb` / `avs2` / `mavs`，CRC 虽对）：
  `.comment` 为 clang 17，机器码分别有 115 / 82 / 36 处 `ldr x30,[x18,#-8]!`（SCS 弹栈），
  而原版 GCC 模块 0 处；所以走 GCC + `--disable SHADOW_CALL_STACK` 重编是对的。

## 使用方法

1. 新建一个 GitHub 仓库（空仓库即可），把本文件夹内容（含 `.github` 隐藏目录）推到默认分支：
   ```bash
   git init
   git add -A
   git commit -m "add GTC decoder build workflow"
   git remote add origin https://github.com/<你>/<仓库>.git
   git push -u origin HEAD
   ```
2. 仓库页面 → Actions → 选 “Build GTC decoder modules (full set, 905X3 / original openATV 20261215 aligned)” → Run workflow。
   约 40–90 分钟（首次要编内核 Image + 树内模块 + 全部媒体模块）。
3. 下载 artifact `gtc-decoders-aligned`：
   - `aligned/*.ko`：最终可用 11 个（CRC 已对齐）
   - `raw/*.ko`：对齐前原始产物
   - `crc_report.txt`：每个模块改了哪些符号、表外符号（应为 `目标表外 0`）
   - `kernel.config`：本次编译的 `.config`（核对没有 `CONFIG_SHADOW_CALL_STACK`）
4. 先看报告：`RESULT: OK`、每个 ko `scs_pop=0`、`目标表外 0`。

## 放上盒子（GT Combo，原版内核 + 原版模块）

当前盒子已还原到原版内核/模块（原版 `Image` + `/lib/modules/5.15.196` 73 个 ko）。拿到 artifact 后：

```
/lib/modules/5.15.196/extra/frame_provider/decoder/legacy/
```
（目录不存在就建）放这 11 个 `.ko`，然后 `depmod -a 5.15.196`，重启。
验收不要只看 `insmod` 返回 0：还要看 `dmesg` 无 fault/Oops、模块正常 probe，再实测播放。

## 注意（原 README 漏掉或写错的地方）

- 盒子上原版模块是 **73 个**不是 82 个（`extra` 28 + `kernel` 45）。若 CRC 表统计口径按 82 个做的，表本身已实测自洽，不影响使用，仅数字记录更正。
- **微码限制**：原版 `video_ucode.bin`（1,690,368B，md5 `f2791df5d459069e4684dd63b48f62ee`，与 928 包里同名文件一致）里
  SM1/G12A 只带 `sm1_avs.bin / sm1_avs_multi.bin`（AVS+）、`g12a_avs2_mmu.bin`、`sm1_vc1*.bin`、
  `sm1_h264_mvc.bin`、`sm1_hevc_mmu_swap.bin`、`sm1_vp9_mmu.bin`、`sm1_mpeg12_multi.bin`；
  **没有 av1 / avs3 / h266(vvc) 的微码**。所以 11 个都能编能加载，但 905X3 上真正有意义的是
  **mavs(AVS+)、avs2、avs2_fb、vc1、h264mvc、h265_fb、vp9_fb**；avs3/av1/av1_fb/h266 加载成功也大概率解不了。
- `align_crc.py` 直接重写 `__versions` 是兜底：理想情况是用与原版一致的 `.config`（SCS 关）和同版本源码，让 genksyms 自然算出同样 CRC；
  报告里若 `改写` 条目很多，说明 `.config` 与原版有差异，建议人工扫一眼 `crc_report.txt` 确认没有结构性 ABI 差异再上机。
- 这套 11 个模块是 Amlogic 通用解码器代码（按运行时 SoC 选微码路径），同一分支编出来给别的 GTC 类机型也能用；
  但 `gtc_target_crc.json` 只对齐了 GTC 原版内核（`module_layout=0xd0033066`），别的机型的内核要先用那台内核的 CRC 表重新对齐。
