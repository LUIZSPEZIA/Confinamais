import streamlit as st
import pandas as pd
import sqlite3
from datetime import datetime, timedelta
import io
import plotly.express as px
import plotly.graph_objects as go

CATEGORIAS_LANCAMENTO = [
    "Compra de Gado",
    "Venda de Gado",
    "Nutrição (Ração/Grãos)",
    "Sanidade (Vacinas/Remédios)",
    "Frete",
    "Mão de Obra",
    "Combustível/Operação",
    "Outros",
    "Cadastro de Lote",
]
INGREDIENTES_NUTRICAO = [
    "Ração Comercial",
    "Milho Moído",
    "Farelo de Soja",
    "Núcleo/Sal Mineral",
]
# 1. CONFIGURAÇÃO DA PÁGINA
st.set_page_config(page_title="Confina+ | Gestão de Semiconfinamento", layout="wide")

st.title("🤠 Confina+ | Sistema de Controle de Semiconfinamento")
st.caption("Armazenamento SQL permanente com Automação de Curva de Trato Quinzenal")

# 2. CONEXÃO E CRIAÇÃO DO BANCO DE DADOS SQLITE
def conectar_banco():
    conn = sqlite3.connect("confinamais.db")
    return conn

def estimar_consumo_trato(curva, data_inicio, data_fim):
    periodos_curva = [f"Dia {i * 15 + 1} ao {(i + 1) * 15}" for i in range(8)]
    consumo_por_ingrediente = {}
    for ingrediente, periodo, consumo_diario, inicio_curva in curva:
        if periodo not in periodos_curva or not inicio_curva:
            continue
        indice_periodo = periodos_curva.index(periodo)
        inicio_periodo = (
            datetime.fromisoformat(inicio_curva).date()
            + timedelta(days=indice_periodo * 15)
        )
        fim_periodo = inicio_periodo + timedelta(days=14)
        inicio_consumo = max(data_inicio, inicio_periodo)
        fim_consumo = min(data_fim, fim_periodo)
        dias_consumo = max(0, (fim_consumo - inicio_consumo).days + 1)
        consumo_por_ingrediente[ingrediente] = (
            consumo_por_ingrediente.get(ingrediente, 0)
            + float(consumo_diario or 0) * dias_consumo
        )
    return consumo_por_ingrediente

def criar_tabelas():
    conn = conectar_banco()
    cursor = conn.cursor()
    # Tabela de Lançamentos Financeiros
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lancamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT,
            lote TEXT,
            categoria TEXT,
            descricao TEXT,
            quantidade_peso TEXT,
            valor_total REAL,
            sexo_animal TEXT,
            numero_brinco TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL COLLATE NOCASE UNIQUE,
            data_inicio TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pesagens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lancamento_id INTEGER NOT NULL,
            data TEXT NOT NULL,
            peso_kg REAL NOT NULL CHECK (peso_kg > 0),
            UNIQUE (lancamento_id, data),
            FOREIGN KEY (lancamento_id) REFERENCES lancamentos(id)
        )
    """)
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_pesagens_lancamento_data "
        "ON pesagens (lancamento_id, data)"
    )
    colunas_lancamentos = {coluna[1] for coluna in cursor.execute("PRAGMA table_info(lancamentos)")}
    if "sexo_animal" not in colunas_lancamentos:
        cursor.execute("ALTER TABLE lancamentos ADD COLUMN sexo_animal TEXT")
    if "numero_brinco" not in colunas_lancamentos:
        cursor.execute("ALTER TABLE lancamentos ADD COLUMN numero_brinco TEXT")
    # Tabela de Estoque
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS estoque (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT,
            item TEXT,
            tipo_movimentacao TEXT, 
            quantidade_kg REAL,
            lote_destino TEXT,
            lancamento_id INTEGER
        )
    """)
    colunas_estoque = {coluna[1] for coluna in cursor.execute("PRAGMA table_info(estoque)")}
    if "lancamento_id" not in colunas_estoque:
        cursor.execute("ALTER TABLE estoque ADD COLUMN lancamento_id INTEGER")
    if "observacao" not in colunas_estoque:
        cursor.execute("ALTER TABLE estoque ADD COLUMN observacao TEXT")
    # Tabela: Programação de Receitas Quinzenais
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS programacao_trato (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lote TEXT,
            item_racao TEXT,
            periodo_dias TEXT,
            consumo_diario_por_cabeca REAL,
            total_animais INTEGER,
            data_inicio TEXT
        )
    """)
    cursor.execute("""
        INSERT OR IGNORE INTO lotes (nome, data_inicio)
        SELECT lote_normalizado,
            COALESCE(
                (
                    SELECT MIN(data_inicio)
                    FROM programacao_trato
                    WHERE UPPER(TRIM(programacao_trato.lote)) = lotes_anteriores.lote_normalizado
                        AND data_inicio IS NOT NULL AND TRIM(data_inicio) <> ''
                ),
                (
                    SELECT MIN(data)
                    FROM lancamentos
                    WHERE UPPER(TRIM(lancamentos.lote)) = lotes_anteriores.lote_normalizado
                        AND categoria = 'Compra de Gado'
                        AND data IS NOT NULL AND TRIM(data) <> ''
                ),
                (
                    SELECT MIN(data)
                    FROM lancamentos
                    WHERE UPPER(TRIM(lancamentos.lote)) = lotes_anteriores.lote_normalizado
                        AND data IS NOT NULL AND TRIM(data) <> ''
                ),
                date('now')
            )
        FROM (
            SELECT UPPER(TRIM(lote)) AS lote_normalizado
            FROM lancamentos
            WHERE lote IS NOT NULL AND TRIM(lote) <> ''
            UNION
            SELECT UPPER(TRIM(lote)) AS lote_normalizado
            FROM programacao_trato
            WHERE lote IS NOT NULL AND TRIM(lote) <> ''
        ) AS lotes_anteriores
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ingredientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL COLLATE NOCASE UNIQUE
        )
    """)
    cursor.executemany(
        "INSERT OR IGNORE INTO ingredientes (nome) VALUES (?)",
        [(nome,) for nome in INGREDIENTES_NUTRICAO],
    )
    conn.commit()
    conn.close()

criar_tabelas()

def listar_ingredientes_nutricao():
    conn = conectar_banco()
    ingredientes = conn.execute(
        "SELECT nome FROM ingredientes ORDER BY id"
    ).fetchall()
    conn.close()
    return [ingrediente[0] for ingrediente in ingredientes]

ingredientes_nutricao = listar_ingredientes_nutricao()
nomes_ingredientes_nutricao = ingredientes_nutricao

def peso_em_kg(quantidade):
    try:
        texto = str(quantidade).strip().replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        else:
            partes = texto.split(".")
            if len(partes) > 1 and all(len(parte) == 3 for parte in partes[1:]):
                texto = "".join(partes)
        return float(texto)
    except ValueError:
        return 1000.0

def calcular_consumo_receita_ate_data(programacao, item, data_atual):
    periodos_curva = [
        f"Dia {i * 15 + 1} ao {(i + 1) * 15}"
        for i in range(8)
    ]
    consumo_acumulado = 0.0
    receitas_item = programacao[programacao["item_racao"] == item]
    for _, receita in receitas_item.iterrows():
        indice_periodo = periodos_curva.index(receita["periodo_dias"])
        inicio_curva = datetime.strptime(
            receita["data_inicio"], "%Y-%m-%d"
        ).date()
        inicio_periodo = inicio_curva + timedelta(days=indice_periodo * 15)
        fim_periodo = inicio_periodo + timedelta(days=14)
        dias_consumidos = max(
            0, (min(data_atual, fim_periodo) - inicio_periodo).days + 1
        )
        consumo_acumulado += (
            float(receita["consumo_diario_por_cabeca"] or 0)
            * float(receita["total_animais"] or 0)
            * dias_consumidos
        )
    return consumo_acumulado

def remover_entrada_estoque_do_lancamento(cursor, lancamento):
    cursor.execute("DELETE FROM estoque WHERE lancamento_id = ?", (lancamento["id"],))
    if cursor.rowcount == 0 and lancamento["categoria"] == "Nutrição (Ração/Grãos)":
        parametros = (
            lancamento["data"],
            lancamento["lote"],
            peso_em_kg(lancamento["quantidade_peso"]),
        )
        cursor.execute(
            """
            DELETE FROM estoque
            WHERE id = (
                SELECT id FROM estoque
                WHERE data = ? AND item = ?
                    AND tipo_movimentacao = 'ENTRADA' AND lote_destino = ?
                    AND quantidade_kg = ?
                ORDER BY id LIMIT 1
            )
            """,
            (lancamento["data"], lancamento["descricao"], *parametros[1:]),
        )
        if cursor.rowcount == 0:
            cursor.execute(
                """
                DELETE FROM estoque
                WHERE id = (
                    SELECT id FROM estoque
                    WHERE data = ? AND item = 'Ração Comercial'
                        AND tipo_movimentacao = 'ENTRADA' AND lote_destino = ?
                        AND quantidade_kg = ?
                    ORDER BY id LIMIT 1
                )
                """,
                parametros,
            )

def validar_lancamento_gado(cursor, categoria, lote, sexo, numero_brinco, lancamento_id=None):
    if sexo == "Selecione" or not numero_brinco:
        return "Informe o sexo do animal e o número do brinco."

    parametros = [lote, numero_brinco]
    exclusao_lancamento = ""
    if lancamento_id is not None:
        exclusao_lancamento = " AND id <> ?"
        parametros.append(lancamento_id)

    if categoria == "Compra de Gado":
        compra_existente = cursor.execute(
            """
            SELECT sexo_animal
            FROM lancamentos
            WHERE categoria = ? AND lote = ?
                AND UPPER(TRIM(numero_brinco)) = UPPER(TRIM(?))
            """ + (" AND id <> ?" if lancamento_id is not None else "") + """
            LIMIT 1
            """,
            ("Compra de Gado", *parametros),
        ).fetchone()
        if compra_existente:
            return "Já existe uma compra com esse brinco neste lote."
        return None

    compra_existente = cursor.execute(
        """
        SELECT sexo_animal
        FROM lancamentos
        WHERE categoria = ? AND lote = ?
            AND UPPER(TRIM(numero_brinco)) = UPPER(TRIM(?))
        """ + (" AND id <> ?" if lancamento_id is not None else "") + """
        LIMIT 1
        """,
        ("Compra de Gado", *parametros),
    ).fetchone()
    if not compra_existente:
        return "Não há uma compra com esse brinco neste lote."
    if compra_existente[0] != sexo:
        return "O sexo informado não corresponde ao animal comprado com esse brinco."

    venda_existente = cursor.execute(
        """
        SELECT 1
        FROM lancamentos
        WHERE categoria = ? AND lote = ?
            AND UPPER(TRIM(numero_brinco)) = UPPER(TRIM(?))
        """ + exclusao_lancamento + """
        LIMIT 1
        """,
        ("Venda de Gado", *parametros),
    ).fetchone()
    if venda_existente:
        return "Este animal já possui uma venda registrada neste lote."
    return None

# 3. INTERFACE PRINCIPAL - ABAS OPERACIONAIS
aba_cadastro, aba_pesagens, aba_programar_trato, aba_estoque, aba_graficos, aba_resumo = st.tabs([
    "📝 Lançar e Gerenciar Lotes", 
    "⚖️ Pesagens",
    "📋 Programar Curva de Trato",
    "🌾 Controle de Estoque & Alertas",
    "📊 Análise Visual (Gráficos)", 
    "📈 Resumo e Exportação Excel"
])

# --- ABA 1: CADASTRO DE DESPESAS ---
with aba_cadastro:
    st.header("Cadastrar Movimentação por Lote")
    with st.container(border=True):
        categoria = st.selectbox(
            "Categoria",
            CATEGORIAS_LANCAMENTO,
            key="categoria_novo_lancamento",
        )
        conn_lotes = conectar_banco()
        lotes_cadastrados = [
            lote[0]
            for lote in conn_lotes.execute("SELECT nome FROM lotes ORDER BY nome")
        ]
        conn_lotes.close()
        with st.form("form_despesa", clear_on_submit=True):
            if categoria == "Cadastro de Lote":
                nome_lote = st.text_input("Nome do Lote").strip().upper()
                data_inicio_lote = st.date_input(
                    "Data de Início",
                    datetime.now(),
                    key="data_inicio_lote",
                )
            else:
                col1, col2 = st.columns(2)
                with col1:
                    data = st.date_input("Data do Registro", datetime.now(), key="data_gasto")
                    if lotes_cadastrados:
                        lote = st.selectbox(
                            "Lote",
                            lotes_cadastrados,
                            key="lote_novo_lancamento",
                        )
                    else:
                        lote = None
                        st.warning(
                            "Cadastre um lote antes de registrar uma movimentação."
                        )
                with col2:
                    if categoria == "Nutrição (Ração/Grãos)":
                        descricao = st.selectbox(
                            "Ingrediente",
                            nomes_ingredientes_nutricao,
                            key="ingrediente_compra",
                        )
                        st.caption(
                            "Cadastre ou exclua ingredientes em "
                            "“Programar Curva de Trato” > “Gerenciar ingredientes”."
                        )
                    else:
                        descricao = st.text_input("Descrição Detalhada", placeholder="Ex: Compra de insumos ou serviço")
                    if categoria in ("Compra de Gado", "Venda de Gado"):
                        sexo_animal = st.selectbox(
                            "Sexo do animal",
                            ["Selecione", "Macho", "Fêmea"],
                            key="sexo_animal_novo",
                        )
                        numero_brinco = st.text_input(
                            "Número do brinco (identificação)",
                            key="numero_brinco_novo",
                        ).strip().upper()
                    else:
                        sexo_animal = None
                        numero_brinco = None
                    qtd = st.text_input("Quantidade / Volume (Kg)", value="10000")
                    valor = st.number_input("Valor Total (R$)", min_value=0.0, format="%.2f")

            botao_salvar = st.form_submit_button(
                "Cadastrar Lote" if categoria == "Cadastro de Lote"
                else "Salvar no Banco de Dados (SQL)",
                disabled=(
                    categoria != "Cadastro de Lote" and not lotes_cadastrados
                ),
            )
            if botao_salvar:
                if categoria == "Cadastro de Lote":
                    if not nome_lote:
                        st.error("Informe o nome do lote.")
                    else:
                        conn = conectar_banco()
                        cursor = conn.cursor()
                        cursor.execute(
                            "INSERT OR IGNORE INTO lotes (nome, data_inicio) VALUES (?, ?)",
                            (nome_lote, data_inicio_lote.strftime("%Y-%m-%d")),
                        )
                        if cursor.rowcount == 0:
                            conn.close()
                            st.error("Já existe um lote com esse nome.")
                        else:
                            conn.commit()
                            conn.close()
                            st.success("Lote cadastrado com sucesso!")
                            st.rerun()
                else:
                    conn = conectar_banco()
                    cursor = conn.cursor()
                    erro_gado = (
                        validar_lancamento_gado(
                            cursor,
                            categoria,
                            lote,
                            sexo_animal,
                            numero_brinco,
                        )
                        if categoria in ("Compra de Gado", "Venda de Gado")
                        else None
                    )
                    if erro_gado:
                        conn.close()
                        st.error(erro_gado)
                    else:
                        cursor.execute(
                            """
                            INSERT INTO lancamentos (
                                data, lote, categoria, descricao, quantidade_peso,
                                valor_total, sexo_animal, numero_brinco
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                data.strftime("%Y-%m-%d"),
                                lote,
                                categoria,
                                descricao,
                                qtd,
                                valor,
                                sexo_animal if categoria in ("Compra de Gado", "Venda de Gado") else None,
                                numero_brinco if categoria in ("Compra de Gado", "Venda de Gado") else None,
                            )
                        )
                        lancamento_id = cursor.lastrowid
                        if categoria == "Nutrição (Ração/Grãos)":
                            cursor.execute(
                                "INSERT INTO estoque (data, item, tipo_movimentacao, quantidade_kg, lote_destino, lancamento_id) VALUES (?, ?, 'ENTRADA', ?, ?, ?)",
                                (data.strftime("%Y-%m-%d"), descricao, peso_em_kg(qtd), lote, lancamento_id),
                            )
                        conn.commit()
                        conn.close()
                        st.success("Dados salvos com sucesso!")
                        st.rerun()

    conn = conectar_banco()
    df_lotes = pd.read_sql_query(
        "SELECT nome AS 'Lote', data_inicio AS 'Data de início' FROM lotes ORDER BY nome",
        conn,
    )
    conn.close()
    if not df_lotes.empty:
        st.subheader("📋 Lotes cadastrados")
        st.dataframe(df_lotes, width="stretch", hide_index=True)

    st.subheader("📋 Histórico Financeiro")
    conn = conectar_banco()
    df_todos = pd.read_sql_query(
        """
        SELECT id, data, lote, categoria, descricao, sexo_animal AS 'Sexo',
            numero_brinco AS 'Nº do brinco', quantidade_peso AS 'Qtd',
            valor_total AS 'Valor (R$)'
        FROM lancamentos
        ORDER BY data DESC
        """,
        conn,
    )
    conn.close()
    if not df_todos.empty:
        st.dataframe(df_todos, use_container_width=True, hide_index=True)
        lancamentos = df_todos.to_dict("records")
        lancamentos_por_id = {lancamento["id"]: lancamento for lancamento in lancamentos}
        rotulos_lancamentos = {
            lancamento["id"]: (
                f"#{lancamento['id']} | {lancamento['data']} | {lancamento['lote']} | "
                f"{lancamento['categoria']} | {lancamento['descricao'] or 'Sem descrição'}"
            )
            for lancamento in lancamentos
        }
        lancamento_selecionado = st.selectbox(
            "Selecione um lançamento para corrigir",
            options=list(lancamentos_por_id),
            format_func=lambda lancamento_id: rotulos_lancamentos[lancamento_id],
            key="lancamento_selecionado",
        )
        col_editar, col_excluir = st.columns(2)
        with col_editar:
            if st.button("✏️ Editar lançamento", key="editar_lancamento"):
                st.session_state["lancamento_em_edicao"] = lancamento_selecionado
                st.session_state["lancamento_para_excluir"] = None
                st.rerun()
        with col_excluir:
            if st.button("🗑️ Excluir lançamento", key="excluir_lancamento"):
                st.session_state["lancamento_para_excluir"] = lancamento_selecionado
                st.session_state["lancamento_em_edicao"] = None
                st.rerun()

        conn = conectar_banco()
        cursor = conn.cursor()
        if st.session_state.get("lancamento_para_excluir") == lancamento_selecionado:
            lancamento = cursor.execute(
                "SELECT * FROM lancamentos WHERE id = ?", (lancamento_selecionado,)
            ).fetchone()
            if lancamento:
                pesagens_vinculadas = (
                    cursor.execute(
                        "SELECT COUNT(*) FROM pesagens WHERE lancamento_id = ?",
                        (lancamento_selecionado,),
                    ).fetchone()[0]
                    if lancamento[3] == "Compra de Gado" else 0
                )
                aviso_pesagens = (
                    " As pesagens vinculadas também serão excluídas."
                    if pesagens_vinculadas else ""
                )
                st.warning(
                    f"Confirma excluir o lançamento #{lancamento_selecionado}?"
                    f"{aviso_pesagens}"
                )
                col_confirmar, col_cancelar = st.columns(2)
                with col_confirmar:
                    confirmar_exclusao = st.button("Confirmar exclusão", key="confirmar_exclusao")
                with col_cancelar:
                    cancelar_exclusao = st.button("Cancelar", key="cancelar_exclusao")
                if confirmar_exclusao:
                    dados_lancamento = dict(zip(
                        ("id", "data", "lote", "categoria", "descricao", "quantidade_peso", "valor_total"),
                        lancamento,
                    ))
                    remover_entrada_estoque_do_lancamento(cursor, dados_lancamento)
                    cursor.execute(
                        "DELETE FROM pesagens WHERE lancamento_id = ?",
                        (lancamento_selecionado,),
                    )
                    cursor.execute("DELETE FROM lancamentos WHERE id = ?", (lancamento_selecionado,))
                    conn.commit()
                    conn.close()
                    st.session_state["lancamento_para_excluir"] = None
                    st.success("Lançamento excluído com sucesso.")
                    st.rerun()
                if cancelar_exclusao:
                    conn.close()
                    st.session_state["lancamento_para_excluir"] = None
                    st.rerun()

        if st.session_state.get("lancamento_em_edicao") == lancamento_selecionado:
            lancamento = cursor.execute(
                "SELECT * FROM lancamentos WHERE id = ?", (lancamento_selecionado,)
            ).fetchone()
            if lancamento:
                colunas_lancamento = [coluna[0] for coluna in cursor.description]
                lancamento = dict(zip(colunas_lancamento, lancamento))
                categoria_edicao = st.selectbox(
                    "Categoria",
                    CATEGORIAS_LANCAMENTO,
                    index=CATEGORIAS_LANCAMENTO.index(lancamento["categoria"]),
                    key=f"categoria_edicao_{lancamento_selecionado}",
                )
                with st.form(f"form_editar_lancamento_{lancamento_selecionado}"):
                    st.subheader(f"Editar lançamento #{lancamento_selecionado}")
                    data_edicao = st.date_input(
                        "Data do Registro",
                        datetime.strptime(lancamento["data"], "%Y-%m-%d").date(),
                        key=f"data_edicao_{lancamento_selecionado}",
                    )
                    opcoes_lote_edicao = list(lotes_cadastrados)
                    if lancamento["lote"] and lancamento["lote"] not in opcoes_lote_edicao:
                        opcoes_lote_edicao.insert(0, lancamento["lote"])
                    lote_edicao = st.selectbox(
                        "Lote",
                        options=opcoes_lote_edicao,
                        index=opcoes_lote_edicao.index(lancamento["lote"])
                        if lancamento["lote"] in opcoes_lote_edicao else 0,
                        key=f"lote_edicao_{lancamento_selecionado}",
                    )
                    if categoria_edicao == "Nutrição (Ração/Grãos)":
                        opcoes_ingrediente_edicao = list(nomes_ingredientes_nutricao)
                        if lancamento["descricao"] and lancamento["descricao"] not in opcoes_ingrediente_edicao:
                            opcoes_ingrediente_edicao.append(lancamento["descricao"])
                        descricao_edicao = st.selectbox(
                            "Ingrediente",
                            opcoes_ingrediente_edicao,
                            index=opcoes_ingrediente_edicao.index(lancamento["descricao"])
                            if lancamento["descricao"] in opcoes_ingrediente_edicao else 0,
                            key=f"ingrediente_edicao_{lancamento_selecionado}",
                        )
                    else:
                        descricao_edicao = st.text_input(
                            "Descrição Detalhada",
                            value=lancamento["descricao"] or "",
                            key=f"descricao_edicao_{lancamento_selecionado}",
                        )
                    if categoria_edicao in ("Compra de Gado", "Venda de Gado"):
                        opcoes_sexo = ["Selecione", "Macho", "Fêmea"]
                        sexo_salvo = lancamento.get("sexo_animal")
                        sexo_edicao = st.selectbox(
                            "Sexo do animal",
                            opcoes_sexo,
                            index=opcoes_sexo.index(sexo_salvo)
                            if sexo_salvo in opcoes_sexo else 0,
                            key=f"sexo_animal_edicao_{lancamento_selecionado}",
                        )
                        numero_brinco_edicao = st.text_input(
                            "Número do brinco (identificação)",
                            value=lancamento.get("numero_brinco") or "",
                            key=f"numero_brinco_edicao_{lancamento_selecionado}",
                        ).strip().upper()
                    else:
                        sexo_edicao = None
                        numero_brinco_edicao = None
                    qtd_edicao = st.text_input(
                        "Quantidade / Volume (Kg)",
                        value=lancamento["quantidade_peso"] or "",
                        key=f"qtd_edicao_{lancamento_selecionado}",
                    )
                    valor_edicao = st.number_input(
                        "Valor Total (R$)",
                        min_value=0.0,
                        value=float(lancamento["valor_total"] or 0),
                        format="%.2f",
                        key=f"valor_edicao_{lancamento_selecionado}",
                    )
                    col_salvar, col_cancelar = st.columns(2)
                    with col_salvar:
                        salvar_edicao = st.form_submit_button("Salvar alterações")
                    with col_cancelar:
                        cancelar_edicao = st.form_submit_button("Cancelar")
                if salvar_edicao:
                    erro_gado_edicao = (
                        validar_lancamento_gado(
                            cursor,
                            categoria_edicao,
                            lote_edicao,
                            sexo_edicao,
                            numero_brinco_edicao,
                            lancamento_id=lancamento_selecionado,
                        )
                        if categoria_edicao in ("Compra de Gado", "Venda de Gado")
                        else None
                    )
                    pesagens_existentes = cursor.execute(
                        """
                        SELECT MIN(data)
                        FROM pesagens
                        WHERE lancamento_id = ?
                        """,
                        (lancamento_selecionado,),
                    ).fetchone()[0]
                    if pesagens_existentes:
                        if (
                            categoria_edicao != "Compra de Gado"
                            or lote_edicao != lancamento["lote"]
                            or numero_brinco_edicao
                            != str(lancamento.get("numero_brinco") or "").strip().upper()
                        ):
                            erro_gado_edicao = (
                                "Não é possível alterar o lote, o brinco ou a categoria "
                                "de uma compra que já possui pesagens."
                            )
                        elif data_edicao.strftime("%Y-%m-%d") > pesagens_existentes:
                            erro_gado_edicao = (
                                "A data da compra não pode ser posterior às pesagens "
                                "já cadastradas."
                            )
                    if erro_gado_edicao:
                        st.error(erro_gado_edicao)
                    else:
                        remover_entrada_estoque_do_lancamento(cursor, lancamento)
                        cursor.execute(
                            """
                            UPDATE lancamentos
                            SET data = ?, lote = ?, categoria = ?, descricao = ?,
                                quantidade_peso = ?, valor_total = ?, sexo_animal = ?,
                                numero_brinco = ?
                            WHERE id = ?
                            """,
                            (
                                data_edicao.strftime("%Y-%m-%d"),
                                lote_edicao,
                                categoria_edicao,
                                descricao_edicao,
                                qtd_edicao,
                                valor_edicao,
                                sexo_edicao if categoria_edicao in ("Compra de Gado", "Venda de Gado") else None,
                                numero_brinco_edicao if categoria_edicao in ("Compra de Gado", "Venda de Gado") else None,
                                lancamento_selecionado,
                            ),
                        )
                        if categoria_edicao == "Nutrição (Ração/Grãos)":
                            cursor.execute(
                                """
                                INSERT INTO estoque (data, item, tipo_movimentacao, quantidade_kg, lote_destino, lancamento_id)
                                VALUES (?, ?, 'ENTRADA', ?, ?, ?)
                                """,
                                (
                                    data_edicao.strftime("%Y-%m-%d"),
                                    descricao_edicao,
                                    peso_em_kg(qtd_edicao),
                                    lote_edicao,
                                    lancamento_selecionado,
                                ),
                            )
                        conn.commit()
                        conn.close()
                        st.session_state["lancamento_em_edicao"] = None
                        st.success("Lançamento atualizado com sucesso.")
                        st.rerun()
                if cancelar_edicao:
                    conn.close()
                    st.session_state["lancamento_em_edicao"] = None
                    st.rerun()
        conn.close()

# --- ABA 2: CADASTRO E HISTÓRICO DE PESAGENS ---
with aba_pesagens:
    st.header("Pesagens")
    conn_pesagens = conectar_banco()
    lotes_pesagem = [
        row[0]
        for row in conn_pesagens.execute(
            """
            SELECT DISTINCT lote
            FROM lancamentos
            WHERE categoria = 'Compra de Gado'
                AND lote IS NOT NULL AND TRIM(lote) <> ''
                AND numero_brinco IS NOT NULL AND TRIM(numero_brinco) <> ''
                AND date(data) <= date('now', 'localtime')
                AND NOT EXISTS (
                    SELECT 1
                    FROM lancamentos AS venda
                    WHERE venda.categoria = 'Venda de Gado'
                        AND venda.lote = lancamentos.lote
                        AND UPPER(TRIM(venda.numero_brinco)) =
                            UPPER(TRIM(lancamentos.numero_brinco))
                )
            ORDER BY lote
            """
        )
    ]
    conn_pesagens.close()

    if lotes_pesagem:
        lote_pesagem = st.selectbox(
            "Lote",
            lotes_pesagem,
            key="lote_cadastro_pesagem",
        )
        conn_pesagens = conectar_banco()
        animais_pesagem = conn_pesagens.execute(
            """
            SELECT compra.id, compra.numero_brinco, compra.data,
                compra.quantidade_peso
            FROM lancamentos AS compra
            WHERE compra.categoria = 'Compra de Gado'
                AND compra.lote = ?
                AND compra.numero_brinco IS NOT NULL
                AND TRIM(compra.numero_brinco) <> ''
                AND date(compra.data) <= date('now', 'localtime')
                AND NOT EXISTS (
                    SELECT 1
                    FROM lancamentos AS venda
                    WHERE venda.categoria = 'Venda de Gado'
                        AND venda.lote = compra.lote
                        AND UPPER(TRIM(venda.numero_brinco)) =
                            UPPER(TRIM(compra.numero_brinco))
                )
            ORDER BY UPPER(TRIM(compra.numero_brinco)), compra.id
            """,
            (lote_pesagem,),
        ).fetchall()
        conn_pesagens.close()

        if animais_pesagem:
            animais_por_id = {animal[0]: animal for animal in animais_pesagem}
            id_animal_pesagem = st.selectbox(
                "Número do brinco",
                options=list(animais_por_id),
                format_func=lambda animal_id: (
                    f"Brinco {animais_por_id[animal_id][1]} "
                    f"(compra em {animais_por_id[animal_id][2]})"
                ),
                key=f"animal_cadastro_pesagem_{lote_pesagem}",
            )
            animal_pesagem = animais_por_id[id_animal_pesagem]
            data_compra_pesagem = datetime.fromisoformat(animal_pesagem[2]).date()

            with st.form("form_cadastrar_pesagem", clear_on_submit=True):
                data_pesagem = st.date_input(
                    "Data da pesagem",
                    value=datetime.now().date(),
                    min_value=data_compra_pesagem,
                    max_value=datetime.now().date(),
                    key=f"data_pesagem_{id_animal_pesagem}",
                )
                peso_pesagem = st.number_input(
                    "Peso do animal (Kg)",
                    min_value=0.1,
                    value=0.1,
                    step=1.0,
                    format="%.1f",
                    key=f"peso_pesagem_{id_animal_pesagem}",
                )
                salvar_pesagem = st.form_submit_button("Salvar pesagem")

            if salvar_pesagem:
                conn_pesagens = conectar_banco()
                try:
                    conn_pesagens.execute(
                        """
                        INSERT INTO pesagens (lancamento_id, data, peso_kg)
                        VALUES (?, ?, ?)
                        """,
                        (
                            id_animal_pesagem,
                            data_pesagem.strftime("%Y-%m-%d"),
                            peso_pesagem,
                        ),
                    )
                    conn_pesagens.commit()
                    st.success("Pesagem salva com sucesso.")
                except sqlite3.IntegrityError:
                    st.error("Já existe uma pesagem deste animal nessa data.")
                finally:
                    conn_pesagens.close()

            conn_pesagens = conectar_banco()
            pesagens_animal = conn_pesagens.execute(
                """
                SELECT id, data, peso_kg
                FROM pesagens
                WHERE lancamento_id = ?
                ORDER BY data, id
                """,
                (id_animal_pesagem,),
            ).fetchall()
            conn_pesagens.close()

            if pesagens_animal:
                st.subheader("Pesagens cadastradas")
                st.caption("Selecione uma ou mais linhas para excluir.")
                chave_selecao_pesagens = f"selecao_pesagens_{id_animal_pesagem}"
                selecao_pesagens = st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "ID": id_pesagem,
                                "Data": data_registro,
                                "Peso (Kg)": float(peso_registro),
                            }
                            for id_pesagem, data_registro, peso_registro in pesagens_animal
                        ]
                    ),
                    hide_index=True,
                    column_config={"ID": None},
                    on_select="rerun",
                    selection_mode="multi-row",
                    key=chave_selecao_pesagens,
                    alt="Pesagens cadastradas para o animal selecionado",
                )
                indices_selecionados = selecao_pesagens.selection.rows
                ids_pesagens_selecionadas = [
                    pesagens_animal[indice][0]
                    for indice in indices_selecionados
                    if 0 <= indice < len(pesagens_animal)
                ]

                if st.button(
                    "Excluir pesagens selecionadas",
                    key=f"excluir_pesagens_{id_animal_pesagem}",
                    disabled=not ids_pesagens_selecionadas,
                ):
                    st.session_state["pesagens_para_excluir"] = {
                        "animal_id": id_animal_pesagem,
                        "ids": ids_pesagens_selecionadas,
                    }
                    st.rerun()

                exclusao_pendente = st.session_state.get("pesagens_para_excluir")
                if exclusao_pendente and exclusao_pendente["animal_id"] == id_animal_pesagem:
                    quantidade_exclusao = len(exclusao_pendente["ids"])
                    st.warning(
                        f"Confirma excluir {quantidade_exclusao} "
                        f"pesagem(ns) selecionada(s)?"
                    )
                    col_confirmar_pesagens, col_cancelar_pesagens = st.columns(2)
                    with col_confirmar_pesagens:
                        confirmar_exclusao_pesagens = st.button(
                            "Confirmar exclusão",
                            key=f"confirmar_exclusao_pesagens_{id_animal_pesagem}",
                        )
                    with col_cancelar_pesagens:
                        cancelar_exclusao_pesagens = st.button(
                            "Cancelar",
                            key=f"cancelar_exclusao_pesagens_{id_animal_pesagem}",
                        )

                    if confirmar_exclusao_pesagens:
                        conn_pesagens = conectar_banco()
                        try:
                            placeholders = ", ".join(
                                "?" for _ in exclusao_pendente["ids"]
                            )
                            cursor_pesagens = conn_pesagens.execute(
                                f"""
                                DELETE FROM pesagens
                                WHERE lancamento_id = ? AND id IN ({placeholders})
                                """,
                                [
                                    exclusao_pendente["animal_id"],
                                    *exclusao_pendente["ids"],
                                ],
                            )
                            conn_pesagens.commit()
                            quantidade_excluida = cursor_pesagens.rowcount
                        finally:
                            conn_pesagens.close()
                        st.session_state["pesagens_para_excluir"] = None
                        st.success(
                            f"{quantidade_excluida} pesagem(ns) excluída(s) com sucesso."
                        )
                        st.rerun()

                    if cancelar_exclusao_pesagens:
                        st.session_state["pesagens_para_excluir"] = None
                        st.rerun()
            else:
                st.info("Este animal ainda não possui pesagens cadastradas.")

            peso_compra_pesagem = peso_em_kg(animal_pesagem[3])
            historico_pesagens = [{
                "Data": animal_pesagem[2],
                "Peso (Kg)": peso_compra_pesagem,
                "Ganho desde a pesagem anterior (Kg)": None,
                "Ganho médio diário desde a compra (Kg/dia)": None,
            }]
            data_anterior = data_compra_pesagem
            peso_anterior = peso_compra_pesagem
            for _, data_registro, peso_registro in pesagens_animal:
                data_registro_dt = datetime.fromisoformat(data_registro).date()
                dias_desde_pesagem = (data_registro_dt - data_anterior).days
                ganho_registro = float(peso_registro) - peso_anterior
                dias_desde_compra = (data_registro_dt - data_compra_pesagem).days
                historico_pesagens.append(
                    {
                        "Data": data_registro,
                        "Peso (Kg)": float(peso_registro),
                        "Ganho desde a pesagem anterior (Kg)": ganho_registro,
                        "Ganho médio diário desde a compra (Kg/dia)": (
                            (float(peso_registro) - peso_compra_pesagem)
                            / dias_desde_compra
                            if dias_desde_compra > 0 else None
                        ),
                    }
                )
                data_anterior = data_registro_dt
                peso_anterior = float(peso_registro)

            if pesagens_animal:
                ultima_pesagem = pesagens_animal[-1]
                data_ultima_pesagem = datetime.fromisoformat(ultima_pesagem[1]).date()
                dias_desde_compra = (data_ultima_pesagem - data_compra_pesagem).days
                ganho_total = float(ultima_pesagem[2]) - peso_compra_pesagem
                col_peso_atual, col_ganho_total, col_gmd = st.columns(3)
                col_peso_atual.metric("Peso mais recente", f"{float(ultima_pesagem[2]):,.1f} Kg")
                col_ganho_total.metric("Ganho desde a compra", f"{ganho_total:,.1f} Kg")
                col_gmd.metric(
                    "Ganho médio diário desde a compra",
                    f"{ganho_total / dias_desde_compra:,.3f} Kg/dia"
                    if dias_desde_compra > 0 else "—",
                )
            st.subheader(f"Histórico — brinco {animal_pesagem[1]}")
            st.dataframe(
                pd.DataFrame(historico_pesagens),
                hide_index=True,
                alt="Histórico de peso desde a compra do animal",
            )
        else:
            st.info("Não há animais ativos com brinco cadastrado neste lote.")
    else:
        st.info("Cadastre a compra de animais com lote e número de brinco para registrar pesagens.")

# --- ABA 2: PROGRAMAR CURVA DE TRATO AUTOMÁTICA & CRONOGRAMA ---
with aba_programar_trato:
    st.header("⚙️ Planejador de Nutrição e Consumo Automatizado")
    conn_lotes_receita = conectar_banco()
    lotes_receita = conn_lotes_receita.execute(
        "SELECT nome, data_inicio FROM lotes ORDER BY nome"
    ).fetchall()
    conn_lotes_receita.close()
    if lotes_receita:
        lotes_por_nome = {nome: data_inicio for nome, data_inicio in lotes_receita}
        lote_trato = st.selectbox(
            "Para qual lote é essa receita?",
            options=list(lotes_por_nome),
            key="lote_trato_selecionado",
        )
        data_inicio_lote = datetime.fromisoformat(lotes_por_nome[lote_trato]).date()
    else:
        lote_trato = None
        data_inicio_lote = None
        st.warning("Cadastre um lote na tela de cadastro antes de programar uma receita.")

    conn_animais = conectar_banco()
    total_bois = conn_animais.execute(
        """
        SELECT COALESCE(SUM(
            CASE
                WHEN categoria = 'Compra de Gado' THEN 1
                WHEN categoria = 'Venda de Gado' THEN -1
                ELSE 0
            END
        ), 0)
        FROM lancamentos
        WHERE lote = ? AND categoria IN (?, ?)
        """,
        (lote_trato, "Compra de Gado", "Venda de Gado"),
    ).fetchone()[0]
    conn_animais.execute(
        """
        UPDATE programacao_trato
        SET total_animais = ?
        WHERE lote = ? AND total_animais IS NOT ?
        """,
        (total_bois, lote_trato, total_bois),
    )
    conn_animais.commit()
    conn_animais.close()
    with st.expander("Gerenciar ingredientes"):
        st.caption(
            "Cadastre ingredientes pelo nome ou exclua um ingrediente selecionado."
        )

        with st.form("form_novo_ingrediente", clear_on_submit=True):
            st.subheader("Cadastrar ingrediente")
            novo_ingrediente = st.text_input("Nome do ingrediente").strip()
            cadastrar_ingrediente = st.form_submit_button("Cadastrar ingrediente")
        if cadastrar_ingrediente:
            if not novo_ingrediente:
                st.error("Informe o nome do ingrediente.")
            elif any(
                nome.casefold() == novo_ingrediente.casefold()
                for nome in ingredientes_nutricao
            ):
                st.error("Já existe um ingrediente com esse nome.")
            else:
                conn = conectar_banco()
                conn.execute(
                    "INSERT INTO ingredientes (nome) VALUES (?)",
                    (novo_ingrediente,),
                )
                conn.commit()
                conn.close()
                st.success(f"Ingrediente {novo_ingrediente} cadastrado.")
                st.rerun()

        if ingredientes_nutricao:
            st.subheader("Excluir ingrediente")
            ingrediente_para_gerenciar = st.selectbox(
                "Ingrediente cadastrado",
                nomes_ingredientes_nutricao,
                key="ingrediente_para_gerenciar",
            )
            if st.button("Excluir ingrediente", key="solicitar_exclusao_ingrediente"):
                st.session_state["ingrediente_pendente_exclusao_catalogo"] = ingrediente_para_gerenciar
                st.rerun()

            if st.session_state.get("ingrediente_pendente_exclusao_catalogo") == ingrediente_para_gerenciar:
                st.warning(f"Confirma excluir o ingrediente {ingrediente_para_gerenciar}?")
                col_confirmar_ingrediente, col_cancelar_ingrediente = st.columns(2)
                with col_confirmar_ingrediente:
                    confirmar_exclusao_catalogo = st.button(
                        "Confirmar exclusão",
                        key="confirmar_exclusao_catalogo",
                    )
                with col_cancelar_ingrediente:
                    cancelar_exclusao_catalogo = st.button(
                        "Cancelar",
                        key="cancelar_exclusao_catalogo",
                    )
                if confirmar_exclusao_catalogo:
                    conn = conectar_banco()
                    cursor = conn.cursor()
                    saldo_estoque_ingrediente = cursor.execute(
                        """
                        SELECT COALESCE(
                            SUM(
                                CASE
                                    WHEN tipo_movimentacao = 'ENTRADA' THEN quantidade_kg
                                    WHEN tipo_movimentacao = 'SAÍDA' THEN -quantidade_kg
                                    WHEN tipo_movimentacao = 'AJUSTE' THEN quantidade_kg
                                    ELSE 0
                                END
                            ),
                            0
                        )
                        FROM estoque
                        WHERE item = ?
                        """,
                        (ingrediente_para_gerenciar,),
                    ).fetchone()[0] or 0
                    if len(ingredientes_nutricao) <= 1:
                        conn.close()
                        st.error("Cadastre outro ingrediente antes de excluir o último.")
                    elif abs(saldo_estoque_ingrediente) > 0.000001:
                        conn.close()
                        st.error(
                            f"Não é possível excluir: o ingrediente ainda tem "
                            f"{saldo_estoque_ingrediente:,.3f} Kg em estoque."
                        )
                    else:
                        cursor.execute(
                            "DELETE FROM ingredientes WHERE nome = ?",
                            (ingrediente_para_gerenciar,),
                        )
                        conn.commit()
                        conn.close()
                        st.session_state["ingrediente_pendente_exclusao_catalogo"] = None
                        st.success("Ingrediente excluído.")
                        st.rerun()
                    st.session_state["ingrediente_pendente_exclusao_catalogo"] = None
                if cancelar_exclusao_catalogo:
                    st.session_state["ingrediente_pendente_exclusao_catalogo"] = None
                    st.rerun()

    st.subheader("Defina a receita e o consumo diário por cabeça a cada 15 dias")
    
    col_p1, col_p2 = st.columns([1, 2])
    with col_p1:
        st.metric("Quantidade de animais no lote", total_bois)
    conn_receita = conectar_banco()
    df_receita_salva = pd.read_sql_query(
        """
        SELECT item_racao, periodo_dias, consumo_diario_por_cabeca,
            total_animais, data_inicio
        FROM programacao_trato
        WHERE lote = ?
        """,
        conn_receita,
        params=(lote_trato,),
    )
    conn_receita.close()
    if total_bois <= 0:
        st.warning(
            "Registre as compras de gado deste lote para calcular a curva de trato. "
            "Cada compra adiciona um animal e cada venda reduz essa quantidade."
        )

    st.divider()
    conn_receita = conectar_banco()
    saldos_receita = pd.read_sql_query(
        """
        SELECT item,
            SUM(CASE WHEN tipo_movimentacao = 'ENTRADA' THEN quantidade_kg
                     WHEN tipo_movimentacao = 'SAÍDA' THEN -quantidade_kg
                     WHEN tipo_movimentacao = 'AJUSTE' THEN quantidade_kg
                     ELSE 0 END) AS saldo_kg
        FROM estoque
        GROUP BY item
        """,
        conn_receita,
    )
    conn_receita.close()
    saldo_por_ingrediente = dict(zip(saldos_receita["item"], saldos_receita["saldo_kg"]))

    st.caption("Estoque comprado disponível para cada ingrediente:")
    st.dataframe(
        pd.DataFrame([
            {"Ingrediente": ingrediente, "Disponível (Kg)": saldo_por_ingrediente.get(ingrediente, 0) or 0}
            for ingrediente in ingredientes_nutricao
        ]),
        hide_index=True,
    )

    ingredientes_receita = ingredientes_nutricao
    ingrediente_selecionado = st.pills(
        "Escolha do ingrediente",
        options=ingredientes_receita,
        selection_mode="single",
        default=ingredientes_receita[0],
        key=f"ingrediente_receita_{lote_trato}",
        help="Selecione o ingrediente e informe seu consumo diário para cada quinzena."
    )
    with col_p2:
        data_inicio_confinamento = st.date_input(
            "Data de Início dos 120 dias",
            value=data_inicio_lote,
            key=f"data_inicio_receita_{lote_trato}_{ingrediente_selecionado}",
            disabled=not lote_trato,
        )
    ingredientes_cadastrados = set(df_receita_salva["item_racao"])
    ingrediente_ja_salvo = ingrediente_selecionado in ingredientes_cadastrados
    st.caption(f"Ingrediente selecionado: **{ingrediente_selecionado}**")
    if ingrediente_ja_salvo:
        st.info("Este ingrediente já tem uma receita neste lote. Use “Alterar Receita” para atualizá-la.")

    st.write("💡 **Configure o consumo diário por boi (em Kg) para cada quinzena:**")

    valores_padrao_quinzenas = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.0]
    consumo_salvo_por_periodo = {
        row["periodo_dias"]: float(row["consumo_diario_por_cabeca"] or 0)
        for _, row in df_receita_salva[
            df_receita_salva["item_racao"] == ingrediente_selecionado
        ].iterrows()
    }
    valores_quinzenas = [
        consumo_salvo_por_periodo.get(
            f"Dia {indice * 15 + 1} ao {(indice + 1) * 15}",
            valor_padrao,
        )
        for indice, valor_padrao in enumerate(valores_padrao_quinzenas)
    ]
    col_q1, col_q2, col_q3, col_q4 = st.columns(4)
    with col_q1:
        q1 = st.number_input(
            "Dia 01 ao 15 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[0],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q1",
        )
        q2 = st.number_input(
            "Dia 16 ao 30 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[1],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q2",
        )
    with col_q2:
        q3 = st.number_input(
            "Dia 31 ao 45 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[2],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q3",
        )
        q4 = st.number_input(
            "Dia 46 ao 60 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[3],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q4",
        )
    with col_q3:
        q5 = st.number_input(
            "Dia 61 ao 75 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[4],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q5",
        )
        q6 = st.number_input(
            "Dia 76 ao 90 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[5],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q6",
        )
    with col_q4:
        q7 = st.number_input(
            "Dia 91 ao 105 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[6],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q7",
        )
        q8 = st.number_input(
            "Dia 106 ao 120 (Kg/boi/dia)",
            min_value=0.0,
            value=valores_quinzenas[7],
            step=0.5,
            key=f"consumo_receita_{lote_trato}_{ingrediente_selecionado}_q8",
        )

    quinzenas = [q1, q2, q3, q4, q5, q6, q7, q8]

    def salvar_receita(gerar_saidas_no_estoque: bool):
        if not lote_trato:
            st.error("Cadastre e selecione um lote antes de salvar a receita.")
            return
        if total_bois <= 0:
            st.error("Não há animais comprados registrados neste lote.")
            return
        if data_inicio_confinamento is None:
            st.error("Informe a data de início da receita.")
            return
        if ingrediente_selecionado not in ingredientes_nutricao:
            st.error("Selecione um ingrediente cadastrado para salvar.")
            return

        if not gerar_saidas_no_estoque:
            conn = conectar_banco()
            receita_existente = conn.execute(
                "SELECT 1 FROM programacao_trato WHERE lote = ? AND item_racao = ? LIMIT 1",
                (lote_trato, ingrediente_selecionado),
            ).fetchone()
            conn.close()
            if receita_existente:
                st.error(
                    f"O ingrediente **{ingrediente_selecionado}** já possui uma receita "
                    f"no lote **{lote_trato}**. Use “Alterar Receita” para atualizá-la."
                )
                return

        conn = conectar_banco()
        cursor = conn.cursor()

        if gerar_saidas_no_estoque:
            cursor.execute("DELETE FROM programacao_trato WHERE lote = ? AND item_racao = ?", (lote_trato, ingrediente_selecionado))
            cursor.execute("DELETE FROM estoque WHERE lote_destino = ? AND tipo_movimentacao = 'SAÍDA' AND item = ?", (lote_trato, ingrediente_selecionado))

        total_geral_kg = 0
        for i, consumo_cabeca in enumerate(quinzenas):
            periodo_nome = f"Dia {i*15+1} ao {(i+1)*15}"
            consumo_diario_lote = consumo_cabeca * total_bois
            consumo_quinzenal_lote = consumo_diario_lote * 15
            total_geral_kg += consumo_quinzenal_lote

            cursor.execute("""
                INSERT INTO programacao_trato (lote, item_racao, periodo_dias, consumo_diario_por_cabeca, total_animais, data_inicio)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (lote_trato, ingrediente_selecionado, periodo_nome, consumo_cabeca, total_bois, data_inicio_confinamento.strftime("%Y-%m-%d")))

            if gerar_saidas_no_estoque:
                data_vencimento_trato = data_inicio_confinamento + timedelta(days=(i * 15) + 7)
                cursor.execute("""
                    INSERT INTO estoque (data, item, tipo_movimentacao, quantidade_kg, lote_destino)
                    VALUES (?, ?, 'SAÍDA', ?, ?)
                """, (data_vencimento_trato.strftime("%Y-%m-%d"), ingrediente_selecionado, consumo_quinzenal_lote, lote_trato))

        conn.commit()
        conn.close()

        if gerar_saidas_no_estoque:
            st.success(f"🔥 Receita atualizada com sucesso! Total planejado: **{total_geral_kg:,.1f} Kg** por lote, com o ingrediente **{ingrediente_selecionado}** calculado conforme a receita atual.")
        else:
            st.success(
                f"💾 Consumo de **{ingrediente_selecionado}** salvo para o lote "
                f"**{lote_trato}**."
            )
        st.rerun()

    col_acoes_1, col_acoes_2, col_acoes_3 = st.columns(3)
    with col_acoes_1:
        botao_salvar = st.button(
            "💾 Salvar Receita",
            key="salvar_receita",
            disabled=not lote_trato or ingrediente_ja_salvo or total_bois <= 0,
        )
    with col_acoes_2:
        botao_atualizar = st.button(
            "✏️ Alterar Receita",
            key="alterar_receita",
            disabled=not lote_trato or not ingrediente_ja_salvo or total_bois <= 0,
        )
    with col_acoes_3:
        botao_apagar = st.button(
            "🗑️ Excluir ingrediente",
            key="apagar_receita",
            disabled=not lote_trato or not ingrediente_ja_salvo,
        )

    if botao_salvar:
        salvar_receita(gerar_saidas_no_estoque=False)

    if botao_apagar:
        st.session_state["ingrediente_pendente_exclusao"] = (
            lote_trato,
            ingrediente_selecionado,
        )
        st.rerun()

    if botao_atualizar:
        salvar_receita(gerar_saidas_no_estoque=True)

    if st.session_state.get("ingrediente_pendente_exclusao") == (
        lote_trato,
        ingrediente_selecionado,
    ):
        st.warning(
            f"Confirma excluir somente **{ingrediente_selecionado}** "
            f"da receita do lote **{lote_trato}**?"
        )
        col_confirmar_exclusao, col_cancelar_exclusao = st.columns(2)
        with col_confirmar_exclusao:
            confirmar_exclusao_ingrediente = st.button(
                "Confirmar exclusão do ingrediente",
                key="confirmar_exclusao_ingrediente",
            )
        with col_cancelar_exclusao:
            cancelar_exclusao_ingrediente = st.button(
                "Cancelar",
                key="cancelar_exclusao_ingrediente",
            )
        if confirmar_exclusao_ingrediente:
            conn = conectar_banco()
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM programacao_trato WHERE lote = ? AND item_racao = ?",
                (lote_trato, ingrediente_selecionado),
            )
            cursor.execute(
                "DELETE FROM estoque WHERE lote_destino = ? AND tipo_movimentacao = 'SAÍDA' AND item = ?",
                (lote_trato, ingrediente_selecionado),
            )
            conn.commit()
            conn.close()
            st.session_state["ingrediente_pendente_exclusao"] = None
            st.success(
                f"Ingrediente {ingrediente_selecionado} excluído da receita do lote {lote_trato}."
            )
            st.rerun()
        if cancelar_exclusao_ingrediente:
            st.session_state["ingrediente_pendente_exclusao"] = None
            st.rerun()

    # --- CRONOGRAMA VISUAL DE MANEJO CALENDÁRIO ---
    st.divider()
    st.subheader(f"📅 Cronograma de Calendário Quinzenal: {lote_trato}")
    
    conn = conectar_banco()
    df_prog = pd.read_sql_query("SELECT item_racao, periodo_dias, consumo_diario_por_cabeca, total_animais, data_inicio FROM programacao_trato WHERE lote = ?", conn, params=(lote_trato,))
    conn.close()
    
    if not df_prog.empty:
        cronograma_dados = []
        indice_por_periodo = {
            f"Dia {indice * 15 + 1} ao {(indice + 1) * 15}": indice
            for indice in range(8)
        }
        for ingrediente, df_ingrediente in df_prog.groupby("item_racao", sort=False):
            data_base_str = df_ingrediente["data_inicio"].iloc[0]
            data_base = datetime.strptime(data_base_str, "%Y-%m-%d")

            for _, row in df_ingrediente.iterrows():
                indice_periodo = indice_por_periodo[row["periodo_dias"]]
                data_ini_per = data_base + timedelta(days=indice_periodo * 15)
                data_fim_per = data_base + timedelta(days=(indice_periodo + 1) * 15 - 1)

                consumo_diario_total = row["consumo_diario_por_cabeca"] * row["total_animais"]
                consumo_periodo_total = consumo_diario_total * 15

                cronograma_dados.append({
                    "Etapa / Período": row["periodo_dias"],
                    "Data de Início": data_ini_per.strftime("%d/%m/%Y"),
                    "Data de Término": data_fim_per.strftime("%d/%m/%Y"),
                    "Consumo / Boi / Dia": f"{row['consumo_diario_por_cabeca']:.1f} Kg",
                    "Trato Diário do Lote": f"{consumo_diario_total:,.1f} Kg/dia",
                    "Total no Período (15 dias)": f"{consumo_periodo_total:,.1f} Kg",
                    "Receita da Dieta": ingrediente,
                })

        df_cronograma_visual = pd.DataFrame(cronograma_dados)
        st.dataframe(df_cronograma_visual, use_container_width=True, hide_index=True)
        st.info("💡 **Dica de Manejo:** Nas datas de transição de períodos, faça a leitura de cocho rigorosa para validar se a quantidade ofertada está batendo com a fome real do lote.")
    else:
        st.info("Nenhuma curva de trato ativa para este lote. Configure os valores e clique em 'Processar Receita' acima.")

# --- ABA 3: GESTÃO DE ESTOQUE ---
with aba_estoque:
    st.header("🌾 Situação Atual do Estoque")
    st.caption(
        "O saldo considera compras e ajustes registrados até hoje, menos o "
        "consumo da receita nos dias já transcorridos."
    )
    conn = conectar_banco()
    df_estoque_raw = pd.read_sql_query(
        """
        SELECT id, data, item, tipo_movimentacao, quantidade_kg,
            lote_destino, observacao
        FROM estoque
        """,
        conn,
    )
    df_programacao_estoque = pd.read_sql_query(
        """
        SELECT item_racao, periodo_dias, consumo_diario_por_cabeca,
            total_animais, data_inicio
        FROM programacao_trato
        """,
        conn,
    )
    conn.close()

    with st.expander("Ajustar saldo do estoque"):
        st.caption(
            "Registre uma correção física adicionando ou retirando Kg do saldo. "
            "O ajuste fica no extrato e afeta o saldo disponível para as receitas."
        )
        with st.form("form_ajuste_estoque", clear_on_submit=True):
            item_ajuste = st.selectbox(
                "Ingrediente",
                nomes_ingredientes_nutricao,
                key="item_ajuste_estoque",
            )
            tipo_ajuste = st.radio(
                "Correção",
                ["Adicionar ao saldo", "Retirar do saldo"],
                horizontal=True,
                key="tipo_ajuste_estoque",
            )
            quantidade_ajuste = st.number_input(
                "Quantidade (Kg)",
                min_value=0.1,
                step=1.0,
                key="quantidade_ajuste_estoque",
            )
            observacao_ajuste = st.text_input(
                "Motivo do ajuste",
                key="observacao_ajuste_estoque",
            ).strip()
            salvar_ajuste = st.form_submit_button("Registrar ajuste")
        if salvar_ajuste:
            if not observacao_ajuste:
                st.error("Informe o motivo do ajuste de estoque.")
            else:
                quantidade_assinada = (
                    quantidade_ajuste
                    if tipo_ajuste == "Adicionar ao saldo"
                    else -quantidade_ajuste
                )
                conn_ajuste = conectar_banco()
                conn_ajuste.execute(
                    """
                    INSERT INTO estoque (
                        data, item, tipo_movimentacao, quantidade_kg,
                        lote_destino, observacao
                    )
                    VALUES (?, ?, 'AJUSTE', ?, NULL, ?)
                    """,
                    (
                        datetime.now().date().strftime("%Y-%m-%d"),
                        item_ajuste,
                        quantidade_assinada,
                        observacao_ajuste,
                    ),
                )
                conn_ajuste.commit()
                conn_ajuste.close()
                st.success(f"Ajuste de estoque de {item_ajuste} registrado.")
                st.rerun()

    if not df_estoque_raw.empty:
        itens = nomes_ingredientes_nutricao
        hoje = datetime.now().date()
        for it in itens:
            df_item = df_estoque_raw[df_estoque_raw['item'] == it]
            entradas = df_item[
                (df_item['tipo_movimentacao'] == 'ENTRADA')
                & (df_item['data'] <= hoje.strftime("%Y-%m-%d"))
            ]['quantidade_kg'].sum()
            ajustes = df_item[
                (df_item['tipo_movimentacao'] == 'AJUSTE')
                & (df_item['data'] <= hoje.strftime("%Y-%m-%d"))
            ]['quantidade_kg'].sum()
            consumo_acumulado = calcular_consumo_receita_ate_data(
                df_programacao_estoque, it, hoje
            )
            saldo_atual = entradas + ajustes - consumo_acumulado
            st.markdown(f"### {it}: {saldo_atual:,.1f} Kg em estoque")
            if saldo_atual <= 0:
                st.error(f"🚨 ALERTA CRÍTICO: {it} está em falta ou com estoque insuficiente para cobrir as programações quinzenais!")
            elif saldo_atual < 2500:
                st.warning(f"⚠️ Estoque baixo de {it}: {saldo_atual:,.1f} Kg. Programe nova compra de insumos.")
            else:
                st.success("✅ Saldo positivo para atender o planejamento operacional.")
        st.divider()
        st.subheader("📜 Extrato de compras, consumo e ajustes de estoque")
        st.dataframe(
            df_estoque_raw.sort_values(by="data", ascending=True),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Nenhum saldo ou movimentação de insumos registrada.")

#--- ABA 4: GRÁFICOS ---
with aba_graficos:
    st.header("Análise Visual")
    st.subheader("Evolução do peso e consumo de trato")
    conn_grafico_pesagens = conectar_banco()
    df_pesagens_grafico = pd.read_sql_query(
        """
        SELECT pesagens.lancamento_id AS compra_id, pesagens.data AS data_pesagem,
            pesagens.peso_kg, compra.data AS data_compra, compra.lote,
            compra.numero_brinco, compra.quantidade_peso AS peso_compra
        FROM pesagens
        JOIN lancamentos AS compra ON compra.id = pesagens.lancamento_id
        WHERE compra.categoria = 'Compra de Gado'
        ORDER BY compra.lote, compra.numero_brinco, pesagens.data
        """,
        conn_grafico_pesagens,
    )
    if not df_pesagens_grafico.empty:
        tipo_analise_peso = st.radio(
            "Visualizar desempenho",
            ["Por brinco", "Por lote"],
            horizontal=True,
            key="tipo_analise_pesagens",
        )
        lotes_com_pesagens = sorted(
            df_pesagens_grafico["lote"].dropna().unique().tolist()
        )
        lote_grafico_peso = st.selectbox(
            "Lote",
            lotes_com_pesagens,
            key="lote_grafico_pesagens",
        )
        dados_lote_pesagens = df_pesagens_grafico[
            df_pesagens_grafico["lote"] == lote_grafico_peso
        ].copy()
        compra_selecionada_grafico = None
        if tipo_analise_peso == "Por brinco":
            animais_com_pesagens = (
                dados_lote_pesagens[
                    ["compra_id", "numero_brinco", "data_compra"]
                ]
                .drop_duplicates("compra_id")
                .sort_values(["numero_brinco", "compra_id"])
            )
            animal_grafico_por_id = {
                int(row.compra_id): (
                    f"Brinco {row.numero_brinco} (compra em {row.data_compra})"
                )
                for row in animais_com_pesagens.itertuples(index=False)
            }
            compra_selecionada_grafico = st.selectbox(
                "Número do brinco",
                options=list(animal_grafico_por_id),
                format_func=lambda compra_id: animal_grafico_por_id[compra_id],
                key=f"brinco_grafico_pesagens_{lote_grafico_peso}",
            )
            dados_pesagens_selecionados = dados_lote_pesagens[
                dados_lote_pesagens["compra_id"] == compra_selecionada_grafico
            ].copy()
        else:
            dados_pesagens_selecionados = dados_lote_pesagens

        curva_peso_grafico = conn_grafico_pesagens.execute(
            """
            SELECT item_racao, periodo_dias, consumo_diario_por_cabeca, data_inicio
            FROM programacao_trato
            WHERE lote = ?
            """,
            (lote_grafico_peso,),
        ).fetchall()
        compras_nutricao_grafico = conn_grafico_pesagens.execute(
            """
            SELECT descricao, quantidade_peso, valor_total
            FROM lancamentos
            WHERE categoria = 'Nutrição (Ração/Grãos)'
            """
        ).fetchall()
        conn_grafico_pesagens.close()

        custo_kg_ingrediente = {}
        quantidade_ingrediente = {}
        valor_ingrediente = {}
        for ingrediente, quantidade, valor in compras_nutricao_grafico:
            quantidade_kg = peso_em_kg(quantidade)
            if quantidade_kg <= 0:
                continue
            quantidade_ingrediente[ingrediente] = (
                quantidade_ingrediente.get(ingrediente, 0) + quantidade_kg
            )
            valor_ingrediente[ingrediente] = (
                valor_ingrediente.get(ingrediente, 0) + float(valor or 0)
            )
        for ingrediente, quantidade_kg in quantidade_ingrediente.items():
            custo_kg_ingrediente[ingrediente] = (
                valor_ingrediente[ingrediente] / quantidade_kg
            )

        dados_pontos_peso = []
        grupos_animais = dados_pesagens_selecionados.groupby("compra_id", sort=False)
        for compra_id, pesagens_animal_grafico in grupos_animais:
            compra_animal = pesagens_animal_grafico.iloc[0]
            data_compra_animal = datetime.fromisoformat(
                str(compra_animal["data_compra"])
            ).date()
            peso_compra_animal = peso_em_kg(compra_animal["peso_compra"])
            data_anterior_peso = data_compra_animal
            trato_acumulado = 0.0
            custo_trato_acumulado = 0.0
            custo_trato_completo = bool(curva_peso_grafico)
            dados_pontos_peso.append(
                {
                    "compra_id": int(compra_id),
                    "brinco": str(compra_animal["numero_brinco"]),
                    "data": data_compra_animal,
                    "ganho_kg": 0.0,
                    "trato_kg": 0.0,
                    "custo_trato": 0.0,
                    "custo_kg_ganho": None,
                    "gmd_compra": None,
                    "peso_kg": peso_compra_animal,
                    "peso_compra_kg": peso_compra_animal,
                }
            )
            for pesagem in pesagens_animal_grafico.sort_values(
                "data_pesagem"
            ).itertuples(index=False):
                data_atual_peso = datetime.fromisoformat(
                    str(pesagem.data_pesagem)
                ).date()
                peso_atual = float(pesagem.peso_kg)
                ganho_acumulado = peso_atual - peso_compra_animal
                dias_desde_compra = (data_atual_peso - data_compra_animal).days
                consumo_intervalo = estimar_consumo_trato(
                    curva_peso_grafico,
                    data_anterior_peso + timedelta(days=1),
                    data_atual_peso,
                )
                if curva_peso_grafico:
                    trato_acumulado += sum(consumo_intervalo.values())
                custo_intervalo_completo = bool(curva_peso_grafico) and all(
                    ingrediente in custo_kg_ingrediente or quantidade <= 0
                    for ingrediente, quantidade in consumo_intervalo.items()
                )
                if custo_trato_completo and custo_intervalo_completo:
                    custo_trato_acumulado += sum(
                        quantidade * custo_kg_ingrediente.get(ingrediente, 0)
                        for ingrediente, quantidade in consumo_intervalo.items()
                    )
                else:
                    custo_trato_completo = False
                custo_trato = (
                    custo_trato_acumulado if custo_trato_completo else None
                )
                custo_kg_ganho = (
                    custo_trato / ganho_acumulado
                    if custo_trato is not None and ganho_acumulado > 0 else None
                )
                dados_pontos_peso.append(
                    {
                        "compra_id": int(compra_id),
                        "brinco": str(compra_animal["numero_brinco"]),
                        "data": data_atual_peso,
                        "ganho_kg": ganho_acumulado,
                        "trato_kg": (
                            trato_acumulado if curva_peso_grafico else None
                        ),
                        "custo_trato": custo_trato,
                        "custo_kg_ganho": custo_kg_ganho,
                        "gmd_compra": (
                            ganho_acumulado / dias_desde_compra
                            if dias_desde_compra > 0 else None
                        ),
                        "peso_kg": peso_atual,
                        "peso_compra_kg": peso_compra_animal,
                    }
                )
                data_anterior_peso = data_atual_peso

        if dados_pontos_peso:
            df_pontos_peso = pd.DataFrame(dados_pontos_peso).sort_values(
                "data"
            ).reset_index(drop=True)
            if tipo_analise_peso == "Por lote":
                pontos_agregados = []
                for data_ponto, grupo_ponto in df_pontos_peso.groupby("data"):
                    ganhos = grupo_ponto["ganho_kg"]
                    custos_trato = grupo_ponto["custo_trato"]
                    custo_total = (
                        float(custos_trato.sum())
                        if custos_trato.notna().all() else None
                    )
                    ganho_total = float(ganhos.sum())
                    pontos_agregados.append(
                        {
                            "data": data_ponto,
                            "ganho_kg": float(ganhos.mean()),
                            "trato_kg": (
                                float(grupo_ponto["trato_kg"].mean())
                                if grupo_ponto["trato_kg"].notna().all() else None
                            ),
                            "custo_trato": (
                                float(custos_trato.mean())
                                if custos_trato.notna().all() else None
                            ),
                            "custo_kg_ganho": (
                                custo_total / ganho_total
                                if custo_total is not None and ganho_total > 0
                                else None
                            ),
                            "gmd_compra": (
                                float(grupo_ponto["gmd_compra"].mean())
                                if grupo_ponto["gmd_compra"].notna().any() else None
                            ),
                            "peso_kg": float(grupo_ponto["peso_kg"].mean()),
                            "peso_compra_kg": float(
                                grupo_ponto["peso_compra_kg"].mean()
                            ),
                            "animais": len(grupo_ponto),
                        }
                    )
                df_pontos_peso = pd.DataFrame(pontos_agregados)
                unidade_peso = "Kg por animal"
                descricao_animais = "Animais pesados na data"
            else:
                df_pontos_peso["animais"] = 1
                unidade_peso = "Kg"
                descricao_animais = "Animal"

            def valor_tooltip(valor, casas=2):
                return "N/D" if pd.isna(valor) else f"{valor:.{casas}f}"

            dados_hover = [
                [
                    valor_tooltip(row.gmd_compra, 3),
                    valor_tooltip(row.trato_kg),
                    valor_tooltip(row.custo_trato),
                    valor_tooltip(row.custo_kg_ganho),
                    str(row.animais),
                    valor_tooltip(row.ganho_kg),
                    valor_tooltip(row.peso_kg),
                    valor_tooltip(row.peso_compra_kg),
                ]
                for row in df_pontos_peso.itertuples(index=False)
            ]
            datas_grafico = [
                data.strftime("%d/%m/%Y")
                for data in df_pontos_peso["data"]
            ]
            grafico_peso_trato = go.Figure()
            grafico_peso_trato.add_trace(
                go.Scatter(
                    x=datas_grafico,
                    y=df_pontos_peso["ganho_kg"],
                    name="Ganho de peso acumulado",
                    mode="lines+markers",
                    line=dict(color="#87CEFA", width=3),
                    marker=dict(
                        color="#87CEFA",
                        size=8,
                        line=dict(color="#FFFFFF", width=1),
                    ),
                    customdata=dados_hover,
                    hovertemplate=(
                        "Data: %{x}<br>"
                        "Ganho acumulado desde a compra: %{y:.1f} Kg<br>"
                        "Peso registrado: %{customdata[6]} Kg<br>"
                        "Peso de compra: %{customdata[7]} Kg<br>"
                        "Ganho médio diário desde a compra: %{customdata[0]} Kg/dia<br>"
                        "Consumo estimado acumulado: %{customdata[1]} Kg<br>"
                        "Custo estimado acumulado do trato: R$ %{customdata[2]}<br>"
                        "Custo do ganho: R$ %{customdata[3]} por Kg ganho<br>"
                        + f"{descricao_animais}: %{{customdata[4]}}<extra></extra>"
                    ),
                ),
            )
            grafico_peso_trato.add_trace(
                go.Scatter(
                    x=datas_grafico,
                    y=df_pontos_peso["trato_kg"],
                    name="Consumo de trato (estimado)",
                    mode="lines+markers",
                    yaxis="y2",
                    line=dict(color="#1E3A8A", width=3),
                    marker=dict(
                        color="#1E3A8A",
                        size=8,
                        line=dict(color="#FFFFFF", width=1),
                    ),
                    customdata=dados_hover,
                    hovertemplate=(
                        "Data: %{x}<br>"
                        "Consumo de trato acumulado: %{y:.1f} Kg<br>"
                        "Ganho acumulado desde a compra: %{customdata[5]} Kg<br>"
                        "Custo estimado acumulado do trato: R$ %{customdata[2]}<br>"
                        "Custo do ganho: R$ %{customdata[3]} por Kg ganho"
                        "<extra></extra>"
                    ),
                ),
            )
            grafico_peso_trato.update_layout(
                title=(
                    f"{lote_grafico_peso} — "
                    + (
                        animal_grafico_por_id[compra_selecionada_grafico]
                        if tipo_analise_peso == "Por brinco"
                        else "média dos animais pesados por data"
                    )
                ),
                height=560,
                hovermode="x unified",
                margin=dict(t=90, b=110),
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.02,
                    xanchor="right",
                    x=1,
                ),
                xaxis=dict(
                    type="category",
                    categoryorder="array",
                    categoryarray=datas_grafico,
                    tickmode="array",
                    tickvals=datas_grafico,
                    ticktext=datas_grafico,
                    tickangle=-45,
                    title="Data da pesagem",
                    automargin=True,
                ),
                yaxis=dict(
                    title=f"Ganho de peso ({unidade_peso})",
                    rangemode="tozero",
                ),
                yaxis2=dict(
                    title=f"Consumo de trato ({unidade_peso})",
                    overlaying="y",
                    side="right",
                    rangemode="tozero",
                ),
            )
            st.plotly_chart(
                grafico_peso_trato,
                width="stretch",
                key=(
                    f"grafico_peso_trato_{tipo_analise_peso}_"
                    f"{lote_grafico_peso}_{compra_selecionada_grafico or 'lote'}"
                ),
                alt="Ganho acumulado desde a compra comparado ao consumo estimado de trato",
            )
            st.caption(
                "O gráfico começa na data da compra: ganho acumulado de 0 Kg e trato "
                "acumulado de 0 Kg. Cada pesagem mostra o ganho em relação ao peso "
                "de compra e o consumo estimado de trato acumulado desde a compra. "
                "O custo usa o preço médio de compra dos ingredientes. No modo lote, "
                "os valores são médias por animal entre os animais registrados em "
                "cada data."
            )
            if df_pontos_peso["data"].nunique() == 1:
                st.info(
                    "Há apenas uma data no histórico selecionado; registre pesagens "
                    "em outras datas para visualizar a evolução da linha."
                )
        else:
            st.info("Não há pesagens cadastradas para esta seleção.")
    else:
        conn_grafico_pesagens.close()
        st.info("Cadastre pesagens na aba correspondente para visualizar a evolução.")

    with st.container(border=True):
        st.subheader("Composição da receita por lote")
        conn_graficos = conectar_banco()
        lotes_com_receita = pd.read_sql_query(
            """
            SELECT DISTINCT lote
            FROM programacao_trato
            WHERE lote IS NOT NULL AND TRIM(lote) <> ''
            ORDER BY lote
            """,
            conn_graficos,
        )["lote"].tolist()
        periodos_receita = [
            f"Dia {i * 15 + 1} ao {(i + 1) * 15}"
            for i in range(8)
        ]
        if lotes_com_receita:
            st.caption("Escolha um lote e um período para visualizar a composição.")
            col_lote_grafico, col_periodo_grafico = st.columns(2)
            with col_lote_grafico:
                lote_grafico = st.selectbox(
                    "Lote",
                    lotes_com_receita,
                    index=lotes_com_receita.index(lote_trato)
                    if lote_trato in lotes_com_receita else 0,
                    key="lote_grafico_receita",
                )
            with col_periodo_grafico:
                periodo_grafico = st.selectbox(
                    "Período",
                    ["Total (120 dias)", *periodos_receita],
                    key="periodo_grafico_receita",
                )
            df_receita_grafico = pd.read_sql_query(
                """
                SELECT item_racao, periodo_dias, consumo_diario_por_cabeca,
                    total_animais
                FROM programacao_trato
                WHERE lote = ?
                """,
                conn_graficos,
                params=(lote_grafico,),
            )
            conn_graficos.close()

            dados_composicao = df_receita_grafico.assign(
                consumo_total_kg=(
                    df_receita_grafico["consumo_diario_por_cabeca"]
                    * df_receita_grafico["total_animais"]
                    * 15
                )
            )
            if periodo_grafico != "Total (120 dias)":
                dados_composicao = dados_composicao[
                    dados_composicao["periodo_dias"] == periodo_grafico
                ]
            total_por_ingrediente = dados_composicao.groupby(
                "item_racao", as_index=False
            )["consumo_total_kg"].sum()
            if not total_por_ingrediente.empty and total_por_ingrediente["consumo_total_kg"].sum() > 0:
                grafico_composicao_receita = px.pie(
                    total_por_ingrediente,
                    values="consumo_total_kg",
                    names="item_racao",
                    hole=0.4,
                    title=f"{lote_grafico} — {periodo_grafico}",
                    labels={
                        "consumo_total_kg": "Consumo planejado (Kg)",
                        "item_racao": "Ingrediente",
                    },
                )
                grafico_composicao_receita.update_traces(textinfo="label+percent")
                st.plotly_chart(
                    grafico_composicao_receita,
                    use_container_width=True,
                    key=f"composicao_receita_{lote_grafico}_{periodo_grafico}",
                )
            else:
                st.info(f"Não há receita salva para {lote_grafico} — {periodo_grafico}.")
        else:
            conn_graficos.close()
            st.info("Salve receitas em um lote para visualizar os gráficos.")

    st.divider()
    st.subheader("Engorda do gado")
    conn_analise_gado = conectar_banco()
    df_movimentacoes_gado = pd.read_sql_query(
        """
        SELECT id, data, lote, categoria, quantidade_peso, valor_total,
            numero_brinco
        FROM lancamentos
        WHERE categoria IN ('Compra de Gado', 'Venda de Gado')
        """,
        conn_analise_gado,
    )
    df_compras_ingredientes = pd.read_sql_query(
        """
        SELECT descricao, quantidade_peso, valor_total
        FROM lancamentos
        WHERE categoria = 'Nutrição (Ração/Grãos)'
        """,
        conn_analise_gado,
    )
    df_outras_despesas = pd.read_sql_query(
        """
        SELECT lote, categoria, valor_total
        FROM lancamentos
        WHERE categoria NOT IN (
            'Compra de Gado',
            'Venda de Gado',
            'Nutrição (Ração/Grãos)'
        )
        """,
        conn_analise_gado,
    )
    lotes_com_animais = sorted(
        df_movimentacoes_gado.loc[
            df_movimentacoes_gado["categoria"] == "Compra de Gado", "lote"
        ].dropna().unique().tolist()
    )
    if lotes_com_animais:
        col_lote_engorda, col_animal_engorda = st.columns(2)
        with col_lote_engorda:
            lote_engorda = st.selectbox(
                "Lote para análise",
                lotes_com_animais,
                key="lote_analise_engorda",
            )

        df_compras_lote = df_movimentacoes_gado[
            (df_movimentacoes_gado["lote"] == lote_engorda)
            & (df_movimentacoes_gado["categoria"] == "Compra de Gado")
        ].copy()
        df_vendas_lote = df_movimentacoes_gado[
            (df_movimentacoes_gado["lote"] == lote_engorda)
            & (df_movimentacoes_gado["categoria"] == "Venda de Gado")
        ].copy()

        def chave_brinco(valor):
            return str(valor or "").strip().upper()

        opcoes_animais = {"Lote inteiro": None}
        for _, compra in df_compras_lote.iterrows():
            brinco = chave_brinco(compra["numero_brinco"])
            rotulo = f"Brinco {brinco} (compra #{int(compra['id'])})"
            opcoes_animais[rotulo] = int(compra["id"])

        with col_animal_engorda:
            animal_selecionado = st.selectbox(
                "Animal",
                list(opcoes_animais),
                key=f"animal_analise_engorda_{lote_engorda}",
            )

        df_curva_engorda = pd.read_sql_query(
            """
            SELECT item_racao, periodo_dias, consumo_diario_por_cabeca, data_inicio
            FROM programacao_trato
            WHERE lote = ?
            """,
            conn_analise_gado,
            params=(lote_engorda,),
        )
        conn_analise_gado.close()

        custo_por_kg = {}
        kg_comprados_por_ingrediente = {}
        valor_comprado_por_ingrediente = {}
        for _, compra_ingrediente in df_compras_ingredientes.iterrows():
            quantidade_kg = peso_em_kg(compra_ingrediente["quantidade_peso"])
            if quantidade_kg <= 0:
                continue
            ingrediente = compra_ingrediente["descricao"]
            kg_comprados_por_ingrediente[ingrediente] = (
                kg_comprados_por_ingrediente.get(ingrediente, 0) + quantidade_kg
            )
            valor_comprado_por_ingrediente[ingrediente] = (
                valor_comprado_por_ingrediente.get(ingrediente, 0)
                + float(compra_ingrediente["valor_total"] or 0)
            )
        for ingrediente, total_kg in kg_comprados_por_ingrediente.items():
            custo_por_kg[ingrediente] = (
                valor_comprado_por_ingrediente[ingrediente] / total_kg
            )

        vendas_por_brinco = {
            chave_brinco(venda["numero_brinco"]): venda
            for _, venda in df_vendas_lote.iterrows()
        }
        hoje = datetime.now().date()
        periodos_curva = [
            f"Dia {i * 15 + 1} ao {(i + 1) * 15}"
            for i in range(8)
        ]
        if opcoes_animais[animal_selecionado] is None:
            compras_selecionadas = df_compras_lote
        else:
            compras_selecionadas = df_compras_lote[
                df_compras_lote["id"] == opcoes_animais[animal_selecionado]
            ]

        registros_engorda = []
        ingredientes_sem_custo = set()
        curva_disponivel = not df_curva_engorda.empty
        for _, compra_animal in compras_selecionadas.iterrows():
            brinco = chave_brinco(compra_animal["numero_brinco"])
            venda_animal = vendas_por_brinco.get(brinco)
            data_compra = datetime.strptime(str(compra_animal["data"]), "%Y-%m-%d").date()
            data_venda = (
                datetime.strptime(str(venda_animal["data"]), "%Y-%m-%d").date()
                if venda_animal is not None
                else None
            )
            data_fim_engorda = min(data_venda or hoje, hoje)
            peso_compra_kg = peso_em_kg(compra_animal["quantidade_peso"])
            peso_venda_kg = (
                peso_em_kg(venda_animal["quantidade_peso"])
                if venda_animal is not None
                else None
            )
            trato_por_ingrediente = {}

            if curva_disponivel and data_fim_engorda >= data_compra:
                for _, periodo in df_curva_engorda.iterrows():
                    if (
                        periodo["periodo_dias"] not in periodos_curva
                        or pd.isna(periodo["data_inicio"])
                    ):
                        continue
                    indice_periodo = periodos_curva.index(periodo["periodo_dias"])
                    inicio_curva = datetime.strptime(
                        str(periodo["data_inicio"]), "%Y-%m-%d"
                    ).date()
                    inicio_periodo = inicio_curva + timedelta(days=indice_periodo * 15)
                    fim_periodo = inicio_periodo + timedelta(days=14)
                    inicio_consumo = max(data_compra, inicio_periodo)
                    fim_consumo = min(data_fim_engorda, fim_periodo)
                    dias_consumo = max(0, (fim_consumo - inicio_consumo).days + 1)
                    ingrediente = periodo["item_racao"]
                    trato_por_ingrediente[ingrediente] = (
                        trato_por_ingrediente.get(ingrediente, 0)
                        + float(periodo["consumo_diario_por_cabeca"] or 0)
                        * dias_consumo
                    )

            registros_engorda.append(
                {
                    "brinco": brinco,
                    "peso_compra_kg": peso_compra_kg,
                    "peso_venda_kg": peso_venda_kg,
                    "valor_compra": float(compra_animal["valor_total"] or 0),
                    "valor_venda": (
                        float(venda_animal["valor_total"] or 0)
                        if venda_animal is not None
                        else 0
                    ),
                    "vendido": venda_animal is not None,
                    "trato_por_ingrediente": trato_por_ingrediente,
                }
            )

        peso_compra_vendidos = sum(
            animal["peso_compra_kg"]
            for animal in registros_engorda if animal["vendido"]
        )
        peso_compra_total = sum(
            animal["peso_compra_kg"] for animal in registros_engorda
        )
        peso_venda_total = sum(
            animal["peso_venda_kg"] or 0
            for animal in registros_engorda if animal["vendido"]
        )
        peso_ganho_total = peso_venda_total - peso_compra_vendidos
        valor_compra_total = sum(animal["valor_compra"] for animal in registros_engorda)
        valor_venda_total = sum(animal["valor_venda"] for animal in registros_engorda)
        despesas_lote = float(
            df_outras_despesas.loc[
                df_outras_despesas["lote"] == lote_engorda, "valor_total"
            ].fillna(0).sum()
        )
        total_animais_comprados_lote = len(df_compras_lote)
        if opcoes_animais[animal_selecionado] is not None and total_animais_comprados_lote:
            despesas_selecionadas = despesas_lote / total_animais_comprados_lote
        else:
            despesas_selecionadas = despesas_lote
        trato_total_por_ingrediente = {}
        for animal in registros_engorda:
            for ingrediente, quantidade in animal["trato_por_ingrediente"].items():
                trato_total_por_ingrediente[ingrediente] = (
                    trato_total_por_ingrediente.get(ingrediente, 0) + quantidade
                )
        trato_total_kg = sum(trato_total_por_ingrediente.values())
        custo_trato_total = 0.0
        for ingrediente, quantidade in trato_total_por_ingrediente.items():
            if ingrediente in custo_por_kg:
                custo_trato_total += quantidade * custo_por_kg[ingrediente]
            elif quantidade > 0:
                ingredientes_sem_custo.add(ingrediente)

        animais_vendidos = sum(animal["vendido"] for animal in registros_engorda)
        st.caption(
            "O ganho de peso compara compra e venda dos animais vendidos. "
            "O trato segue a curva salva entre a compra e a venda (ou até hoje "
            "para animais ainda no lote); o valor usa o custo médio por kg "
            "das compras de ingredientes."
        )
        col_ganho, col_compra, col_venda, col_trato, col_custo_trato = st.columns(5)
        col_ganho.metric(
            "Ganho de peso dos vendidos",
            f"{peso_ganho_total:,.1f} Kg" if animais_vendidos else "—",
        )
        col_compra.metric("Valor de compra", f"R$ {valor_compra_total:,.2f}")
        col_venda.metric(
            "Valor de venda",
            f"R$ {valor_venda_total:,.2f}" if animais_vendidos else "—",
        )
        col_trato.metric(
            "Trato estimado",
            f"{trato_total_kg:,.1f} Kg" if curva_disponivel else "Sem curva",
        )
        col_custo_trato.metric(
            "Valor estimado do trato",
            f"R$ {custo_trato_total:,.2f}"
            if curva_disponivel and not ingredientes_sem_custo
            else "Sem custo completo",
        )

        dados_pesos = [
            {
                "Indicador": (
                    "Peso de compra (vendidos)"
                    if animais_vendidos else "Peso de compra"
                ),
                "Kg": peso_compra_vendidos if animais_vendidos else peso_compra_total,
            },
            {
                "Indicador": "Peso de venda",
                "Kg": peso_venda_total if animais_vendidos else None,
            },
            {
                "Indicador": "Ganho de peso",
                "Kg": peso_ganho_total if animais_vendidos else None,
            },
        ]
        for ingrediente, quantidade in sorted(trato_total_por_ingrediente.items()):
            if quantidade <= 0:
                continue
            dados_pesos.append(
                {"Indicador": f"Trato: {ingrediente}", "Kg": quantidade}
            )
        dados_grafico_pesos = pd.DataFrame(dados_pesos)
        dados_grafico_valores = pd.DataFrame(
            [
                {"Indicador": "Compra", "Valor (R$)": valor_compra_total},
                {
                    "Indicador": "Venda",
                    "Valor (R$)": valor_venda_total if animais_vendidos else None,
                },
                {
                    "Indicador": "Trato total",
                    "Valor (R$)": custo_trato_total
                    if curva_disponivel and not ingredientes_sem_custo
                    else None,
                },
                {
                    "Indicador": "Outras despesas",
                    "Valor (R$)": despesas_selecionadas,
                },
                {
                    "Indicador": "Resultado",
                    "Valor (R$)": (
                        valor_venda_total
                        - valor_compra_total
                        - despesas_selecionadas
                        - custo_trato_total
                    )
                    if animais_vendidos
                    and curva_disponivel
                    and not ingredientes_sem_custo
                    else None,
                },
            ]
        )
        st.caption(
            "Outras despesas somam Sanidade, Frete, Mão de Obra, "
            "Combustível/Operação e Outros. Na análise por brinco, são "
            "divididas igualmente entre os animais comprados no lote. "
            "Resultado = venda - compra - trato - outras despesas."
        )
        st.plotly_chart(
            px.bar(
                dados_grafico_pesos,
                x="Indicador",
                y="Kg",
                title=f"Pesos e trato — {lote_engorda}",
                text_auto=".1f",
            ),
            use_container_width=True,
            key=f"grafico_pesos_engorda_{lote_engorda}_{animal_selecionado}",
        )
        st.plotly_chart(
            px.bar(
                dados_grafico_valores,
                x="Indicador",
                y="Valor (R$)",
                title=f"Valores — {lote_engorda}",
                text_auto=".2f",
            ),
            use_container_width=True,
            key=f"grafico_valores_engorda_{lote_engorda}_{animal_selecionado}",
        )
        if ingredientes_sem_custo:
            st.warning(
                "Não foi possível calcular o custo do trato para: "
                + ", ".join(sorted(ingredientes_sem_custo))
                + ". Registre compras com quantidade e valor para esses ingredientes."
            )
        if not curva_disponivel:
            st.warning("Este lote não possui curva salva; o consumo de trato não pode ser estimado.")
    else:
        conn_analise_gado.close()
        st.info("Registre compras de gado para visualizar o desempenho de engorda.")

    st.divider()
    st.subheader("Distribuição dos gastos")
    if not df_todos.empty:
        df_pizza = df_todos.groupby('categoria')['Valor (R$)'].sum().reset_index()
        st.plotly_chart(px.pie(df_pizza, values='Valor (R$)', names='categoria', hole=0.4), use_container_width=True)
    else:
        st.info("Lance transações financeiras para visualizar os gráficos.")

#--- ABA 5: RESUMO EXCEL ---
with aba_resumo:
    st.header("Fechamento e Relatórios")
    if not df_todos.empty:
        st.info(
            "O arquivo inclui o relatório financeiro e, quando há dados, "
            "a análise de engorda dos lotes selecionados abaixo."
        )
        opcoes_lotes_exportacao = ["Todos os lotes", *lotes_com_animais]
        lote_exportacao = st.selectbox(
            "Lote para exportar",
            opcoes_lotes_exportacao,
            key="lote_exportacao_engorda",
        )
        lotes_exportacao = (
            lotes_com_animais
            if lote_exportacao == "Todos os lotes"
            else [lote_exportacao]
        )
        linhas_engorda_exportacao = []
        if lotes_exportacao:
            conn_exportacao = conectar_banco()
            periodos_exportacao = [f"Dia {i * 15 + 1} ao {(i + 1) * 15}" for i in range(8)]
            hoje_exportacao = datetime.now().date()
            try:
                for lote in lotes_exportacao:
                    compras_lote = df_movimentacoes_gado[
                        (df_movimentacoes_gado["lote"] == lote)
                        & (df_movimentacoes_gado["categoria"] == "Compra de Gado")
                    ]
                    vendas_lote = df_movimentacoes_gado[
                        (df_movimentacoes_gado["lote"] == lote)
                        & (df_movimentacoes_gado["categoria"] == "Venda de Gado")
                    ]
                    vendas_por_brinco_lote = {
                        str(venda["numero_brinco"] or "").strip().upper(): venda
                        for _, venda in vendas_lote.iterrows()
                    }
                    curva_lote = pd.read_sql_query(
                        """
                        SELECT item_racao, periodo_dias, consumo_diario_por_cabeca, data_inicio
                        FROM programacao_trato
                        WHERE lote = ?
                        """,
                        conn_exportacao,
                        params=(lote,),
                    )
                    consumo_por_ingrediente = {}
                    peso_compra_vendidos = 0.0
                    peso_venda_total = 0.0
                    valor_compra_total = 0.0
                    valor_venda_total = 0.0
                    animais_vendidos = 0
                    ingredientes_sem_custo_exportacao = set()

                    for _, compra_animal in compras_lote.iterrows():
                        brinco = str(compra_animal["numero_brinco"] or "").strip().upper()
                        venda_animal = vendas_por_brinco_lote.get(brinco)
                        data_compra = datetime.strptime(
                            str(compra_animal["data"]), "%Y-%m-%d"
                        ).date()
                        data_venda = (
                            datetime.strptime(str(venda_animal["data"]), "%Y-%m-%d").date()
                            if venda_animal is not None
                            else None
                        )
                        data_fim = min(data_venda or hoje_exportacao, hoje_exportacao)
                        valor_compra_total += float(compra_animal["valor_total"] or 0)
                        if venda_animal is not None:
                            animais_vendidos += 1
                            peso_compra_vendidos += peso_em_kg(
                                compra_animal["quantidade_peso"]
                            )
                            peso_venda_total += peso_em_kg(
                                venda_animal["quantidade_peso"]
                            )
                            valor_venda_total += float(venda_animal["valor_total"] or 0)

                        if not curva_lote.empty and data_fim >= data_compra:
                            for _, periodo in curva_lote.iterrows():
                                if (
                                    periodo["periodo_dias"] not in periodos_exportacao
                                    or pd.isna(periodo["data_inicio"])
                                ):
                                    continue
                                indice_periodo = periodos_exportacao.index(
                                    periodo["periodo_dias"]
                                )
                                inicio_curva = datetime.strptime(
                                    str(periodo["data_inicio"]), "%Y-%m-%d"
                                ).date()
                                inicio_periodo = inicio_curva + timedelta(
                                    days=indice_periodo * 15
                                )
                                fim_periodo = inicio_periodo + timedelta(days=14)
                                inicio_consumo = max(data_compra, inicio_periodo)
                                fim_consumo = min(data_fim, fim_periodo)
                                dias_consumo = max(
                                    0, (fim_consumo - inicio_consumo).days + 1
                                )
                                ingrediente = periodo["item_racao"]
                                consumo_por_ingrediente[ingrediente] = (
                                    consumo_por_ingrediente.get(ingrediente, 0)
                                    + float(periodo["consumo_diario_por_cabeca"] or 0)
                                    * dias_consumo
                                )

                    custo_trato = 0.0
                    for ingrediente, quantidade in consumo_por_ingrediente.items():
                        if ingrediente in custo_por_kg:
                            custo_trato += quantidade * custo_por_kg[ingrediente]
                        elif quantidade > 0:
                            ingredientes_sem_custo_exportacao.add(ingrediente)
                    despesas_lote_exportacao = float(
                        df_outras_despesas.loc[
                            df_outras_despesas["lote"] == lote, "valor_total"
                        ].fillna(0).sum()
                    )
                    linha = {
                        "Lote": lote,
                        "Animais comprados": len(compras_lote),
                        "Animais vendidos": animais_vendidos,
                        "Peso de compra dos vendidos (Kg)": (
                            peso_compra_vendidos if animais_vendidos else None
                        ),
                        "Peso de venda (Kg)": (
                            peso_venda_total if animais_vendidos else None
                        ),
                        "Ganho de peso (Kg)": (
                            peso_venda_total - peso_compra_vendidos
                            if animais_vendidos
                            else None
                        ),
                        "Valor de compra (R$)": valor_compra_total,
                        "Valor de venda (R$)": (
                            valor_venda_total if animais_vendidos else None
                        ),
                    }
                    for ingrediente, quantidade in sorted(
                        consumo_por_ingrediente.items()
                    ):
                        linha[f"Trato - {ingrediente} (Kg)"] = quantidade
                    linha["Trato total (Kg)"] = sum(consumo_por_ingrediente.values())
                    custo_completo = (
                        not curva_lote.empty
                        and not ingredientes_sem_custo_exportacao
                    )
                    linha["Custo total do trato (R$)"] = (
                        custo_trato if custo_completo else None
                    )
                    linha["Outras despesas (R$)"] = despesas_lote_exportacao
                    linha["Resultado (R$)"] = (
                        valor_venda_total
                        - valor_compra_total
                        - despesas_lote_exportacao
                        - custo_trato
                        if animais_vendidos and custo_completo
                        else None
                    )
                    linhas_engorda_exportacao.append(linha)
            finally:
                conn_exportacao.close()

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as escritor:
            df_todos.to_excel(
                escritor,
                sheet_name="Financeiro",
                index=False,
            )
            if linhas_engorda_exportacao:
                pd.DataFrame(linhas_engorda_exportacao).to_excel(
                    escritor,
                    sheet_name="Desempenho Engorda",
                    index=False,
                )
        st.download_button(
            label="Exportar relatórios (Excel)",
            data=buffer.getvalue(),
            file_name="Financeiro_ConfinaMais.xlsx",
        )
    else:
        st.info("Sem dados gerados.")