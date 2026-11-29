FROM node:22-alpine

WORKDIR /workspace
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/package.json
RUN npm ci
COPY frontend frontend
RUN chown -R node:node /workspace
USER node
EXPOSE 5173
CMD ["npm", "--workspace", "frontend", "run", "dev", "--", "--host", "0.0.0.0"]
