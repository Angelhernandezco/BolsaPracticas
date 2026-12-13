import {
  SecretsManagerClient,
  GetSecretValueCommand,
} from '@aws-sdk/client-secrets-manager'

export async function getDatabaseUrl(env = process.env) {
  const { AWS_REGION, SECRET_ID } = env

  if (!AWS_REGION || !SECRET_ID) {
    throw new Error(
      'Configura AWS_REGION y SECRET_ID en las variables de entorno.',
    )
  }

  const client = new SecretsManagerClient({ region: AWS_REGION })
  const response = await client.send(
    new GetSecretValueCommand({
      SecretId: SECRET_ID,
    }),
  )

  const secret = JSON.parse(response.SecretString)

  const user = encodeURIComponent(secret.username)
  const password = encodeURIComponent(secret.password)

  const database = encodeURIComponent(secret.dbname || 'bd_bolsa_practicas')

  return `postgresql://${user}:${password}@${secret.host}:${secret.port || 5432}/${database}?sslmode=require`
}

export async function getJsonSecret(secretId, env = process.env) {
  if (!env.AWS_REGION || !secretId)
    throw new Error('Configura AWS_REGION y el identificador del secreto.')
  const client = new SecretsManagerClient({ region: env.AWS_REGION })
  const response = await client.send(new GetSecretValueCommand({ SecretId: secretId }))
  return JSON.parse(response.SecretString)
}

export async function resolveRuntimeSecrets(env = process.env) {
  if (env.NODE_ENV !== 'production') return env
  const jwtId = env.SECRET_JWT_ID || env.JWT_SECRET_ID
  if (!env.SECRET_ID || !env.SECRET_EMAIL_ID || !jwtId)
    throw new Error('En producción configura SECRET_ID, SECRET_EMAIL_ID y SECRET_JWT_ID.')
  const [db, email, jwt] = await Promise.all([
    getJsonSecret(env.SECRET_ID, env),
    getJsonSecret(env.SECRET_EMAIL_ID, env),
    getJsonSecret(jwtId, env),
  ])
  const jwtSecret = typeof jwt === 'string' ? jwt : jwt.jwtSecret || jwt.JWT_SECRET || jwt.secret
  if (!jwtSecret) throw new Error('El secreto JWT debe ser una cadena o contener jwtSecret.')
  return {
    ...env,
    DATABASE_URL: `postgresql://${encodeURIComponent(db.username)}:${encodeURIComponent(db.password)}@${db.host}:${db.port || 5432}/${encodeURIComponent(db.dbname || 'bd_bolsa_practicas')}?sslmode=require`,
    JWT_SECRET: jwtSecret,
    EMAIL_HOST: email.host || email.EMAIL_HOST || email.EMAIL_SERVER_HOST,
    EMAIL_PORT: String(email.port || email.EMAIL_PORT || email.EMAIL_SERVER_PORT || 465),
    EMAIL_USER: email.user || email.username || email.EMAIL_USER || email.EMAIL_SERVER_USER,
    EMAIL_PASSWORD: email.password || email.EMAIL_PASSWORD || email.EMAIL_SERVER_PASSWORD,
  }
}

export async function resolveDatabaseUrl(env = process.env) {
  if (env.SECRET_ID) return getDatabaseUrl(env)
  if (env.NODE_ENV === 'production')
    throw new Error(
      'Configura SECRET_ID para obtener la base desde Secrets Manager.',
    )
  if (env.DATABASE_URL) return env.DATABASE_URL
  throw new Error('Configura SECRET_ID o DATABASE_URL.')
}
