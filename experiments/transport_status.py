"""Offline transport classifier. Never include exception text or response bodies.
All returned outcomes retain a halt pending reconciliation.
"""
import socket
import unittest
import urllib.error


def classify(exc):
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if type(code) is int and code in (400, 401, 402, 403, 404, 408, 429):
            return f"HTTP_{code}"
        if type(code) is int and 500 <= code <= 599:
            return "HTTP_5XX"
        return "HTTP_OTHER"
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "TIMEOUT"
    if isinstance(exc, urllib.error.URLError):
        return "NETWORK_ERROR"
    if isinstance(exc, ValueError):
        return "INVALID_RESPONSE"
    return "TRANSPORT_UNKNOWN"


class TransportTests(unittest.TestCase):
    def test_http(self):
        for code in (400, 401, 402, 403, 404, 408, 429):
            with self.subTest(code=code):
                exc = urllib.error.HTTPError('https://example.invalid', code, 'FAKE_SECRET', {}, None)
                self.assertEqual(classify(exc), f'HTTP_{code}')

    def test_server(self):
        for code in (500, 502, 503, 599):
            self.assertEqual(classify(urllib.error.HTTPError('', code, 'FAKE_SECRET', {}, None)), 'HTTP_5XX')

    def test_other(self):
        self.assertEqual(classify(urllib.error.HTTPError('', 418, 'FAKE_SECRET', {}, None)), 'HTTP_OTHER')

    def test_timeout(self):
        self.assertEqual(classify(TimeoutError('FAKE_SECRET')), 'TIMEOUT')
        self.assertEqual(classify(urllib.error.URLError(TimeoutError('FAKE_SECRET'))), 'TIMEOUT')

    def test_network(self):
        self.assertEqual(classify(urllib.error.URLError('FAKE_SECRET')), 'NETWORK_ERROR')

    def test_invalid(self):
        self.assertEqual(classify(ValueError('FAKE_SECRET')), 'INVALID_RESPONSE')

    def test_unknown(self):
        self.assertEqual(classify(RuntimeError('FAKE_SECRET')), 'TRANSPORT_UNKNOWN')

    def test_no_exception_text(self):
        self.assertNotIn('FAKE_SECRET', classify(OSError('FAKE_SECRET')))


if __name__ == '__main__':
    unittest.main()
