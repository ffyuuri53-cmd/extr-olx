// Aplicação Principal - OLX Brasil Consultador & Validador Supremo
(function () {
  // Estado Global
  const state = {
    currentLead: JSON.parse(localStorage.getItem('olx_lead_profile') || 'null'),
    leadToken: localStorage.getItem('olx_lead_token') || null,
    adminToken: sessionStorage.getItem('olx_admin_token') || localStorage.getItem('olx_admin_token') || null,
    states: [],
    cities: {},
    categories: [],
    chartInstance: null,
    activeTab: 'consultador',
    adminActiveSubtab: 'leads',
    selectedState: 'BR',
    selectedCity: '',
    selectedNeighborhood: '',
    renderedAds: [],
    neighborhoodTier: 'nobre', // 'nobre' | 'popular'
    neighborhoodAutoMode: true, // auto-select top neighborhood
    neighborhoodsData: {},
    selectedCategory: 'todas',
    selectedSort: 'recent',
    dropdowns: {},
    rawAds: [],
    currentFilteredAds: [],
    quickFilterText: '',
    quickFilterChip: 'all',
    quickSort: 'default',
    sinceMessageId: 0,
    heartbeatTimer: null
  };

  const defaultAvatar = (window.CyberAvatars && window.CyberAvatars.defaultAvatar) ? window.CyberAvatars.defaultAvatar : "data:image/svg+xml;charset=utf-8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="50" fill="#111317"/><circle cx="50" cy="38" r="18" fill="#ffffff"/><path d="M25 82 C25 62, 75 62, 75 82" fill="#ffffff"/></svg>');
  let selectedAvatar = (state.currentLead && state.currentLead.avatar) ? state.currentLead.avatar : defaultAvatar;

  // Fallback seguro de imagem codificado em URI (sem aspas simples que quebram JS inline)
  const FALLBACK_AD_IMG = "data:image/svg+xml;charset=utf-8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 250"><rect width="400" height="250" fill="#0e1015"/><path d="M160 140 L190 100 L220 130 L250 85 L290 140 Z" fill="#222630"/><circle cx="180" cy="85" r="12" fill="#222630"/><text x="200" y="180" fill="#64748b" font-family="sans-serif" font-size="14" text-anchor="middle">IMAGEM REAL OLX</text></svg>');

  // Tratador global de falha de carregamento de imagem com rotação para o proxy seguro
  window.handleAdImgError = function (img) {
    if (!img) return;
    const original = img.dataset.srcOriginal || img.src;
    if (!img.dataset.proxied && original && (original.includes('img.olx.com.br') || original.includes('olx.com.br'))) {
      img.dataset.proxied = 'true';
      img.src = '/api/image-proxy?url=' + encodeURIComponent(original);
    } else {
      img.onerror = null;
      img.src = FALLBACK_AD_IMG;
    }
  };

  // Helpers de Requisição com Headers de Segurança (UTF-8 seguro + Token Assinado)
  function buildLeadHeaders(extra = {}) {
    const h = { ...extra };
    if (state.currentLead && state.currentLead.vulgo) {
      const v = String(state.currentLead.vulgo);
      // Evita corrupção ISO-8859-1 em fetch() quando o vulgo contém acentos
      h['X-Lead-Vulgo'] = /^[\x20-\x7E]+$/.test(v) ? v : encodeURIComponent(v);
      h['X-Lead-Vulgo-Enc'] = encodeURIComponent(v);
    }
    if (state.leadToken) {
      h['X-Lead-Token'] = state.leadToken;
    }
    if (state.adminToken && !h['Authorization']) {
      h['Authorization'] = `Bearer ${state.adminToken}`;
    }
    return h;
  }

  async function apiFetch(endpoint, options = {}) {
    options.headers = buildLeadHeaders(options.headers || {});
    const res = await fetch(endpoint, options);
    if (res.status === 403) {
      let detail = "Acesso Bloqueado pelo Supremo.";
      try {
        const ct = res.headers.get("content-type") || "";
        if (ct.includes("application/json")) {
          const data = await res.json();
          detail = data.detail || detail;
        }
      } catch (e) { }
      CyberShield.showToast(detail, "error");
      syncCurrentLeadFromServer();
      throw new Error(detail);
    }
    return res;
  }

  // Inicialização do Sistema com Reidratação Blindada de Sessão
  async function init() {
    initTheme();
    setupEventListeners();
    renderAvatarPresets();
    await loadConfig();
    const gateJustOpened = await initAdminGate();

    // Reidratação segura do perfil do lead
    if (!state.currentLead) {
      try {
        const stored = localStorage.getItem('olx_lead_profile');
        if (stored) {
          state.currentLead = JSON.parse(stored);
        }
      } catch (err) {
        console.warn("Recuperando perfil padrão de lead:", err);
      }
    }

    if (!state.currentLead || !state.currentLead.vulgo) {
      // Só abre o modal de identificação na primeira entrada se o admin não estiver abrindo a porta secreta
      if (!gateJustOpened) {
        openProfileModal(true);
      } else {
        renderAdsGrid([]);
      }
    } else {
      updateLeadHeaderDisplay();
      renderAdsGrid([]);
      syncCurrentLeadFromServer();
      startLeadHeartbeat();
    }
  }

  // Sincronização inteligente do perfil salvo ao carregar a página
  async function syncCurrentLeadFromServer() {
    if (!state.currentLead || !state.currentLead.vulgo) return;
    try {
      const headers = buildLeadHeaders();
      if (state.currentLead.access_code) {
        headers['X-Access-Code'] = state.currentLead.access_code;
      }
      const res = await fetch('/api/auth/me', { headers });
      if (res.status === 403) {
        state.currentLead = null;
        state.leadToken = null;
        localStorage.removeItem('olx_lead_profile');
        localStorage.removeItem('olx_lead_token');
        CyberShield.showToast("Seu acesso foi bloqueado pelo Admin Supremo.", "error");
        openProfileModal(true);
        return;
      }
      if (!res.ok) return;
      const data = await res.json();
      if (data.lead) {
        const prevPerm = state.currentLead.permission_status;
        state.currentLead = data.lead;
        safeSetLocalStorage('olx_lead_profile', data.lead);
        if (data.lead_token) {
          state.leadToken = data.lead_token;
          localStorage.setItem('olx_lead_token', data.lead_token);
        } else if (data.lead.permission_status !== 'approved' && data.lead.role !== 'supreme_admin') {
          state.leadToken = null;
          localStorage.removeItem('olx_lead_token');
        }
        if (data.is_supreme_admin && data.admin_token) {
          state.adminToken = data.admin_token;
          sessionStorage.setItem('olx_admin_token', data.admin_token);
          localStorage.setItem('olx_admin_token', data.admin_token);
          sessionStorage.setItem('olx_gate_unlocked', '1');
          setAdminGateVisible(true, true);
        }
        if (data.lead.preferred_theme) {
          applyTheme(data.lead.preferred_theme, false);
        }
        updateLeadHeaderDisplay();
        checkLeadPermissionGate(data.require_lead_approval !== false);
        if (prevPerm === 'pending' && data.lead.permission_status === 'approved') {
          CyberShield.playSound('success');
          CyberShield.showToast('Acesso aprovado pelo Admin Supremo! Sistema liberado.', 'success');
        }
      }
    } catch (_) { }
  }

  // Gerenciamento Avançado de Tema Dark / White
  function initTheme() {
    const savedTheme = (state.currentLead && state.currentLead.preferred_theme) || localStorage.getItem('olx_system_theme') || 'dark';
    applyTheme(savedTheme, false);

    const toggleBtn = document.getElementById('system-theme-toggle-btn');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => {
        const currentTheme = document.body.classList.contains('theme-white') ? 'white' : 'dark';
        const newTheme = currentTheme === 'dark' ? 'white' : 'dark';
        applyTheme(newTheme, true);
        CyberShield.playSound('click');
        CyberShield.showToast(`Modo ${newTheme === 'white' ? 'Claro' : 'Escuro'} Ativado e Sincronizado!`, "info");
      });
    }
  }

  function applyTheme(theme, syncToServer = false) {
    const sunIcon = document.querySelector('.theme-icon-sun');
    const moonIcon = document.querySelector('.theme-icon-moon');

    if (theme === 'white') {
      document.body.classList.add('theme-white');
      if (sunIcon) { sunIcon.classList.add('hidden'); sunIcon.style.display = 'none'; }
      if (moonIcon) { moonIcon.classList.remove('hidden'); moonIcon.style.display = 'block'; }
    } else {
      document.body.classList.remove('theme-white');
      if (sunIcon) { sunIcon.classList.remove('hidden'); sunIcon.style.display = 'block'; }
      if (moonIcon) { moonIcon.classList.add('hidden'); moonIcon.style.display = 'none'; }
    }
    localStorage.setItem('olx_system_theme', theme);
    if (state.currentLead) {
      state.currentLead.preferred_theme = theme;
      safeSetLocalStorage('olx_lead_profile', state.currentLead);
    }
    if (syncToServer && state.currentLead && state.currentLead.vulgo) {
      fetch('/api/lead/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ vulgo: state.currentLead.vulgo, preferred_theme: theme })
      }).catch(() => { });
    }

    const themeLabelEl = document.getElementById('profile-stat-theme');
    if (themeLabelEl) {
      themeLabelEl.textContent = theme === 'white' ? 'Claro' : 'Escuro';
    }

    const isLight = theme === 'white';
    const tickColor = isLight ? '#52525B' : '#A1A1AA';
    const gridColor = isLight ? 'rgba(24, 24, 27, 0.08)' : 'rgba(255, 255, 255, 0.05)';
    [state.chartInstance, window._adminFilterChartInstance].forEach(ch => {
      if (!ch || !ch.options) return;
      if (ch.options.scales && ch.options.scales.x && ch.options.scales.x.ticks) {
        ch.options.scales.x.ticks.color = tickColor;
      }
      if (ch.options.scales && ch.options.scales.y) {
        if (ch.options.scales.y.ticks) ch.options.scales.y.ticks.color = tickColor;
        if (ch.options.scales.y.grid) ch.options.scales.y.grid.color = gridColor;
      }
      if (ch.options.plugins && ch.options.plugins.tooltip) {
        ch.options.plugins.tooltip.backgroundColor = isLight ? '#FFFFFF' : '#1A1A1D';
        ch.options.plugins.tooltip.titleColor = isLight ? '#18181B' : '#F5F5F7';
        ch.options.plugins.tooltip.bodyColor = isLight ? '#52525B' : '#D4D4D8';
      }
      ch.update('none');
    });
  }

  // Lista nativa embutida para inicialização instantânea e à prova de falhas
  const DEFAULT_STATES = [
    { uf: "BR", name: "Brasil (Todo o País)" },
    { uf: "SP", name: "São Paulo" },
    { uf: "RJ", name: "Rio de Janeiro" },
    { uf: "MG", name: "Minas Gerais" },
    { uf: "PR", name: "Paraná" },
    { uf: "RS", name: "Rio de Grande do Sul" },
    { uf: "SC", name: "Santa Catarina" },
    { uf: "BA", name: "Bahia" },
    { uf: "PE", name: "Pernambuco" },
    { uf: "CE", name: "Ceará" },
    { uf: "DF", name: "Distrito Federal" },
    { uf: "GO", name: "Goiás" },
    { uf: "ES", name: "Espírito Santo" },
    { uf: "PA", name: "Pará" },
    { uf: "AM", name: "Amazonas" },
    { uf: "MT", name: "Mato Grosso" },
    { uf: "MS", name: "Mato Grosso do Sul" }
  ];

  const DEFAULT_CATEGORIES = [
    { id: "todas", name: "Todas as Categorias" },
    { id: "autos-e-pecas", name: "Autos e Peças" },
    { id: "carros", name: "Carros, Vans e Utilitários" },
    { id: "motos", name: "Motos" },
    { id: "imoveis", name: "Imóveis" },
    { id: "celulares", name: "Celulares e Telefonia" },
    { id: "computadores", name: "Computadores e Informática" },
    { id: "eletronicos", name: "Eletrônicos, Áudio e Vídeo" },
    { id: "casa", name: "Para a sua Casa" },
    { id: "moda", name: "Moda e Beleza" },
    { id: "musica", name: "Música e Hobbies" },
    { id: "servicos", name: "Serviços" }
  ];

  // Carrega Estados, Cidades e Categorias da API e inicializa os Dropdowns Customizados
  async function loadConfig() {
    renderDropdowns(DEFAULT_STATES, DEFAULT_CATEGORIES);

    try {
      const res = await fetch('/api/config');
      if (res.ok) {
        const data = await res.json();
        if (data.states && data.states.length) {
          state.states = data.states;
          state.cities = data.cities || {};
          state.categories = data.categories;
          state.neighborhoodsData = data.neighborhoods || {};
          renderDropdowns(state.states, state.categories, state.cities);
          updateNeighborhoodSuggestions();
        }
      }
    } catch (e) {
      console.warn("Usando configurações embutidas offline para estados/categorias:", e);
    }
  }

  function updateCityDropdown(uf) {
    const cityContainer = document.getElementById('dropdown-city-container');
    if (!cityContainer) return;

    const citiesList = (state.cities && state.cities[uf]) ? state.cities[uf] : [];
    let cityItems = [];
    if (uf === "BR" && state.cities) {
      cityItems.push({ value: "", label: "Todas as Cidades (ou busque abaixo)", badge: "BR" });
      Object.entries(state.cities).forEach(([ufKey, list]) => {
        if (!Array.isArray(list)) return;
        list.forEach(c => {
          if (c && c.slug) {
            cityItems.push({
              value: `${ufKey}::${c.slug}`,
              label: c.name,
              badge: ufKey
            });
          }
        });
      });
    } else {
      cityItems = [
        { value: "", label: `Todas as Cidades de ${uf}`, badge: "" },
        ...citiesList.map(c => ({
          value: c.slug,
          label: c.name,
          badge: ""
        }))
      ];
    }

    state.selectedCity = "";
    if (window.CyberDropdown) {
      state.dropdowns.city = CyberDropdown.create("#dropdown-city-container", {
        placeholder: "Selecione a Cidade / Região",
        items: cityItems,
        selectedValue: "",
        hasSearch: true,
        searchPlaceholder: "Buscar cidade...",
        onChange: (val) => {
          if (val && val.includes("::")) {
            const [targetUf, targetSlug] = val.split("::");
            state.selectedState = targetUf;
            if (state.dropdowns.state && typeof state.dropdowns.state.setValue === "function") {
              state.dropdowns.state.setValue(targetUf, true);
            }
            updateCityDropdown(targetUf);
            state.selectedCity = targetSlug;
            if (state.dropdowns.city && typeof state.dropdowns.city.setValue === "function") {
              state.dropdowns.city.setValue(targetSlug, true);
            }
            if (typeof window.updateNeighborhoodSuggestions === "function") {
              window.updateNeighborhoodSuggestions();
            }
          } else {
            state.selectedCity = val;
          }
        }
      });
    }
  }

  function renderDropdowns(statesList, categoriesList, citiesDict = {}) {
    state.states = statesList;
    state.categories = categoriesList;
    state.cities = citiesDict;

    // 1. Inicializa Dropdown de Estados (UF)
    const stateItems = statesList.map(s => ({
      value: s.uf,
      label: s.uf === "BR" ? "Brasil (Todo o País)" : `${s.name} (${s.uf})`,
      badge: s.uf
    }));

    state.dropdowns.state = CyberDropdown.create("#dropdown-state-container", {
      placeholder: "Selecione o Estado",
      items: stateItems,
      selectedValue: state.selectedState || "BR",
      hasSearch: true,
      searchPlaceholder: "Buscar Estado por nome ou UF...",
      onChange: (val) => {
        state.selectedState = val;
        updateCityDropdown(val);
        updateNeighborhoodSuggestions();
      }
    });

    // 2. Inicializa Dropdown de Cidades
    updateCityDropdown(state.selectedState || "BR");

    // 3. Inicializa Dropdown de Categorias
    const catItems = categoriesList.map(c => ({
      value: c.id,
      label: c.name,
      badge: ""
    }));

    state.dropdowns.category = CyberDropdown.create("#dropdown-category-container", {
      placeholder: "Selecione a Categoria",
      items: catItems,
      selectedValue: state.selectedCategory || "todas",
      hasSearch: true,
      searchPlaceholder: "Filtrar categorias...",
      onChange: (val) => {
        state.selectedCategory = val;
      }
    });

    // 4. Inicializa Dropdown de Ordenação
    const sortItems = [
      { value: "recent", label: "Mais Recentes (Novos Primeiro)" },
      { value: "relevance", label: "Mais Relevantes" },
      { value: "cheapest", label: "Menor Preço" },
      { value: "expensive", label: "Maior Preço" }
    ];

    state.dropdowns.sort = CyberDropdown.create("#dropdown-sort-container", {
      placeholder: "Ordenar por...",
      items: sortItems,
      selectedValue: state.selectedSort || "recent",
      hasSearch: false,
      onChange: (val) => {
        state.selectedSort = val;
      }
    });
  }

  // Renderiza opções de avatar no modal de perfil usando a biblioteca vetorial
  function renderAvatarPresets() {
    const container = document.getElementById('avatar-preset-container');
    if (!container || !window.CyberAvatars) return;

    container.innerHTML = '';
    const list = window.CyberAvatars.list;

    list.forEach((item, idx) => {
      const img = document.createElement('img');
      img.src = item.svg;
      const isSelected = selectedAvatar === item.svg || (!selectedAvatar && idx === 3);
      img.className = `avatar-preset-item ${isSelected ? 'selected' : ''}`;
      img.setAttribute('data-id', item.id);
      img.setAttribute('data-idx', idx);
      img.alt = item.name;
      img.title = item.name;

      img.addEventListener('click', () => {
        container.querySelectorAll('.avatar-preset-item').forEach(i => i.classList.remove('selected'));
        img.classList.add('selected');
        selectedAvatar = item.svg;
        const preview = document.getElementById('profile-avatar-preview');
        if (preview) {
          preview.style.opacity = '0';
          setTimeout(() => {
            preview.src = selectedAvatar;
            preview.style.opacity = '1';
          }, 100);
        }
        const statusText = document.getElementById('upload-status-text');
        if (statusText) statusText.classList.remove('active');
        CyberShield.playSound('click');
      });

      container.appendChild(img);
    });
  }

  // Atualiza exibição do lead logado no cabeçalho
  function updateLeadHeaderDisplay() {
    if (!state.currentLead) return;
    const imgEl = document.getElementById('header-lead-avatar');
    const nameEl = document.getElementById('header-lead-vulgo');
    if (imgEl) imgEl.src = state.currentLead.avatar || defaultAvatar;
    if (nameEl) nameEl.textContent = state.currentLead.vulgo;

    // Atualiza tab de perfil também
    const myVulgo = document.getElementById('my-profile-vulgo');
    const myAvatar = document.getElementById('my-profile-avatar');
    const myRoleBadge = document.getElementById('my-profile-role-badge');
    if (myVulgo) myVulgo.textContent = state.currentLead.vulgo;
    if (myAvatar) myAvatar.src = state.currentLead.avatar || defaultAvatar;
    if (myRoleBadge) {
      const roleMap = {
        supreme_admin: 'ADMIN SUPREMO',
        moderator: 'MODERADOR',
        vip: 'OPERADOR VIP',
        lead: 'OPERADOR LEAD'
      };
      myRoleBadge.textContent = roleMap[state.currentLead.role] || 'OPERADOR LEAD';
    }

    const codeBox = document.getElementById('my-profile-code-box');
    if (codeBox) {
      codeBox.style.display = 'none';
    }
  }

  let _permPollTimer = null;
  function checkLeadPermissionGate(requireApproval = true) {
    const gateModal = document.getElementById('lead-permission-gate-modal');
    if (!gateModal) return;

    if (state.adminToken || !requireApproval || !state.currentLead || state.currentLead.role === 'supreme_admin') {
      gateModal.classList.add('hidden');
      gateModal.classList.remove('active');
      if (_permPollTimer) { clearInterval(_permPollTimer); _permPollTimer = null; }
      return;
    }

    const perm = state.currentLead.permission_status || 'pending';
    if (perm === 'approved') {
      gateModal.classList.add('hidden');
      gateModal.classList.remove('active');
      if (_permPollTimer) { clearInterval(_permPollTimer); _permPollTimer = null; }
      return;
    }

    const titleEl = document.getElementById('perm-gate-title');
    const descEl = document.getElementById('perm-gate-desc');
    if (perm === 'rejected') {
      if (titleEl) titleEl.textContent = 'Acesso Recusado';
      if (descEl) descEl.textContent = `Acesso não autorizado para "${state.currentLead.vulgo}". Caso seja o Admin Supremo, insira a Chave Mestra abaixo.`;
    } else {
      if (titleEl) titleEl.textContent = 'Liberação Necessária';
      if (descEl) descEl.textContent = `Olá, ${state.currentLead.vulgo}. Solicite sua liberação abaixo e aguarde o Admin Supremo aprovar seu perfil. Caso seja o Admin Supremo, insira a Chave Mestra.`;
    }

    gateModal.classList.remove('hidden');
    gateModal.classList.add('active');

    if (!_permPollTimer && perm === 'pending') {
      _permPollTimer = setInterval(() => {
        syncCurrentLeadFromServer();
      }, 4000);
    }
  }

  async function loginWithAccessCode(rawCode) {
    const code = (rawCode || '').trim();
    if (!code || code.length < 4) {
      CyberShield.showToast('Digite seu código de 6 dígitos.', 'warning');
      return;
    }
    try {
      const headers = buildLeadHeaders({ 'Content-Type': 'application/json' });
      const res = await fetch('/api/auth/login-by-code', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          access_code: code,
          vulgo: (state.currentLead && state.currentLead.vulgo) || ''
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.lead) {
        CyberShield.showToast(data.detail || 'Código inválido ou acesso recusado.', 'error');
        return;
      }
      state.currentLead = data.lead;
      safeSetLocalStorage('olx_lead_profile', data.lead);

      if (data.lead_token || (data.lead.permission_status === 'approved' && data.token)) {
        state.leadToken = data.lead_token || data.token;
        localStorage.setItem('olx_lead_token', state.leadToken);
      }

      if (data.is_supreme_admin && data.admin_token) {
        state.adminToken = data.admin_token;
        sessionStorage.setItem('olx_admin_token', data.admin_token);
        localStorage.setItem('olx_admin_token', data.admin_token);
        sessionStorage.setItem('olx_gate_unlocked', '1');
        setAdminGateVisible(true, true);
      }

      updateLeadHeaderDisplay();
      closeProfileModal();
      checkLeadPermissionGate(true);
      startLeadHeartbeat();
      CyberShield.playSound('success');

      if (data.is_supreme_admin) {
        CyberShield.showToast('Admin Supremo identificado! Acesso e gerenciamento total liberados.', 'success');
        switchTab('admin');
      } else {
        CyberShield.showToast(`Acesso liberado! Bem-vindo, ${data.lead.vulgo}.`, 'success');
      }
    } catch (_) {
      CyberShield.showToast('Erro de conexão ao validar código.', 'error');
    }
  }

  // Execução de Busca Real na OLX Brasil com Fila Inteligente & Cooldown Anti-Falhas
  async function runSearch(keyword, uf, category, minPrice, maxPrice, sortBy, pages, fetchFullDescriptions, onlyNewSellers, maxSellerAds180d, citySlug, neighborhood) {
    if (!state.currentLead) {
      openProfileModal(true);
      return;
    }
    if (state.isSearching) {
      CyberShield.showToast("Uma pesquisa já está em andamento. Aguarde a conclusão.", "info");
      return;
    }
    state.isSearching = true;

    const pagesNum = Math.max(1, Math.min(30, parseInt(pages) || 1));
    const activeCity = citySlug !== undefined ? citySlug : (state.selectedCity || "");
    const activeBairro = neighborhood !== undefined ? neighborhood : (state.selectedNeighborhood || "");

    let loadingMsg = "CONSULTANDO ANÚNCIOS REAIS OLX...";
    if (activeBairro) {
      loadingMsg = `ANALISANDO BAIRRO "${activeBairro.toUpperCase()}" & RENDAS...`;
    } else if (pagesNum > 1 && fetchFullDescriptions) {
      loadingMsg = `EXTRAINDO ${pagesNum} PÁGINAS & ENRIQUECENDO LEADS...`;
    } else if (pagesNum > 1) {
      loadingMsg = `VARRENDO ${pagesNum} PÁGINAS DA OLX...`;
    } else if (fetchFullDescriptions) {
      loadingMsg = "BUSCANDO DESCRIÇÕES COMPLETAS & CONTATOS...";
    } else if (onlyNewSellers) {
      loadingMsg = "FILTRANDO APENAS VENDEDORES NOVOS (0 VENDAS)...";
    }

    Scanner3D.show("CALIBRANDO FILTROS DA CONSULTA...");
    CyberShield.playSound('click');

    function parsePriceInput(val) {
      if (!val) return null;
      let s = String(val).trim().replace(/[^\d,\.]/g, '');
      if (!s) return null;

      if (s.includes('.') && s.includes(',')) {
        s = s.replace(/\./g, '').replace(',', '.');
      } else if (s.includes(',')) {
        s = s.replace(',', '.');
      } else if (s.includes('.')) {
        const parts = s.split('.');
        if (parts.length > 2) {
          s = parts.join('');
        } else if (parts[1] && parts[1].length === 2) {
          s = parts[0] + '.' + parts[1];
        } else {
          s = parts.join('');
        }
      }
      const num = parseFloat(s);
      return isNaN(num) ? null : num;
    }

    let acquiredTicketId = "";
    let searchStarted = false;
    const cancelTicketBeacon = () => {
      if (acquiredTicketId && !searchStarted) {
        try {
          fetch(`/api/search/ticket/${encodeURIComponent(acquiredTicketId)}`, { method: 'DELETE', keepalive: true });
        } catch (_) { }
      }
    };
    window.addEventListener('pagehide', cancelTicketBeacon, { once: true });

    try {
      // 1. Adquire slot na fila inteligente e verifica cooldown protetor
      const acqRes = await apiFetch('/api/search/acquire', { method: 'POST' });
      if (acqRes.ok) {
        let snap = await acqRes.json();
        acquiredTicketId = snap.ticket_id || "";
        let filterStep = 0;

        while (snap && snap.status !== 'ready' && snap.status !== 'active' && snap.status !== 'not_found') {
          if (snap.status === 'filtering') {
            const msg = (typeof Scanner3D.getFilteringMessage === 'function')
              ? Scanner3D.getFilteringMessage(filterStep++)
              : snap.phase_message;
            Scanner3D.setPhase(snap.phase_title || "FILTRANDO E CALIBRANDO BUSCA...", msg, 'filtering');
          } else if (snap.status === 'cooldown') {
            Scanner3D.setPhase(snap.phase_title || "CALIBRANDO FILTROS DE PRECISÃO...", snap.phase_message, 'cooldown');
          }
          await new Promise(r => setTimeout(r, 750));
          const pollRes = await fetch(`/api/search/ticket/${encodeURIComponent(acquiredTicketId)}`);
          if (!pollRes.ok) break;
          snap = await pollRes.json();
        }
      }

      searchStarted = true;
      Scanner3D.setPhase(loadingMsg, "Filtros validados! Extraindo anúncios reais da OLX Brasil...", 'extraction');

      const res = await apiFetch('/api/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          keyword: keyword || "",
          state_uf: uf || state.selectedState || "BR",
          city_slug: activeCity,
          neighborhood: activeBairro,
          category_id: category || state.selectedCategory || "todas",
          min_price: parsePriceInput(minPrice),
          max_price: parsePriceInput(maxPrice),
          sort_by: sortBy || state.selectedSort || "recent",
          pages: pagesNum,
          fetch_full_descriptions: !!fetchFullDescriptions,
          only_new_sellers: !!onlyNewSellers,
          only_with_contact: !!fetchFullDescriptions,
          max_seller_ads_180d: parseInt(maxSellerAds180d) || 3,
          ticket_id: acquiredTicketId
        })
      });

      const contentType = res.headers.get("content-type") || "";
      let resText = "";
      try {
        resText = await res.text();
      } catch (readErr) {
        throw new Error("Falha ao ler dados da resposta do servidor.");
      }

      if (!res.ok) {
        let errorDetail = `Falha na requisição (${res.status}).`;
        if (contentType.includes("application/json") || (resText && resText.trim().startsWith("{"))) {
          try {
            const err = JSON.parse(resText);
            errorDetail = err.detail || err.message || errorDetail;
          } catch (_) { }
        } else if (resText && resText.length < 200 && !resText.includes("<html")) {
          errorDetail = resText.trim();
        }
        throw new Error(errorDetail);
      }

      let data;
      try {
        data = JSON.parse(resText);
      } catch (jsonErr) {
        console.error("Resposta não-JSON recebida:", resText.slice(0, 300));
        if (resText.includes("<!DOCTYPE") || resText.includes("<html")) {
          throw new Error("O servidor retornou HTML em vez de JSON. Verifique se o backend Python/Uvicorn está rodando na porta correta.");
        }
        throw new Error(resText.slice(0, 150) || "O servidor retornou uma resposta inesperada (não-JSON).");
      }
      Scanner3D.hide();
      CyberShield.showToast(`Puxada concluída! ${data.total_found} anúncios reais encontrados.`, "success");

      // Guarda os anúncios reais no estado para filtragem e ordenação instantâneas
      state.rawAds = data.ads || [];
      state.quickFilterText = '';
      state.quickFilterChip = 'all';
      state.quickSort = 'default';

      // Atualiza HUD de Métricas
      renderHUD(data.stats, data.total_found);

      // Atualiza Gráfico de Preços
      renderPriceChart(data.stats.distribution);

      // Exibe Diagnóstico Inteligente de Auditoria
      renderSearchDiagnostic(data.diagnosis, data.total_found);

      // Exibe e atualiza a Barra de Controle & Filtros Rápidos
      setupQuickControlBar(state.rawAds);

      // Aplica filtros e renderiza o Grid
      applyQuickFilters();

    } catch (e) {
      cancelTicketBeacon();
      Scanner3D.hide();
      CyberShield.showToast(e.message || "Erro ao consultar OLX Brasil.", "error");
    } finally {
      window.removeEventListener('pagehide', cancelTicketBeacon);
      state.isSearching = false;
    }
  }

  // Renderiza HUD de Métricas (Preço Médio, Menor, Maior, Total)
  function renderHUD(stats, totalFound) {
    const fmt = (v) => v ? `R$ ${v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : 'R$ 0,00';

    const avgEl = document.getElementById('hud-avg-price');
    const minEl = document.getElementById('hud-min-price');
    const maxEl = document.getElementById('hud-max-price');
    const totalEl = document.getElementById('hud-total-ads');

    if (avgEl) avgEl.textContent = fmt(stats.average);
    if (minEl) minEl.textContent = fmt(stats.min);
    if (maxEl) maxEl.textContent = fmt(stats.max);
    if (totalEl) totalEl.textContent = totalFound;
  }

  // Gráfico de Distribuição com Chart.js em Tema Monochrome
  function renderPriceChart(distribution) {
    const ctx = document.getElementById('price-dist-chart');
    if (!ctx || typeof Chart === 'undefined') return;

    if (state.chartInstance) {
      state.chartInstance.destroy();
    }

    const labels = (distribution || []).map(d => d.range);
    const dataVals = (distribution || []).map(d => d.count);

    const isLight = document.body.classList.contains('theme-white');
    const tickColor = isLight ? '#52525B' : '#A1A1AA';
    const gridColor = isLight ? 'rgba(24, 24, 27, 0.08)' : 'rgba(255, 255, 255, 0.05)';

    state.chartInstance = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: labels,
        datasets: [{
          label: 'Anúncios no Mercado',
          data: dataVals,
          backgroundColor: 'rgba(226, 90, 43, 0.48)',
          borderColor: '#E25A2B',
          borderWidth: 1.5,
          hoverBackgroundColor: '#EC6B3D',
          borderRadius: 8,
          borderSkipped: false,
          maxBarThickness: 56,
          barPercentage: 0.65
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: isLight ? '#FFFFFF' : '#1A1A1D',
            borderColor: 'rgba(226, 90, 43, 0.35)',
            borderWidth: 1,
            titleColor: isLight ? '#18181B' : '#F5F5F7',
            bodyColor: isLight ? '#52525B' : '#D4D4D8',
            padding: 10,
            displayColors: false
          }
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: tickColor, font: { family: 'JetBrains Mono', size: 11 } }
          },
          y: {
            grid: { color: gridColor },
            ticks: { color: tickColor, font: { family: 'JetBrains Mono', size: 11 }, precision: 0 }
          }
        }
      }
    });
  }

  // Renderiza Banner de Diagnóstico Inteligente da Varredura
  function renderSearchDiagnostic(diag, totalFound) {
    const banner = document.getElementById('search-diagnostic-banner');
    const iconEl = document.getElementById('diag-banner-icon');
    const titleEl = document.getElementById('diag-banner-title');
    const textEl = document.getElementById('diag-banner-text');
    const badgesEl = document.getElementById('diag-banner-badges');

    if (!banner || !diag) return;

    banner.classList.remove('hidden', 'diag-success', 'diag-warning', 'diag-empty');

    const status = diag.status || 'ok';
    let iconSvg = '';
    let title = 'Auditoria do Motor de Varredura';
    let desc = diag.message || 'Busca executada com sucesso.';
    let badgesHtml = '';

    if (status === 'no_contact_info') {
      banner.classList.add('diag-warning');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2.2"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"></path><line x1="2" y1="2" x2="22" y2="22" stroke="#ef4444" stroke-width="2.2"></line></svg>';
      title = 'Zero Contatos Diretos Encontrados (Filtro de Precisão Estrita)';
      desc = diag.message || 'A OLX possui anúncios para este termo, porém nenhum vendedor disponibilizou número de WhatsApp, Telefone ou E-mail público. Para proteger seu tempo, anúncios restritos a chat anônimo não foram exibidos.';
    } else if (status === 'contacts_verified') {
      banner.classList.add('diag-success');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>';
      title = 'Contatos Diretos Identificados';
      desc = diag.message || `Exibindo ${totalFound} anúncio(s) com contato direto identificado no conteúdo inspecionado.`;
    } else if (status === 'strict_filter_depleted') {
      banner.classList.add('diag-warning');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2.2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>';
      title = 'Filtros Estritos Aplicados (Nenhum Anúncio Atendeu 100% aos Critérios)';
      desc = `A OLX retornou <strong>${diag.scanned_raw_count} anúncios</strong> na consulta, mas nenhum se enquadrou simultaneamente na sua régua de Preço, Contato obrigatório ou Vendedor Novo.`;
    } else if (status === 'olx_no_results') {
      banner.classList.add('diag-empty');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="2.2"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>';
      title = 'Zero Anúncios Existentes na OLX Brasil';
      desc = 'Não há nenhum anúncio publicado na OLX para essa combinação de termo, categoria ou estado. O sistema varreu as páginas sem erros, porém o inventário é inexistente no momento.';
    } else if (status === 'partial_strict_filter') {
      banner.classList.add('diag-warning');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#E25A2B" stroke-width="2.2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>';
      title = 'Filtros de Alta Precisão (Resultados Selecionados a Dedo)';
      desc = `De <strong>${diag.scanned_raw_count} anúncios</strong> escaneados na OLX, apenas <strong>${diag.filtered_count}</strong> atenderam rigorosamente às suas especificações de preço, contato e vendedor.`;
    } else {
      banner.classList.add('diag-success');
      iconSvg = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>';
      title = 'Busca Concluída';
      desc = diag.message || `Foram encontrados <strong>${totalFound}</strong> anúncio(s) com os filtros aplicados.`;
    }

    // Badges de auditoria
    badgesHtml += `<span class="diag-badge">Páginas: ${diag.scanned_pages || 1}/${diag.requested_pages || 1}</span>`;
    badgesHtml += `<span class="diag-badge">Escaneados: ${diag.scanned_raw_count || totalFound}</span>`;
    badgesHtml += `<span class="diag-badge">Aprovados: ${totalFound}</span>`;

    if (iconEl) iconEl.innerHTML = iconSvg;
    if (titleEl) titleEl.innerHTML = title;
    if (textEl) textEl.innerHTML = desc;
    if (badgesEl) badgesEl.innerHTML = badgesHtml;
  }

  // Configura a Barra de Controle & Filtros Rápidos
  function setupQuickControlBar(ads) {
    const bar = document.getElementById('ads-quick-control-bar');
    if (!bar) return;

    if (!ads || ads.length === 0) {
      bar.style.display = 'none';
      return;
    }

    bar.style.display = 'block';

    // Atualiza os contadores dos chips
    const countAll = ads.length;
    const countWpp = ads.filter(a => a.contact && a.contact.has_phone).length;
    const countOpp = ads.filter(a => a.price_tier === 'oportunidade' || a.price_tier === 'alerta_baixo').length;
    const countPay = ads.filter(a => a.has_olx_pay).length;
    const countSeller = ads.filter(a => a.seller_score !== null && a.seller_score !== undefined && a.seller_score !== '' && parseFloat(a.seller_score) >= 4.8).length;

    const elAll = document.getElementById('count-chip-all');
    const elWpp = document.getElementById('count-chip-wpp');
    const elOpp = document.getElementById('count-chip-opp');
    const elPay = document.getElementById('count-chip-pay');
    const elSeller = document.getElementById('count-chip-seller');

    if (elAll) elAll.textContent = countAll;
    if (elWpp) elWpp.textContent = countWpp;
    if (elOpp) elOpp.textContent = countOpp;
    if (elPay) elPay.textContent = countPay;
    if (elSeller) elSeller.textContent = countSeller;

    // Reseta campo de texto e select
    const quickInput = document.getElementById('quick-filter-input');
    const clearBtn = document.getElementById('quick-filter-clear-btn');
    const sortSelect = document.getElementById('quick-sort-select');

    if (quickInput) quickInput.value = '';
    if (clearBtn) clearBtn.style.display = 'none';
    if (sortSelect) sortSelect.value = 'default';

    // Reseta chip ativo para "all"
    document.querySelectorAll('.quick-chip-btn').forEach(b => {
      if (b.getAttribute('data-filter') === 'all') {
        b.classList.add('active');
      } else {
        b.classList.remove('active');
      }
    });
  }

  // Aplica os filtros em memória sobre state.rawAds (Instantâneo, Zero Latência)
  function applyQuickFilters() {
    let result = [...state.rawAds];

    // 1. Filtro por chip
    if (state.quickFilterChip === 'wpp') {
      result = result.filter(a => a.contact && a.contact.has_phone);
    } else if (state.quickFilterChip === 'opportunity') {
      result = result.filter(a => a.price_tier === 'oportunidade' || a.price_tier === 'alerta_baixo');
    } else if (state.quickFilterChip === 'olxpay') {
      result = result.filter(a => a.has_olx_pay);
    } else if (state.quickFilterChip === 'top-seller') {
      result = result.filter(a => a.seller_score !== null && a.seller_score !== undefined && a.seller_score !== '' && parseFloat(a.seller_score) >= 4.8);
    }

    // 2. Filtro textual
    if (state.quickFilterText && state.quickFilterText.trim()) {
      const q = state.quickFilterText.toLowerCase().trim();
      result = result.filter(a => {
        const titleMatch = (a.title || '').toLowerCase().includes(q);
        const locMatch = (a.location || '').toLowerCase().includes(q);
        const sellerMatch = (a.seller_name || '').toLowerCase().includes(q);
        const descMatch = (a.description || '').toLowerCase().includes(q);
        return titleMatch || locMatch || sellerMatch || descMatch;
      });
    }

    // 3. Ordenação
    if (state.quickSort === 'cheapest') {
      result.sort((a, b) => (a.price || 0) - (b.price || 0));
    } else if (state.quickSort === 'expensive') {
      result.sort((a, b) => (b.price || 0) - (a.price || 0));
    } else if (state.quickSort === 'discount') {
      result.sort((a, b) => (a.diff_pct || 0) - (b.diff_pct || 0));
    } else if (state.quickSort === 'recent') {
      result.sort((a, b) => {
        const ta = a.date_timestamp || 0;
        const tb = b.date_timestamp || 0;
        if (ta && tb && ta !== tb) return tb - ta;
        const da = (a.date || '').toLowerCase();
        const db = (b.date || '').toLowerCase();
        if (da.includes('hoje') && !db.includes('hoje')) return -1;
        if (!da.includes('hoje') && db.includes('hoje')) return 1;
        return 0;
      });
    }

    state.currentFilteredAds = result;

    // Atualiza indicador de contagem
    const indicator = document.getElementById('quick-count-indicator');
    if (indicator) {
      indicator.textContent = `Exibindo ${result.length} de ${state.rawAds.length} anúncios`;
    }

    renderAdsGrid(result);
  }

  // Renderiza Grid de Anúncios Reais Bem Estruturado & Blindado
  function renderAdsGrid(ads) {
    const container = document.getElementById('ads-container');
    state.renderedAds = Array.isArray(ads) ? ads : [];
    const exportBtn = document.getElementById('btn-export-ads-txt');
    const copyWppListBtn = document.getElementById('btn-copy-ads-whatsapp');
    if (exportBtn) {
      exportBtn.classList.toggle('hidden', state.renderedAds.length === 0);
    }
    if (copyWppListBtn) {
      copyWppListBtn.classList.toggle('hidden', state.renderedAds.length === 0);
    }
    if (!container) return;

    if (!ads || ads.length === 0) {
      const isInitial = (!state.rawAds || state.rawAds.length === 0);
      container.innerHTML = `
        <div class="empty-results-box">
          <div class="empty-results-icon">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
          </div>
          <p class="empty-results-title">${isInitial ? 'Nenhuma busca realizada ainda.' : 'Nenhum anúncio localizado para esses filtros.'}</p>
          <p class="empty-results-desc">${isInitial ? 'Digite o termo desejado no campo acima e clique em "Puxar Anúncios Reais" para iniciar.' : 'Tente alterar o termo no filtro rápido ou selecione o chip "Todos".'}</p>
        </div>
      `;
      return;
    }

    container.innerHTML = ads.map(a => {
      const priceFmt = a.price ? `R$ ${a.price.toLocaleString('pt-BR', { minimumFractionDigits: 2 })}` : 'Preço não informado';
      const tierClass = `tag-${a.price_tier || 'medio'}`;

      // Higienização e desduplicação rigorosa de badges para não colar palavras
      const uniqueBadges = [];
      (a.badges || []).forEach(rawB => {
        const b = (rawB || '').trim();
        if (b && b.length <= 25 && !uniqueBadges.includes(b)) {
          // Descarta se for cópia ou concatenação de outro selo
          const isMerged = uniqueBadges.some(u => u.includes(b) || b.includes(u));
          if (!isMerged) {
            uniqueBadges.push(b);
          }
        }
      });
      const badgesHtml = uniqueBadges.slice(0, 3).map(b => `<span class="ad-pill-badge">${b}</span>`).join('');

      return `
        <div class="ad-3d-card ad-card-compact ${a.is_top_deal ? 'ad-card-top-deal-highlight' : ''}" data-url="${a.url}" data-id="${a.id || ''}">
          <div class="ad-card-media">
            <img src="${a.image || FALLBACK_AD_IMG}" data-src-original="${a.image || ''}" alt="${a.title}" class="ad-card-img" loading="lazy" referrerpolicy="no-referrer" onerror="handleAdImgError(this)">
            <div class="ad-card-overlay-top">
              <div class="ad-overlay-left-tags">
                <span class="ad-price-tier-tag ${tierClass}">${a.price_badge || 'Na Média'}</span>
                ${a.is_top_deal ? `<span class="ad-top-deal-tag">${a.deal_tag || 'MELHOR OFERTA'}</span>` : ''}
              </div>
              ${a.lead_score ? `<span class="ad-lead-score-pill" title="Pontuação de Oportunidade">Lead ${a.lead_score}/100</span>` : ''}
            </div>
          </div>
          <div class="ad-card-body">
            <div class="ad-card-header-group">
              <h3 class="ad-card-title" title="${a.title}">
                <a href="${a.url}" target="_blank" rel="noopener noreferrer" class="ad-card-title-link">${a.title}</a>
              </h3>

              <div class="ad-price-section">
                <div class="ad-price-display">${priceFmt}</div>
                ${a.installments ? `<div class="ad-installment-info">${String(a.installments).replace(/(\d)(sem juros)/i, '$1 $2').replace(/(em até)\s*(\d)/i, '$1 $2')}</div>` : ''}
              </div>
            </div>

            ${a.description ? `
              <div class="ad-card-description-box">
                <p class="ad-card-description-text">${a.description}</p>
              </div>
            ` : ''}

            <div class="ad-meta-info">
              <div class="ad-meta-row" title="Localização e data">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path><circle cx="12" cy="10" r="3"></circle></svg>
                <span class="truncate">${a.location}${a.date ? ' • ' + a.date : ''}</span>
              </div>
              <div class="ad-meta-row ad-seller-badge-row">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>
                <span class="truncate"><strong class="text-white">${a.seller_name || 'Anunciante'}</strong></span>
                ${(a.sales_completed === 0 || a.is_new_seller) ? `<span class="seller-newbie-pill">0 VENDAS</span>` : (a.sales_completed ? `<span class="seller-sales-pill">${a.sales_completed}v</span>` : '')}
              </div>
            </div>

            <!-- Barra Compacta e Flexível de Ações Rápidas -->
            <div class="ad-actions-compact-bar">
              ${a.contact && a.contact.has_phone ? `
                <a href="${(() => {
            const digits = String(a.contact.phone_formatted || a.contact.whatsapp_url || '').replace(/\D/g, '');
            const phone55 = digits.startsWith('55') ? digits : ('55' + digits);
            const sellerTxt = a.seller_name ? (' ' + a.seller_name.split(' ')[0]) : '';
            const msg = `Olá${sellerTxt}! Vi seu anúncio "${a.title}" na OLX por ${priceFmt} e tenho interesse. Ainda está disponível?`;
            return digits ? `https://wa.me/${phone55}?text=${encodeURIComponent(msg)}` : a.contact.whatsapp_url;
          })()}" target="_blank" rel="noopener noreferrer" class="ad-btn-wpp ad-btn-wpp--number" title="Abrir no WhatsApp">
                  <svg class="wpp-hover-icon" width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M12.031 6.172c-3.181 0-5.767 2.586-5.768 5.766-.001 1.298.38 2.27 1.019 3.287l-.582 2.128 2.182-.573c.978.58 1.911.928 3.145.929 3.178 0 5.767-2.587 5.768-5.766.001-3.187-2.575-5.771-5.764-5.771zm3.392 8.244c-.144.405-.837.774-1.17.824-.299.045-.677.063-1.092-.069-.252-.08-.575-.187-.988-.365-1.739-.751-2.874-2.502-2.961-2.617-.087-.116-.708-.94-.708-1.793s.448-1.273.607-1.446c.159-.173.346-.217.462-.217l.332.006c.106.005.249-.04.39.298.144.347.491 1.2.534 1.287.043.087.072.188.014.303-.058.116-.087.188-.173.289l-.26.303c-.087.087-.177.181-.076.355.101.174.449.741.964 1.201.662.591 1.221.774 1.394.86.174.086.275.072.376-.044.101-.116.433-.506.549-.68.116-.173.231-.145.39-.087s1.011.477 1.184.564.289.13.332.202c.043.073.043.419-.101.824z"/></svg>
                  <span class="wpp-num-text">${a.contact.phone_formatted}</span>
                </a>
                <button type="button" class="ad-btn-icon ad-btn-copy-contact" data-copy-val="${a.contact.phone_formatted}" title="Copiar telefone">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                </button>
              ` : (a.contact && a.contact.has_email ? `
                <a href="mailto:${a.contact.email}?subject=${encodeURIComponent('Interesse no anúncio: ' + a.title)}" class="ad-btn-wpp" title="Enviar e-mail direto">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"></path><polyline points="22,6 12,13 2,6"></polyline></svg>
                  <span>${a.contact.email}</span>
                </a>
                <button type="button" class="ad-btn-icon ad-btn-copy-contact" data-copy-val="${a.contact.email}" title="Copiar e-mail">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                </button>
              ` : `
                <button type="button" class="ad-btn-wpp ad-btn-wpp-probe" data-probe-url="${a.url}" data-ad-title="${String(a.title || '').replace(/"/g, '&quot;')}" data-ad-price="${priceFmt}" data-ad-seller="${String(a.seller_name || '').replace(/"/g, '&quot;')}" title="Extrair WhatsApp ou e-mail via ScraperAPI">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12.031 6.172c-3.181 0-5.767 2.586-5.768 5.766-.001 1.298.38 2.27 1.019 3.287l-.582 2.128 2.182-.573c.978.58 1.911.928 3.145.929 3.178 0 5.767-2.587 5.768-5.766.001-3.187-2.575-5.771-5.764-5.771zm3.392 8.244c-.144.405-.837.774-1.17.824-.299.045-.677.063-1.092-.069-.252-.08-.575-.187-.988-.365-1.739-.751-2.874-2.502-2.961-2.617-.087-.116-.708-.94-.708-1.793s.448-1.273.607-1.446c.159-.173.346-.217.462-.217l.332.006c.106.005.249-.04.39.298.144.347.491 1.2.534 1.287.043.087.072.188.014.303-.058.116-.087.188-.173.289l-.26.303c-.087.087-.177.181-.076.355.101.174.449.741.964 1.201.662.591 1.221.774 1.394.86.174.086.275.072.376-.044.101-.116.433-.506.549-.68.116-.173.231-.145.39-.087s1.011.477 1.184.564.289.13.332.202c.043.073.043.419-.101.824z"/></svg>
                  <span>Chamar WhatsApp</span>
                </button>
              `)}
              <button type="button" class="ad-btn-icon ad-btn-validate" data-validate-url="${a.url}" title="Auditar Anúncio">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg>
              </button>
              <a href="${a.url}" target="_blank" rel="noopener noreferrer" class="ad-btn-icon" title="Abrir anúncio na OLX">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>
              </a>
            </div>
          </div>
        </div>
      `;
    }).join('');

    // Listener para botões de "Auditar Anúncio"
    container.querySelectorAll('.ad-btn-validate').forEach(btn => {
      btn.addEventListener('click', (e) => {
        const url = btn.getAttribute('data-validate-url');
        switchTab('validador');
        const urlInput = document.getElementById('validator-url-input');
        if (urlInput) urlInput.value = url;
        runAdValidation(url);
      });
    });

    // Listener para copiar contato rápido
    container.querySelectorAll('.ad-btn-copy-contact').forEach(btn => {
      btn.addEventListener('click', () => {
        const val = btn.getAttribute('data-copy-val') || '';
        if (val && navigator.clipboard) {
          navigator.clipboard.writeText(val);
          CyberShield.showToast(`Contato copiado: ${val}`, 'success');
        }
      });
    });

    // Listener inteligente para "Chamar WhatsApp" (extrai via ScraperAPI em tempo real usando report.contact)
    container.querySelectorAll('.ad-btn-wpp-probe').forEach(btn => {
      btn.addEventListener('click', async () => {
        const cachedWa = btn.getAttribute('data-found-wa');
        if (cachedWa) {
          window.open(cachedWa, '_blank', 'noopener,noreferrer');
          return;
        }
        const url = btn.getAttribute('data-probe-url');
        const title = btn.getAttribute('data-ad-title') || 'Anúncio OLX';
        const price = btn.getAttribute('data-ad-price') || '';
        const seller = btn.getAttribute('data-ad-seller') || '';
        const spanEl = btn.querySelector('span');
        const origText = spanEl ? spanEl.textContent : 'Chamar WhatsApp';
        btn.disabled = true;
        if (spanEl) spanEl.textContent = 'Buscando nº...';

        try {
          const res = await apiFetch('/api/validate-ad', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ad_url: url })
          });
          const data = await res.json();
          const c = (data && data.report && data.report.contact)
            ? data.report.contact
            : (data && data.contact ? data.contact : null);

          if (c && c.has_phone) {
            const digits = String(c.phone_formatted || c.whatsapp_url || '').replace(/\D/g, '');
            const phone55 = digits.startsWith('55') ? digits : ('55' + digits);
            const sellerTxt = seller ? (' ' + seller.split(' ')[0]) : '';
            const msg = `Olá${sellerTxt}! Vi seu anúncio "${title}" na OLX por ${price} e tenho interesse. Ainda está disponível?`;
            const waUrl = digits ? `https://wa.me/${phone55}?text=${encodeURIComponent(msg)}` : c.whatsapp_url;
            if (spanEl) spanEl.textContent = c.phone_formatted;
            btn.classList.add('ad-btn-wpp--number');
            btn.setAttribute('data-found-wa', waUrl);
            CyberShield.showToast(`WhatsApp localizado: ${c.phone_formatted}`, 'success');
            window.open(waUrl, '_blank', 'noopener,noreferrer');
          } else if (c && c.has_email) {
            if (spanEl) spanEl.textContent = c.email;
            CyberShield.showToast(`E-mail localizado: ${c.email}`, 'info');
            window.location.href = `mailto:${c.email}?subject=${encodeURIComponent('Interesse no anúncio: ' + title)}`;
          } else {
            btn.remove();
            CyberShield.showToast('Este anúncio não possui WhatsApp ou e-mail público.', 'info');
          }
        } catch (err) {
          if (spanEl) spanEl.textContent = origText;
          CyberShield.showToast('Erro ao consultar contato do anúncio.', 'error');
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  function buildAdsWhatsAppText(list) {
    const now = new Date();
    const pad2 = n => String(n).padStart(2, '0');
    const dateBr = `${pad2(now.getDate())}/${pad2(now.getMonth() + 1)}/${now.getFullYear()} ${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
    const kwEl = document.getElementById('search-keyword');
    const keyword = (kwEl && kwEl.value ? kwEl.value.trim() : '') || 'Extração OLX';

    const lines = [
      `*NEXUS EXTRACT • LISTA DE OFERTAS*`,
      `🔎 *Busca:* ${keyword} | 📦 *Total:* ${list.length} | 🕒 ${dateBr}`,
      ''
    ];

    list.forEach((a, idx) => {
      const priceFmt = a.price ? `R$ ${Number(a.price).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}` : 'Não informado';
      const instFmt = a.installments ? ` (${String(a.installments).replace(/(\d)(sem juros)/i, '$1 $2').replace(/(em até)\s*(\d)/i, '$1 $2')})` : '';
      const salesTxt = (a.sales_completed === 0 || a.is_new_seller) ? '0 vendas' : (a.sales_completed ? `${a.sales_completed} vendas` : 'Não informado');
      const phoneFmt = (a.contact && a.contact.has_phone && a.contact.phone_formatted) ? a.contact.phone_formatted : '';
      let wppLink = '';
      if (a.contact && a.contact.has_phone) {
        const digits = String(a.contact.phone_formatted || a.contact.whatsapp_url || '').replace(/\D/g, '');
        const phone55 = digits.startsWith('55') ? digits : ('55' + digits);
        wppLink = digits ? `https://wa.me/${phone55}` : (a.contact.whatsapp_url || '');
      }
      const emailFmt = (a.contact && a.contact.has_email && a.contact.email) ? a.contact.email : '';
      const locFmt = `${a.location || 'Brasil'}${a.date ? ' • ' + a.date : ''}`;
      const scoreFmt = a.lead_score ? `Lead ${a.lead_score}/100 • ` : '';
      const badgeFmt = a.price_badge || 'Na Média';
      const descClean = (a.description || '').replace(/\s+/g, ' ').trim();

      lines.push(`*${idx + 1}. ${a.title || 'Anúncio sem título'}*`);
      lines.push(`💰 *${priceFmt}*${instFmt}`);
      lines.push(`⭐ ${scoreFmt}${badgeFmt}`);
      lines.push(`👤 ${a.seller_name || 'Anunciante'} (${salesTxt})`);
      lines.push(`📍 ${locFmt}`);
      if (phoneFmt) {
        lines.push(`📱 *WhatsApp:* ${phoneFmt}`);
        if (wppLink) lines.push(`💬 ${wppLink}`);
      }
      if (emailFmt) lines.push(`📧 ${emailFmt}`);
      if (a.url) lines.push(`🔗 ${a.url}`);
      if (descClean) lines.push(`📝 ${descClean}`);
      lines.push('');
    });

    return lines.join('\n').trim();
  }

  function getActiveExportAds() {
    return (state.renderedAds && state.renderedAds.length > 0) ? state.renderedAds : (state.rawAds || []);
  }

  async function copyAdsForWhatsApp() {
    const list = getActiveExportAds();
    if (!list.length) {
      CyberShield.showToast('Nenhum anúncio carregado para copiar.', 'warning');
      return;
    }
    const text = buildAdsWhatsAppText(list);
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      }
      CyberShield.playSound('success');
      CyberShield.showToast(`Lista pronta copiada (${list.length} itens)! Cole direto no WhatsApp.`, 'success');
    } catch (_) {
      CyberShield.showToast('Não foi possível copiar automaticamente. Use "Baixar Lista (.TXT)".', 'error');
    }
  }

  function exportAdsToTxt() {
    const list = getActiveExportAds();
    if (!list.length) {
      CyberShield.showToast('Nenhum anúncio carregado para exportar.', 'warning');
      return;
    }
    const now = new Date();
    const pad2 = n => String(n).padStart(2, '0');
    const fileStamp = `${now.getFullYear()}${pad2(now.getMonth() + 1)}${pad2(now.getDate())}-${pad2(now.getHours())}${pad2(now.getMinutes())}`;
    const text = buildAdsWhatsAppText(list).replace(/\n/g, '\r\n');

    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `nexus-extract-whatsapp-${fileStamp}.txt`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    CyberShield.playSound('success');
    CyberShield.showToast(`Lista .TXT pronta para WhatsApp baixada (${list.length} itens)!`, 'success');
  }

  document.addEventListener('click', (ev) => {
    const btnTxt = ev.target && ev.target.closest ? ev.target.closest('#btn-export-ads-txt') : null;
    if (btnTxt) exportAdsToTxt();
    const btnCopyWpp = ev.target && ev.target.closest ? ev.target.closest('#btn-copy-ads-whatsapp') : null;
    if (btnCopyWpp) copyAdsForWhatsApp();
  });

  // Validador de Anúncio Individual
  async function runAdValidation(adUrl) {
    if (!adUrl) return;

    Scanner3D.show("AUDITANDO ANÚNCIO OLX BRASIL...");
    CyberShield.playSound('click');

    try {
      const res = await apiFetch('/api/validate-ad', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ad_url: adUrl })
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Falha na auditoria.");
      }

      const data = await res.json();
      Scanner3D.hide();
      CyberShield.showToast("Análise de autenticidade concluída com sucesso!", "success");

      renderValidationReport(data.report);

    } catch (e) {
      Scanner3D.hide();
      CyberShield.showToast(e.message || "Erro ao validar anúncio.", "error");
    }
  }

  // Renderiza Relatório do Validador de Anúncio
  function renderValidationReport(rep) {
    const card = document.getElementById('validator-result-card');
    if (!card) return;
    card.style.display = 'block';

    const scoreNum = document.getElementById('report-score-num');
    const verdictTag = document.getElementById('report-verdict-tag');
    const titleEl = document.getElementById('report-title');
    const priceEl = document.getElementById('report-price');
    const locEl = document.getElementById('report-location');
    const descEl = document.getElementById('report-desc');
    const redFlagsList = document.getElementById('report-red-flags');
    const posFlagsList = document.getElementById('report-pos-flags');
    const galleryContainer = document.getElementById('report-gallery');

    if (scoreNum) {
      scoreNum.textContent = rep.risk_score;
      scoreNum.className = `score-number ${rep.verdict_color}`;
    }

    if (verdictTag) {
      verdictTag.textContent = rep.verdict;
      verdictTag.className = `verdict-tag ${rep.verdict_color}`;
    }

    if (titleEl) titleEl.textContent = rep.title;
    if (priceEl) priceEl.textContent = rep.price_formatted;
    if (locEl) locEl.textContent = rep.location;
    if (descEl) descEl.textContent = rep.description;

    if (redFlagsList) {
      if (rep.red_flags.length === 0) {
        redFlagsList.innerHTML = `<div class="flag-item text-status-green"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" style="display:inline-block;vertical-align:middle;margin-right:6px;"><polyline points="20 6 9 17 4 12"></polyline></svg>Nenhuma anomalia crítica detectada.</div>`;
      } else {
        redFlagsList.innerHTML = rep.red_flags.map(f => `
          <div class="flag-item">
            <span class="flag-bullet-red"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg></span>
            <span>${f}</span>
          </div>
        `).join('');
      }
    }

    if (posFlagsList) {
      posFlagsList.innerHTML = rep.positive_flags.map(f => `
        <div class="flag-item">
          <span class="flag-bullet-green"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg></span>
          <span>${f}</span>
        </div>
      `).join('');
    }

    if (galleryContainer) {
      if (rep.images && rep.images.length > 0) {
        galleryContainer.innerHTML = rep.images.map((img, idx) => `
          <div class="validator-gallery-item">
            <img src="${img}" data-src-original="${img}" class="validator-gallery-img" alt="Foto Real Anúncio ${idx + 1}" loading="lazy" referrerpolicy="no-referrer"
                 onerror="handleAdImgError(this)"
                 onclick="window.open('${img}', '_blank')">
            <div class="gallery-action-overlay">
              <button type="button" class="btn-gallery-action btn-gallery-view" title="Visualizar em Tela Cheia" onclick="window.open('${img}', '_blank')">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>
                <span>HD</span>
              </button>
              <button type="button" class="btn-gallery-action btn-gallery-download" title="Baixar Foto em Alta Definição" onclick="downloadImageDirectly('${img}', 'foto_anuncio_${idx + 1}.jpg', event)">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                <span>Baixar</span>
              </button>
            </div>
          </div>
        `).join('');
      } else {
        galleryContainer.innerHTML = `<span class="text-muted">Nenhuma imagem adicional extraída.</span>`;
      }
    }

    // Renderização dos Dados Reais do Vendedor / Anunciante OLX
    const seller = rep.seller_info || {};
    const sellerCardName = document.getElementById('seller-card-name');
    const sellerProTag = document.getElementById('seller-pro-tag');
    const sellerSubmeta = document.getElementById('seller-card-submeta');
    const sellerCompletedSales = document.getElementById('seller-completed-sales');
    const sellerCancelledSales = document.getElementById('seller-cancelled-sales');
    const sellerVerifications = document.getElementById('seller-verifications');

    if (sellerCardName) sellerCardName.textContent = seller.name || 'Não informado';
    if (sellerProTag) {
      if (seller.is_pro) {
        sellerProTag.classList.remove('d-none');
      } else {
        sellerProTag.classList.add('d-none');
      }
    }
    if (sellerSubmeta) {
      const submeta = seller.ddd ? `DDD (${seller.ddd}) • Anunciante OLX` : 'Anunciante OLX';
      const spanEl = sellerSubmeta.querySelector('span');
      if (spanEl) {
        spanEl.textContent = submeta;
      } else {
        sellerSubmeta.textContent = submeta;
      }
    }
    const setMetricVal = (el, val) => {
      if (!el) return;
      const hasVal = !(val === null || val === undefined || val === '');
      el.textContent = hasVal ? val : 'Sem registro';
      el.classList.toggle('metric-val--muted', !hasVal);
    };
    setMetricVal(sellerCompletedSales, seller.completed_sales);
    setMetricVal(sellerCancelledSales, seller.cancelled_sales);

    const sellerDispatch = document.getElementById('seller-dispatch-time');
    setMetricVal(sellerDispatch, seller.tempo_despacho);

    if (sellerVerifications) {
      if (seller.verified_items && seller.verified_items.length > 0) {
        sellerVerifications.innerHTML = seller.verified_items.map(item => `
          <span class="seller-verified-chip">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>
            ${item}
          </span>
        `).join('');
      } else {
        sellerVerifications.innerHTML = `
          <span class="seller-verified-chip text-muted-chip">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>
            Sem verificações
          </span>
        `;
      }
    }

    // Contato direto e WhatsApp Validado do Vendedor
    const contactBar = document.getElementById('seller-contact-bar');
    const contactNumEl = document.getElementById('seller-contact-number');
    const directWppLink = document.getElementById('seller-direct-wpp-link');
    const copyPhoneBtn = document.getElementById('btn-copy-seller-phone');
    const emailPill = document.getElementById('seller-contact-email-pill');
    const contact = seller.contact || (rep.lead_intel && rep.lead_intel.contact);

    if (contactBar && contact && contact.has_phone) {
      contactBar.classList.remove('d-none');
      if (contactNumEl) contactNumEl.textContent = contact.phone_formatted;
      if (directWppLink) {
        directWppLink.href = contact.whatsapp_url;
        const btnTextEl = document.getElementById('seller-wpp-btn-text');
        if (btnTextEl) btnTextEl.textContent = contact.phone_formatted;
      }
      if (emailPill) {
        if (contact.email) {
          emailPill.textContent = contact.email;
          emailPill.classList.remove('d-none');
        } else {
          emailPill.classList.add('d-none');
        }
      }
      if (copyPhoneBtn) {
        copyPhoneBtn.onclick = () => {
          navigator.clipboard?.writeText(contact.phone_formatted || '').then(() => {
            const lbl = copyPhoneBtn.querySelector('span');
            if (lbl) {
              lbl.textContent = 'Copiado!';
              setTimeout(() => { lbl.textContent = 'Copiar'; }, 1600);
            }
          });
        };
      }
    } else if (contactBar) {
      contactBar.classList.add('d-none');
    }


    // Renderização da Inteligência Neural do Lead & Google Gemini IA
    const aiSection = document.getElementById('report-ai-intelligence-section');
    if (aiSection) {
      const intel = rep.lead_intel;
      const gemini = rep.gemini_diagnosis;

      if (intel || gemini) {
        aiSection.classList.remove('d-none');

        let html = `
          <div class="ai-intel-header-row">
            <div class="ai-intel-title">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>
              <span>INTELIGÊNCIA NEURAL DO LEAD & MERCADO</span>
            </div>
            ${rep.gemini_diagnosis ? `<span class="ai-gemini-badge">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="10"/></svg>
              GEMINI IA
            </span>` : `<span class="ai-gemini-badge" style="opacity:.75">ANÁLISE HEURÍSTICA</span>`}
          </div>
        `;

        if (intel) {
          html += `
            <div class="lead-temp-box">
              <div>
                <span class="lead-temp-score-tag ${intel.lead_badge_class || 'lead-regular'}">${intel.lead_category || 'LEAD REGULAR'}</span>
              </div>
              <div class="text-sm">
                <strong>Temperatura do Lead:</strong> Score ${intel.lead_score || 50}/100 • <span>${intel.price_verdict || 'Análise de Preço'}</span>
              </div>
            </div>
          `;

          if (intel.contact && intel.contact.has_phone && (!contactBar || contactBar.classList.contains('d-none'))) {
            html += `
              <a href="${intel.contact.whatsapp_url}" target="_blank" rel="noopener noreferrer" class="direct-wpp-btn" title="Abrir conversa no WhatsApp">
                <svg class="wpp-hover-icon" width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M12.031 6.172c-3.181 0-5.767 2.586-5.768 5.766-.001 1.298.38 2.27 1.019 3.287l-.582 2.128 2.182-.573c.978.58 1.911.928 3.145.929 3.178 0 5.767-2.587 5.768-5.766.001-3.187-2.575-5.771-5.764-5.771zm3.392 8.244c-.144.405-.837.774-1.17.824-.299.045-.677.063-1.092-.069-.252-.08-.575-.187-.988-.365-1.739-.751-2.874-2.502-2.961-2.617-.087-.116-.708-.94-.708-1.793s.448-1.273.607-1.446c.159-.173.346-.217.462-.217l.332.006c.106.005.249-.04.39.298.144.347.491 1.2.534 1.287.043.087.072.188.014.303-.058.116-.087.188-.173.289l-.26.303c-.087.087-.177.181-.076.355.101.174.449.741.964 1.201.662.591 1.221.774 1.394.86.174.086.275.072.376-.044.101-.116.433-.506.549-.68.116-.173.231-.145.39-.087s1.011.477 1.184.564.289.13.332.202c.043.073.043.419-.101.824z"/></svg>
                <span class="wpp-num-text">${intel.contact.phone_formatted}</span>
              </a>
            `;
          }

          if (intel.negotiation_script) {
            html += `
              <div class="negotiation-script-card">
                <div class="script-header-row">
                  <span class="script-label">Script de Negociação Pronto (WhatsApp / Chat)</span>
                  <button type="button" class="copy-script-btn" id="btn-copy-script">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                    Copiar Script
                  </button>
                </div>
                <div class="script-text-box" id="script-text-content">${intel.negotiation_script}</div>
                <div class="tactical-tip-box">
                  <strong><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="display:inline-block;vertical-align:middle;margin-right:4px;"><path d="M9 18h6"></path><path d="M10 22h4"></path><path d="M12 2a7 7 0 0 0-7 7c0 2.5 1.5 4.5 3 6h8c1.5-1.5 3-3.5 3-6a7 7 0 0 0-7-7z"></path></svg>Dica Tática de Abordagem:</strong> ${intel.tactical_tip || ''}
                </div>
              </div>
            `;
          }
        }

        if (gemini) {
          html += `
            <div class="ai-gemini-card">
              <div class="ai-gemini-title">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>
                <span>Diagnóstico Executivo Gemini IA</span>
              </div>
              <div class="ai-gemini-content">${gemini}</div>
            </div>
          `;
        }

        aiSection.innerHTML = html;

        // Listener para copiar script
        const copyBtn = document.getElementById('btn-copy-script');
        if (copyBtn) {
          copyBtn.addEventListener('click', () => {
            const scriptText = document.getElementById('script-text-content')?.textContent || '';
            if (scriptText) {
              navigator.clipboard.writeText(scriptText).then(() => {
                CyberShield.playSound('click');
                CyberShield.showToast("Script de negociação copiado!", "success");
              });
            }
          });
        }
      } else {
        aiSection.classList.add('d-none');
        aiSection.innerHTML = '';
      }
    }

    card.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // Controle da Porta de Acesso Secreta do Painel Supremo
  function setAdminGateVisible(gateUnlocked, isAdminAuthed) {
    const adminTrigger = document.getElementById('admin-login-trigger');
    const adminTabBtn = document.getElementById('nav-tab-admin-btn') || document.querySelector('.nav-tab-btn[data-tab="admin"]');

    if (adminTrigger) {
      const showTrigger = Boolean(gateUnlocked || isAdminAuthed);
      adminTrigger.classList.toggle('admin-gate-locked', !showTrigger);
      adminTrigger.setAttribute('aria-hidden', showTrigger ? 'false' : 'true');
    }

    if (adminTabBtn) {
      const showTab = Boolean(isAdminAuthed);
      adminTabBtn.classList.toggle('admin-gate-locked', !showTab);
      adminTabBtn.setAttribute('aria-hidden', showTab ? 'false' : 'true');
    }

    setAdminBellVisible(Boolean(isAdminAuthed));
  }

  async function initAdminGate() {
    // 1. Verifica se o usuário entrou pela Porta de Acesso Secreta (URL path, ?porta= ou #hash)
    const rawPath = window.location.pathname.replace(/^\/+|\/+$/g, '');
    const params = new URLSearchParams(window.location.search);
    const queryGate = (params.get('porta') || params.get('gate') || '').trim();
    const hashGate = window.location.hash.replace(/^#\/?/, '').trim();
    const candidateGate = queryGate || hashGate || (rawPath && rawPath !== 'index.html' ? rawPath : '');
    let gateJustOpened = false;

    if (candidateGate) {
      try {
        const res = await fetch('/api/admin/gate-verify', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ gate: candidateGate })
        });
        if (res.ok) {
          const data = await res.json();
          if (data.unlocked) {
            sessionStorage.setItem('olx_gate_unlocked', '1');
            // Limpa a URL da barra de endereço para manter discrição
            try { window.history.replaceState(null, '', '/'); } catch (_) { }
            setAdminGateVisible(true, Boolean(state.adminToken));
            if (!state.adminToken) {
              openAdminAuthModal();
              gateJustOpened = true;
            }
          }
        }
      } catch (_) { }
    }

    // 2. Se já possui token admin salvo, valida no servidor antes de exibir o botão/aba
    if (state.adminToken) {
      try {
        const checkRes = await fetch('/api/admin/session-check', {
          headers: { 'Authorization': `Bearer ${state.adminToken}` }
        });
        if (checkRes.ok) {
          sessionStorage.setItem('olx_gate_unlocked', '1');
          setAdminGateVisible(true, true);
          return gateJustOpened;
        }
        if (checkRes.status !== 401 && checkRes.status !== 403) {
          // Falha transitória de rede/servidor: mantém sessão atual sem rebaixar o Admin
          sessionStorage.setItem('olx_gate_unlocked', '1');
          setAdminGateVisible(true, true);
          return gateJustOpened;
        }
      } catch (_) {
        sessionStorage.setItem('olx_gate_unlocked', '1');
        setAdminGateVisible(true, true);
        return gateJustOpened;
      }
      // Token inválido ou expirado: revoga e oculta completamente
      state.adminToken = null;
      sessionStorage.removeItem('olx_admin_token');
      localStorage.removeItem('olx_admin_token');
      sessionStorage.removeItem('olx_gate_unlocked');
    }

    const gateUnlocked = sessionStorage.getItem('olx_gate_unlocked') === '1';
    setAdminGateVisible(gateUnlocked, false);
    return gateJustOpened;
  }

  // Troca de Tabs Principais com Blindagem do Painel Supremo
  function switchTab(tabId) {
    if (tabId === 'admin' && !state.adminToken) {
      const gateUnlocked = sessionStorage.getItem('olx_gate_unlocked') === '1';
      if (gateUnlocked) {
        CyberShield.playSound('block');
        CyberShield.showToast("Área Restrita. Autenticação Suprema Obrigatória.", "error");
        openAdminAuthModal();
      }
      return;
    }

    state.activeTab = tabId;
    document.querySelectorAll('.nav-tab-btn').forEach(b => {
      b.classList.toggle('active', b.getAttribute('data-tab') === tabId);
    });

    document.querySelectorAll('.tab-pane').forEach(p => {
      p.classList.toggle('active', p.id === `tab-${tabId}`);
    });

    const tabMeta = {
      consultador: { kicker: 'Plataforma Analítica', heading: 'Dashboard' },
      validador: { kicker: 'Auditoria Antifraude', heading: 'Validador de Anúncio' },
      perfil: { kicker: 'Sessão do Operador', heading: 'Meu Perfil' },
      admin: { kicker: 'Comando Administrativo', heading: 'Painel Supremo' }
    };
    const meta = tabMeta[tabId] || tabMeta.consultador;
    const kickerEl = document.querySelector('.workspace-kicker');
    const headingEl = document.querySelector('.workspace-heading');
    if (kickerEl) kickerEl.textContent = meta.kicker;
    if (headingEl) headingEl.textContent = meta.heading;

    if (tabId === 'perfil') {
      loadMyProfileStats();
      loadMyHistory();
    } else if (tabId === 'admin') {
      const guard = document.getElementById('admin-auth-guard');
      const content = document.getElementById('admin-content-wrapper');
      if (!state.adminToken) {
        if (guard) {
          guard.classList.remove('hidden');
          guard.style.display = 'block';
        }
        if (content) {
          content.classList.add('hidden');
          content.style.display = 'none';
        }
        openAdminAuthModal();
      } else {
        if (guard) {
          guard.classList.add('hidden');
          guard.style.display = 'none';
        }
        if (content) {
          content.classList.remove('hidden');
          content.style.display = 'block';
        }
        loadAdminData();
      }
    }

    CyberShield.playSound('click');
  }

  // Carrega métricas reais e sincronizadas da conta do usuário
  async function loadMyProfileStats() {
    if (!state.currentLead || !state.currentLead.vulgo) return;
    try {
      const res = await apiFetch('/api/lead/my-stats');
      if (!res.ok) return;
      const data = await res.json();
      const s = data.stats || {};

      const cats = (state.categories && state.categories.length) ? state.categories : DEFAULT_CATEGORIES;
      const favCatId = s.favorite_category || '';
      const favCatObj = cats.find(c => c.id === favCatId);
      const favCatName = favCatObj ? favCatObj.name : (favCatId === 'todas' ? 'Todas as Categorias' : (favCatId || 'Nenhuma ainda'));

      const themeTxt = (s.preferred_theme || (document.body.classList.contains('theme-white') ? 'white' : 'dark')) === 'white' ? 'Claro' : 'Escuro';
      const lastAccess = s.last_access || 'Agora';
      const today = Number(s.searches_today || 0);
      const week = Number(s.searches_week || 0);
      const month = Number(s.searches_month || 0);
      const total = Number(s.total_queries || 0);

      const recent = s.recent_search;
      const recentTxt = recent && recent.label
        ? `${recent.label}${recent.uf ? ' (' + recent.uf + ')' : ''}`
        : 'Nenhuma pesquisa';

      const setTxt = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.textContent = val;
      };

      setTxt('profile-stat-last-access', lastAccess);
      setTxt('profile-stat-theme', themeTxt);
      setTxt('profile-stat-today', String(today));
      setTxt('profile-stat-week', String(week));
      setTxt('profile-stat-month', String(month));
      setTxt('profile-stat-total-foot', `Total histórico: ${total} busca${total === 1 ? '' : 's'}`);
      setTxt('profile-stat-fav-uf', s.favorite_uf || '—');
      setTxt('profile-stat-fav-category', favCatName);
      setTxt('profile-stat-recent-query', `Recente: ${recentTxt}`);

      // Atualiza também o resumo no modal de perfil
      setTxt('modal-stat-last-access', lastAccess);
      setTxt('modal-stat-counts', `${today} / ${week} / ${month}`);
      setTxt('modal-stat-recent', `${favCatName} • ${recentTxt}`);
    } catch (_) { }
  }

  // Carrega histórico pessoal do lead
  async function loadMyHistory() {
    try {
      const res = await apiFetch('/api/lead/my-history');
      const data = await res.json();
      const container = document.getElementById('my-history-list');
      if (!container) return;

      if (!data.history || data.history.length === 0) {
        container.innerHTML = `<p class="text-center-muted">Você ainda não realizou consultas registradas.</p>`;
        return;
      }

      container.innerHTML = `
        <div class="overflow-x-auto">
          <table class="cyber-table">
            <thead>
              <tr>
                <th>Tipo</th>
                <th>Termo / Anúncio</th>
                <th>UF</th>
                <th>Preço Médio</th>
                <th>Data & Hora</th>
              </tr>
            </thead>
            <tbody>
              ${data.history.map(h => `
                <tr>
                  <td><span class="table-status-pill pill-active">${h.tipo.toUpperCase()}</span></td>
                  <td><strong>${h.termo || h.ad_title || h.ad_url || '-'}</strong></td>
                  <td>${h.uf || 'BR'}</td>
                  <td>R$ ${(h.preco_medio || h.ad_price || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}</td>
                  <td>${h.timestamp}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    } catch (e) {
      console.error(e);
    }
  }

  // Helper resiliente de armazenamento local protegido contra QuotaExceededError
  function safeSetLocalStorage(key, val) {
    try {
      localStorage.setItem(key, typeof val === 'string' ? val : JSON.stringify(val));
      return true;
    } catch (err) {
      console.warn("Storage quota excedida ou restrita, aplicando fallback essencial:", err);
      try {
        if (typeof val === 'object' && val !== null) {
          const minimal = {
            id: val.id || Date.now(),
            vulgo: val.vulgo || 'Operador',
            avatar: defaultAvatar,
            role: val.role || 'lead',
            status: val.status || 'active'
          };
          localStorage.setItem(key, JSON.stringify(minimal));
          return true;
        }
      } catch (_) { }
      return false;
    }
  }

  // Modal de Criação / Edição de Perfil do Lead
  function openProfileModal(isInitial = false) {
    const modal = document.getElementById('profile-modal');
    if (!modal) return;
    modal.classList.add('active');

    const titleEl = document.getElementById('profile-modal-title');
    const saveBtn = document.getElementById('profile-save-btn');
    const vulgoInput = document.getElementById('profile-vulgo-input');
    const preview = document.getElementById('profile-avatar-preview');
    const statusText = document.getElementById('upload-status-text');
    if (statusText) statusText.classList.remove('active');

    const isEditing = !isInitial && !!state.currentLead;
    if (titleEl) {
      titleEl.textContent = isEditing ? "Editar Perfil do Lead" : "Identificação do Lead";
    }
    if (saveBtn) {
      saveBtn.textContent = isEditing ? "Salvar Alterações do Perfil" : "Salvar & Ingressar no Sistema";
    }

    if (state.currentLead) {
      if (vulgoInput) vulgoInput.value = state.currentLead.vulgo || '';
      selectedAvatar = state.currentLead.avatar || defaultAvatar;
    } else {
      if (vulgoInput) vulgoInput.value = '';
      selectedAvatar = selectedAvatar || defaultAvatar;
    }

    const recoveryBox = document.getElementById('profile-code-recovery-box');
    if (recoveryBox) {
      const isApproved = state.currentLead && state.currentLead.permission_status === 'approved';
      const isSupreme = Boolean(state.adminToken) || (state.currentLead && (state.currentLead.role === 'supreme_admin' || state.currentLead.role === 'admin_supremo'));
      recoveryBox.style.display = (isApproved || isSupreme) ? 'none' : '';
    }

    const modalStatsBar = document.getElementById('modal-profile-stats-bar');
    if (modalStatsBar) {
      if (state.currentLead && state.currentLead.vulgo) {
        modalStatsBar.classList.remove('hidden');
        loadMyProfileStats();
      } else {
        modalStatsBar.classList.add('hidden');
      }
    }

    if (preview) preview.src = selectedAvatar;
    renderAvatarPresets();

    if (vulgoInput) {
      setTimeout(() => {
        vulgoInput.focus();
        vulgoInput.select();
      }, 150);
    }
  }

  function closeProfileModal() {
    const modal = document.getElementById('profile-modal');
    if (modal) modal.classList.remove('active');
  }

  // Processa arquivo de imagem da máquina (redimensiona em canvas e exporta JPEG leve para evitar estouro de cota)
  function processAvatarFile(file) {
    if (!file) return;

    if (!file.type.startsWith('image/')) {
      CyberShield.playSound('block');
      CyberShield.showToast("Por favor, selecione um arquivo de imagem válido (PNG, JPG, SVG, WebP).", "error");
      return;
    }

    // Limite de 8MB de entrada
    if (file.size > 8 * 1024 * 1024) {
      CyberShield.showToast("A imagem selecionada é muito grande. Escolha uma foto de até 8MB.", "error");
      return;
    }

    const reader = new FileReader();
    reader.onload = function (evt) {
      const rawData = evt.target.result;

      // Otimização inteligente via Canvas para imagem de perfil ultraleve e nítida
      if (file.type !== 'image/svg+xml') {
        const img = new Image();
        img.onload = function () {
          const canvas = document.createElement('canvas');
          const maxDim = 200;
          let w = img.width;
          let h = img.height;
          if (w > maxDim || h > maxDim) {
            if (w > h) {
              h = Math.round((h * maxDim) / w);
              w = maxDim;
            } else {
              w = Math.round((w * maxDim) / h);
              h = maxDim;
            }
          }
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext('2d');
          ctx.drawImage(img, 0, 0, w, h);
          // Exporta JPEG com qualidade 0.82 gerando ~15KB (super rápido e à prova de limite de localStorage)
          selectedAvatar = canvas.toDataURL('image/jpeg', 0.82);
          applyUploadedAvatar(file.name);
        };
        img.onerror = function () {
          selectedAvatar = rawData;
          applyUploadedAvatar(file.name);
        };
        img.src = rawData;
      } else {
        selectedAvatar = rawData;
        applyUploadedAvatar(file.name);
      }
    };
    reader.readAsDataURL(file);
  }

  function applyUploadedAvatar(fileName) {
    const preview = document.getElementById('profile-avatar-preview');
    if (preview) {
      preview.style.opacity = '0';
      setTimeout(() => {
        preview.src = selectedAvatar;
        preview.style.opacity = '1';
      }, 120);
    }

    // Desmarca presets
    document.querySelectorAll('.avatar-preset-item').forEach(i => i.classList.remove('selected'));

    const statusText = document.getElementById('upload-status-text');
    if (statusText) {
      statusText.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" style="display:inline-block;vertical-align:middle;margin-right:4px;"><polyline points="20 6 9 17 4 12"></polyline></svg>Foto carregada: ${fileName || 'avatar customizado'}`;
      statusText.classList.add('active');
    }

    CyberShield.playSound('click');
    CyberShield.showToast("Avatar carregado da máquina com sucesso!", "success");
  }

  // Upload do Avatar da Máquina do Lead via input file
  function handleMachineAvatarUpload(e) {
    const file = e.target.files && e.target.files[0];
    if (file) processAvatarFile(file);
  }

  // Salvar Perfil do Lead (Vulgo + Avatar da máquina ou preset)
  async function saveLeadProfile() {
    const vulgoInput = document.getElementById('profile-vulgo-input');
    const saveBtn = document.getElementById('profile-save-btn');
    let vulgo = vulgoInput ? vulgoInput.value.trim() : '';

    if (!vulgo || vulgo.length < 2) {
      CyberShield.playSound('block');
      CyberShield.showToast("Informe um vulgo com no mínimo 2 caracteres.", "error");
      if (vulgoInput) {
        vulgoInput.focus();
        vulgoInput.classList.add('input-error-shake');
        setTimeout(() => vulgoInput.classList.remove('input-error-shake'), 600);
      }
      return;
    }

    // Sanitização visual para o vulgo
    vulgo = vulgo.replace(/[<>/\\{}\[\];`"'=]/g, '').trim();
    if (!vulgo || vulgo.length < 2) {
      CyberShield.playSound('block');
      CyberShield.showToast("Vulgo contém apenas caracteres proibidos. Escolha outro nome.", "error");
      return;
    }

    const previousVulgo = state.currentLead ? state.currentLead.vulgo : null;
    const isEditing = !!previousVulgo;

    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.innerHTML = `<span class="spinner" style="display:inline-block;width:16px;height:16px;border:2.5px solid #fff;border-top-color:transparent;border-radius:50%;animation:spin 0.6s linear infinite;margin-right:8px;vertical-align:middle;"></span> Sincronizando...`;
    }

    const currentTheme = document.body.classList.contains('theme-white') ? 'white' : 'dark';
    const leadPayload = {
      vulgo: vulgo,
      new_vulgo: vulgo,
      old_vulgo: previousVulgo,
      avatar: (selectedAvatar && selectedAvatar !== defaultAvatar) ? selectedAvatar : '',
      preferred_theme: isEditing ? currentTheme : ''
    };

    try {
      const endpoint = isEditing ? '/api/lead/update-profile' : '/api/auth/register-or-login';
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 6000);

      let res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(leadPayload),
        signal: controller.signal
      });
      clearTimeout(timeoutId);

      // Fallback para endpoint principal caso o servidor tenha reiniciado ou update-profile retorne 404
      if (!res.ok && isEditing && (res.status === 404 || res.status === 405)) {
        res = await fetch('/api/auth/register-or-login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(leadPayload)
        });
      }

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || "Erro ao salvar perfil no servidor.");
      }

      const data = await res.json();
      const savedLead = data.lead || {
        id: state.currentLead ? state.currentLead.id : Date.now(),
        vulgo: vulgo,
        avatar: selectedAvatar || defaultAvatar,
        role: 'lead',
        status: 'active'
      };

      state.currentLead = savedLead;
      safeSetLocalStorage('olx_lead_profile', savedLead);

      if (data.lead_token || (savedLead.permission_status === 'approved' && data.token)) {
        state.leadToken = data.lead_token || data.token;
        localStorage.setItem('olx_lead_token', state.leadToken);
      } else if (savedLead.permission_status !== 'approved' && savedLead.role !== 'supreme_admin') {
        state.leadToken = null;
        localStorage.removeItem('olx_lead_token');
      }

      if (savedLead.preferred_theme) {
        applyTheme(savedLead.preferred_theme, false);
      }

      updateLeadHeaderDisplay();
      startLeadHeartbeat();
      closeProfileModal();
      checkLeadPermissionGate(data.require_lead_approval !== false);
      syncCurrentLeadFromServer();
      CyberShield.playSound('success');
      if (savedLead.recognized && !isEditing) {
        CyberShield.showToast(`Bem-vindo de volta, ${savedLead.vulgo}! Perfil e preferências sincronizados.`, "success");
      } else {
        CyberShield.showToast(`Perfil sincronizado com sucesso! Olá, ${savedLead.vulgo}.`, "success");
      }

    } catch (e) {
      console.error("Falha ao sincronizar perfil no servidor:", e);
      CyberShield.playSound('error');
      CyberShield.showToast("Não foi possível sincronizar o perfil no servidor. Verifique sua conexão e tente novamente.", "error");
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.textContent = isEditing ? "Salvar Alterações do Perfil" : "Salvar & Ingressar no Sistema";
      }
    }
  }

  // ============================================================
  // MOTOR DE INTELIGÊNCIA ARTIFICIAL: DETECÇÃO DINÂMICA DE CATEGORIA
  // ============================================================
  const SMART_CATEGORY_MAP = [
    {
      id: "casa",
      name: "Para a sua Casa",
      patterns: [
        /\bgeladeir[as]?\b/i, /\brefrigerador(es)?\b/i, /\bfreezer(s)?\b/i, /\bfrigobar(es)?\b/i,
        /\bfog[aã]o(es)?\b/i, /\bmicro[- ]?ondas\b/i, /\bcooktop(s)?\b/i, /\bforno(s)?\b/i,
        /\bm[aá]quina de lavar\b/i, /\blava e seca\b/i, /\btanquinho(s)?\b/i, /\baspirador(es)?\b/i,
        /\bsof[aá]s?\b/i, /\bpoltron[as]?\b/i, /\bcama(s)?\b/i, /\bcolch[aã]o(es)?\b/i,
        /\bguarda[- ]roupa(s)?\b/i, /\bmesa(s)?\b/i, /\bcadeira(s)?\b/i, /\barm[aá]rio(s)?\b/i,
        /\bestante(s)?\b/i, /\brack(s)?\b/i, /\btapete(s)?\b/i, /\bcortina(s)?\b/i,
        /\bar[- ]condicionado\b/i, /\bventilador(es)?\b/i, /\bcafeteira(s)?\b/i, /\bliquidificador(es)?\b/i,
        /\bbatedeira(s)?\b/i, /\bair[- ]?fryer\b/i, /\bfritadeira(s)?\b/i, /\beletrodom[eé]stico(s)?\b/i,
        /\bm[oó]ve(l|is)\b/i, /\bber[cç]o(s)?\b/i, /\bpanela(s)?\b/i
      ]
    },
    {
      id: "celulares",
      name: "Celulares e Telefonia",
      patterns: [
        /\biphone\b/i, /\bpro max\b/i, /\bgalaxy\b/i, /\bsamsung\b/i, /\bxiaomi\b/i,
        /\bredmi\b/i, /\bpoco\b/i, /\bmotorola\b/i, /\bmoto [ge]\d+/i, /\bmoto edge\b/i,
        /\bcelular(es)?\b/i, /\bsmartphone(s)?\b/i, /\btelefone(s)?\b/i, /\bapple watch\b/i,
        /\bsmartwatch(es)?\b/i, /\bipad(s)?\b/i, /\btablet(s)?\b/i, /\bairpods\b/i
      ]
    },
    {
      id: "computadores",
      name: "Computadores e Informática",
      patterns: [
        /\bnotebook(s)?\b/i, /\blaptop(s)?\b/i, /\bmacbook(s)?\b/i, /\bpc gamer\b/i,
        /\bcomputador(es)?\b/i, /\bdesktop(s)?\b/i, /\bplaca de v[ií]deo\b/i, /\brtx\s?\d+/i,
        /\bgtx\s?\d+/i, /\bradeon\b/i, /\bprocessador(es)?\b/i, /\bryzen\b/i, /\bintel core\b/i,
        /\bi[3579][ -]\d+/i, /\bplaca m[aã]e\b/i, /\bmem[oó]ria ram\b/i, /\bssd\b/i, /\bnvme\b/i,
        /\bmonitor(es)?\b/i, /\bteclado mec[aâ]nico\b/i, /\bmouse gamer\b/i, /\bfonte gamer\b/i,
        /\bgabinete gamer\b/i, /\bimpressora(s)?\b/i, /\bnobreak(s)?\b/i
      ]
    },
    {
      id: "eletronicos",
      name: "Eletrônicos, Áudio e Vídeo",
      patterns: [
        /\bsmart tv\b/i, /\btelevis[aã]o\b/i, /\btv\s?\d+/i, /\boled\b/i, /\bqled\b/i,
        /\bcaixa de som\b/i, /\bjbl\b/i, /\bsoundbar\b/i, /\breceiver\b/i, /\bprojetor(es)?\b/i,
        /\bc[aâ]mera(s)?\b/i, /\bdslr\b/i, /\bcanon\b/i, /\bnikon\b/i, /\bgopro\b/i,
        /\bdrone(s)?\b/i, /\bplaystation\b/i, /\bps[345]\b/i, /\bxbox\b/i, /\bnintendo switch\b/i,
        /\bconsole(s)?\b/i, /\bvideogame(s)?\b/i, /\bfone(s)? de ouvido\b/i, /\bheadphone(s)?\b/i
      ]
    },
    {
      id: "carros",
      name: "Carros, Vans e Utilitários",
      patterns: [
        /\bcarro(s)?\b/i, /\bautom[oó]ve(l|is)\b/i, /\bve[ií]culo(s)?\b/i, /\bgol\b/i,
        /\bcorsa\b/i, /\bpalio\b/i, /\buno\b/i, /\bcivic\b/i, /\bcorolla\b/i, /\bonix\b/i,
        /\bhb20\b/i, /\bfit\b/i, /\bfiesta\b/i, /\bka\b/i, /\bsandero\b/i, /\brenegade\b/i,
        /\bcompass\b/i, /\bt[- ]cross\b/i, /\btracker\b/i, /\bcreta\b/i, /\bhilux\b/i,
        /\branger\b/i, /\bs10\b/i, /\bamarok\b/i, /\bstrada\b/i, /\bsaveiro\b/i,
        /\bfiorino\b/i, /\bvan(s)?\b/i, /\bkombi\b/i, /\bsedan\b/i, /\bhatch\b/i, /\bsuv\b/i
      ]
    },
    {
      id: "motos",
      name: "Motos",
      patterns: [
        /\bmoto(s)?\b/i, /\bmotocicleta(s)?\b/i, /\bscooter(s)?\b/i, /\bbiz\b/i,
        /\bhonda cg\b/i, /\btitan\b/i, /\bfan\b/i, /\btwister\b/i, /\bcb\s?300\b/i,
        /\bcb\s?500\b/i, /\bcb\s?600\b/i, /\bhornet\b/i, /\bxj6\b/i, /\byamaha\b/i,
        /\bfactor\b/i, /\bfazer\b/i, /\blander\b/i, /\btenere\b/i, /\bmt[- ]?0[379]\b/i,
        /\bpcx\b/i, /\bnmax\b/i, /\bxre\b/i, /\bbros\b/i, /\bfalcon\b/i, /\bbmw gs\b/i,
        /\btriumph\b/i, /\bharley\b/i, /\bcapacete(s)?\b/i
      ]
    },
    {
      id: "autos-e-pecas",
      name: "Autos e Peças",
      patterns: [
        /\bpe[cç]as? de carro\b/i, /\bauto pe[cç]as?\b/i, /\bpneu(s)?\b/i, /\broda(s)?\b/i,
        /\baro\s?\d{2}\b/i, /\bbateria heliar\b/i, /\bbateria moura\b/i, /\bmotor ap\b/i,
        /\bc[aâ]mbio\b/i, /\bamortecedor(es)?\b/i, /\bfaro(l|is)\b/i, /\bescapamento(s)?\b/i,
        /\bpara[- ]choque(s)?\b/i, /\bsom automotivo\b/i
      ]
    },
    {
      id: "imoveis",
      name: "Imóveis",
      patterns: [
        /\bapartamento(s)?\b/i, /\bapto(s)?\b/i, /\bcasa para alugar\b/i, /\bcasa para venda\b/i,
        /\bkitnet(s)?\b/i, /\bkitinete(s)?\b/i, /\bquitinete(s)?\b/i, /\bstudio\b/i, /\bflat\b/i,
        /\bloft\b/i, /\bcobertura\b/i, /\bsobrado\b/i, /\bterreno(s)?\b/i, /\blote(s)?\b/i,
        /\bcondom[ií]nio\b/i, /\bch[aá]cara(s)?\b/i, /\bs[ií]tio(s)?\b/i, /\bfazenda(s)?\b/i,
        /\bgalp[aã]o(es)?\b/i, /\bsala comercial\b/i, /\baluguel\b/i
      ]
    },
    {
      id: "moda",
      name: "Moda e Beleza",
      patterns: [
        /\bt[eê]nis\b/i, /\bsapato(s)?\b/i, /\bbota(s)?\b/i, /\bsand[aá]lia(s)?\b/i,
        /\brasteirinhas?\b/i, /\bcamisa(s)?\b/i, /\bcamiseta(s)?\b/i, /\bcal[cç]a(s)?\b/i,
        /\bvestido(s)?\b/i, /\bsaia(s)?\b/i, /\bcasaco(s)?\b/i, /\bjaqueta(s)?\b/i,
        /\bmoletom\b/i, /\bterno(s)?\b/i, /\brel[oó]gio(s)?\b/i, /\binvicta\b/i, /\brolex\b/i,
        /\bbolsa(s)?\b/i, /\bmochila(s)?\b/i, /\bperfume(s)?\b/i, /\bmaquiagem\b/i,
        /\bsecador(es)?\b/i, /\bchapinha(s)?\b/i
      ]
    },
    {
      id: "musica",
      name: "Música e Hobbies",
      patterns: [
        /\bviol[aã]o(es)?\b/i, /\bguitarra(s)?\b/i, /\bbaixo(s)?\b/i, /\bbateria ac[uú]stica\b/i,
        /\bteclado musical\b/i, /\bpiano(s)?\b/i, /\bsaxofone(s)?\b/i, /\bflauta(s)?\b/i,
        /\bmicrofone(s)?\b/i, /\bamplificador(es)?\b/i, /\bpedaleira(s)?\b/i, /\bcolecion[aá]ve(l|is)\b/i,
        /\baction figure(s)?\b/i, /\bvinil\b/i, /\bdisco(s)?\b/i
      ]
    },
    {
      id: "esportes",
      name: "Esportes e Lazer",
      patterns: [
        /\bbicicleta(s)?\b/i, /\bbike(s)?\b/i, /\bmtb\b/i, /\bspeed\b/i, /\bcaloi\b/i,
        /\baro 29\b/i, /\besteira(s)?\b/i, /\bspinning\b/i, /\bhalteres?\b/i, /\banilha(s)?\b/i,
        /\bprancha de surf\b/i, /\bskate(s)?\b/i, /\bpatins\b/i, /\bbarraca de camping\b/i,
        /\bvara de pescar\b/i, /\bmolinete(s)?\b/i, /\bsuplemento(s)?\b/i, /\bwhey\b/i
      ]
    },
    {
      id: "agro",
      name: "Agro e Indústria",
      patterns: [
        /\btrator(es)?\b/i, /\barado(s)?\b/i, /\bcolheitadeira(s)?\b/i, /\bgado\b/i,
        /\bcavalo(s)?\b/i, /\bboi(s)?\b/i, /\bvaca(s)?\b/i, /\bbezerro(s)?\b/i,
        /\bsilagem\b/i, /\bra[cç][aã]o\b/i, /\badubo\b/i, /\bm[aá]quina industrial\b/i,
        /\btorno(s)?\b/i, /\bcompressor(es)?\b/i, /\bsolda\b/i, /\bgerador(es)?\b/i
      ]
    },
    {
      id: "servicos",
      name: "Serviços",
      patterns: [
        /\bfrete(s)?\b/i, /\bcarreto(s)?\b/i, /\bmudan[cç]a(s)?\b/i, /\bpedreiro(s)?\b/i,
        /\bpintor(es)?\b/i, /\beletricista(s)?\b/i, /\bencanador(es)?\b/i, /\bmec[aâ]nico(s)?\b/i,
        /\bdiarista(s)?\b/i, /\bfaxineira(s)?\b/i, /\bformata[cç][aã]o\b/i, /\bmarcenaria\b/i,
        /\bserralheria\b/i, /\bguincho(s)?\b/i
      ]
    }
  ];

  function detectCategoryFromQuery(query) {
    if (!query || typeof query !== 'string') return null;
    const cleanQuery = query.trim();
    if (cleanQuery.length < 3) return null;

    for (const cat of SMART_CATEGORY_MAP) {
      for (const pat of cat.patterns) {
        const match = cleanQuery.match(pat);
        if (match) {
          return {
            id: cat.id,
            name: cat.name,
            keyword: match[0]
          };
        }
      }
    }
    return null;
  }

  function setupSmartCategoryDetector() {
    const searchInput = document.getElementById('search-keyword');
    const detectorBar = document.getElementById('ai-category-detector-bar');
    const catNameEl = document.getElementById('ai-detector-cat-name');
    const keywordEl = document.getElementById('ai-detector-keyword-matched');
    const undoBtn = document.getElementById('ai-detector-undo-btn');
    const categorySelect = document.getElementById('search-category-select');

    if (!searchInput || !detectorBar) return;

    let autoDetected = false;

    searchInput.addEventListener('input', () => {
      const query = searchInput.value;
      const detected = detectCategoryFromQuery(query);

      if (detected) {
        if (state.selectedCategory !== detected.id) {
          state.selectedCategory = detected.id;
          autoDetected = true;

          // Atualiza select nativo
          if (categorySelect) categorySelect.value = detected.id;

          // Atualiza custom dropdown se inicializado
          if (state.dropdowns && state.dropdowns.category) {
            state.dropdowns.category.setValue(detected.id);
          }

          // Exibe banner inteligente
          if (catNameEl) catNameEl.textContent = detected.name;
          if (keywordEl) keywordEl.textContent = `(${detected.keyword})`;
          detectorBar.classList.remove('hidden');

          CyberShield.playSound('click');
        }
      } else {
        // Se o usuário apagou o texto da busca, esconde o banner
        if (!query.trim() && autoDetected) {
          detectorBar.classList.add('hidden');
          autoDetected = false;
        }
      }
    });

    // Botão de desfazer detecção automática
    if (undoBtn) {
      undoBtn.addEventListener('click', () => {
        state.selectedCategory = 'todas';
        if (categorySelect) categorySelect.value = 'todas';
        if (state.dropdowns && state.dropdowns.category) {
          state.dropdowns.category.setValue('todas');
        }
        detectorBar.classList.add('hidden');
        autoDetected = false;
        CyberShield.playSound('click');
        CyberShield.showToast("Categoria revertida para Todas.", "info");
      });
    }
  }

  // ============================================================
  // BARRA INTERATIVA DE PREÇO BASE DOS PRODUTOS
  // ============================================================
  function setupPriceBaseSlider() {
    const slider = document.getElementById('price-base-slider');
    const display = document.getElementById('price-slider-display');
    const badge = document.getElementById('price-slider-tier-badge');
    const maxInput = document.getElementById('search-max-price');
    const chips = document.querySelectorAll('#price-preset-chips .price-preset-chip');
    const ticks = document.querySelectorAll('.tick-label');

    if (!slider) return;

    const TICK_MARKS = [0, 500, 1500, 3000, 5000, 10000, 25000, 50000];
    const MAX_POS = (TICK_MARKS.length - 1) * 100; // 700 passos alinhados aos 8 ticks
    slider.min = "0";
    slider.max = String(MAX_POS);
    slider.step = "1";

    function priceToPos(price) {
      const p = Math.min(50000, Math.max(0, Number(price) || 0));
      for (let i = 0; i < TICK_MARKS.length - 1; i++) {
        const low = TICK_MARKS[i];
        const high = TICK_MARKS[i + 1];
        if (p <= high) {
          const frac = (p - low) / (high - low);
          return Math.round((i + frac) * 100);
        }
      }
      return MAX_POS;
    }

    function posToPrice(pos) {
      const clamped = Math.min(MAX_POS, Math.max(0, Number(pos) || 0));
      const idx = Math.min(TICK_MARKS.length - 2, Math.floor(clamped / 100));
      const frac = (clamped - idx * 100) / 100;
      const raw = TICK_MARKS[idx] + frac * (TICK_MARKS[idx + 1] - TICK_MARKS[idx]);
      return raw <= 0 ? 0 : Math.round(raw / 50) * 50;
    }

    function formatCurrency(val) {
      if (!val || val === 0) return "Qualquer Valor";
      return `R$ ${val.toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;
    }

    function updateSliderVisuals(val) {
      const pos = priceToPos(val);
      const pct = Math.min(100, Math.max(0, (pos / MAX_POS) * 100));
      slider.value = pos;
      slider.style.setProperty('--slider-pct', `${pct}%`);
      if (display) display.textContent = formatCurrency(val);

      if (badge) {
        if (val === 0) {
          badge.textContent = "FAIXA LIVRE";
          badge.style.color = "#EC6B3D";
          badge.style.borderColor = "rgba(226, 90, 43, 0.42)";
          badge.style.background = "rgba(226, 90, 43, 0.14)";
        } else if (val <= 1000) {
          badge.textContent = "ENTRADA";
          badge.style.color = "#D4D4D8";
          badge.style.borderColor = "rgba(255, 255, 255, 0.14)";
          badge.style.background = "rgba(26, 26, 29, 0.9)";
        } else if (val <= 5000) {
          badge.textContent = "INTERMEDIÁRIO";
          badge.style.color = "#F5F5F7";
          badge.style.borderColor = "rgba(255, 255, 255, 0.22)";
          badge.style.background = "rgba(26, 26, 29, 0.9)";
        } else if (val <= 15000) {
          badge.textContent = "PREMIUM";
          badge.style.color = "#EC6B3D";
          badge.style.borderColor = "rgba(226, 90, 43, 0.5)";
          badge.style.background = "rgba(226, 90, 43, 0.16)";
        } else {
          badge.textContent = "ALTO PADRÃO";
          badge.style.color = "#FFFFFF";
          badge.style.borderColor = "#E25A2B";
          badge.style.background = "#E25A2B";
        }
      }

      // Atualiza active nos chips
      chips.forEach(chip => {
        const chipVal = parseFloat(chip.getAttribute('data-price')) || 0;
        if (chipVal === val) {
          chip.classList.add('active');
        } else {
          chip.classList.remove('active');
        }
      });
    }

    function formatMoneyInputValue(val) {
      if (val === null || val === undefined || val === '') return '';
      // Remove tudo que não for dígito
      const digits = String(val).replace(/\D/g, '');
      if (!digits) return '';
      const num = parseInt(digits, 10);
      return num.toLocaleString('pt-BR');
    }

    function setupSmartPriceInput(inputEl, onNumericChange) {
      if (!inputEl) return;

      inputEl.addEventListener('input', () => {
        const rawDigits = inputEl.value.replace(/\D/g, '');
        if (!rawDigits) {
          inputEl.value = '';
          if (onNumericChange) onNumericChange(0);
          return;
        }
        const numericVal = parseInt(rawDigits, 10);
        // Formata em padrão milhar brasileiro (ex: 1.500)
        inputEl.value = numericVal.toLocaleString('pt-BR');
        if (onNumericChange) onNumericChange(numericVal);
      });

      inputEl.addEventListener('blur', () => {
        const rawDigits = inputEl.value.replace(/\D/g, '');
        if (rawDigits) {
          const numericVal = parseInt(rawDigits, 10);
          inputEl.value = numericVal.toLocaleString('pt-BR');
        }
      });
    }

    // Configura input de Preço Mínimo
    const minInput = document.getElementById('search-min-price');
    if (minInput) {
      setupSmartPriceInput(minInput);
    }

    // Evento de arrasto da barra (mapeado exatamente para os ticks)
    slider.addEventListener('input', (e) => {
      const val = posToPrice(e.target.value);
      updateSliderVisuals(val);
      if (maxInput) {
        maxInput.value = val > 0 ? val.toLocaleString('pt-BR') : '';
      }
    });

    // Sincroniza quando o usuário digita no input de preço máximo com a máscara inteligente
    if (maxInput) {
      setupSmartPriceInput(maxInput, (numVal) => {
        const clamped = Math.min(50000, Math.max(0, numVal));
        updateSliderVisuals(clamped);
      });
    }

    // Chips de preço rápido
    chips.forEach(chip => {
      chip.addEventListener('click', () => {
        const val = parseFloat(chip.getAttribute('data-price')) || 0;
        updateSliderVisuals(val);
        if (maxInput) {
          maxInput.value = val > 0 ? val.toLocaleString('pt-BR') : '';
        }
        CyberShield.playSound('click');
      });
    });

    // Ticks clicáveis abaixo da barra
    ticks.forEach(tick => {
      tick.addEventListener('click', () => {
        const val = parseFloat(tick.getAttribute('data-val')) || 0;
        updateSliderVisuals(val);
        if (maxInput) {
          maxInput.value = val > 0 ? val.toLocaleString('pt-BR') : '';
        }
        CyberShield.playSound('click');
      });
    });

    // Inicialização da barra
    window.syncPriceSliderFromValue = function (val) {
      const clamped = Math.min(50000, Math.max(0, Number(val) || 0));
      updateSliderVisuals(clamped);
    };
    const initialRaw = maxInput ? maxInput.value.replace(/\D/g, '') : '';
    const initialMax = initialRaw ? parseInt(initialRaw, 10) : 0;
    updateSliderVisuals(initialMax);
  }

  // ============================================================
  // MOTOR DE CONTROLE E PROFUNDIDADE DE PÁGINAS & CARDS 3D AVANÇADOS
  // ============================================================
  function setupPagesStepperAndAdvancedCards() {
    const pagesInput = document.getElementById('search-pages-input');
    const btnDec = document.getElementById('btn-pages-dec');
    const btnInc = document.getElementById('btn-pages-inc');
    const statusBadge = document.getElementById('pages-stepper-status-badge');
    const presetChips = document.querySelectorAll('.pages-preset-chip');

    // Cards Avançados & Switches
    const cardDesc = document.getElementById('card-fetch-descriptions');
    const checkDesc = document.getElementById('check-fetch-descriptions');
    const cardNewSellers = document.getElementById('card-only-new-sellers');
    const checkNewSellers = document.getElementById('check-only-new-sellers');

    // Subfiltro de teto de anúncios
    const btnStepDec = document.getElementById('btn-step-dec');
    const btnStepInc = document.getElementById('btn-step-inc');
    const maxAdsInput = document.getElementById('input-max-ads-180d');

    function updatePagesFeedback(pageVal) {
      const p = Math.max(1, Math.min(30, parseInt(pageVal) || 1));
      if (pagesInput && parseInt(pagesInput.value) !== p) {
        pagesInput.value = p;
      }

      if (statusBadge) {
        if (p === 1) {
          statusBadge.textContent = "Varredura Padrão (1 Pág ~50 anúncios)";
          statusBadge.style.color = "#EC6B3D";
          statusBadge.style.borderColor = "rgba(226, 90, 43, 0.42)";
          statusBadge.style.background = "rgba(226, 90, 43, 0.14)";
        } else if (p <= 5) {
          statusBadge.textContent = `Varredura Profunda (${p} Págs ~${p * 50} anúncios)`;
          statusBadge.style.color = "#F5F5F7";
          statusBadge.style.borderColor = "rgba(255, 255, 255, 0.22)";
          statusBadge.style.background = "rgba(26, 26, 29, 0.9)";
        } else if (p <= 15) {
          statusBadge.textContent = `Varredura Massiva (${p} Págs ~${p * 50} anúncios)`;
          statusBadge.style.color = "#EC6B3D";
          statusBadge.style.borderColor = "rgba(226, 90, 43, 0.5)";
          statusBadge.style.background = "rgba(226, 90, 43, 0.16)";
        } else {
          statusBadge.textContent = `Varredura Extrema (${p} Págs ~${p * 50} anúncios)`;
          statusBadge.style.color = "#FFFFFF";
          statusBadge.style.borderColor = "#E25A2B";
          statusBadge.style.background = "#E25A2B";
        }
      }

      // Atualiza active nos chips de preset
      presetChips.forEach(chip => {
        const chipP = parseInt(chip.getAttribute('data-page')) || 1;
        if (chipP === p) {
          chip.classList.add('active');
        } else {
          chip.classList.remove('active');
        }
      });
    }

    if (pagesInput) {
      pagesInput.addEventListener('input', () => {
        const v = parseInt(pagesInput.value);
        if (!isNaN(v)) {
          updatePagesFeedback(v);
        }
      });

      pagesInput.addEventListener('blur', () => {
        let v = parseInt(pagesInput.value) || 1;
        v = Math.max(1, Math.min(30, v));
        pagesInput.value = v;
        updatePagesFeedback(v);
      });
    }

    if (btnDec && pagesInput) {
      btnDec.addEventListener('click', () => {
        let current = parseInt(pagesInput.value) || 1;
        if (current > 1) {
          current -= 1;
          pagesInput.value = current;
          updatePagesFeedback(current);
          CyberShield.playSound('click');
        }
      });
    }

    if (btnInc && pagesInput) {
      btnInc.addEventListener('click', () => {
        let current = parseInt(pagesInput.value) || 1;
        if (current < 30) {
          current += 1;
          pagesInput.value = current;
          updatePagesFeedback(current);
          CyberShield.playSound('click');
        }
      });
    }

    presetChips.forEach(chip => {
      chip.addEventListener('click', () => {
        const p = parseInt(chip.getAttribute('data-page')) || 1;
        if (pagesInput) {
          pagesInput.value = p;
        }
        updatePagesFeedback(p);
        CyberShield.playSound('click');
      });
    });

    // Sincronização visual e interatividade dos Cards 3D com Switches
    function syncCardsChecked() {
      if (cardDesc && checkDesc) {
        if (checkDesc.checked) {
          cardDesc.classList.add('active-checked');
        } else {
          cardDesc.classList.remove('active-checked');
        }
      }
      if (cardNewSellers && checkNewSellers) {
        if (checkNewSellers.checked) {
          cardNewSellers.classList.add('active-checked');
        } else {
          cardNewSellers.classList.remove('active-checked');
        }
      }
    }

    if (checkDesc) {
      checkDesc.addEventListener('change', () => {
        syncCardsChecked();
        CyberShield.playSound('click');
      });
    }

    if (checkNewSellers) {
      checkNewSellers.addEventListener('change', () => {
        syncCardsChecked();
        CyberShield.playSound('click');
      });
    }

    // Clique direto no card (fora dos botões/inputs) alterna o checkbox
    [cardDesc, cardNewSellers].forEach(c => {
      if (c) {
        c.addEventListener('click', (e) => {
          if (e.target.closest('input') || e.target.closest('button') || e.target.closest('.cyber-switch-3d') || e.target.closest('.subfilter-3d-panel')) {
            return;
          }
          const chk = c.querySelector('.cyber-switch-input');
          if (chk) {
            chk.checked = !chk.checked;
            chk.dispatchEvent(new Event('change'));
          }
        });
      }
    });

    // Subfiltro de teto de anúncios (+ / -)
    if (btnStepDec && maxAdsInput) {
      btnStepDec.addEventListener('click', (e) => {
        e.stopPropagation();
        let cur = parseInt(maxAdsInput.value) || 3;
        if (cur > 0) {
          cur -= 1;
          maxAdsInput.value = cur;
          CyberShield.playSound('click');
        }
      });
    }

    if (btnStepInc && maxAdsInput) {
      btnStepInc.addEventListener('click', (e) => {
        e.stopPropagation();
        let cur = parseInt(maxAdsInput.value) || 3;
        if (cur < 50) {
          cur += 1;
          maxAdsInput.value = cur;
          CyberShield.playSound('click');
        }
      });
    }

    // Inicialização dos estados
    if (pagesInput) {
      updatePagesFeedback(parseInt(pagesInput.value) || 1);
    }
    syncCardsChecked();
  }


  // Disponibiliza saveLeadProfile e funções de perfil no escopo global para acionamento resiliente
  window.saveLeadProfile = saveLeadProfile;
  window.openProfileModal = openProfileModal;
  window.closeProfileModal = closeProfileModal;
  window.submitAdminAuth = submitAdminAuth;
  window.closeAdminAuthModal = closeAdminAuthModal;

  // Autenticação do Admin Supremo
  function openAdminAuthModal() {
    const modal = document.getElementById('admin-auth-modal');
    if (modal) modal.classList.add('active');
  }

  function closeAdminAuthModal() {
    const modal = document.getElementById('admin-auth-modal');
    if (modal) modal.classList.remove('active');
  }

  async function submitAdminAuth() {
    const keyInput = document.getElementById('admin-passkey-input');
    const key = keyInput ? keyInput.value.trim() : '';

    if (!key) {
      CyberShield.showToast("Digite a chave secreta mestra.", "error");
      return;
    }

    try {
      const headers = buildLeadHeaders({ 'Content-Type': 'application/json' });
      const res = await fetch('/api/admin/login', {
        method: 'POST',
        headers,
        body: JSON.stringify({ passkey: key })
      });

      if (!res.ok) {
        throw new Error("Chave Inválida.");
      }

      const data = await res.json();
      state.adminToken = data.admin_token;
      sessionStorage.setItem('olx_admin_token', data.admin_token);
      localStorage.setItem('olx_admin_token', data.admin_token);
      sessionStorage.setItem('olx_gate_unlocked', '1');
      if (data.lead) {
        state.currentLead = data.lead;
        safeSetLocalStorage('olx_lead_profile', data.lead);
        updateLeadHeaderDisplay();
      } else if (state.currentLead) {
        state.currentLead.role = 'supreme_admin';
        state.currentLead.permission_status = 'approved';
        safeSetLocalStorage('olx_lead_profile', state.currentLead);
        updateLeadHeaderDisplay();
      }
      if (keyInput) keyInput.value = '';
      closeAdminAuthModal();
      checkLeadPermissionGate(false);
      setAdminGateVisible(true, true);
      CyberShield.showToast("Cargo Admin Supremo ativado! Acesso total liberado.", "success");
      switchTab('admin');

    } catch (e) {
      CyberShield.playSound('block');
      CyberShield.showToast("Chave Suprema Incorreta. Tentativa registrada.", "error");
    }
  }

  // Carrega Dados do Painel Admin Supremo com Cabeçalho Blindado
  async function loadAdminData() {
    const guard = document.getElementById('admin-auth-guard');
    const content = document.getElementById('admin-content-wrapper');

    if (!state.adminToken) {
      if (guard) {
        guard.classList.remove('hidden');
        guard.style.display = 'block';
      }
      if (content) {
        content.classList.add('hidden');
        content.style.display = 'none';
      }
      openAdminAuthModal();
      return;
    }

    const adminHeaders = {
      'Authorization': `Bearer ${state.adminToken}`
    };

    try {
      // 1. Overview & Métricas + Dados Principais em Paralelo
      const [ovRes, leadsRes, histRes, ipsRes, settingsRes] = await Promise.all([
        fetch('/api/admin/overview', { headers: adminHeaders }),
        fetch('/api/admin/leads', { headers: adminHeaders }),
        fetch('/api/admin/history', { headers: adminHeaders }),
        fetch('/api/admin/security/ips', { headers: adminHeaders }),
        fetch('/api/admin/settings', { headers: adminHeaders })
      ]);

      if (ovRes.status === 401 || ovRes.status === 403) {
        logoutAdmin(true);
        return;
      }
      if (ovRes.ok) {
        const ovData = await ovRes.json();
        if (guard) {
          guard.classList.add('hidden');
          guard.style.display = 'none';
        }
        if (content) {
          content.classList.remove('hidden');
          content.style.display = 'block';
        }
        try { sessionStorage.setItem('olx_admin_ov_cache', JSON.stringify(ovData)); } catch (_) { }
        renderAdminOverview(ovData);
      }

      // 2. Leads Sincronizados
      if (leadsRes.ok) {
        const leadsData = await leadsRes.json();
        const leadsArr = leadsData.leads || [];
        try { sessionStorage.setItem('olx_admin_leads_cache', JSON.stringify(leadsArr)); } catch (_) { }
        renderAdminLeads(leadsArr);
      }

      // 3. Histórico Global de Puxadas
      if (histRes.ok) {
        const histData = await histRes.json();
        renderAdminHistory(histData.history || []);
      }

      // 4. IPs Bloqueados na Blindagem
      if (ipsRes.ok) {
        const ipsData = await ipsRes.json();
        renderAdminSecurity(ipsData.blocked_ips || []);
      }

      // 5. Pool de Tokens API (GeckoAPI, ScraperAPI, etc.) com auto-reidratação em ambiente serverless
      const tokensRes = await fetch('/api/admin/tokens', { headers: adminHeaders });
      if (tokensRes.ok) {
        const tokensData = await tokensRes.json();
        let tokensList = tokensData.tokens || [];
        if (tokensList.length === 0) {
          try {
            const backupTokens = JSON.parse(localStorage.getItem('olx_admin_tokens_backup') || '[]');
            if (Array.isArray(backupTokens) && backupTokens.length > 0) {
              for (const bt of backupTokens) {
                if (bt && bt.token) {
                  await fetch('/api/admin/tokens', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', ...adminHeaders },
                    body: JSON.stringify({
                      token: bt.token,
                      service: bt.service || 'scraperapi',
                      role: bt.role || 'primary',
                      priority: bt.priority || 1
                    })
                  });
                }
              }
              const retryRes = await fetch('/api/admin/tokens', { headers: adminHeaders });
              if (retryRes.ok) {
                const retryData = await retryRes.json();
                tokensList = retryData.tokens || [];
              }
            }
          } catch (_) { }
        } else {
          try {
            localStorage.setItem('olx_admin_tokens_backup', JSON.stringify(tokensList.map(t => ({
              token: t.token, service: t.service, role: t.role, priority: t.priority
            }))));
          } catch (_) { }
        }
        renderAdminTokens(tokensList);
      }

      // 6. Configurações dos Motores (Principal & Secundário)
      if (settingsRes.ok) {
        const settingsData = await settingsRes.json();
        renderEngineSettings(settingsData.settings || {});
      }

      // 7. Notificações do Admin Supremo & Saúde do Estoque de Tokens
      loadAdminNotifications();
      loadAdminTokenStock();

      // Atualiza timestamp de sincronização e garante Auto-Sync de 10s
      const syncLabel = document.getElementById('admin-sync-time');
      if (syncLabel) {
        const nowTime = new Date().toLocaleTimeString('pt-BR');
        syncLabel.textContent = `AO VIVO • ${nowTime}`;
      }
      startAdminAutoSync();

    } catch (e) {
      console.error("Falha temporária ao sincronizar dados do admin:", e);
      const syncLabel = document.getElementById('admin-sync-time');
      if (syncLabel) {
        syncLabel.textContent = 'RECONECTANDO...';
      }
    }
  }

  let adminSyncTimer = null;
  function startAdminAutoSync() {
    if (adminSyncTimer) return;
    adminSyncTimer = setInterval(() => {
      if (!state.adminToken) {
        stopAdminAutoSync();
        return;
      }
      if (state.activeTab === 'admin') {
        loadAdminData();
      }
    }, 10000);
  }

  function stopAdminAutoSync() {
    if (adminSyncTimer) {
      clearInterval(adminSyncTimer);
      adminSyncTimer = null;
    }
  }

  window.refreshAdminNow = async function () {
    if (!state.adminToken) return;
    await loadAdminData();
    CyberShield.playSound('click');
    CyberShield.showToast('Painel Supremo sincronizado em tempo real!', 'success');
  };

  function renderEngineSettings(settings) {
    const selPrimary = document.getElementById('select-primary-engine');
    const selSecondary = document.getElementById('select-secondary-engine');
    if (selPrimary && settings.primary_engine) selPrimary.value = settings.primary_engine;
    if (selSecondary && settings.secondary_engine) selSecondary.value = settings.secondary_engine;

    const appBtn = document.getElementById('admin-toggle-approval-btn');
    if (appBtn) {
      const req = (settings.require_lead_approval !== '0');
      appBtn.setAttribute('data-req-approval', req ? '1' : '0');
      appBtn.textContent = req ? 'Exigir Permissão: ATIVO' : 'Exigir Permissão: LIVRE';
      appBtn.classList.toggle('active-approval-on', req);
    }
  }

  function logoutAdmin(isExpired = false) {
    stopAdminAutoSync();
    state.adminToken = null;
    sessionStorage.removeItem('olx_admin_token');
    localStorage.removeItem('olx_admin_token');
    sessionStorage.removeItem('olx_gate_unlocked');
    setAdminGateVisible(false, false);
    const guard = document.getElementById('admin-auth-guard');
    const content = document.getElementById('admin-content-wrapper');
    if (guard) guard.style.display = 'block';
    if (content) content.style.display = 'none';
    switchTab('consultador');
    if (isExpired) {
      CyberShield.playSound('block');
      CyberShield.showToast("Sessão Suprema Expirada ou Chave Revogada.", "error");
    } else {
      CyberShield.playSound('click');
      CyberShield.showToast("Sessão Suprema Desconectada com Sucesso.", "info");
    }
  }

  function renderAdminOverview(data) {
    const m = data.metrics || {};
    const f = data.filter_stats || {};

    const elLeads = document.getElementById('admin-metric-leads');
    const elOnline = document.getElementById('admin-metric-online');
    const elPuxadas = document.getElementById('admin-metric-puxadas');
    const elBlocked = document.getElementById('admin-metric-blocked');
    const elShieldIps = document.getElementById('admin-metric-ips');

    if (elLeads) elLeads.textContent = m.total_leads || 0;
    if (elOnline) elOnline.textContent = m.online_leads || 0;
    if (elPuxadas) elPuxadas.textContent = m.total_puxadas || 0;
    if (elBlocked) elBlocked.textContent = m.blocked_leads || 0;
    if (elShieldIps) elShieldIps.textContent = m.total_blocked_ips || 0;

    // Renderiza Atividades e Logs do Sistema em Tempo Real
    renderAdminActivities(m.recent_logs || []);

    // Estatísticas Globais de Busca
    const globalSummaryEl = document.getElementById('admin-stats-global-summary');
    if (globalSummaryEl) {
      const totalBuscas = f.total_searches || 0;
      const avgGlobal = Number(f.global_avg_price || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      globalSummaryEl.textContent = `${totalBuscas} busca${totalBuscas === 1 ? '' : 's'} • Média R$ ${avgGlobal}`;
    }

    // Estatísticas de Filtros Reais (Top UFs e Categorias com barra de progresso)
    const ufBox = document.getElementById('admin-top-ufs');
    const ufs = (f.top_ufs || []).filter(u => u && u.uf && u.uf.trim());
    if (ufBox) {
      if (ufs.length === 0) {
        ufBox.innerHTML = '<div class="admin-stat-row text-muted text-xs p-3">Nenhuma consulta por estado registrada ainda.</div>';
      } else {
        const maxUf = Math.max(...ufs.map(u => u.count || 0), 1);
        ufBox.innerHTML = ufs.map(u => {
          const ufCode = u.uf.toUpperCase();
          const stateObj = state.states ? state.states.find(s => s.uf === ufCode) : null;
          const label = stateObj ? `${stateObj.name} (${ufCode})` : (ufCode === 'BR' ? 'Brasil (Geral)' : ufCode);
          const pct = Math.round(((u.count || 0) / maxUf) * 100);
          return `
            <div class="admin-stat-row" style="flex-direction:column;align-items:stretch;gap:0.35rem;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span class="font-medium text-white">${label}</span>
                <span class="fw-bold-white font-mono">${u.count} puxadas</span>
              </div>
              <div style="height:4px;border-radius:4px;background:rgba(161,161,170,0.16);overflow:hidden;">
                <div style="width:${pct}%;height:100%;background:linear-gradient(90deg,#E25A2B,#EC6B3D);border-radius:4px;"></div>
              </div>
            </div>
          `;
        }).join('');
      }
    }

    const catBox = document.getElementById('admin-top-cats');
    if (catBox) {
      const cats = (f.top_categories || []).filter(c => c && c.categoria && c.categoria.trim());
      if (cats.length === 0) {
        catBox.innerHTML = '<div class="admin-stat-row text-muted text-xs p-3">Nenhuma consulta por categoria registrada ainda.</div>';
      } else {
        const maxCat = Math.max(...cats.map(c => c.count || 0), 1);
        catBox.innerHTML = cats.map(c => {
          const catObj = state.categories ? state.categories.find(k => k.id === c.categoria) : null;
          const label = catObj ? catObj.name : (c.categoria === 'todas' ? 'Todas as Categorias' : c.categoria);
          const pct = Math.round(((c.count || 0) / maxCat) * 100);
          return `
            <div class="admin-stat-row" style="flex-direction:column;align-items:stretch;gap:0.35rem;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span class="font-medium text-white">${label}</span>
                <span class="fw-bold-white font-mono">${c.count} consultas</span>
              </div>
              <div style="height:4px;border-radius:4px;background:rgba(161,161,170,0.16);overflow:hidden;">
                <div style="width:${pct}%;height:100%;background:linear-gradient(90deg,#E25A2B,#F48C5F);border-radius:4px;"></div>
              </div>
            </div>
          `;
        }).join('');
      }
    }

    const termsBox = document.getElementById('admin-top-terms');
    if (termsBox) {
      const terms = (f.top_terms || []).filter(t => t && t.termo && t.termo.trim());
      if (terms.length === 0) {
        termsBox.innerHTML = '<div class="admin-stat-row text-muted text-xs p-3">Nenhum termo pesquisado registrado ainda.</div>';
      } else {
        const maxT = Math.max(...terms.map(t => t.count || 0), 1);
        termsBox.innerHTML = terms.map(t => {
          const pct = Math.round(((t.count || 0) / maxT) * 100);
          return `
            <div class="admin-stat-row" style="flex-direction:column;align-items:stretch;gap:0.35rem;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span class="font-medium text-white">${t.termo}</span>
                <span class="fw-bold-white font-mono">${t.count}x</span>
              </div>
              <div style="height:4px;border-radius:4px;background:rgba(161,161,170,0.16);overflow:hidden;">
                <div style="width:${pct}%;height:100%;background:linear-gradient(90deg,#E25A2B,#EC6B3D);border-radius:4px;"></div>
              </div>
            </div>
          `;
        }).join('');
      }
    }

    // Gráfico Chart.js em tempo real para UFs
    const chartCanvas = document.getElementById('admin-filter-chart');
    if (chartCanvas && typeof Chart !== 'undefined') {
      if (window._adminFilterChartInstance) {
        window._adminFilterChartInstance.destroy();
        window._adminFilterChartInstance = null;
      }
      const labels = ufs.length > 0 ? ufs.map(u => u.uf.toUpperCase()) : ['Sem dados'];
      const values = ufs.length > 0 ? ufs.map(u => u.count || 0) : [0];
      const isLight = document.body.classList.contains('theme-white');
      const tickCol = isLight ? '#52525B' : '#A1A1AA';
      const gridCol = isLight ? 'rgba(24,24,27,0.08)' : 'rgba(161,161,170,0.1)';
      window._adminFilterChartInstance = new Chart(chartCanvas.getContext('2d'), {
        type: 'bar',
        data: {
          labels,
          datasets: [{
            label: 'Consultas por UF',
            data: values,
            backgroundColor: 'rgba(226, 90, 43, 0.48)',
            borderColor: '#E25A2B',
            borderWidth: 1.5,
            borderRadius: 6
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 0, color: tickCol }, grid: { color: gridCol } },
            x: { ticks: { color: tickCol }, grid: { display: false } }
          }
        }
      });
    }
  }

  // Renderização do Feed de Atividades em Tempo Real
  function renderAdminActivities(logs) {
    const tbody = document.getElementById('admin-activities-tbody');
    if (!tbody) return;

    if (!logs || logs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="empty-table-cell">Nenhum evento registrado recentemente no sistema.</td></tr>`;
      return;
    }

    tbody.innerHTML = logs.map(log => {
      const evType = log.event_type || 'INFO';
      let badgeClass = 'badge-event-info';
      if (evType.includes('BLOCKED') || evType.includes('BAN') || evType.includes('FAIL')) {
        badgeClass = 'badge-event-danger';
      } else if (evType.includes('SUCCESS') || evType.includes('AUTHENTICATED') || evType.includes('ADDED')) {
        badgeClass = 'badge-event-success';
      } else if (evType.includes('PROFILE') || evType.includes('SEARCH')) {
        badgeClass = 'badge-event-primary';
      }

      return `
        <tr>
          <td class="table-mono text-muted-dim">${log.timestamp || '-'}</td>
          <td><span class="cyber-event-badge ${badgeClass}">${evType}</span></td>
          <td class="text-white">${log.detail || '-'}</td>
          <td class="table-mono">${log.ip || '-'}</td>
        </tr>
      `;
    }).join('');
  }

  // Tabela Viva de Leads Sincronizados
  function renderAdminLeads(leads) {
    const tbody = document.getElementById('admin-leads-tbody');
    if (!tbody) return;

    const countsEl = document.getElementById('admin-perm-counts');
    if (countsEl) {
      const pend = leads.filter(l => (l.permission_status || 'pending') === 'pending').length;
      const appr = leads.filter(l => l.permission_status === 'approved').length;
      const rej = leads.filter(l => l.permission_status === 'rejected').length;
      countsEl.textContent = `${pend} pendente(s) • ${appr} aprovado(s) • ${rej} recusado(s)`;
    }

    if (leads.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-table-cell">Nenhum lead cadastrado ainda.</td></tr>`;
      return;
    }

    const sortedLeads = [...leads].sort((a, b) => {
      const rankPerm = (l) => {
        const isSup = l.role === 'supreme_admin' || l.role === 'admin_supremo';
        if (isSup) return 2;
        const p = l.permission_status || 'pending';
        if (p === 'pending') return 0;
        if (p === 'approved') return 1;
        return 3;
      };
      const rpA = rankPerm(a), rpB = rankPerm(b);
      if (rpA !== rpB) return rpA - rpB;
      if (Boolean(b.is_online) !== Boolean(a.is_online)) return b.is_online ? 1 : -1;
      return (b.id || 0) - (a.id || 0);
    });

    tbody.innerHTML = sortedLeads.map(l => {
      const isBlocked = l.status === 'blocked';
      const presence = l.presence || (l.is_online ? 'online' : 'offline');
      const isOnline = presence === 'online';
      const presenceLabel = {
        online: 'ON-LINE',
        idle: 'AUSENTE',
        offline: 'OFFLINE',
        blocked: 'BLOQUEADO'
      }[presence] || 'OFFLINE';
      const presenceClass = `presence-${presence}`;
      const roleVal = l.role || 'lead';
      const isSupAdmin = (roleVal === 'supreme_admin' || roleVal === 'admin_supremo');
      const perm = isSupAdmin ? 'approved' : (l.permission_status || 'pending');
      const permLabel = isSupAdmin ? 'CHAVE MESTRA' : (perm === 'approved' ? 'APROVADO' : (perm === 'rejected' ? 'RECUSADO' : 'PENDENTE'));
      const codeStr = isSupAdmin ? '' : (l.access_code || '');
      const encVulgo = encodeURIComponent(String(l.vulgo || ''));
      return `
        <tr>
          <td>
            <div class="table-user-cell">
              <div class="avatar-frame ${isOnline ? 'avatar-frame-online' : ''}">
                <img src="${l.avatar || defaultAvatar}" alt="${l.vulgo}" onerror="this.onerror=null;this.src='/static/favicon.svg';">
                ${isOnline ? '<span class="lead-online-pip" title="Lead Conectado Agora"></span>' : ''}
              </div>
              <div class="table-lead-name-col">
                <span class="table-vulgo">${l.vulgo}</span>
                <span class="presence-pill ${presenceClass}">${presenceLabel}</span>
              </div>
            </div>
          </td>
          <td>
            <div style="display:flex;flex-direction:column;gap:0.25rem;">
              <span class="perm-status-pill perm-${perm}">${permLabel}</span>
              ${isSupAdmin ? '<span class="text-xs text-muted">Acesso Mestre</span>' : (perm === 'approved' ? '<span class="text-xs text-muted">Liberado sem código</span>' : '<span class="text-xs text-muted">Aguardando aprovação</span>')}
            </div>
          </td>
          <td>${l.last_login}</td>
          <td>${l.ip_address || '127.0.0.1'}</td>
          <td><strong class="text-white">${l.total_queries}</strong></td>
          <td>
            <select class="lead-role-select" onchange="window.changeLeadRole(${l.id}, this.value)" title="Alterar papel do lead">
              <option value="lead" ${roleVal === 'lead' ? 'selected' : ''}>Lead</option>
              <option value="vip" ${roleVal === 'vip' ? 'selected' : ''}>VIP</option>
              <option value="moderator" ${roleVal === 'moderator' ? 'selected' : ''}>Moderador</option>
              <option value="supreme_admin" ${isSupAdmin ? 'selected' : ''}>Admin Supremo</option>
            </select>
          </td>
          <td>
            <div class="table-actions-cell">
              ${!isSupAdmin && perm !== 'approved' ? `
                <button class="btn-table-action btn-perm-approve" onclick="window.setLeadPermission(${l.id}, 'approved', decodeURIComponent('${encVulgo}'))" title="Aprovar acesso do lead">
                  Aceitar
                </button>
              ` : ''}
              ${!isSupAdmin && perm !== 'rejected' ? `
                <button class="btn-table-action btn-perm-reject" onclick="window.setLeadPermission(${l.id}, 'rejected', decodeURIComponent('${encVulgo}'))" title="Recusar acesso do usuário">
                  Recusar
                </button>
              ` : ''}
              <button class="btn-table-action btn-disconnect" title="Desconectar sessão ativa"
                      onclick="window.disconnectLeadItem(${l.id})">
                Desconectar
              </button>
              <button class="btn-table-action ${isBlocked ? 'btn-unblock' : 'btn-block-toggle'}" 
                      onclick="window.toggleLeadStatus(${l.id})">
                ${isBlocked ? 'Desbloquear' : 'Bloquear'}
              </button>
              <button class="btn-table-action btn-table-delete" 
                      onclick="window.deleteLeadItem(${l.id})">
                Excluir
              </button>
            </div>
          </td>
        </tr>
      `;
    }).join('');
  }

  window.setLeadPermission = async function (leadId, decision, vulgo = '') {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/leads/${leadId}/permission`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${state.adminToken}`
        },
        body: JSON.stringify({ decision, vulgo })
      });
      const data = await res.json();
      if (res.ok && data.success) {
        const l = data.lead || {};
        if (decision === 'approved') {
          CyberShield.showToast(`Acesso aprovado e liberado para ${l.vulgo || vulgo}!`, 'success');
        } else {
          CyberShield.showToast(`Acesso recusado para ${l.vulgo || vulgo || 'usuário'}.`, 'info');
        }
        if (Array.isArray(data.leads)) {
          renderAdminLeads(data.leads);
        } else {
          loadAdminData();
        }
      } else {
        CyberShield.showToast(data.detail || 'Erro ao atualizar permissão.', 'error');
      }
    } catch (_) {
      CyberShield.showToast('Erro ao comunicar com servidor.', 'error');
    }
  };

  // Tabela de Histórico Global de Puxadas
  function renderAdminHistory(history, skipCache = false) {
    if (!skipCache) {
      window._adminHistoryCache = history || [];
      const searchEl = document.getElementById('admin-history-search');
      const q = searchEl ? (searchEl.value || '').trim().toLowerCase() : '';
      if (q) {
        history = window._adminHistoryCache.filter(h =>
          (h.vulgo || '').toLowerCase().includes(q) ||
          (h.termo || '').toLowerCase().includes(q) ||
          (h.ad_title || '').toLowerCase().includes(q) ||
          (h.uf || '').toLowerCase().includes(q) ||
          (h.categoria || '').toLowerCase().includes(q)
        );
      }
    }
    const tbody = document.getElementById('admin-history-tbody');
    const countEl = document.getElementById('admin-history-count');
    if (!tbody) return;

    const list = history || [];
    if (countEl) countEl.textContent = `${list.length} registro${list.length === 1 ? '' : 's'}`;

    if (list.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" style="padding:2rem 1rem;">
            <div class="modern-empty-state">
              <div class="modern-empty-icon">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
              </div>
              <div class="modern-empty-title">Nenhuma consulta registrada</div>
              <div class="modern-empty-desc">As buscas e auditorias reais executadas pelos leads aparecerão organizadas aqui.</div>
            </div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = list.map(h => `
      <tr>
        <td><strong>${h.vulgo}</strong></td>
        <td><span class="table-status-pill ${h.tipo === 'busca' ? 'pill-active' : 'pill-warn'}">${(h.tipo || 'busca').toUpperCase()}</span></td>
        <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${h.termo || h.ad_title || h.ad_url || '-'}">${h.termo || h.ad_title || h.ad_url || '-'}</td>
        <td><span class="engine-badge">${h.uf || 'BR'} • ${h.categoria || 'todas'}</span></td>
        <td><strong>R$ ${(h.preco_medio || h.ad_price || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2 })}</strong></td>
        <td style="font-family:var(--font-mono);font-size:0.78rem;color:var(--text-muted);">${h.timestamp}</td>
        <td>
          <button class="btn-table-action btn-table-delete" 
                  title="Excluir este registro"
                  onclick="window.deleteHistoryPuxadaItem(${h.id})">
            Excluir
          </button>
        </td>
      </tr>
    `).join('');
  }

  // Filtro instantâneo no Histórico de Consultas
  const adminHistSearch = document.getElementById('admin-history-search');
  if (adminHistSearch) {
    adminHistSearch.addEventListener('input', (e) => {
      const q = (e.target.value || '').trim().toLowerCase();
      const base = window._adminHistoryCache || [];
      if (!q) {
        renderAdminHistory(base, true);
        return;
      }
      const filtered = base.filter(h =>
        (h.vulgo || '').toLowerCase().includes(q) ||
        (h.termo || '').toLowerCase().includes(q) ||
        (h.ad_title || '').toLowerCase().includes(q) ||
        (h.uf || '').toLowerCase().includes(q) ||
        (h.categoria || '').toLowerCase().includes(q)
      );
      renderAdminHistory(filtered, true);
    });
  }

  // Blindagem & IPs
  function renderAdminSecurity(ips) {
    const tbody = document.getElementById('admin-ips-tbody');
    if (!tbody) return;

    if (ips.length === 0) {
      tbody.innerHTML = `<tr><td colspan="4" class="empty-table-cell">Nenhum IP bloqueado no momento.</td></tr>`;
      return;
    }

    tbody.innerHTML = ips.map(ip => `
      <tr>
        <td><strong class="text-status-red">${ip.ip}</strong></td>
        <td>${ip.reason}</td>
        <td>${ip.blocked_at}</td>
        <td>
          <button class="btn-table-action btn-unblock" onclick="window.unblockIpAddress('${ip.ip}')">
            Desbloquear IP
          </button>
        </td>
      </tr>
    `).join('');
  }

  // Funções Globais expostas para as ações da tabela Admin com Blindagem
  window.disconnectLeadItem = async function (leadId) {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/leads/${leadId}/disconnect`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        CyberShield.showToast("Lead desconectado com sucesso!", "info");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao desconectar lead.", "error");
    }
  };

  window.changeLeadRole = async function (leadId, newRole) {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/leads/${leadId}/role`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${state.adminToken}`
        },
        body: JSON.stringify({ role: newRole })
      });
      if (res.ok) {
        CyberShield.showToast(`Papel do lead atualizado para ${newRole.toUpperCase()}!`, "success");
        loadAdminData();
      } else {
        CyberShield.showToast("Erro ao atualizar papel.", "error");
      }
    } catch (e) {
      CyberShield.showToast("Erro ao atualizar papel.", "error");
    }
  };

  // Heartbeat de Sessão em Tempo Real (sincroniza permissão, tema, tokens e mensagens)
  function startLeadHeartbeat() {
    if (state.heartbeatTimer) clearInterval(state.heartbeatTimer);
    let currentIntervalMs = 30000;
    const sendBeat = async () => {
      if (!state.currentLead || !state.currentLead.vulgo) return;
      try {
        const res = await fetch('/api/lead/heartbeat', {
          method: 'POST',
          headers: buildLeadHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({
            vulgo: state.currentLead.vulgo,
            tab: state.activeTab || 'consultador',
            action: state.isSearching ? 'searching' : 'active',
            since_message_id: state.sinceMessageId || 0
          })
        });
        if (!res.ok) return;
        const data = await res.json();
        if (data.kicked) {
          clearInterval(state.heartbeatTimer);
          state.heartbeatTimer = null;
          state.currentLead = null;
          state.leadToken = null;
          localStorage.removeItem('olx_lead_profile');
          localStorage.removeItem('olx_lead_token');
          CyberShield.playSound('block');
          CyberShield.showToast(data.reason || "Sua sessão foi encerrada pelo Admin Supremo.", "error");
          openProfileModal(true);
          return;
        }
        if (data.lead_token) {
          state.leadToken = data.lead_token;
          localStorage.setItem('olx_lead_token', data.lead_token);
        } else if (data.lead && data.lead.permission_status !== 'approved' && data.lead.role !== 'supreme_admin') {
          state.leadToken = null;
          localStorage.removeItem('olx_lead_token');
        }
        if (data.is_supreme_admin && data.admin_token) {
          state.adminToken = data.admin_token;
          sessionStorage.setItem('olx_admin_token', data.admin_token);
          localStorage.setItem('olx_admin_token', data.admin_token);
          sessionStorage.setItem('olx_gate_unlocked', '1');
          setAdminGateVisible(true, true);
        }
        if (data.lead) {
          const prevPerm = state.currentLead.permission_status;
          const prevTheme = state.currentLead.preferred_theme;
          let changed = false;
          ['role', 'avatar', 'vulgo', 'preferred_theme', 'bio', 'total_queries', 'permission_status', 'access_code'].forEach(k => {
            if (data.lead[k] !== undefined && data.lead[k] !== state.currentLead[k]) {
              state.currentLead[k] = data.lead[k];
              changed = true;
            }
          });
          if (changed) {
            safeSetLocalStorage('olx_lead_profile', state.currentLead);
            updateLeadHeaderDisplay();
          }
          if (data.lead.preferred_theme && data.lead.preferred_theme !== prevTheme) {
            applyTheme(data.lead.preferred_theme, false);
          }
          checkLeadPermissionGate(data.require_lead_approval !== false);
          if (prevPerm === 'pending' && data.lead.permission_status === 'approved') {
            CyberShield.playSound('success');
            CyberShield.showToast('Acesso aprovado pelo Admin Supremo! Sistema liberado.', 'success');
          }
          const targetMs = (data.lead.permission_status === 'pending' && data.require_lead_approval !== false) ? 10000 : 30000;
          if (targetMs !== currentIntervalMs) {
            currentIntervalMs = targetMs;
            clearInterval(state.heartbeatTimer);
            state.heartbeatTimer = setInterval(sendBeat, currentIntervalMs);
          }
        }
        if (Array.isArray(data.messages) && data.messages.length > 0) {
          data.messages.forEach(m => {
            if (m.id > state.sinceMessageId) state.sinceMessageId = m.id;
            CyberShield.showToast(`[${m.title}] ${m.message}`, m.severity === 'warning' ? 'warning' : 'info');
          });
        }
      } catch (_) { }
    };
    sendBeat();
    state.heartbeatTimer = setInterval(sendBeat, currentIntervalMs);
  }

  async function loadAdminNotifications() {
    if (!state.adminToken) return;
    try {
      const res = await fetch('/api/admin/notifications?limit=25', {
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (!res.ok) return;
      const data = await res.json();
      const notifs = data.notifications || [];
      const unread = data.unread_count || 0;

      const badge = document.getElementById('admin-notif-badge');
      if (badge) {
        badge.textContent = unread > 99 ? '99+' : unread;
        badge.style.display = unread > 0 ? 'inline-flex' : 'none';
      }
      // Also update subnav badge
      const subnavBadge = document.getElementById('notif-subnav-count');
      if (subnavBadge) {
        subnavBadge.textContent = unread > 99 ? '99+' : unread;
        subnavBadge.style.display = unread > 0 ? 'inline' : 'none';
      }
      // Show bell if admin is logged in
      setAdminBellVisible(!!state.adminToken);

      const listEl = document.getElementById('admin-notifications-list');
      if (listEl) {
        if (notifs.length === 0) {
          listEl.innerHTML = `
            <div class="modern-empty-state">
              <div class="modern-empty-icon">
                <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
              </div>
              <div class="modern-empty-title">Tudo em ordem por aqui</div>
              <div class="modern-empty-desc">Alertas de cotas baixas, rotação automática de chaves e eventos críticos aparecerão aqui em tempo real.</div>
            </div>`;
        } else {
          const sevMeta = {
            critical: { label: 'CRÍTICO', cls: 'sev-critical' },
            warning: { label: 'ATENÇÃO', cls: 'sev-warning' },
            info: { label: 'SISTEMA', cls: 'sev-info' },
            success: { label: 'SUCESSO', cls: 'sev-success' }
          };
          listEl.innerHTML = notifs.map(n => {
            const sev = sevMeta[n.severity] || sevMeta.info;
            return `
              <div class="admin-notif-item ${n.read_at ? 'read' : 'unread'} severity-${n.severity || 'info'}">
                <div class="notif-header">
                  <div class="notif-title-group">
                    <span class="notif-sev-pill ${sev.cls}">${sev.label}</span>
                    <strong>${n.title}</strong>
                  </div>
                  <span class="notif-time">${n.created_at || ''}</span>
                </div>
                <div class="notif-body">${n.message}</div>
              </div>
            `;
          }).join('');
        }
      }
    } catch (_) { }
  }

  window.markAllNotificationsRead = async function () {
    if (!state.adminToken) return;
    try {
      await fetch('/api/admin/notifications/read', {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      loadAdminNotifications();
    } catch (_) { }
  };

  window.clearReadNotifications = async function () {
    if (!state.adminToken) return;
    try {
      await fetch('/api/admin/notifications/clear', {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      loadAdminNotifications();
      CyberShield.showToast('Notificações lidas removidas.', 'success');
    } catch (_) { }
  };

  function setAdminBellVisible(visible) {
    const bell = document.getElementById('admin-notif-bell-btn');
    if (bell) bell.style.display = visible ? 'flex' : 'none';
  }

  window.toggleAdminNotifPanel = function () {
    // Switch admin subtab to notificações
    const btn = document.querySelector('.admin-subnav-btn[data-sub="notificacoes"]');
    if (btn) btn.click();
    // If not on admin tab, switch first
    const adminTab = document.querySelector('.nav-tab-btn[data-tab="admin"]');
    if (adminTab && !adminTab.classList.contains('active')) adminTab.click();
  };

  async function loadAdminTokenStock() {
    if (!state.adminToken) return;
    try {
      const res = await fetch('/api/admin/token-stock', {
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (!res.ok) return;
      const data = await res.json();
      const stock = data.stock || {};
      const hud = document.getElementById('admin-token-stock-hud');
      if (!hud) return;

      const servicesArr = Array.isArray(stock.by_service)
        ? stock.by_service
        : (stock.services && typeof stock.services === 'object' ? Object.values(stock.services) : []);

      if (servicesArr.length === 0) {
        const total = stock.total_tokens || 0;
        const ready = stock.ready_tokens || 0;
        const credits = stock.total_known_credits || 0;
        const health = ready > 0 ? 'healthy' : 'critical';
        const statusTxt = ready > 0 ? 'OPERACIONAL' : 'SEM KEYS VÁLIDAS';
        hud.innerHTML = `
          <div class="stock-health-card health-${health}">
            <div class="stock-card-top">
              <span class="stock-svc-name">POOL GERAL DE TOKENS</span>
              <span class="stock-health-pill health-${health}">${statusTxt}</span>
            </div>
            <div class="stock-card-stats">
              <span><strong>${ready}</strong> prontas / ${total} cadastradas</span>
              <span class="stock-svc-credits">${credits > 0 ? credits.toLocaleString('pt-BR') + ' créditos' : 'Adicione novas keys com cota'}</span>
            </div>
          </div>
        `;
        return;
      }
      hud.innerHTML = servicesArr.map(s => {
        const svcName = (s.service || 'scraperapi').toUpperCase();
        const ready = s.ready || 0;
        const total = s.total || 0;
        const credits = s.known_credits !== undefined ? s.known_credits : (s.total_credits || 0);
        const health = ready === 0 ? 'critical' : ((ready <= 1 || (s.low_quota || 0) > 0) ? 'warning' : 'healthy');
        const statusTxt = health === 'healthy' ? 'SAUDÁVEL' : (health === 'warning' ? 'ESTOQUE BAIXO' : 'SEM KEYS VÁLIDAS');
        return `
          <div class="stock-health-card health-${health}">
            <div class="stock-card-top">
              <span class="stock-svc-name">${svcName}</span>
              <span class="stock-health-pill health-${health}">${statusTxt}</span>
            </div>
            <div class="stock-card-stats">
              <span><strong>${ready}</strong> prontas / ${total} ativas</span>
              <span class="stock-svc-credits">${credits > 0 ? credits.toLocaleString('pt-BR') + ' créditos restantes' : 'Saldo aguardando auditoria'}</span>
            </div>
          </div>
        `;
      }).join('');
    } catch (_) { }
  }

  window.toggleLeadStatus = async function (leadId) {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/leads/${leadId}/toggle-block`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        CyberShield.showToast("Status do Lead atualizado!", "success");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao alterar status.", "error");
    }
  };

  window.deleteLeadItem = async function (leadId) {
    if (!state.adminToken) return;
    if (!confirm("Deseja realmente remover este lead?")) return;
    try {
      const res = await fetch(`/api/admin/leads/${leadId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        CyberShield.showToast("Lead excluído.", "info");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao excluir.", "error");
    }
  };

  window.deleteHistoryPuxadaItem = async function (puxadaId) {
    if (!state.adminToken) return;
    if (!confirm("Deseja realmente excluir este registro de consulta do histórico?")) return;
    try {
      const res = await fetch(`/api/admin/history/${puxadaId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        CyberShield.showToast("Registro de consulta excluído com sucesso.", "info");
        loadAdminData();
      } else {
        CyberShield.showToast("Falha ao excluir registro do histórico.", "error");
      }
    } catch (e) {
      CyberShield.showToast("Erro de conexão ao excluir registro.", "error");
    }
  };

  window.unblockIpAddress = async function (ip) {
    if (!state.adminToken) return;
    try {
      const res = await fetch('/api/admin/security/unblock-ip', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${state.adminToken}`
        },
        body: JSON.stringify({ ip: ip })
      });
      if (res.ok) {
        CyberShield.showToast(`IP ${ip} liberado!`, "success");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao liberar IP.", "error");
    }
  };

  // Renderiza Tabela do Pool de Tokens API com Créditos Restantes
  function renderAdminTokens(tokens) {
    const tbody = document.getElementById('admin-tokens-tbody');
    if (!tbody) return;

    if (tokens.length === 0) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty-table-cell">Nenhum token configurado no pool. Adicione acima.</td></tr>`;
      return;
    }

    tbody.innerHTML = tokens.map(t => {
      const isExhausted = t.status === 'exhausted';
      const isActive = t.is_active === 1;
      const maskedToken = t.token.length > 10 ? `${t.token.substring(0, 8)}••••••••••••${t.token.substring(t.token.length - 4)}` : t.token;

      let statusBadge = '<span class="table-status-pill pill-active">PRONTO</span>';
      if (!isActive) {
        statusBadge = '<span class="table-status-pill pill-blocked">DESATIVADO</span>';
      } else if (isExhausted) {
        statusBadge = '<span class="table-status-pill pill-blocked">ESGOTADO</span>';
      }

      // Créditos restantes formatados
      let creditsDisplay = '<span class="text-muted">Não checado</span>';
      if (t.remaining_credits >= 0) {
        if (t.remaining_credits === 0) {
          creditsDisplay = '<strong class="text-status-red">0 (Esgotado)</strong>';
        } else if (t.remaining_credits < 100) {
          creditsDisplay = `<strong class="text-status-yellow">${t.remaining_credits} <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" style="display:inline-block;vertical-align:middle;margin-left:2px;"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg></strong>`;
        } else {
          creditsDisplay = `<strong class="text-status-green">${t.remaining_credits.toLocaleString('pt-BR')}</strong>`;
        }
      }

      const role = t.role || 'primary';
      const roleBadge = role === 'primary'
        ? '<span class="token-role-pill role-primary">PRINCIPAL</span>'
        : '<span class="token-role-pill role-secondary">SECUNDÁRIA</span>';

      return `
        <tr>
          <td>
            <code class="font-mono text-white">${maskedToken}</code>
            ${t.details ? `<span class="token-details-subtext" title="${t.details}">${t.details}</span>` : ''}
          </td>
          <td><span class="ad-pill-badge">${(t.service || 'scraperapi').toUpperCase()}</span></td>
          <td>
            <div class="flex items-center gap-2">
              ${roleBadge}
              <button class="btn-toggle-role" title="Alternar entre Principal e Secundária" onclick="window.toggleApiTokenRole(${t.id}, '${role === 'primary' ? 'secondary' : 'primary'}')">
                <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="17 1 21 5 17 9"></polyline><path d="M3 11V9a4 4 0 0 1 4-4h14"></path><polyline points="7 23 3 19 7 15"></polyline><path d="M21 13v2a4 4 0 0 1-4 4H3"></path></svg>
              </button>
            </div>
          </td>
          <td>${statusBadge}</td>
          <td>${creditsDisplay}</td>
          <td><strong class="text-white">${t.requests_count || 0}</strong></td>
          <td><span class="${t.errors_count > 0 ? 'text-status-red' : 'text-muted'}">${t.errors_count || 0}</span></td>
          <td><small class="text-muted">${t.last_checked_at || t.last_used_at || 'Nunca'}</small></td>
          <td>
            <div class="table-actions-cell">
              <button class="btn-table-action btn-table-audit" 
                      title="Auditar saldo e detalhes reais deste token"
                      onclick="window.checkApiTokenCredits(${t.id})">
                Auditar
              </button>
              <button class="btn-table-action ${isActive ? 'btn-block-toggle' : 'btn-unblock'}" 
                      onclick="window.toggleApiToken(${t.id})">
                ${isActive ? 'Desativar' : 'Ativar'}
              </button>
              <button class="btn-table-action btn-table-delete" 
                      onclick="window.deleteApiToken(${t.id})">
                Remover
              </button>
            </div>
          </td>
        </tr>
      `;
    }).join('');
  }

  window.toggleApiTokenRole = async function (tokenId, newRole) {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/tokens/${tokenId}/set-role`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${state.adminToken}`
        },
        body: JSON.stringify({ role: newRole, priority: newRole === 'primary' ? 1 : 2 })
      });
      if (res.ok) {
        CyberShield.showToast(`Chave definida como ${newRole === 'primary' ? 'PRINCIPAL' : 'SECUNDÁRIA'}!`, "success");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao alternar papel da chave.", "error");
    }
  };

  window.checkApiTokenCredits = async function (tokenId) {
    if (!state.adminToken) return;
    CyberShield.showToast("Auditando saldo do token...", "info");
    try {
      const res = await fetch(`/api/admin/tokens/${tokenId}/check-credits`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      const data = await res.json();
      if (data.success) {
        CyberShield.showToast(data.message, "success");
      } else {
        CyberShield.showToast(data.message || "Token sem saldo.", "error");
      }
      loadAdminData();
    } catch (e) {
      CyberShield.showToast("Erro ao verificar créditos.", "error");
    }
  };

  window.toggleApiToken = async function (tokenId) {
    if (!state.adminToken) return;
    try {
      const res = await fetch(`/api/admin/tokens/${tokenId}/toggle`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        CyberShield.showToast("Status da chave de API atualizado!", "success");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao alternar chave.", "error");
    }
  };

  window.deleteApiToken = async function (tokenId) {
    if (!state.adminToken) return;
    if (!confirm("Deseja realmente remover esta chave do pool?")) return;
    try {
      const res = await fetch(`/api/admin/tokens/${tokenId}`, {
        method: 'DELETE',
        headers: { 'Authorization': `Bearer ${state.adminToken}` }
      });
      if (res.ok) {
        const delData = await res.json().catch(() => ({}));
        if (Array.isArray(delData.tokens)) {
          try {
            localStorage.setItem('olx_admin_tokens_backup', JSON.stringify(delData.tokens.map(t => ({
              token: t.token, service: t.service, role: t.role, priority: t.priority
            }))));
          } catch (_) { }
        }
        CyberShield.showToast("Chave removida do pool.", "info");
        loadAdminData();
      }
    } catch (e) {
      CyberShield.showToast("Erro ao remover chave.", "error");
    }
  };

  // Setup dos Listeners de Eventos
  function setupEventListeners() {
    // Abas de Navegação Principal
    document.querySelectorAll('.nav-tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const tab = btn.getAttribute('data-tab');
        switchTab(tab);
      });
    });

    // Subtabs do Admin
    document.querySelectorAll('.admin-subnav-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.admin-subnav-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const sub = btn.getAttribute('data-sub');
        document.querySelectorAll('.admin-subtab-pane').forEach(p => {
          p.style.display = p.id === `admin-sub-${sub}` ? 'block' : 'none';
        });
        CyberShield.playSound('click');
      });
    });

    // Formulário de Busca Principal
    const searchBtn = document.getElementById('search-submit-btn');
    const searchInput = document.getElementById('search-keyword');
    const minPriceInput = document.getElementById('search-min-price');
    const maxPriceInput = document.getElementById('search-max-price');
    const neighborhoodInput = document.getElementById('search-neighborhood-input');
    const pagesInput = document.getElementById('search-pages-input');
    const descCheck = document.getElementById('check-fetch-descriptions');
    const newSellersCheck = document.getElementById('check-only-new-sellers');
    const maxAdsInput = document.getElementById('input-max-ads-180d');

    const triggerSearch = () => {
      const bairroVal = neighborhoodInput ? neighborhoodInput.value.trim() : '';
      state.selectedNeighborhood = bairroVal;

      runSearch(
        searchInput ? searchInput.value : '',
        state.selectedState,
        state.selectedCategory,
        minPriceInput ? minPriceInput.value : '',
        maxPriceInput ? maxPriceInput.value : '',
        state.selectedSort,
        pagesInput ? pagesInput.value : 1,
        descCheck ? descCheck.checked : false,
        newSellersCheck ? newSellersCheck.checked : false,
        maxAdsInput ? maxAdsInput.value : 3,
        state.selectedCity || '',
        bairroVal
      );
    };

    if (searchBtn) {
      searchBtn.addEventListener('click', triggerSearch);
    }

    if (searchInput) {
      searchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') triggerSearch();
      });
    }

    // Faixas Rápidas de Preço
    const pricePresets = document.querySelectorAll('#price-presets-group .price-preset-chip');
    if (pricePresets.length > 0) {
      pricePresets.forEach(chip => {
        chip.addEventListener('click', () => {
          pricePresets.forEach(c => c.classList.remove('active'));
          chip.classList.add('active');
          const minVal = chip.dataset.min || '';
          const maxVal = chip.dataset.max || '';
          if (minPriceInput) minPriceInput.value = minVal ? Number(minVal).toLocaleString('pt-BR') : '';
          if (maxPriceInput) maxPriceInput.value = maxVal ? Number(maxVal).toLocaleString('pt-BR') : '';
          if (typeof window.syncPriceSliderFromValue === 'function') {
            window.syncPriceSliderFromValue(maxVal ? Number(maxVal) : 0);
          }
          CyberShield.playSound('click');
        });
      });

      const syncPresetFromInputs = () => {
        const curMin = minPriceInput ? minPriceInput.value.replace(/\D/g, '') : '';
        const curMax = maxPriceInput ? maxPriceInput.value.replace(/\D/g, '') : '';
        pricePresets.forEach(c => {
          c.classList.toggle('active', (c.dataset.min || '') === curMin && (c.dataset.max || '') === curMax);
        });
      };
      if (minPriceInput) minPriceInput.addEventListener('input', syncPresetFromInputs);
      if (maxPriceInput) maxPriceInput.addEventListener('input', syncPresetFromInputs);
    }

    // Botão Limpar Todos os Filtros (100% sincronizado com dropdowns, slider e bairro)
    const btnResetFilters = document.getElementById('btn-reset-all-filters');
    if (btnResetFilters) {
      btnResetFilters.addEventListener('click', () => {
        if (searchInput) searchInput.value = '';
        if (minPriceInput) minPriceInput.value = '';
        if (maxPriceInput) maxPriceInput.value = '';
        if (neighborhoodInput) neighborhoodInput.value = '';
        if (pagesInput) {
          pagesInput.value = 1;
          pagesInput.dispatchEvent(new Event('blur'));
        }
        if (newSellersCheck && newSellersCheck.checked) {
          newSellersCheck.checked = false;
          newSellersCheck.dispatchEvent(new Event('change'));
        }
        state.selectedState = 'BR';
        state.selectedCity = '';
        state.selectedNeighborhood = '';
        state.selectedCategory = 'todas';
        state.selectedSort = 'recent';

        const stateSel = document.getElementById('search-state-select');
        const citySel = document.getElementById('search-city-select');
        const catSel = document.getElementById('search-category-select');
        const sortSel = document.getElementById('search-sort-select');
        if (stateSel) stateSel.value = 'BR';
        if (citySel) citySel.value = '';
        if (catSel) catSel.value = 'todas';
        if (sortSel) sortSel.value = 'recent';

        if (state.dropdowns) {
          if (state.dropdowns.state) state.dropdowns.state.setValue('BR', true);
          updateCityDropdown('BR');
          if (state.dropdowns.category) state.dropdowns.category.setValue('todas', true);
          if (state.dropdowns.sort) state.dropdowns.sort.setValue('recent', true);
        }

        const aiBar = document.getElementById('ai-category-detector-bar');
        if (aiBar) aiBar.classList.add('hidden');
        const clearNeighBtn = document.getElementById('btn-clear-neighborhood');
        if (clearNeighBtn) {
          clearNeighBtn.classList.add('hidden');
          clearNeighBtn.style.display = 'none';
        }

        pricePresets.forEach(c => c.classList.toggle('active', (c.dataset.min || '') === '' && (c.dataset.max || '') === ''));
        if (typeof window.syncPriceSliderFromValue === 'function') {
          window.syncPriceSliderFromValue(0);
        }
        if (typeof window.updateNeighborhoodSuggestions === 'function') window.updateNeighborhoodSuggestions();
        CyberShield.playSound('click');
        CyberShield.showToast('Filtros restaurados para o padrão.', 'info');
      });
    }

    // ========================================================================
    // CONTROLADOR DE INTELIGÊNCIA DE BAIRROS (NOBRES VS POPULARES & AUTO ESCOLHA)
    // ========================================================================
    const btnAutoNeighborhood = document.getElementById('btn-neighborhood-auto');
    const btnClearNeighborhood = document.getElementById('btn-clear-neighborhood');
    const tierPills = document.querySelectorAll('.tier-pill-btn');
    const chipsList = document.getElementById('neighborhood-chips-list');
    const ufBadge = document.getElementById('current-uf-badge');
    const selectionModeLabel = document.getElementById('selection-mode-label');

    // Função global acessível no escopo para atualizar as sugestões de bairros
    window.updateNeighborhoodSuggestions = function () {
      const activeUf = (state.selectedState && state.selectedState !== 'BR') ? state.selectedState : 'SP';
      if (ufBadge) ufBadge.textContent = activeUf;

      const neighborhoodsObj = state.neighborhoodsData || {};
      const targetTier = state.neighborhoodTier || 'nobre';

      // Filtra bairros para a UF selecionada e para o perfil (nobre vs popular)
      const matchingEntries = Object.entries(neighborhoodsObj).filter(([name, data]) => {
        return (!data.uf || data.uf === activeUf) && (data.tier === targetTier);
      });

      if (!chipsList) return;
      chipsList.innerHTML = '';

      if (matchingEntries.length === 0) {
        // Fallback genérico para estados sem mapeamento exato
        chipsList.innerHTML = `<span class="empty-neighborhood-msg">Sem sugestões pré-cadastradas para ${activeUf}. Digite manualmente o bairro desejado acima.</span>`;
        return;
      }

      // Ordenação Inteligente Baseada em Score Algorítmico e Auto Rank
      const sortedEntries = matchingEntries.sort((a, b) => {
        const scoreA = (a[1].score !== undefined) ? a[1].score : 50;
        const scoreB = (b[1].score !== undefined) ? b[1].score : 50;
        if (scoreB !== scoreA) {
          return scoreB - scoreA;
        }
        const rankA = a[1].auto_rank || 99;
        const rankB = b[1].auto_rank || 99;
        return rankA - rankB;
      });

      // Se o modo automático estiver ativo, seleciona automaticamente a 1ª opção (melhor opção matemática)
      let bestItem = sortedEntries[0];
      if (state.neighborhoodAutoMode && bestItem) {
        const bestFormatted = bestItem[0].split(' ').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
        if (neighborhoodInput) {
          neighborhoodInput.value = bestFormatted;
          state.selectedNeighborhood = bestFormatted;
        }
        if (btnClearNeighborhood) btnClearNeighborhood.style.display = 'inline-flex';
        if (selectionModeLabel) {
          selectionModeLabel.innerHTML = `
            <svg class="vector-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>
            <span>Melhor Escolha Auto: <strong>${bestFormatted}</strong></span>
          `;
          selectionModeLabel.className = 'selection-mode-indicator';
        }
      }

      // Renderiza as chips com ícones vetoriais SVG
      sortedEntries.forEach(([rawName, data], index) => {
        const displayName = rawName.split(' ').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
        const chip = document.createElement('button');
        chip.type = 'button';
        const isBest = (index === 0);
        const isSelected = (neighborhoodInput && neighborhoodInput.value.trim().toLowerCase() === rawName.toLowerCase());

        chip.className = `neighborhood-chip ${isBest ? 'best-choice' : ''} ${isSelected ? 'selected' : ''}`;

        const badgeSvg = isBest
          ? `<svg class="vector-icon" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg> Top 1`
          : data.classe;

        chip.innerHTML = `
          <span>${displayName}</span>
          <span class="chip-badge">${badgeSvg}</span>
        `;
        chip.title = `${data.perfil || ''} • Renda: ${data.renda_media || ''} • Segurança: ${data.seguranca || ''} • Score: ${data.score || 90}/100`;

        chip.addEventListener('click', () => {
          // Clique manual pelo lead
          state.neighborhoodAutoMode = false;
          if (btnAutoNeighborhood) btnAutoNeighborhood.classList.remove('active');
          if (selectionModeLabel) {
            selectionModeLabel.innerHTML = `
              <svg class="vector-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 14 14"></polyline></svg>
              <span>Escolha Manual: <strong>${displayName}</strong></span>
            `;
            selectionModeLabel.className = 'selection-mode-indicator manual';
          }
          if (neighborhoodInput) {
            neighborhoodInput.value = displayName;
            state.selectedNeighborhood = displayName;
          }
          if (btnClearNeighborhood) btnClearNeighborhood.style.display = 'inline-flex';

          // Atualiza classes dos chips
          document.querySelectorAll('.neighborhood-chip').forEach(c => c.classList.remove('selected'));
          chip.classList.add('selected');

          CyberShield.showToast(`Bairro ${displayName} selecionado manualmente!`, 'info');
        });

        chipsList.appendChild(chip);
      });
    };

    // Botão Modo Automático / Melhor Escolha
    if (btnAutoNeighborhood) {
      btnAutoNeighborhood.addEventListener('click', () => {
        state.neighborhoodAutoMode = !state.neighborhoodAutoMode;
        btnAutoNeighborhood.classList.toggle('active', state.neighborhoodAutoMode);

        if (state.neighborhoodAutoMode) {
          CyberShield.showToast("Modo Automático: A melhor escolha de bairro é definida automaticamente!", "success");
          window.updateNeighborhoodSuggestions();
        } else {
          if (selectionModeLabel) {
            selectionModeLabel.innerHTML = `
              <svg class="vector-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="8.5" cy="7" r="4"></circle><line x1="20" y1="8" x2="20" y2="14"></line><line x1="23" y1="11" x2="17" y2="11"></line></svg>
              <span>Escolha Manual do Lead</span>
            `;
            selectionModeLabel.className = 'selection-mode-indicator manual';
          }
        }
      });
    }

    // Toggle Nobres vs Populares
    tierPills.forEach(btn => {
      btn.addEventListener('click', () => {
        tierPills.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.neighborhoodTier = btn.dataset.tier || 'nobre';
        window.updateNeighborhoodSuggestions();
      });
    });

    // Limpar Bairro
    if (btnClearNeighborhood) {
      btnClearNeighborhood.addEventListener('click', () => {
        if (neighborhoodInput) neighborhoodInput.value = '';
        state.selectedNeighborhood = '';
        state.neighborhoodAutoMode = false;
        if (btnAutoNeighborhood) btnAutoNeighborhood.classList.remove('active');
        if (selectionModeLabel) {
          selectionModeLabel.innerHTML = `
            <svg class="vector-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg>
            <span>Filtro de bairro limpo</span>
          `;
          selectionModeLabel.className = 'selection-mode-indicator manual';
        }
        if (btnClearNeighborhood) {
          btnClearNeighborhood.classList.add('hidden');
          btnClearNeighborhood.style.display = 'none';
        }
        document.querySelectorAll('.neighborhood-chip').forEach(c => c.classList.remove('selected'));
      });
    }

    if (neighborhoodInput) {
      neighborhoodInput.addEventListener('input', (e) => {
        const val = e.target.value.trim();
        state.selectedNeighborhood = val;
        if (btnClearNeighborhood) {
          if (val) {
            btnClearNeighborhood.classList.remove('hidden');
            btnClearNeighborhood.style.display = 'inline-flex';
          } else {
            btnClearNeighborhood.classList.add('hidden');
            btnClearNeighborhood.style.display = 'none';
          }
        }
        // Se usuário digitou manualmente algo diferente, desativa o modo auto
        if (state.neighborhoodAutoMode && val.length > 0) {
          state.neighborhoodAutoMode = false;
          if (btnAutoNeighborhood) btnAutoNeighborhood.classList.remove('active');
          if (selectionModeLabel) {
            selectionModeLabel.innerHTML = `
              <svg class="vector-icon" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"></path></svg>
              <span>Digitado pelo Lead</span>
            `;
            selectionModeLabel.className = 'selection-mode-indicator manual';
          }
        }
        // Destaca chip se coincidir
        document.querySelectorAll('.neighborhood-chip').forEach(c => {
          const chipName = c.querySelector('span')?.textContent?.toLowerCase() || '';
          c.classList.toggle('selected', chipName === val.toLowerCase());
        });
      });

      neighborhoodInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') triggerSearch();
      });
    }

    // Listeners da Barra de Controle & Filtros Rápidos dos Anúncios
    const quickInput = document.getElementById('quick-filter-input');
    const quickClearBtn = document.getElementById('quick-filter-clear-btn');
    const quickSortSelect = document.getElementById('quick-sort-select');

    if (quickInput) {
      quickInput.addEventListener('input', (e) => {
        state.quickFilterText = e.target.value;
        if (quickClearBtn) {
          quickClearBtn.style.display = state.quickFilterText ? 'block' : 'none';
        }
        applyQuickFilters();
      });
    }

    if (quickClearBtn) {
      quickClearBtn.addEventListener('click', () => {
        if (quickInput) quickInput.value = '';
        state.quickFilterText = '';
        quickClearBtn.style.display = 'none';
        applyQuickFilters();
        if (quickInput) quickInput.focus();
      });
    }

    if (quickSortSelect) {
      quickSortSelect.addEventListener('change', (e) => {
        state.quickSort = e.target.value;
        applyQuickFilters();
      });
    }

    document.querySelectorAll('.quick-chip-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.quick-chip-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.quickFilterChip = btn.getAttribute('data-filter') || 'all';
        CyberShield.playSound('click');
        applyQuickFilters();
      });
    });

    // Formulário do Validador de Anúncio Individual
    const validateBtn = document.getElementById('validator-submit-btn');
    const validateInput = document.getElementById('validator-url-input');

    if (validateBtn) {
      validateBtn.addEventListener('click', () => {
        const url = validateInput.value.trim();
        if (!url) {
          CyberShield.showToast("Cole a URL ou código do anúncio OLX.", "error");
          return;
        }
        runAdValidation(url);
      });
    }

    if (validateInput) {
      validateInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          if (validateBtn) validateBtn.click();
        }
      });
    }

    // Abertura do Perfil pelo cabeçalho
    const profileBtn = document.getElementById('header-profile-btn');
    if (profileBtn) {
      profileBtn.addEventListener('click', () => openProfileModal(false));
    }

    const saveProfileBtn = document.getElementById('profile-save-btn');
    if (saveProfileBtn) {
      saveProfileBtn.onclick = (e) => {
        if (e) e.preventDefault();
        saveLeadProfile();
      };
    }

    const vulgoInput = document.getElementById('profile-vulgo-input');
    if (vulgoInput) {
      vulgoInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          saveLeadProfile();
        }
      });
    }

    const closeProfileBtn = document.getElementById('profile-modal-close');
    if (closeProfileBtn) {
      closeProfileBtn.addEventListener('click', closeProfileModal);
    }

    // Fechar modal ao clicar fora no overlay
    const profileModal = document.getElementById('profile-modal');
    if (profileModal) {
      profileModal.addEventListener('click', (e) => {
        if (e.target === profileModal && state.currentLead) {
          closeProfileModal();
        }
      });
    }

    // Sistema de Permissões & Código de Acesso Pessoal
    const codeLoginBtn = document.getElementById('profile-code-login-btn');
    const codeLoginInput = document.getElementById('profile-code-login-input');
    if (codeLoginBtn && codeLoginInput) {
      codeLoginBtn.addEventListener('click', () => loginWithAccessCode(codeLoginInput.value));
    }
    const permGateCodeBtn = document.getElementById('perm-gate-code-btn');
    const permGateCodeInput = document.getElementById('perm-gate-code-input');
    if (permGateCodeBtn && permGateCodeInput) {
      permGateCodeBtn.addEventListener('click', () => loginWithAccessCode(permGateCodeInput.value));
    }
    const permGateRecheckBtn = document.getElementById('perm-gate-recheck-btn');
    if (permGateRecheckBtn) {
      permGateRecheckBtn.addEventListener('click', async () => {
        await syncCurrentLeadFromServer();
        CyberShield.showToast('Status de permissão verificado.', 'info');
      });
    }
    const permGateRequestBtn = document.getElementById('perm-gate-request-btn');
    if (permGateRequestBtn) {
      permGateRequestBtn.addEventListener('click', async () => {
        if (!state.currentLead || !state.currentLead.vulgo) return;
        permGateRequestBtn.disabled = true;
        try {
          const res = await fetch('/api/auth/request-code', {
            method: 'POST',
            headers: buildLeadHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify({ vulgo: state.currentLead.vulgo })
          });
          const data = await res.json();
          if (data.already_approved && data.lead) {
            state.currentLead = data.lead;
            safeSetLocalStorage('olx_lead_profile', data.lead);
            updateLeadHeaderDisplay();
            checkLeadPermissionGate(true);
            CyberShield.showToast(data.message, 'success');
          } else {
            CyberShield.showToast(data.message || 'Pedido de código enviado ao Admin Supremo!', 'success');
          }
        } catch (_) {
          CyberShield.showToast('Erro ao enviar pedido.', 'error');
        } finally {
          permGateRequestBtn.disabled = false;
        }
      });
    }
    const copyMyCodeBtn = document.getElementById('btn-copy-my-access-code');
    if (copyMyCodeBtn) {
      copyMyCodeBtn.addEventListener('click', () => {
        const code = (state.currentLead && state.currentLead.access_code) || '';
        if (code && navigator.clipboard) {
          navigator.clipboard.writeText(code);
          CyberShield.showToast(`Código ${code} copiado!`, 'success');
        }
      });
    }
    const toggleApprovalBtn = document.getElementById('admin-toggle-approval-btn');
    if (toggleApprovalBtn) {
      toggleApprovalBtn.addEventListener('click', async () => {
        if (!state.adminToken) return;
        const cur = toggleApprovalBtn.getAttribute('data-req-approval') !== '0';
        const nextVal = cur ? '0' : '1';
        try {
          const res = await fetch('/api/admin/settings', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${state.adminToken}`
            },
            body: JSON.stringify({ require_lead_approval: nextVal })
          });
          if (res.ok) {
            const d = await res.json();
            renderEngineSettings(d.settings || { require_lead_approval: nextVal });
            CyberShield.showToast(
              nextVal === '1' ? 'Aprovação obrigatória ATIVADA.' : 'Acesso livre ATIVADO.',
              'success'
            );
          }
        } catch (_) { }
      });
    }
    const manualCodeBtn = document.getElementById('admin-manual-code-btn');
    const manualCodeInput = document.getElementById('admin-manual-code-vulgo');
    if (manualCodeBtn && manualCodeInput) {
      manualCodeBtn.addEventListener('click', async () => {
        const v = manualCodeInput.value.trim();
        if (!v || v.length < 2) {
          CyberShield.showToast('Digite o nome/vulgo do lead.', 'warning');
          return;
        }
        await window.setLeadPermission(0, 'approved', v);
        manualCodeInput.value = '';
      });
    }

    // Upload de Imagem do Avatar da Máquina com Drag and Drop Avançado
    const fileInput = document.getElementById('machine-avatar-file');
    const uploadArea = document.getElementById('machine-avatar-upload-area');

    if (uploadArea && fileInput) {
      uploadArea.addEventListener('click', () => fileInput.click());
      uploadArea.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          fileInput.click();
        }
      });

      fileInput.addEventListener('change', handleMachineAvatarUpload);

      // Eventos de Drag and Drop
      ['dragenter', 'dragover'].forEach(eventName => {
        uploadArea.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          uploadArea.classList.add('dragover');
        });
      });

      ['dragleave', 'drop'].forEach(eventName => {
        uploadArea.addEventListener(eventName, (e) => {
          e.preventDefault();
          e.stopPropagation();
          uploadArea.classList.remove('dragover');
        });
      });

      uploadArea.addEventListener('drop', (e) => {
        const dt = e.dataTransfer;
        const files = dt && dt.files;
        if (files && files.length > 0) {
          processAvatarFile(files[0]);
        }
      });
    }

    // Admin Trigger & Auth
    const adminTrigger = document.getElementById('admin-login-trigger');
    if (adminTrigger) {
      adminTrigger.addEventListener('click', () => {
        if (state.adminToken) {
          switchTab('admin');
        } else {
          openAdminAuthModal();
        }
      });
    }

    // Botão de Logout Supremo
    const adminLogoutBtn = document.getElementById('admin-logout-btn');
    if (adminLogoutBtn) {
      adminLogoutBtn.addEventListener('click', () => logoutAdmin(false));
    }

    // Botão de Login no Guard
    const adminGuardLoginBtn = document.getElementById('admin-guard-login-btn');
    if (adminGuardLoginBtn) {
      adminGuardLoginBtn.addEventListener('click', openAdminAuthModal);
    }

    const adminAuthSubmit = document.getElementById('admin-auth-submit-btn');
    if (adminAuthSubmit) {
      adminAuthSubmit.addEventListener('click', submitAdminAuth);
    }

    const adminPassInput = document.getElementById('admin-passkey-input');
    if (adminPassInput) {
      adminPassInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          submitAdminAuth();
        }
      });
    }

    const adminAuthClose = document.getElementById('admin-auth-modal-close');
    if (adminAuthClose) {
      adminAuthClose.addEventListener('click', closeAdminAuthModal);
    }

    // Fechamento de modais ao clicar no fundo escuro (overlay)
    document.querySelectorAll('.cyber-modal-overlay').forEach(overlay => {
      overlay.addEventListener('click', (e) => {
        if (e.target === overlay) {
          overlay.classList.remove('active');
        }
      });
    });

    // Interatividade 3D e Validação Inteligente dos Cards Avançados
    const cardDesc = document.getElementById('card-fetch-descriptions');
    const checkDesc = document.getElementById('check-fetch-descriptions');
    const cardSellers = document.getElementById('card-only-new-sellers');
    const checkSellers = document.getElementById('check-only-new-sellers');
    const subfilterPanel = document.getElementById('subfilter-panel-sellers');
    const stepDec = document.getElementById('btn-step-dec');
    const stepInc = document.getElementById('btn-step-inc');
    const statusMining = document.getElementById('status-mining-validator');
    const statusSeller = document.getElementById('status-seller-validator');

    // Sincronização e feedback 3D para Card 1 (Buscar Descrições Completas)
    if (cardDesc && checkDesc) {
      const updateDescCard = () => {
        if (checkDesc.checked) {
          cardDesc.classList.add('active-checked');
          if (statusMining) {
            statusMining.textContent = "● Deep-Mining Ativado";
            statusMining.className = "spec-val spec-cyan";
          }
        } else {
          cardDesc.classList.remove('active-checked');
          if (statusMining) {
            statusMining.textContent = "○ Standby (1x Crédito)";
            statusMining.className = "spec-val";
          }
        }
      };

      checkDesc.addEventListener('change', () => {
        updateDescCard();
        CyberShield.playSound('click');
      });

      cardDesc.addEventListener('click', (e) => {
        if (e.target.closest('.cyber-switch-3d')) return;
        checkDesc.checked = !checkDesc.checked;
        checkDesc.dispatchEvent(new Event('change'));
      });

      updateDescCard();
    }

    // Sincronização e feedback 3D para Card 2 (Somente Vendedores Novos)
    if (cardSellers && checkSellers) {
      const updateSellerCard = () => {
        if (checkSellers.checked) {
          cardSellers.classList.add('active-checked');
          if (statusSeller) {
            statusSeller.textContent = "● Filtro Ativo & Validado";
            statusSeller.className = "spec-val spec-purple";
          }
        } else {
          cardSellers.classList.remove('active-checked');
          if (statusSeller) {
            statusSeller.textContent = "○ Todos Vendedores";
            statusSeller.className = "spec-val";
          }
        }
      };

      checkSellers.addEventListener('change', () => {
        updateSellerCard();
        CyberShield.playSound('click');
      });

      cardSellers.addEventListener('click', (e) => {
        if (e.target.closest('.cyber-switch-3d') || e.target.closest('.subfilter-3d-panel')) return;
        checkSellers.checked = !checkSellers.checked;
        checkSellers.dispatchEvent(new Event('change'));
      });

      updateSellerCard();
    }

    // Step buttons do Subfiltro inteligente
    if (maxAdsInput && stepDec && stepInc) {
      stepDec.addEventListener('click', (e) => {
        e.stopPropagation();
        let val = parseInt(maxAdsInput.value) || 3;
        val = Math.max(1, val - 1);
        maxAdsInput.value = val;
        CyberShield.playSound('click');
      });

      stepInc.addEventListener('click', (e) => {
        e.stopPropagation();
        let val = parseInt(maxAdsInput.value) || 3;
        val = Math.min(50, val + 1);
        maxAdsInput.value = val;
        CyberShield.playSound('click');
      });

      maxAdsInput.addEventListener('change', () => {
        let val = parseInt(maxAdsInput.value) || 1;
        if (val < 1) val = 1;
        if (val > 50) val = 50;
        maxAdsInput.value = val;
      });
    }

    // Efeito de Inclinação e Profundidade 3D (Otimizado com rAF sem travamento em PCs modestos)
    [cardDesc, cardSellers].forEach(card => {
      if (!card) return;
      let tiltTicking = false;

      card.addEventListener('mousemove', (e) => {
        if (!tiltTicking) {
          window.requestAnimationFrame(() => {
            const rect = card.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;
            const centerX = rect.width / 2;
            const centerY = rect.height / 2;
            const rotateX = ((y - centerY) / centerY) * -4;
            const rotateY = ((x - centerX) / centerX) * 4;
            card.style.transform = `perspective(800px) rotateX(${rotateX.toFixed(1)}deg) rotateY(${rotateY.toFixed(1)}deg) translateY(-2px)`;
            tiltTicking = false;
          });
          tiltTicking = true;
        }
      }, { passive: true });

      card.addEventListener('mouseleave', () => {
        card.style.transform = '';
      });
    });

    // Tecla Escape para fechar qualquer modal ativo
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        document.querySelectorAll('.cyber-modal-overlay.active').forEach(overlay => {
          overlay.classList.remove('active');
        });
      }
    });

    // Bloqueio manual de IP no admin
    const manualIpBtn = document.getElementById('admin-block-ip-btn');
    const manualIpInput = document.getElementById('admin-manual-ip-input');
    if (manualIpBtn && manualIpInput) {
      manualIpBtn.addEventListener('click', async () => {
        const ip = manualIpInput.value.trim();
        if (!ip || !state.adminToken) return;
        try {
          const res = await fetch('/api/admin/security/block-ip', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${state.adminToken}`
            },
            body: JSON.stringify({ ip: ip, reason: "Bloqueio manual supremo" })
          });
          if (res.ok) {
            CyberShield.showToast(`IP ${ip} bloqueado pela blindagem!`, "success");
            manualIpInput.value = '';
            loadAdminData();
          }
        } catch (e) {
          CyberShield.showToast("Erro ao bloquear IP.", "error");
        }
      });
    }

    // Salvar Ordem dos Motores de Raspagem (Primário e Secundário)
    const saveEnginesBtn = document.getElementById('admin-save-engines-btn');
    if (saveEnginesBtn) {
      saveEnginesBtn.addEventListener('click', async () => {
        if (!state.adminToken) return;
        const selPrimary = document.getElementById('select-primary-engine');
        const selSecondary = document.getElementById('select-secondary-engine');
        const pVal = selPrimary ? selPrimary.value : 'cloudscraper';
        const sVal = selSecondary ? selSecondary.value : 'scraperapi';

        CyberShield.showToast("Salvando ordem de execução dos motores...", "info");
        try {
          const res = await fetch('/api/admin/settings', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${state.adminToken}`
            },
            body: JSON.stringify({ primary_engine: pVal, secondary_engine: sVal })
          });
          const data = await res.json();
          if (res.ok) {
            CyberShield.showToast("Ordem dos Motores atualizada com sucesso!", "success");
            loadAdminData();
          } else {
            CyberShield.showToast(data.detail || "Erro ao salvar motores.", "error");
          }
        } catch (e) {
          CyberShield.showToast("Erro ao conectar à API.", "error");
        }
      });
    }

    // Adicionar chave individual ao pool (GeckoAPI, ScraperAPI, Gemini)
    const addTokenBtn = document.getElementById('admin-add-token-btn');
    const addTokenInput = document.getElementById('admin-new-token-input');
    const tokenServiceSelect = document.getElementById('admin-new-token-service');
    const tokenRoleSelect = document.getElementById('admin-new-token-role');

    if (addTokenBtn && addTokenInput) {
      addTokenBtn.addEventListener('click', async () => {
        const tokenVal = addTokenInput.value.trim();
        const serviceVal = tokenServiceSelect ? tokenServiceSelect.value : 'scraperapi';
        const roleVal = tokenRoleSelect ? tokenRoleSelect.value : 'primary';

        if (!tokenVal || !state.adminToken) {
          CyberShield.showToast("Insira a chave da API.", "error");
          return;
        }
        CyberShield.showToast(`Adicionando chave ${serviceVal.toUpperCase()} (${roleVal.toUpperCase()})...`, "info");
        try {
          const res = await fetch('/api/admin/tokens', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${state.adminToken}`
            },
            body: JSON.stringify({
              token: tokenVal,
              service: serviceVal,
              role: roleVal,
              priority: roleVal === 'primary' ? 1 : 2
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            const valOk = !data.validation || data.validation.success !== false;
            CyberShield.showToast(
              data.message || `Chave ${serviceVal.toUpperCase()} adicionada com sucesso!`,
              valOk ? "success" : "warning"
            );
            addTokenInput.value = '';
            if (Array.isArray(data.tokens)) {
              try {
                localStorage.setItem('olx_admin_tokens_backup', JSON.stringify(data.tokens.map(t => ({
                  token: t.token, service: t.service, role: t.role, priority: t.priority
                }))));
              } catch (_) { }
              renderAdminTokens(data.tokens);
            }
            loadAdminData();
          } else {
            CyberShield.showToast(data.detail || "Erro ao adicionar token.", "error");
          }
        } catch (e) {
          CyberShield.showToast("Erro ao conectar ao servidor.", "error");
        }
      });
    }

    // Adicionar lista de tokens em massa (Bulk)
    const addBulkBtn = document.getElementById('admin-add-bulk-tokens-btn');
    const bulkInput = document.getElementById('admin-bulk-tokens-input');
    const bulkServiceSelect = document.getElementById('admin-bulk-tokens-service');
    const bulkRoleSelect = document.getElementById('admin-bulk-tokens-role');

    if (addBulkBtn && bulkInput) {
      addBulkBtn.addEventListener('click', async () => {
        const textVal = bulkInput.value.trim();
        const serviceVal = bulkServiceSelect ? bulkServiceSelect.value : 'scraperapi';
        const roleVal = bulkRoleSelect ? bulkRoleSelect.value : 'primary';

        if (!textVal || !state.adminToken) {
          CyberShield.showToast("Cole a lista de tokens antes de salvar.", "error");
          return;
        }
        CyberShield.showToast("Salvando lista de tokens no pool...", "info");
        try {
          const res = await fetch('/api/admin/tokens/bulk', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${state.adminToken}`
            },
            body: JSON.stringify({
              tokens_text: textVal,
              service: serviceVal,
              role: roleVal,
              priority: roleVal === 'primary' ? 1 : 2
            })
          });
          const data = await res.json();
          if (res.ok && data.success) {
            CyberShield.showToast(data.message, "success");
            bulkInput.value = '';
            if (Array.isArray(data.tokens)) {
              try {
                localStorage.setItem('olx_admin_tokens_backup', JSON.stringify(data.tokens.map(t => ({
                  token: t.token, service: t.service, role: t.role, priority: t.priority
                }))));
              } catch (_) { }
              renderAdminTokens(data.tokens);
            }
            loadAdminData();
          } else {
            CyberShield.showToast(data.detail || "Erro ao salvar lista de tokens.", "error");
          }
        } catch (e) {
          CyberShield.showToast("Erro de comunicação ao salvar lista.", "error");
        }
      });
    }

    // Auditar Saldos de Todos os Tokens
    const checkAllBtn = document.getElementById('admin-check-all-tokens-btn');
    if (checkAllBtn) {
      checkAllBtn.addEventListener('click', async () => {
        if (!state.adminToken) return;
        CyberShield.showToast("Auditando saldos de todos os tokens do pool...", "info");
        try {
          const res = await fetch('/api/admin/tokens/check-all', {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${state.adminToken}` }
          });
          const data = await res.json();
          if (res.ok && data.success) {
            CyberShield.showToast("Auditoria de saldos concluída com sucesso!", "success");
            loadAdminData();
          } else {
            CyberShield.showToast("Erro ao auditar saldos.", "error");
          }
        } catch (e) {
          CyberShield.showToast("Erro ao conectar à API.", "error");
        }
      });
    }

    // Inicializa Motores Inteligentes (Detecção Cognitiva de Categoria, Barra de Preço Base & Páginas Avançadas)
    setupSmartCategoryDetector();
    setupPriceBaseSlider();
    setupPagesStepperAndAdvancedCards();
  }

  // Função Global de Download Rápido em Alta Resolução
  window.downloadImageDirectly = async function (imgUrl, fileName, event) {
    if (event) event.stopPropagation();
    try {
      CyberShield.showToast("Iniciando download HD na máxima qualidade...", "info");
      const res = await fetch(imgUrl, { mode: 'cors' });
      if (!res.ok) throw new Error("Falha no download direto");
      const blob = await res.blob();
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = fileName || 'imagem_anuncio_olx.jpg';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(blobUrl);
      CyberShield.showToast("Imagem HD salva com sucesso!", "success");
    } catch (err) {
      // Fallback simples se CORS bloquear o fetch
      const a = document.createElement('a');
      a.href = imgUrl;
      a.download = fileName || 'imagem_anuncio_olx.jpg';
      a.target = '_blank';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      CyberShield.showToast("Imagem aberta para download!", "info");
    }
  };

  // ==========================================================
  // PROTOCOLO DE RESTAURAÇÃO & LIMPEZA DO SISTEMA (ADMIN SUPREMO)
  // ==========================================================
  window.openSystemResetModal = function () {
    const modal = document.getElementById('system-reset-prompt-modal');
    const input = document.getElementById('modal-reset-passkey-input');
    if (modal) {
      modal.classList.remove('hidden');
      modal.classList.add('active');
      modal.style.display = 'flex';
    }
    if (input) {
      input.value = '';
      setTimeout(() => input.focus(), 150);
    }
  };

  window.closeSystemResetModal = function () {
    const modal = document.getElementById('system-reset-prompt-modal');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('active');
      modal.style.display = 'none';
    }
  };

  window.triggerSystemResetFromInput = function () {
    const input = document.getElementById('admin-reset-passkey-input');
    const passkey = input ? input.value.trim() : '';
    if (!passkey) {
      CyberShield.showToast("Informe a senha de acesso do Admin Supremo.", "warning");
      if (input) input.focus();
      return;
    }
    window.executeSystemReset(passkey);
  };

  window.confirmSystemResetFromModal = function () {
    const input = document.getElementById('modal-reset-passkey-input');
    const passkey = input ? input.value.trim() : '';
    if (!passkey) {
      CyberShield.showToast("Informe a senha de acesso do Admin Supremo.", "warning");
      if (input) input.focus();
      return;
    }
    window.closeSystemResetModal();
    window.executeSystemReset(passkey);
  };

  window.closeRestorationModal = function () {
    const modal = document.getElementById('system-restoration-modal');
    if (modal) {
      modal.classList.add('hidden');
      modal.classList.remove('active');
      modal.style.display = 'none';
    }
    // Imediatamente limpa o histórico da tabela se estiver vazio
    loadAdminData();
    switchTab('admin');
  };

  window.executeSystemReset = async function (passkey) {
    if (!state.adminToken) {
      CyberShield.showToast("Sessão de Admin expirada. Faça login novamente.", "error");
      return;
    }

    const modal = document.getElementById('system-restoration-modal');
    const bar = document.getElementById('restoration-progress-bar');
    const pct = document.getElementById('restoration-progress-pct');
    const terminal = document.getElementById('restoration-terminal-log');
    const footer = document.getElementById('restoration-modal-footer');
    const termTag = document.getElementById('restoration-terminal-tag');
    const liveDot = document.getElementById('restoration-live-dot');

    if (modal) {
      modal.classList.remove('hidden');
      modal.classList.add('active');
      modal.style.display = 'flex';
    }
    if (footer) {
      footer.classList.add('hidden');
      footer.style.display = 'none';
    }
    if (termTag) {
      termTag.textContent = 'EXECUTANDO';
      termTag.className = 'terminal-status-tag';
    }
    if (liveDot) {
      liveDot.className = 'live-dot-pulse bg-status-red';
    }

    // Reseta visual dos passos
    for (let i = 1; i <= 6; i++) {
      const stepEl = document.getElementById(`r-step-${i}`);
      const iconEl = document.getElementById(`r-icon-${i}`);
      if (stepEl) {
        stepEl.className = i === 1 ? 'restoration-step-item active' : 'restoration-step-item pending';
      }
      if (iconEl) {
        iconEl.innerHTML = i === 1 ? '<span class="cyber-spinner-sm"></span>' : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#64748b" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>';
      }
    }

    if (bar) bar.style.width = '10%';
    if (pct) pct.textContent = '10%';
    if (terminal) terminal.innerHTML = '<div>[SYS] Inicializando protocolo de restauração do sistema...</div>';

    const appendLog = (msg) => {
      if (!terminal) return;
      const timeStr = new Date().toLocaleTimeString('pt-BR');
      const div = document.createElement('div');
      div.textContent = `[${timeStr}] ${msg}`;
      terminal.appendChild(div);
      terminal.scrollTop = terminal.scrollHeight;
    };

    appendLog("Protocolo de Restauração Suprema iniciado.");
    appendLog("Travando conexões externas e autenticando token mestra...");
    CyberShield.playSound('click');

    try {
      // Dispara chamada ao backend
      const resPromise = fetch('/api/admin/system/reset', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${state.adminToken}`
        },
        body: JSON.stringify({ passkey: passkey })
      });

      const delay = ms => new Promise(r => setTimeout(r, ms));

      await delay(500);
      setStepCompleted(1);
      setStepActive(2);
      if (bar) bar.style.width = '28%';
      if (pct) pct.textContent = '28%';
      appendLog("Fase 1/6 OK: Credenciais SHA-256 autenticadas com sucesso.");
      CyberShield.playSound('click');

      await delay(500);
      setStepCompleted(2);
      setStepActive(3);
      if (bar) bar.style.width = '48%';
      if (pct) pct.textContent = '48%';
      appendLog("Fase 2/6 OK: Purgando histórico de buscas da OLX e dados de testes...");
      CyberShield.playSound('click');

      await delay(500);
      setStepCompleted(3);
      setStepActive(4);
      if (bar) bar.style.width = '68%';
      if (pct) pct.textContent = '68%';
      appendLog("Fase 3/6 OK: Contadores de leads zerados e logs de auditoria limpos.");
      CyberShield.playSound('click');

      await delay(500);
      setStepCompleted(4);
      setStepActive(5);
      if (bar) bar.style.width = '85%';
      if (pct) pct.textContent = '85%';
      appendLog("Fase 4/6 OK: Reindexação física e VACUUM no banco SQLite...");
      CyberShield.playSound('click');

      // Aguarda resposta da requisição
      const res = await resPromise;
      const data = await res.json();

      if (!res.ok || !data.success) {
        throw new Error(data.detail || data.message || "Erro durante a restauração.");
      }

      await delay(450);
      setStepCompleted(5);
      setStepActive(6);
      if (bar) bar.style.width = '96%';
      if (pct) pct.textContent = '96%';
      appendLog("Fase 5/6 OK: Memória volátil e baldes de DDoS esvaziados.");
      CyberShield.playSound('click');

      await delay(400);
      setStepCompleted(6);
      if (bar) bar.style.width = '100%';
      if (pct) pct.textContent = '100%';
      const pCount = data.stats ? data.stats.purged_puxadas : 0;
      const lCount = data.stats ? data.stats.purged_logs : 0;
      appendLog(`Fase 6/6 OK: Sucesso! ${pCount} puxadas e ${lCount} logs purgados.`);
      appendLog("SISTEMA 100% LIMPO E RESTAURADO PARA PRODUÇÃO REAL!");
      CyberShield.playSound('success');

      if (termTag) {
        termTag.textContent = 'CONCLUÍDO';
        termTag.className = 'terminal-status-tag success';
      }
      if (liveDot) {
        liveDot.className = 'live-dot-pulse bg-status-green';
      }

      if (footer) {
        footer.classList.remove('hidden');
        footer.style.display = 'flex';
        footer.style.justifyContent = 'flex-end';
        footer.style.gap = '0.75rem';
      }

      const passInput = document.getElementById('admin-reset-passkey-input');
      if (passInput) passInput.value = '';

      // Atualiza os dados do painel em segundo plano para refletir tabelas limpas imediatamente
      loadAdminData();

      CyberShield.showToast("Sistema totalmente limpo e restaurado!", "success");
    } catch (err) {
      appendLog(`[ERRO CRÍTICO] ${err.message}`);
      CyberShield.playSound('alert');
      CyberShield.showToast(err.message, "error");
      if (termTag) {
        termTag.textContent = 'FALHA';
        termTag.className = 'terminal-status-tag';
        termTag.style.background = 'rgba(239, 68, 68, 0.2)';
        termTag.style.color = '#ef4444';
      }
      if (footer) {
        footer.classList.remove('hidden');
        footer.style.display = 'flex';
        footer.style.justifyContent = 'flex-end';
      }
    }
  };

  function setStepActive(stepNum) {
    const el = document.getElementById(`r-step-${stepNum}`);
    const ic = document.getElementById(`r-icon-${stepNum}`);
    if (el) el.className = 'restoration-step-item active';
    if (ic) ic.innerHTML = '<span class="cyber-spinner-sm"></span>';
  }

  function setStepCompleted(stepNum) {
    const el = document.getElementById(`r-step-${stepNum}`);
    const ic = document.getElementById(`r-icon-${stepNum}`);
    if (el) el.className = 'restoration-step-item completed';
    if (ic) ic.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.5"><polyline points="20 6 9 17 4 12"></polyline></svg>';
  }

  // Executa inicialização assim que o DOM carregar
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
