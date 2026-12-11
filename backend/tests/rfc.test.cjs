const test = require('node:test');
const assert = require('node:assert');

function rfcValido(rfc) {
return /^[A-ZÑ&]{3}\d{6}[A-Z0-9]{3}$/.test(rfc);
}
test('acepta un RFC con formato correcto', () => {
assert.strictEqual(rfcValido('ABC010203XY1'), true);
});
test('rechaza un RFC con formato incorrecto', () => {
assert.strictEqual(rfcValido('123'), false);
});