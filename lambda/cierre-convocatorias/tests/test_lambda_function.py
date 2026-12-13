"""Pruebas aisladas: no conectan AWS ni PostgreSQL."""
import importlib.util
import io
import json
import logging
import os
from pathlib import Path
import sys
import traceback
import types
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('lambda_function', Path(__file__).resolve().parents[1] / 'lambda_function.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def http(method='GET', **extra):
    return {'requestContext': {'http': {'method': method}}, **extra}


class HandlerTests(unittest.TestCase):
    def test_preview_and_scheduler(self):
        for event, action, count in [({}, 'preview', 0), ({'action': 'preview'}, 'preview', 4), ({'action': 'close'}, 'close', 2)]:
            with self.subTest(event=event), patch.object(m, '_execute', return_value=count) as execute:
                result = m.lambda_handler(event, None)
                execute.assert_called_once_with(action)
                key = 'convocatorias_cerradas' if action == 'close' else 'convocatorias_vencidas'
                self.assertEqual(result, {'status': 'ok', 'action': action, key: count})

    def test_get_ignores_close_everywhere(self):
        event = http(action='close', body=json.dumps({'action': 'close'}), queryStringParameters={'action': 'close'})
        with patch.object(m, '_execute', return_value=4) as execute:
            result = m.lambda_handler(event, None)
        execute.assert_called_once_with('preview')
        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body'])['convocatorias_vencidas'], 4)
        self.assertEqual(result['headers']['Content-Type'], 'application/json; charset=utf-8')

    def test_http_methods_rejected_without_database(self):
        for method in ('POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'):
            with self.subTest(method=method), patch.object(m, '_execute') as execute:
                result = m.lambda_handler(http(method, action='close'), None)
                self.assertEqual(result['statusCode'], 405)
                self.assertEqual(result['headers']['Allow'], 'GET')
                execute.assert_not_called()

    def test_malformed_http_cannot_become_direct_close(self):
        for event in ({'requestContext': None}, {'requestContext': {'http': None}}, {'requestContext': {'http': {}}}, {'requestContext': {'http': {'method': 1}}}, {'httpMethod': 'POST'}, {'version': '2.0'}, {'rawPath': '/'}):
            with self.subTest(event=event), patch.object(m, '_execute') as execute:
                result = m.lambda_handler({**event, 'action': 'close'}, None)
                self.assertEqual(result['statusCode'], 400)
                execute.assert_not_called()

    def test_invalid_direct_events_rejected(self):
        for event in (None, [], 'close', {'action': 'delete'}, {'action': None}, {'action': []}):
            with self.subTest(event=event), patch.object(m, '_execute') as execute:
                with self.assertRaises(ValueError):
                    m.lambda_handler(event, None)
                execute.assert_not_called()

    def test_database_failure_hides_secret_in_response_logs_and_traceback(self):
        marker = 'SYNTHETIC_PASSWORD_MARKER'
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        m.logger.addHandler(handler)
        try:
            with patch.object(m, '_execute', side_effect=RuntimeError(marker)):
                response = m.lambda_handler(http(), None)
                self.assertEqual(response['statusCode'], 503)
                self.assertNotIn(marker, response['body'])
                try:
                    m.lambda_handler({'action': 'close'}, None)
                except RuntimeError:
                    self.assertNotIn(marker, traceback.format_exc())
                else:
                    self.fail('Scheduler debe recibir un error para conservar los reintentos')
            self.assertNotIn(marker, stream.getvalue())
        finally:
            m.logger.removeHandler(handler)


class DatabaseTests(unittest.TestCase):
    def test_preview_and_close_transactions(self):
        for action, amount in [('preview', 0), ('preview', 3), ('close', 0), ('close', 2)]:
            connection = MagicMock()
            cursor = connection.cursor.return_value
            cursor.fetchone.return_value = (amount,)
            with self.subTest(action=action, amount=amount), patch.object(m, '_connect', return_value=connection):
                self.assertEqual(m._execute(action), amount)
                cursor.execute.assert_called_once_with(m.CLOSE_SQL if action == 'close' else m.PREVIEW_SQL)
                self.assertEqual(connection.commit.call_count, int(action == 'close'))
                self.assertEqual(connection.rollback.call_count, int(action == 'preview'))
                cursor.close.assert_called_once()
                connection.close.assert_called_once()

    def test_execute_and_commit_failures_rollback_and_close(self):
        for step in ('execute', 'commit'):
            connection = MagicMock()
            cursor = connection.cursor.return_value
            cursor.fetchone.return_value = (1,)
            target = cursor.execute if step == 'execute' else connection.commit
            target.side_effect = RuntimeError('fallo simulado')
            with self.subTest(step=step), patch.object(m, '_connect', return_value=connection):
                with self.assertRaises(RuntimeError):
                    m._execute('close')
                connection.rollback.assert_called_once()
                cursor.close.assert_called_once()
                connection.close.assert_called_once()

    def test_cursor_creation_failure_closes_connection(self):
        connection = MagicMock()
        connection.cursor.side_effect = RuntimeError('fallo simulado')
        with patch.object(m, '_connect', return_value=connection), self.assertRaises(RuntimeError):
            m._execute('preview')
        connection.close.assert_called_once()

    def test_connection_failure(self):
        with patch.object(m, '_connect', side_effect=OSError('fallo simulado')), self.assertRaises(OSError):
            m._execute('preview')

    def test_sql_targets_expected_schema_and_expiration(self):
        for sql in (m.PREVIEW_SQL, m.CLOSE_SQL):
            self.assertIn('public.convocatoria', sql)
            self.assertIn("estado = 'ABIERTA'", sql)
            self.assertIn('fecha_limite IS NOT NULL', sql)
            self.assertIn("fecha_limite < (CURRENT_TIMESTAMP AT TIME ZONE 'America/Mazatlan')::date", sql)
        self.assertTrue(m.PREVIEW_SQL.startswith('SELECT COUNT(*)'))
        self.assertNotIn('UPDATE', m.PREVIEW_SQL)
        self.assertIn("SET estado = 'CERRADA', fecha_cierre = CURRENT_TIMESTAMP", m.CLOSE_SQL)

    def test_tls_and_environment_configuration(self):
        driver = types.ModuleType('pg8000.dbapi')
        driver.connect = MagicMock()
        package = types.ModuleType('pg8000')
        package.dbapi = driver
        env = {'DB_HOST': 'database.invalid', 'DB_NAME': 'bolsa_test', 'DB_SECRET_NAME': 'test-secret', 'RDS_CA_BUNDLE': 'test-ca.pem', 'DB_PORT': '5433'}
        with patch.dict(sys.modules, {'pg8000': package, 'pg8000.dbapi': driver}), patch.dict(os.environ, env, clear=True), patch.object(m.ssl, 'create_default_context') as tls, patch.object(m, '_database_credentials', return_value=('synthetic-user', 'synthetic-password')):
            self.assertIs(m._connect(), driver.connect.return_value)
            tls.assert_called_once_with(cafile='test-ca.pem')
            kwargs = driver.connect.call_args.kwargs
            self.assertEqual(kwargs['user'], 'synthetic-user')
            self.assertEqual(kwargs['password'], 'synthetic-password')
            self.assertEqual(kwargs['port'], 5433)
            self.assertEqual(kwargs['host'], 'database.invalid')
            self.assertIs(kwargs['ssl_context'], tls.return_value)
            self.assertEqual(kwargs['timeout'], 5)
            del os.environ['DB_PORT']
            m._connect()
            self.assertEqual(driver.connect.call_args.kwargs['port'], 5432)
            for key in ('DB_HOST', 'DB_NAME', 'DB_SECRET_NAME'):
                with self.subTest(missing=key), patch.dict(os.environ, {key: ''}):
                    with self.assertRaises(RuntimeError):
                        m._connect()


class SecretTests(unittest.TestCase):
    def test_valid_secret_and_exact_identifier(self):
        client = MagicMock()
        client.get_secret_value.return_value = {'SecretString': json.dumps({'username': 'synthetic-user', 'password': 'synthetic-password', 'engine': 'postgres'})}
        sdk = types.ModuleType('boto3')
        sdk.client = MagicMock(return_value=client)
        with patch.dict(sys.modules, {'boto3': sdk}), patch.dict(os.environ, {'DB_SECRET_NAME': 'example/secret'}, clear=True):
            self.assertEqual(m._database_credentials(), ('synthetic-user', 'synthetic-password'))
        sdk.client.assert_called_once_with('secretsmanager')
        client.get_secret_value.assert_called_once_with(SecretId='example/secret')

    def test_invalid_secret_and_service_errors_do_not_expose_data(self):
        marker = 'SYNTHETIC_SECRET_MARKER'
        cases = [
            {'SecretString': marker}, {'SecretString': '[]'}, {'SecretString': '{}'},
            {'SecretString': json.dumps({'username': marker, 'password': ''})},
            {'SecretString': json.dumps({'username': 2, 'password': marker})},
            {'SecretBinary': b'example'}, {},
        ]
        sdk = types.ModuleType('boto3')
        sdk.client = MagicMock()
        client = sdk.client.return_value
        with patch.dict(sys.modules, {'boto3': sdk}), patch.dict(os.environ, {'DB_SECRET_NAME': 'example/secret'}, clear=True):
            for response in cases:
                with self.subTest(response_type=type(response.get('SecretString')).__name__):
                    client.get_secret_value.side_effect = None
                    client.get_secret_value.return_value = response
                    with self.assertRaises(RuntimeError) as caught:
                        m._database_credentials()
                    self.assertNotIn(marker, ''.join(traceback.format_exception(caught.exception)))
            client.get_secret_value.side_effect = RuntimeError(marker)
            stream = io.StringIO()
            handler = logging.StreamHandler(stream)
            m.logger.addHandler(handler)
            try:
                with patch.object(m, '_connect', side_effect=m._database_credentials):
                    self.assertNotIn(marker, m.lambda_handler(http(), None)['body'])
                    with self.assertRaises(RuntimeError) as caught:
                        m.lambda_handler({'action': 'close'}, None)
                    self.assertNotIn(marker, ''.join(traceback.format_exception(caught.exception)))
                self.assertNotIn(marker, stream.getvalue())
            finally:
                m.logger.removeHandler(handler)

    def test_no_fallback_to_environment_password(self):
        driver = types.ModuleType('pg8000.dbapi')
        driver.connect = MagicMock()
        package = types.ModuleType('pg8000')
        package.dbapi = driver
        env = {'DB_HOST': 'database.invalid', 'DB_NAME': 'test', 'DB_USER': 'unused', 'DB_PASSWORD': 'unused'}
        with patch.dict(sys.modules, {'pg8000': package, 'pg8000.dbapi': driver}), patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                m._connect()
            driver.connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
