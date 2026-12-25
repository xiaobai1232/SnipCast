<p align="center"><img src="assets/logo.png" width="76" alt="SnipCast"></p>
<h1 align="center">SnipCast</h1>
<p align="center">Windows 截图、贴图与录屏工具 · Capture, pin and record on Windows</p>

按 **F1** 框选并标注截图，按 **F3** 把剪贴板中的图片或文字贴在桌面上。需要演示操作时，按 **F9** 框选录屏，再按一次结束。主面板还支持全屏录制。

<p align="center"><img src="assets/panel.png" width="472" alt="SnipCast 主面板 / Main panel"></p>

## 快速开始

使用 Windows 10 或 11、64 位 Python 3.11 和 Tk。界面使用微软雅黑字体。在项目目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\SnipCast.bat
```

以后双击 `SnipCast.bat` 即可启动。关闭窗口会隐藏到托盘。要释放全局快捷键，请从托盘菜单选择“完全退出”。

| 操作 | 快捷键或手势 |
| --- | --- |
| 取色 | 截图时悬停，按 C 复制 HEX 色值 |
| 复制或保存截图 | 框选后按 Ctrl+C 或 Ctrl+S |
| 调整贴图 | 拖动移动，滚轮缩放，右键调透明度 |
| 关闭贴图 | 双击或按 Esc |
| 录屏 | 选择 30 或 60 FPS，输出 MP4 或 GIF，无音频 |

录屏默认保存在用户主目录的 `Videos\ScreenRecordings`，可在面板中更改。全局快捷键被其他程序占用时，可直接使用面板按钮。

## English

SnipCast is a Windows desktop utility with a Chinese interface. Use **F1** to capture and annotate a region, **F3** to pin clipboard images or text, and **F9** to start or stop a region recording. The panel also supports full-screen recording. Recordings are silent and saved as H.264 MP4 or GIF.

Install 64-bit Python 3.11 with Tk and the Microsoft YaHei fonts on Windows 10 or 11. Run the commands above from the project folder. Closing the panel leaves the app in the tray. Choose the last tray menu item to quit.

## 打包 / Build

在 Windows 项目目录运行 `build.bat`，生成 `dist\SnipCast.exe`。脚本优先使用项目的虚拟环境。
Run `build.bat` on Windows to build a standalone executable. The GitHub Actions workflow supports manual builds and prepares a draft release for version tags such as `v1.0.0`.

## 许可 / License

SnipCast 源码采用 [MIT](LICENSE) 协议。第三方组件遵循各自的许可协议。
The MIT license covers SnipCast source code. Before distributing a bundled executable, review the licenses and source distribution requirements for the included FFmpeg build and other dependencies.
