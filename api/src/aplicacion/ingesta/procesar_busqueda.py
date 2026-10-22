"""Caso de uso: procesar un job de búsqueda.

Recorre las cadenas del job, lanza el pipeline de precio para cada una y va
actualizando el progreso (0-100) hasta cerrar el job como `completada` o
`fallida`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from src.aplicacion.ingesta.buscar_producto import ResultadoBusqueda
from src.dominio.busquedas.entidades import Busqueda
from src.dominio.busquedas.estados import EstadoBusqueda
from src.dominio.ingesta.entidades import MetricaIngesta
from src.dominio.precios.estados import EstadoPrecio
from src.puertos.repositorios import RepositorioBusquedas, RepositorioMetricas

logger = logging.getLogger(__name__)

BuscarPrecio = Callable[[str, str], Awaitable[ResultadoBusqueda]]

MOTIVO_ERROR_WORKER = "error_worker"


class ProcesarBusqueda:
    """Ejecuta las cadenas de un job y actualiza su estado y su progreso."""

    def __init__(
        self,
        *,
        buscar: BuscarPrecio,
        repositorio_busquedas: RepositorioBusquedas,
        repositorio_metricas: RepositorioMetricas,
    ) -> None:
        self._buscar = buscar
        self._repositorio_busquedas = repositorio_busquedas
        self._repositorio_metricas = repositorio_metricas

    async def ejecutar(self, busqueda: Busqueda) -> EstadoBusqueda:
        """Procesa el job y devuelve su estado final.

        Las cadenas se procesan en paralelo: cada una tarda lo que tarda la
        búsqueda web del LLM (decenas de segundos), así que hacerlas en serie
        multiplica la espera de la persona que busca. El progreso se
        actualiza conforme termina cada cadena.
        """
        cadenas = busqueda.cadenas
        total = max(len(cadenas), 1)
        guardados = 0
        motivos: list[str] = []
        reintentable = True

        async def _procesar(cadena: str) -> ResultadoBusqueda:
            return await self._procesar_cadena(busqueda.query, cadena)

        pendientes = {asyncio.create_task(_procesar(cadena)) for cadena in cadenas}
        for terminadas, tarea in enumerate(asyncio.as_completed(pendientes), start=1):
            try:
                resultado = await tarea
                if resultado.guardado:
                    guardados += 1
                else:
                    motivos.extend(resultado.motivos)
                    reintentable = reintentable and resultado.reintentable
            except Exception as error:  # noqa: BLE001 - una cadena no tumba el job
                logger.warning(
                    "Fallo inesperado procesando una cadena: %s", type(error).__name__
                )
            await self._repositorio_busquedas.actualizar_estado(
                busqueda.id, "en_progreso", int(terminadas * 100 / total)
            )

        estado: EstadoBusqueda = "completada" if guardados else "fallida"
        # El motivo viaja al job para que la interfaz pueda decir por qué
        # falló: hay fallos en los que reintentar no sirve de nada.
        await self._repositorio_busquedas.actualizar_estado(
            busqueda.id,
            estado,
            100,
            completado_en=datetime.now(UTC),
            motivo=motivos[0] if motivos else None,
            reintentable=reintentable if motivos else None,
        )
        return estado

    async def _procesar_cadena(
        self, query: str, cadena: str
    ) -> ResultadoBusqueda:
        try:
            resultado = await self._buscar(query, cadena)
        except Exception as error:  # noqa: BLE001 - una cadena no tumba el job
            logger.warning(
                "Fallo al procesar %s en %s: %s", query, cadena, type(error).__name__
            )
            await self._registrar(cadena, "rechazado", None, (MOTIVO_ERROR_WORKER,))
            return ResultadoBusqueda(estado="rechazado", motivos=(MOTIVO_ERROR_WORKER,))

        await self._registrar(
            cadena,
            resultado.estado,
            resultado.producto_cadena_id,
            resultado.motivos,
        )
        if not resultado.guardado:
            logger.info(
                "Sin precio para %s en %s (%s)",
                query,
                cadena,
                ", ".join(resultado.motivos) or "sin motivos",
            )
        return resultado

    async def _registrar(
        self,
        cadena: str,
        estado: EstadoPrecio,
        producto_cadena_id: UUID | None,
        motivos: tuple[str, ...],
    ) -> None:
        await self._repositorio_metricas.registrar(
            MetricaIngesta(
                cadena=cadena,
                estado=estado,
                producto_cadena_id=producto_cadena_id,
                motivo=motivos[0] if motivos else None,
            )
        )
