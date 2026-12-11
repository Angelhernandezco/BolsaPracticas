import { test } from 'node:test'
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { setup, account, login } from './helpers.js'
const name = () => `Carrera ${randomUUID()}`
async function adminContext() {
  const s = setup(),
    admin = s.agent()
  await login(admin, await account('admin'))
  return { ...s, admin }
}
test('admin_creates_renames_deactivates_reactivates', async () => {
  const s = await adminContext(),
    original = name()
  const created = await s.admin
    .post('/api/admin/careers')
    .send({ name: original })
    .expect(201)
  const id = created.body.id
  assert.equal(created.body.active, true)
  const renamed = name()
  await s.admin
    .patch(`/api/admin/careers/${id}`)
    .send({ name: renamed })
    .expect(200)
  await s.admin
    .patch(`/api/admin/careers/${id}`)
    .send({ name: renamed })
    .expect(200)
  await s.admin
    .patch(`/api/admin/careers/${id}`)
    .send({ active: false })
    .expect(200)
  assert.ok(
    !(await s.agent().get('/api/catalogs/careers')).body.includes(renamed),
  )
  await s.admin
    .patch(`/api/admin/careers/${id}`)
    .send({ active: true })
    .expect(200)
  assert.ok(
    (await s.agent().get('/api/catalogs/careers')).body.includes(renamed),
  )
})
test('normalized_name_unique_even_inactive', async () => {
  const s = await adminContext(),
    n = name()
  const c = await s.admin
    .post('/api/admin/careers')
    .send({ name: n })
    .expect(201)
  await s.admin
    .patch(`/api/admin/careers/${c.body.id}`)
    .send({ active: false })
    .expect(200)
  await s.admin
    .post('/api/admin/careers')
    .send({ name: `  ${n.toUpperCase()}  ` })
    .expect(409)
  await s.admin
    .patch(`/api/admin/careers/${c.body.id}`)
    .send({ name: '  ' })
    .expect(422)
})
test('concurrent_duplicate_creation_conflicts', async () => {
  const s = await adminContext(),
    n = name()
  const r = await Promise.all([
    s.admin.post('/api/admin/careers').send({ name: n }),
    s.admin.post('/api/admin/careers').send({ name: n.toUpperCase() }),
  ])
  assert.deepEqual(r.map((r) => r.status).sort(), [201, 409])
})
test('non_admin_cannot_manage', async () => {
  const s = setup()
  for (const role of ['student', 'company']) {
    const a = s.agent()
    await login(a, await account(role))
    await a.get('/api/admin/careers').expect(403)
    await a.post('/api/admin/careers').send({ name: name() }).expect(403)
  }
})
