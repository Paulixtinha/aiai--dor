import base64
import json
import os
from datetime import datetime, timezone, timedelta
import requests
import streamlit as st

st.set_page_config(page_title="Controle Nixie", page_icon="⏳", layout="centered")

FUSO_BR = timezone(timedelta(hours=-3))
ARQUIVO_DADOS = "dados.json"
ARQUIVO_MENSAL = "consumo_mensal.json"


# --- PERSISTÊNCIA GENÉRICA (GITHUB API + FALLBACK LOCAL) ---
def usar_github():
    return all(k in st.secrets for k in ("GITHUB_TOKEN", "GITHUB_REPO"))


def carregar_json(nome_arquivo):
    if usar_github():
        repo = st.secrets["GITHUB_REPO"]
        token = st.secrets["GITHUB_TOKEN"]
        url = f"https://api.github.com/repos/{repo}/contents/{nome_arquivo}"
        r = requests.get(url, headers={"Authorization": f"token {token}"})
        if r.status_code == 200:
            conteudo = base64.b64decode(r.json()["content"]).decode("utf-8")
            return json.loads(conteudo), r.json()["sha"]
        return [], None
    else:
        if os.path.exists(nome_arquivo):
            with open(nome_arquivo, "r", encoding="utf-8") as f:
                return json.load(f), None
        return [], None


def salvar_json(nome_arquivo, dados, sha=None, mensagem="Atualização"):
    conteudo_json = json.dumps(dados, indent=2, ensure_ascii=False)
    if usar_github():
        repo = st.secrets["GITHUB_REPO"]
        token = st.secrets["GITHUB_TOKEN"]
        url = f"https://api.github.com/repos/{repo}/contents/{nome_arquivo}"
        payload = {
            "message": mensagem,
            "content": base64.b64encode(conteudo_json.encode("utf-8")).decode("utf-8"),
        }
        if sha:
            payload["sha"] = sha
        r = requests.put(url, headers={"Authorization": f"token {token}"}, json=payload)
        return r.status_code in (200, 201)
    else:
        with open(nome_arquivo, "w", encoding="utf-8") as f:
            f.write(conteudo_json)
        return True


# --- CÁLCULOS DE TEMPO E CONSUMO ---
def tempo_desde_ultima_abertura(dados):
    aberturas = [d for d in dados if d["tipo"] in ("Abertura", "Fim e nova abertura")]
    if not aberturas:
        return None, None
    ultima_str = aberturas[-1].get("data_hora_abertura")
    if not ultima_str:
        return None, None
    ultima_dt = datetime.fromisoformat(ultima_str)
    agora = datetime.now(FUSO_BR)
    diff = agora - ultima_dt
    if diff.total_seconds() < 0:
        return 0, 0
    return diff.days, diff.seconds // 3600


def calcular_media_consumo_atual(dados):
    """Calcula a média diária (g/dia) do ciclo atual descontando perdas/doações."""
    idx_ultima = None
    for i in range(len(dados) - 1, -1, -1):
        if dados[i]["tipo"] in ("Abertura", "Fim e nova abertura"):
            idx_ultima = i
            break

    if idx_ultima is None:
        return None

    abertura = dados[idx_ultima]
    qtd_inicial = float(abertura.get("quantidade_gramas", 0.0))
    dt_abertura = datetime.fromisoformat(abertura["data_hora_abertura"])

    perdas = 0.0
    dt_fim = None
    for reg in dados[idx_ultima + 1 :]:
        if reg["tipo"] == "Perda / Doação":
            perdas += float(reg.get("quantidade_gramas", 0.0))
        elif reg["tipo"] == "Fim" and reg.get("data_fim"):
            dt_fim = datetime.fromisoformat(reg["data_fim"]).replace(tzinfo=FUSO_BR)

    qtd_liquida = max(0.0, qtd_inicial - perdas)
    dt_ref = dt_fim if dt_fim else datetime.now(FUSO_BR)
    dias_decorridos = max((dt_ref - dt_abertura).total_seconds() / 86400.0, 1.0)
    return qtd_liquida / dias_decorridos


def verificar_snapshot_24h(media_atual):
    """Salva a média de consumo atrelada ao mês a cada 24h em consumo_mensal.json."""
    if media_atual is None or st.session_state.get("snapshot_verificado"):
        return

    historico, sha = carregar_json(ARQUIVO_MENSAL)
    agora = datetime.now(FUSO_BR)

    deve_salvar = False
    if not historico:
        deve_salvar = True
    else:
        ultimo_dt = datetime.fromisoformat(historico[-1]["registrado_em"])
        if (agora - ultimo_dt) >= timedelta(hours=24):
            deve_salvar = True

    if deve_salvar:
        historico.append({
            "mes": agora.strftime("%Y-%m"),
            "data": agora.strftime("%Y-%m-%d"),
            "registrado_em": agora.isoformat(),
            "media_diaria_g": round(media_atual, 2),
        })
        salvar_json(
            ARQUIVO_MENSAL,
            historico,
            sha,
            mensagem=f"Snapshot diário de consumo ({agora.strftime('%d/%m/%Y')})",
        )

    st.session_state.snapshot_verificado = True


# --- PAINEL NIXIE TUBES (DIAS E HORAS) ---
def render_nixie(dias, horas):
    txt_dias = f"{dias:02d}" if dias is not None else "--"
    txt_horas = f"{horas:02d}" if horas is not None else "--"

    tubos_dias = "".join(f'<div class="nixie-tube"><span>{d}</span></div>' for d in txt_dias)
    tubos_horas = "".join(f'<div class="nixie-tube"><span>{h}</span></div>' for h in txt_horas)

    st.markdown(
        f"""
        <style>
        .nixie-panel {{
            display: flex;
            flex-direction: column;
            align-items: center;
            background: #111111;
            border: 3px solid #2c2c2c;
            border-radius: 16px;
            padding: 20px 12px;
            margin-bottom: 24px;
            box-shadow: inset 0 0 25px #000000, 0 8px 20px rgba(0,0,0,0.6);
        }}
        .nixie-groups {{
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 16px;
        }}
        .nixie-group {{
            display: flex;
            flex-direction: column;
            align-items: center;
        }}
        .nixie-row {{
            display: flex;
            gap: 8px;
        }}
        .nixie-tube {{
            width: 56px;
            height: 92px;
            background: radial-gradient(circle at 50% 45%, #3a1800 0%, #140800 65%, #080400 100%);
            border: 2px solid #443322;
            border-radius: 28px 28px 10px 10px;
            display: flex;
            align-items: center;
            justify-content: center;
            box-shadow: inset 0 0 16px rgba(255, 110, 0, 0.35), 0 0 10px rgba(255, 90, 0, 0.25);
        }}
        .nixie-tube span {{
            font-family: 'Courier New', monospace;
            font-size: 48px;
            font-weight: bold;
            color: #ff9d2e;
            text-shadow: 0 0 8px #ff6a00, 0 0 16px #ff4500, 0 0 28px #ff2a00;
        }}
        .nixie-sep {{
            font-family: 'Courier New', monospace;
            font-size: 42px;
            font-weight: bold;
            color: #ff9d2e;
            text-shadow: 0 0 10px #ff4500;
            margin-bottom: 20px;
        }}
        .nixie-sublabel {{
            margin-top: 8px;
            color: #b88a5a;
            font-size: 11px;
            letter-spacing: 2px;
            text-transform: uppercase;
        }}
        .nixie-title {{
            margin-top: 14px;
            color: #8c6a46;
            font-size: 12px;
            letter-spacing: 1.5px;
            text-transform: uppercase;
        }}
        </style>
        <div class="nixie-panel">
            <div class="nixie-groups">
                <div class="nixie-group">
                    <div class="nixie-row">{tubos_dias}</div>
                    <div class="nixie-sublabel">Dias</div>
                </div>
                <div class="nixie-sep">:</div>
                <div class="nixie-group">
                    <div class="nixie-row">{tubos_horas}</div>
                    <div class="nixie-sublabel">Horas</div>
                </div>
            </div>
            <div class="nixie-title">Desde a última abertura</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# --- CONTROLE DE TELAS ---
if "tela" not in st.session_state:
    st.session_state.tela = "inicio"
if "opcao" not in st.session_state:
    st.session_state.opcao = "Abertura"
if "momento_clique" not in st.session_state:
    st.session_state.momento_clique = datetime.now(FUSO_BR)

dados, sha = carregar_json(ARQUIVO_DADOS)
media_atual = calcular_media_consumo_atual(dados)
verificar_snapshot_24h(media_atual)

# ==================== TELA 1 ====================
if st.session_state.tela == "inicio":
    dias, horas = tempo_desde_ultima_abertura(dados)
    render_nixie(dias, horas)

    opcao = st.selectbox(
        "Selecione o tipo de registro:",
        ["Abertura", "Fim", "Fim e nova abertura", "Perda / Doação"],
    )

    if st.button("Confirmar", type="primary", use_container_width=True):
        st.session_state.opcao = opcao
        st.session_state.momento_clique = datetime.now(FUSO_BR)
        st.session_state.tela = "formulario"
        st.rerun()

    st.divider()
    if media_atual is not None:
        st.metric(label="Média de consumo atual", value=f"{media_atual:.2f} g / dia")
    else:
        st.metric(label="Média de consumo atual", value="-- g / dia")

# ==================== TELA 2 ====================
elif st.session_state.tela == "formulario":
    opcao = st.session_state.opcao
    clique = st.session_state.momento_clique
    st.subheader(f"Registro: {opcao}")

    with st.form("form_registro"):
        data_fim = None
        qtd_gramas = None
        data_abertura = None
        hora_abertura = None
        data_perda = None
        hora_perda = None

        if opcao in ("Fim", "Fim e nova abertura"):
            st.markdown("**Dados do Fim**")
            data_fim = st.date_input("Data de fim", value=clique.date(), format="DD/MM/YYYY")

        if opcao == "Fim e nova abertura":
            st.divider()

        if opcao in ("Abertura", "Fim e nova abertura"):
            st.markdown("**Dados da Nova Abertura**")
            qtd_gramas = st.number_input("Quantidade (gramas)", min_value=0.0, value=20.0, step=1.0)
            col1, col2 = st.columns(2)
            with col1:
                data_abertura = st.date_input("Data de abertura", value=clique.date(), format="DD/MM/YYYY")
            with col2:
                hora_abertura = st.time_input("Hora de abertura (Brasília)", value=clique.time().replace(second=0, microsecond=0))

        if opcao == "Perda / Doação":
            st.markdown("**Dados da Perda / Doação**")
            qtd_gramas = st.number_input("Quantidade perdida/doada (gramas)", min_value=0.0, value=1.0, step=0.5)
            col1, col2 = st.columns(2)
            with col1:
                data_perda = st.date_input("Data", value=clique.date(), format="DD/MM/YYYY")
            with col2:
                hora_perda = st.time_input("Hora (Brasília)", value=clique.time().replace(second=0, microsecond=0))

        confirmar = st.form_submit_button("Confirmar registro", type="primary", use_container_width=True)

    if confirmar:
        novo_registro = {
            "tipo": opcao,
            "registrado_em": datetime.now(FUSO_BR).isoformat(),
        }
        if data_fim is not None:
            novo_registro["data_fim"] = data_fim.isoformat()
        if data_abertura is not None and hora_abertura is not None:
            dt_abertura = datetime.combine(data_abertura, hora_abertura, tzinfo=FUSO_BR)
            novo_registro["quantidade_gramas"] = qtd_gramas
            novo_registro["data_hora_abertura"] = dt_abertura.isoformat()
        if data_perda is not None and hora_perda is not None:
            dt_perda = datetime.combine(data_perda, hora_perda, tzinfo=FUSO_BR)
            novo_registro["quantidade_gramas"] = qtd_gramas
            novo_registro["data_hora_perda"] = dt_perda.isoformat()

        dados.append(novo_registro)
        msg = f"Registro: {opcao} ({datetime.now(FUSO_BR).strftime('%d/%m/%Y %H:%M')})"
        if salvar_json(ARQUIVO_DADOS, dados, sha, mensagem=msg):
            st.success("Registro salvo com sucesso!")
            st.session_state.tela = "inicio"
            st.rerun()
        else:
            st.error("Erro ao salvar no GitHub. Verifique o token e o nome do repositório.")

    if st.button("← Voltar", use_container_width=True):
        st.session_state.tela = "inicio"
        st.rerun()
