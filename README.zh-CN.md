# Station Vision · 单工位视觉检测

一台固定相机，每次触发检查一盘工件。操作员可以从工位带走原图、当时生效的配方和判定记录，在另一台电脑上用**同一套 OpenCV 检测器**离线复查。

**[打开交互样图 ↗](https://sesame7.github.io/station-vision/?lang=zh)** · [下载 Windows 便携版和离线演示](https://github.com/Sesame7/station-vision/releases/tag/v0.2.0-beta.1) · [现场速查](docs/tuning-quick-start.txt) · [功能与模块](docs/main.md) · [English](README.md)

[![第 22 帧，第一行第一列的交界线比同行中位数高 36 像素，超出 15 像素的容差。点图逐槽复查。](docs/inspection/review.png)](https://sesame7.github.io/station-vision/?lang=zh)

## 同一张图，为什么换份配方就合格了？

[配方 001](config/wego_tray/001.yaml) 覆盖三行共 51 个槽位。左上角工件的交界线比同行中位数**高 36 像素**，超过了允许的 15 像素。检测器在该槽停止后续检查，所以色带读数留空。

换用[配方 002](config/wego_tray/002.yaml)，同一张图会判为 OK。它只检查下面两行，**第一行根本没有参与检测**。这也是现场调试包需要把配方和原图一起带走的原因。

[交互页](https://sesame7.github.io/station-vision/?lang=zh)展示仓库中一张公开样图的离线结果。点选任意工件或按方向键切换，查看原图、标注和同行高度差。页面不接收上传，也不连接设备。

## 先用合成图试一次

Windows x64 用户可以[下载预览版](https://github.com/Sesame7/station-vision/releases/tag/v0.2.0-beta.1)，完整解压后双击 `StationVision-Tune.exe`。电脑无需安装 Python、相机驱动或 PLC 软件。打开随附的「合成样图调试包.zip」，这个内层 ZIP 无需解压。

1. 点「整组对比」。六张样图初始为 **1 张 OK、5 张 NG，共 7 处异常**。
2. 在「色带」里把「允许偏移」从 5 改为 13 像素。按 Ctrl+Enter 检测，再点「整组对比」，勾选「只看变化和错误」。
3. 「色带偏移」从 NG 变为 OK。「多处异常」仍是 NG，但只剩高度异常和缺件。整组变为 **2 张 OK、4 张 NG，共 5 处异常**。[逐张核对结果](docs/single-station.md#六张合成图)

这些数值用于演示边界条件。实际容差应以工件验收标准为准。

## 从工位带图回来

| 环节 | 操作 |
| --- | --- |
| 新版工位 | 在工位电脑通过 `127.0.0.1` 或 `localhost` 打开运行页，点「取样调试」。已有存图可「固定这组」后勾选。未开存图可「留接下来 6 张」或「只留 NG」，等正常触发后导出调试包。 |
| 旧版工位 | 复制同一天的原图、同目录的 `records.csv` 和拍摄时的托盘 YAML。同一天用过多份配方时，分组复测。 |
| 工位或开发机 | 将 ZIP 拖入调参页，或用「打开目录」选择直接含原图的日期目录，再选对应配方。用 N 跳到下一张工位 NG，按 1 看原始像素，F 放大，← → 翻图。 |
| 交接 | 对照工位记录、原配方和试调结果，导出 CSV 和 YAML 副本。调参端不会改写运行端的配方。 |

单组最多 6 张，临时留样占用的原图内存上限为 112 MiB。请在切换配方、重置或关机前导出。现场调试包按生产资料保管。

**把草稿保存在生产配方目录之外。** 工位按文件名排序分配 PLC 配方槽号，增加文件或改名都可能改变编号。

## 运行源码

在项目根目录创建 Python 3.12 或 3.13 虚拟环境。下面是 Windows PowerShell 示例。Linux 下把解释器路径换成 `.venv/bin/python`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m station replay
```

合成回放无需 Git LFS。以下两个入口可以在不同终端运行，均只监听本机，按 Ctrl+C 退出。

| 入口 | 命令 | 页面 |
| --- | --- | --- |
| 离线调参 | `.\.venv\Scripts\python.exe -m station tune --open` | [本机调参页](http://127.0.0.1:8765/) |
| 工位运行 · 模拟相机 | `.\.venv\Scripts\python.exe -m station run --demo` | [本机运行页](http://127.0.0.1:8766/) |

## 复现判定

在 Git 仓库用 Git LFS 获取原始 BMP，再分别回放两份配方。目录中有 12 张原图，查找输出中的 [`06-07-09.629Z_00022.bmp`](data/mock_images/06-07-09.629Z_00022.bmp)。

```powershell
git lfs pull --include="data/mock_images/*.bmp"
.\.venv\Scripts\python.exe -m station replay --recipe config/wego_tray/001.yaml --images data/mock_images
.\.venv\Scripts\python.exe -m station replay --recipe config/wego_tray/002.yaml --images data/mock_images
```

配方 001 返回 `NG: JUNCTION_LINE_HEIGHT_NG r=0 c=0`，配方 002 返回 `OK`。日志行列从 0 开始，页面从 1 开始。图像纵坐标向下增大，读数 −36 px 表示交界线偏高 36 像素。

只看这一帧时，可把它单独复制到空目录，再将 `--images` 指向这个目录。[生成交互页数据](tools/export_inspection.py)使用 `python -m tools.export_inspection`，加 `--html review.html` 可生成离线单文件。

## 如何维护

`run` 负责现场运行，`tune` 负责离线调参，`replay` 用于批量回归。三者共用[托盘检测器](detect/tray.py)。[功能与模块图](docs/main.md)按操作列出代码位置，便于从一张图追到判定、存图和 PLC 输出。

日常提交会跳过 Windows 打包。已有源码环境时直接启动调参页，交给没有 Python 的同事时再[按需构建便携版](docs/portable-tuner.md)。

## 使用范围与上线准备

原 VisionRuntime 和[托盘调参工具](https://github.com/Sesame7/wego-tray-tuner)在同一个现场工位使用过。合并版专注固定视角、单相机 BGR8 图像、同行等间距排列的托盘，检查定位杆、交界线高度、色带宽度和偏移，支持 Modbus 和 CSV 输出。

**合并版为经过离线验证的预览版。** 实际相机、PLC、节拍和异常恢复仍需在设备上联调。现有公开图没有独立人工质量标签，无法据此估计误检率和漏检率。

- [升级、兼容与复测](docs/single-station.md) · [部署参考](docs/deploy.md)
- [检测规则](docs/detect.md) · [工位配置](docs/config.md) · [运行输出](docs/output.md) · [维护与问题反馈](CONTRIBUTING.md) · [私下报告安全问题](SECURITY.md)

## 许可与样图

自有软件和随附的原创说明文字采用 [MIT 许可](LICENSE)。[离线查看器](https://github.com/Sesame7/station-vision/releases/download/v0.2.0-beta.1/StationVision-Review-with-notices.html)内附完整许可。演示中的第 00022 帧来自现场实拍，原图、叠图和测量记录的使用范围见[素材说明](NOTICE.md)。只想复现检测流程时，运行 `python -m station replay` 即可使用六张合成样图。
