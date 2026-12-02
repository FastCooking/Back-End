"""Migração definitiva e idempotente de consolidação do schema para Produção (PRD).

Revision ID: 007_definitivo_prd_schema
Revises: 006_merge_heads_005
Create Date: 2026-11-29 10:20:00.000000

Esta migração garante que qualquer banco de dados (seja novo, parcialmente migrado
ou com tabelas do modelo legado INTEGER/cpnj/Usuario) seja reconciliado de forma
segura e idempotente para as 13 tabelas oficiais do sistema em UUID, com todas as
colunas, chaves estrangeiras, constraints e índices necessários.
"""

from collections.abc import Sequence

from sqlalchemy import inspect, text

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "007_definitivo_prd_schema"
down_revision: str | Sequence[str] | None = "006_merge_heads_005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_legacy_schema(bind) -> bool:
    """Detecta se o banco está com o schema legado (tabela 'Usuario' singular ou 'Restaurante.idrestaurante' integer)."""
    insp = inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Tabela 'Usuario' no singular sem 'Usuarios' no plural
    if "Usuario" in tables and "Usuarios" not in tables:
        return True

    # 2. Coluna 'cpnj' (typo do script legado) ou PK integer em Restaurante
    if "Restaurante" in tables:
        cols = {c["name"].lower(): c for c in insp.get_columns("Restaurante")}
        if "cpnj" in cols:
            return True
        id_col = cols.get("idrestaurante")
        if id_col is not None and "INT" in str(id_col["type"]).upper():
            return True

    return False


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect not in ("postgresql", "postgres"):
        # Em SQLite (usado apenas em testes unitários locais), o Base.metadata.create_all já cria o schema atual
        return

    # Extensões obrigatórias para UUID no PostgreSQL
    op.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'))
    op.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto";'))

    # Se o banco estiver com o schema legado (INTEGER / Usuario singular / cpnj),
    # remove as tabelas legadas incompatíveis para recriá-las no padrão UUID oficial.
    if _is_legacy_schema(bind):
        legacy_tables = [
            "AuditoriaCancelamentoItem",
            "LogDesconto",
            "Entrega",
            "Sessao",
            "Pagamento",
            "ItemPedido",
            "Pedido",
            "FichaTecnica",
            "Estoque",
            "Cardapio",
            "Mesa",
            "Usuarios",
            "Usuario",
            "Restaurante",
        ]
        for tbl in legacy_tables:
            op.execute(text(f'DROP TABLE IF EXISTS "{tbl}" CASCADE;'))

    # =========================================================================
    # 1. CRIAÇÃO IDEMPOTENTE DAS 13 TABELAS OFICIAIS (UUID + CamelCase)
    # =========================================================================

    # 1.1 Restaurante
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Restaurante" (
            "idRestaurante" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "nome" VARCHAR(255) NOT NULL,
            "cnpj" VARCHAR(18) NOT NULL UNIQUE,
            "telefone" VARCHAR(15) NOT NULL,
            "email" VARCHAR(255) NOT NULL UNIQUE,
            "cep" VARCHAR(9) NOT NULL,
            "status" BOOLEAN NOT NULL DEFAULT true
        );
        """)
    )

    # 1.2 Usuarios
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Usuarios" (
            "idUsuario" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "nome" VARCHAR(255) NOT NULL,
            "cpf" VARCHAR(14) NOT NULL UNIQUE,
            "email" VARCHAR(255) NOT NULL UNIQUE,
            "senha" VARCHAR(255) NOT NULL,
            "funcao" VARCHAR(50) NOT NULL,
            "status" BOOLEAN NOT NULL DEFAULT true,
            "tentativasFalhas" INTEGER NOT NULL DEFAULT 0,
            "bloqueadoAte" TIMESTAMP NULL
        );
        """)
    )

    # 1.3 Mesa
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Mesa" (
            "idMesa" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "numero" INTEGER NOT NULL,
            "status" VARCHAR(20) NOT NULL DEFAULT 'Disponivel',
            CONSTRAINT uq_restaurante_mesa UNIQUE ("idRestaurante", "numero")
        );
        """)
    )

    # 1.4 Cardapio
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Cardapio" (
            "idCardapio" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "nome" VARCHAR(150) NOT NULL,
            "pathImage" TEXT NULL,
            "descricao" TEXT NULL,
            "preco" NUMERIC(10, 2) NOT NULL,
            "categoria" VARCHAR(100) NOT NULL,
            "tempoPreparo" INTEGER NOT NULL DEFAULT 15,
            "status" BOOLEAN NOT NULL DEFAULT true
        );
        """)
    )

    # 1.5 Estoque
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Estoque" (
            "idEstoque" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "nome" VARCHAR(150) NOT NULL,
            "pathImage" VARCHAR(150) NULL,
            "unidadeMedida" VARCHAR(20) NOT NULL,
            "quantidadeEstoque" NUMERIC(10, 3) NOT NULL DEFAULT 0.000,
            "quantidadeMinima" NUMERIC(10, 3) NOT NULL DEFAULT 0.000
        );
        """)
    )

    # 1.6 FichaTecnica
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "FichaTecnica" (
            "idFichaTecnica" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idCardapio" UUID NOT NULL REFERENCES "Cardapio"("idCardapio") ON UPDATE CASCADE ON DELETE CASCADE,
            "idEstoque" UUID NOT NULL REFERENCES "Estoque"("idEstoque") ON UPDATE CASCADE ON DELETE RESTRICT,
            "quantidadeNecessaria" NUMERIC(10, 3) NOT NULL,
            CONSTRAINT uq_ficha_cardapio_estoque UNIQUE ("idCardapio", "idEstoque")
        );
        """)
    )

    # 1.7 Pedido
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Pedido" (
            "idPedido" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "idMesa" UUID NOT NULL REFERENCES "Mesa"("idMesa") ON UPDATE CASCADE ON DELETE RESTRICT,
            "idGarcom" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "sessao_id" VARCHAR(100) NULL,
            "status" VARCHAR(30) NOT NULL DEFAULT 'Aberto',
            "dataAbertura" TIMESTAMP NOT NULL DEFAULT now(),
            "dataFechamento" TIMESTAMP NULL,
            "idUsuarioFechamento" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "desconto" NUMERIC(10, 2) NOT NULL DEFAULT 0.0,
            "tipoDesconto" VARCHAR(20) NULL,
            "valorDescontoInformado" NUMERIC(10, 2) NULL,
            "motivoDesconto" VARCHAR(255) NULL,
            "idGerenteDesconto" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "dataDesconto" TIMESTAMP NULL
        );
        """)
    )

    # 1.8 ItemPedido
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "ItemPedido" (
            "idItemPedido" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idPedido" UUID NOT NULL REFERENCES "Pedido"("idPedido") ON UPDATE CASCADE ON DELETE CASCADE,
            "idCardapio" UUID NOT NULL REFERENCES "Cardapio"("idCardapio") ON UPDATE CASCADE ON DELETE RESTRICT,
            "quantidade" INTEGER NOT NULL DEFAULT 1,
            "precoUnitario" NUMERIC(10, 2) NOT NULL,
            "observacao" TEXT NULL,
            "status" VARCHAR(30) NOT NULL DEFAULT 'Pendente',
            "categoria" VARCHAR(50) NULL,
            "prioridade" INTEGER NOT NULL DEFAULT 1,
            "dataCriacao" TIMESTAMPTZ NOT NULL DEFAULT now(),
            "liberadoParaPreparo" BOOLEAN NOT NULL DEFAULT true,
            "deliveryStatus" VARCHAR(40) NULL,
            "claimedByWaiterId" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "claimedAt" TIMESTAMPTZ NULL,
            "deliveredAt" TIMESTAMPTZ NULL,
            "origem" VARCHAR(20) NOT NULL DEFAULT 'CLIENTE'
        );
        """)
    )

    # 1.9 Pagamento
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Pagamento" (
            "idPagamento" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idPedido" UUID NOT NULL REFERENCES "Pedido"("idPedido") ON UPDATE CASCADE ON DELETE RESTRICT,
            "formaPagamento" VARCHAR(30) NOT NULL,
            "valor" NUMERIC(10, 2) NOT NULL,
            "dataPagamento" TIMESTAMP NOT NULL DEFAULT now()
        );
        """)
    )

    # 1.10 Sessao
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Sessao" (
            "idSessao" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idMesa" UUID NOT NULL REFERENCES "Mesa"("idMesa") ON UPDATE CASCADE ON DELETE RESTRICT,
            "status" VARCHAR(20) NOT NULL DEFAULT 'Ativa',
            "dataAbertura" TIMESTAMP NOT NULL DEFAULT now(),
            "dataEncerramento" TIMESTAMP NULL
        );
        """)
    )

    # 1.11 Entrega
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "Entrega" (
            "idEntrega" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "idPedido" UUID NOT NULL REFERENCES "Pedido"("idPedido") ON UPDATE CASCADE ON DELETE CASCADE,
            "idItemPedido" UUID NOT NULL UNIQUE REFERENCES "ItemPedido"("idItemPedido") ON UPDATE CASCADE ON DELETE CASCADE,
            "idGarcom" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "status" VARCHAR(40) NOT NULL DEFAULT 'WAITING_DELIVERY_PICKUP',
            "dataCriacao" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "claimedAt" TIMESTAMPTZ NULL,
            "deliveredAt" TIMESTAMPTZ NULL,
            CONSTRAINT uq_entrega_item_pedido UNIQUE ("idItemPedido")
        );
        """)
    )

    # 1.12 LogDesconto
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "LogDesconto" (
            "idLogDesconto" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idRestaurante" UUID NOT NULL REFERENCES "Restaurante"("idRestaurante") ON UPDATE CASCADE ON DELETE CASCADE,
            "idPedido" UUID NULL REFERENCES "Pedido"("idPedido") ON UPDATE CASCADE ON DELETE CASCADE,
            "idUsuario" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL,
            "usuario" VARCHAR(255) NOT NULL,
            "funcaoUsuario" VARCHAR(50) NULL,
            "valorDesconto" NUMERIC(10, 2) NOT NULL DEFAULT 0.0,
            "tipoDesconto" VARCHAR(20) NULL,
            "motivo" TEXT NULL,
            "sucesso" BOOLEAN NOT NULL DEFAULT true,
            "motivoFalha" VARCHAR(255) NULL,
            "dataHora" TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
    )

    # 1.13 AuditoriaCancelamentoItem
    op.execute(
        text("""
        CREATE TABLE IF NOT EXISTS "AuditoriaCancelamentoItem" (
            "idAuditoria" UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            "idItemPedido" UUID NOT NULL REFERENCES "ItemPedido"("idItemPedido") ON UPDATE CASCADE ON DELETE RESTRICT,
            "idPedido" UUID NOT NULL REFERENCES "Pedido"("idPedido") ON UPDATE CASCADE ON DELETE RESTRICT,
            "idMesa" UUID NOT NULL REFERENCES "Mesa"("idMesa") ON UPDATE CASCADE ON DELETE RESTRICT,
            "sessao_id" VARCHAR(100) NULL,
            "origem" VARCHAR(20) NOT NULL,
            "idUsuario" UUID NULL,
            "motivo" TEXT NULL,
            "dataHora" TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_auditoria_cancelamento_origem CHECK ("origem" IN ('CLIENTE', 'GARCOM', 'GERENTE', 'ADM')),
            CONSTRAINT ck_auditoria_cancelamento_responsavel_motivo CHECK (
                ("origem" = 'CLIENTE' AND "idUsuario" IS NULL AND "motivo" IS NULL)
                OR ("origem" IN ('GARCOM', 'GERENTE', 'ADM') AND "idUsuario" IS NOT NULL AND "motivo" IS NOT NULL AND length(trim("motivo")) > 0)
            )
        );
        """)
    )

    # =========================================================================
    # 2. RECONCILIAÇÃO DE COLUNAS EM TABELAS JÁ EXISTENTES (ADD COLUMN IF NOT EXISTS)
    # =========================================================================
    op.execute(
        text("""
        DO $$
        BEGIN
            -- Usuarios
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Usuarios' AND column_name = 'tentativasFalhas') THEN
                ALTER TABLE "Usuarios" ADD COLUMN "tentativasFalhas" INTEGER NOT NULL DEFAULT 0;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Usuarios' AND column_name = 'bloqueadoAte') THEN
                ALTER TABLE "Usuarios" ADD COLUMN "bloqueadoAte" TIMESTAMP NULL;
            END IF;

            -- Cardapio
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Cardapio' AND column_name = 'tempoPreparo') THEN
                ALTER TABLE "Cardapio" ADD COLUMN "tempoPreparo" INTEGER NOT NULL DEFAULT 15;
            END IF;

            -- Estoque
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Estoque' AND column_name = 'pathImage') THEN
                ALTER TABLE "Estoque" ADD COLUMN "pathImage" VARCHAR(150) NULL;
            END IF;

            -- Pedido
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'sessao_id') THEN
                ALTER TABLE "Pedido" ADD COLUMN "sessao_id" VARCHAR(100) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'idUsuarioFechamento') THEN
                ALTER TABLE "Pedido" ADD COLUMN "idUsuarioFechamento" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'desconto') THEN
                ALTER TABLE "Pedido" ADD COLUMN "desconto" NUMERIC(10, 2) NOT NULL DEFAULT 0.0;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'tipoDesconto') THEN
                ALTER TABLE "Pedido" ADD COLUMN "tipoDesconto" VARCHAR(20) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'valorDescontoInformado') THEN
                ALTER TABLE "Pedido" ADD COLUMN "valorDescontoInformado" NUMERIC(10, 2) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'motivoDesconto') THEN
                ALTER TABLE "Pedido" ADD COLUMN "motivoDesconto" VARCHAR(255) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'idGerenteDesconto') THEN
                ALTER TABLE "Pedido" ADD COLUMN "idGerenteDesconto" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'Pedido' AND column_name = 'dataDesconto') THEN
                ALTER TABLE "Pedido" ADD COLUMN "dataDesconto" TIMESTAMP NULL;
            END IF;

            -- ItemPedido
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'categoria') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "categoria" VARCHAR(50) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'prioridade') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "prioridade" INTEGER NOT NULL DEFAULT 1;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'dataCriacao') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "dataCriacao" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'liberadoParaPreparo') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "liberadoParaPreparo" BOOLEAN NOT NULL DEFAULT true;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'deliveryStatus') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "deliveryStatus" VARCHAR(40) NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'claimedByWaiterId') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "claimedByWaiterId" UUID NULL REFERENCES "Usuarios"("idUsuario") ON UPDATE CASCADE ON DELETE SET NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'claimedAt') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "claimedAt" TIMESTAMPTZ NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'deliveredAt') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "deliveredAt" TIMESTAMPTZ NULL;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'ItemPedido' AND column_name = 'origem') THEN
                ALTER TABLE "ItemPedido" ADD COLUMN "origem" VARCHAR(20) NOT NULL DEFAULT 'CLIENTE';
            END IF;
        END $$;
        """)
    )

    # =========================================================================
    # 3. CRIAÇÃO IDEMPOTENTE DE TODOS OS ÍNDICES E CONSTRAINTS PARCIAIS
    # =========================================================================
    op.execute(
        text("""
        -- Índices de Pedido
        CREATE INDEX IF NOT EXISTS "idx_Pedido_Mesa" ON "Pedido" ("idMesa");
        CREATE INDEX IF NOT EXISTS "idx_Pedido_Garcom" ON "Pedido" ("idGarcom");
        CREATE INDEX IF NOT EXISTS "idx_Pedido_Status" ON "Pedido" ("status");
        CREATE INDEX IF NOT EXISTS "ix_Pedido_sessao_id" ON "Pedido" ("sessao_id");
        CREATE INDEX IF NOT EXISTS "ix_pedido_restaurante_status" ON "Pedido" ("idRestaurante", "status");
        CREATE INDEX IF NOT EXISTS "ix_pedido_mesa_status" ON "Pedido" ("idMesa", "status");
        CREATE INDEX IF NOT EXISTS "ix_pedido_data_abertura" ON "Pedido" ("dataAbertura");
        CREATE UNIQUE INDEX IF NOT EXISTS "uq_pedido_ativo_por_mesa" ON "Pedido" ("idMesa") WHERE status NOT IN ('Fechado', 'Cancelado');

        -- Índices de ItemPedido
        CREATE INDEX IF NOT EXISTS "idx_ItemPedido_Pedido" ON "ItemPedido" ("idPedido");
        CREATE INDEX IF NOT EXISTS "idx_ItemPedido_Cardapio" ON "ItemPedido" ("idCardapio");
        CREATE INDEX IF NOT EXISTS "idx_ItemPedido_Status" ON "ItemPedido" ("status");
        CREATE INDEX IF NOT EXISTS "ix_item_pedido_kds" ON "ItemPedido" ("idPedido", "status", "liberadoParaPreparo");
        CREATE INDEX IF NOT EXISTS "ix_item_pedido_status" ON "ItemPedido" ("status");
        CREATE INDEX IF NOT EXISTS "ix_item_pedido_delivery" ON "ItemPedido" ("deliveryStatus", "claimedByWaiterId");
        CREATE INDEX IF NOT EXISTS "ix_item_pedido_data_criacao" ON "ItemPedido" ("dataCriacao");
        CREATE INDEX IF NOT EXISTS "ix_item_pedido_cardapio" ON "ItemPedido" ("idCardapio");

        -- Índices de Mesa, Cardapio, FichaTecnica e Pagamento
        CREATE INDEX IF NOT EXISTS "ix_mesa_restaurante_status" ON "Mesa" ("idRestaurante", "status");
        CREATE INDEX IF NOT EXISTS "ix_cardapio_rest_status_cat" ON "Cardapio" ("idRestaurante", "status", "categoria");
        CREATE INDEX IF NOT EXISTS "idx_FichaTecnica_Cardapio" ON "FichaTecnica" ("idCardapio");
        CREATE INDEX IF NOT EXISTS "idx_FichaTecnica_Estoque" ON "FichaTecnica" ("idEstoque");
        CREATE INDEX IF NOT EXISTS "idx_Pagamento_Pedido" ON "Pagamento" ("idPedido");
        CREATE INDEX IF NOT EXISTS "ix_pagamento_pedido" ON "Pagamento" ("idPedido");

        -- Índices de Sessao
        CREATE INDEX IF NOT EXISTS "ix_Sessao_idMesa" ON "Sessao" ("idMesa");
        CREATE UNIQUE INDEX IF NOT EXISTS "uq_sessao_ativa_por_mesa" ON "Sessao" ("idMesa") WHERE status = 'Ativa';

        -- Índices de Entrega
        CREATE INDEX IF NOT EXISTS "ix_entrega_fila_fifo" ON "Entrega" ("idRestaurante", "status", "dataCriacao");
        CREATE INDEX IF NOT EXISTS "ix_entrega_garcom_status" ON "Entrega" ("idGarcom", "status");

        -- Índices de LogDesconto
        CREATE INDEX IF NOT EXISTS "idx_LogDesconto_Pedido" ON "LogDesconto" ("idPedido");
        CREATE INDEX IF NOT EXISTS "idx_LogDesconto_Restaurante" ON "LogDesconto" ("idRestaurante");

        -- Índices de AuditoriaCancelamentoItem
        CREATE INDEX IF NOT EXISTS "ix_auditoria_cancelamento_item" ON "AuditoriaCancelamentoItem" ("idItemPedido");
        CREATE INDEX IF NOT EXISTS "ix_auditoria_cancelamento_pedido" ON "AuditoriaCancelamentoItem" ("idPedido");
        """)
    )


def downgrade() -> None:
    """Downgrade mantido como no-op seguro para evitar perda acidental de schema consolidado em produção."""
