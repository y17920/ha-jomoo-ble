# ha-jomoo-ble · Home Assistant 集成

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![version](https://img.shields.io/badge/version-0.1.1-blue.svg)](https://github.com/y17920/ha-jomoo-ble/releases)

通过蓝牙（BLE）本地直连控制**九牧智能马桶**的 Home Assistant 自定义集成。
**不依赖九牧云端、不需要账号密码、不联网**。

> 当前版本 `0.1.1`（见 [Releases](https://github.com/y17920/ha-jomoo-ble/releases) 与 [CHANGELOG](CHANGELOG.md)）：
> 支持智能马桶（小程序 `categoryId == 1`），覆盖三套 BLE 协议家族
> （`bleProtocol` = 0 / 1 / 2，详见[协议家族](#协议家族与支持范围)）。
> 浴霸、浴室灯、浴室柜、除臭机、淋浴器尚未实现。

---

## 特性

- **蓝牙自动发现**：广播名以 `JMMO` / `JOMOO` / `KeMu` 开头的设备会被自动发现，或按 `FFE0` 服务 UUID 匹配，一键添加
- **支持 ESPHome 蓝牙代理**：设备离 HA 主机较远时，用 ESP32 做 BLE 代理即可（基于 HA 原生 `bluetooth` 集成，无需额外配置）
- **纯本地**：所有指令直连设备，走 `FFE0/FFE1` GATT 特征（同一特征读写 + 订阅通知）
- **型号自适应**：内置 156 个马桶型码（`jmZtmxm`）的能力表，按型号只创建设备真正支持的功能实体
- **三套协议自动分派**：按型号的 `bleProtocol` 字段选择对应帧协议，未知值回落到 `0xF3F4`
- **完整控制**：冲水、洗护、烘干、翻盖、座圈、夜灯、座温/水温/风温、水压、喷嘴位置、自动冲水/翻盖/除臭等
- **状态回读**：洗护倒计时、当前模式、滤芯寿命、着座状态、故障诊断
- **操作即时反馈**：写入后先在本地乐观更新 UI，设备回读确认后以设备值为准（20 秒未确认则自动回滚）
- **按需连接 + 空闲释放**：不做常驻连接，用时连上、闲置自动释放，手机小程序随时可用
- **诊断导出**：一键下载集成状态与型号能力表，MAC 地址自动脱敏

## 支持的实体

共 52 个实体描述，按型号能力位裁剪后生效。

| 平台 | 数量 |
| --- | --- |
| 按钮 | 18 |
| 开关 | 13 |
| 选择器 | 10 |
| 传感器 | 4 |
| 二进制传感器 | 7 |

### 按钮（18）

| 实体 ID 后缀 | 名称 | 能力位 / 说明 |
| --- | --- | --- |
| `connect` | 连接 | 立即建立 BLE 连接，点亮连接状态；空闲超时后自动断开 |
| `disconnect` | 断开连接 | 立即断开，释放蓝牙给手机小程序 |
| `refresh_state` | 刷新状态 | 下发查询帧并等待上报（最长 2 秒） |
| `flush_large` | 大冲 | `has_big_flush` |
| `flush_small` | 小冲 | `has_small_flush` |
| `hip_wash` | 臀洗 | 全部型号 |
| `woman_wash` | 妇洗 | 全部型号 |
| `dry` | 烘干 | 全部型号 |
| `dry_move` | 暖风往复 | 全部型号 |
| `massage_wash` | 按摩洗 | `has_massage_wash` |
| `stop` | 停止 | 全部型号 |
| `cover_open` | 开盖 | `has_flip_cover_control` |
| `cover_close` | 关盖 | `has_flip_cover_control` |
| `ring_open` | 开座圈 | `has_flip_cover_control` |
| `deodorization` | 除臭 | `has_auto_deodorization` |
| `bubble` | 泡沫盾 | `has_bubble` |
| `unblock` | 强制冲水 | 全部型号，配置类 |
| `filter_reset` | 滤芯复位 | `has_filter_alarm`，配置类 |

### 开关（13）

| 实体 ID 后缀 | 名称 | 能力位 / 说明 |
| --- | --- | --- |
| `auto_flush` | 自动冲水 | `has_big_flush` |
| `auto_cover` | 自动翻盖 | `has_flip_cover_control` |
| `gesture` | 手势感应 | 全部型号 |
| `night_light` | 夜灯 | `has_normal_night_light` |
| `light_sensor` | 光感夜灯 | `has_auto_night_light` |
| `auto_deodorization` | 自动除臭 | `has_auto_deodorization` |
| `auto_bubble` | 自动泡沫盾 | `has_bubble` |
| `smart_power_save` | 智能节电 | `has_smart_energy_save` |
| `season_temp` | 四季温感 | `has_season_temp` |
| `atmosphere_light` | 氛围灯 | `has_atmosphere_light` |
| `uv_disinfect` | UV 杀菌 | `has_uv` |
| `self_clean` | 自清洁 | `has_self_clean`，配置类，走 0x1F 子命令 |
| `auto_close_cover_with_flush` | 关盖冲厕 | `has_flip_cover_control`，走 0x1F 子命令 |

### 选择器（10）

| 实体 ID 后缀 | 名称 | 可选值 |
| --- | --- | --- |
| `water_temp` | 水温档位 | 常温 / 最低 / 偏低 / 标准 / 偏高 / 最高（6 档） |
| `seat_temp` | 座温档位 | 同上 6 档 |
| `air_temp` | 风温档位 | 常温 / 低 / 标准 / 高，按 `max_wind_temp_level` 截断（4~5 档） |
| `wind_speed` | 风速档位 | 1~5 档，按 `max_wind_speed_level` 截断；需 `has_wind_speed` |
| `hipwash_position` | 臀洗喷嘴位置 | 最后 / 偏后 / 中间 / 偏前 / 最前（5 档） |
| `hipwash_pressure` | 臀洗水压 | 1~5 档 |
| `woman_position` | 妇洗喷嘴位置 | 最后 / 偏后 / 中间 / 偏前 / 最前（5 档） |
| `woman_pressure` | 妇洗水压 | 1~5 档 |
| `auto_cover_sensitive` | 自动翻盖灵敏度 | 关闭 / 开启；需 `has_flip_cover_control`，走 0x1F 子命令 |
| `flip_sense_distance` | 翻盖感应距离 | 1~15 档；需 `has_flip_cover_control`，走 0x1F 子命令 |

### 传感器（4）

| 实体 ID 后缀 | 名称 | 类型 / 单位 |
| --- | --- | --- |
| `remain_time` | 洗护剩余时间 | 时长，秒 |
| `mode` | 当前模式 | 枚举（11 种模式） |
| `filter_life` | 滤芯剩余 | 百分比；需 `has_filter_alarm` |
| `fault` | 故障状态 | 文本，诊断类 |

### 二进制传感器（7）

| 实体 ID 后缀 | 名称 | 说明 |
| --- | --- | --- |
| `seat_occupied` | 着座 | 占用（occupancy） |
| `cover_closed` | 盖板关闭 | 需 `has_flip_cover_control`，诊断类 |
| `drying` | 烘干中 | 全部型号 |
| `deodorizing` | 除臭中 | 全部型号 |
| `water_shortage` | 缺水 | 问题（problem），诊断类 |
| `filter_exhausted` | 滤芯耗尽 | 需 `has_filter_alarm`，诊断类 |
| `over_temperature` | 超温 | 进水/出水/座温超温汇总，诊断类 |

**能力位过滤**：例如无小冲功能的型号不会出现「小冲」按钮；风温上限按型号的 `maxWindTempLevel` 截断，
风速按 `maxWindSpeedLevel` 截断。

**少数实体不受能力位约束**，所有型号都会出现：

- `switch.gesture`（手势感应）与 `button.unblock`（强制冲水）——小程序型号配置里没有对应能力位
- 小程序的 `categoryId == 1` 配置中同样缺少自动翻盖灵敏度 / 翻盖感应距离的能力位，因此这两个选择器在带翻盖控制的型号上统一显示

**实体类别**：

- 配置类（`EntityCategory.CONFIG`）：连接、断开连接、刷新状态、强制冲水、滤芯复位、自清洁——默认折叠在「配置」分组
- 诊断类（`EntityCategory.DIAGNOSTIC`）：故障状态、盖板关闭、缺水、滤芯耗尽、超温

「当前模式」是枚举传感器，取值包含：臀洗、妇洗、烘干、助便洗、自动臀洗、自动妇洗、喷嘴清洁、更换喷嘴、舒适坐浴、红蓝光、柔雾洗。
「故障状态」汇总 10 种故障码，正常时显示「正常」。

## 协议家族与支持范围

集成按型号在 `device_profiles.json` 中的 `bleProtocol` 字段选择协议实现：

| `bleProtocol` | 小程序控制器 | 帧家族 | 实现 |
| --- | --- | --- | --- |
| `0` | `ToiletController.js` | `F3 F4 len src dst cmd ... sum FC` | `protocol/toilet.py` + `protocol/frame.py` |
| `1` | `TechramicToiletController.js` | `FC sum src dst user 00 cmd ... FC` | `protocol/fc_v1.py` |
| `2` | `TechramicToiletController2.js` | `FC sum 40 src dst user cmd ... FC` | `protocol/fc_v2.py` |

三套协议共用 `0x1F` 子动作、`0x19` 参数写入与各查询命令的语义，但帧布局与校验方式不同。
未知的 `bleProtocol` 值会记录警告并回落到 `0xF3F4`，以保证旧型号仍可用。

> **`bleProtocol == 1`（Techramic）机型的能力限制**：该固件未定义洗护/烘干/停止/自清洁类命令，
> 小程序也只暴露盖板、座圈、冲水、座温等操作。因此在 `bleProtocol == 1` 的设备上，
> 「臀洗 / 妇洗 / 烘干」按钮点击不会下发指令（日志会记录 `action ... not supported`）。
> `bleProtocol == 0` 与 `2` 的机型功能完整。

## 安装

### 方式一：HACS（推荐）

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=y17920&repository=ha-jomoo-ble&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=jomoo)

也可以手动操作：

1. HACS → 集成 → 右上角 `⋮` → **自定义存储库**
2. 添加 `https://github.com/y17920/ha-jomoo-ble`，类别选择 **Integration**
3. 搜索 `JOMOO BLE` 安装，重启 Home Assistant

HACS 下载的是 GitHub Release 附件 `jomoo.zip`（`hacs.json` 中的 `zip_release`），
所以新版本一律以 GitHub Release 的形式发布。



### 方式二：下载 Release 压缩包

1. 在仓库的 [Releases](https://github.com/y17920/ha-jomoo-ble/releases) 页面下载最新版本的 `jomoo.zip`
2. 解压得到一个直接包含 `manifest.json`、`__init__.py`、`translations/` 等的目录，把该目录重命名为 `jomoo`
3. 放进 `<config>/custom_components/`，得到 `<config>/custom_components/jomoo/manifest.json`
4. 重启 Home Assistant

压缩包内**没有** `custom_components/` 这一层（HACS 会直接解压到集成目录，包里再套一层会导致
`custom_components/jomoo/custom_components/jomoo`），手动安装时请自己放进 `custom_components/`，
并确认文件夹名就是 `jomoo`。

### 方式三：手动复制源码

把 `custom_components/jomoo` 整个目录复制到 Home Assistant 配置目录的 `custom_components/` 下，然后重启：

```
<config>/custom_components/jomoo/
```

重启后进入 **设置 → 设备与服务 → 添加集成**，搜索 `JOMOO`。

## 使用前提

- Home Assistant 已启用 `bluetooth` 集成（本地蓝牙适配器，或 ESPHome 蓝牙代理）
- 马桶已通电，且处于**未连接手机小程序**的状态（BLE 通常只允许一个连接）
- 首次添加时马桶在蓝牙覆盖范围内

## 连接策略（按需连接 + 空闲释放）

马桶的 BLE 通道同一时间只能被一个中心设备占用，因此集成采用**按需连接、空闲释放**：

| 场景 | 行为 |
| --- | --- |
| 集成加载 / HA 重启 | **不自动连接**。实体照常显示，只读实体在拿到首次上报前为「不可用」 |
| 点击任意控制实体（按钮 / 开关 / 选择器） | 自动建立连接后下发指令 |
| 点击「连接」按钮 | 立即建立连接，连接状态点亮（`connected` 属性为 `true`） |
| 每次指令下发、状态查询、设备上报 | 重置空闲计时 |
| 连续 60 秒无操作 | 自动断开，释放蓝牙 |
| 点击「断开连接」按钮 / 卸载集成 | 立即断开 |
| 点击「刷新状态」按钮 | 重新连接并下发查询帧，等待设备上报（超时 2 秒） |
| 连接成功后的第一帧 | 依次下发 `initial_frames()` 握手帧与全量状态查询，与小程序 `onDeviceReady` 行为一致 |

- **不做轮询**：状态更新完全由马桶的主动上报驱动；需要最新状态时点「刷新状态」
- 断开后手机小程序可正常使用；再次操作 HA 时会重新连接
- 空闲时长可在[选项](#选项)中调整，设为 `0` 表示保持连接直到手动断开
- 断开后设备广播**不会**触发自动重连（否则马桶会被长期占用）；只有用户操作才会重新连接
- 控制实体的 `connected` / `last_activity` 属性可用于在仪表盘上展示当前连接状态

## 配置

### 添加设备

集成提供三种入口：

1. **自动发现**（推荐）：广播名匹配 `JMMO*` / `JOMOO*` / `KeMu*` 或携带 `FFE0` 服务 UUID 的设备会自动弹出添加提示，
   确认页会显示识别到的型号与 6 位型码
2. **选择已发现设备**：手动添加集成时，若已有可连接的九牧设备，会以下拉列表展示
3. **手动输入 MAC**：支持 `AA:BB:CC:DD:EE:FF`、`aa-bb-cc-dd-ee-ff`、`AABBCCDDEEFF` 等写法，格式非法会提示

非九牧设备、已添加过的设备会被拒绝（`not_jomoo` / `already_configured`）。

### 选项

设置 → 设备与服务 → JOMOO → **配置**，可调整：

| 选项 | 默认值 | 范围 | 说明 |
| --- | --- | --- | --- |
| 连接超时 | 20 秒 | 5 ~ 60 秒 | 单次 GATT 连接的超时时间 |
| 空闲断开 | 60 秒 | 0 ~ 3600 秒 | 连续无操作多久后自动断开；`0` 表示保持连接直到手动断开 |

修改任一选项会重新加载集成。旧版本创建条目里的「轮询间隔」已不再生效（集成不再轮询），保留字段只为兼容。

### 用 ESP32 做远程 BLE 代理

1. 按 ESPHome 文档给 ESP32 刷入 `bluetooth_proxy`：

   ```yaml
   esp32:
     board: esp32dev
     framework:
       type: esp-idf

   esp32_ble_tracker:
     scan_parameters:
       active: true

   bluetooth_proxy:
     active: true
   ```

2. 把 ESP32 放在马桶 3~5 米范围内，接入 HA
3. 集成会通过该代理自动发现并连接设备，无需在集成里做任何设置

## 工作原理

```
config_flow ──► coordinator ──► ble_client (GATT FFE0/FFE1)
                     │                    │
                     │                    └── protocol/frame.py     0xF3F4 帧编解码
                     │                        protocol/fc_frame.py  0xFC 帧编解码
                     │
                     ├── protocol/__init__.py 按 bleProtocol 分派
                     │     ├── protocol/toilet.py  0xF3F4 语义层 ──► ToiletState
                     │     ├── protocol/fc_v1.py    Techramic
                     │     └── protocol/fc_v2.py    Techramic2
                     │
                     └── button / select / switch / sensor / binary_sensor
```

### 0xF3F4 主帧格式

```
F3 F4 len src dst cmd payload... checksum FC
```

- `len` = 总长度 − 4
- `checksum` = `sum(len .. 最后一个载荷字节) & 0xFF`
- 默认按原始字节写入。显式启用转义时，帧体中的 `0xFC`/`0xFD` 编为 `FD01`/`FD02`，固定帧尾仍为 `0xFC`。
- ZD6350 的状态查询为 `F3 F4 08 92 00 E2 00 00 00 00 7C FC`，设备会分帧上报状态。

主要命令字：`0x0E` 大冲、`0x0F` 小冲、`0x10` 关盖、`0x11` 开盖、`0x12` 除臭、`0x13` 开座圈、
`0x08` 臀洗、`0x0B` 妇洗、`0x04` 烘干、`0x05` 暖风往复、`0x06` 按摩洗、`0x00` 停止、
`0x18` 快速参数（水压/位置）、`0x19` 全量参数帧、`0x1F` 子命令、
`0xE2`/`0xC2`/`0xE7`/`0xE9`/`0xEA`/`0xED`/`0xFA` 状态查询。

### 0xFC 帧格式

- **V1（Techramic）**：`FC sum src dst user 00 cmd payload ... FC`
- **V2（Techramic2）**：`FC sum 40 src dst user cmd payload ... FC`

`sum` 为校验和，`0x40` 前缀由 `_set40H(index, value)` 写入每个开关项。
两套协议的载荷中 `0xFC`/`0xFD` 同样需要转义。

### 连接、查询与状态

- 连接由 `JomooCoordinator.async_connect()` 按需建立，成功后立即下发 `protocol.initial_frames()` + `protocol.poll_frames()`（等价小程序 `onDeviceReady`）
- 「刷新状态」依次下发 `protocol.poll_frames()` 中的查询帧（帧间 80ms），并最多等待 2 秒设备上报
- 设备通知由 `protocol.apply()` 合并进 `ToiletState`，立即推送到实体
- 动作类命令（冲水/洗护/翻盖等）下发后 1.5 秒自动回读一次状态
- 带参数的写入（温度/水压等）先做乐观更新，最长 20 秒内被设备回读值覆盖，否则回滚
- 每次下发 / 查询 / 上报都会重置空闲计时；倒计时归零时由 `ble_client` 主动断开，且不再响应广播重连
- 连接期间若链路意外断开，广播回调会在用户下次操作前保持静默，实体转为不可用

## 版本与发布

- **版本号唯一来源**：`custom_components/jomoo/manifest.json` 的 `version`（HACS 显示的就是它）
- **变更日志**：`CHANGELOG.md`，遵循 [Keep a Changelog](https://keepachangelog.com/) 与语义化版本；
  最新已发布条目必须等于 manifest 的 `version`，由 `tests/test_release_metadata.py` 守护
- **发布流程**：

  1. 修改 `custom_components/jomoo/manifest.json` 的 `version`
  2. 同步 README 顶部的 `version-0.1.1-blue.svg` 徽章（`tests/test_release_metadata.py` 会校验）
  3. 在 `CHANGELOG.md` 的 `## [Unreleased]` 下补充内容，然后把该标题改成 `## [x.y.z] - YYYY-MM-DD`，
     并保留一个新的空 `## [Unreleased]`
  4. 推送到 `main`，等 `Validate` 工作流全绿
  5. 打 tag 并推送：`git tag v0.1.2 && git push origin v0.1.2`

  推送 tag 后 `Release` 工作流会：校验 tag 与 manifest 版本一致 → 用 `scripts/release_notes.py`
  提取 CHANGELOG 对应段落 → 打包 `jomoo.zip` → 创建 GitHub Release 并上传 zip。
  版本不一致或 CHANGELOG 缺少该版本段落时工作流直接失败，不会发布错误的版本。

- **预发布**：tag 中含 `-`（如 `v0.2.0-beta.1`）会被标记为 prerelease。
  注意这类 tag 无法通过 `v*.*.*` 触发规则，需要手动运行 `Release` 工作流。

## 已知限制

- 同一时间只能保持一个 BLE 连接：手机小程序连上时，HA 的连接会失败，控制操作被丢弃（日志可见 `Command skipped`）；小程序断开后再次操作即可
- 断开后不会因广播自动重连：这是刻意设计，避免 HA 长期占用蓝牙；需要数据时点「刷新状态」或操作实体
- 洗护动作（臀洗/妇洗/烘干）的参数走设备当前保存的档位，暂不支持逐次指定档位
- `bleProtocol == 1`（Techramic）机型不支持臀洗/妇洗/烘干/停止/自清洁（固件本身未定义这些命令），详见上文
- 自定义洗护流程（小程序里的「自定义模式」）未实现
- 「关盖冲厕」「自动翻盖灵敏度」「翻盖感应距离」通过 `0x1F` 子命令下发。小程序源码的型号配置里没有对应的能力位，无法按型号精确开关，因此统一显示；若你的机型不支持，这几个实体会显示但设备无响应
- 盖板/座圈的「运行中」标志在设备端由 10 秒定时器自动清零，集成只上报其真实值，未做本地倒计时
- 源码中 `0xEC`、`0x20` 两个通知命令的处理函数为空，无协议语义可解析，故未实现
- 旧版 `protocol/xm_frame.py`（小牧 XiaoMu 帧布局）目前未接入分派逻辑，仅作为协议参考保留

## 常见问题

**HACS 装完后出现多层同名目录 / 集成列表里没有 JOMOO**

如果 `custom_components` 下出现 `jomoo/custom_components/jomoo` 这种「套娃」结构，说明装到的是
**旧版 `jomoo.zip`**：那个压缩包把 `custom_components/jomoo` 打进了包内顶层，而 HACS 会把附件
原样解压到 `<config>/custom_components/jomoo/`（不会剥掉顶层目录），于是多套了一层，
`<config>/custom_components/jomoo/manifest.json` 并不存在，集成自然加载不到。

处理：删除整个 `<config>/custom_components/jomoo`（连同里面的嵌套目录），然后在 HACS 里重装修复后的版本，
或按[方式三](#方式三手动复制源码)手动安装。确认最终存在 `<config>/custom_components/jomoo/manifest.json` 即可。

**添加集成时搜不到设备**

1. 确认 HA 的 `bluetooth` 集成已启用：设置 → 设备与服务 → 蓝牙
2. 确认马桶没有连着手机小程序（小程序占着连接时不会广播可连接状态）
3. 把马桶恢复出厂蓝牙 / 断开小程序，或直接用「手动输入 MAC 地址」添加

**实体显示「不可用」**

传感器/二进制传感器在没有连接时显示「不可用」是正常现象（集成按需连接，不常驻）。点「刷新状态」或直接操作控制实体即可连上并刷新；若仍失败，多为连接被小程序抢走或信号不足，可加一个 ESPHome 蓝牙代理后重试。

**按了按钮但马桶没反应**

动作是瞬时指令，按下去后集成会在 1.5 秒后自动回读状态。若仍无反应，在 `configuration.yaml` 打开调试日志后重启 HA：

```yaml
logger:
  default: warning
  logs:
    custom_components.jomoo: debug
```

日志里会打印收发的十六进制帧（`TX`/`RX`）与解析结果，便于确认指令是否到达设备。
若日志出现 `action 'hip_wash' not supported by 1`，说明该机型属于 `bleProtocol == 1`，固件本身不支持洗护类命令。

**状态更新很慢**

集成不做轮询，状态完全来自马桶的上报。需要最新状态时点「刷新状态」；若希望状态持续刷新，可以延长「空闲断开」时间，让连接保持得更久。

**能同时用手机小程序和 HA 吗？**

不行。BLE 从机通常只接受一个中心设备连接，两者会互斥。集成连接会在空闲 60 秒后自动释放，此时小程序即可使用；需要再用 HA 时操作一下任意实体即可。

**型号识别不对 / 显示「未识别」**

型号靠广播报文里的 3 字节型码（小程序中的 `jmZtmxm`）匹配。部分手机或代理转发广播时会裁掉厂商数据，
此时会用通用型号（仅保留最基础的能力位）。可换用 ESPHome 代理或靠近后重试。

## 诊断

集成支持 HA 的诊断下载：设置 → 设备与服务 → 找到 JOMOO 设备 → 三个点菜单 → **下载诊断信息**。

导出内容包括：

- 配置项（**MAC 地址已脱敏**）与选项
- 型号原始能力表（`profile.raw`）
- 当前协议（id + 名称，如 `2` / `techramic2`）
- 连接状态（`connected` / `available`）与最近一次解析出的状态

内部字段（`optimistic` 与下划线开头的私有字段）不会被导出，也不包含任何云端账号信息——本集成本来就不联网。

## 开发

```bash
pip install -r requirements_test.txt
pytest tests -q
python scripts/build_profiles.py          # 重新生成型号能力表
python scripts/build_profiles.py --check  # CI 校验（过期则退出码 1）
python scripts/make_brand_assets.py       # 重新生成 brand/icon.png 与 brand/logo.png
python scripts/make_brand_assets.py --check
python scripts/release_notes.py 0.1.1     # 预览某个版本的 Release 说明
```

`build_profiles.py` 从 `src/config/device_enum.js` 抽取 `categoryId == 1` 的型号，
只保留 `KEPT_KEYS` 中的能力字段；源文件不存在时会跳过（退出码 0）。
`make_brand_assets.py` 仅用标准库生成 256×256 图标与 512×192 logo。

协议与实体测试都不需要真实设备：帧编解码、状态解析是纯函数测试，实体测试直接构造 HA 实体对象，配置流程测试用 `pytest-homeassistant-custom-component` 模拟蓝牙广播。另有测试守护仓库元数据（manifest/HACS 字段）、翻译键与实体描述的对应关系、诊断脱敏，避免 hassfest 与 HACS 校验在 CI 才暴露问题。

> **Windows 说明**：`tests/conftest.py` 会在 Windows 上关闭 `pytest-socket` 的 socket 守卫。HA 的 `ProactorEventLoop` 依赖真实的 `socket.socketpair()`，守卫开启时所有异步测试都会报错。测试本身不发起任何网络连接，CI 走 Linux，守卫照常生效。

### 测试覆盖

| 文件 | 内容 |
| --- | --- |
| `tests/test_frame.py` | 0xF3F4 帧编解码、校验和、转义、通知合并、非法命令 |
| `tests/test_toilet_protocol.py` | 各查询命令位解析、全量参数帧、子动作、乐观状态、模式名、型号回落 |
| `tests/test_entities.py` | 各平台实体离线实例化、unique_id 唯一、能力位过滤、档位截断、子动作写值 |
| `tests/test_config_flow.py` | 蓝牙发现流、非九牧设备忽略、重复配置、非法 MAC |
| `tests/test_diagnostics.py` | 诊断分区、MAC 脱敏、私有字段不外泄、未加载时不抛异常 |
| `tests/test_manifest.py` | manifest / HACS 元数据、`iot_class` 与推送式更新一致、quality scale 声明、蓝牙匹配器、brand 资源、翻译键一致性 |
| `tests/test_release_metadata.py` | manifest 版本为 semver、CHANGELOG 最新版本与之同步、README 版本徽章与之一致、段落顺序与日期、`release_notes.py` 提取结果、release 工作流与 `hacs.json` 的 zip 名称一致、`jomoo.zip` 包根不得包一层 `custom_components/` |
| `tests/test_gitignore.py` | `.gitignore` 覆盖缓存与发布产物、仓库内无 `.pyc`、无临时文件 |
| `tests/test_translations.py` | 实体描述与翻译名称对应、无孤儿翻译、占位符、abort/exception 文案 |
| `tests/test_integration_load.py` | 模块可导入、HA loader 可加载、strings.json step 键校验 |

### 目录结构

```
.
├── .github/workflows/
│   ├── validate.yml         # hassfest + HACS + ruff + pytest + 生成物一致性
│   └── release.yml          # tag 触发：版本校验 → 打包 jomoo.zip → 创建 Release
├── custom_components/jomoo/
│   ├── __init__.py          # 入口、协议支持校验、平台转发
│   ├── manifest.json        # 版本唯一来源
│   ├── quality_scale.yaml   # HA Quality Scale 状态清单（hassfest 校验）
│   ├── .strict-typing       # 严格类型检查标记
│   ├── const.py             # UUID / 命令字 / 协议常量 / 默认值
│   ├── model.py             # ToiletState、DeviceProfile、乐观状态
│   ├── ble_client.py        # GATT 连接、写锁、重连
│   ├── coordinator.py       # 按需连接、空闲释放、状态聚合、动作下发
│   ├── config_flow.py       # 蓝牙发现 / 手动添加 / 选项
│   ├── entity.py
│   ├── button.py select.py switch.py sensor.py binary_sensor.py
│   ├── diagnostics.py
│   ├── device_profiles.json # 由 scripts/build_profiles.py 生成
│   ├── brand/               # icon.png / logo.png，由 scripts/make_brand_assets.py 生成
│   ├── protocol/
│   │   ├── __init__.py      # 协议注册表与分派
│   │   ├── frame.py         # 0xF3F4 帧编解码（纯函数，可单测）
│   │   ├── toilet.py        # 0xF3F4 马桶语义层
│   │   ├── fc_frame.py      # 0xFC 帧家族共用编解码
│   │   ├── fc_v1.py         # Techramic（bleProtocol == 1）
│   │   └── fc_v2.py         # Techramic2（bleProtocol == 2）
│   ├── strings.json
│   └── translations/        # en.json / zh-Hans.json
├── scripts/
│   ├── build_profiles.py    # 生成型号能力表
│   ├── make_brand_assets.py # 生成品牌图标
│   └── release_notes.py     # 从 CHANGELOG 提取指定版本段落（发布工作流与测试共用）
├── tests/
├── src/                     # 仅作协议参考，不打包、不参与 ruff
├── .gitignore
├── CHANGELOG.md             # Keep a Changelog
├── hacs.json                # name 与 manifest 一致；zip_release → jomoo.zip（包根即集成目录）
├── pyproject.toml           # ruff / pytest 配置
└── requirements_test.txt
```


## 参考仓库

本项目的协议实现与实体设计参考了以下开源项目：

- [sxz799/jomoo-sq9650-homeassistant](https://github.com/sxz799/jomoo-sq9650-homeassistant) —— 九牧 SQ9650 系列马桶的 Home Assistant 集成

## 责任声明

**声明**：本项目为个人独立开发的第三方项目，非九牧官方产品，与九牧（JOMOO）品牌及其关联公司（官网：https://m.jomoo.com.cn/）不存在隶属、代理、合作、赞助或授权关系，亦未获得其认可或背书。「九牧」「JOMOO」等名称、商标及产品型号归各自权利人所有，本项目仅在描述兼容对象时作指示性使用，不构成商标许可。

「Home Assistant」是 Nabu Casa, Inc. 的商标。

仓库内 `src/` 目录中的小程序反编译代码来自公开渠道，版权归原权利人，仅用于协议研究与互操作性分析，不随集成运行；如权利人提出异议，将立即移除。

本集成通过非官方途径控制设备，可能导致设备异常、数据丢失或保修失效（以厂商条款为准）；涉及水、电的卫浴设备请确保安装与操作符合安全规范。

使用即表示你已自行评估并承担全部风险，作者不承担任何直接或间接责任。

## 许可

MIT


