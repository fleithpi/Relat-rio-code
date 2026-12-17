import base64
import html
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageOps
    TEM_PILLOW = True
except ImportError:
    TEM_PILLOW = False

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    TEM_HEIF = True
except ImportError:
    TEM_HEIF = False

# ==============================================================================
# CONFIGURAÇÕES INSTITUCIONAIS DO RELATÓRIO
# ==============================================================================
PASTA_FOTOS_ORIGINAIS = Path("fotos")
PASTA_FOTOS_OTIMIZADAS = Path("fotos_otimizadas")
ARQUIVO_HTML = Path("index.html")
ARQUIVO_BRASAO = Path("brasao.jpg")

ORGAO_SUPERIOR = "PREFEITURA MUNICIPAL"
SECRETARIA_RESPONSAVEL = "SECRETARIA MUNICIPAL DE SAÚDE / GESTÃO ADMINISTRATIVA"
AUTOR_RELATORIO = "COMISSÃO DE AVALIAÇÃO E FISCALIZAÇÃO"
TITULO_RELATORIO = "RELATÓRIO EXECUTIVO DE VISTORIA TÉCNICA E PLANO DE MELHORIAS"
SUBTITULO_RELATORIO = "Diagnóstico Estrutural, Operacional e Assistencial — Unidade de Pronto Atendimento (PA)"

# Textos padrão dos registros (editáveis diretamente no navegador)
EXECUTOR_PADRAO = "Manutenção / Obras"
SITUACAO_PADRAO = (
    "Paredes e acabamentos com descascamento de tinta, manchas e sinais de desgaste "
    "pelo uso contínuo, demandando revitalização e manutenção corretiva."
)
ACAO_PADRAO = "Higienização, revitalização da pintura e conservação predial."

LARGURA_MAXIMA_IMG = 1800  # px (alta nitidez para projetor e impressão A4)
QUALIDADE_JPEG = 90
MAX_WORKERS = 5
LIMITE_AHASH_DUPLICADA = 6

EXTENSOES_VALIDAS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".heif"}

SETORES_PADRAO = [
    "01 - Fachada e Acessibilidade",
    "02 - Recepção e Sala de Espera",
    "03 - Classificação de Risco",
    "04 - Consultórios Médicos",
    "05 - Sala de Medicação e Observação",
    "06 - Sala de Emergência (Sala Vermelha)",
    "07 - Farmácia e Almoxarifado",
    "08 - Sanitários e Vestiários",
    "09 - Área Externa e Resíduos (PGRSS)",
    "10 - Refeitório e Cozinha",
    "11 - Financeiro",
    "12 - Laboratório",
    "13 - Administração",
    "14 - Leitos",
    "15 - CME Central de Material e Esterilização",
    "16 - Radiologia e Imagem",
]


def garantir_estrutura_pastas() -> bool:
    """Cria a pasta 'fotos' e garante que todas as subpastas de setores existam."""
    primeira_vez = not PASTA_FOTOS_ORIGINAIS.exists()
    PASTA_FOTOS_ORIGINAIS.mkdir(parents=True, exist_ok=True)

    for setor in SETORES_PADRAO:
        (PASTA_FOTOS_ORIGINAIS / setor).mkdir(exist_ok=True)

    return primeira_vez


def limpar_nome_setor(nome_pasta: str) -> str:
    """Remove prefixos numéricos como '01 - ' para exibir o título limpo."""
    partes = nome_pasta.split(" - ", 1)
    return partes[1] if len(partes) > 1 and partes[0].isdigit() else nome_pasta


def processar_imagem(origem: Path, destino: Path) -> None:
    """Converte (inclusive .heic) e redimensiona apenas se o destino não existir ou estiver desatualizado."""
    destino.parent.mkdir(parents=True, exist_ok=True)

    if destino.exists() and destino.stat().st_mtime >= origem.stat().st_mtime:
        return

    if not TEM_PILLOW:
        shutil.copy2(origem, destino)
        return

    with Image.open(origem) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")

        if img.width > LARGURA_MAXIMA_IMG:
            proporcao = LARGURA_MAXIMA_IMG / float(img.width)
            nova_altura = int(float(img.height) * proporcao)
            img = img.resize((LARGURA_MAXIMA_IMG, nova_altura), Image.Resampling.BICUBIC)

        img.save(destino, format="JPEG", quality=QUALIDADE_JPEG)


def obter_html_brasao() -> str:
    """Carrega o arquivo brasao.jpg em Base64 ou exibe o espaço reservado se não existir."""
    if ARQUIVO_BRASAO.exists():
        dados_b64 = base64.b64encode(ARQUIVO_BRASAO.read_bytes()).decode("ascii")
        return f'<img src="data:image/jpeg;base64,{dados_b64}" alt="Brasão Municipal" class="brasao-img">'
    return '<div class="brasao-placeholder" contenteditable="true" data-global="brasao">BRASÃO / LOGO</div>'


def calcular_ahash(caminho: Path):
    """Gera uma assinatura visual compacta para identificar imagens semelhantes."""
    if not TEM_PILLOW:
        return None

    try:
        with Image.open(caminho) as img:
            img = ImageOps.exif_transpose(img).convert("L")
            img = img.resize((32, 32), Image.Resampling.BICUBIC)
            pixels = list(img.getdata())
    except Exception:
        return None

    media = sum(pixels) / len(pixels)
    return sum(1 << indice for indice, pixel in enumerate(pixels) if pixel >= media)


def distancia_bits(valor_a: int, valor_b: int) -> int:
    return (valor_a ^ valor_b).bit_count()


def remover_fotos_duplicadas(setor: Path) -> list[Path]:
    """Mantem apenas uma foto por cena dentro de cada setor e remove os duplicados."""
    imagens = sorted([
        arquivo for arquivo in setor.iterdir()
        if arquivo.is_file() and arquivo.suffix.lower() in EXTENSOES_VALIDAS
    ])

    mantidas = []
    hashes_mantidos = []

    for imagem in imagens:
        hash_imagem = calcular_ahash(imagem)
        if hash_imagem is None:
            mantidas.append(imagem)
            continue

        duplicada = any(
            distancia_bits(hash_imagem, hash_mantido) <= LIMITE_AHASH_DUPLICADA
            for hash_mantido in hashes_mantidos
        )

        if duplicada:
            imagem.unlink()

            destino_otimizado = PASTA_FOTOS_OTIMIZADAS / setor.name / f"{imagem.stem}.jpg"
            if destino_otimizado.exists():
                destino_otimizado.unlink()

            destino_original_ottimizado = PASTA_FOTOS_OTIMIZADAS / setor.name / imagem.name
            if destino_original_ottimizado.exists():
                destino_original_ottimizado.unlink()

            print(f"  [REMOVIDA] Foto duplicada: {imagem.name}")
        else:
            mantidas.append(imagem)
            hashes_mantidos.append(hash_imagem)

    return mantidas


def gerar_relatorio() -> None:
    if garantir_estrutura_pastas():
        print("=" * 65)
        print("ESTRUTURA DE PASTAS CRIADA COM SUCESSO!")
        print(f"1. Abra a pasta: {PASTA_FOTOS_ORIGINAIS.resolve()}")
        print("2. Cole as fotos dentro das respectivas subpastas de setores.")
        print("3. Rode este script novamente para gerar o relatório executivo.")
        print("=" * 65)
        return

    if not TEM_PILLOW:
        print("[AVISO] Biblioteca 'Pillow' não encontrada. Instale com: pip install pillow\n")
    elif not TEM_HEIF:
        print("[AVISO] Biblioteca 'pillow-heif' não encontrada. Arquivos .heic podem falhar.")
        print("Instale com: pip install pillow-heif\n")

    PASTA_FOTOS_OTIMIZADAS.mkdir(parents=True, exist_ok=True)

    setores = sorted([p for p in PASTA_FOTOS_ORIGINAIS.iterdir() if p.is_dir()])
    secoes_html = []
    linhas_tabela_resumo = []
    total_itens = 0

    executor_html = html.escape(EXECUTOR_PADRAO)
    situacao_html = html.escape(SITUACAO_PADRAO)
    acao_html = html.escape(ACAO_PADRAO)

    for idx_setor, setor in enumerate(setores, start=1):
        imagens = remover_fotos_duplicadas(setor)

        if not imagens:
            continue

        nome_setor_limpo = limpar_nome_setor(setor.name)
        nome_setor_html = html.escape(nome_setor_limpo)
        setor_anchor = f"setor_{idx_setor:02d}"
        cards_html = []

        print(f"Processando Setor {idx_setor:02d}: {nome_setor_limpo} ({len(imagens)} fotos)...")

        def preparar_imagem(img_path: Path):
            nome_saida = f"{img_path.stem}.jpg" if TEM_PILLOW else img_path.name
            destino_otimizado = PASTA_FOTOS_OTIMIZADAS / setor.name / nome_saida
            try:
                processar_imagem(img_path, destino_otimizado)
                return destino_otimizado
            except Exception as e:
                print(f"  [ERRO] Falha ao ler '{img_path.name}': {e}")
                return None

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            destinos_validos = [d for d in executor.map(preparar_imagem, imagens) if d is not None]

        if not destinos_validos:
            continue

        for destino_otimizado in destinos_validos:
            total_itens += 1
            caminho_relativo = destino_otimizado.as_posix()
            item_id = f"item_{total_itens:03d}"

            card = f"""
            <article class="card" data-id="{item_id}" data-setor="{setor_anchor}" data-urgencia="media">
                <div class="card-header">
                    <div class="card-header-left">
                        <span class="item-badge">REGISTRO #{total_itens:03d}</span>
                        <span class="setor-pill">{nome_setor_html}</span>
                    </div>
                    <button type="button" class="btn-urgencia urg-media" onclick="alternarUrgencia(this)" title="Clique para alternar o grau de urgência">
                        URGÊNCIA: MÉDIA
                    </button>
                </div>
                <div class="img-container">
                    <img src="{caminho_relativo}" alt="{nome_setor_html}">
                </div>
                <div class="card-body">
                    <div class="campo-linha-topo">
                        <div class="campo" style="flex: 2;">
                            <label>Local / Ponto Específico:</label>
                            <p contenteditable="true" data-field="local">{nome_setor_html}</p>
                        </div>
                        <div class="campo" style="flex: 1;">
                            <label>Responsável / Área Executora:</label>
                            <p contenteditable="true" data-field="executor">{executor_html}</p>
                        </div>
                    </div>
                    <div class="campo">
                        <label>Situação Encontrada (Não Conformidade / Diagnóstico):</label>
                        <p contenteditable="true" data-field="situacao">{situacao_html}</p>
                    </div>
                    <div class="campo destaque-acao">
                        <label>Melhoria / Providência Recomendada:</label>
                        <p contenteditable="true" data-field="acao">{acao_html}</p>
                    </div>
                </div>
            </article>
            """
            cards_html.append(card)

        linhas_tabela_resumo.append(f"""
            <tr>
                <td><strong>{idx_setor:02d}</strong></td>
                <td><a href="#{setor_anchor}" class="link-setor">{nome_setor_html}</a></td>
                <td class="text-center">{len(cards_html)}</td>
                <td class="text-center"><span class="badge-tabela" id="resumo_alta_{setor_anchor}">0</span></td>
                <td class="text-center"><span class="badge-tabela" id="resumo_media_{setor_anchor}">{len(cards_html)}</span></td>
                <td class="text-center"><span class="badge-tabela" id="resumo_baixa_{setor_anchor}">0</span></td>
            </tr>
        """)

        secao = f"""
        <section class="setor-section" id="{setor_anchor}">
            <div class="setor-titulo">
                <div>
                    <span class="setor-num">SETOR {idx_setor:02d}</span>
                    <h2>{nome_setor_html}</h2>
                </div>
                <span class="setor-contagem">{len(cards_html)} registro(s) fotográfico(s)</span>
            </div>
            <div class="grid-cards">
                {''.join(cards_html)}
            </div>
        </section>
        """
        secoes_html.append(secao)

    if total_itens == 0:
        print("Nenhuma imagem válida encontrada dentro das subpastas de 'fotos/'.")
        return

    data_hoje = datetime.now().strftime("%d/%m/%Y")
    ano_atual = datetime.now().strftime("%Y")

    html_completo = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{TITULO_RELATORIO}</title>
    <style>
        :root {{
            --azul-marinho: #0b1f3a;
            --azul-institucional: #163a6b;
            --azul-destaque: #1d4ed8;
            --dourado-institucional: #b45309;
            --borda: #cbd5e1;
            --borda-suave: #e2e8f0;
            --fundo-tela: #dbeafe;
            --texto: #0f172a;
            --texto-secundario: #475569;
        }}

        * {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        body {{
            font-family: 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #e2e8f0;
            color: var(--texto);
            font-size: 13px;
            line-height: 1.45;
        }}

        /* Barra Superior de Controle e Apresentação (Oculta no PDF) */
        .toolbar {{
            position: sticky;
            top: 0;
            z-index: 1000;
            background: var(--azul-marinho);
            color: #fff;
            padding: 10px 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 12px;
            box-shadow: 0 3px 10px rgba(0, 0, 0, 0.3);
        }}

        .toolbar-left {{
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
        }}

        .status-salvo {{
            background: rgba(16, 185, 129, 0.2);
            color: #6ee7b7;
            border: 1px solid rgba(16, 185, 129, 0.4);
            padding: 3px 9px;
            border-radius: 4px;
            font-size: 11px;
        }}

        .filtros-grupo {{
            display: flex;
            align-items: center;
            gap: 6px;
            background: rgba(255, 255, 255, 0.08);
            padding: 4px 8px;
            border-radius: 5px;
        }}

        .filtros-grupo span {{
            font-size: 11px;
            color: #cbd5e1;
            margin-right: 4px;
        }}

        .btn-filtro {{
            background: transparent;
            color: #e2e8f0;
            border: 1px solid rgba(255, 255, 255, 0.25);
            padding: 4px 9px;
            border-radius: 4px;
            font-size: 11.5px;
            cursor: pointer;
        }}

        .btn-filtro.ativo {{
            background: #fff;
            color: var(--azul-marinho);
            font-weight: 700;
        }}

        .toolbar-actions {{
            display: flex;
            gap: 10px;
        }}

        .btn {{
            border: none;
            padding: 8px 15px;
            border-radius: 5px;
            font-weight: 600;
            font-size: 12.5px;
            cursor: pointer;
            transition: opacity 0.15s;
        }}

        .btn:hover {{
            opacity: 0.9;
        }}

        .btn-exportar {{
            background: #2563eb;
            color: #fff;
        }}

        .btn-pdf {{
            background: #059669;
            color: #fff;
        }}

        /* Container Principal */
        .documento {{
            max-width: 960px;
            margin: 24px auto;
            background: #fff;
            box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
            border-radius: 6px;
            overflow: hidden;
        }}

        /* =========================================================
           PÁGINA 1: CAPA EXECUTIVA
           ========================================================= */
        .capa {{
            padding: 56px 56px 48px;
            min-height: 980px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            border-bottom: 6px solid var(--azul-marinho);
            background: linear-gradient(180deg, #f8fafc 0%, #ffffff 35%);
            page-break-after: always;
            break-after: page;
        }}

        .capa-topo {{
            border-top: 5px solid var(--azul-marinho);
            padding-top: 24px;
            text-align: center;
        }}

        .brasao-img {{
            height: 95px;
            width: auto;
            margin: 0 auto 14px;
            display: block;
            object-fit: contain;
        }}

        .brasao-placeholder {{
            width: 74px;
            height: 74px;
            margin: 0 auto 14px;
            border: 2px solid var(--azul-marinho);
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: 800;
            font-size: 11px;
            color: var(--azul-marinho);
            letter-spacing: 0.5px;
            background: #fff;
        }}

        .capa-orgao {{
            font-size: 16px;
            font-weight: 800;
            color: var(--azul-marinho);
            letter-spacing: 1px;
            text-transform: uppercase;
        }}

        .capa-secretaria {{
            font-size: 13px;
            font-weight: 600;
            color: var(--texto-secundario);
            margin-top: 4px;
            letter-spacing: 0.5px;
        }}

        .capa-centro {{
            margin: 48px 0;
            padding: 36px 32px;
            border-left: 6px solid var(--azul-institucional);
            background: #f8fafc;
        }}

        .capa-etiqueta {{
            display: inline-block;
            background: var(--azul-marinho);
            color: #fff;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 1.2px;
            padding: 4px 12px;
            border-radius: 3px;
            text-transform: uppercase;
            margin-bottom: 16px;
        }}

        .capa-titulo {{
            font-size: 28px;
            font-weight: 800;
            color: var(--azul-marinho);
            line-height: 1.22;
            margin-bottom: 14px;
        }}

        .capa-subtitulo {{
            font-size: 16px;
            color: var(--azul-institucional);
            font-weight: 500;
            line-height: 1.4;
        }}

        .capa-ficha {{
            border: 1px solid var(--borda);
            border-radius: 6px;
            overflow: hidden;
        }}

        .capa-ficha-titulo {{
            background: var(--azul-marinho);
            color: #fff;
            padding: 8px 16px;
            font-size: 11.5px;
            font-weight: 700;
            letter-spacing: 0.8px;
            text-transform: uppercase;
        }}

        .capa-grid-meta {{
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            background: #fff;
        }}

        .capa-meta-item {{
            padding: 12px 16px;
            border-bottom: 1px solid var(--borda-suave);
            border-right: 1px solid var(--borda-suave);
        }}

        .capa-meta-item:nth-child(2n) {{
            border-right: none;
        }}

        .capa-meta-item label {{
            display: block;
            font-size: 10px;
            font-weight: 700;
            text-transform: uppercase;
            color: var(--texto-secundario);
            margin-bottom: 3px;
        }}

        .capa-meta-item span {{
            font-size: 13px;
            font-weight: 600;
            color: var(--texto);
        }}

        .capa-rodape {{
            text-align: center;
            font-size: 12px;
            color: var(--texto-secundario);
            border-top: 1px solid var(--borda);
            padding-top: 16px;
        }}

        /* =========================================================
           PÁGINA 2: SUMÁRIO EXECUTIVO E PAINEL DE INDICADORES
           ========================================================= */
        .pagina-conteudo {{
            padding: 36px 42px;
        }}

        .secao-executiva {{
            margin-bottom: 32px;
            page-break-after: always;
            break-after: page;
        }}

        .titulo-bloco {{
            font-size: 17px;
            font-weight: 800;
            color: var(--azul-marinho);
            border-bottom: 2px solid var(--azul-marinho);
            padding-bottom: 6px;
            margin-bottom: 16px;
            text-transform: uppercase;
            letter-spacing: 0.4px;
        }}

        .texto-executivo {{
            background: #f8fafc;
            border: 1px solid var(--borda);
            border-left: 4px solid var(--azul-institucional);
            padding: 14px 16px;
            border-radius: 4px;
            margin-bottom: 22px;
            font-size: 13.5px;
            line-height: 1.55;
        }}

        /* Cards de KPIs */
        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 14px;
            margin-bottom: 24px;
        }}

        .kpi-card {{
            border: 1px solid var(--borda);
            border-radius: 6px;
            padding: 14px 16px;
            background: #fff;
            border-top: 4px solid var(--azul-marinho);
        }}

        .kpi-card.kpi-alta {{
            border-top-color: #dc2626;
            background: #fef2f2;
        }}

        .kpi-card.kpi-media {{
            border-top-color: #d97706;
            background: #fffbeb;
        }}

        .kpi-card.kpi-baixa {{
            border-top-color: #16a34a;
            background: #f0fdf4;
        }}

        .kpi-valor {{
            font-size: 26px;
            font-weight: 800;
            color: var(--texto);
            line-height: 1.1;
        }}

        .kpi-card.kpi-alta .kpi-valor {{ color: #b91c1c; }}
        .kpi-card.kpi-media .kpi-valor {{ color: #b45309; }}
        .kpi-card.kpi-baixa .kpi-valor {{ color: #15803d; }}

        .kpi-label {{
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            color: var(--texto-secundario);
            margin-top: 4px;
        }}

        /* Tabela Resumo por Setor */
        .tabela-resumo {{
            width: 100%;
            border-collapse: collapse;
            font-size: 12px;
            margin-top: 8px;
        }}

        .tabela-resumo th {{
            background: var(--azul-marinho);
            color: #fff;
            text-align: left;
            padding: 8px 10px;
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0.4px;
        }}

        .tabela-resumo th.text-center,
        .tabela-resumo td.text-center {{
            text-align: center;
        }}

        .tabela-resumo td {{
            padding: 7px 10px;
            border-bottom: 1px solid var(--borda-suave);
        }}

        .tabela-resumo tr:nth-child(even) {{
            background: #f8fafc;
        }}

        .link-setor {{
            color: var(--azul-institucional);
            text-decoration: none;
            font-weight: 600;
        }}

        .link-setor:hover {{
            text-decoration: underline;
        }}

        /* =========================================================
           REGISTROS FOTOGRÁFICOS POR SETOR (1 POR LINHA)
           ========================================================= */
        .setor-section {{
            margin-bottom: 36px;
        }}

        .setor-titulo {{
            background: var(--azul-marinho);
            color: #fff;
            padding: 10px 16px;
            border-radius: 5px;
            margin-bottom: 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            break-after: avoid;
            page-break-after: avoid;
        }}

        .setor-num {{
            display: inline-block;
            background: rgba(255, 255, 255, 0.16);
            font-size: 10.5px;
            font-weight: 700;
            padding: 2px 7px;
            border-radius: 3px;
            margin-bottom: 2px;
            letter-spacing: 0.6px;
        }}

        .setor-titulo h2 {{
            font-size: 16px;
            font-weight: 700;
        }}

        .setor-contagem {{
            font-size: 12px;
            background: rgba(255, 255, 255, 0.12);
            padding: 4px 10px;
            border-radius: 4px;
        }}

        .grid-cards {{
            display: grid;
            grid-template-columns: 1fr;
            gap: 24px;
        }}

        .card {{
            border: 1px solid var(--borda);
            border-radius: 6px;
            overflow: hidden;
            background: #fff;
            display: flex;
            flex-direction: column;
            break-inside: avoid;
            page-break-inside: avoid;
        }}

        .card.oculto-filtro {{
            display: none !important;
        }}

        .card-header {{
            background: #f1f5f9;
            padding: 8px 14px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--borda);
        }}

        .card-header-left {{
            display: flex;
            align-items: center;
            gap: 10px;
        }}

        .item-badge {{
            font-weight: 800;
            font-size: 12px;
            color: var(--azul-marinho);
        }}

        .setor-pill {{
            font-size: 11px;
            color: var(--texto-secundario);
            background: #e2e8f0;
            padding: 2px 8px;
            border-radius: 4px;
            font-weight: 600;
        }}

        .btn-urgencia {{
            font-size: 11px;
            font-weight: 700;
            padding: 4px 11px;
            border-radius: 4px;
            border: 1px solid transparent;
            cursor: pointer;
        }}

        .urg-alta {{
            background: #fee2e2;
            color: #991b1b;
            border-color: #ef4444;
        }}

        .urg-media {{
            background: #fef3c7;
            color: #92400e;
            border-color: #f59e0b;
        }}

        .urg-baixa {{
            background: #dcfce7;
            color: #166534;
            border-color: #22c55e;
        }}

        /* Imagem grande centralizada sem cortes */
        .img-container {{
            width: 100%;
            max-height: 600px;
            background: #f8fafc;
            display: flex;
            align-items: center;
            justify-content: center;
            overflow: hidden;
            border-bottom: 1px solid var(--borda);
        }}

        .img-container img {{
            width: 100%;
            max-height: 600px;
            object-fit: contain;
            display: block;
        }}

        .card-body {{
            padding: 14px 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }}

        .campo-linha-topo {{
            display: flex;
            gap: 14px;
        }}

        .campo label {{
            display: block;
            font-size: 10.5px;
            font-weight: 700;
            text-transform: uppercase;
            color: var(--texto-secundario);
            margin-bottom: 2px;
            letter-spacing: 0.3px;
        }}

        .campo p {{
            font-size: 13px;
            padding: 3px 6px;
            border-radius: 3px;
            border: 1px dashed transparent;
            min-height: 20px;
        }}

        .destaque-acao {{
            background: #eff6ff;
            padding: 8px 12px;
            border-radius: 4px;
            border-left: 4px solid var(--azul-institucional);
        }}

        /* =========================================================
           ENCERRAMENTO E ASSINATURAS
           ========================================================= */
        .bloco-assinaturas {{
            margin-top: 36px;
            padding-top: 24px;
            border-top: 2px solid var(--azul-marinho);
            break-inside: avoid;
            page-break-inside: avoid;
        }}

        .assinaturas-grid {{
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 36px;
            margin-top: 48px;
        }}

        .assinatura-box {{
            text-align: center;
        }}

        .assinatura-linha {{
            border-top: 1px solid #334155;
            padding-top: 6px;
            font-weight: 700;
            font-size: 12.5px;
            color: var(--texto);
        }}

        .assinatura-cargo {{
            font-size: 11.5px;
            color: var(--texto-secundario);
        }}

        /* Destaque visual de campos editáveis apenas na tela */
        [contenteditable="true"]:hover,
        [contenteditable="true"]:focus {{
            outline: 1px dashed #64748b;
            background-color: rgba(241, 245, 249, 0.8);
            border-radius: 3px;
        }}

        /* =========================================================
           REGRAS DE IMPRESSÃO / EXPORTAÇÃO PDF
           ========================================================= */
        @page {{
            size: A4 portrait;
            margin: 12mm;
        }}

        .rodape-paginacao {{
            display: none;
        }}

        @media print {{
            body {{
                background: #fff;
                -webkit-print-color-adjust: exact;
                print-color-adjust: exact;
            }}

            .toolbar {{
                display: none !important;
            }}

            .documento {{
                max-width: 100%;
                margin: 0;
                box-shadow: none;
                border-radius: 0;
            }}

            .capa {{
                min-height: 265mm;
                padding: 24mm 16mm;
            }}

            .pagina-conteudo {{
                padding: 0;
            }}

            .setor-section {{
                break-before: page;
                page-break-before: always;
            }}

            .card {{
                break-inside: avoid;
                page-break-inside: avoid;
            }}

            .card + .card {{
                break-before: page;
                page-break-before: always;
            }}

            .img-container {{
                max-height: 150mm;
                height: 150mm;
            }}

            .img-container img {{
                max-height: 150mm;
                height: 150mm;
                width: 100%;
                object-fit: contain;
            }}

            .card.oculto-filtro {{
                display: flex !important;
            }}

            [contenteditable="true"] {{
                outline: none !important;
            }}

            .rodape-paginacao {{
                display: block;
                position: fixed;
                bottom: -8mm;
                left: 0;
                width: 100%;
                text-align: center;
                font-size: 9px;
                color: #475569;
            }}

            .rodape-paginacao::before {{
                content: "Página " counter(page) " de " counter(pages);
            }}
        }}
    </style>
</head>
<body>

    <div class="toolbar">
        <div class="toolbar-left">
            <strong>Modo Executivo:</strong> Clique nos textos para editar.
            <span class="status-salvo" id="statusSalvo">Salvamento automático ativo</span>
            <div class="filtros-grupo">
                <span>Exibir na tela:</span>
                <button type="button" class="btn-filtro ativo" onclick="filtrarUrgencia('todos', this)">Todos ({total_itens})</button>
                <button type="button" class="btn-filtro" onclick="filtrarUrgencia('alta', this)">Urgência Alta</button>
                <button type="button" class="btn-filtro" onclick="filtrarUrgencia('media', this)">Urgência Média</button>
                <button type="button" class="btn-filtro" onclick="filtrarUrgencia('baixa', this)">Urgência Baixa</button>
            </div>
        </div>
        <div class="toolbar-actions">
            <button type="button" class="btn btn-exportar" onclick="baixarHtmlAtualizado()">Salvar Cópia HTML</button>
            <button type="button" class="btn btn-pdf" onclick="window.print()">Gerar PDF Oficial</button>
        </div>
    </div>

    <div class="documento">
        <!-- PÁGINA 1: CAPA INSTITUCIONAL -->
        <section class="capa">
            <div class="capa-topo">
                {obter_html_brasao()}
                <div class="capa-orgao" contenteditable="true" data-global="orgao">{ORGAO_SUPERIOR}</div>
                <div class="capa-secretaria" contenteditable="true" data-global="secretaria">{SECRETARIA_RESPONSAVEL}</div>
            </div>

            <div class="capa-centro">
                <div class="capa-etiqueta" contenteditable="true" data-global="etiqueta">DOCUMENTO TÉCNICO DE GESTÃO</div>
                <h1 class="capa-titulo" contenteditable="true" data-global="titulo">{TITULO_RELATORIO}</h1>
                <p class="capa-subtitulo" contenteditable="true" data-global="subtitulo">{SUBTITULO_RELATORIO}</p>
            </div>

            <div class="capa-ficha">
                <div class="capa-ficha-titulo">Identificação do Levantamento</div>
                <div class="capa-grid-meta">
                    <div class="capa-meta-item">
                        <label>Unidade Vistoriada</label>
                        <span contenteditable="true" data-global="unidade">Pronto Atendimento Municipal (24h)</span>
                    </div>
                    <div class="capa-meta-item">
                        <label>Destinatários</label>
                        <span contenteditable="true" data-global="destinatarios">Gabinete do Prefeito e Secretarias Municipais</span>
                    </div>
                    <div class="capa-meta-item">
                        <label>Data de Emissão</label>
                        <span contenteditable="true" data-global="data">{data_hoje}</span>
                    </div>
                    <div class="capa-meta-item">
                        <label>Abrangência do Levantamento</label>
                        <span>{len(secoes_html)} setores avaliados / {total_itens} registros fotográficos</span>
                    </div>
                    <div class="capa-meta-item">
                        <label>Elaboração / Responsável Técnico</label>
                        <span contenteditable="true" data-global="responsavel">{AUTOR_RELATORIO}</span>
                    </div>
                    <div class="capa-meta-item">
                        <label>Processo / Protocolo de Referência</label>
                        <span contenteditable="true" data-global="protocolo">Vistoria Técnica nº 001/{ano_atual}</span>
                    </div>
                </div>
            </div>

            <div class="capa-rodape" contenteditable="true" data-global="rodape_capa">
                Documento elaborado para subsidiar a tomada de decisão administrativa, priorização de manutenções e adequações sanitárias e estruturais.
            </div>
        </section>

        <!-- CONTEÚDO PRINCIPAL -->
        <div class="pagina-conteudo">

            <!-- PÁGINA 2: SUMÁRIO EXECUTIVO E PAINEL DE INDICADORES -->
            <section class="secao-executiva">
                <h2 class="titulo-bloco">1. Sumário Executivo e Panorama Geral</h2>
                <div class="texto-executivo" contenteditable="true" data-global="resumo">
                    O presente relatório consolida a inspeção técnica realizada pela {AUTOR_RELATORIO} nas dependências da Unidade de Pronto Atendimento (PA), contemplando {len(secoes_html)} ambientes operacionais, assistenciais e de apoio. Os {total_itens} apontamentos registrados foram classificados por grau de criticidade para orientar o cronograma de execução das melhorias estruturais, de manutenção predial e de adequação às normas sanitárias e de segurança.
                </div>

                <h3 class="titulo-bloco" style="font-size: 14px;">2. Painel de Indicadores por Grau de Prioridade</h3>
                <div class="kpi-grid">
                    <div class="kpi-card">
                        <div class="kpi-valor" id="kpiTotal">{total_itens}</div>
                        <div class="kpi-label">Total de Apontamentos</div>
                    </div>
                    <div class="kpi-card kpi-alta">
                        <div class="kpi-valor" id="kpiAlta">0</div>
                        <div class="kpi-label">Urgência Alta (Imediata)</div>
                    </div>
                    <div class="kpi-card kpi-media">
                        <div class="kpi-valor" id="kpiMedia">{total_itens}</div>
                        <div class="kpi-label">Urgência Média (Curto Prazo)</div>
                    </div>
                    <div class="kpi-card kpi-baixa">
                        <div class="kpi-valor" id="kpiBaixa">0</div>
                        <div class="kpi-label">Urgência Baixa (Programada)</div>
                    </div>
                </div>

                <h3 class="titulo-bloco" style="font-size: 14px;">3. Distribuição dos Apontamentos por Setor</h3>
                <table class="tabela-resumo">
                    <thead>
                        <tr>
                            <th style="width: 50px;">Item</th>
                            <th>Setor / Ambiente Vistoriado</th>
                            <th class="text-center" style="width: 90px;">Registros</th>
                            <th class="text-center" style="width: 90px;">Alta</th>
                            <th class="text-center" style="width: 90px;">Média</th>
                            <th class="text-center" style="width: 90px;">Baixa</th>
                        </tr>
                    </thead>
                    <tbody>
                        {''.join(linhas_tabela_resumo)}
                    </tbody>
                </table>
            </section>

            <!-- SEÇÕES FOTOGRÁFICAS DETALHADAS -->
            <main>
                {''.join(secoes_html)}
            </main>

            <!-- ENCERRAMENTO E ASSINATURAS -->
            <section class="bloco-assinaturas">
                <h2 class="titulo-bloco">Encerramento e Encaminhamento</h2>
                <p contenteditable="true" data-global="conclusao" style="font-size: 13px; color: var(--texto);">
                    Encaminha-se o presente levantamento fotográfico e técnico à apreciação do Excelentíssimo Senhor Prefeito Municipal e dos Senhores Secretários Municipais para ciência, deliberação e autorização das providências cabíveis junto às pastas competentes.
                </p>

                <div class="assinaturas-grid">
                    <div class="assinatura-box">
                        <div class="assinatura-linha" contenteditable="true" data-global="assinatura1_nome">{AUTOR_RELATORIO}</div>
                        <div class="assinatura-cargo" contenteditable="true" data-global="assinatura1_cargo">Autoria / Responsável pelo Levantamento</div>
                    </div>
                    <div class="assinatura-box">
                        <div class="assinatura-linha" contenteditable="true" data-global="assinatura2_nome">Secretário(a) Municipal de Saúde</div>
                        <div class="assinatura-cargo" contenteditable="true" data-global="assinatura2_cargo">Ciência e Encaminhamento</div>
                    </div>
                </div>
            </section>

        </div>
    </div>

    <div class="rodape-paginacao" aria-hidden="true"></div>

    <script>
        const STORAGE_KEY = "relatorio_pa_dados_v3";

        function atualizarContadores() {{
            let alta = 0, media = 0, baixa = 0;
            const porSetor = {{}};

            document.querySelectorAll(".card").forEach(card => {{
                const urg = card.dataset.urgencia || "media";
                const setor = card.dataset.setor;
                if (!porSetor[setor]) {{
                    porSetor[setor] = {{ alta: 0, media: 0, baixa: 0 }};
                }}

                if (urg === "alta") {{
                    alta++;
                    porSetor[setor].alta++;
                }} else if (urg === "baixa") {{
                    baixa++;
                    porSetor[setor].baixa++;
                }} else {{
                    media++;
                    porSetor[setor].media++;
                }}
            }});

            document.getElementById("kpiAlta").textContent = alta;
            document.getElementById("kpiMedia").textContent = media;
            document.getElementById("kpiBaixa").textContent = baixa;

            Object.entries(porSetor).forEach(([setor, cont]) => {{
                const elAlta = document.getElementById("resumo_alta_" + setor);
                const elMedia = document.getElementById("resumo_media_" + setor);
                const elBaixa = document.getElementById("resumo_baixa_" + setor);
                if (elAlta) elAlta.textContent = cont.alta;
                if (elMedia) elMedia.textContent = cont.media;
                if (elBaixa) elBaixa.textContent = cont.baixa;
            }});
        }}

        function alternarUrgencia(btn) {{
            const card = btn.closest(".card");
            if (btn.classList.contains("urg-media")) {{
                btn.classList.remove("urg-media");
                btn.classList.add("urg-alta");
                btn.textContent = "URGÊNCIA: ALTA";
                card.dataset.urgencia = "alta";
            }} else if (btn.classList.contains("urg-alta")) {{
                btn.classList.remove("urg-alta");
                btn.classList.add("urg-baixa");
                btn.textContent = "URGÊNCIA: BAIXA";
                card.dataset.urgencia = "baixa";
            }} else {{
                btn.classList.remove("urg-baixa");
                btn.classList.add("urg-media");
                btn.textContent = "URGÊNCIA: MÉDIA";
                card.dataset.urgencia = "media";
            }}
            atualizarContadores();
            salvarNoNavegador();
        }}

        function filtrarUrgencia(nivel, btnClicado) {{
            document.querySelectorAll(".btn-filtro").forEach(b => b.classList.remove("ativo"));
            btnClicado.classList.add("ativo");

            document.querySelectorAll(".card").forEach(card => {{
                if (nivel === "todos" || card.dataset.urgencia === nivel) {{
                    card.classList.remove("oculto-filtro");
                }} else {{
                    card.classList.add("oculto-filtro");
                }}
            }});
        }}

        function salvarNoNavegador() {{
            const dados = {{ globais: {{}}, itens: {{}} }};

            document.querySelectorAll("[data-global]").forEach(el => {{
                dados.globais[el.dataset.global] = el.innerHTML;
            }});

            document.querySelectorAll(".card").forEach(card => {{
                const id = card.dataset.id;
                const btnUrg = card.querySelector(".btn-urgencia");
                const executorEl = card.querySelector('[data-field="executor"]');
                dados.itens[id] = {{
                    urgenciaNivel: card.dataset.urgencia || "media",
                    urgenciaTexto: btnUrg.textContent.trim(),
                    urgenciaClasse: btnUrg.className,
                    local: card.querySelector('[data-field="local"]').innerHTML,
                    executor: executorEl ? executorEl.innerHTML : "{EXECUTOR_PADRAO}",
                    situacao: card.querySelector('[data-field="situacao"]').innerHTML,
                    acao: card.querySelector('[data-field="acao"]').innerHTML
                }};
            }});

            localStorage.setItem(STORAGE_KEY, JSON.stringify(dados));
            const status = document.getElementById("statusSalvo");
            status.textContent = "Salvo às " + new Date().toLocaleTimeString();
        }}

        function carregarDoNavegador() {{
            const bruto = localStorage.getItem(STORAGE_KEY);
            if (!bruto) {{
                atualizarContadores();
                return;
            }}

            try {{
                const dados = JSON.parse(bruto);
                if (dados.globais) {{
                    Object.entries(dados.globais).forEach(([chave, valor]) => {{
                        const el = document.querySelector('[data-global="' + chave + '"]');
                        if (el) el.innerHTML = valor;
                    }});
                }}
                if (dados.itens) {{
                    Object.entries(dados.itens).forEach(([id, info]) => {{
                        const card = document.querySelector('.card[data-id="' + id + '"]');
                        if (!card) return;
                        const btnUrg = card.querySelector(".btn-urgencia");
                        btnUrg.textContent = info.urgenciaTexto;
                        btnUrg.className = info.urgenciaClasse;
                        card.dataset.urgencia = info.urgenciaNivel || (
                            info.urgenciaClasse.includes("alta") ? "alta" :
                            info.urgenciaClasse.includes("baixa") ? "baixa" : "media"
                        );
                        card.querySelector('[data-field="local"]').innerHTML = info.local;
                        const executorEl = card.querySelector('[data-field="executor"]');
                        if (executorEl && info.executor) executorEl.innerHTML = info.executor;
                        card.querySelector('[data-field="situacao"]').innerHTML = info.situacao;
                        card.querySelector('[data-field="acao"]').innerHTML = info.acao;
                    }});
                }}
            }} catch (e) {{
                console.error("Erro ao restaurar dados:", e);
            }}
            atualizarContadores();
        }}

        function baixarHtmlAtualizado() {{
            const htmlAtual = "<!DOCTYPE html>\\n" + document.documentElement.outerHTML;
            const blob = new Blob([htmlAtual], {{ type: "text/html;charset=utf-8" }});
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = "relatorio_executivo_pa_preenchido.html";
            a.click();
            URL.revokeObjectURL(url);
        }}

        document.addEventListener("input", (e) => {{
            if (e.target.isContentEditable) {{
                salvarNoNavegador();
            }}
        }});

        window.addEventListener("DOMContentLoaded", carregarDoNavegador);
    </script>
</body>
</html>
"""

    ARQUIVO_HTML.write_text(html_completo, encoding="utf-8")
    print("=" * 65)
    print(f"RELATÓRIO EXECUTIVO GERADO: {ARQUIVO_HTML.resolve()}")
    print(f"Total de registros processados: {total_itens}")
    print("=" * 65)


if __name__ == "__main__":
    gerar_relatorio()
