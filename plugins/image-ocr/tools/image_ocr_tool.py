#!/usr/bin/env python3
"""image_ocr_tool.py — 本地离线图片 OCR tool（RapidOCR 驱动）

输入本地图片绝对路径，输出识别文字 + 文字块坐标（版面信息）。
全程不联网、不上传，适合涉密 / 敏感资料。

依赖：rapidocr-onnxruntime, pillow, numpy
"""
import os

from openjiuwen.core.foundation.tool import Tool, ToolCard

# 可丢弃缓存：RapidOCR 引擎单例（模型加载耗时，进程内复用）
_ENGINE = None


def _get_engine():
    global _ENGINE
    if _ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _ENGINE = RapidOCR()
    return _ENGINE


class ImageOcr(Tool):
    """对本地图片做纯本地离线 OCR，输出文字与文字块坐标。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="image_ocr",
                name="image_ocr",
                description=(
                    "对本地图片做纯本地离线 OCR（RapidOCR），提取文字与文字块坐标（版面信息）。"
                    "输入图片本地绝对路径，输出识别文字、坐标框与置信度。不联网、不上传。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "image_path": {
                            "type": "string",
                            "description": "本地图片绝对路径（支持 png/jpg/jpeg/bmp/tif/webp）",
                        },
                        "include_boxes": {
                            "type": "boolean",
                            "description": "是否返回文字块坐标（版面信息），默认 true",
                        },
                    },
                    "required": ["image_path"],
                },
            )
        )

    async def invoke(self, inputs, **kwargs):
        if not isinstance(inputs, dict):
            return {"success": False, "error": "入参必须是 JSON 对象"}

        image_path = inputs.get("image_path")
        include_boxes = inputs.get("include_boxes", True)

        if not image_path or not isinstance(image_path, str):
            return {"success": False, "error": "参数 image_path 必填且为字符串"}
        if not os.path.isfile(image_path):
            return {"success": False, "error": f"图片路径不存在: {image_path}"}

        try:
            from PIL import Image
            import numpy as np
        except ImportError as exc:
            return {
                "success": False,
                "error": f"缺少图像依赖 {getattr(exc, 'name', exc)}，请 pip install pillow numpy",
            }

        try:
            engine = _get_engine()
        except ImportError as exc:
            return {
                "success": False,
                "error": "缺少 rapidocr-onnxruntime，请 pip install rapidocr-onnxruntime",
            }
        except Exception as exc:  # noqa: BLE001 - fail-open，返回错误而非裸抛
            return {"success": False, "error": f"RapidOCR 引擎初始化失败: {exc}"}

        try:
            img = Image.open(image_path).convert("RGB")
            arr = np.asarray(img)
            result, _ = engine(arr)
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "error": f"OCR 识别失败: {exc}"}

        if not result:
            return {
                "success": True,
                "text": "",
                "blocks": [],
                "block_count": 0,
                "message": "未识别到文字",
                "image_path": image_path,
            }

        lines = []
        blocks = []
        for box, text, score in result:
            lines.append(text)
            if include_boxes:
                blocks.append(
                    {
                        "text": text,
                        "confidence": round(float(score), 4),
                        "box": [
                            [round(float(p[0]), 1), round(float(p[1]), 1)]
                            for p in box
                        ],
                    }
                )

        return {
            "success": True,
            "text": "\n".join(lines),
            "blocks": blocks,
            "block_count": len(blocks),
            "image_path": image_path,
        }

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
