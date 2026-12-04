FROM nodered/node-red:5.0.9-24

COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund --cache /tmp/npm-cache \
    && rm -rf /tmp/npm-cache

ENV FLOWS=/flows/flows.json

USER node-red
