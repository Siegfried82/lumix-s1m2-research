# Panasonic LUMIX DC-S1M2 — FunctionFS 越界读（缺陷 B）实机验证报告

> 贡献者状态注（2026-10-11）：实机结果属**作者本机观察**（S1M2，固件 V1.4），本项目未独立复现。
> 本报告与 [S1RM2-ffs-OOB-漏洞报告-中文.md](S1RM2-ffs-OOB-漏洞报告-中文.md)（Yooglery，S1RM2）互补：该报告给出 S1RM2 的实机陈述与 S1M2 官方源码关联；本报告给出 **S1M2 V1.4 部署版本的实机读取验证**，补齐本项目进度记录中「运行 V1.4 漏洞 / USB 功能与部署版本」的缺口。
> 无序列号、无网络凭据、无私人媒体；字节读数的完整运行时语义未独立确认。
> 更正（2026-12-03）：保留原始 CSV/TXT，修正文档调用、输出文件名和统计口径。230 个稳定成功点含 wIndex=0 基线，非零候选为 229；五份细扫 CSV 合计 8194 行。源码的 fine 步进为 wIndex +1，不能将旧日志的“4-byte stride”文字当作内存地址证明。

## 0. 摘要（TL;DR）

作者报告向 S1M2 V1.4（`04DA:2382`，接口0=PTP class6）发送 `GET_INTERFACE` 请求。提交的 256 点粗扫中，**230 点双读稳定成功 = 1 个 wIndex=0 正常基线 + 229 个非零索引候选**，另有 26 点 PIPE。数据与 f_fs.c `current_alt_setting[]` 越界读假设相符；本次离线更正只核对提交数据与工具，未独立复现机身行为或证明所有字节的内存语义。

**越界写（缺陷 A，SET_INTERFACE）未在本机测试**（死机风险，作者决定暂缓）——显式列为未知，见 §5。

## 1. 受影响目标

| 项 | 值 |
| --- | --- |
| 设备 | Panasonic LUMIX DC-S1M2（序列号不公开） |
| 固件版本 | V1.4（官方升级包基线核对一致） |
| USB 模式 | Tether/PTP（VID:PID `04DA:2382`），接口0 = PTP（class 6） |
| 内核 | Linux 4.19.124 + 松下 Milbeaut 移植（官方 OSS 源；f_fs.c 差分附于 analysis/ffs_s1m2_20261011/） |
| 受影响代码 | `drivers/usb/gadget/function/f_fs.c` 的 GET_INTERFACE 路径（Yooglery 报告 §2.2 缺陷 B 同形） |

## 2. 方法

- 请求：控制传输 `bmRequestType=0x81`（IN/标准/接口）`bRequest=0x0A`（GET_INTERFACE）`wValue=0` `wIndex=0x0100×n`（n=0..255）`wLength=1`。
- 工具：`ffs_probe.c`（libusb，附于 analysis/ffs_s1m2_20261011/）。macOS 上必须显式 `libusb_init()` 后使用（本机实测教训，代码注释已说明）。
- 协议：每点读两次（双读一致性判稳定）；粗扫 256 点（wIndex 步进 0x100；1KB 内存步进属于源码模型）；细扫 8194 点（wIndex 步进 1）核对采样网格；相机端全程只读请求，无任何写入类请求。
- 越界读请求在 S1RM2 报告作者与维护者进度记录中已有静态依据；本机首次实机发送（此前本项目「未发送越界请求」，见 PROGRESS_20261010 §5）。

## 3. 观察

| # | 观察 | 数据 |
| --- | --- | --- |
| 1 | 稳定成功点 | **230 / 256**（双读一致），含 wIndex=0 基线 1 点；**非零候选 229 点**，另 26 点 PIPE |
| 2 | 已提交数据的采样网格 | 五份细扫 CSV 共 **8194 行且索引互不重复**，双读成功项均满足 wIndex≡0 (mod 0x100)。这与 composite.c 低字节分发模型相符；1KB 内存步进依赖源码映射假设，不能推广为任意读取。 |
| 3 | wIndex 0x0000 | 返回 0x00 = `current_alt_setting[0]`（枚举 SET_INTERFACE 写入），与 f_fs.c 越界读源码逐字印证 |
| 4 | PIPE 形态 | 26 个粗扫点返回 LIBUSB_ERROR_PIPE；错误是否由指针/哨兵值、未映射区或其他路径导致尚未确认。 |
| 5 | 'omo' 证伪 | 曾疑为字符串：实为 5 个 1KB 间隔孤立网格值（0x20/0x6f/0x6d/0x6f/0x00，候选=物理地址 0x4xxxxxxx 低字节） |
| 6 | 0x78 簇 | 细扫 CSV 中 0xE300–0xF200 按 wIndex 0x300 间隔重复 0x78；内存字节间隔和运行时语义未确认。 |

原始数据：`analysis/ffs_s1m2_20261011/`（ffs_scan.txt = 256 点粗扫；fine_*.csv/txt = 细扫与复核）。本次没有改写这些历史捕获文件。

| CSV | wIndex 范围（含两端） | 数据行数 |
| --- | --- | ---: |
| fine_obj_tail.csv | 0x0000–0x00ff | 256 |
| fine_confirm1.csv | 0x1000–0x10ff | 256 |
| fine_confirm2.csv | 0x5400–0x54ff | 256 |
| fine_omo.csv | 0x2e00–0x3400 | 1537 |
| fine_pattern78.csv | 0xe000–0xf700 | 5889 |
| 合计 | 五段无重复索引 | 8194 |

## 4. 推论（与观察分离）

- 作者将 V1.4 请求行为与官方 f_fs.c 同形缺陷关联。源码相似性和提交数据提供候选证据，尚不能代替部署代码映射或独立设备复现。
- 提交数据中的同点双读稳定；跨会话稳定性需额外采集身份与时序证据。地址指纹与后续原语核对仍是候选用途（配合官方 OSS 配置：**nokaslr + KALLSYMS_ALL + nr_cpu=1**，见 analysis/ffs_s1m2_20261011/OSS_KERNEL_ANALYSIS.md）。
- 不成立（与维护者 §5 边界一致）：未证明完整指针读出、任意地址读写、RAM 转储或代码执行；有限原语（1KB 步进、低字节）到任意地址的转换仍缺。

## 5. 未知项

- 缺陷 A（越界写）：本机**未发送**（死机风险）；S1RM2 报告作者的写入验证不自动延伸到 S1M2。
- `PHYADDR_REMAP`(512) / `FUNCTIONFS_PHYSICAL_ADDR`(256) ioctl（官方 uapi 已发布）在运行内核中是否实现：未探测（零风险存在性探测列为下一步）。
- 泄露字节的完整语义未全解（多数为低字节网格值）。

## 6. 复现

```sh
# 在 analysis/ffs_s1m2_20261011/ 中编译；macOS + Homebrew libusb
cc -o ffs_probe ffs_probe.c -I/opt/homebrew/opt/libusb/include/libusb-1.0 -L/opt/homebrew/lib -lusb-1.0
./ffs_probe --help     # 仅帮助，不初始化 USB
# 以下为需要另行授权的设备采集示例；独立输出目录避免覆盖历史捕获。
mkdir new_capture
cd new_capture
../ffs_probe 500 full > ffs_scan.txt   # 256 个 wIndex；CSV 固定写 ffs_leak.csv
mv ffs_leak.csv coarse.csv
../ffs_probe 500 fine 1000 10ff > fine_confirm1.txt
mv ffs_leak.csv fine_confirm1.csv      # 256 个 wIndex，含两端
# 其他四段使用上表范围，每次结束后立即为 ffs_leak.csv 改名。
```

CLI：无参数或 `500 points` 只读 7 个预设点；`500 full` 才选择粗扫；`500 fine START END` 才选择含两端的十六进制 wIndex 范围。超时须为正整数，索引须在 0..ffff 且 START≤END；无效参数以退出码 2 在 USB 初始化前拒绝。程序不会自动产生 `fine_*.csv`。

相机侧：USB 模式设为 Tether/PTP（作者本机通过相机菜单进入该模式的既有方法），主机连接 `04DA:2382`。全程只读请求。数据文件与工具见 analysis/ffs_s1m2_20261011/。

## 7. 发布范围

无序列号、无凭据、无私人媒体、无原厂固件字节（f_fs.c 差分仅为官方公开 OSS 源码的差异摘录）。设备行为属作者本机观察；与 S1RM2 报告的差别：不同机型（S1M2）、不同固件（V1.4）、只做了读取验证。对该历史数据的复核应区分 1 个基线、229 个非零候选和 26 个 PIPE，并登记采集机身、固件、时间及状态；不以旧数据单独证明任意读写或跨会话行为。
