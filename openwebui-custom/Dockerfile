ARG OPENWEBUI_COMMIT=01f4282f1ffe0d6212f58d3afbeae21fffd0c4be
ARG OPENWEBUI_IMAGE=ghcr.io/open-webui/open-webui@sha256:6a773e5c3a246b65cbe74ce942b294292c0e5f81c138f703d111bc162f7d7c3d

FROM ${OPENWEBUI_IMAGE} AS upstream

FROM node:22-alpine3.20@sha256:2289fb1fba0f4633b08ec47b94a89c7e20b829fc5679f9b7b298eaa2f1ed8b7e AS frontend

ARG OPENWEBUI_COMMIT
WORKDIR /source

RUN apk add --no-cache git \
    && wget -T 60 -t 10 -O /tmp/openwebui.tar.gz \
       "https://codeload.github.com/open-webui/open-webui/tar.gz/${OPENWEBUI_COMMIT}" \
    && tar -xzf /tmp/openwebui.tar.gz --strip-components=1 \
    && rm /tmp/openwebui.tar.gz

COPY patches/admin-dashboard-nav.patch /tmp/admin-dashboard-nav.patch
RUN git apply --check /tmp/admin-dashboard-nav.patch \
    && git apply /tmp/admin-dashboard-nav.patch

RUN npm ci --force

# Reuse the Pyodide bundle from the same pinned upstream image instead of
# downloading it again from a public CDN during every clean custom build.
COPY --from=upstream /app/build/pyodide /source/static/pyodide

COPY patches/ctc-branding.patch /tmp/ctc-branding.patch
RUN git apply --recount --check /tmp/ctc-branding.patch \
    && git apply --recount /tmp/ctc-branding.patch

COPY patches/ctc-employee-experience.patch /tmp/ctc-employee-experience.patch
RUN git apply --recount --check /tmp/ctc-employee-experience.patch \
    && git apply --recount /tmp/ctc-employee-experience.patch

COPY patches/collaboration-nav.patch /tmp/collaboration-nav.patch
RUN git apply --recount --check /tmp/collaboration-nav.patch \
    && git apply --recount /tmp/collaboration-nav.patch
COPY frontend/src/lib/apis/collaboration /source/src/lib/apis/collaboration
COPY frontend/src/lib/apis/videos /source/src/lib/apis/videos
COPY ["frontend/src/routes/collaboration", "/source/src/routes/(app)/collaboration/"]
COPY ["frontend/src/routes/videos", "/source/src/routes/(app)/videos/"]

# Restrict the Controls panel (advanced LLM parameters) to administrators.
# Upstream components are kept intact; only the visibility conditions change.
COPY patches/ctc-admin-only-controls.patch /tmp/ctc-admin-only-controls.patch
RUN git apply --recount --check /tmp/ctc-admin-only-controls.patch \
    && git apply --recount /tmp/ctc-admin-only-controls.patch

# Keep the already-customized pinned source as an inspectable patch base.
FROM frontend AS attributed-frontend

# Preserve and render the AI Router's safe final-model display metadata.
COPY patches/ctc-model-attribution.patch /tmp/ctc-model-attribution.patch
RUN git apply --recount --check /tmp/ctc-model-attribution.patch \
    && git apply --recount /tmp/ctc-model-attribution.patch

# Auto-dispatch explicit image requests through Open WebUI's native image
# storage/rendering path after authenticated modality detection by AI Router.
COPY patches/ctc-image-generation.patch /tmp/ctc-image-generation.patch
RUN git apply --recount --check /tmp/ctc-image-generation.patch \
    && git apply --recount /tmp/ctc-image-generation.patch

# CTC-ARCH artifact generation (Word / Excel / PowerPoint). The dispatch logic
# lives in a CTC-owned module copied next to upstream utils; the patch only adds
# the hook after the image dispatch in process_chat_payload.
COPY backend/open_webui/utils/ctc_artifacts.py /source/backend/open_webui/utils/ctc_artifacts.py
COPY backend/open_webui/utils/ctc_images.py /source/backend/open_webui/utils/ctc_images.py
COPY backend/open_webui/utils/ctc_continuity.py /source/backend/open_webui/utils/ctc_continuity.py
COPY patches/ctc-artifact-generation.patch /tmp/ctc-artifact-generation.patch
RUN git apply --recount --check /tmp/ctc-artifact-generation.patch \
    && git apply --recount /tmp/ctc-artifact-generation.patch

# Trusted, non-destructive image editing and execution-derived image metadata.
COPY patches/ctc-image-editing.patch /tmp/ctc-image-editing.patch
RUN git apply --recount --check /tmp/ctc-image-editing.patch \
    && git apply --recount /tmp/ctc-image-editing.patch
COPY patches/ctc-continuity.patch /tmp/ctc-continuity.patch
RUN git apply --recount --check /tmp/ctc-continuity.patch \
    && git apply --recount /tmp/ctc-continuity.patch

# CTC-ARCH premium UI v2 (experiment/premium-ui-v2). The design system, the
# CTC-owned Svelte components and the new Projects / Image studio routes are
# copied in; `ctc-premium-ui-v2.patch` restructures the upstream shell (rail +
# conversations panel + page headers), home, chat metadata, login and admin
# header. It is applied last because its hunks are cut against the tree
# produced by every patch above. Presentation only: no backend contract changes.
COPY frontend/src/ctc-arch.css /source/src/ctc-arch.css
COPY frontend/src/ctc-arch /source/src/ctc-arch
COPY frontend/src/lib/ctc /source/src/lib/ctc
COPY ["frontend/src/routes/projects", "/source/src/routes/(app)/projects/"]
COPY ["frontend/src/routes/images", "/source/src/routes/(app)/images/"]
COPY patches/ctc-premium-ui-v2.patch /tmp/ctc-premium-ui-v2.patch
RUN git apply --recount --check /tmp/ctc-premium-ui-v2.patch \
    && git apply --recount /tmp/ctc-premium-ui-v2.patch

# The branding named context points to ../branding in docker-compose.yml.
# Copy the official source asset byte-for-byte; do not redraw or transform it.
COPY --from=branding /ctc-arch-logo.jpg /source/static/static/ctc-arch-logo.jpg
ENV APP_BUILD_HASH=ctc-arch-${OPENWEBUI_COMMIT}
ENV NODE_OPTIONS=--max-old-space-size=4096
RUN npm run build

FROM upstream

COPY backend-requirements.txt /tmp/ctc-backend-requirements.txt
RUN pip install --no-cache-dir -r /tmp/ctc-backend-requirements.txt \
    && rm /tmp/ctc-backend-requirements.txt

COPY --from=attributed-frontend /source/build /app/build
COPY --from=attributed-frontend /source/backend/open_webui/env.py /app/backend/open_webui/env.py
COPY --from=attributed-frontend /source/backend/open_webui/main.py /app/backend/open_webui/main.py
COPY --from=attributed-frontend /source/backend/open_webui/routers/images.py /app/backend/open_webui/routers/images.py
COPY --from=attributed-frontend /source/backend/open_webui/utils/middleware.py /app/backend/open_webui/utils/middleware.py
COPY --from=attributed-frontend /source/backend/open_webui/utils/ctc_artifacts.py /app/backend/open_webui/utils/ctc_artifacts.py
COPY --from=attributed-frontend /source/backend/open_webui/utils/ctc_images.py /app/backend/open_webui/utils/ctc_images.py
COPY --from=attributed-frontend /source/backend/open_webui/utils/ctc_continuity.py /app/backend/open_webui/utils/ctc_continuity.py
COPY --from=attributed-frontend /source/LICENSE /source/LICENSE_NOTICE /source/LICENSE_HISTORY /app/open-webui-licenses/
COPY --from=branding /ctc-arch-logo.jpg /app/backend/open_webui/static/ctc-arch-logo.jpg
COPY CTC-ARCH-CUSTOMIZATION-NOTICE.md /app/CTC-ARCH-CUSTOMIZATION-NOTICE.md
