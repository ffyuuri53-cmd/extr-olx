// Componente de Dropdown Avançado ("Drop Doll") Customizado Monochrome
window.CyberDropdown = (function() {
  function init(containerSelector, options = {}) {
    const container = document.querySelector(containerSelector);
    if (!container) return null;

    const {
      placeholder = "Selecione uma opção",
      items = [], // [{ value, label, badge, icon }]
      selectedValue = "",
      hasSearch = false,
      searchPlaceholder = "Filtrar opções...",
      onChange = () => {}
    } = options;

    let currentVal = selectedValue || (items.length > 0 ? items[0].value : "");
    let isOpen = false;

    // Constrói a estrutura HTML customizada
    container.classList.add("cyber-dropdown-root");
    container.innerHTML = `
      <div class="cyber-dropdown-trigger" tabindex="0">
        <span class="cyber-dropdown-trigger-text"></span>
        <svg class="cyber-dropdown-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
          <polyline points="6 9 12 15 18 9"></polyline>
        </svg>
      </div>
      <div class="cyber-dropdown-menu">
        ${hasSearch ? `
          <div class="cyber-dropdown-search-box">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line>
            </svg>
            <input type="text" class="cyber-dropdown-search-input" placeholder="${searchPlaceholder}" autocomplete="off">
          </div>
        ` : ''}
        <div class="cyber-dropdown-list"></div>
      </div>
      <input type="hidden" class="cyber-dropdown-hidden-input" value="${currentVal}">
    `;

    const trigger = container.querySelector(".cyber-dropdown-trigger");
    const triggerText = container.querySelector(".cyber-dropdown-trigger-text");
    const chevron = container.querySelector(".cyber-dropdown-chevron");
    const menu = container.querySelector(".cyber-dropdown-menu");
    const list = container.querySelector(".cyber-dropdown-list");
    const searchInput = container.querySelector(".cyber-dropdown-search-input");
    const hiddenInput = container.querySelector(".cyber-dropdown-hidden-input");

    function renderList(filteredItems) {
      if (filteredItems.length === 0) {
        list.innerHTML = `<div class="cyber-dropdown-empty">Nenhum resultado</div>`;
        return;
      }

      list.innerHTML = filteredItems.map(it => {
        const isSelected = it.value === currentVal;
        return `
          <div class="cyber-dropdown-item ${isSelected ? 'selected' : ''}" data-val="${it.value}">
            <span class="cyber-dropdown-item-label">${it.label}</span>
            ${it.badge ? `<span class="cyber-dropdown-item-badge">${it.badge}</span>` : ''}
            ${isSelected ? `
              <svg class="cyber-dropdown-check" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                <polyline points="20 6 9 17 4 12"></polyline>
              </svg>
            ` : ''}
          </div>
        `;
      }).join('');

      list.querySelectorAll(".cyber-dropdown-item").forEach(el => {
        el.addEventListener("click", () => {
          const val = el.getAttribute("data-val");
          setValue(val);
          close();
          if (window.CyberShield) CyberShield.playSound("click");
        });
      });
    }

    function updateTriggerText() {
      const selected = items.find(it => it.value === currentVal);
      if (selected) {
        triggerText.textContent = selected.label;
      } else {
        triggerText.textContent = placeholder;
      }
    }

    function setValue(val, silent = false) {
      currentVal = val;
      hiddenInput.value = val;
      updateTriggerText();
      renderList(items);
      if (!silent) onChange(val);
    }

    function open() {
      // Fecha qualquer outro dropdown aberto na página
      document.querySelectorAll(".cyber-dropdown-root.open").forEach(other => {
        if (other !== container) {
          other.classList.remove("open");
          const otherMenu = other.querySelector(".cyber-dropdown-menu");
          if (otherMenu) otherMenu.classList.remove("open-upward");
          const otherGrp = other.closest(".filter-group");
          if (otherGrp) otherGrp.classList.remove("has-open-dropdown");
        }
      });

      isOpen = true;
      container.classList.add("open");

      // Eleva o empilhamento z-index dos contêineres pais
      const group = container.closest(".filter-group");
      if (group) group.classList.add("has-open-dropdown");
      const card = container.closest(".control-glass-card");
      if (card) card.classList.add("has-open-dropdown");

      // Detecção inteligente de espaço na tela (inverte para cima se faltar espaço abaixo)
      if (menu) {
        const triggerRect = trigger.getBoundingClientRect();
        const spaceBelow = window.innerHeight - triggerRect.bottom;
        if (spaceBelow < 280 && triggerRect.top > 280) {
          menu.classList.add("open-upward");
        } else {
          menu.classList.remove("open-upward");
        }
      }

      if (searchInput) {
        searchInput.value = "";
        renderList(items);
        setTimeout(() => searchInput.focus(), 50);
      }
    }

    function close() {
      isOpen = false;
      container.classList.remove("open");
      if (menu) menu.classList.remove("open-upward");

      const group = container.closest(".filter-group");
      if (group) group.classList.remove("has-open-dropdown");
      const card = container.closest(".control-glass-card");
      if (card && !card.querySelector(".cyber-dropdown-root.open")) {
        card.classList.remove("has-open-dropdown");
      }
    }

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      if (isOpen) close(); else open();
    });

    if (searchInput) {
      const norm = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
      searchInput.addEventListener("input", (e) => {
        const query = norm(e.target.value);
        const filtered = items.filter(it => 
          norm(it.label).includes(query) || 
          norm(it.badge).includes(query) ||
          norm(it.value).includes(query)
        );
        renderList(filtered);
      });
      searchInput.addEventListener("click", (e) => e.stopPropagation());
    }

    // Fecha ao clicar fora
    document.addEventListener("click", (e) => {
      if (!container.contains(e.target)) {
        close();
      }
    });

    // Tecla Escape para fechar
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && isOpen) {
        close();
      }
    });

    // Inicializa valores
    updateTriggerText();
    renderList(items);

    return {
      getValue: () => currentVal,
      setValue: (val) => setValue(val),
      setItems: (newItems, defaultVal) => {
        items.length = 0;
        items.push(...newItems);
        setValue(defaultVal || (items[0] ? items[0].value : ""));
      }
    };
  }

  function enhanceSelect(selectEl, extraOpts = {}) {
    if (!selectEl || selectEl.dataset.cyberEnhanced === "1") return null;
    selectEl.dataset.cyberEnhanced = "1";

    const items = Array.from(selectEl.options).map(opt => ({
      value: opt.value,
      label: opt.textContent.trim()
    }));

    const wrapper = document.createElement("div");
    wrapper.className = "cyber-dropdown-enhanced-wrap";
    wrapper.id = selectEl.id ? `cyber-dd-${selectEl.id}` : `cyber-dd-${Math.random().toString(36).slice(2, 8)}`;
    selectEl.style.display = "none";
    selectEl.parentNode.insertBefore(wrapper, selectEl.nextSibling);

    let syncing = false;
    const dd = init(`#${wrapper.id}`, {
      items,
      selectedValue: selectEl.value,
      hasSearch: items.length > 6,
      ...extraOpts,
      onChange: (val) => {
        if (syncing) return;
        syncing = true;
        const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
        desc.set.call(selectEl, val);
        selectEl.dispatchEvent(new Event("change", { bubbles: true }));
        syncing = false;
      }
    });

    // Sincroniza automaticamente quando o JS altera selectEl.value programaticamente
    const nativeDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    Object.defineProperty(selectEl, "value", {
      get() {
        return nativeDesc.get.call(this);
      },
      set(val) {
        nativeDesc.set.call(this, val);
        if (!syncing && dd) {
          syncing = true;
          dd.setValue(val);
          syncing = false;
        }
      },
      configurable: true
    });

    return dd;
  }

  function enhanceAdminSelects() {
    [
      "#select-primary-engine",
      "#select-secondary-engine",
      "#admin-new-token-service",
      "#admin-new-token-role",
      "#admin-bulk-tokens-service",
      "#admin-bulk-tokens-role"
    ].forEach(sel => {
      const el = document.querySelector(sel);
      if (el) enhanceSelect(el);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", enhanceAdminSelects);
  } else {
    enhanceAdminSelects();
  }

  return { create: init, enhanceSelect, enhanceAdminSelects };
})();
