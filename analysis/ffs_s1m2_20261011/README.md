# ffs_s1m2_20261011 — S1M2 FunctionFS 越界读实机验证材料

随 PR「S1M2 FunctionFS 越界读（缺陷 B）实机验证报告」（docs/S1M2-ffs-越界读实机验证-中文.md）发布。

| 文件 | 说明 |
| --- | --- |
| `ffs_probe.c` | libusb 探针（GET_INTERFACE 越界读，256 点粗扫 + 细扫模式） |
| `ffs_probe_io.m` | 早期 IOKit 版本（macOS，保留作对照；libusb 版为主） |
| `ffs_scan.txt` | 256 点粗扫原始输出（每点双读 + 稳定性标记） |
| `fine_confirm1/2.csv/txt` | 两个局部 wIndex 范围细扫（各 256 行，不是 230 个粗扫成功点的独立会话复验） |
| `fine_omo.csv/txt` | 'omo' 网格细扫（证伪字符串假说） |
| `fine_obj_tail.csv/txt` | 对象尾部区域细扫 |
| `fine_pattern78.csv/txt` | 0x78 周期簇细扫（0xE000-0xF700） |
| `f_fs_panasonic.diff` | 官方 OSS 源 f_fs.c 与主线 4.19.124 的差异摘录（公开源码派生） |
| `OSS_KERNEL_ANALYSIS.md` | 官方 OSS 源码安全相关配置分析（nokaslr/KALLSYMS_ALL/nr_cpu=1/ioctl 编号） |

数据文件均为内核字节值读数，无序列号/凭据/私人媒体。CSV 格式：`wIndex,读数1,读数2`（txt 为人读扩展视图）。

2026-12-03 更正：粗扫稳定成功 230 点包含正常基线，非零候选为 229；五份 fine CSV 合计 8194 行。CLI 使用位置参数，默认仅 7 个预设点，粗扫须传 `500 full`，细扫须传 `500 fine START END`；CSV 固定为 `ffs_leak.csv`。命令、准确范围与证据限制见对应中文报告。原 CSV/TXT 保留不变。
