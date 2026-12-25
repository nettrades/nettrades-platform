# FILE: src/core/tools/ros2_tools.py
"""ROS 2 telemetry collection.

This class previously used ``self.env['data.episode']`` and ``fields.Datetime``
(Odoo ORM) from a plain Python class, so every call raised AttributeError /
NameError (BUG-015).  It now takes an injected ``episode_sink`` callable, so it
has no Odoo dependency: pass a function that persists the episode dict
(an Odoo connector call today, a NETTRADES database writer after the
Odoo-decoupling work).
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
