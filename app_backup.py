import streamlit as st
import pandas as pd
import sqlite3
from datetime import datetime, timedelta
import io
import plotly.express as px

# 1. CONFIGURAÇÃO DA PÁGINA
st.set_page_config(page_title="Confina+ | Gestão de Semiconfinamento", layout="wide")

st.title("🤠 Confina+ | Sistema de Controle de Semiconfinamento")
st.caption("Armazenamento SQL permanente com Automação de Curva de Trato Quinzenal")

# 2. CONEXÃO E CRIAÇÃO DO BANCO DE DADOS SQLITE
def conectar_banco():
    conn = sqlite3.connect("confinamais.db")
    return conn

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
            valor_total REAL
        )
    """)
    # Tabela de Estoque
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS estoque (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT,
            item TEXT,
            tipo_movimentacao TEXT, 
            quantidade_kg REAL,
            lote_destino TEXT
        )
    """)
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
    conn.commit()
    conn.close()

criar_tabelas()

# 3. INTERFACE PRINCIPAL - CINCO ABAS OPERACIONAIS
aba_cadastro, aba_programar_trato, aba_estoque, aba_graficos, aba_resumo = st.tabs([
    "📝 Lançar e Gerenciar Lotes", 
    "📋 Programar Curva de Trato",
    "🌾 Controle de Estoque & Alertas",
    "📊 Análise Visual (Gráficos)", 
    "📈 Resumo e Exportação Excel"
])

# --- ABA 1: CADASTRO DE DESPESAS ---
with aba_cadastro:
    st.header("Cadastrar Movimentação por Lote")
    with st.form("form_despesa", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            data = st.date_input("Data do Registro", datetime.now(), key="data_gasto")
            lote = st.text_input("Identificação do Lote (Ex: Lote 01)", value="LOTE 01").strip().upper()
            categoria = st.selectbox("Categoria", ["Compra de Gado", "Nutrição (Ração/Grãos)", "Sanidade (Vacinas/Remédios)", "Frete", "Mão de Obra", "Combustível/Operação", "Outros"])
        with col2:
            descricao = st.text_input("Descrição Detalhada", placeholder="Ex: Carga de 10.000 kg de Milho")
            qtd = st.text_input("Quantidade / Volume (Kg)", value="10000")
            valor = st.number_input("Valor Total (R$)", min_value=0.0, format="%.2f")
            
        botao_salvar = st.form_submit_button("Salvar no Banco de Dados (SQL)")
        if botao_salvar:
            conn = conectar_banco()
            cursor = conn.cursor()
            cursor.execute("INSERT INTO lancamentos (data, lote, categoria, descricao, quantidade_peso, valor_total) VALUES (?, ?, ?, ?, ?, ?)", (data.strftime("%Y-%m-%d"), lote, categoria, descricao, qtd, valor))
            if categoria == "Nutrição (Ração/Grãos)":
                try:
                    peso_kg = float(''.join(filter(lambda x: x.isdigit() or x=='.', qtd)))
                except:
                    peso_kg = 1000.0
                cursor.execute("INSERT INTO estoque (data, item, tipo_movimentacao, quantidade_kg, lote_destino) VALUES (?, ?, 'ENTRADA', ?, ?)", (data.strftime("%Y-%m-%d"), "Ração Comercial", peso_kg, lote))
            conn.commit()
            conn.close()
            st.success("Dados salvos com sucesso!")
            st.rerun()

    st.subheader("📋 Histórico Financeiro")
    conn = conectar_banco()
    df_todos = pd.read_sql_query("SELECT id, data, lote, categoria, descricao, quantidade_peso as 'Qtd', valor_total as 'Valor (R$)' FROM lancamentos ORDER BY data DESC", conn)
    conn.close()
    if not df_todos.empty:
        st.dataframe(df_todos, use_container_width=True, hide_index=True)

# --- ABA 2: PROGRAMAR CURVA DE TRATO AUTOMÁTICA & CRONOGRAMA ---
with aba_programar_trato:
    st.header("⚙️ Planejador de Nutrição e Consumo Automatizado")
    st.subheader("Defina a receita e o consumo diário por cabeça a cada 15 dias")
    
    col_p1, col_p2, col_p3 = st.columns(3)
    with col_p1:
        lote_trato = st.text_input("Para qual Lote é essa receita?", value="LOTE 01", key="lote_trato").strip().upper()
    with col_p2:
        total_bois = st.number_input("Quantidade de Bois nesse Lote", min_value=1, value=30)
    with col_p3:
        data_inicio_confinamento = st.date_input("Data de Início dos 120 dias", datetime.now())

    st.divider()
    receita_padrao = [
        ("Ração Comercial", 40.0),
        ("Milho Moído", 35.0),
        ("Farelo de Soja", 20.0),
        ("Núcleo/Sal Mineral", 5.0),
    ]
    receita_por_ingrediente = {ingrediente: percentual for ingrediente, percentual in receita_padrao}

    conn_receita = conectar_banco()
    df_receita_salva = pd.read_sql_query(
        "SELECT item_racao, consumo_diario_por_cabeca FROM programacao_trato WHERE lote = ?",
        conn_receita,
        params=(lote_trato,),
    )
    conn_receita.close()

    if not df_receita_salva.empty:
        total_por_ingrediente = df_receita_salva.groupby("item_racao", as_index=False)["consumo_diario_por_cabeca"].sum()
        total_consumo = total_por_ingrediente["consumo_diario_por_cabeca"].sum()
        if total_consumo > 0:
            total_por_ingrediente["percentual"] = (total_por_ingrediente["consumo_diario_por_cabeca"] / total_consumo) * 100
            receita_texto = " / ".join(
                f"{row['item_racao']} {row['percentual']:.1f}%"
                for _, row in total_por_ingrediente.sort_values("percentual", ascending=False).iterrows()
            )
            total_percentual = total_consumo
        else:
            receita_texto = " / ".join(f"{ingrediente} {percentual:.1f}%" for ingrediente, percentual in receita_padrao)
            total_percentual = sum(percentual for _, percentual in receita_padrao)
    else:
        receita_texto = " / ".join(f"{ingrediente} {percentual:.1f}%" for ingrediente, percentual in receita_padrao)
        total_percentual = sum(percentual for _, percentual in receita_padrao)

    st.info(f"Receita total atual: **{receita_texto}**")

    ingredientes_receita = [ingrediente for ingrediente, _ in receita_padrao]
    ingrediente_selecionado = st.pills(
        "Escolha do ingrediente",
        options=ingredientes_receita,
        selection_mode="single",
        default=ingredientes_receita[0],
        help="Selecione o ingrediente que será salvo no lote; a receita total continua sendo apenas um demonstrativo automático."
    )
    st.caption(f"Ingrediente selecionado: **{ingrediente_selecionado}**")

    st.write("💡 **Configure o consumo diário por boi (em Kg) para cada quinzena:**")

    col_q1, col_q2, col_q3, col_q4 = st.columns(4)
    with col_q1:
        q1 = st.number_input("Dia 01 ao 15 (Kg/boi/dia)", min_value=0.0, value=2.0, step=0.5)
        q2 = st.number_input("Dia 16 ao 30 (Kg/boi/dia)", min_value=0.0, value=2.5, step=0.5)
    with col_q2:
        q3 = st.number_input("Dia 31 ao 45 (Kg/boi/dia)", min_value=0.0, value=3.0, step=0.5)
        q4 = st.number_input("Dia 46 ao 60 (Kg/boi/dia)", min_value=0.0, value=3.5, step=0.5)
    with col_q3:
        q5 = st.number_input("Dia 61 ao 75 (Kg/boi/dia)", min_value=0.0, value=4.0, step=0.5)
        q6 = st.number_input("Dia 76 ao 90 (Kg/boi/dia)", min_value=0.0, value=4.5, step=0.5)
    with col_q4:
        q7 = st.number_input("Dia 91 ao 105 (Kg/boi/dia)", min_value=0.0, value=5.0, step=0.5)
        q8 = st.number_input("Dia 106 ao 120 (Kg/boi/dia)", min_value=0.0, value=5.0, step=0.5)

    quinzenas = [q1, q2, q3, q4, q5, q6, q7, q8]

    def salvar_receita(gerar_saidas_no_estoque: bool):
        if total_percentual <= 0:
            st.error("A receita precisa possuir ingredientes com percentual maior que zero.")
            return

        if ingrediente_selecionado not in receita_por_ingrediente:
            st.error("Selecione um ingrediente válido para salvar.")
            return

        percentual_ingrediente = receita_por_ingrediente[ingrediente_selecionado]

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
                qtd_ingrediente = consumo_quinzenal_lote * (percentual_ingrediente / 100.0)
                cursor.execute("""
                    INSERT INTO estoque (data, item, tipo_movimentacao, quantidade_kg, lote_destino)
                    VALUES (?, ?, 'SAÍDA', ?, ?)
                """, (data_vencimento_trato.strftime("%Y-%m-%d"), ingrediente_selecionado, qtd_ingrediente, lote_trato))

        conn.commit()
        conn.close()

        if gerar_saidas_no_estoque:
            st.success(f"🔥 Receita atualizada com sucesso! Total planejado: **{total_geral_kg:,.1f} Kg** por lote, com o ingrediente **{ingrediente_selecionado}** calculado conforme a receita atual.")
        else:
            st.success(f"💾 Receita salva com sucesso! O lote **{lote_trato}** ficou registrado com o ingrediente **{ingrediente_selecionado}**. A receita total continua somente como demonstrativo automático.")
        st.rerun()

    col_acoes_1, col_acoes_2, col_acoes_3 = st.columns(3)
    with col_acoes_1:
        botao_salvar = st.button("💾 Salvar Receita", key="salvar_receita")
    with col_acoes_2:
        botao_atualizar = st.button("✏️ Alterar Receita", key="alterar_receita")
    with col_acoes_3:
        botao_apagar = st.button("🗑️ Apagar Receita", key="apagar_receita")

    if botao_salvar:
        salvar_receita(gerar_saidas_no_estoque=False)

    if botao_apagar:
        conn = conectar_banco()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM programacao_trato WHERE lote = ?", (lote_trato,))
        cursor.execute("DELETE FROM estoque WHERE lote_destino = ? AND tipo_movimentacao = 'SAÍDA'", (lote_trato,))
        conn.commit()
        conn.close()
        st.warning(f"✅ Receita do lote {lote_trato} removida do sistema.")
        st.rerun()

    if botao_atualizar:
        salvar_receita(gerar_saidas_no_estoque=True)

    # --- CRONOGRAMA VISUAL DE MANEJO CALENDÁRIO ---
    st.divider()
    st.subheader(f"📅 Cronograma de Calendário Quinzenal: {lote_trato}")
    
    conn = conectar_banco()
    df_prog = pd.read_sql_query("SELECT item_racao, periodo_dias, consumo_diario_por_cabeca, total_animais, data_inicio FROM programacao_trato WHERE lote = ?", conn, params=(lote_trato,))
    conn.close()
    
    if not df_prog.empty:
        cronograma_dados = []
        data_base_str = df_prog['data_inicio'].iloc[0]
        data_base = datetime.strptime(data_base_str, "%Y-%m-%d")

        for idx, row in df_prog.iterrows():
            data_ini_per = data_base + timedelta(days=idx * 15)
            data_fim_per = data_base + timedelta(days=(idx + 1) * 15 - 1)

            consumo_diario_total = row['consumo_diario_por_cabeca'] * row['total_animais']
            consumo_periodo_total = consumo_diario_total * 15

            cronograma_dados.append({
                "Etapa / Período": row['periodo_dias'],
                "Data de Início": data_ini_per.strftime("%d/%m/%Y"),
                "Data de Término": data_fim_per.strftime("%d/%m/%Y"),
                "Consumo / Boi / Dia": f"{row['consumo_diario_por_cabeca']:.1f} Kg",
                "Trato Diário do Lote": f"{consumo_diario_total:,.1f} Kg/dia",
                "Total no Período (15 dias)": f"{consumo_periodo_total:,.1f} Kg",
                "Receita da Dieta": row['item_racao'],
            })

        df_cronograma_visual = pd.DataFrame(cronograma_dados)
        st.dataframe(df_cronograma_visual, use_container_width=True, hide_index=True)
        st.info("💡 **Dica de Manejo:** Nas datas de transição de períodos, faça a leitura de cocho rigorosa para validar se a quantidade ofertada está batendo com a fome real do lote.")
    else:
        st.info("Nenhuma curva de trato ativa para este lote. Configure os valores e clique em 'Processar Receita' acima.")

# --- ABA 3: GESTÃO DE ESTOQUE ---
with aba_estoque:
    st.header("🌾 Situação Atual do Estoque")
    conn = conectar_banco()
    df_estoque_raw = pd.read_sql_query("SELECT id, data, item, tipo_movimentacao, quantidade_kg, lote_destino FROM estoque", conn)
    conn.close()

    if not df_estoque_raw.empty:
        itens = ["Ração Comercial", "Milho Moído", "Farelo de Soja", "Núcleo/Sal Mineral"]
        for it in itens:
            df_item = df_estoque_raw[df_estoque_raw['item'] == it]
            entradas = df_item[df_item['tipo_movimentacao'] == 'ENTRADA']['quantidade_kg'].sum()
            saidas = df_item[df_item['tipo_movimentacao'] == 'SAÍDA']['quantidade_kg'].sum()
            saldo_atual = entradas - saidas
            if not df_item.empty or saldo_atual != 0:
                st.markdown(f"### {it}: {saldo_atual:,.1f} Kg em estoque")
            if saldo_atual <= 0:
                st.error("🚨 ALERTA CRÍTICO: Estoque zerado ou insuficiente para cobrir as programações quinzenais!")
            elif saldo_atual < 2500:
                st.warning("⚠️ Estoque Baixo: Saldo caindo. Programe nova compra de insumos.")
            else:
                st.success("✅ Saldo positivo para atender o planejamento operacional.")
                st.divider()
                st.subheader("📜 Extrato Geral de Entradas e Saídas Automáticas")
                st.dataframe(df_estoque_raw.sort_values(by="data", ascending=True), use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum saldo ou movimentação de insumos registrada.")

#--- ABA 4: GRÁFICOS ---
with aba_graficos:
    st.header("Análise Visual")
    if not df_todos.empty:
        df_pizza = df_todos.groupby('categoria')['Valor (R$)'].sum().reset_index()
        st.plotly_chart(px.pie(df_pizza, values='Valor (R$)', names='categoria', hole=0.4), use_container_width=True)
    else:
        st.info("Lance transações financeiras para visualizar os gráficos.")

#--- ABA 5: RESUMO EXCEL ---
with aba_resumo:
    st.header("Fechamento e Relatórios")
    if not df_todos.empty:
        st.info("Pronto! Seus relatórios gerenciais estruturados em SQL já podem ser exportados.")
        buffer = io.BytesIO()
        df_todos.to_excel(buffer, index=False, engine="openpyxl")
        st.download_button(
            label="📥 Exportar Dados Financeiros (Excel)",
            data=buffer.getvalue(),
            file_name="Financeiro_ConfinaMais.xlsx",
        )
    else:
        st.info("Sem dados gerados.")