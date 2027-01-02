# -*- coding: utf-8 -*-
# FILE: src/core/routes/__init__.py
"""Route modules for the LangGraph FastAPI application."""

from .api_description import router as api_description_router
from .application_keys import router as application_keys_router
from .applications import router as applications_router
from .assistants import router as assistants_router
from .audit import router as audit_router
from .backups import router as backups_router
from .connected_changes import router as connected_changes_router
from .connected_tools import router as connected_tools_router
from .connections import router as connections_router
from .conversation_access import router as conversation_access_router
from .conversation_rules import router as conversation_rules_router
from .conversations import router as conversations_router
from .diagnosis import router as diagnosis_router
from .documents import router as documents_router
from .egress import router as egress_router
from .fairness import router as fairness_router
from .files import router as files_router
from .first_page import router as first_page_router
from .groups import router as groups_router
from .health import router as health_router
from .inference import router as inference_router
from .invoke import router as invoke_router
from .jobs import router as jobs_router
from .joining import router as joining_router
from .key_files import router as key_files_router
from .knowledge import router as knowledge_router
from .mail import router as mail_router
from .mcp import router as mcp_router
from .memories import router as memories_router
from .metrics import router as metrics_router
from .model_rules import router as model_rules_router
from .model_store import router as model_store_router
from .my_connections import router as my_connections_router
from .notifications import router as notifications_router
from .people import router as people_router
from .projects import router as projects_router
from .providers import router as providers_router
from .ratings import router as ratings_router
from .reviews import router as reviews_router
from .routing import router as routing_router
from .service_accounts import router as service_accounts_router
from .service_desk import router as service_desk_router
from .settings import router as settings_router
from .sign_in import router as sign_in_router
from .studio import router as studio_router
from .threads import router as threads_router
from .threads import runs_router
from .training import router as training_router
from .updates import router as updates_router
from .usage import router as usage_router
from .wireguard import router as wireguard_router
from .workflows import router as workflows_router
from .working_hours import router as working_hours_router
from .workspaces import router as workspaces_router

__all__ = [
    "api_description_router",
    "application_keys_router",
    "applications_router",
    "first_page_router",
    "groups_router",
    "health_router",
    "metrics_router",
    "invoke_router",
    "studio_router",
    "workflows_router",
    "threads_router",
    "runs_router",
    "assistants_router",
    "wireguard_router",
    "inference_router",
    "my_connections_router",
    "notifications_router",
    "routing_router",
    "memories_router",
    "model_rules_router",
    "key_files_router",
    "jobs_router",
    "audit_router",
    "backups_router",
    "model_store_router",
    "service_desk_router",
    "connected_changes_router",
    "connected_tools_router",
    "connections_router",
    "mail_router",
    "joining_router",
    "providers_router",
    "conversation_access_router",
    "conversation_rules_router",
    "conversations_router",
    "diagnosis_router",
    "documents_router",
    "fairness_router",
    "files_router",
    "reviews_router",
    "knowledge_router",
    "people_router",
    "projects_router",
    "ratings_router",
    "settings_router",
    "sign_in_router",
    "service_accounts_router",
    "training_router",
    "updates_router",
    "usage_router",
    "working_hours_router",
    "workspaces_router",
]
