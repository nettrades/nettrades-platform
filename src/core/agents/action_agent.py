# -*- coding: utf-8 -*-
# =============================================================================
# Action Agent - translates natural language into robotic actions.
# FILE: src/core/agents/action_agent.py
# =============================================================================
# This agent is a LangGraph sub-graph.  It receives a command (e.g.
# "move the arm to position X"), calls a Vision-Language-Action model
# to generate a robot trajectory, and dispatches it via ROS 2 or an
# MCP-Robotics bridge.
#
# REQUIREMENTS:
#   1. The administrator must enable "Robotics Integration" in the
#      GPU Admin -> Multi-Modal & Edge Settings screen.
#   2. A VLA model must be deployed in GPUStack/vLLM.
#   3. The ROS2 master URI must be reachable from the LangGraph container.
#
# FUTURE ENHANCEMENT: Support for multi-step task planning, feedback
# loops, and real-time sensor fusion.
#
# UPDATES (2026-12-25):
#   - Questions to a model go through the AI Router (placement.ask), so the
#     administrator's rule for the models and the operational mode hold.
# =============================================================================
import json
import logging

from langgraph.graph import END, START, StateGraph

import placement

_logger = logging.getLogger(__name__)


class ActionState(dict):
    pass


def create_action_agent(vla_model_name: str = None):
    """
    Build and return a compiled Action agent.

    Args:
        vla_model_name: the name of a model for robot actions. If provided,
            this agent asks for it by name, as far as the administrator's
            rule for the models allows it.
    """

    async def plan_action(state: ActionState):
        try:
            user_msg = state.get("messages", [{}])[-1].get("content", "")
            prompt = (
                f"You are a robot control system. The user says: '{user_msg}'.\n"
                f"Generate a JSON action plan with keys 'action' (string), "
                f"'parameters' (object), and 'reasoning' (string).\n"
                f"Supported actions: move_arm, navigate, grasp, release, speak.\n"
            )
            asking = {**state, "model": vla_model_name} if vla_model_name else state
            reply = await placement.ask(asking, prompt, {"temperature": 0.0})
            plan = json.loads(reply)
            state["action_plan"] = plan
        except placement.NoPlacement:
            raise  # answered with 503, the reason and the time to try again
        except Exception as e:
            _logger.error("Action planning failed: %s", e)
            state["action_plan"] = {
                "action": "error",
                "parameters": {},
                "reasoning": "the plan could not be made",  # why is in the log
            }
        return state

    async def dispatch(state: ActionState):
        plan = state.get("action_plan", {})
        if plan.get("action") == "error":
            state["dispatch_status"] = "failed"
            return state
        _logger.info("Robot action plan: %s", json.dumps(plan))
        state["dispatch_status"] = "planned"
        return state

    workflow = StateGraph(ActionState)
    workflow.add_node("plan_action", plan_action)
    workflow.add_node("dispatch", dispatch)
    workflow.add_edge(START, "plan_action")
    workflow.add_edge("plan_action", "dispatch")
    workflow.add_edge("dispatch", END)
    return workflow.compile()
