import { spawn } from 'node:child_process'
import { resolveDatabaseUrl } from '../secrets/secrets.js'

const databaseUrl = await resolveDatabaseUrl()
const prisma = spawn('./node_modules/.bin/prisma', ['migrate', 'deploy'], {
  env: { ...process.env, DATABASE_URL: databaseUrl },
  stdio: 'inherit',
})

prisma.on('error', (error) => {
  console.error(error)
  process.exitCode = 1
})

prisma.on('exit', (code, signal) => {
  if (signal) {
    console.error(`Prisma terminó por la señal ${signal}.`)
    process.exitCode = 1
  } else {
    process.exitCode = code ?? 1
  }
})
