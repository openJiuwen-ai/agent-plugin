# 图片 OCR（image-ocr）

纯本地离线图片 OCR 插件：从图片提取文字与文字块坐标（版面/布局信息），数据不出本机、不联网、不上传。

## 用途

- 把扫描件、截图、照片里的文字提取出来。
- 附带每个文字块的坐标框（`blocks`），可用于版面分析、表格重建等下游处理。

## 能力

- **image_ocr tool**：输入图片本地绝对路径，输出识别文字 + 文字块坐标 + 置信度。
- 基于 **RapidOCR**（rapidocr-onnxruntime，ONNX 纯 CPU），全程离线。

## 安装

1. 环境准备：安装依赖
   ```bash
   pip install rapidocr-onnxruntime pillow numpy
   ```
   （`rapidocr-onnxruntime` 自带 ONNX 模型，首次实例化加载本地模型，不联网。）

2. 在 JiuwenSwarm 扩展中心安装并启用本插件，对话输入区勾选插件 chip。

## Tool 用法

### image_ocr

**入参**（JSON）：

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `image_path` | string | 是 | 本地图片绝对路径（支持 png/jpg/jpeg/bmp/tif/webp） |
| `include_boxes` | boolean | 否 | 是否返回文字块坐标（版面信息），默认 `true` |

**返回**：

```json
{
  "success": true,
  "text": "识别出的全部文字（按行）",
  "blocks": [
    { "text": "文字块", "confidence": 0.99, "box": [[x1,y1],[x2,y2],[x3,y3],[x4,y4]] }
  ],
  "block_count": 3,
  "image_path": "/abs/path/to/image.png"
}
```

失败时返回 `{"success": false, "error": "原因"}`（fail-open，不抛裸异常）。

## 注意事项

- 手写体、倾斜严重、模糊图片识别率有限；关键数字与签名请人工核对。
- 本插件只做文字提取，不判读内容安全。
