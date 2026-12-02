# frontend image, in two stages:
#   1. "build": Node installs packages and runs `vite build` -> static files in /app/dist
#   2. final:   a tiny nginx image that only serves those files (no Node inside)

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci                       # exact versions from package-lock.json
COPY . .
# Vite bakes VITE_* values into the JavaScript at BUILD time. It's the URL the BROWSER
# uses to reach the API, so it's the host's address (localhost:8001), not "subscription-service".
ARG VITE_API_URL=http://localhost:8001
ENV VITE_API_URL=$VITE_API_URL
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
