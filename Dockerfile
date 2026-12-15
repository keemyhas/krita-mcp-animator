FROM node:22-alpine

WORKDIR /app

COPY package.json server.mjs setup.mjs ./
COPY skills/krita-mcp-animator/references ./skills/krita-mcp-animator/references

ENV NODE_ENV=production
ENV KRITA_BRIDGE_URL=http://host.docker.internal:5678

USER node

ENTRYPOINT ["node", "/app/server.mjs"]
