# S1M2 V1.5 复现工具

2026-12-03 修复：依赖、命令解析、容器边界和请求范围。本次只进行离线验证；历史实机记录未重新认证。

## 依赖

容器工具、帮助及离线测试只需 Python 3.10+，可在 Windows/macOS/Linux 使用。
USB 客户端仅支持 **Windows + WinUSB**；目标 `04DA:2382` 或 `04DA:2370` 接口需绑定 WinUSB。

原提交缺失的外部 transport 通过独立步骤取得。安装只下载和校验字节，不导入模块或枚举设备：

```bash
python analysis/s1m2_v15_tools/backend.py --install
# 也可安装提前下载的同一份源文件：
python analysis/s1m2_v15_tools/backend.py --source /path/to/s5svc.py
```

来源固定为 [LumiMod/Lumix_Tool@454e01a](https://github.com/LumiMod/Lumix_Tool/blob/454e01aaf2ade65a262958fcf9dd9ce80da09b39/app/python/s5svc.py)，SHA-256：
`f0c544d739624c2aab23bd5120911a0b9a9cc11de8b572e202aa03cbc1f90564`。
安装到 `.backend/s5svc.py`，加载前再次核对摘要，该外部文件不随本仓库提交。
`pycryptodome`/`capstone` 只与历史密码/反汇编实验有关，不是本工具的启动依赖。

## 本地容器

```bash
python analysis/s1m2_v15_tools/upd_tool.py info S1m2_V15.bin
python analysis/s1m2_v15_tools/upd_tool.py verify S1m2_V15.bin
python analysis/s1m2_v15_tools/upd_tool.py extract S1m2_V15.bin -o out
python analysis/s1m2_v15_tools/upd_tool.py version S1m2_V15.bin
```

`verify` 检查头、完整目录、长度、payload 范围/重叠、支持的 flags、CRC32 和 flags=2 摘要。
flags=3 明文与摘要语义、机内认证及设备接受均未验证；退出码0不代表这些检查已通过。
目录 `dest` 仍是未经证实的原始字段，不能直接当成物理 flash/RAM 地址。
`version --to`、`patch`、`set-flash`、`set-rsv` 只改写本地文件，不构成可刷写固件。
`keystream` 是条件性的填充/XOR 分析；`flat` 按未证实的 dest 拼接，不是真实 flash 映射。

## PTP 查询（04DA:2382）

```bash
python analysis/s1m2_v15_tools/ptp.py info
python analysis/s1m2_v15_tools/ptp.py probe
python analysis/s1m2_v15_tools/ptp.py cmd 0x1001
python analysis/s1m2_v15_tools/dump9421.py --tag 0x080000a2 -o config.bin
```

`probe` 仅查询 GetDeviceInfo/GetStorageIDs，不再扫描厂商 opcode。
编号和参数组合限制为 `0x1001/0x1002/0x1003/0x1004/0x9104/0x9421`；
`0x9421` 仅允许旧记录的 tag `0x080000a2`、`0x080000a1`、`0`，完整响应用 `dump9421.py`。导出仅在完整发送、匹配DATA/TID和成功响应通过后新建文件，既有捕获不覆盖。
`0x9422/0x9423/0x9406/0x940d` 等未列入请求及 data-out 均拒绝。
USB 发送请求、会话开关和管道操作会改变协议状态；查询不等于零副作用或不会掉线。
外部 backend 自身有其他操作，本目录客户端不暴露它们，不能把其全部入口视为已验证。

## 服务查询（04DA:2370）

```bash
python analysis/s1m2_v15_tools/svc2370.py --help
python analysis/s1m2_v15_tools/svc2370.py probe
python analysis/s1m2_v15_tools/svc2370.py window 0x8000000 0x40000 out/win.bin
# 兼容原 README 的写法：
python analysis/s1m2_v15_tools/svc2370.py --window 0x8000000 0x40000 out/win.bin
```

`probe` 只发一次0x5C ping，不扫描地址。`window` 必须给正的1KiB整块长度，
范围限于旧记录的 `0x0/0x8400000`（192KiB）、`0x8000000`（256KiB）、`0x8200000`（128KiB）。
旧范围不是其他固件/会话的安全保证。bulk OUT/IN 为 `0x01/0x81`，不读 interrupt `0x82`。
完整1030B回复的头、opcode、校验和、终止字节均通过后才保存1024B数据。
失败删除本次不完整输出，既有文件不覆盖。进入服务模式及历史冻机/恢复记录见主报告，未在本次重验。

## 离线检查

```bash
python -m unittest discover -s analysis/s1m2_v15_tools -p 'test_*.py' -v
python evidence/verify_public.py
```

测试以本地 mock 替代设备操作，不能证明 Windows 驱动或真实USB运行成功。固件需另行取得，仓库不分发厂商二进制。
