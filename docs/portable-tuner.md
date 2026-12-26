# 构建 Windows 离线调参便携版

只分发调参程序、合成样例和[操作说明](tuning-quick-start.txt)。现场使用时完整解压，双击 `StationVision-Tune.exe`，保留同级 `_internal` 文件夹。运行窗口会给出自动分配的本机地址。使用 `--no-browser` 可只启动服务。

## 开发机打包

在 Windows x64 的项目根目录运行。建议使用单独的 Python 3.12 x64 环境。以下示例会生成一个新 ZIP，已有的同名文件不会被覆盖。

```powershell
python -m venv .venv-tuner
.\.venv-tuner\Scripts\python.exe -m pip install --only-binary :all: -r tools\requirements-tuner.txt
.\.venv-tuner\Scripts\python.exe -m tools.build_tuner StationVision-Tune.zip
```

`tools/build_tuner.py` 只收集调参入口、静态网页、示例配方和所需运行库。样例在打包时从 `station.samples` 生成。工位配置、相机 SDK、生产图像、PLC 通信和视频解码插件均无需随包交付。版本清单和第三方许可位于 `licenses` 目录。当前构建没有数字签名。

## 解压自检

1. 将新 ZIP 解压到项目之外的空目录。双击程序后，浏览器应打开一个 `127.0.0.1` 地址。已有工位或调参服务可以继续运行。
2. 在页面打开随附的「合成样图调试包.zip」。应自动选中第 2 张缺件样图。原始配方的整组结果为 1 张 OK、5 张 NG、7 处异常。
3. 将「色带」中的「允许偏移」从 5 调到 13，复测并进行整组对比。合格数变为 2，异常总数变为 5。结果变化只用于演示。
4. 导出 YAML 副本和 CSV，退出后确认本机端口已释放。实机部署验证单独进行。
