# svc_probe — S1M2 服务模式 USB 只读客户端

配套报告：`../S1M2服务模式USB探测_20261123.md`

只实现 `0x35`、`0x38`、`0x3A`、`0x75`、`0x9B`、`0x5C` 六个读 opcode。
源码中没有 `0x9C`（写）和 `0x70`（已知会冻机）的构造路径。

## 依赖

- libusb 1.0（macOS: `brew install libusb`；Linux: `libusb-1.0-0-dev`）
- 服务模式：关机，按住 `回放 + AF-ON`，再按电源开机；机身枚举 `04DA:2370`
- macOS 上需要在允许访问 USB 的环境运行（命令行沙箱内 libusb 可能枚举不到设备）
- Windows 可用 WinUSB（Zadig）绑定接口 0 后移植同一套帧协议

## 构建与自检

```sh
make
./svc_probe selftest
```

`selftest` 只校验帧构造与校验和，不打开设备。

离线回归不需要 libusb 库、开发头文件或 `pkg-config`，只需要 C 编译器和 Python 3：

```sh
make test
```

测试直接包含客户端源码，使用测试专用头文件与全部本地 USB mock；不会链接 libusb。
任何枚举或打开设备的尝试都会使测试终止。覆盖完整块内容、短帧/错帧拒绝、
地址与长度边界、无回绕及 CLI 超大参数；这些测试不证明真实相机的协议或地址语义。
构建与测试产物在临时目录中生成并清理。

## 只读命令

```sh
./svc_probe identify                   # 0x38, area 0x20, index 0x3F80..0x3F8F
./svc_probe raw 0x3a                   # 元数据查询（262 字节回复）
./svc_probe raw 0x35 000010            # index 0, selector 0x10
./svc_probe raw 0x35 000020            # index 0, selector 0x20
./svc_probe raw 0x38 000022            # index 0, selector 0x22
./svc_probe sweep 0x38 0x22 0 0xFF     # 有界字扫描（不涉及绝对地址）
```

以下命令涉及绝对地址。**S1M2 上已在 `0x40000000`、`0x80000000`、`0x03700000`
三个地址实测冻机**；除非有新的地址映射证据，不要运行：

```sh
./svc_probe word 0x80000000            # 0x9B 2 字节读
./svc_probe read 0x80000000            # 0x5C 1 KiB 读
./svc_probe dump <addr> <len> --out f  # 连续 1 KiB 读
```

`read` 和 `dump` 要求起始地址按 1 KiB 对齐；`dump` 的长度必须为非零的 1 KiB
整数倍。起始地址和每块排他结束地址都必须能编码为 u32，所以起始地址
`0xfffffc00` 的最后一个 1 KiB 块会被拒绝：其结束地址为 `0x100000000`，不能
截断为零。无效地址、长度与数值溢出会在打开 USB 设备之前拒绝。
只有完整的 1030 字节、类 `0x01`、opcode `0x05` 且头部和校验有效的块回复
才会被展示或保存；dump 出错时可能留下已通过验证的完整块或空文件。

上述冻机是报告中的历史操作记录，本次离线修复没有独立复验。三个候选地址的
失败不排除其他地址映射、命令参数、时序或窗口路径；读 opcode 也不保证无副作用。

## 冻机恢复

拔 USB → 长按电源关机 → 按 `回放 + AF-ON` 重进服务模式。报告中的三次冻机均如此恢复。
