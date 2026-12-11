import { test } from 'node:test'
import assert from 'node:assert/strict'
import { matriculaSchema, phoneSchema, rfcSchema } from '../src/lib/registration-validation.js'

test('valida el formato de telefono, matricula y RFC', () => {
  assert.equal(phoneSchema.parse(' 6681234567 '), '6681234567')
  assert.equal(phoneSchema.safeParse('668-123-4567').success, false)
  assert.equal(matriculaSchema.parse('2023001842'), '2023001842')
  assert.equal(matriculaSchema.safeParse('ABC123').success, false)
  assert.equal(rfcSchema.parse('ndi210315ab1'), 'NDI210315AB1')
  assert.equal(rfcSchema.safeParse('NDI210230AB1').success, false)
})
