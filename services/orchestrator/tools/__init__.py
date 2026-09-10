"""
Registro de herramientas del orquestador (Fase 13).

Regla que sostiene todo el bloque: **un handler NUNCA abre una conexion a la base
de otro dominio**. Habla HTTP con su servicio y punto. Es lo que hace medible el
acoplamiento: si un dominio se cae, se cae su herramienta y nada mas.
"""
from .registry import REGISTRY, esquemas_para, ejecutar          # noqa: F401
from . import catalogo, citas, politicas                        # noqa: F401  (registran al importar)
