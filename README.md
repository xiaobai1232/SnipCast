<p align="center"><img src="assets/logo.png" width="76" alt="SnipCast"></p>
<h1 align="center">SnipCast</h1>
<p align="center">Windows 截图、贴图与录屏工具 · Capture, pin and record on Windows</p>

<p align="center">
  <a href="https://github.com/xiaobai1232/SnipCast/releases/latest/download/SnipCast.exe"><strong>下载 Windows x64 版 · Download SnipCast.exe</strong></a>
  · <a href="https://github.com/xiaobai1232/SnipCast/releases">版本记录</a>
  · <a href="#english">English</a>
</p>

SnipCast 在 Windows 系统托盘中运行。按 **F1** 截取并标注局部画面，按 **Shift + F1** 将网页、目录树或表格拼成长图。

## 下载与启动

1. 在 Windows 10 / 11 x64 上下载 [SnipCast.exe](https://github.com/xiaobai1232/SnipCast/releases/latest/download/SnipCast.exe)，放到固定目录后双击运行，无需另装 Python 或 FFmpeg。
2. **启动时不弹出窗口。** 在任务栏右侧的系统托盘中点击 SnipCast 图标打开主面板。找不到图标时，展开隐藏的托盘图标。
3. 如需登录 Windows 后自动运行，在主面板或托盘右键菜单开启「开机自启」。默认关闭，仅对当前用户生效。

关闭面板会隐藏到托盘。升级前，请先结束录屏，从托盘菜单选择「完全退出」，再替换原来的 EXE。若移动了程序位置，请重新关闭并开启自启开关。

<p align="center"><img src="assets/panel.png" width="472" alt="SnipCast 主面板 / Main panel"></p>

## 快捷键与操作

| 快捷键 | 功能 |
| --- | --- |
| **F1** | 截图。单击选择窗口或拖动框选，支持矩形、椭圆、箭头、画笔、荧光笔、马赛克和文字标注 |
| **Shift + F1** | 框选区域，开始滚动截图 |
| **F3** | 将剪贴板图片或文字置顶；截图编辑时可将选区原位贴图 |
| **F9** | 框选录屏，再按一次停止 |
| C | 框选前悬停放大取色，复制 HEX 色值 |
| Ctrl + C / Ctrl + S | 复制或保存截图、长图 |
| Ctrl + Z | 撤销最近一次标注 |

- **文字**：选中文字工具，直接在画面上点击输入。Enter 确认，Shift + Enter 换行，Esc 取消本次输入。
- **贴图**：拖动移动，滚轮缩放图片，右键调整透明度，双击或按 Esc 关闭。
- **录屏**：支持区域或全屏录制、30 / 60 FPS、MP4（H.264）或 GIF，可选录制鼠标指针和显示录制边框。暂不录制音频。默认保存到用户目录下的 `Videos\ScreenRecordings`，可在主面板修改。

快捷键被其他程序占用时，可从主面板或托盘菜单启动相应功能。

## 滚动截图

1. 按 **Shift + F1** 框选内容区，尽量避开固定工具栏、滚动条和动画。Excel 中可保留行号，方便区分相似行。
2. 将鼠标放回选区，手动向下滚动，每次保留至少半屏重叠。浮条上的像素高度增加，表示已接入新内容。
3. 如果提示未找到重叠内容，逐格向上滚动，直到重新接上或提示已截过此处，再向下滚动。大片空白或重复内容可能影响匹配。
4. 点击「完成」预览接缝。可以切换「查看全图」和「适合宽度」，漏截时点「继续截图」，确认后复制或保存 PNG。

长图只向下拼接。预览按需分块加载；复制和保存会合成完整图片，需要更多可用内存。单张长图的像素上限按已安装内存自动选择。

| 已安装内存 / Installed RAM | 像素上限 / Pixel limit | 宽 1920 px 时的最大高度 |
| --- | ---: | ---: |
| 低于 8 GB 或检测失败 | 32,000,000 | 16,666 px |
| 8 GB 至不足 16 GB | 50,000,000 | 26,041 px |
| 16 GB 至不足 32 GB | 100,000,000 | 52,083 px |
| 32 GB 至不足 64 GB | 200,000,000 | 104,166 px |
| 64 GB 及以上 | 300,000,000 | 156,250 px |

## English

[Download SnipCast.exe for Windows 10/11 x64](https://github.com/xiaobai1232/SnipCast/releases/latest/download/SnipCast.exe). The standalone executable includes FFmpeg and has a Chinese interface. **SnipCast starts in the system tray.** Click its icon to open the panel. Enable 开机自启 to start at sign-in. Closing the panel keeps the app running. Choose 完全退出 from the tray before replacing the executable.

| Shortcut | Action |
| --- | --- |
| F1 | Capture a window or region, annotate, pixelate or add inline text |
| Shift + F1 | Capture a scrolling region |
| F3 | Pin a clipboard image or text on top |
| F9 | Start or stop a region recording |

For scrolling capture, scroll down manually with at least half a screen of overlap. If the height stops increasing, scroll up one notch at a time until matching resumes. Select 完成 to preview, 继续截图 to resume, or Ctrl+C / Ctrl+S to copy or save. Preview tiles load on demand. Exporting assembles the full image in memory. The table above lists pixel limits by installed RAM.

The panel also supports full-screen recording. Choose 30 or 60 FPS and H.264 MP4 or GIF. Audio recording is not supported.

## 从源码运行 / Run from source

Windows 10 / 11 x64 · Python 3.11 · Tk · Microsoft YaHei

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\SnipCast.bat
```

## 打包 / Build

在 Windows 项目目录运行 `build.bat`，生成 `dist\SnipCast.exe`。脚本优先使用项目的虚拟环境。
Run `build.bat` on Windows to build a standalone executable. The GitHub Actions workflow builds a downloadable artifact on manual runs and version tags such as `v1.0.0`.

## 许可 / License

SnipCast 源码采用 [MIT](LICENSE) 协议。第三方组件遵循各自的许可协议。
The MIT license covers SnipCast source code. Before distributing a bundled executable, review the licenses and source distribution requirements for the included FFmpeg build and other dependencies.
