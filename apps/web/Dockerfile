FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json ./
# The stamp tells the compose command that these packages match the lock file, so the first start does
# not install them again.
RUN npm ci --no-audit --no-fund && sha1sum package-lock.json | cut -d' ' -f1 > node_modules/.lock-hash

COPY . .

EXPOSE 5173

CMD ["npm", "run", "dev"]

