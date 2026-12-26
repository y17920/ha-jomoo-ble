# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The version of the newest entry below must match `version` in
`custom_components/jomoo/manifest.json`; `tests/test_release_metadata.py`
enforces it and the release workflow refuses to publish a mismatching tag.

## [Unreleased]

### Fixed

- 修复 `0xF3F4` 状态查询帧、动作参数及写入路由，补充 `0xFA` 状态解析（ZD6350，#1）。
- 修正蓝牙广播型码识别、地址匹配、主动断开误报和部分选择器的档位偏移。

## [0.1.1] - 2026-11-04

### Fixed

- HACS 安装后出现 `custom_components/jomoo/custom_components/jomoo` 套娃目录、集成加载不到：
  Release 附件 `jomoo.zip` 改为以集成目录为根（`manifest.json` 直接位于包根，不再包含
  `custom_components/` 一层），与 HACS `zip_release` 原样解压到 `custom_components/jomoo` 的行为一致；
  发布工作流增加了「包内出现 `custom_components/` 即失败」的校验，README 的安装说明同步更新

### Changed

- README 增加 HACS 与设置集成的徽章、版本徽章、责任声明，并补充 HACS 安装后的正确目录结构说明

## [0.1.0] - 2026-11-04

### Added

- 蓝牙自动发现：广播名 `JMMO*` / `JOMOO*` / `KeMu*` 或 `FFE0` 服务 UUID，支持 ESPHome 蓝牙代理
- 手动输入 MAC 地址添加设备，支持 `AA:BB:CC:DD:EE:FF`、`aa-bb-cc-dd-ee-ff`、`AABBCCDDEEFF` 等写法
- 内置 156 个马桶型码的能力表（`device_profiles.json`），按型号创建实体
- 三套 BLE 协议自动分派：`0xF3F4`、`FC v1`（Techramic）、`FC v2`（Techramic2）
- 52 个实体描述：按钮 18、开关 13、选择器 10、传感器 4、二进制传感器 7
- 「刷新状态」按钮与 `initial_frames()` / `poll_frames()` 握手，行为对齐小程序 `onDeviceReady`
- 写操作乐观更新：20 秒内被设备回读值覆盖，否则回滚
- 诊断导出，MAC 地址自动脱敏
- 选项：连接超时（5~60 秒）与空闲断开（0~3600 秒）

### Changed

- 连接策略改为按需连接 + 空闲释放，不再做定时轮询，状态完全由设备通知驱动

### Fixed

- 未知 `bleProtocol` 型号记录警告并回落到 `0xF3F4`，避免条目加载失败
