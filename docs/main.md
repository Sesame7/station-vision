# Station Vision 功能与模块

一台固定相机，每次触发检查一盘工件。工位、离线调参和回放调用同一个 [`TrayDetector`](../detect/tray.py)。原图和配方相同时，可以逐槽核对定位、测量与判定。

## 三个入口

在已安装依赖的项目根目录运行 [`python -m station`](../station/__main__.py)。

| 用途 | 命令 | 能做什么 |
| --- | --- | --- |
| 工位运行 | `python -m station run --demo` | 在 [8766](http://127.0.0.1:8766/) 用模拟相机手动触发、查看异常、留样和导出。实际设备使用 `run --config-dir <配置目录>`，按现场配置启用相机与通信。 |
| 离线调参 | `python -m station tune --open` | 在 [8765](http://127.0.0.1:8765/) 导入调试包或旧存图目录，试调配方、整组对比，导出 YAML 副本和 CSV。服务只监听本机。 |
| 批量回放 | `python -m station replay` | 默认回放六张合成图。加 `--recipe <配方.yaml> --images <原图目录>` 可复测一组存图，使用工位采集与检测线程，关闭外部通信。 |

已安装源码环境时，直接用以上命令。[Windows 便携版](portable-tuner.md)只提供离线调参，适合在没有 Python 的电脑上临时复查。[公开交互样图](https://sesame7.github.io/station-vision/?lang=zh)展示一帧已经算好的结果。

## 从一张图追到一条判定

```mermaid
flowchart LR
    A[触发] --> B[相机采图]
    B --> C[逐槽检测]
    C --> D[工位判定]
    D --> E[运行页 · PLC · CSV]
    B -->|原图| F[调试包]
    D -->|配方与记录| F
    F --> G[离线复测]
    G --> H[配方副本与对比表]
```

1. **定位杆**。按每行左右锚点生成检测框，取 HSV 范围内最大的连通区域，测量中心和底部参考点。
2. **交界线**。在定位杆两侧寻找由上至下白色占比上升的位置。只有白色占比确实上升，且对比度达到配方要求的槽位，才参与同行高度基准。
3. **高度和色带**。比较交界线与同行中位数的距离。高度通过后，检查色带是否存在、宽度是否合格、中心偏移是否超差。某槽失败后停止该槽的后续检查，继续检查其余槽位。
4. **输出**。工位按行列报告首个异常，同时保留其他失败位置。调参页可查各槽的测量值。空白读数表示未测得或该步骤被跳过。标注只画在预览副本上。

## 从哪里改

| 任务 | 代码入口 |
| --- | --- |
| 启动、站点配置、配方切换 | [main.py](../main.py) 装配工位。[core/config](../core/config/) 读取配置，[core/runtime.py](../core/runtime.py) 管理启停和切换，[detect/recipe_manager.py](../detect/recipe_manager.py) 维护文件名与 PLC 槽号。 |
| 触发与拍照 | [trigger](../trigger/) 处理 TCP、Modbus 与网页触发。[camera](../camera/) 支持海康、OPT、树莓派和文件模拟。[industrial.py](../camera/industrial.py) 处理两种工业相机的重试、计时与原图保存。 |
| 检测和标注 | [tray_recipe.py](../detect/tray_recipe.py) 校验配方，[tray_signals.py](../detect/tray_signals.py) 测量图像信号，[tray.py](../detect/tray.py) 组织判定，[tray_overlay.py](../detect/tray_overlay.py) 绘制标注。 |
| 现场节拍与结果 | [core/worker.py](../core/worker.py) 串联采集和检测。[output/manager.py](../output/manager.py) 更新历史、统计和 CSV。[运行页](../output/web/)与 [Modbus 输出](../output/modbus.py) 共用统计。 |
| 取样和调参 | [output/sampling.py](../output/sampling.py) 收集样图，[station/bundle.py](../station/bundle.py) 读写调试包。[station/tuning.py](../station/tuning.py) 接收本机请求，[调参界面](../station/web/) 提供复测和导出。 |
| 回归与交付 | [station/replay.py](../station/replay.py) 回放样图，[tests](../tests/) 验证行为，[debug_tools](../debug_tools/) 辅助协议联调，[tools](../tools/) 按需构建便携版和离线演示。 |

## 现场交接

- 新工位在运行页选择「取样调试」。一次最多带走六张原图、当时的配方和结果记录。切换配方、重置或关机前完成导出。
- 旧工位带回同一天的原图、`records.csv` 和当时生效的 YAML。分辨率、配方覆盖行数或图像压缩方式不同，都可能改变结果。
- 草稿保存在工位配方目录以外。工位按文件名排序分配 PLC 槽号，无效文件也占号。对照人工质量结论复核后，再按现场流程部署。

[操作速查](tuning-quick-start.txt) · [升级与复测](single-station.md) · [部署](deploy.md) · [检测规则](detect.md) · [结果与取样](output.md) · [构建说明](portable-tuner.md)
