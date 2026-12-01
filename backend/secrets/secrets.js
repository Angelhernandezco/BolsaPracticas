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

export async function resolveDatabaseUrl(env = process.env) {
  if (env.SECRET_ID) return getDatabaseUrl(env)
  if (env.NODE_ENV === 'production')
    throw new Error(
      'Configura SECRET_ID para obtener la base desde Secrets Manager.',
    )
  if (env.DATABASE_URL) return env.DATABASE_URL
  throw new Error('Configura SECRET_ID o DATABASE_URL.')
}
