# Mihomo Smart 训练脚本使用教程

本教程面向仍在使用 `vernesong/mihomo` Smart 权重模型的用户；维护者目前不再自用这套内核，相关工具保留供参考。使用 `collectdata` 导出的
`smart_weight_data*.csv`，标签为 `weight`；模型必须与运行内核的特征顺序一致。

## 本地训练

在仓库根目录执行，推荐 Python 3.12：

```bash
python -m pip install -r smart_trainer/requirements.txt
mkdir -p smart_trainer/data
python smart_trainer/train.py
```

运行前将 CSV 放入 `smart_trainer/data/`。训练脚本会：

1. 优先读取 `smart_trainer/transform.go`，不存在时下载 Alpha 的源码并解析特征。
2. 检查 `weight` 和必要特征列，清理非数值、NaN 和无穷值等无效样本。
3. 按 CSV 文件名排序后拼接，以输入顺序前 80% 训练、后 20% 验证；不会自动按时间戳排序。
4. 在训练集拟合 StandardScaler / RobustScaler，训练 LightGBM。
5. 完整写入模型及特征变换配置后，原子替换 `Model.bin`；失败不覆盖已有模型。

为避免 Alpha 的特征定义变化，请把**实际使用的内核版本**中的
[transform.go](https://github.com/vernesong/mihomo/blob/Alpha/component/smart/lightgbm/transform.go)
复制到 `smart_trainer/`。本地源码无效时会报错，不会偷偷换成远端版本。
数据缺少必要特征时应更新采集内核或提供匹配的源码，不要补零绕过检查。

### 参数与训练配置

```bash
python smart_trainer/train.py --data_dir smart_trainer/data --output Model.bin
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--data_dir` | `smart_trainer/data/` | CSV 数据目录 |
| `--output` | 仓库根目录的 `Model.bin` | 模型输出路径 |

可在 `train.py` 顶部调整 `LGBM_PARAMS`、`EARLY_STOPPING_ROUNDS`、
`ENABLE_AUTO_TUNING`、`TUNING_TRIALS` 及两类 Scaler 的特征列表。
自动寻优默认关闭；启用时使用 requirements 中的 Optuna。

## 上传训练数据

维护者目前不再使用 Smart 内核；以下工具保留给有需要的用户自行配置。
**只想使用普通分流模板，不需要安装 rclone、采集数据或运行训练工作流。**

### 先选对脚本

| 脚本 | 适用场景 | 会做什么 | 不会做什么 |
|---|---|---|---|
| [`upload.sh`](./smart_trainer/upload.sh) | 手动上传已停止写入的文件/目录 | 创建远端目录，使用 `rclone copy` 上传；失败返回非零 | 不取快照、不检查 CSV 内容、不逐字节读回、不发通知、不做过期清理 |
| [`upcsv.sh`](./smart_trainer/upcsv.sh) | Linux/OpenWrt 定时上传 Smart 采集文件 | 检查输入、取快照、上传、下载校验内容、清理远端过期 CSV，可发 Telegram 通知 | 不生成采集数据、不训练模型、不清空本地数据、不安装定时任务 |

`upload.sh` 虽以 CSV 上传命名，实际**没有扩展名过滤**：选文件夹就会递归上传其中所有文件。
不要把包含订阅、密钥、rclone 配置或其他私人资料的目录作为源目录。
它不适合直接复制正在写入的采集文件；这种情况用 `upcsv.sh`。

以下路径都是示例，需替换为自己的路径。命令默认在克隆后的仓库根目录执行；
也可以只将需要的 `.sh` 文件复制到设备，再用它的绝对路径运行，不需要安装 Python。
脚本使用 `sh`，通过 `sh /绝对路径/脚本.sh` 调用无需 `chmod +x`。

### 1. 安装并配置 rclone

- Linux/macOS：按 [rclone 安装文档](https://rclone.org/install/) 安装。
- Windows：从 [官方 Downloads](https://rclone.org/downloads/) 下载，确保 `rclone` 在 PATH 中。
- OpenWrt：使用固件对应包管理器。基础文件操作命令通常由 BusyBox 提供。

```sh
# ImmortalWrt 25.12 / apk
apk update && apk add rclone curl
# 旧版 OpenWrt / opkg（不要同时运行两套安装命令）
# opkg update && opkg install rclone curl
rclone version
rclone config
rclone config file
```

在 `rclone config` 中新建 remote，例如命名为 `gdrive`，选择自己的网盘类型并按提示授权。
Google Drive 等需要浏览器授权；无浏览器设备按 rclone 提示在另一台有浏览器的电脑完成授权，
不要把电脑里的示例配置当作自己的可用凭据。两份脚本都不是只能使用 Google Drive，
可以换成已配置成功的其他 rclone remote。

例如 remote 名为 `gdrive`、云盘内目录为 `smart_data/official`，完整目标就是：

```text
gdrive:smart_data/official
```

冒号前是 **rclone remote 名称**，后面是 **云盘目录**，不是网页分享链接。
先用以下只读命令验证授权与路径（替换 `--config` 后的实际配置文件路径）：

```sh
rclone listremotes --config /root/.config/rclone/rclone.conf
rclone lsd gdrive: --config /root/.config/rclone/rclone.conf
```

若子目录尚不存在，可以由脚本上传时创建。需要确认上传结果时运行：

```sh
rclone lsf gdrive:smart_data/official --config /root/.config/rclone/rclone.conf
```

rclone 配置包含访问凭据。限制读取权限，例如 Linux 上用 `chmod 600 /实际路径/rclone.conf`，
不要发到聊天、贴进日志或提交公开仓库。`rclone config file` 输出的路径才是准确信息，
不要假定所有平台都把配置放在 `/root/.config/rclone/rclone.conf`。

### 2A. 手动上传：upload.sh

先编辑脚本顶部这两行：

```sh
remote_name="gdrive"             # 自己的 remote 名称，不带冒号
remote_path="smart_data/official" # 自己的云盘目录，不带 remote 前缀
```

**脚本原始默认值是 `gdrive` + `mihomo-data`，即 `gdrive:mihomo-data`**，
上面的例子将它改为与定时上传一致。这里是脚本内固定设置，不能靠
`REMOTE_DIR=... sh upload.sh` 或同名环境变量覆盖。

```sh
# 上传一个已经停止写入的 CSV
sh smart_trainer/upload.sh /data/smart_weight_data.csv

# 上传整个数据文件夹：只放想上传的数据，不要选整个项目目录
sh smart_trainer/upload.sh /data/smart-csv
```

- `upload.sh` 调用 PATH 中的 `rclone`，使用该运行用户的默认 rclone 配置；不读取 `RCONF` / `RCLONE_BIN`。
- 如果配置不在默认位置，可使用 rclone 自身支持的环境变量：

```sh
RCLONE_CONFIG=/实际路径/rclone.conf sh smart_trainer/upload.sh /data/smart_weight_data.csv
```

- 同名远端文件按 `rclone copy` 的比较规则更新；不会删除仅存在于远端的文件。
- 文件夹上传的是文件夹**内容**，不是自动在目标下再创建一个同名顶层目录。
- 显示“上传完成！”仅表示 rclone 命令成功，不等于执行了 `upcsv.sh` 那样的下载内容校验。

### 2B. 定时采集上传：upcsv.sh

先确认你的 Smart 增强内核已启用 `collectdata` 并实际生成 CSV。
脚本要求文件名匹配 `smart_weight_data*.csv`、表头有 `weight` 列、至少一行数据，
且末尾有换行。普通 Mihomo 不会因为运行上传脚本就获得 Smart 采集功能。
Nikki 的默认路径只是预设，其他客户端须自行定位真实数据文件。

**隐私提醒**：上游采集 CSV 不只是延迟数字，还包含节点名、访问目标域名、目标 IP、
ASN 和时间戳。仅上传到自己信任的私有网盘目录，不要把原始 CSV 提交到公开仓库或
作为公开 Release/Actions artifact 发布。将数据交给 GitHub Actions 训练意味着该运行环境也能读取它。

**容量提醒**：本次核查的上游 Alpha 默认采集上限约为 **100 MiB**，达到限制后会停止采集，
并非自动滚动归档。上传脚本保留本地源文件，因此上传成功不会释放采集容量；
需要继续采集时，应先验证备份，再按所用内核的操作方式安排本地数据轮换，不要在活跃写入时直接截断文件。
这些行为以实际内核版本为准；本次核查来源为
[上游 collector.go（fbac0b069f49）](https://github.com/vernesong/mihomo/blob/fbac0b069f49445fd90f9fddb3e78f796f32bd9c/component/smart/lightgbm/collector.go)。

**完整配置表：**

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `CSV_FILE` | `/etc/nikki/run/smart_weight_data.csv` | 本地采集文件绝对路径，文件名须符合上述规则 |
| `REMOTE_DIR` | `gdrive:smart_data/official` | 完整 rclone 目标，含 remote 名称和目录 |
| `RCONF` | `/root/.config/rclone/rclone.conf` | rclone 实际配置文件绝对路径 |
| `RCLONE_BIN` | `rclone` | 可执行文件名称或绝对路径；cron 中建议写绝对路径 |
| `TMPDIR` | 未设置或空时使用 `/tmp` | 快照临时目录，必须存在且有足够空间 |
| `TG_BOT_TOKEN` | 空 | 可选，自己的 Telegram Bot Token |
| `TG_CHAT_ID` | 空 | 可选，接收消息的用户或群组 ID |
| `PROXY` | `http://127.0.0.1:7890` | **仅 Telegram 请求**的 curl 代理，设为空表示直连 |

`RETENTION_DAYS=15` 写在脚本内，**不是环境变量开关**；要修改保留天数必须编辑脚本。
`PROXY` 不控制 rclone 的网盘传输；rclone 的代理按其自身配置/环境设置处理。
只上传、不通知时无需设置 Telegram，也不会连接默认通知代理。

首次先手动运行，按实际情况替换路径：

```sh
CSV_FILE='/etc/nikki/run/smart_weight_data.csv' \
REMOTE_DIR='gdrive:smart_data/official' \
RCONF='/root/.config/rclone/rclone.conf' \
RCLONE_BIN='/usr/bin/rclone' \
sh /root/scripts/upcsv.sh
# 紧接着执行查看退出码；0 表示主上传流程成功，非 0 表示失败
printf 'exit=%s\n' "$?"
```

这里假定你已把 `upcsv.sh` 放入 `/root/scripts/`；若仍在仓库中，换成实际脚本路径。
脚本复制前后比较文件大小并检查完整行，适用于**追加写入**的采集 CSV，
不提供任意文件原地改写/轮换时的事务快照保证。复制期间检测到追加就失败退出，等待下次调用。
快照需要约一份 CSV 的额外空间，OpenWrt 的 `/tmp` 通常占用内存；大文件要评估可用空间。
上传后还会下载数据检查内容，会消耗额外流量和时间。没有并发上传锁，定时间隔应大于一次运行耗时。

**数据保留行为，请先看清：**

- 上传后本地源文件始终保留，不截断、不清空；需要自己监控其大小。
- 远端文件名保持与本地相同，**不会自动按日期归档**。相同文件名会被更新，不等于保留每次历史版本。
- 多台设备不要向同一目录上传同名文件；建议使用不同目录，例如 `gdrive:smart_data/router-a`。
- 只有上传及内容校验成功后，才清理目标目录树内匹配 `smart_weight_data*.csv`、
  rclone 判定修改时间早于 15 天的文件；**包括别人放入的同名模式文件**。请使用专用数据目录。
- 远端过期清理失败会输出警告，但已验证的主上传仍返回成功；通知失败也不改变主结果。
- 脚本不主动循环重试上传和校验；保留期清理由 rclone 自身的默认行为处理。

#### 可选：Telegram 通知

向 BotFather 创建自己的机器人，用户通知先给机器人发送 `/start`；群通知先把机器人加入群组，
取得正确的 chat ID。Token 和 chat ID 两项同时配置才发通知，脚本不自动查 ID。
可在后面的本地启动脚本中设置：

```sh
export TG_BOT_TOKEN='替换成自己的机器人Token'
export TG_CHAT_ID='替换成自己的接收ID'
export PROXY='' # 设备可直连 Telegram 时；否则改成设备实际可用的 HTTP 代理
```

不要把真实 Token 写入公开仓库，也不要把通知可达性当作上传成功的唯一依据。

### 3. 设置 Linux / OpenWrt 定时任务

先完成一次手动上传和远端列表核对，再设置定时任务。下面的启动脚本是**自己在设备上创建的本地配置**，
不需要提交仓库；没有额外配置文件解析器。将路径和 remote 改为自己的值：

保存为 `/root/scripts/run-smart-upload.sh`：

```sh
#!/bin/sh
set -eu
export PATH='/usr/sbin:/usr/bin:/sbin:/bin'
export CSV_FILE='/etc/nikki/run/smart_weight_data.csv'
export REMOTE_DIR='gdrive:smart_data/official'
export RCONF='/root/.config/rclone/rclone.conf'
export RCLONE_BIN='/usr/bin/rclone'
# 需要通知才取消注释，填入自己的设置；不要把真实值提交到仓库。
# export TG_BOT_TOKEN='替换成自己的机器人Token'
# export TG_CHAT_ID='替换成自己的接收ID'
# export PROXY='http://127.0.0.1:7890'
exec /bin/sh /root/scripts/upcsv.sh
```

```sh
chmod 700 /root/scripts/run-smart-upload.sh
/bin/sh /root/scripts/run-smart-upload.sh
crontab -e
```

在 `crontab -e` 打开的编辑器中**追加**下面一行，不要覆盖已有任务：

```cron
30 3 * * * /bin/sh /root/scripts/run-smart-upload.sh >> /root/scripts/smart-upload.log 2>&1
```

表示每天设备本地时区 03:30 执行，核对设备时间后再选自己的时段。
cron 不会继承交互终端里临时 `export` 的变量，所以设置放在启动脚本中，使用绝对路径。
OpenWrt 需确保 cron 服务已启用；其他 Linux 按自己的 cron 服务管理方式确认。
日志是追加写入，需要自行轮转/清理，避免长期占满存储。
取消任务时在 `crontab -e` 中删除这一行即可，不会停止采集或删除数据。

### 4. Windows 手动上传

Windows 建议直接在 PowerShell 使用 rclone。`upcsv.sh` 的主要目标是 Linux/OpenWrt；
不需要为了上传文件而配置 Nikki、WSL 或 Python。将路径替换为已经停止写入的 CSV：

```powershell
$env:RCLONE_CONFIG = 'D:/配置/rclone.conf' # 仅当不在默认配置位置时设置
rclone copy 'D:/数据/smart_weight_data.csv' 'gdrive:smart_data/official' --retries 1 --low-level-retries 1 -P
if ($LASTEXITCODE -ne 0) { throw '上传失败，请检查 rclone 输出' }
```

也可在 Git Bash 中按前文修改并执行 `upload.sh`，源文件路径使用 `D:/数据/...`，包含空格时加引号。
无论哪种方式，**GitHub Secret `REMOTE` 必须指向实际上传目录**；脚本的配置、电脑的环境变量
不会自动变成 GitHub Actions Secrets。

### 常见报错与核对

| 现象 | 核对方法 |
|---|---|
| 找不到 `rclone` | 检查 PATH；`upcsv.sh` 可用 `RCLONE_BIN` 指定实际可执行文件 |
| rclone 配置不存在 / 找不到 remote | 用相同运行用户执行 `rclone config file`、`rclone listremotes`；核对 `RCONF` 或 `RCLONE_CONFIG` |
| 数据文件不存在 | `CSV_FILE` 必须是真实绝对路径；确认内核支持并已启用采集，不要创建空 CSV 绕过 |
| 文件名、`weight` 列、完整行检查失败 | 确认是目标 Smart 内核生成的 CSV；不要用其他数据格式混充 |
| 复制期间发生写入 | 等待下一次定时任务，或选低负载时段；不要为此删除/清空源数据 |
| 远端内容校验失败 | 本地源文件仍在；核对网盘连接、同名文件是否被其他上传者覆盖，检查 rclone 错误 |
| 手动成功但 cron 失败 | 检查启动脚本的 PATH、绝对路径、运行用户、配置权限与日志 |
| 上传成功但 Actions 无数据 | 核对 Secret `REMOTE`，文件名须匹配 `smart_weight_data*.csv`；上传目录不等于任意分享链接 |
| Telegram 没消息 | 确认两项通知设置、Bot 的 `/start` / 群权限和 `PROXY`；再看上传日志，不要仅凭没通知判断失败 |

## 自动化训练（GitHub Actions）

### 配置 Secrets

在仓库 Settings → Secrets and variables → Actions 中配置：

| 名称 | 说明 |
|---|---|
| `RCLONE_CONFIG_B64` | rclone 配置文件的 Base64 编码 |
| `REMOTE` | 云盘 CSV 目录，例如 `gdrive:smart_data/official` |
| `TG_BOT_TOKEN` | 可选，Telegram Bot Token |
| `TG_CHAT_ID` | 可选，Telegram 接收 ID |

先用 `rclone config file` 查询真实路径，再编码。

Linux/OpenWrt（替换为实际路径；若没有支持 `-w` 的 base64，OpenWrt 可安装 `coreutils-base64`）：

```sh
base64 -w 0 /root/.config/rclone/rclone.conf
```

Windows PowerShell（替换为实际路径）：

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:/实际路径/rclone.conf"))
```

Base64 **不是加密**，配置可能包含云盘访问凭据，只放入 Actions Secret，不提交仓库。

### 运行工作流

在 Actions 中选择 **Train and Deploy Smart Model** → **Run workflow**。
工作流保持仅手动触发，依次执行回归测试、拉取官方 CSV 到独立数据目录、
训练模型、生成 `Model.bin.sha256`，并发布到 `smart-model` Release。
不会把云盘文件下载到仓库根目录，也不会删除旧 Release 再重建。
覆盖前会上传并读回验证上一版的 `Model.previous.bin` 及对应校验资产；
新资产上传或读回失败时尝试恢复旧版，网络故障导致恢复也失败时，远端 previous
备份仍保留供手动恢复。资产更新不是事务，更新窗口内下载可能失败，但更新器不会换装未经验证的文件。

## 更新路由器模型

先运行一次新版训练工作流，确保 Release 同时包含 `Model.bin` 和 `Model.bin.sha256`。
旧 Release 没有校验文件时，新更新脚本会安全退出，保留原模型。
**使用自己的 Fork 发布时**，更新器默认仍指向原仓库，必须通过 `REPO=自己的GitHub用户名/mihomo-rules` 指向自己的仓库；上传目录和 GitHub Release 仓库是两种不同的目标。

```sh
sh smart_trainer/update_model.sh
```

默认使用 `http://127.0.0.1:7890` 下载，模型路径为 `/etc/nikki/run/Model.bin`，
更新后执行 `/etc/init.d/nikki restart`。可用 `PROXY`、`MODEL_PATH`、`RESTART_BIN`
覆盖这些设置；`PROXY=''` 表示直连。

脚本检查 HTTP 状态、SHA-256 和必要模型结构，同目录原子换装，模型无变化时不重启。
服务脚本返回失败时恢复原模型并尝试启动；这不是对 Nikki 健康状态的持续监控，
也不能代替特定内核的模型兼容性测试。更新锁拒绝并发运行；进程被强杀或设备断电后
可能留下 `<MODEL_PATH>.lock`，确认没有更新进程后再手动清理。

两份路由器脚本均不内置 Telegram 凭据。通知使用 `TG_BOT_TOKEN`、`TG_CHAT_ID`，
未设置时跳过；通知失败不改变上传/更新的主要结果。

## 回归测试

```bash
python -B -m unittest discover -s tests -v
```

需要 bash 和 curl。脚本测试只请求本机 HTTP fixture，Nikki 与故障场景使用替身；
已安装 rclone 时另测真实的本地目录传输，也可用 `RCLONE_TEST_BIN` 指定程序路径。
训练测试实际调用 LightGBM，但数据为合成样本，不代表真实节点选路效果。
