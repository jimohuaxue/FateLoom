FROM node:22-bookworm AS node

FROM python:3.11-bookworm

# 复用官方 Node 22，满足 Vite 7 对 Node >=20.19 的要求
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/bin/npm /usr/local/bin/npm
COPY --from=node /usr/local/bin/npx /usr/local/bin/npx
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules

# 从 uv 官方镜像复制 uv
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /uvx /bin/

WORKDIR /app

# 先复制依赖描述文件以利用缓存
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/package-lock.json ./frontend/
COPY backend/pyproject.toml backend/uv.lock ./backend/

# 安装依赖（Node + Python）
RUN npm ci \
  && npm ci --prefix frontend \
  && cd backend && uv sync --frozen \
  && . .venv/bin/activate && pip install --no-cache-dir psycopg2-binary

# 复制项目源码
COPY . .

EXPOSE 3000 5003

# 同时启动前后端（开发模式）
CMD ["npm", "run", "dev"]
