# FILE: deploy/docker/nettrades-ui/Dockerfile

FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements and install
COPY src/core/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the UI code
COPY deploy/docker/nettrades-ui/app/ ./app/
COPY deploy/docker/nettrades-ui/templates/ ./templates/
COPY deploy/docker/nettrades-ui/static/ ./static/
# Shared with the Launcher: how a page is built, answers with their formatting,
# the three buttons of the operational mode, which model answers, the experts,
# and the other settings
COPY launcher/dom.js ./static/
COPY launcher/markdown.js ./static/
COPY launcher/formulas.js ./static/
COPY launcher/formulas.css ./static/
COPY launcher/temml.js ./static/
COPY launcher/stix-two-math.woff2 ./static/stix-two-math.woff2
# The licences of temml.js and of the font go with them
COPY launcher/licences/temml.txt launcher/licences/stix-two-math.txt ./licences/
COPY launcher/confirm-person.js ./static/
COPY launcher/confirm-person.css ./static/
COPY launcher/mode-switch.js ./static/
COPY launcher/mode-switch.css ./static/
COPY launcher/model-rule.js ./static/
COPY launcher/model-rule.css ./static/
COPY launcher/settings-list.js ./static/
COPY launcher/settings-list.css ./static/
COPY launcher/first-page.js ./static/
COPY launcher/first-page.css ./static/
COPY launcher/people-admin.js ./static/
COPY launcher/people-admin.css ./static/
COPY launcher/groups-admin.js ./static/
COPY launcher/workspaces-admin.js ./static/
COPY launcher/workspaces-admin.css ./static/
COPY launcher/keys-admin.js ./static/
COPY launcher/keys-admin.css ./static/
COPY launcher/hours-admin.js ./static/
COPY launcher/hours-admin.css ./static/
COPY launcher/fairness-admin.js ./static/
COPY launcher/fairness-admin.css ./static/
COPY launcher/connections-admin.js ./static/
COPY launcher/connections-admin.css ./static/
COPY launcher/my-changes.js ./static/
COPY launcher/mail-admin.js ./static/
COPY launcher/providers-admin.js ./static/
COPY launcher/cluster-admin.js ./static/
COPY launcher/models-admin.js ./static/
COPY launcher/speech-admin.js ./static/
COPY launcher/explain.js ./static/
COPY launcher/training-admin.js ./static/
COPY launcher/workflow-outline.js ./static/
COPY launcher/workflow-canvas.js ./static/
COPY launcher/workflow-step.js ./static/
COPY launcher/workflow-editor.js ./static/
COPY launcher/workflow-run.js ./static/
COPY launcher/workflows-admin.js ./static/
COPY launcher/workflow-canvas.css ./static/
COPY launcher/workflows-admin.css ./static/
COPY launcher/services-admin.js ./static/
COPY launcher/diagnosis-admin.js ./static/
COPY launcher/support-file-admin.js ./static/
COPY launcher/wireguard-admin.js ./static/
COPY launcher/backups-admin.js ./static/
COPY launcher/conversations-admin.js ./static/
COPY launcher/conversations-admin.css ./static/
COPY launcher/conversations-access.js ./static/
COPY launcher/nodes-admin.js ./static/
COPY launcher/nodes-admin.css ./static/
COPY launcher/model-catalog.json ./static/
COPY launcher/updates-admin.js ./static/
COPY launcher/updates-admin.css ./static/
COPY launcher/egress-view.js ./static/
COPY launcher/usage-view.js ./static/
COPY launcher/usage-view.css ./static/
COPY launcher/experts-admin.js ./static/
COPY launcher/experts-admin.css ./static/

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]