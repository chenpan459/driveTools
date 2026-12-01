# 编码卡视频节点

Windows 工具。按板卡类型 SSH 登录编码卡，查看视频节点状态，并可抓一帧转成图片。

支持的板卡：

- rk3588-cpc2602-mvp
- rk3588-cpc2603-hg
- CCE01V2（RK3576）

源码运行：双击 `编码卡视频节点.bat`，或执行 `python3 src/vnode_app.py`。

打包：在 Windows 上双击 `build_windows.bat`，生成 `release\编码卡视频节点.exe`。

不连板卡的自检：`python3 src/vnode_app.py --check`。

设计说明在 `docs/编码卡视频节点状态工具设计.md`。
