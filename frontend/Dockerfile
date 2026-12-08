FROM node:20-alpine

WORKDIR /app

# Milestone 1 placeholder HTTP server; replaced by full Next.js App Router app in Milestone 4.
EXPOSE 3000

CMD ["node", "-e", "const http = require('http'); http.createServer((_, res) => { res.writeHead(200, {'Content-Type': 'application/json'}); res.end(JSON.stringify({ service: 'kulfi-web', status: 'placeholder-ready-for-milestone-4' })); }).listen(3000, '0.0.0.0', () => console.log('Web placeholder listening on 3000'));"]
