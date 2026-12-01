import os

SCRAPERAPI_KEY = os.environ.get("SCRAPERAPI_KEY", "").strip()
SCRAPERAPI_URL = "https://api.scraperapi.com/"
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
# Chave mestra administrativa: padrão 19782601 (pode ser sobrescrita via ADMIN_SECRET_KEY no ambiente).
ADMIN_SECRET_KEY = os.environ.get("ADMIN_SECRET_KEY", "19782601").strip() or "19782601"
# Porta de acesso secreta para revelar o botão/portal administrativo (pode ser sobrescrita via ADMIN_ACCESS_GATE).
ADMIN_ACCESS_GATE = os.environ.get("ADMIN_ACCESS_GATE", "porta-suprema").strip().strip("/") or "porta-suprema"

# Avatar Padrão Cyberpunk Vetorial (Lobo da Rede / Shogun)
DEFAULT_AVATAR_URI = "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20120%20120%22%3E%3Cdefs%3E%3CradialGradient%20id%3D%22g4%22%20cx%3D%2250%25%22%20cy%3D%2250%25%22%20r%3D%2250%25%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%231e2430%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%2306080d%22%2F%3E%3C%2FradialGradient%3E%3C%2Fdefs%3E%3Ccircle%20cx%3D%2260%22%20cy%3D%2260%22%20r%3D%2256%22%20fill%3D%22url(%23g4)%22%20stroke%3D%22%23ffffff%22%20stroke-width%3D%223%22%2F%3E%3Cpolygon%20points%3D%2260%2C20%2090%2C44%2082%2C82%2060%2C100%2038%2C82%2030%2C44%22%20fill%3D%22%23ffffff%22%2F%3E%3Cpolygon%20points%3D%2260%2C32%2078%2C50%2060%2C86%2042%2C50%22%20fill%3D%22%230c0e14%22%2F%3E%3Ccircle%20cx%3D%2252%22%20cy%3D%2252%22%20r%3D%223.8%22%20fill%3D%22%23ffffff%22%2F%3E%3Ccircle%20cx%3D%2268%22%20cy%3D%2252%22%20r%3D%223.8%22%20fill%3D%22%23ffffff%22%2F%3E%3C%2Fsvg%3E"


# Detecção de ambiente Vercel / Serverless (garante escrita em /tmp para não falhar por read-only filesystem)
if os.environ.get("VERCEL") == "1" or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
    DB_PATH = "/tmp/data.sqlite"
    # Se o banco base existir no repositório, copia para /tmp na primeira execução
    base_db = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data.sqlite")
    if os.path.exists(base_db) and not os.path.exists(DB_PATH):
        import shutil
        try:
            shutil.copyfile(base_db, DB_PATH)
        except Exception:
            pass
else:
    DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data.sqlite")

# Mapeamento completo dos 27 Estados Brasileiros (UFs) + Brasil Geral
BRAZILIAN_STATES = [
    {"uf": "BR", "name": "Todo o Brasil", "slug": "brasil"},
    {"uf": "SP", "name": "São Paulo", "slug": "estado-sp"},
    {"uf": "RJ", "name": "Rio de Janeiro", "slug": "estado-rj"},
    {"uf": "MG", "name": "Minas Gerais", "slug": "estado-mg"},
    {"uf": "RS", "name": "Rio Grande do Sul", "slug": "estado-rs"},
    {"uf": "PR", "name": "Paraná", "slug": "estado-pr"},
    {"uf": "SC", "name": "Santa Catarina", "slug": "estado-sc"},
    {"uf": "BA", "name": "Bahia", "slug": "estado-ba"},
    {"uf": "PE", "name": "Pernambuco", "slug": "estado-pe"},
    {"uf": "CE", "name": "Ceará", "slug": "estado-ce"},
    {"uf": "GO", "name": "Goiás", "slug": "estado-go"},
    {"uf": "DF", "name": "Distrito Federal", "slug": "estado-df"},
    {"uf": "ES", "name": "Espírito Santo", "slug": "estado-es"},
    {"uf": "MT", "name": "Mato Grosso", "slug": "estado-mt"},
    {"uf": "MS", "name": "Mato Grosso do Sul", "slug": "estado-ms"},
    {"uf": "PA", "name": "Pará", "slug": "estado-pa"},
    {"uf": "AM", "name": "Amazonas", "slug": "estado-am"},
    {"uf": "MA", "name": "Maranhão", "slug": "estado-ma"},
    {"uf": "RN", "name": "Rio Grande do Norte", "slug": "estado-rn"},
    {"uf": "PB", "name": "Paraíba", "slug": "estado-pb"},
    {"uf": "AL", "name": "Alagoas", "slug": "estado-al"},
    {"uf": "SE", "name": "Sergipe", "slug": "estado-se"},
    {"uf": "PI", "name": "Piauí", "slug": "estado-pi"},
    {"uf": "TO", "name": "Tocantins", "slug": "estado-to"},
    {"uf": "RO", "name": "Rondônia", "slug": "estado-ro"},
    {"uf": "AC", "name": "Acre", "slug": "estado-ac"},
    {"uf": "AP", "name": "Amapá", "slug": "estado-ap"},
    {"uf": "RR", "name": "Roraima", "slug": "estado-rr"}
]

# Categorias oficiais OLX Brasil (estruturadas por grupo para navegação Desktop e Mobile)
CATEGORIES = [
    {"id": "todas", "name": "Todas as Categorias", "path": "", "group": "geral", "group_label": "Geral"},
    {"id": "celulares", "name": "Celulares e Telefonia", "path": "eletronicos-e-celulares/celulares-e-telefonia", "group": "tecnologia", "group_label": "Tecnologia"},
    {"id": "computadores", "name": "Computadores e Informática", "path": "eletronicos-e-celulares/computadores-e-acessorios", "group": "tecnologia", "group_label": "Tecnologia"},
    {"id": "eletronicos", "name": "Eletrônicos, Áudio e Vídeo", "path": "eletronicos-e-celulares", "group": "tecnologia", "group_label": "Tecnologia"},
    {"id": "carros", "name": "Carros, Vans e Utilitários", "path": "autos-e-pecas/carros-vans-e-utilitarios", "group": "veiculos", "group_label": "Veículos"},
    {"id": "motos", "name": "Motos", "path": "autos-e-pecas/motos", "group": "veiculos", "group_label": "Veículos"},
    {"id": "autos-e-pecas", "name": "Autos e Peças", "path": "autos-e-pecas", "group": "veiculos", "group_label": "Veículos"},
    {"id": "imoveis", "name": "Imóveis", "path": "imoveis", "group": "imoveis", "group_label": "Imóveis"},
    {"id": "casa", "name": "Para a sua Casa", "path": "para-a-sua-casa", "group": "casa_estilo", "group_label": "Casa & Estilo"},
    {"id": "moda", "name": "Moda e Beleza", "path": "moda-e-beleza", "group": "casa_estilo", "group_label": "Casa & Estilo"},
    {"id": "musica", "name": "Música e Hobbies", "path": "musica-e-hobbies", "group": "lazer", "group_label": "Lazer & Hobbies"},
    {"id": "esportes", "name": "Esportes e Lazer", "path": "esportes-e-lazer", "group": "lazer", "group_label": "Lazer & Hobbies"},
    {"id": "agro", "name": "Agro e Indústria", "path": "agro-e-industria", "group": "negocios", "group_label": "Negócios & Agro"},
    {"id": "servicos", "name": "Serviços", "path": "servicos", "group": "negocios", "group_label": "Negócios & Agro"}
]

# Temas visuais suportados pelo sistema
AVAILABLE_THEMES = [
    {"id": "dark", "name": "Obsidian Dark", "accent": "#ffffff"},
    {"id": "white", "name": "Pure Light", "accent": "#0f172a"},
    {"id": "emerald", "name": "Cyber Emerald", "accent": "#10b981"},
    {"id": "cobalt", "name": "Midnight Cobalt", "accent": "#38bdf8"}
]

# Cidades e Regiões Principais por UF
BRAZILIAN_CITIES = {
    "SP": [
        {"name": "Todas as Cidades de SP", "slug": ""},
        {"name": "São Paulo (Capital)", "slug": "sao-paulo-e-regiao/sao-paulo"},
        {"name": "Campinas e Região", "slug": "grande-campinas"},
        {"name": "Santos e Baixada Santista", "slug": "baixada-santista-e-litoral-sul"},
        {"name": "São José dos Campos e Vale", "slug": "vale-do-paraiba-e-litoral-norte"},
        {"name": "Ribeirão Preto e Região", "slug": "regiao-de-ribeirao-preto"},
        {"name": "Sorocaba e Região", "slug": "regiao-de-sorocaba"},
        {"name": "São José do Rio Preto", "slug": "regiao-de-sao-jose-do-rio-preto"},
        {"name": "Bauru e Região", "slug": "regiao-de-bauru-e-marilia"},
        {"name": "Presidente Prudente", "slug": "regiao-de-presidente-prudente"}
    ],
    "RJ": [
        {"name": "Todas as Cidades do RJ", "slug": ""},
        {"name": "Rio de Janeiro (Capital)", "slug": "rio-de-janeiro-e-regiao/rio-de-janeiro"},
        {"name": "Niterói e Região", "slug": "rio-de-janeiro-e-regiao/niteroi"},
        {"name": "Baixada Fluminense", "slug": "rio-de-janeiro-e-regiao/baixada-fluminense"},
        {"name": "Região dos Lagos (Cabo Frio/Búzios)", "slug": "norte-do-estado-do-rio/regiao-dos-lagos"},
        {"name": "Petrópolis e Região Serrana", "slug": "serra-angra-dos-reis-e-regiao"}
    ],
    "MG": [
        {"name": "Todas as Cidades de MG", "slug": ""},
        {"name": "Belo Horizonte (Capital)", "slug": "belo-horizonte-e-regiao/belo-horizonte"},
        {"name": "Uberlândia e Triângulo Mineiro", "slug": "triangulo-mineiro-e-alto-paranaiba"},
        {"name": "Juiz de Fora e Zona da Mata", "slug": "zona-da-mata"},
        {"name": "Montes Claros e Norte", "slug": "regiao-de-montes-claros-e-diamantina"}
    ],
    "PR": [
        {"name": "Todas as Cidades do PR", "slug": ""},
        {"name": "Curitiba e Região Metropolitana", "slug": "curitiba-e-regiao"},
        {"name": "Londrina e Região", "slug": "regiao-de-londrina"},
        {"name": "Maringá e Região", "slug": "regiao-de-maringa"},
        {"name": "Foz do Iguaçu e Oeste", "slug": "regiao-de-foz-do-iguacu-e-cascavel"}
    ],
    "RS": [
        {"name": "Todas as Cidades do RS", "slug": ""},
        {"name": "Porto Alegre e Região", "slug": "regioes-de-porto-alegre-torres-e-santa-cruz-do-sul"},
        {"name": "Caxias do Sul e Serra Gaúcha", "slug": "regioes-de-caxias-do-sul-e-passo-fundo"},
        {"name": "Pelotas e Litoral Sul", "slug": "regioes-de-pelotas-rio-grande-e-bage"}
    ],
    "SC": [
        {"name": "Todas as Cidades de SC", "slug": ""},
        {"name": "Florianópolis e Região", "slug": "florianopolis-e-regiao"},
        {"name": "Joinville e Norte", "slug": "norte-de-santa-catarina"},
        {"name": "Blumenau e Vale do Itajaí", "slug": "vale-do-itajai"},
        {"name": "Balneário Camboriú e Litoral", "slug": "florianopolis-e-regiao/balneario-camboriu"}
    ],
    "BA": [
        {"name": "Todas as Cidades da BA", "slug": ""},
        {"name": "Salvador e Região", "slug": "salvador"},
        {"name": "Feira de Santana", "slug": "regiao-de-feira-de-santana"},
        {"name": "Vitória da Conquista", "slug": "regiao-de-vitoria-da-conquista"}
    ],
    "DF": [
        {"name": "Distrito Federal (Brasília)", "slug": "distrito-federal-e-regiao"}
    ],
    "GO": [
        {"name": "Todas as Cidades de GO", "slug": ""},
        {"name": "Goiânia e Região", "slug": "grande-goiania-e-anapolis"},
        {"name": "Rio Verde e Sudoeste", "slug": "sul-de-goias"}
    ],
    "PE": [
        {"name": "Todas as Cidades de PE", "slug": ""},
        {"name": "Recife e Região Metropolitana", "slug": "grande-recife"},
        {"name": "Caruaru e Agreste", "slug": "regiao-de-petrolina-e-garanhuns"}
    ],
    "CE": [
        {"name": "Todas as Cidades do CE", "slug": ""},
        {"name": "Fortaleza e Região Metropolitana", "slug": "fortaleza-e-regiao"},
        {"name": "Juazeiro do Norte e Cariri", "slug": "regiao-de-juazeiro-do-norte-e-sobral"}
    ]
}

# Base de Inteligência Socioeconômica & Rendas de Bairros (Brasil - Nobres e Populares)
NEIGHBORHOOD_SOCIO_DATA = {
    # São Paulo / Capital - Nobres (Classe A / A+)
    "moema": {"renda_media": "R$ 14.500 - R$ 26.000", "classe": "Classe A+", "tier": "nobre", "uf": "SP", "seguranca": "Alta", "poder_compra": "Muito Alto", "score": 98, "auto_rank": 1, "perfil": "Região Nobre • Maior liquidez de eletrônicos premium e iPhones de SP"},
    "itaim bibi": {"renda_media": "R$ 18.000 - R$ 35.000", "classe": "Classe A++", "tier": "nobre", "uf": "SP", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 97, "auto_rank": 2, "perfil": "Centro financeiro e corporativo • Vendas ágeis sem barganha excessiva"},
    "jardins": {"renda_media": "R$ 22.000 - R$ 45.000+", "classe": "Classe A++", "tier": "nobre", "uf": "SP", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 96, "auto_rank": 3, "perfil": "Área de altíssima renda • Desapegos de luxo e alto padrão"},
    "pinheiros": {"renda_media": "R$ 12.000 - R$ 22.000", "classe": "Classe A+", "tier": "nobre", "uf": "SP", "seguranca": "Alta", "poder_compra": "Muito Alto", "score": 95, "auto_rank": 4, "perfil": "Polo corporativo e gastronômico • Excelente público comprador"},
    "perdizes": {"renda_media": "R$ 11.500 - R$ 20.000", "classe": "Classe A", "tier": "nobre", "uf": "SP", "seguranca": "Alta", "poder_compra": "Alto", "score": 92, "auto_rank": 5, "perfil": "Zona Oeste nobre • Vendedores particulares qualificados"},
    "vila mariana": {"renda_media": "R$ 9.800 - R$ 18.000", "classe": "Classe A", "tier": "nobre", "uf": "SP", "seguranca": "Alta", "poder_compra": "Alto", "score": 90, "auto_rank": 6, "perfil": "Bairro tradicional de classe média-alta • Ótima liquidez"},
    "morumbi": {"renda_media": "R$ 13.000 - R$ 28.000", "classe": "Classe A", "tier": "nobre", "uf": "SP", "seguranca": "Média/Alta", "poder_compra": "Muito Alto", "score": 88, "auto_rank": 7, "perfil": "Condomínios fechados • Itens de alto valor agregado"},
    "tatuapé": {"renda_media": "R$ 7.500 - R$ 14.000", "classe": "Classe B+/A", "tier": "nobre", "uf": "SP", "seguranca": "Média/Alta", "poder_compra": "Alto", "score": 87, "auto_rank": 8, "perfil": "Polo forte da Zona Leste • Excelente fluxo de compradores"},
    "santana": {"renda_media": "R$ 6.200 - R$ 12.000", "classe": "Classe B+", "tier": "nobre", "uf": "SP", "seguranca": "Média", "poder_compra": "Médio/Alto", "score": 84, "auto_rank": 9, "perfil": "Centro comercial da Zona Norte • Boa rotatividade"},
    "bela vista": {"renda_media": "R$ 5.500 - R$ 10.500", "classe": "Classe B", "tier": "nobre", "uf": "SP", "seguranca": "Média", "poder_compra": "Médio", "score": 82, "auto_rank": 10, "perfil": "Região central universitária e hospitalar • Fácil acesso"},

    # São Paulo / Capital - Mais Populares / Oportunidades de Giro Rápido (Classe C / D)
    "itaquera": {"renda_media": "R$ 2.100 - R$ 4.200", "classe": "Classe C/D", "tier": "popular", "uf": "SP", "seguranca": "Média", "poder_compra": "Popular", "score": 96, "auto_rank": 1, "perfil": "Zona Leste com giro recorde • Maior volume de vendas diárias e barganhas"},
    "campo limpo": {"renda_media": "R$ 2.200 - R$ 4.500", "classe": "Classe C", "tier": "popular", "uf": "SP", "seguranca": "Média", "poder_compra": "Popular", "score": 94, "auto_rank": 2, "perfil": "Zona Sul popular • Alta rotatividade de celulares e utilidades domésticas"},
    "são mateus": {"renda_media": "R$ 1.800 - R$ 3.800", "classe": "Classe D/C", "tier": "popular", "uf": "SP", "seguranca": "Média", "poder_compra": "Popular", "score": 92, "auto_rank": 3, "perfil": "Comércio popular pulsante • Forte demanda por motos e eletrônicos de entrada"},
    "capão redondo": {"renda_media": "R$ 1.700 - R$ 3.500", "classe": "Classe D/C", "tier": "popular", "uf": "SP", "seguranca": "Média/Baixa", "poder_compra": "Popular", "score": 89, "auto_rank": 4, "perfil": "Mercado consumidor massivo • Foco em desapegos rápidos e pechinchas"},
    "brasilândia": {"renda_media": "R$ 1.900 - R$ 3.900", "classe": "Classe D/C", "tier": "popular", "uf": "SP", "seguranca": "Média/Baixa", "poder_compra": "Popular", "score": 88, "auto_rank": 5, "perfil": "Zona Norte popular • Grande volume de buscas locais"},
    "grajaú": {"renda_media": "R$ 1.600 - R$ 3.400", "classe": "Classe D/C", "tier": "popular", "uf": "SP", "seguranca": "Média", "poder_compra": "Popular", "score": 86, "auto_rank": 6, "perfil": "Bairro populoso do extremo sul • Vendas rápidas com retirada local"},

    # Rio de Janeiro - Nobres (Classe A / A+)
    "leblon": {"renda_media": "R$ 22.000 - R$ 48.000+", "classe": "Classe A++", "tier": "nobre", "uf": "RJ", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 98, "auto_rank": 1, "perfil": "Maior m² do Brasil • Negociações com segurança e altíssimo poder aquisitivo"},
    "ipanema": {"renda_media": "R$ 18.000 - R$ 38.000", "classe": "Classe A++", "tier": "nobre", "uf": "RJ", "seguranca": "Alta", "poder_compra": "Extremo", "score": 96, "auto_rank": 2, "perfil": "Zona Sul nobre • Vendedores exigentes e desapegos de luxo"},
    "barra da tijuca": {"renda_media": "R$ 12.000 - R$ 25.000", "classe": "Classe A", "tier": "nobre", "uf": "RJ", "seguranca": "Alta", "poder_compra": "Muito Alto", "score": 95, "auto_rank": 3, "perfil": "Condomínios e shoppings • Preferência por retirada em shoppings"},
    "copacabana": {"renda_media": "R$ 8.500 - R$ 16.000", "classe": "Classe A/B+", "tier": "nobre", "uf": "RJ", "seguranca": "Média", "poder_compra": "Alto", "score": 93, "auto_rank": 4, "perfil": "Zona Sul densa • Negociação fácil e rápida em locais públicos"},
    "botafogo": {"renda_media": "R$ 9.000 - R$ 17.500", "classe": "Classe A", "tier": "nobre", "uf": "RJ", "seguranca": "Alta", "poder_compra": "Alto", "score": 91, "auto_rank": 5, "perfil": "Polo jovem e corporativo • Fácil logística e metrô"},
    "flamengo": {"renda_media": "R$ 8.200 - R$ 15.500", "classe": "Classe A/B+", "tier": "nobre", "uf": "RJ", "seguranca": "Média/Alta", "poder_compra": "Alto", "score": 89, "auto_rank": 6, "perfil": "Orla tradicional • Compradores estruturados"},

    # Rio de Janeiro - Mais Populares / Oportunidades (Classe C / D)
    "campo grande": {"renda_media": "R$ 2.400 - R$ 4.800", "classe": "Classe C", "tier": "popular", "uf": "RJ", "seguranca": "Média", "poder_compra": "Popular", "score": 97, "auto_rank": 1, "perfil": "Maior bairro do RJ em população • Líder absoluto em volume de anúncios e vendas"},
    "madureira": {"renda_media": "R$ 2.100 - R$ 4.200", "classe": "Classe C/D", "tier": "popular", "uf": "RJ", "seguranca": "Média", "poder_compra": "Popular", "score": 95, "auto_rank": 2, "perfil": "Coração comercial do subúrbio carioca • Liquidez imediata para desapegos"},
    "bangu": {"renda_media": "R$ 1.900 - R$ 3.900", "classe": "Classe C/D", "tier": "popular", "uf": "RJ", "seguranca": "Média/Baixa", "poder_compra": "Popular", "score": 92, "auto_rank": 3, "perfil": "Zona Oeste populosa • Comércio vibrante e pechinchas rápidas"},
    "pavuna": {"renda_media": "R$ 1.600 - R$ 3.200", "classe": "Classe D", "tier": "popular", "uf": "RJ", "seguranca": "Baixa/Média", "poder_compra": "Popular", "score": 88, "auto_rank": 4, "perfil": "Terminal intermodal e metrô • Vendas diretas por preços agressivos"},

    # Belo Horizonte (MG) - Nobres e Populares
    "lourdes": {"renda_media": "R$ 15.000 - R$ 32.000", "classe": "Classe A++", "tier": "nobre", "uf": "MG", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 98, "auto_rank": 1, "perfil": "Bairro mais nobre de BH • Produtos de alta gama e compradores selecionados"},
    "savassi": {"renda_media": "R$ 11.000 - R$ 22.000", "classe": "Classe A+", "tier": "nobre", "uf": "MG", "seguranca": "Alta", "poder_compra": "Muito Alto", "score": 96, "auto_rank": 2, "perfil": "Zona Centro-Sul • Comércio e escritórios premium"},
    "buritis": {"renda_media": "R$ 6.500 - R$ 13.000", "classe": "Classe B+", "tier": "nobre", "uf": "MG", "seguranca": "Média/Alta", "poder_compra": "Médio/Alto", "score": 91, "auto_rank": 3, "perfil": "Bairro residencial universitário e famílias jovens • Boa rotatividade"},
    "venda nova": {"renda_media": "R$ 2.000 - R$ 4.100", "classe": "Classe C/D", "tier": "popular", "uf": "MG", "seguranca": "Média", "poder_compra": "Popular", "score": 96, "auto_rank": 1, "perfil": "Polo populoso da Zona Norte de BH • Grande demanda por eletrônicos e usados"},
    "barreiro": {"renda_media": "R$ 2.200 - R$ 4.400", "classe": "Classe C", "tier": "popular", "uf": "MG", "seguranca": "Média", "poder_compra": "Popular", "score": 94, "auto_rank": 2, "perfil": "Região industrial e comercial autônoma • Vendas rápidas"},

    # Curitiba (PR) - Nobres e Populares
    "batel": {"renda_media": "R$ 14.000 - R$ 30.000", "classe": "Classe A+", "tier": "nobre", "uf": "PR", "seguranca": "Muito Alta", "poder_compra": "Muito Alto", "score": 98, "auto_rank": 1, "perfil": "Bairro mais nobre de Curitiba • Negociações seguras e produtos qualificados"},
    "ecoville": {"renda_media": "R$ 16.000 - R$ 35.000", "classe": "Classe A++", "tier": "nobre", "uf": "PR", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 96, "auto_rank": 2, "perfil": "Edifícios de luxo • Desapegos de alto padrão"},
    "água verde": {"renda_media": "R$ 7.800 - R$ 15.000", "classe": "Classe A/B+", "tier": "nobre", "uf": "PR", "seguranca": "Alta", "poder_compra": "Alto", "score": 92, "auto_rank": 3, "perfil": "Classe média tradicional e bem estruturada"},
    "sítio cercado": {"renda_media": "R$ 1.900 - R$ 3.800", "classe": "Classe D/C", "tier": "popular", "uf": "PR", "seguranca": "Média", "poder_compra": "Popular", "score": 96, "auto_rank": 1, "perfil": "Zona Sul de Curitiba • Alto giro de produtos com preços competitivos"},
    "cic": {"renda_media": "R$ 2.100 - R$ 4.200", "classe": "Classe C/D", "tier": "popular", "uf": "PR", "seguranca": "Média", "poder_compra": "Popular", "score": 93, "auto_rank": 2, "perfil": "Cidade Industrial • Demanda forte por ferramentas, celulares e peças"},

    # Brasília (DF) - Nobres e Populares
    "lago sul": {"renda_media": "R$ 28.000 - R$ 60.000+", "classe": "Classe A++", "tier": "nobre", "uf": "DF", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 99, "auto_rank": 1, "perfil": "Maior renda per capita do país • Mansões e produtos de altíssimo luxo"},
    "sudoeste": {"renda_media": "R$ 16.000 - R$ 34.000", "classe": "Classe A++", "tier": "nobre", "uf": "DF", "seguranca": "Muito Alta", "poder_compra": "Extremo", "score": 96, "auto_rank": 2, "perfil": "Setor nobre de alta densidade e alto padrão"},
    "asa sul": {"renda_media": "R$ 15.000 - R$ 32.000", "classe": "Classe A+", "tier": "nobre", "uf": "DF", "seguranca": "Alta", "poder_compra": "Extremo", "score": 94, "auto_rank": 3, "perfil": "Servidores federais e executivos • Alto poder de compra"},
    "asa norte": {"renda_media": "R$ 13.500 - R$ 28.000", "classe": "Classe A", "tier": "nobre", "uf": "DF", "seguranca": "Alta", "poder_compra": "Muito Alto", "score": 92, "auto_rank": 4, "perfil": "Plano Piloto • Compradores qualificados e ágeis"},
    "ceilândia": {"renda_media": "R$ 1.900 - R$ 3.900", "classe": "Classe C/D", "tier": "popular", "uf": "DF", "seguranca": "Média", "poder_compra": "Popular", "score": 97, "auto_rank": 1, "perfil": "Região mais populosa do DF • Negociações populares e liquidez recorde"},
    "taguatinga": {"renda_media": "R$ 3.200 - R$ 6.500", "classe": "Classe C+/B", "tier": "popular", "uf": "DF", "seguranca": "Média/Alta", "poder_compra": "Médio", "score": 95, "auto_rank": 2, "perfil": "Polo comercial do DF • Excelente volume de compradores"},
    "samambaia": {"renda_media": "R$ 1.800 - R$ 3.600", "classe": "Classe D/C", "tier": "popular", "uf": "DF", "seguranca": "Média", "poder_compra": "Popular", "score": 91, "auto_rank": 3, "perfil": "Mercado consumidor amplo • Oportunidades de compras baratas"}
}

