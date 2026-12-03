import unittest
from starlette.requests import Request
import app

class Guardas(unittest.TestCase):
    def request(self, value, header='origin'):
        return Request({'type':'http', 'method':'POST', 'scheme':'http', 'server':('localhost',9010), 'path':'/entrar', 'headers':[(b'host',b'localhost:9010'), (header.encode(),value.encode())]})
    def test_origen_exacto(self):
        self.assertTrue(app.same_origin(self.request('http://localhost:9010')))
    def test_origenes_falsificados(self):
        for o in ['http://evil.localhost:9010', 'http://localhost:9010.evil.example', 'https://localhost:9010', 'http://localhost:9011', 'http://localhost:9010@evil.example', 'null']:
            with self.subTest(o=o): self.assertFalse(app.same_origin(self.request(o)))
    def test_referer_permite_ruta(self):
        self.assertTrue(app.same_origin(self.request('http://localhost:9010/horarios', 'referer')))
    def test_horas_fuera_de_rango(self):
        for h in ['99:00','24:00','12:60','9:00','xx:yy']:
            with self.subTest(h=h): self.assertFalse(app.valid_time(h))
    def test_horas_validas(self):
        for h in ['00:00','09:30','23:59']: self.assertTrue(app.valid_time(h))
    def test_parse_precio_y_duracion(self):
        self.assertEqual(app._parse_precio_opcional(''), (True, None))
        self.assertEqual(app._parse_precio_opcional('$1,250.5'), (True, 1250.5))
        self.assertEqual(app._parse_precio_opcional('-5'), (False, None))
        self.assertEqual(app._parse_precio_opcional('abc'), (False, None))
        self.assertEqual(app._parse_duracion_opcional(''), (True, None))
        self.assertEqual(app._parse_duracion_opcional('45'), (True, 45))
        self.assertEqual(app._parse_duracion_opcional('3'), (False, None))
        self.assertEqual(app._parse_duracion_opcional('999'), (False, None))

if __name__ == '__main__': unittest.main()
