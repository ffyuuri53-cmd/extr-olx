// Cyber Shield - Anti-Cópia, Anti-Inspect e Sistema de Efeitos Sonoros HUD
window.CyberShield = (function() {
  let audioCtx = null;
  let shieldActive = true;

  function getAudioContext() {
    if (!audioCtx) {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (AudioContext) {
        audioCtx = new AudioContext();
      }
    }
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume();
    }
    return audioCtx;
  }

  // Sintetizador de Som Futurista via Web Audio API
  function playSound(type) {
    try {
      const ctx = getAudioContext();
      if (!ctx) return;

      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);

      const now = ctx.currentTime;

      if (type === 'click') {
        osc.type = 'sine';
        osc.frequency.setValueAtTime(800, now);
        osc.frequency.exponentialRampToValueAtTime(400, now + 0.05);
        gain.gain.setValueAtTime(0.08, now);
        gain.gain.linearRampToValueAtTime(0.01, now + 0.05);
        osc.start(now);
        osc.stop(now + 0.05);
      } else if (type === 'success') {
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(520, now);
        osc.frequency.setValueAtTime(780, now + 0.08);
        gain.gain.setValueAtTime(0.12, now);
        gain.gain.linearRampToValueAtTime(0.01, now + 0.22);
        osc.start(now);
        osc.stop(now + 0.22);
      } else if (type === 'alert' || type === 'error' || type === 'block') {
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(type === 'block' ? 220 : 280, now);
        osc.frequency.linearRampToValueAtTime(120, now + 0.16);
        gain.gain.setValueAtTime(0.14, now);
        gain.gain.linearRampToValueAtTime(0.01, now + 0.16);
        osc.start(now);
        osc.stop(now + 0.16);
      }
    } catch (e) {
      // Audio fallback silent
    }
  }

  // Toast Notification System — Inteligente: hover/touch descarta, barra de progresso, empilhamento
  const activeToasts = new Map();
  const TOAST_DURATION = 4500;

  function dismissToast(toast, message) {
    if (toast._dismissed) return;
    toast._dismissed = true;
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(110%) scale(0.96)';
    setTimeout(() => {
      toast.remove();
      activeToasts.delete(message);
    }, 320);
  }

  function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    if (!container || !message) return;

    // Deduplicação — mesma mensagem dentro de 2.5s é ignorada
    const now = Date.now();
    const lastSeen = activeToasts.get(message);
    if (lastSeen && (now - lastSeen < 2500)) return;
    activeToasts.set(message, now);

    const colorMap = {
      info:    { stroke: '#E25A2B', bar: '#E25A2B', iconPath: '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>' },
      success: { stroke: '#22C55E', bar: '#22C55E', iconPath: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>' },
      error:   { stroke: '#EF4444', bar: '#EF4444', iconPath: '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>' },
      warning: { stroke: '#F59E0B', bar: '#F59E0B', iconPath: '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>' }
    };
    const cfg = colorMap[type] || colorMap.info;

    const iconSvg = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="${cfg.stroke}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">${cfg.iconPath}</svg>`;

    // Sons
    if (type === 'success') playSound('success');
    else if (type === 'error' || type === 'warning') playSound('alert');
    else playSound('click');

    const toast = document.createElement('div');
    toast._dismissed = false;
    toast.className = `cyber-toast toast-${type}`;
    toast.setAttribute('role', 'alert');
    toast.setAttribute('aria-live', 'polite');
    toast.innerHTML = `
      <span class="toast-icon-wrap">${iconSvg}</span>
      <span class="toast-message-text">${message}</span>
      <button class="toast-close-btn" title="Fechar" aria-label="Fechar notificação">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
      </button>
      <div class="toast-progress-bar" style="--toast-color:${cfg.bar}; animation-duration:${TOAST_DURATION}ms;"></div>
    `;

    container.appendChild(toast);

    // Entrada animada
    requestAnimationFrame(() => {
      toast.style.opacity = '1';
      toast.style.transform = 'translateX(0) scale(1)';
    });

    // Hover / focus → pausa progresso, não some automaticamente
    let autoTimer;
    let isPaused = false;

    const startTimer = () => {
      autoTimer = setTimeout(() => dismissToast(toast, message), TOAST_DURATION);
      const bar = toast.querySelector('.toast-progress-bar');
      if (bar) bar.style.animationPlayState = 'running';
    };

    const pause = () => {
      if (isPaused) return;
      isPaused = true;
      clearTimeout(autoTimer);
      const bar = toast.querySelector('.toast-progress-bar');
      if (bar) bar.style.animationPlayState = 'paused';
    };

    const resume = () => {
      if (!isPaused) return;
      isPaused = false;
      startTimer();
    };

    // Hover → pausa; sai do hover → retoma (mas quando for hover saindo, some)
    toast.addEventListener('mouseenter', pause);
    toast.addEventListener('mouseleave', () => dismissToast(toast, message));

    // Touch → toca e some imediatamente ao tirar o dedo
    toast.addEventListener('touchstart', pause, { passive: true });
    toast.addEventListener('touchend', () => dismissToast(toast, message), { passive: true });

    // Clique no X → fecha imediatamente
    const closeBtn = toast.querySelector('.toast-close-btn');
    if (closeBtn) closeBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      dismissToast(toast, message);
    });

    // Clique em qualquer lugar do toast → fecha
    toast.addEventListener('click', () => dismissToast(toast, message));

    startTimer();
  }

  // Blindagem de Interface: Anti-Cópia e Proteção contra DevTools Probes
  function initProtections() {
    // Bloqueia menu de contexto com clique direito (pode ser ativado/desativado)
    document.addEventListener('contextmenu', (e) => {
      if (shieldActive && !e.target.closest('input, textarea')) {
        e.preventDefault();
        showToast("Blindagem Ativa: Inspeção direta bloqueada pelo protocolo de segurança.", "info");
      }
    });

    // Atalhos restritos (F12, Ctrl+Shift+I, Ctrl+U)
    document.addEventListener('keydown', (e) => {
      if (!shieldActive) return;

      // F12
      if (e.key === 'F12') {
        e.preventDefault();
        showToast("Acesso ao DevTools bloqueado pela blindagem anti-cópia.", "error");
      }
      // Ctrl+Shift+I ou Ctrl+Shift+J ou Ctrl+U
      if ((e.ctrlKey || e.metaKey) && (e.key === 'I' || e.key === 'i' || e.key === 'J' || e.key === 'j' || e.key === 'U' || e.key === 'u')) {
        e.preventDefault();
        showToast("Comando interceptado pela Blindagem Cibernética.", "error");
      }
    });
  }

  initProtections();

  return {
    playSound: playSound,
    showToast: showToast,
    toggleShield: function() {
      shieldActive = !shieldActive;
      return shieldActive;
    },
    isShieldActive: function() {
      return shieldActive;
    }
  };
})();
