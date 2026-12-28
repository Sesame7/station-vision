# Station Vision · 许可与素材 / License and assets

## 复用软件

Station Vision 自有代码和随附的原创说明文字沿用 [MIT 许可](https://github.com/Sesame7/station-vision/blob/main/LICENSE)。这包括工位运行、离线调参、批量回放、交互查看器、打包工具和合成样图生成器。复制软件或其重要部分时，保留版权声明和完整的 MIT 许可文本。

如需一套可重复的测试输入，运行 `python -m station replay`。[样图生成器](https://github.com/Sesame7/station-vision/blob/main/station/samples.py)使用[示例配方](https://github.com/Sesame7/station-vision/blob/main/station/example.yaml)配套的六种合成场景，无需读取工位存图。便携版和 `StationVision-Samples.zip` 中的六张图来自这套生成器。

## 使用图像和现场资料

| 资料 | 使用范围 |
| --- | --- |
| `data/mock_images/*.bmp` | 通过 Git LFS 提供的现场采集帧。目录名中的 mock 指模拟相机回放。 |
| `docs/inspection/` 中的图像和 `frame.js` | 第 00022 帧的预览、检测叠图、截图和测量记录。在线演示及单文件 HTML 内嵌的副本同样属于实拍衍生资料。 |
| 独立样本、截图、现场配方、日志和调试包 | MIT 代码许可不单独授予这些资料的再利用权。使用现场资料时还需遵守资料来源方的保密和数据处理要求。 |

本说明不为实拍图像、衍生资料或独立数据集另行授权。将其用于公开演示、训练或再分发前，请核实已有权利，必要时取得权利人许可。提交问题时优先使用合成样例，避免公开生产数据。

第三方库、相机 SDK 和其他厂商资料适用各自的许可。便携包根目录的 `LICENSE.txt` 保存软件许可，`licenses/` 目录收录第三方声明。本说明不改变已经取得的许可或依法享有的权利。

## Reusing the software

The [MIT license](https://github.com/Sesame7/station-vision/blob/main/LICENSE) covers the project's original software and accompanying original documentation text. This includes the station, tuner, replay tool, interactive viewer, packaging tools and synthetic image generator. Keep the copyright and full MIT notice with copies or substantial portions of the software.

Run `python -m station replay` for six reproducible scenarios without factory images. The [generator](https://github.com/Sesame7/station-vision/blob/main/station/samples.py) draws the same examples supplied with the portable tuner and `StationVision-Samples.zip`.

## Images and production records

- `data/mock_images/*.bmp` contains real captures served through Git LFS. The mock camera replays them.
- The images and `frame.js` in `docs/inspection/` contain previews, overlays, a screenshot and measurements from frame 00022. The same scope applies to copies in the online and standalone viewers.
- The software license grants no separate rights to captures, derived materials, standalone samples, screenshots, field recipes, logs or exported bundles. Check the rights you have before public display, training or redistribution. Obtain permission where needed. Use synthetic inputs for public issue reports.

Third-party libraries, camera SDKs and vendor materials retain their own terms. The portable tuner includes `LICENSE.txt` and component notices under `licenses/`. This notice preserves existing permissions and statutory rights.
