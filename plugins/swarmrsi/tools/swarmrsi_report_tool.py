"""Read local experiment evidence with the upstream SwarmRSI reporter."""

import asyncio
from pathlib import Path

from openjiuwen.core.foundation.tool import Tool, ToolCard


class SwarmRSIReportTool(Tool):
    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="swarmrsi_report",
                name="swarmrsi_report",
                description="Compare local SwarmRSI run directories using their recorded evidence.",
                input_params={
                    "type": "object",
                    "properties": {
                        "run_dirs": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "minItems": 1,
                            "uniqueItems": True,
                            "description": "Existing SwarmRSI run directories, one entry per run.",
                        }
                    },
                    "required": ["run_dirs"],
                },
            )
        )

    async def invoke(self, inputs, **kwargs):
        paths = inputs.get("run_dirs") if isinstance(inputs, dict) else getattr(inputs, "run_dirs", None)
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
            return {"success": False, "error": "run_dirs must be a nonempty list of directory paths."}

        try:
            directories = [Path(path).expanduser().resolve(strict=True) for path in paths]
            for directory in directories:
                if not directory.is_dir():
                    return {"success": False, "error": f"Expected a run directory: {directory}"}
            if len(set(directories)) != len(directories):
                return {"success": False, "error": "Each run directory must appear only once."}
            from swarmrsi.run_report import campaign_report

            report = await asyncio.to_thread(campaign_report, directories)
        except ImportError as exc:
            return {"success": False, "error": f"Install SwarmRSI in the JiuwenSwarm Python environment: {exc}"}
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
            return {"success": False, "error": f"Cannot read SwarmRSI run evidence: {exc}"}
        return {"success": True, "report": report}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
