# dlcvcam-demo

DLCV.AI 智能相机上位机 Demo 与 `dlcvcam` Python API 封装，用于在电脑端发现局域网内的智能相机、查看 MJPEG 实时画面、订阅 WebSocket 推理结果并在程序里调用相机 HTTP 接口。

完整使用说明见 [智能相机上位机 Demo 文档](https://docs.dlcv.com.cn/smart-camera/dlcvcam-demo)，Python API 与 HTTP 接口详情见 [docs/dlcvcam_api.md](docs/dlcvcam_api.md)。

## 目录结构

```text
dlcvcam-demo/
├── dlcvcam/                 # Python API 封装包
│   ├── __init__.py          # 统一入口与数据模型导出
│   ├── auth.py              # 登录、登出与 Token 管理
│   ├── camera.py            # 相机状态、参数与手动触发拍照
│   ├── client.py            # DlcvCamClient 主客户端
│   ├── discovery.py         # 本地 GVCP 广播与后端代理发现
│   ├── models.py            # 响应数据模型
│   ├── preview.py           # 预览配置、单帧与 MJPEG 流读取
│   ├── results.py           # 推理结果解析工具
│   └── ws.py                # WebSocket 状态与结果订阅
├── docs/
│   └── dlcvcam_api.md       # dlcvcam Python API 与 HTTP 接口文档
├── demo.py                  # 基于 dlcvcam 包的 Qt 界面 Demo
├── main.py                  # 原生 requests / websockets Qt 界面 Demo
├── main_cli.py              # 命令行预览与结果图保存工具
├── gvcp_discovery.py        # GVCP 局域网发现实现
├── gvcp_protocol.py         # GVCP 协议常量与报文编解码
├── preview_utils.py         # 检测框与判定文字绘制工具
├── requirements.txt         # Python 依赖列表
└── start.bat                # Windows 快捷启动脚本
```

## 安装与运行

在仓库根目录安装依赖：

```powershell
python -m pip install -r requirements.txt
```

支持以下运行入口：

- `python main.py`（Windows 可直接运行 `start.bat`）：启动 Qt 界面上位机，扫描并连接相机，实时显示画面、检测框与 OK/NG 判定。
- `python demo.py`：使用 `dlcvcam` 包实现的 Qt 界面 Demo，交互与 `main.py` 一致。
- `python main_cli.py --help`：命令行模式，支持保存标注结果图（`--output`）或通过 `--show` 打开预览窗口。

命令行保存标注图示例：

```powershell
python main_cli.py `
  --url "ws://<相机IP>:8000/ws" `
  --username "admin" `
  --password "<设备密码>" `
  --duration 5 `
  --output "annotated_preview.jpg"
```

## 在 Python 代码中调用

```python
import getpass
from pathlib import Path

from dlcvcam import DlcvCamClient

client = DlcvCamClient(input("CamOS 地址：").rstrip("/"))
client.login(input("管理员账号："), getpass.getpass("管理员密码："))

status = client.get_system_status()
print("CamOS 版本：", status.app_version)

frame = client.preview.get_frame()
Path("frame.jpg").write_bytes(frame.data)
print("图片帧号：", frame.frame_tag)

result = client.camera.capture()
if not result.ok:
    raise RuntimeError("相机未取得可用图像，请检查采集状态")
if not result.inference_ok:
    raise RuntimeError(result.inference_error or "未取得推理结果，请检查流程是否启用")

print("判定：", result.okng, "耗时(ms)：", result.elapsed_ms)
print("检测框：", result.boxes)
print("相机端保存成功：", result.storage.saved)
```
