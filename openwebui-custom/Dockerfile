ARG OPENWEBUI_COMMIT=01f4282f1ffe0d6212f58d3afbeae21fffd0c4be
ARG OPENWEBUI_IMAGE=ghcr.io/open-webui/open-webui@sha256:6a773e5c3a246b65cbe74ce942b294292c0e5f81c138f703d111bc162f7d7c3d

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
ENV APP_BUILD_HASH=ctc-arch-${OPENWEBUI_COMMIT}
ENV NODE_OPTIONS=--max-old-space-size=4096
RUN npm run build

FROM ${OPENWEBUI_IMAGE}

COPY --from=frontend /source/build /app/build
