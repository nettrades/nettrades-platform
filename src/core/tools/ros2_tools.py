# FILE: src/core/tools/ros2_tools.py
"""ROS 2 telemetry collection.

It takes an injected ``episode_sink`` callable: pass a function that persists
the episode dict, such as one that writes it to a NETTRADES database.
"""

import json
from datetime import datetime, timezone
from typing import Any, Callable, Dict


class ROS2Tools:
    def __init__(self, episode_sink: Callable[[Dict[str, Any]], Any]):
        self._sink = episode_sink

    def collect_robot_data(self, topic: str, data: Dict[str, Any]):
        """Collect data from ROS 2 topics for self-improvement.

        For robotics this records success/failure of actions, sensor data for
        edge cases and performance metrics (latency, accuracy).
        """
        success = data.get("success", 0.0)
        return self._sink(
            {
                "source": "ros2",
                "input_text": json.dumps(data),
                "output_text": f"Action on {topic}",
                "quality_score": (
                    float(success) if isinstance(success, (int, float)) else 0.0
                ),
                "is_qualified": bool(success),
                "context_data": {
                    "topic": topic,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            }
        )
