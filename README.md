# mihomo-rules

Mihomo (Clash Meta) 配置文件模板、规则集与智能节点选择训练脚本。

提供可自定义订阅的 **Fake-IP / Redir-Host** 两种 DNS 模式配置模板，支持 **Smart（集成 LightGBM 机器学习） / Url-Test / Select** 多种节点选择策略。另保留 Smart 模型训练和上传工具，供仍使用相应增强内核的用户自行配置。

> **维护说明**：维护者目前已不再使用 Smart 内核。Smart 模板、训练与上传脚本保留供其他用户参考，不代表已在维护者当前网络中持续运行验证；普通 Mihomo 用户无需部署这些脚本。

---

## 功能特性

- **4 套配置模板** — 覆盖 Fake-IP / Redir-Host、Smart / 普通四种组合，满足不同需求
- **智能节点选择** — 集成 LightGBM 机器学习训练脚本，根据历史数据自动优化节点权重
- **规则集自动更新** — 基于 DustinWin 和 MetaCubeX 规则源，支持自动更新
- **完整规则列表** — 涵盖 AI 服务（ChatGPT、Claude、Gemini 等）、流媒体、游戏、微软/苹果/谷歌服务等分类

---

## 配置模板一览

配置文件位于 [`configs/`](./configs/) 目录，共 4 套模板，可根据需求直接选用：

| 模板 | DNS 模式 | 节点策略 | 适用场景 |
|------|----------|----------|----------|
| [Smart-fakeip.yaml](./configs/Smart-fakeip.yaml) | Fake-IP | Smart + Url-Test + Select | 仅适用于支持 Smart 的增强内核 + Fake-IP |
| [fakeip.yaml](./configs/fakeip.yaml) | Fake-IP | Url-Test + Select + 散列负载 | 轻量 — 自动选择 + Fake-IP |
| [smart-redirhost.yaml](./configs/smart-redirhost.yaml) | Redir-Host | Smart + Url-Test + Select | Smart 智能优选 + Redir-Host 兼容模式 |
| [redirhost.yaml](./configs/redirhost.yaml) | Redir-Host | Url-Test + Select + 散列负载 | 轻量 — 自动选择 + Redir-Host 兼容模式 |

> **快速选择**：普通 Mihomo 用户选 `fakeip.yaml` 或 `redirhost.yaml`；只有确认内核支持 Smart、且确实需要这套功能时才选 Smart 模板。DNS 模式按实际设备与应用兼容性选择。

### 示例配置

[`configs/example/`](./configs/example/) 目录下还提供了节点筛选和代理集合的示例文件，可作为自定义参考。

---

## 规则来源

- [DustinWin/ruleset_geodata](https://github.com/DustinWin/ruleset_geodata)
- [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat/tree/meta)

---

## 目录结构

```
mihomo-rules/
├── archives/                   # 旧规则存档
├── configs/                    # Mihomo 配置文件
│   ├── Smart-fakeip.yaml      # Smart + Fake-IP 配置模板
│   ├── fakeip.yaml            # Fake-IP 配置模板
│   ├── smart-redirhost.yaml   # Smart + Redir-Host 配置模板
│   ├── redirhost.yaml         # Redir-Host 配置模板
│   └── example/               # 示例配置文件
├── icons/                      # 图标资源
├── rules/                      # 规则集（仅自用）
├── smart_trainer/              # 智能节点权重优化训练脚本
│   ├── train.py               # 训练脚本，用于生成智能模型
│   ├── requirements.txt       # Python 依赖
│   ├── upcsv.sh               # 上传官方 Smart CSV 的稳定快照
│   ├── upload.sh              # 通用 CSV 上传
│   ├── update_model.sh        # SHA-256 校验、换装与失败回滚
│   ├── publish_model.sh       # 发布前保全上一版资产，失败尝试恢复
│   ├── data/                  # 存放官方 Smart CSV（本地训练时使用）
│   └── transform.go           # 可选的本地特征定义文件
├── tests/                      # 训练与脚本回归测试
├── Model.bin                   # 训练生成的智能模型
├── Model.bin.sha256            # 工作流生成的模型校验文件
└── README.md
```

## 上传脚本怎么选

| 需求 | 脚本 | 配置方式 |
|---|---|---|
| 上传已经停止写入的 CSV 或整个文件夹 | [`upload.sh`](./smart_trainer/upload.sh) | 修改脚本顶部 `remote_name` / `remote_path`；使用 rclone 默认配置 |
| 定时上传仍在采集的 Smart CSV | [`upcsv.sh`](./smart_trainer/upcsv.sh) | 环境变量指定源文件、remote、rclone 配置及可选通知 |

**两个脚本默认上传目录不同，不能直接照抄混用。** `upcsv.sh` 会在验证上传后删除远端超过 15 天的匹配 CSV；`upload.sh` 不做过期清理，但会递归上传所选文件夹中的所有文件。

完整步骤见 [上传训练数据](./TUTORIAL.md#上传训练数据)：包含 rclone 授权、全部配置项、首次手动运行、定时任务、Windows 命令和常见报错。

## 训练脚本版本兼容

- **`smart_trainer/train.py`**：读取 `vernesong/mihomo` Alpha 的 `transform.go`（当前 32 特征、`weight` 标签），生成 `Model.bin`。本地源码应与实际使用的内核版本一致；数据缺少必要特征会直接报错，不会补零生成不匹配的模型。
- Smart 模板及训练模型用于 `vernesong/mihomo` 的 Smart 增强内核；MetaCubeX 原版不支持这些 Smart 组，请使用普通模板。


## 训练工作流（GitHub Actions）

仓库提供一个模型训练工作流：

| 工作流 | 训练脚本 | 模型 tag | 触发方式 | 说明 |
|---|---|---|---|---|
| `Train and Deploy Smart Model` | `train.py` | `smart-model` | **手动触发** | 官方当前 32 特征权重模型，适配官方版内核 `uselightgbm` 链路 |


> ⚠️ **重要**：训练脚本与内核的特征顺序和标签语义必须严格一致——官方 Smart 权重链路请用 `train.py` 发布 `smart-model`，混用会导致模型拒载或选路异常。

## 回归测试

安装训练依赖后，在仓库根目录运行：

```bash
python -B -m unittest discover -s tests -v
```

测试使用合成样本和本机 HTTP fixture，不访问云盘、不重启 Nikki。真实 LightGBM 的训练/保存/加载会在临时目录执行；已安装 rclone 时还会验证本地目录传输与内容读回。

## 相关文档

- [智能权重模型训练教程](./TUTORIAL.md) — 详细介绍了如何使用训练脚本、配置自动化 GitHub Actions 以及 Rclone 同步。
