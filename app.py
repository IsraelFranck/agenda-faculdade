import streamlit as st
import sqlite3
from datetime import date, timedelta, time, datetime
from io import BytesIO
import json

# ReportLab (PDF bonito)
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib.units import cm

# Google Calendar
from google.oauth2 import service_account
from googleapiclient.discovery import build


# =========================
# GOOGLE CALENDAR HELPERS
# =========================
SCOPES = ["https://www.googleapis.com/auth/calendar"]
TZ = "America/Sao_Paulo"


def calendar_config_ok() -> bool:
    """Retorna True se os secrets necessários existirem."""
    try:
        _ = st.secrets["calendar_id"]
        _ = st.secrets["google_service_account"]
        return True
    except Exception:
        return False


def get_calendar_service():
    sa_info = st.secrets["google_service_account"]
    creds = service_account.Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def inserir_evento_google_calendar(
    calendar_id: str,
    summary: str,
    description: str = "",
    start_dt: datetime | None = None,
    end_dt: datetime | None = None,
    all_day_date: date | None = None,
):
    """
    Insere evento no Google Calendar.
    - Se all_day_date for fornecido, cria evento de DIA INTEIRO.
    - Caso contrário, usa start_dt/end_dt como dateTime.
    """
    service = get_calendar_service()

    if all_day_date is not None:
        # Evento de dia inteiro: usa "date"
        event = {
            "summary": summary,
            "description": description,
            "start": {"date": all_day_date.isoformat()},
            "end": {"date": (all_day_date + timedelta(days=1)).isoformat()},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": 0}],
            },
        }
    else:
        if start_dt is None or end_dt is None:
            raise ValueError("Para evento com horário, start_dt e end_dt são obrigatórios.")
        event = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": TZ},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": TZ},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": 0}],
            },
        }

    return service.events().insert(calendarId=calendar_id, body=event).execute()


def criar_lembrete_7h_dia_anterior(
    tipo: str,
    titulo: str,
    materia: str,
    data_evento: date,
    descricao: str = "",
    criar_evento_principal: bool = True,
):
    """
    Cria:
    1) Evento principal (dia inteiro) na data do evento (opcional)
    2) Evento-lembrete às 07:00 do dia anterior
    """
    if not calendar_config_ok():
        raise RuntimeError("Secrets do Google Agenda não configurados (calendar_id/google_service_account).")

    calendar_id = st.secrets["calendar_id"]

    # Evento principal (dia inteiro)
    if criar_evento_principal:
        inserir_evento_google_calendar(
            calendar_id=calendar_id,
            summary=f"{tipo}: {materia} — {titulo}",
            description=(descricao or "").strip(),
            all_day_date=data_evento,
        )

    # Evento lembrete 07:00 do dia anterior
    dia_anterior = data_evento - timedelta(days=1)

    lembrete_inicio = datetime.combine(dia_anterior, time(7, 0))
    lembrete_fim = datetime.combine(dia_anterior, time(7, 5))

    desc = f"Matéria: {materia}\nData: {data_evento.isoformat()}\n\n{(descricao or '').strip()}".strip()

    inserir_evento_google_calendar(
        calendar_id=calendar_id,
        summary=f"🚨 Amanhã: {tipo} — {materia} ({titulo})",
        description=desc,
        start_dt=lembrete_inicio,
        end_dt=lembrete_fim,
    )


# =========================
# CONFIG
# =========================
DB_NAME = "faculdade.db"
WEEKDAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]


# =========================
# DB HELPERS
# =========================
def conectar():
    return sqlite3.connect(DB_NAME, check_same_thread=False)


def criar_tabelas():
    conn = conectar()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS materias (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL,
        professor TEXT,
        dificuldade INTEGER DEFAULT 3
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS compromissos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tipo TEXT NOT NULL,              -- Prova / Trabalho
        titulo TEXT NOT NULL,
        materia_id INTEGER,
        data TEXT NOT NULL,              -- ISO yyyy-mm-dd
        descricao TEXT,
        feito INTEGER DEFAULT 0,
        FOREIGN KEY (materia_id) REFERENCES materias(id)
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS tarefas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        titulo TEXT NOT NULL,
        materia_id INTEGER,
        prazo TEXT,                      -- ISO yyyy-mm-dd ou NULL
        feito INTEGER DEFAULT 0,
        FOREIGN KEY (materia_id) REFERENCES materias(id)
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS aulas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        weekday INTEGER NOT NULL,         -- 0=Seg ... 6=Dom
        inicio TEXT NOT NULL,             -- HH:MM
        fim TEXT NOT NULL,                -- HH:MM
        materia_id INTEGER,
        FOREIGN KEY (materia_id) REFERENCES materias(id)
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS disponibilidade (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        weekday INTEGER NOT NULL,         -- 0=Seg ... 6=Dom
        minutos INTEGER NOT NULL
    )""")

    conn.commit()
    conn.close()


def dias_para(data_iso: str) -> int:
    try:
        alvo = date.fromisoformat(data_iso)
        return (alvo - date.today()).days
    except:
        return 0


def to_hhmm(t: time) -> str:
    return f"{t.hour:02d}:{t.minute:02d}"


def hhmm_para_minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def listar_materias_full():
    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT id, nome, professor, dificuldade FROM materias ORDER BY nome")
    rows = cur.fetchall()
    conn.close()
    return rows


def listar_materias():
    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT id, nome FROM materias ORDER BY nome")
    rows = cur.fetchall()
    conn.close()
    return rows


def get_counts():
    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM materias")
    materias = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM compromissos WHERE feito=0")
    comps_pend = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM tarefas WHERE feito=0")
    tars_pend = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM aulas")
    aulas = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM disponibilidade")
    dispo = cur.fetchone()[0]
    conn.close()
    return materias, comps_pend, tars_pend, aulas, dispo


def apagar_todos_os_dados_e_zerar_ids():
    conn = conectar()
    cur = conn.cursor()

    cur.execute("DELETE FROM aulas")
    cur.execute("DELETE FROM disponibilidade")
    cur.execute("DELETE FROM compromissos")
    cur.execute("DELETE FROM tarefas")
    cur.execute("DELETE FROM materias")

    cur.execute("DELETE FROM sqlite_sequence WHERE name IN ('aulas','disponibilidade','compromissos','tarefas','materias')")
    conn.commit()

    try:
        cur.execute("VACUUM")
        conn.commit()
    except:
        pass

    conn.close()


# =========================
# “INTELIGÊNCIA” (CRONOGRAMA)
# =========================
def carregar_disponibilidade():
    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT weekday, minutos FROM disponibilidade")
    rows = cur.fetchall()
    conn.close()

    dispo = {i: 0 for i in range(7)}
    for wd, mins in rows:
        dispo[int(wd)] = int(mins)
    return dispo


def carregar_aulas():
    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT weekday, inicio, fim, materia_id FROM aulas")
    rows = cur.fetchall()
    conn.close()

    aulas = {i: [] for i in range(7)}
    for wd, ini, fim, mid in rows:
        aulas[int(wd)].append((hhmm_para_minutos(ini), hhmm_para_minutos(fim), mid))

    for wd in aulas:
        aulas[wd].sort(key=lambda x: x[0])
    return aulas


def materias_vistas_no_dia(aulas, weekday):
    vistos = []
    for ini, fim, mid in aulas.get(weekday, []):
        if mid is not None:
            vistos.append(mid)
    return list(set(vistos))


def carregar_prazos_pendentes_por_materia():
    conn = conectar()
    cur = conn.cursor()

    cur.execute("""
        SELECT tipo, titulo, materia_id, data
        FROM compromissos
        WHERE feito=0 AND materia_id IS NOT NULL
        ORDER BY date(data)
    """)
    comps = cur.fetchall()

    cur.execute("""
        SELECT 'Tarefa' as tipo, titulo, materia_id, prazo
        FROM tarefas
        WHERE feito=0 AND materia_id IS NOT NULL AND prazo IS NOT NULL
        ORDER BY date(prazo)
    """)
    tars = cur.fetchall()

    conn.close()

    out = {}
    hoje = date.today()

    def add(tp, tit, mid, dt):
        if not dt:
            return
        try:
            dd = date.fromisoformat(dt)
        except:
            return
        delta = (dd - hoje).days
        out.setdefault(mid, []).append((tp, tit, dt, delta))

    for tp, tit, mid, dt in comps:
        add(tp, tit, int(mid), dt)
    for tp, tit, mid, dt in tars:
        add(tp, tit, int(mid), dt)

    for mid in out:
        out[mid].sort(key=lambda x: x[3])
    return out


def proximo_prazo_relevante(itens):
    if not itens:
        return None
    futuros = [x for x in itens if x[3] >= 0]
    if futuros:
        return futuros[0]
    return sorted(itens, key=lambda x: abs(x[3]))[0]


def score_materia(dificuldade: int, delta_prazo, foi_vista_hoje: bool):
    s = 0.0
    s += dificuldade * 2.5
    if delta_prazo is not None:
        if delta_prazo == 0: s += 15
        elif delta_prazo == 1: s += 12
        elif delta_prazo <= 3: s += 8
        elif delta_prazo <= 7: s += 4
        else: s += 2
    if foi_vista_hoje:
        s += 2.0
    return s


def gerar_cronograma_detalhado(
    hoje: date,
    dias: int,
    sessao_min: int,
    pausa_min: int,
    evitar_repeticao: bool = True,
    equilibrar_sem_prazos: bool = True
):
    materias_full = listar_materias_full()
    if not materias_full:
        return []

    materias_ids = [m[0] for m in materias_full]
    dif = {m[0]: int(m[3]) for m in materias_full}
    nome = {m[0]: m[1] for m in materias_full}

    dispo = carregar_disponibilidade()
    aulas = carregar_aulas()
    prazos_map = carregar_prazos_pendentes_por_materia()

    ha_prazos_futuros = False
    for _mid, itens in prazos_map.items():
        if any(delta >= 0 for (_, _, _, delta) in itens):
            ha_prazos_futuros = True
            break

    plano = []
    last_mid = None

    for i in range(dias):
        dia = hoje + timedelta(days=i)
        wd = dia.weekday()
        mins_dia = dispo.get(wd, 0)
        if mins_dia <= 0:
            continue

        vistos = set(materias_vistas_no_dia(aulas, wd))

        scores = []
        for mid in materias_ids:
            itens = prazos_map.get(mid, [])
            prox = proximo_prazo_relevante(itens)
            delta = prox[3] if prox else None
            delta_score = delta if (delta is not None and delta >= 0) else None

            if ha_prazos_futuros:
                s = score_materia(dif.get(mid, 3), delta_score, (mid in vistos))
            else:
                if equilibrar_sem_prazos:
                    s = 1.0 + (dif.get(mid, 3) - 1) * 0.4
                    if mid in vistos:
                        s += 0.8
                else:
                    s = score_materia(dif.get(mid, 3), None, (mid in vistos))

            scores.append((mid, s))

        scores.sort(key=lambda x: x[1], reverse=True)

        bloco = sessao_min + pausa_min
        qtd = mins_dia // bloco
        if qtd == 0 and mins_dia >= sessao_min:
            qtd = 1

        pick_index = 0
        for _sess_idx in range(qtd):
            chosen = None
            tries = 0
            while tries < len(scores):
                mid = scores[pick_index % len(scores)][0]
                pick_index += 1
                tries += 1
                if evitar_repeticao and last_mid is not None and mid == last_mid and len(scores) > 1:
                    continue
                chosen = mid
                break
            if chosen is None:
                chosen = scores[0][0]

            mid = chosen
            last_mid = mid

            itens = prazos_map.get(mid, [])
            prox = proximo_prazo_relevante(itens)

            prazo_relevante = ""
            if prox:
                tp, tit, dt, delta = prox
                dow = WEEKDAYS[date.fromisoformat(dt).weekday()]
                when = f"{dt} ({dow})"
                if delta >= 0:
                    prazo_relevante = f"{tp}: {tit} • {when} • faltam {delta} dia(s)"
                else:
                    prazo_relevante = f"{tp}: {tit} • {when} • ATRASADO {abs(delta)} dia(s)"

            motivo = f"Dificuldade {dif.get(mid, 3)}/5"
            if mid in vistos:
                motivo += " • Reforço pós-aula"
            if prazo_relevante:
                motivo += " • " + prazo_relevante
            else:
                if not ha_prazos_futuros and equilibrar_sem_prazos:
                    motivo += " • Distribuição equilibrada (sem prazos cadastrados)"

            plano.append({
                "data": dia.isoformat(),
                "weekday": WEEKDAYS[wd],
                "materia": nome.get(mid, "—"),
                "duracao_min": sessao_min,
                "motivo": motivo,
                "prazo_relevante": prazo_relevante
            })

    return plano


# =========================
# PDFs BONITOS
# =========================
def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 9)
    canvas.setFillGray(0.35)
    canvas.drawString(2*cm, 1.2*cm, f"Gerado em {date.today().isoformat()} • Agenda da Faculdade")
    canvas.drawRightString(A4[0] - 2*cm, 1.2*cm, f"Página {doc.page}")
    canvas.restoreState()


def _safe(s):
    return "" if s is None else str(s)


def gerar_pdf_cronograma(plano: list, dias: int, sessao: int, pausa: int) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=2*cm, rightMargin=2*cm,
        topMargin=2*cm, bottomMargin=2*cm
    )
    styles = getSampleStyleSheet()

    title = ParagraphStyle("title", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=18, spaceAfter=12)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, spaceBefore=10, spaceAfter=6)
    normal = ParagraphStyle("normal", parent=styles["BodyText"], fontName="Helvetica", fontSize=10, leading=13)
    small = ParagraphStyle("small", parent=styles["BodyText"], fontName="Helvetica", fontSize=8, leading=10)

    story = []
    story.append(Paragraph("Cronograma Inteligente de Estudos", title))
    story.append(Paragraph(
        f"Janela: <b>{dias} dia(s)</b> • Sessão: <b>{sessao} min</b> • Pausa: <b>{pausa} min</b>",
        normal
    ))
    story.append(Spacer(1, 0.5*cm))

    if not plano:
        story.append(Paragraph("Nenhum item no cronograma. Cadastre matérias e disponibilidade.", normal))
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
        return buf.getvalue()

    total_sessoes = len(plano)
    total_min = sum(int(x.get("duracao_min", 0)) for x in plano)
    resumo_por_materia = {}
    for x in plano:
        mat = _safe(x.get("materia"))
        resumo_por_materia[mat] = resumo_por_materia.get(mat, 0) + int(x.get("duracao_min", 0))

    top = sorted(resumo_por_materia.items(), key=lambda kv: kv[1], reverse=True)[:5]
    top_txt = ", ".join([f"{m} ({mins//60}h{mins%60:02d})" for m, mins in top])

    story.append(Paragraph("Resumo", h2))
    story.append(Paragraph(f"Total de sessões: <b>{total_sessoes}</b>", normal))
    story.append(Paragraph(f"Tempo total planejado: <b>{total_min//60}h{total_min%60:02d}</b>", normal))
    story.append(Paragraph(f"Top prioridades (tempo): <b>{_safe(top_txt)}</b>", normal))
    story.append(Spacer(1, 0.5*cm))

    by_day = {}
    for x in plano:
        by_day.setdefault(x["data"], []).append(x)

    story.append(Paragraph("Cronograma por dia", h2))

    col_sessao = 1.2 * cm
    col_materia = 4.2 * cm
    col_duracao = 2.0 * cm
    col_detalhes = doc.width - (col_sessao + col_materia + col_duracao)

    for dia, itens in sorted(by_day.items(), key=lambda kv: kv[0]):
        weekday = itens[0].get("weekday", "")
        story.append(Paragraph(f"<b>{dia}</b> ({_safe(weekday)})", styles["Heading3"]))
        story.append(Spacer(1, 0.2*cm))

        data_table = [[
            Paragraph("<b>Sessão</b>", small),
            Paragraph("<b>Matéria</b>", small),
            Paragraph("<b>Duração</b>", small),
            Paragraph("<b>Detalhes (prazo / reforço)</b>", small),
        ]]

        for i, it in enumerate(itens, start=1):
            detalhes = _safe(it.get("prazo_relevante") or it.get("motivo"))
            data_table.append([
                Paragraph(str(i), small),
                Paragraph(_safe(it.get("materia")), small),
                Paragraph(f"{int(it.get('duracao_min', 0))} min", small),
                Paragraph(detalhes, small),
            ])

        t = Table(
            data_table,
            colWidths=[col_sessao, col_materia, col_duracao, col_detalhes],
            repeatRows=1
        )
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDDDDD")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t)
        story.append(Spacer(1, 0.45*cm))

    story.append(PageBreak())
    story.append(Paragraph("Resumo por matéria (tempo total)", h2))

    resumo_table = [[Paragraph("<b>Matéria</b>", normal),
                     Paragraph("<b>Minutos</b>", normal),
                     Paragraph("<b>Horas</b>", normal)]]

    for mat, mins in sorted(resumo_por_materia.items(), key=lambda kv: kv[1], reverse=True):
        resumo_table.append([
            Paragraph(_safe(mat), normal),
            Paragraph(str(mins), normal),
            Paragraph(f"{mins//60}h{mins%60:02d}", normal),
        ])

    t2 = Table(resumo_table, colWidths=[doc.width * 0.60, doc.width * 0.20, doc.width * 0.20], repeatRows=1)
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDDDDD")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t2)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def gerar_pdf_proximos7(dados: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=2*cm, rightMargin=2*cm,
        topMargin=2*cm, bottomMargin=2*cm
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle("title", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=18, spaceAfter=12)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, spaceBefore=10, spaceAfter=6)
    normal = ParagraphStyle("normal", parent=styles["BodyText"], fontName="Helvetica", fontSize=10, leading=13)
    small = ParagraphStyle("small", parent=styles["BodyText"], fontName="Helvetica", fontSize=8, leading=10)

    story = []
    story.append(Paragraph("Prazos dos Próximos 7 Dias", title))
    story.append(Paragraph(f"Janela: <b>hoje + 7 dias</b> • Gerado em <b>{date.today().isoformat()}</b>", normal))
    story.append(Spacer(1, 0.5*cm))

    comps = dados.get("compromissos", [])
    tars = dados.get("tarefas", [])

    if not comps and not tars:
        story.append(Paragraph("Nada urgente nos próximos 7 dias 🎉", normal))
        doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
        return buf.getvalue()

    if comps:
        story.append(Paragraph("Provas / Trabalhos", h2))
        table_data = [[
            Paragraph("<b>Data</b>", small),
            Paragraph("<b>Dia</b>", small),
            Paragraph("<b>Faltam</b>", small),
            Paragraph("<b>Tipo</b>", small),
            Paragraph("<b>Título</b>", small),
            Paragraph("<b>Matéria</b>", small),
        ]]
        for x in comps:
            table_data.append([
                Paragraph(_safe(x.get("data")), small),
                Paragraph(_safe(x.get("weekday")), small),
                Paragraph(f"{_safe(x.get('faltam'))} dia(s)", small),
                Paragraph(_safe(x.get("tipo")), small),
                Paragraph(_safe(x.get("titulo")), small),
                Paragraph(_safe(x.get("materia")), small),
            ])
        t = Table(table_data, colWidths=[2.2*cm, 1.2*cm, 1.6*cm, 2.4*cm, 5.2*cm,
                                        doc.width - (2.2*cm+1.2*cm+1.6*cm+2.4*cm+5.2*cm)], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDDDDD")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t)
        story.append(Spacer(1, 0.45*cm))

    if tars:
        story.append(Paragraph("Tarefas com prazo", h2))
        table_data = [[
            Paragraph("<b>Prazo</b>", small),
            Paragraph("<b>Dia</b>", small),
            Paragraph("<b>Faltam</b>", small),
            Paragraph("<b>Tarefa</b>", small),
            Paragraph("<b>Matéria</b>", small),
        ]]
        for x in tars:
            table_data.append([
                Paragraph(_safe(x.get("prazo")), small),
                Paragraph(_safe(x.get("weekday")), small),
                Paragraph(f"{_safe(x.get('faltam'))} dia(s)", small),
                Paragraph(_safe(x.get("titulo")), small),
                Paragraph(_safe(x.get("materia")), small),
            ])

        w1, w2, w3, w5 = 2.2*cm, 1.2*cm, 1.6*cm, 3.0*cm
        w4 = doc.width - (w1 + w2 + w3 + w5)
        t2 = Table(table_data, colWidths=[w1, w2, w3, w4, w5], repeatRows=1)
        t2.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDDDDD")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t2)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


# =========================
# BACKUP JSON (EXPORT/IMPORT)
# =========================
def exportar_json() -> bytes:
    conn = conectar()
    cur = conn.cursor()

    cur.execute("SELECT id, nome, professor, dificuldade FROM materias")
    materias = cur.fetchall()

    cur.execute("SELECT id, tipo, titulo, materia_id, data, descricao, feito FROM compromissos")
    compromissos = cur.fetchall()

    cur.execute("SELECT id, titulo, materia_id, prazo, feito FROM tarefas")
    tarefas = cur.fetchall()

    cur.execute("SELECT id, weekday, inicio, fim, materia_id FROM aulas")
    aulas = cur.fetchall()

    cur.execute("SELECT id, weekday, minutos FROM disponibilidade")
    dispo = cur.fetchall()

    conn.close()

    payload = {
        "version": 1,
        "exported_at": date.today().isoformat(),
        "materias": materias,
        "compromissos": compromissos,
        "tarefas": tarefas,
        "aulas": aulas,
        "disponibilidade": dispo,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def importar_json(file_bytes: bytes, substituir: bool = True) -> tuple[bool, str]:
    try:
        data = json.loads(file_bytes.decode("utf-8"))
        if "version" not in data:
            return False, "Arquivo inválido (sem versão)."
    except Exception as e:
        return False, f"Não consegui ler o JSON: {e}"

    if substituir:
        apagar_todos_os_dados_e_zerar_ids()

    conn = conectar()
    cur = conn.cursor()

    try:
        for _, nome, prof, dif in data.get("materias", []):
            cur.execute("INSERT INTO materias (nome, professor, dificuldade) VALUES (?, ?, ?)",
                        (nome, prof, dif))

        for _, tipo, titulo, materia_id, dt, desc, feito in data.get("compromissos", []):
            mid = materia_id if materia_id is not None else None
            cur.execute("""INSERT INTO compromissos (tipo, titulo, materia_id, data, descricao, feito)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (tipo, titulo, mid, dt, desc, feito))

        for _, titulo, materia_id, prazo, feito in data.get("tarefas", []):
            mid = materia_id if materia_id is not None else None
            cur.execute("""INSERT INTO tarefas (titulo, materia_id, prazo, feito)
                           VALUES (?, ?, ?, ?)""",
                        (titulo, mid, prazo, feito))

        for _, wd, ini, fim, materia_id in data.get("aulas", []):
            mid = materia_id if materia_id is not None else None
            cur.execute("INSERT INTO aulas (weekday, inicio, fim, materia_id) VALUES (?, ?, ?, ?)",
                        (wd, ini, fim, mid))

        cur.execute("DELETE FROM disponibilidade")
        for _, wd, mins in data.get("disponibilidade", []):
            cur.execute("INSERT INTO disponibilidade (weekday, minutos) VALUES (?, ?)", (wd, mins))

        conn.commit()
        conn.close()
        return True, "Importação concluída."
    except Exception as e:
        conn.rollback()
        conn.close()
        return False, f"Falha ao importar: {e}"


# =========================
# UI
# =========================
st.set_page_config(page_title="Agenda da Faculdade", page_icon="📚", layout="wide")

st.markdown("""
<style>
.block-container { padding-top: 1.2rem; }
h1, h2, h3 { letter-spacing: -0.2px; }
.stButton>button, .stDownloadButton>button {
  border-radius: 12px;
  padding: 0.55rem 1rem;
}
</style>
""", unsafe_allow_html=True)

criar_tabelas()

st.title("📚 Agenda da Faculdade — Inteligente")
st.caption("Simples, prático e feito para leigos (com editar/excluir e PDFs organizados).")

materias_count, comps_pend, tars_pend, aulas_count, dispo_count = get_counts()

with st.sidebar:
    st.subheader("✅ Checklist de configuração")
    step1 = materias_count > 0
    step2 = dispo_count > 0
    step3 = aulas_count > 0
    st.write(("✅" if step1 else "⬜"), "1) Matérias cadastradas")
    st.write(("✅" if step2 else "⬜"), "2) Disponibilidade definida")
    st.write(("✅" if step3 else "⬜"), "3) Aulas cadastradas (opcional)")

    st.divider()

    st.subheader("📅 Google Agenda")
    if calendar_config_ok():
        st.success("Secrets detectados ✅")
        # Teste rápido
        with st.expander("Teste rápido (criar evento agora)"):
            if st.button("Criar evento teste (hoje + 1 min)", key="btn_teste_calendar"):
                try:
                    now = datetime.now()
                    start = now + timedelta(minutes=1)
                    end = start + timedelta(minutes=5)
                    inserir_evento_google_calendar(
                        calendar_id=st.secrets["calendar_id"],
                        summary="✅ Teste Agenda (Streamlit)",
                        description="Se você está vendo isso, a integração funcionou.",
                        start_dt=start,
                        end_dt=end,
                    )
                    st.success("Evento teste criado! Veja na agenda.")
                except Exception as e:
                    st.error(f"Falhou ao criar evento: {e}")
                    st.info("Causas comuns: calendário NÃO foi compartilhado com a service account, ou calendar_id errado.")
    else:
        st.warning("Secrets NÃO encontrados.")
        st.caption("Você precisa de: calendar_id e [google_service_account] em Settings → Secrets.")

    st.divider()

    st.subheader("🧰 Backup (para não perder nada)")
    st.download_button(
        "Exportar meus dados (JSON)",
        data=exportar_json(),
        file_name=f"backup_agenda_{date.today().isoformat()}.json",
        mime="application/json",
        key="dl_backup_json"
    )

    up = st.file_uploader("Importar backup (JSON)", type=["json"], key="upl_backup_json")
    substituir = st.checkbox("Substituir tudo pelo backup", value=True, key="chk_substituir_backup")
    if st.button("Importar backup", key="btn_importar_backup", type="primary"):
        if not up:
            st.warning("Selecione um arquivo .json primeiro.")
        else:
            ok, msg = importar_json(up.read(), substituir=substituir)
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

    st.divider()

    with st.expander("⚠️ Reset total (apaga tudo)"):
        st.warning("Isso apaga TUDO e zera os IDs (volta a contar do 1).")
        if st.button("APAGAR TUDO E ZERAR IDs", key="btn_reset_total", type="primary"):
            apagar_todos_os_dados_e_zerar_ids()
            st.success("Tudo apagado. Recomeçando do zero.")
            st.rerun()

# Cards
c1, c2, c3, c4 = st.columns(4)
c1.metric("Matérias", materias_count)
c2.metric("Pendências (provas/trabalhos)", comps_pend)
c3.metric("Pendências (tarefas)", tars_pend)
c4.metric("Aulas cadastradas", aulas_count)

tabs = st.tabs([
    "📘 Matérias",
    "📝 Provas/Trabalhos",
    "✅ Tarefas",
    "🗓️ Aulas & Disponibilidade",
    "🧠 Cronograma Inteligente",
    "⏳ Próximos 7 dias",
])

# =========================
# TAB: MATÉRIAS (CRUD)
# =========================
with tabs[0]:
    st.subheader("Matérias")

    colA, colB = st.columns([1, 1])
    with colA:
        st.markdown("### ➕ Cadastrar")
        with st.form("form_add_materia", clear_on_submit=True):
            nome = st.text_input("Nome da matéria", placeholder="Ex.: Farmacologia")
            professor = st.text_input("Professor (opcional)", placeholder="Ex.: Prof. Ana")
            dificuldade = st.slider("Dificuldade (1 fácil → 5 difícil)", 1, 5, 3)
            ok = st.form_submit_button("Salvar", type="primary")
        if ok:
            if not nome.strip():
                st.warning("Digite o nome da matéria.")
            else:
                conn = conectar()
                cur = conn.cursor()
                cur.execute("INSERT INTO materias (nome, professor, dificuldade) VALUES (?, ?, ?)",
                            (nome.strip(), professor.strip(), int(dificuldade)))
                conn.commit()
                conn.close()
                st.success("Matéria salva!")
                st.rerun()

    with colB:
        st.markdown("### ✏️ Editar / 🗑️ Excluir")
        mats = listar_materias_full()
        if not mats:
            st.info("Cadastre pelo menos 1 matéria para editar.")
        else:
            options = {f"{m[1]} (ID {m[0]})": m[0] for m in mats}
            escolha = st.selectbox("Escolha uma matéria", list(options.keys()), key="sel_edit_materia")
            mid = options[escolha]

            conn = conectar()
            cur = conn.cursor()
            cur.execute("SELECT id, nome, professor, dificuldade FROM materias WHERE id=?", (mid,))
            row = cur.fetchone()
            conn.close()

            with st.form("form_edit_materia"):
                nome2 = st.text_input("Nome", value=row[1])
                prof2 = st.text_input("Professor", value=row[2] or "")
                dif2 = st.slider("Dificuldade", 1, 5, int(row[3]), key="slider_edit_materia_dif")
                colx, coly = st.columns(2)
                save = colx.form_submit_button("Salvar alterações", type="primary")
                delete = coly.form_submit_button("Excluir matéria")

            if save:
                if not nome2.strip():
                    st.warning("Nome não pode ficar vazio.")
                else:
                    conn = conectar()
                    cur = conn.cursor()
                    cur.execute("UPDATE materias SET nome=?, professor=?, dificuldade=? WHERE id=?",
                                (nome2.strip(), prof2.strip(), int(dif2), mid))
                    conn.commit()
                    conn.close()
                    st.success("Alterações salvas.")
                    st.rerun()

            if delete:
                conn = conectar()
                cur = conn.cursor()
                cur.execute("UPDATE compromissos SET materia_id=NULL WHERE materia_id=?", (mid,))
                cur.execute("UPDATE tarefas SET materia_id=NULL WHERE materia_id=?", (mid,))
                cur.execute("UPDATE aulas SET materia_id=NULL WHERE materia_id=?", (mid,))
                cur.execute("DELETE FROM materias WHERE id=?", (mid,))
                conn.commit()
                conn.close()
                st.success("Matéria excluída.")
                st.rerun()

    st.divider()
    st.markdown("### 📋 Lista")
    mats = listar_materias_full()
    if mats:
        st.dataframe([{"ID": m[0], "Matéria": m[1], "Professor": m[2] or "—", "Dificuldade": m[3]} for m in mats],
                     use_container_width=True)
    else:
        st.info("Nenhuma matéria cadastrada.")


# =========================
# TAB: PROVAS/TRABALHOS (CRUD + Google Agenda)
# =========================
with tabs[1]:
    st.subheader("Provas e Trabalhos")

    materias = listar_materias()
    materias_map = {"— (sem matéria)": None}
    for mid, nome_m in materias:
        materias_map[nome_m] = mid

    st.markdown("### ➕ Cadastrar")
    with st.form("form_add_comp", clear_on_submit=True):
        col1, col2, col3 = st.columns(3)
        tipo = col1.selectbox("Tipo", ["Prova", "Trabalho"])
        titulo = col2.text_input("Título", placeholder="Ex.: Prova 1")
        materia_nome = col3.selectbox("Matéria", list(materias_map.keys()))
        col4, col5 = st.columns([1, 1])
        base = col4.date_input("Data", value=date.today(), key="dt_add_comp")
        atalho = col5.selectbox("Atalho", ["—", "Hoje", "Amanhã", "+7 dias", "+14 dias"], key="atalho_add_comp")
        if atalho == "Hoje": base = date.today()
        if atalho == "Amanhã": base = date.today() + timedelta(days=1)
        if atalho == "+7 dias": base = date.today() + timedelta(days=7)
        if atalho == "+14 dias": base = date.today() + timedelta(days=14)

        descricao = st.text_area("Descrição (opcional)", placeholder="Ex.: Conteúdo do capítulo 3 ao 6")

        colx, coly = st.columns([1, 1])
        enviar_agenda = colx.checkbox("Enviar lembrete no Google Agenda (07:00 do dia anterior)", value=True, key="chk_comp_agenda")
        criar_evento_principal = coly.checkbox("Criar também evento do dia (dia inteiro)", value=True, key="chk_comp_principal")

        ok = st.form_submit_button("Salvar", type="primary")

    if ok:
        if not titulo.strip():
            st.warning("Digite um título.")
        else:
            # salva no DB
            conn = conectar()
            cur = conn.cursor()
            cur.execute("""INSERT INTO compromissos (tipo, titulo, materia_id, data, descricao, feito)
                           VALUES (?, ?, ?, ?, ?, 0)""",
                        (tipo, titulo.strip(), materias_map[materia_nome], base.isoformat(), descricao.strip()))
            conn.commit()
            conn.close()

            # envia para agenda
            if enviar_agenda:
                try:
                    criar_lembrete_7h_dia_anterior(
                        tipo=tipo,
                        titulo=titulo.strip(),
                        materia=materia_nome if materia_nome else "—",
                        data_evento=base,
                        descricao=descricao.strip(),
                        criar_evento_principal=criar_evento_principal,
                    )
                    st.success("Salvo! ✅ Lembrete criado no Google Agenda.")
                except Exception as e:
                    st.success("Salvo no app ✅")
                    st.error(f"Mas NÃO consegui criar na agenda: {e}")
                    st.info("Verifique: (1) Secrets no Streamlit Cloud, (2) Calendário compartilhado com a service account, (3) calendar_id correto.")
            else:
                st.success("Salvo!")
            st.rerun()

    # --- Lista / Editar / Excluir (restante igual ao seu) ---
    st.divider()
    st.markdown("### 📋 Lista (com ‘faltam X dias’)")

    conn = conectar()
    cur = conn.cursor()
    cur.execute("""SELECT id, tipo, titulo, materia_id, data, descricao, feito
                   FROM compromissos
                   ORDER BY feito, date(data)""")
    rows = cur.fetchall()
    conn.close()

    base_mats = {i: n for i, n in listar_materias()}
    def mat_name(mid):
        return base_mats.get(mid, "—")

    if rows:
        df = []
        pend_options = {}
        for rid, tp, tit, mid, d, desc, feito in rows:
            wd = WEEKDAYS[date.fromisoformat(d).weekday()]
            faltam = dias_para(d)
            df.append({
                "ID": rid,
                "Data": d,
                "Dia": wd,
                "Faltam (dias)": faltam,
                "Tipo": tp,
                "Título": tit,
                "Matéria": mat_name(mid),
                "Status": "Feito" if feito else "Pendente"
            })
            if not feito:
                pend_options[f"{d} • {tp}: {tit} ({mat_name(mid)})"] = rid

        st.dataframe(df, use_container_width=True)

        st.markdown("### ✅ Marcar como feito (sem digitar ID)")
        if pend_options:
            escolha = st.selectbox("Escolha um item pendente", list(pend_options.keys()), key="sel_done_comp")
            if st.button("Marcar como feito", type="primary", key="btn_done_comp"):
                rid = pend_options[escolha]
                conn = conectar()
                cur = conn.cursor()
                cur.execute("UPDATE compromissos SET feito=1 WHERE id=?", (rid,))
                conn.commit()
                conn.close()
                st.success("Marcado como feito.")
                st.rerun()
        else:
            st.info("Nenhum pendente.")

        st.markdown("### ✏️ Editar / 🗑️ Excluir")
        all_opts = {f"ID {r[0]} • {r[4]} • {r[1]}: {r[2]}": r[0] for r in rows}
        pick = st.selectbox("Escolha um item", list(all_opts.keys()), key="sel_edit_comp")
        rid = all_opts[pick]

        conn = conectar()
        cur = conn.cursor()
        cur.execute("SELECT id, tipo, titulo, materia_id, data, descricao, feito FROM compromissos WHERE id=?", (rid,))
        r = cur.fetchone()
        conn.close()

        with st.form("form_edit_comp"):
            col1, col2, col3 = st.columns(3)
            tipo2 = col1.selectbox("Tipo", ["Prova", "Trabalho"], index=0 if r[1] == "Prova" else 1)
            titulo2 = col2.text_input("Título", value=r[2])
            keys = list(materias_map.keys())
            vals = list(materias_map.values())
            idx_mat = keys.index("— (sem matéria)") if r[3] is None else vals.index(r[3])
            materia2 = col3.selectbox("Matéria", keys, index=idx_mat)
            data2 = st.date_input("Data", value=date.fromisoformat(r[4]), key="dt_edit_comp")
            desc2 = st.text_area("Descrição", value=r[5] or "")
            feito2 = st.checkbox("Feito", value=bool(r[6]))
            colx, coly = st.columns(2)
            save = colx.form_submit_button("Salvar alterações", type="primary")
            delete = coly.form_submit_button("Excluir")

        if save:
            if not titulo2.strip():
                st.warning("Título não pode ficar vazio.")
            else:
                conn = conectar()
                cur = conn.cursor()
                cur.execute("""UPDATE compromissos
                               SET tipo=?, titulo=?, materia_id=?, data=?, descricao=?, feito=?
                               WHERE id=?""",
                            (tipo2, titulo2.strip(), materias_map[materia2], data2.isoformat(),
                             desc2.strip(), 1 if feito2 else 0, rid))
                conn.commit()
                conn.close()
                st.success("Atualizado.")
                st.rerun()

        if delete:
            conn = conectar()
            cur = conn.cursor()
            cur.execute("DELETE FROM compromissos WHERE id=?", (rid,))
            conn.commit()
            conn.close()
            st.success("Excluído.")
            st.rerun()
    else:
        st.info("Nenhum item cadastrado ainda.")


# =========================
# TAB: TAREFAS (CRUD + “faltam X” + feito)
# =========================
with tabs[2]:
    st.subheader("Tarefas")

    materias = listar_materias()
    materias_map = {"— (sem matéria)": None}
    for mid, nome_m in materias:
        materias_map[nome_m] = mid

    st.markdown("### ➕ Cadastrar")
    with st.form("form_add_task", clear_on_submit=True):
        col1, col2 = st.columns(2)
        titulo = col1.text_input("Tarefa", placeholder="Ex.: Resumo do capítulo 2")
        materia_nome = col2.selectbox("Matéria", list(materias_map.keys()), key="sel_add_task_materia")

        tem_prazo = st.checkbox("Essa tarefa tem prazo", value=True, key="chk_add_task_prazo")
        base = st.date_input("Prazo", value=date.today(), key="dt_add_task")
        atalho = st.selectbox("Atalho de prazo", ["—", "Hoje", "Amanhã", "+7 dias", "+14 dias"], key="atalho_add_task")
        if atalho == "Hoje": base = date.today()
        if atalho == "Amanhã": base = date.today() + timedelta(days=1)
        if atalho == "+7 dias": base = date.today() + timedelta(days=7)
        if atalho == "+14 dias": base = date.today() + timedelta(days=14)

        enviar_agenda = st.checkbox("Enviar lembrete no Google Agenda (07:00 do dia anterior)", value=True, key="chk_task_agenda")
        criar_evento_principal = st.checkbox("Criar também evento do dia (dia inteiro)", value=False, key="chk_task_principal")

        ok = st.form_submit_button("Salvar", type="primary")

    if ok:
        if not titulo.strip():
            st.warning("Digite a tarefa.")
        else:
            prazo = base.isoformat() if tem_prazo else None

            conn = conectar()
            cur = conn.cursor()
            cur.execute("INSERT INTO tarefas (titulo, materia_id, prazo, feito) VALUES (?, ?, ?, 0)",
                        (titulo.strip(), materias_map[materia_nome], prazo))
            conn.commit()
            conn.close()

            if tem_prazo and enviar_agenda and prazo:
                try:
                    criar_lembrete_7h_dia_anterior(
                        tipo="Tarefa",
                        titulo=titulo.strip(),
                        materia=materia_nome if materia_nome else "—",
                        data_evento=base,
                        descricao="",
                        criar_evento_principal=criar_evento_principal,
                    )
                    st.success("Salvo! ✅ Lembrete criado no Google Agenda.")
                except Exception as e:
                    st.success("Salvo no app ✅")
                    st.error(f"Mas NÃO consegui criar na agenda: {e}")
                    st.info("Verifique: calendário compartilhado com a service account e secrets.")
            else:
                st.success("Salvo!")
            st.rerun()

    st.divider()
    st.markdown("### 📋 Lista (com ‘faltam X dias’ quando há prazo)")

    conn = conectar()
    cur = conn.cursor()
    cur.execute("""SELECT id, titulo, materia_id, prazo, feito
                   FROM tarefas
                   ORDER BY feito, CASE WHEN prazo IS NULL THEN 1 ELSE 0 END, date(prazo)""")
    rows = cur.fetchall()
    conn.close()

    base_mats = {i: n for i, n in listar_materias()}
    def mat_name(mid): return base_mats.get(mid, "—")

    if rows:
        df = []
        pend = {}
        for rid, tit, mid, p, feito in rows:
            if p:
                wd = WEEKDAYS[date.fromisoformat(p).weekday()]
                faltam = dias_para(p)
            else:
                wd = "—"
                faltam = "—"
            df.append({
                "ID": rid,
                "Prazo": p or "—",
                "Dia": wd,
                "Faltam (dias)": faltam,
                "Tarefa": tit,
                "Matéria": mat_name(mid),
                "Status": "Feito" if feito else "Pendente",
            })
            if not feito:
                pend[f"{p or '—'} • {tit} ({mat_name(mid)})"] = rid

        st.dataframe(df, use_container_width=True)

        st.markdown("### ✅ Marcar como feito (sem digitar ID)")
        if pend:
            pick = st.selectbox("Escolha uma tarefa pendente", list(pend.keys()), key="sel_done_task")
            if st.button("Marcar como feito", type="primary", key="btn_done_task"):
                rid = pend[pick]
                conn = conectar()
                cur = conn.cursor()
                cur.execute("UPDATE tarefas SET feito=1 WHERE id=?", (rid,))
                conn.commit()
                conn.close()
                st.success("Marcada como feita.")
                st.rerun()
        else:
            st.info("Nenhuma tarefa pendente.")

        st.markdown("### ✏️ Editar / 🗑️ Excluir")
        all_opts = {f"ID {r[0]} • {r[1]}": r[0] for r in rows}
        pick2 = st.selectbox("Escolha uma tarefa", list(all_opts.keys()), key="sel_edit_task")
        rid = all_opts[pick2]

        conn = conectar()
        cur = conn.cursor()
        cur.execute("SELECT id, titulo, materia_id, prazo, feito FROM tarefas WHERE id=?", (rid,))
        r = cur.fetchone()
        conn.close()

        with st.form("form_edit_task"):
            titulo2 = st.text_input("Tarefa", value=r[1])
            keys = list(materias_map.keys())
            vals = list(materias_map.values())
            idx_mat = keys.index("— (sem matéria)") if r[2] is None else vals.index(r[2])
            materia2 = st.selectbox("Matéria", keys, index=idx_mat)
            tem_prazo2 = st.checkbox("Tem prazo", value=(r[3] is not None))
            prazo2 = st.date_input("Prazo", value=date.fromisoformat(r[3]) if r[3] else date.today(), key="dt_edit_task")
            feito2 = st.checkbox("Feito", value=bool(r[4]))
            colx, coly = st.columns(2)
            save = colx.form_submit_button("Salvar alterações", type="primary")
            delete = coly.form_submit_button("Excluir")

        if save:
            if not titulo2.strip():
                st.warning("A tarefa não pode ficar vazia.")
            else:
                prazo_final = prazo2.isoformat() if tem_prazo2 else None
                conn = conectar()
                cur = conn.cursor()
                cur.execute("""UPDATE tarefas
                               SET titulo=?, materia_id=?, prazo=?, feito=?
                               WHERE id=?""",
                            (titulo2.strip(), materias_map[materia2], prazo_final, 1 if feito2 else 0, rid))
                conn.commit()
                conn.close()
                st.success("Atualizado.")
                st.rerun()

        if delete:
            conn = conectar()
            cur = conn.cursor()
            cur.execute("DELETE FROM tarefas WHERE id=?", (rid,))
            conn.commit()
            conn.close()
            st.success("Excluído.")
            st.rerun()
    else:
        st.info("Nenhuma tarefa cadastrada ainda.")


# =========================
# TAB: AULAS & DISPONIBILIDADE (time_input + validações + CRUD)
# =========================
with tabs[3]:
    st.subheader("Aulas & Disponibilidade")

    materias = listar_materias()
    materias_map = {"— (sem matéria)": None}
    for mid, nome_m in materias:
        materias_map[nome_m] = mid

    st.markdown("### 🗓️ Aulas (sem erro de digitação)")
    with st.form("form_add_aula", clear_on_submit=True):
        col1, col2, col3, col4 = st.columns(4)
        wd = col1.selectbox("Dia", list(range(7)), format_func=lambda x: WEEKDAYS[x])
        ini = col2.time_input("Início", value=time(19, 0))
        fim = col3.time_input("Fim", value=time(20, 40))
        mat = col4.selectbox("Matéria", list(materias_map.keys()), key="sel_add_aula_materia")
        ok = st.form_submit_button("Salvar aula", type="primary")

    if ok:
        if (fim.hour, fim.minute) <= (ini.hour, ini.minute):
            st.warning("O horário de término precisa ser depois do início 🙂")
        else:
            conn = conectar()
            cur = conn.cursor()
            cur.execute("INSERT INTO aulas (weekday, inicio, fim, materia_id) VALUES (?, ?, ?, ?)",
                        (int(wd), to_hhmm(ini), to_hhmm(fim), materias_map[mat]))
            conn.commit()
            conn.close()
            st.success("Aula salva!")
            st.rerun()

    conn = conectar()
    cur = conn.cursor()
    cur.execute("SELECT id, weekday, inicio, fim, materia_id FROM aulas ORDER BY weekday, inicio")
    aulas = cur.fetchall()
    conn.close()

    base_mats = {i: n for i, n in listar_materias()}
    def mat_name(mid): return base_mats.get(mid, "—")

    if aulas:
        st.dataframe([{
            "ID": a[0], "Dia": WEEKDAYS[int(a[1])], "Início": a[2], "Fim": a[3], "Matéria": mat_name(a[4])
        } for a in aulas], use_container_width=True)

        st.markdown("### ✏️ Editar / 🗑️ Excluir aula")
        opts = {f"ID {a[0]} • {WEEKDAYS[int(a[1])]} {a[2]}-{a[3]} • {mat_name(a[4])}": a[0] for a in aulas}
        pick = st.selectbox("Escolha uma aula", list(opts.keys()), key="sel_edit_aula")
        aid = opts[pick]

        conn = conectar()
        cur = conn.cursor()
        cur.execute("SELECT id, weekday, inicio, fim, materia_id FROM aulas WHERE id=?", (aid,))
        r = cur.fetchone()
        conn.close()

        ini_t = time(int(r[2].split(":")[0]), int(r[2].split(":")[1]))
        fim_t = time(int(r[3].split(":")[0]), int(r[3].split(":")[1]))

        with st.form("form_edit_aula"):
            col1, col2, col3, col4 = st.columns(4)
            wd2 = col1.selectbox("Dia", list(range(7)), index=int(r[1]), format_func=lambda x: WEEKDAYS[x])
            ini2 = col2.time_input("Início", value=ini_t)
            fim2 = col3.time_input("Fim", value=fim_t)
            keys = list(materias_map.keys())
            vals = list(materias_map.values())
            idx_mat = keys.index("— (sem matéria)") if r[4] is None else vals.index(r[4])
            mat2 = col4.selectbox("Matéria", keys, index=idx_mat)
            colx, coly = st.columns(2)
            save = colx.form_submit_button("Salvar alterações", type="primary")
            delete = coly.form_submit_button("Excluir")

        if save:
            if (fim2.hour, fim2.minute) <= (ini2.hour, ini2.minute):
                st.warning("O horário de término precisa ser depois do início 🙂")
            else:
                conn = conectar()
                cur = conn.cursor()
                cur.execute("""UPDATE aulas
                               SET weekday=?, inicio=?, fim=?, materia_id=?
                               WHERE id=?""",
                            (int(wd2), to_hhmm(ini2), to_hhmm(fim2), materias_map[mat2], aid))
                conn.commit()
                conn.close()
                st.success("Atualizado.")
                st.rerun()

        if delete:
            conn = conectar()
            cur = conn.cursor()
            cur.execute("DELETE FROM aulas WHERE id=?", (aid,))
            conn.commit()
            conn.close()
            st.success("Excluído.")
            st.rerun()
    else:
        st.info("Nenhuma aula cadastrada. (Opcional, mas ajuda no reforço pós-aula.)")

    st.divider()
    st.markdown("### ⏱️ Disponibilidade para estudar (por dia)")
    dispo = carregar_disponibilidade()
    cols = st.columns(7)
    novos = {}
    for i in range(7):
        with cols[i]:
            st.markdown(f"**{WEEKDAYS[i]}**")
            novos[i] = st.number_input("min", min_value=0, step=10, value=int(dispo.get(i, 0)), key=f"dispo_{i}")

    if st.button("Salvar disponibilidade", type="primary", key="btn_save_dispo"):
        conn = conectar()
        cur = conn.cursor()
        cur.execute("DELETE FROM disponibilidade")
        for wd, mins in novos.items():
            cur.execute("INSERT INTO disponibilidade (weekday, minutos) VALUES (?, ?)", (int(wd), int(mins)))
        conn.commit()
        conn.close()
        st.success("Disponibilidade salva!")
        st.rerun()


# =========================
# TAB: CRONOGRAMA + PDF
# =========================
with tabs[4]:
    st.subheader("Cronograma Inteligente")
    st.caption("Prioriza prazos, dificuldade e reforço pós-aula. Se não houver prazos, pode equilibrar automaticamente.")

    col1, col2, col3, col4 = st.columns(4)
    dias = col1.slider("Dias", 3, 14, 7, key="slider_dias_crono")
    sessao = col2.selectbox("Duração da sessão", [25, 30, 40, 50, 60], index=3, key="sel_sessao_crono")
    pausa = col3.selectbox("Pausa", [5, 10, 15], index=1, key="sel_pausa_crono")
    evitar = col4.checkbox("Evitar repetir matéria seguida", value=True, key="chk_evitar_rep")

    modo_sem_prazos = st.selectbox(
        "Quando não houver prazos cadastrados...",
        ["Equilibrar sem prazos (mais humano)", "Priorizar dificuldade (padrão)"],
        index=0,
        key="modo_sem_prazos"
    )
    equilibrar = (modo_sem_prazos == "Equilibrar sem prazos (mais humano)")

    if "plano_cache" not in st.session_state:
        st.session_state.plano_cache = []
        st.session_state.meta = (dias, sessao, pausa)

    if st.button("Gerar cronograma", type="primary", key="btn_gerar_crono"):
        mats, _, _, _, dispo_cnt = get_counts()
        if mats == 0:
            st.warning("Falta cadastrar pelo menos 1 matéria (aba Matérias).")
        elif dispo_cnt == 0:
            st.warning("Falta definir a disponibilidade (aba Aulas & Disponibilidade).")
        else:
            plano = gerar_cronograma_detalhado(
                date.today(), dias, sessao, pausa,
                evitar_repeticao=evitar,
                equilibrar_sem_prazos=equilibrar
            )
            st.session_state.plano_cache = plano
            st.session_state.meta = (dias, sessao, pausa)

    plano = st.session_state.plano_cache
    if not plano:
        st.info("Clique em **Gerar cronograma** para ver o plano.")
    else:
        st.success(f"Cronograma gerado com {len(plano)} sessão(ões).")

        atual = None
        for it in plano:
            if it["data"] != atual:
                atual = it["data"]
                st.markdown(f"### {atual} ({it['weekday']})")
            st.write(f"• **{it['materia']}** — {it['duracao_min']} min")
            if it.get("prazo_relevante"):
                st.caption(f"⏳ {it['prazo_relevante']}")
            else:
                st.caption(it.get("motivo", ""))

        st.divider()
        d, s, p = st.session_state.meta
        pdf = gerar_pdf_cronograma(plano, d, s, p)
        st.download_button(
            "Baixar PDF do Cronograma",
            data=pdf,
            file_name=f"cronograma_{date.today().isoformat()}.pdf",
            mime="application/pdf",
            key="dl_pdf_crono"
        )


# =========================
# TAB: PRÓXIMOS 7 DIAS + PDF
# =========================
with tabs[5]:
    st.subheader("Próximos 7 dias")
    st.caption("Tudo que vence em até 7 dias, com ‘faltam X dias’. Dá pra baixar em PDF.")

    hoje = date.today()
    fim = hoje + timedelta(days=7)

    conn = conectar()
    cur = conn.cursor()
    cur.execute("""SELECT id, tipo, titulo, materia_id, data
                   FROM compromissos
                   WHERE feito=0 AND date(data) BETWEEN date(?) AND date(?)
                   ORDER BY date(data)""", (hoje.isoformat(), fim.isoformat()))
    comps = cur.fetchall()

    cur.execute("""SELECT id, titulo, materia_id, prazo
                   FROM tarefas
                   WHERE feito=0 AND prazo IS NOT NULL AND date(prazo) BETWEEN date(?) AND date(?)
                   ORDER BY date(prazo)""", (hoje.isoformat(), fim.isoformat()))
    tars = cur.fetchall()
    conn.close()

    base_mats = {i: n for i, n in listar_materias()}
    def mat_name(mid): return base_mats.get(mid, "—")

    comps_fmt = []
    for rid, tp, tit, mid, d in comps:
        wd = WEEKDAYS[date.fromisoformat(d).weekday()]
        comps_fmt.append({
            "id": rid, "tipo": tp, "titulo": tit, "materia": mat_name(mid),
            "data": d, "weekday": wd, "faltam": dias_para(d)
        })

    tars_fmt = []
    for rid, tit, mid, pz in tars:
        wd = WEEKDAYS[date.fromisoformat(pz).weekday()]
        tars_fmt.append({
            "id": rid, "titulo": tit, "materia": mat_name(mid),
            "prazo": pz, "weekday": wd, "faltam": dias_para(pz)
        })

    if not comps_fmt and not tars_fmt:
        st.success("Nada urgente nos próximos 7 dias 🎉")
    else:
        if comps_fmt:
            st.markdown("### Provas / Trabalhos")
            st.dataframe([{
                "Data": x["data"], "Dia": x["weekday"], "Faltam (dias)": x["faltam"],
                "Tipo": x["tipo"], "Título": x["titulo"], "Matéria": x["materia"]
            } for x in comps_fmt], use_container_width=True)

        if tars_fmt:
            st.markdown("### Tarefas com prazo")
            st.dataframe([{
                "Prazo": x["prazo"], "Dia": x["weekday"], "Faltam (dias)": x["faltam"],
                "Tarefa": x["titulo"], "Matéria": x["materia"]
            } for x in tars_fmt], use_container_width=True)

        st.divider()
        pdf7 = gerar_pdf_proximos7({"compromissos": comps_fmt, "tarefas": tars_fmt})
        st.download_button(
            "Baixar PDF (Próximos 7 dias)",
            data=pdf7,
            file_name=f"proximos_7_dias_{date.today().isoformat()}.pdf",
            mime="application/pdf",
            key="dl_pdf_7dias"
        )


