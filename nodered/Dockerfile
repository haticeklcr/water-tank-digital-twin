FROM nodered/node-red:5.0.9-24

COPY --chown=node-red:root package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund --cache /tmp/npm-cache \
    && rm -rf /tmp/npm-cache

ENV FLOWS=/flows/flows.json
