import { test } from 'node:test'
import assert from 'node:assert/strict'
import request from 'supertest'
import { Readable } from 'node:stream'
import { setup, account, login, prisma } from './helpers.js'
import { createApp } from '../src/app.js'
import { createStorage } from '../src/services/storage/index.js'

const png = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
)
test('loads_profile_images_only_for_authorized_users', async () => {
  const s = setup()
  const student = s.agent()
  const company = s.agent()
  await login(student, await account())
  await login(company, await account('company'))
  const { body: { photo } } = await student
    .post('/api/profiles/image').attach('file', png, 'foto.png').expect(200)
  const { body: { logo } } = await company
    .post('/api/profiles/image').attach('file', png, 'logo.png').expect(200)
  await student.get(photo).expect('Content-Type', /png/).expect(200)
  await company.get(logo).expect('Content-Type', /png/).expect(200)
  await student.get(logo).expect(200)
  await company.get(photo).expect(403)
})

test('same_profile_image_url_reads_s3_driver_after_configuration', async () => {
  const s = setup(),
    employer = await account('company'),
    agent = s.agent()
  await login(agent, employer)
  const user = (
    await agent
      .post('/api/profiles/image')
      .attach('file', png, 'logo.png')
      .expect(200)
  ).body
  const file = await prisma.storedFile.findUniqueOrThrow({
    where: { id: user.logo.split('/').at(-1) },
  })
  await prisma.storedFile.update({
    where: { id: file.id },
    data: { driver: 's3' },
  })
  const config = {
      ...s.config,
      storageDriver: 's3',
      s3Bucket: 'private-images-test',
      awsRegion: 'us-west-2',
    },
    commands = []
  const storage = createStorage(config, {
    s3Client: {
      async send(command) {
        commands.push(command)
        return { Body: Readable.from([png]) }
      },
    },
  })
  const remote = request.agent(
    createApp({
      prisma,
      config,
      storage,
      mailer: s.mailer,
      clock: () => new Date('2026-10-29T20:00:00Z'),
    }),
  )
  await login(remote, employer)
  const response = await remote
    .get(user.logo)
    .expect('Content-Type', /png/)
    .expect(200)
  assert.deepEqual(response.body, png)
  assert.equal(commands[0].input.Bucket, 'private-images-test')
  assert.equal(commands[0].input.Key, file.key)
})
