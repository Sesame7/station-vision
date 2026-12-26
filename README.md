# Station Vision · 单工位视觉检测

Inspect one tray per trigger. Bring the original frames, active recipe and station verdicts to the same detector on an offline PC.

一台相机拍一盘工件。软件按行列定位工件，检查交界线高度、色带宽度和偏移。操作员可复看最近几盘、按异常定位工件。调试人员可查看每个槽位的测量值，用同一批图片对比调整前后的判定。

![合成托盘的真实检测结果，第一行第三列色带偏移，第二行第五列高度异常，第七列缺件](docs/assets/tray-example.png)

上图由程序生成。红叉标出色带偏移，红线标出高度异常，红框标出未找到定位杆的槽位。演示不读取现场图像、运行配置或相机 SDK。

## 从现场带图回来

[现场取样与调参速查](docs/tuning-quick-start.txt) · Windows 便携版完整解压后，双击 `StationVision-Tune.exe`。只需在工位电脑或开发机上启动调参工具，现场配置和 SDK 都不需要随身携带。

1. **工位取样**　在工位电脑用 `127.0.0.1` 或 `localhost` 打开新版托盘运行页，点「取样调试」。开着相机存图时可「固定这组」，勾选后导出。未开存图可「留接下来 6 张」或「只留 NG」，等正常触发后导出。
2. **带走 ZIP**　调试包包含原图、检测实际使用的托盘参数和工位记录。在调参页点「打开调试包」或拖入 ZIP，无需解压。数据只在本机处理。
3. **沿用旧存图**　旧工位无需更新。复制同一天的原图、同目录的 `records.csv` 及拍摄时的托盘 YAML。点「打开目录」，选择直接含原图的日期目录。没有配方也可以先浏览原图，选好配方后再复测。
4. **复核后导出**　按 N 跳到下一张工位 NG，按 1 查看原始像素，F 切换大图，← → 翻图。更改参数后按 Ctrl+Enter，点「整组对比」核对变化，最后导出 CSV 和配方副本。

取样限制为一组最多 6 张，临时留样占用原图内存上限为 112 MiB。切换配方、重置或关机前请先下载。JPEG 相机存图可能已压缩，需要逐像素复核时可主动留样，工位将检测时的 BGR 图像无损保存到包内。

## 本机试用

在项目根目录使用 Python 3.12 创建虚拟环境。以下命令适用于 Windows PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m station replay
```

回放按顺序处理正常、缺件、高度异常、色带缺失、色带偏移和多处异常六张合成图。默认预期为 1 次 OK 和 5 次 NG。Linux 下将命令中的解释器路径换成 `.venv/bin/python`。

| 入口 | 命令 | 打开页面 |
| --- | --- | --- |
| 离线调参 | `.\.venv\Scripts\python.exe -m station tune` | [本机调参页](http://127.0.0.1:8765/) |
| 工位运行 · 模拟相机 | `.\.venv\Scripts\python.exe -m station run --demo` | [本机运行页](http://127.0.0.1:8766/) |

两条命令可在不同终端运行，按 Ctrl+C 退出。页面只监听本机。调参端独立运行，无法手动触发工位或直接修改运行端的配方。模拟工位使用固定的合成配方，点击「触发下一张」循环浏览。

### 试一次有对照的调参

1. 打开离线调参页，默认的「多处异常」有三个问题。在「槽位读数」里定位第 1 行第 3 列，查看色带偏移和交界线对比度。
2. 在「色带」里把「允许偏移」从 5 改为 13 像素，点击「运行检测」。仍有两处异常，首个原因变成交界线高度异常。
3. 点击「整组对比」，勾选「只看变化和错误」。六张图中的「色带偏移」从 NG 变为 OK，「多处异常」仍为 NG。整组异常从 7 处减少到 5 处。可以导出 CSV，或点击「查看」回到对应图片。
4. 选择「导出副本」保存 YAML，或用「恢复示例」回到初始状态。导入自己的配方后，整组对比以刚导入时的参数为基准。

工位运行页可勾选「只看 NG 和异常」，点击记录复看某一盘。选中异常即可放大对应槽位。复看时顶部仍显示最新判定，点击「返回实时」回到最新一盘。

这些数值仅用于说明合成样例，不能直接套用到工件验收标准。需要验证自己的配方时，在调参页选择「导入配方」和「打开图片」。命令行也能回放指定目录中的 PNG、BMP 和 JPEG。

```powershell
.\.venv\Scripts\python.exe -m station replay --recipe .\review\tray-draft.yaml --images .\review\frames
```

**请把草稿保存在运行配方目录之外。** 运行端按文件名排序分配 PLC 配方槽号，增加或改名一个 YAML 文件就可能改变编号。导入、调整和检测都不会自动保存。导出会写出补全默认值的 YAML，原文件的注释和排版不会保留。

## 检测与交接

| 位置 | 职责 |
| --- | --- |
| [detect/tray.py](detect/tray.py) | 检测定位杆、交界线和色带，生成判定与叠加图 |
| [detect/tray_signals.py](detect/tray_signals.py) | 计算定位杆中心、交界线上下的白色比例差和色带范围 |
| [detect/tray_recipe.py](detect/tray_recipe.py) | 统一默认值、参数格式和检测框边界校验 |
| [output/sampling.py](output/sampling.py) | 在判定发出后记录原图位置，按需留取下一组图 |
| [station/bundle.py](station/bundle.py) | 调试包读写和旧日期目录的判定匹配 |
| [station/tuning.py](station/tuning.py) | 本机样图试检、行列定位和配方副本 |
| [station/replay.py](station/replay.py) | 模拟相机、触发队列和实际检测线程回放 |
| [core/runtime.py](core/runtime.py) | 工位运行、配方切换、结果输出 |

现场配置使用一个 `main_*.yaml` 或 `main_*.yml` 文件。新配置的 `detect.impl` 可写 `tray`。旧名称 `wego_tray`、旧导入路径、原有 YAML 键和 `python main.py --config-dir ...` 启动方式保留。

**现场启动需要单独核对设备和输出配置。** `python -m station run --config-dir <配置目录>` 会按实际配置加载相机、外部触发、Modbus 和存档功能。开发和演示请使用上面的离线命令。当前合并版尚未完成实机验收。

## 验证与资料

完整开发仓库中运行 `python -m unittest discover -s tests -v`。有 Node.js 时，可用 `node --test tests/test_file_selection.mjs` 核对文件分组与判定匹配。单独的演示源码包可先运行 `python -m station replay`。

- [合并结果、命名与验收边界](docs/single-station.md) · [构建便携版](docs/portable-tuner.md)
- [检测约定](docs/detect.md) · [工位配置](docs/config.md) · [输出语义](docs/output.md)
- [相机适配](docs/camera.md) · [部署参考](docs/deploy.md) · [贡献说明](CONTRIBUTING.md)

[MIT License](LICENSE)
