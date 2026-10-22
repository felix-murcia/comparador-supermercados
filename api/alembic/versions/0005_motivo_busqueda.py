"""Motivo del fallo de una búsqueda.

Cuando una búsqueda falla, la interfaz decía "la búsqueda ha fallado,
vuelve a intentarlo". Ese mensaje manda a reintentar, y hay fallos en los
que reintentar no sirve de nada: el proveedor de precios puede rechazar la
petición porque se ha agotado su presupuesto (HTTP 403) o por un error de
configuración. Quien lo ve no sabe si esperar, reintentar o buscar otra
cosa.

Aquí se guarda el motivo del fallo y si tiene sentido reintentarlo, para
que la interfaz pueda decirlo. Es información de diagnóstico, no de negocio:
puede estar vacía.

Revisión ID: 0005_motivo_busqueda
Revises: 0004_busqueda_texto_completo
Create Date: 2026-10-22

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_motivo_busqueda"
down_revision: str | None = "0004_busqueda_texto_completo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE busquedas ADD COLUMN motivo text")
    op.execute("ALTER TABLE busquedas ADD COLUMN reintentable boolean")


def downgrade() -> None:
    op.execute("ALTER TABLE busquedas DROP COLUMN reintentable")
    op.execute("ALTER TABLE busquedas DROP COLUMN motivo")
