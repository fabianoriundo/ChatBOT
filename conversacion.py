"""Maquina de estados de la conversacion, independiente de la interfaz.

La usan tanto la app de escritorio (chat_bot.py) como la web (web/app.py),
de modo que el guion comercial no puede divergir entre ambas.

No toca la base de datos: cuando corresponde registrar un prospecto, lo
devuelve al llamador, que decide como persistirlo (hilo, request, cola).
"""

from __future__ import annotations

from dataclasses import dataclass

from catalogo import SERVICIOS, Plan, Servicio, cotizacion, menu_de_planes
from db import Lead
from validacion import interpretar_confirmacion


@dataclass
class Respuesta:
    texto: str
    lead: Lead | None = None
    finalizado: bool = False


class Conversacion:
    def __init__(self, nombre: str, telefono: str, consentimiento: bool) -> None:
        self.nombre = nombre
        self.telefono = telefono
        self.consentimiento = consentimiento
        self.servicio_actual: Servicio | None = None
        self.esperando_confirmacion = False

    # La web guarda el estado en una cookie firmada, no en memoria del servidor:
    # asi la conversacion sobrevive a un reinicio y funciona con varios workers.
    def estado(self) -> dict:
        return {
            "n": self.nombre,
            "t": self.telefono,
            "c": self.consentimiento,
            "s": self.servicio_actual.codigo if self.servicio_actual else None,
            "e": self.esperando_confirmacion,
        }

    @classmethod
    def restaurar(cls, estado: dict) -> "Conversacion":
        conv = cls(estado["n"], estado["t"], estado["c"])
        conv.servicio_actual = SERVICIOS.get(estado["s"]) if estado.get("s") else None
        conv.esperando_confirmacion = bool(estado.get("e"))
        return conv

    @property
    def saludo(self) -> str:
        return (
            f"Hola, {self.nombre}. Soy el asistente de Digital Buho.\n"
            "Seleccione el servicio que le interesa."
        )

    def elegir_servicio(self, codigo: str) -> Respuesta:
        servicio = SERVICIOS.get(codigo)
        if servicio is None:
            # El original lanzaba NameError si el servicio no coincidia con ninguna rama.
            return Respuesta("Ese servicio no esta disponible. Elija uno de los botones.")
        self.servicio_actual = servicio
        self.esperando_confirmacion = False
        return Respuesta(menu_de_planes(servicio))

    def responder(self, mensaje: str) -> Respuesta:
        mensaje = (mensaje or "").strip()
        if not mensaje:
            return Respuesta("No recibi ningun mensaje.")

        if self.esperando_confirmacion:
            return self._confirmar(mensaje)

        if self.servicio_actual is not None:
            return self._elegir_plan(mensaje)

        return self._charla_general(mensaje)

    # -------------------------------------------------------------- internos --

    def _confirmar(self, mensaje: str) -> Respuesta:
        decision = interpretar_confirmacion(mensaje)
        if decision is True:
            self.esperando_confirmacion = False
            return Respuesta("Perfecto. Un asesor comercial se comunicara con usted a la brevedad.", finalizado=True)
        if decision is False:
            self.esperando_confirmacion = False
            return Respuesta("Entendido, no lo contactaremos por ahora. Puede consultar otro servicio cuando guste.")
        return Respuesta("Disculpe, no comprendi. Responda 'si' o 'no', por favor.")

    def _elegir_plan(self, mensaje: str) -> Respuesta:
        servicio = self.servicio_actual
        assert servicio is not None
        plan = servicio.planes.get(mensaje)
        if plan is None:
            opciones = ", ".join(servicio.planes)
            return Respuesta(f"Opcion no valida. Responda con uno de estos numeros: {opciones}.")

        self.servicio_actual = None
        self.esperando_confirmacion = True
        return Respuesta(cotizacion(plan), lead=self._lead(servicio, plan))

    def _charla_general(self, mensaje: str) -> Respuesta:
        texto = mensaje.lower()
        if "hola" in texto or "buenas" in texto:
            return Respuesta("Bienvenido. Seleccione uno de nuestros servicios.")
        if "gracias" in texto:
            return Respuesta("Gracias a usted por contactarnos.")
        # El original respondia "un asesor lo contactara" ante cualquier texto que
        # contuviera la subcadena "si" ("neceSIto", "caSI", "viSItar").
        if interpretar_confirmacion(mensaje) is True:
            return Respuesta("Para cotizar necesito saber que servicio le interesa. Elija uno de los botones.")
        return Respuesta("No comprendi su consulta. Utilice los botones para conocer nuestros servicios.")

    def _lead(self, servicio: Servicio, plan: Plan) -> Lead:
        return Lead(
            nombre=self.nombre,
            telefono=self.telefono,
            servicio_codigo=servicio.codigo,
            servicio_nombre=servicio.nombre,
            plan_codigo=plan.codigo,
            plan_nombre=plan.nombre,
            monto=plan.monto,
            periodicidad=plan.periodicidad,
            consentimiento=self.consentimiento,
        )
