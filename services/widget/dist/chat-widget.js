/*!
 * chat-widget.js — widget de chat embebible
 * Sin dependencias. Todo el DOM y el CSS viven dentro de un Shadow Root,
 * asi que el sitio anfitrion no puede romper el widget ni el widget al sitio.
 *
 * Uso:
 *   <script src=".../widget/chat-widget.js" data-api="/api" defer></script>
 *
 * API publica: window.ChatWidget.{open,close,toggle,reset,send,version}
 * Evento:      document.addEventListener('chatwidget:message', e => e.detail)
 */
(function () {
  'use strict';

  if (window.ChatWidget) return;                     // ya cargado

  // ── Configuracion desde los data-* del propio <script> ────────────────────
  var el = document.currentScript ||
           (function () { var s = document.getElementsByTagName('script'); return s[s.length - 1]; })();
  var d = (el && el.dataset) || {};

  var CFG = {
    api:       (d.api || '/api').replace(/\/+$/, ''),
    title:     d.title    || 'Asistente',
    subtitle:  d.subtitle || '',
    color:     d.color    || '#2563eb',
    // Color de las llamadas a la accion (horarios, agendar). Por defecto el
    // mismo de la marca, pero se puede separar para que destaquen mas.
    actionColor: d.actionColor || d.color || '#2563eb',
    position:  d.position === 'bottom-left' ? 'bottom-left' : 'bottom-right',
    greeting:  d.greeting || 'Hola 👋 ¿En qué puedo ayudarte?',
    stream:    d.stream === 'true',
    placeholder: d.placeholder || 'Escribe tu mensaje…',
    maxChars:  parseInt(d.maxChars || '4000', 10),
    openOnLoad: d.openOnLoad === 'true',
    // Si el sitio anfitrion ya sabe quien es el visitante, puede pasarlo:
    //   data-email="cliente@ejemplo.com"
    email:     d.email || '',
    storageKey: d.storageKey || 'chatbot'
  };

  var TIMEOUT_MS = 60000;
  var STREAM_FIRST_CHUNK_MS = 10000;

  // ── Utilidades ────────────────────────────────────────────────────────────
  function safeStore(kind) {
    try {
      var s = window[kind];
      var k = '__cw_probe__';
      s.setItem(k, '1'); s.removeItem(k);
      return s;
    } catch (e) { return null; }
  }
  var LS = safeStore('localStorage');
  var SS = safeStore('sessionStorage');

  function uuid() {
    if (window.crypto && crypto.randomUUID) { try { return crypto.randomUUID(); } catch (e) {} }
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      var r = (Math.random() * 16) | 0, v = c === 'x' ? r : ((r & 0x3) | 0x8);
      return v.toString(16);
    });
  }

  function getSessionId() {
    var k = CFG.storageKey + '.sessionId';
    var v = LS && LS.getItem(k);
    if (!v) { v = uuid(); if (LS) { try { LS.setItem(k, v); } catch (e) {} } }
    return v;
  }

  // Aclara u oscurece un color hex, para derivar la paleta de data-color
  function shade(hex, amt) {
    var m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
    if (!m) return hex;
    var c = [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)].map(function (x) {
      return Math.max(0, Math.min(255, Math.round(x + (amt > 0 ? (255 - x) : x) * amt)));
    });
    return '#' + c.map(function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
  }
  function readable(hex) {
    var m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '');
    if (!m) return '#fff';
    var l = (0.299 * parseInt(m[1], 16) + 0.587 * parseInt(m[2], 16) + 0.114 * parseInt(m[3], 16)) / 255;
    return l > 0.62 ? '#101319' : '#ffffff';
  }

  // ── Estilos (dentro del shadow root) ──────────────────────────────────────
  var CSS = [
    ':host{all:initial}',
    '*,*::before,*::after{box-sizing:border-box}',
    ':host{',
      '--cw-accent:', CFG.color, ';',
      '--cw-accent-fg:', readable(CFG.color), ';',
      '--cw-accent-weak:', shade(CFG.color, 0.88), ';',
      '--cw-cta:', CFG.actionColor, ';',
      '--cw-cta-fg:', readable(CFG.actionColor), ';',
      '--cw-cta-weak:', shade(CFG.actionColor, 0.9), ';',
      '--cw-bg:#ffffff; --cw-panel:#ffffff; --cw-fg:#14171c; --cw-muted:#6b7484;',
      '--cw-border:#e4e7ec; --cw-bot-bg:#f2f4f7; --cw-radius:16px;',
      '--cw-shadow:0 12px 40px rgba(12,18,32,.18), 0 2px 8px rgba(12,18,32,.08);',
      'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;',
      'font-size:15px; line-height:1.55; color:var(--cw-fg);',
    '}',
    '@media (prefers-color-scheme: dark){:host{',
      '--cw-bg:#14171d; --cw-panel:#171b22; --cw-fg:#e9edf3; --cw-muted:#98a2b3;',
      '--cw-border:#272d38; --cw-bot-bg:#212733;',
      '--cw-accent-weak:', shade(CFG.color, -0.55), ';',
      '--cw-cta-weak:', shade(CFG.actionColor, -0.6), ';',
      '--cw-shadow:0 12px 44px rgba(0,0,0,.55);',
    '}}',

    '.root{position:fixed; z-index:2147483000; bottom:20px;',
      CFG.position === 'bottom-left' ? 'left:20px;' : 'right:20px;',
      'display:flex; flex-direction:column; align-items:',
      CFG.position === 'bottom-left' ? 'flex-start' : 'flex-end', ';}',

    /* Burbuja */
    '.bubble{width:58px;height:58px;border-radius:50%;border:0;cursor:pointer;',
      'background:var(--cw-accent); color:var(--cw-accent-fg); box-shadow:var(--cw-shadow);',
      'display:flex;align-items:center;justify-content:center;',
      'transition:transform .16s ease, box-shadow .16s ease; padding:0}',
    '.bubble:hover{transform:scale(1.06)}',
    '.bubble:focus-visible{outline:3px solid var(--cw-accent); outline-offset:3px}',
    '.bubble svg{width:26px;height:26px;display:block}',
    '.bubble .x{display:none}',
    '.root.open .bubble .chat{display:none}',
    '.root.open .bubble .x{display:block}',

    /* Panel */
    '.panel{width:380px; max-width:calc(100vw - 32px); height:560px; max-height:calc(100vh - 120px);',
      'background:var(--cw-panel); border:1px solid var(--cw-border); border-radius:var(--cw-radius);',
      'box-shadow:var(--cw-shadow); margin-bottom:14px; overflow:hidden;',
      'display:flex; flex-direction:column;',
      'opacity:0; transform:translateY(12px) scale(.98); pointer-events:none;',
      'transition:opacity .18s ease, transform .18s ease}',
    '.root.open .panel{opacity:1; transform:none; pointer-events:auto}',

    '.head{display:flex; align-items:center; gap:12px; padding:14px 16px;',
      'background:var(--cw-accent); color:var(--cw-accent-fg); flex:0 0 auto}',
    '.head .avatar{width:34px;height:34px;border-radius:50%;flex:0 0 auto;',
      'background:rgba(255,255,255,.22); display:flex; align-items:center; justify-content:center}',
    '.head .avatar svg{width:18px;height:18px}',
    '.head .meta{min-width:0; flex:1}',
    '.head .t{font-weight:640; font-size:.98rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis}',
    '.head .s{font-size:.79rem; opacity:.85; white-space:nowrap; overflow:hidden; text-overflow:ellipsis}',
    '.head button{background:transparent;border:0;color:inherit;cursor:pointer;padding:6px;',
      'border-radius:8px; opacity:.85; display:flex}',
    '.head button:hover{opacity:1; background:rgba(255,255,255,.16)}',
    '.head button:focus-visible{outline:2px solid currentColor; outline-offset:1px}',
    '.head button svg{width:18px;height:18px}',

    '.log{flex:1 1 auto; overflow-y:auto; overscroll-behavior:contain; padding:16px;',
      'background:var(--cw-bg); display:flex; flex-direction:column; gap:10px;',
      'scrollbar-width:thin}',
    '.log::-webkit-scrollbar{width:8px}',
    '.log::-webkit-scrollbar-thumb{background:var(--cw-border); border-radius:8px}',

    '.msg{max-width:86%; padding:10px 13px; border-radius:14px; white-space:pre-wrap;',
      'word-wrap:break-word; overflow-wrap:anywhere; font-size:.94rem}',
    '.msg.bot{align-self:flex-start; background:var(--cw-bot-bg); border-bottom-left-radius:5px}',
    '.msg.user{align-self:flex-end; background:var(--cw-accent); color:var(--cw-accent-fg);',
      'border-bottom-right-radius:5px}',
    '.msg.err{align-self:stretch; max-width:100%; background:transparent; color:var(--cw-muted);',
      'border:1px dashed var(--cw-border); font-size:.87rem; text-align:center}',
    '.msg.err button{margin-top:8px; display:inline-block; background:var(--cw-accent);',
      'color:var(--cw-accent-fg); border:0; border-radius:8px; padding:6px 14px; cursor:pointer;',
      'font:inherit; font-size:.85rem; font-weight:600}',

    '.typing{align-self:flex-start; background:var(--cw-bot-bg); border-radius:14px;',
      'border-bottom-left-radius:5px; padding:13px; display:flex; gap:4px}',
    '.typing i{width:7px;height:7px;border-radius:50%;background:var(--cw-muted);display:block;',
      'animation:cwb 1.3s infinite ease-in-out}',
    '.typing i:nth-child(2){animation-delay:.18s} .typing i:nth-child(3){animation-delay:.36s}',
    '@keyframes cwb{0%,60%,100%{opacity:.28;transform:translateY(0)}30%{opacity:1;transform:translateY(-4px)}}',

    '.foot{flex:0 0 auto; border-top:1px solid var(--cw-border); background:var(--cw-panel);',
      'padding:10px 12px}',
    '.row{display:flex; align-items:flex-end; gap:8px}',
    'textarea{flex:1; resize:none; border:1px solid var(--cw-border); border-radius:12px;',
      'padding:10px 12px; font:inherit; font-size:.94rem; line-height:1.45; background:var(--cw-bg);',
      'color:var(--cw-fg); max-height:120px; min-height:42px; outline:none}',
    'textarea:focus{border-color:var(--cw-accent); box-shadow:0 0 0 3px var(--cw-accent-weak)}',
    'textarea::placeholder{color:var(--cw-muted)}',
    '.send{flex:0 0 auto; width:42px;height:42px;border-radius:12px;border:0;cursor:pointer;',
      'background:var(--cw-accent); color:var(--cw-accent-fg); display:flex;',
      'align-items:center; justify-content:center; transition:opacity .15s ease}',
    '.send:disabled{opacity:.4; cursor:not-allowed}',
    '.send:focus-visible{outline:3px solid var(--cw-accent); outline-offset:2px}',
    '.send svg{width:18px;height:18px}',
    '.hint{margin:6px 2px 0; font-size:.72rem; color:var(--cw-muted); display:flex;',
      'justify-content:space-between; gap:8px}',
    '.count.over{color:#dc2626; font-weight:600}',

    '.sr{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;',
      'clip:rect(0 0 0 0);white-space:nowrap;border:0}',

    '@media (max-width:480px){',
      '.root{bottom:14px; left:14px; right:14px; align-items:stretch}',
      '.panel{width:auto; height:calc(100vh - 100px); max-height:none; margin-bottom:12px}',
      '.bubble{align-self:', CFG.position === 'bottom-left' ? 'flex-start' : 'flex-end', '}',
    '}',
    '@media (prefers-reduced-motion: reduce){*{animation:none !important; transition:none !important}}',

    // Llamadas a la accion. Usan --cw-cta, propio, para que se distingan del resto
    // del widget y se lean como "puedes pulsar aqui", no como texto decorado.
    '.opts{display:flex;flex-wrap:wrap;gap:7px;margin:4px 0 12px;padding:0 2px}',
    '.opt{font:inherit;font-size:13.5px;font-weight:600;line-height:1.2;',
      'padding:9px 14px;border-radius:999px;cursor:pointer;text-decoration:none;',
      'display:inline-flex;align-items:center;',
      'border:1.5px solid var(--cw-cta);background:var(--cw-cta-weak);',
      'color:var(--cw-cta);',
      'transition:background .14s ease,color .14s ease,transform .08s ease}',
    '.opt:hover:not(:disabled){background:var(--cw-cta);color:var(--cw-cta-fg)}',
    '.opt:active:not(:disabled){transform:translateY(1px)}',
    '.opt:focus-visible{outline:2px solid var(--cw-cta);outline-offset:2px}',
    '.opt:disabled{opacity:.4;cursor:default;font-weight:500}',
    '.opt.sel{background:var(--cw-cta);color:var(--cw-cta-fg);',
      'border-color:var(--cw-cta);opacity:1;font-weight:600}',
    // Titulo opcional encima del grupo de botones
    '.opts-t{font-size:12.5px;color:var(--cw-muted);margin:6px 2px 2px;width:100%}',
  ].join('');

  var ICON = {
    chat: '<svg class="chat" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>',
    x:    '<svg class="x" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>',
    bot:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="8" width="18" height="12" rx="3"/><path d="M12 8V4M8 14h.01M16 14h.01"/></svg>',
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m4 12 16-8-6 16-2.5-6.5L4 12z"/></svg>',
    trash:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>',
    close:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>'
  };

  // ── Construccion del DOM ──────────────────────────────────────────────────
  var host = document.createElement('div');
  host.setAttribute('data-chat-widget', '');
  var shadow = host.attachShadow ? host.attachShadow({ mode: 'open' }) : null;
  if (!shadow) return;                                // navegador sin Shadow DOM: no molestamos

  var style = document.createElement('style');
  style.textContent = CSS;
  shadow.appendChild(style);

  var root = document.createElement('div');
  root.className = 'root';
  root.innerHTML =
    '<div class="panel" role="dialog" aria-modal="false" aria-label="' + esc(CFG.title) + '">' +
      '<div class="head">' +
        '<div class="avatar" aria-hidden="true">' + ICON.bot + '</div>' +
        '<div class="meta"><div class="t"></div><div class="s"></div></div>' +
        '<button class="reset" type="button" title="Nueva conversación" aria-label="Nueva conversación">' + ICON.trash + '</button>' +
        '<button class="close" type="button" title="Cerrar" aria-label="Cerrar chat">' + ICON.close + '</button>' +
      '</div>' +
      '<div class="log" role="log" aria-live="polite" aria-relevant="additions text" tabindex="0"></div>' +
      '<div class="foot">' +
        '<div class="row">' +
          '<textarea rows="1" aria-label="Mensaje"></textarea>' +
          '<button class="send" type="button" title="Enviar" aria-label="Enviar mensaje">' + ICON.send + '</button>' +
        '</div>' +
        '<div class="hint"><span>Enter envía · Shift+Enter salto de línea</span><span class="count"></span></div>' +
      '</div>' +
    '</div>' +
    '<button class="bubble" type="button" aria-label="Abrir chat" aria-expanded="false">' + ICON.chat + ICON.x + '</button>';
  shadow.appendChild(root);

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  var $ = function (sel) { return root.querySelector(sel); };
  var panel = $('.panel'), log = $('.log'), ta = $('textarea'),
      sendBtn = $('.send'), bubble = $('.bubble'), countEl = $('.count');

  $('.head .t').textContent = CFG.title;
  $('.head .s').textContent = CFG.subtitle;
  if (!CFG.subtitle) $('.head .s').style.display = 'none';
  ta.placeholder = CFG.placeholder;

  // ── Estado ────────────────────────────────────────────────────────────────
  var sessionId = getSessionId();
  var busy = false;
  var lastUserMessage = null;
  var isOpen = false;
  var histKey = CFG.storageKey + '.history';

  function saveHistory() {
    if (!SS) return;
    try {
      var items = [];
      log.querySelectorAll('.msg.bot, .msg.user').forEach(function (n) {
        items.push({ r: n.classList.contains('user') ? 'u' : 'b', c: n.textContent });
      });
      SS.setItem(histKey, JSON.stringify(items.slice(-60)));
    } catch (e) {}
  }
  function loadHistory() {
    if (!SS) return false;
    try {
      var items = JSON.parse(SS.getItem(histKey) || '[]');
      if (!items.length) return false;
      items.forEach(function (m) { addMsg(m.r === 'u' ? 'user' : 'bot', m.c, true); });
      return true;
    } catch (e) { return false; }
  }

  // ── Render ────────────────────────────────────────────────────────────────
  function scrollDown() { log.scrollTop = log.scrollHeight; }

  function addMsg(kind, text, silent) {
    var n = document.createElement('div');
    n.className = 'msg ' + kind;
    n.textContent = text;
    log.appendChild(n);
    scrollDown();
    if (!silent) { saveHistory(); emit(kind, text); }
    return n;
  }

  // ── Opciones pulsables que propone el servidor (campo "ui") ───────────────
  // Se pintan con textContent y el valor viaja en una propiedad JS, nunca en el
  // HTML: la respuesta del modelo no puede inyectar nada aqui.
  function addOpciones(ui) {
    // 'slots' (horarios) y 'acciones' (siguiente paso) se pintan igual.
    if (!ui || (ui.type !== 'slots' && ui.type !== 'acciones')) return;
    if (!ui.opciones || !ui.opciones.length) return;
    var box = document.createElement('div');
    box.className = 'opts';
    if (ui.titulo) {
      var t = document.createElement('div');
      t.className = 'opts-t';
      t.textContent = String(ui.titulo);
      box.appendChild(t);
    }
    ui.opciones.slice(0, 12).forEach(function (o) {
      if (!o || !o.label) return;
      if (o.url && /^https?:\/\//i.test(String(o.url))) {
        var a = document.createElement('a');
        a.className = 'opt';
        a.href = String(o.url);
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = String(o.label);
        box.appendChild(a);
        return;
      }
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'opt';
      b.textContent = String(o.label);
      b.addEventListener('click', function () {
        // Al elegir se desactivan todas: sin esto, un doble clic manda dos veces.
        Array.prototype.forEach.call(box.querySelectorAll('button'), function (x) {
          x.disabled = true;
        });
        b.classList.add('sel');
        send(String(o.valor != null ? o.valor : o.label));
      });
      box.appendChild(b);
    });
    if (!box.querySelector('button, a')) return;
    log.appendChild(box);
    scrollDown();
  }

  function addError(message, retry) {
    var n = document.createElement('div');
    n.className = 'msg err';
    n.textContent = message;
    if (retry) {
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = 'Reintentar';
      b.addEventListener('click', function () { n.remove(); send(retry); });
      n.appendChild(document.createElement('br'));
      n.appendChild(b);
    }
    log.appendChild(n);
    scrollDown();
    return n;
  }

  var typingNode = null;
  function typing(on) {
    if (on && !typingNode) {
      typingNode = document.createElement('div');
      typingNode.className = 'typing';
      typingNode.setAttribute('aria-label', 'El asistente está escribiendo');
      typingNode.innerHTML = '<i></i><i></i><i></i>';
      log.appendChild(typingNode);
      scrollDown();
    } else if (!on && typingNode) {
      typingNode.remove();
      typingNode = null;
    }
  }

  function emit(kind, text) {
    try {
      document.dispatchEvent(new CustomEvent('chatwidget:message', {
        detail: { role: kind === 'user' ? 'user' : 'assistant', content: text, sessionId: sessionId }
      }));
    } catch (e) {}
  }

  function setBusy(v) {
    busy = v;
    sendBtn.disabled = v || !ta.value.trim() || ta.value.length > CFG.maxChars;
  }

  // ── Transporte ────────────────────────────────────────────────────────────
  function payload(message) {
    return JSON.stringify({
      sessionId: sessionId,
      message: message,
      meta: {
        url: location.href,
        referrer: document.referrer || '',
        locale: navigator.language || '',
        title: document.title || '',
        email: CFG.email || ''
      }
    });
  }

  function httpErrorMessage(status, body) {
    if (body && body.error && body.error.message) return body.error.message;
    if (status === 429) return 'Demasiadas peticiones. Espera un momento e intenta de nuevo.';
    if (status === 413) return 'El mensaje es demasiado largo.';
    if (status === 400) return 'No pude entender la petición.';
    if (status >= 500)  return 'El asistente no está disponible ahora mismo.';
    return 'No pude enviar el mensaje.';
  }

  function postJSON(path, body, signal) {
    return fetch(CFG.api + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body,
      signal: signal,
      credentials: 'omit',
      mode: 'cors'
    });
  }

  function sendSync(message) {
    var ctrl = new AbortController();
    var to = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
    return postJSON('/chat', payload(message), ctrl.signal).then(function (res) {
      clearTimeout(to);
      return res.text().then(function (txt) {
        var data = null;
        try { data = txt ? JSON.parse(txt) : null; } catch (e) {}
        if (!res.ok) { var err = new Error('http'); err.status = res.status; err.body = data; throw err; }
        var reply = data && (data.reply || data.message || data.text);
        if (!reply) { var e2 = new Error('empty'); e2.status = 502; throw e2; }
        // "ui" es opcional: si el servidor no lo manda, el widget se comporta
        // igual que siempre. El texto de reply describe las mismas opciones.
        return { reply: reply, ui: data && data.ui };
      });
    });
  }

  function sendStream(message, onDelta) {
    var ctrl = new AbortController();
    var got = false;
    var to = setTimeout(function () { if (!got) ctrl.abort(); }, STREAM_FIRST_CHUNK_MS);

    return postJSON('/chat/stream', payload(message), ctrl.signal).then(function (res) {
      var ct = res.headers.get('content-type') || '';
      if (!res.ok || ct.indexOf('text/event-stream') === -1 || !res.body) {
        clearTimeout(to);
        var err = new Error('nostream'); err.fallback = true; throw err;
      }
      var reader = res.body.getReader();
      var dec = new TextDecoder();
      var buf = '', full = '';

      function pump() {
        return reader.read().then(function (r) {
          if (r.done) { clearTimeout(to); return full; }
          got = true; clearTimeout(to);
          buf += dec.decode(r.value, { stream: true });
          var lines = buf.split('\n');
          buf = lines.pop();
          for (var i = 0; i < lines.length; i++) {
            var line = lines[i].trim();
            if (!line || line.indexOf('data:') !== 0) continue;
            var raw = line.slice(5).trim();
            if (raw === '[DONE]') { return full; }
            var chunk = '';
            try {
              var o = JSON.parse(raw);
              chunk = o.delta || o.content || o.text ||
                      (o.choices && o.choices[0] && o.choices[0].delta && o.choices[0].delta.content) || '';
            } catch (e) { chunk = raw; }
            if (chunk) { full += chunk; onDelta(full); }
          }
          return pump();
        });
      }
      return pump();
    });
  }

  // ── Envio ─────────────────────────────────────────────────────────────────
  function send(message) {
    message = (message == null ? ta.value : message).trim();
    if (!message || busy) return;
    if (message.length > CFG.maxChars) { addError('El mensaje supera los ' + CFG.maxChars + ' caracteres.'); return; }

    lastUserMessage = message;
    addMsg('user', message);
    ta.value = ''; autosize(); updateCount();
    setBusy(true); typing(true);

    var done = function (reply) {
      typing(false); setBusy(false);
      if (reply != null) { saveHistory(); emit('bot', reply); }
      ta.focus();
    };
    var fail = function (e) {
      typing(false); setBusy(false);
      if (e && e.name === 'AbortError') { addError('La respuesta tardó demasiado.', message); return; }
      addError(httpErrorMessage(e && e.status, e && e.body), message);
    };

    if (CFG.stream) {
      var node = null;
      sendStream(message, function (text) {
        typing(false);
        if (!node) node = addMsg('bot', '', true);
        node.textContent = text;
        scrollDown();
      }).then(function (full) {
        if (!node && full) addMsg('bot', full, true);
        done(full);
      }).catch(function (e) {
        if (node) node.remove();
        if (e && (e.fallback || e.name === 'AbortError')) {
          if (window.console) console.warn('[chat-widget] streaming no disponible, uso /chat');
          sendSync(message).then(function (r) {
            addMsg('bot', r.reply, true); addOpciones(r.ui); done(r.reply);
          }).catch(fail);
        } else { fail(e); }
      });
    } else {
      sendSync(message).then(function (r) {
        typing(false); addMsg('bot', r.reply, true); addOpciones(r.ui); done(r.reply);
      }).catch(fail);
    }
  }

  // ── Interaccion ───────────────────────────────────────────────────────────
  function autosize() {
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 120) + 'px';
  }
  function updateCount() {
    var n = ta.value.length;
    countEl.textContent = n > CFG.maxChars * 0.8 ? (n + ' / ' + CFG.maxChars) : '';
    countEl.classList.toggle('over', n > CFG.maxChars);
    sendBtn.disabled = busy || !ta.value.trim() || n > CFG.maxChars;
  }

  ta.addEventListener('input', function () { autosize(); updateCount(); });
  ta.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  });
  sendBtn.addEventListener('click', function () { send(); });
  bubble.addEventListener('click', function () { toggle(); });
  $('.close').addEventListener('click', function () { close(); });
  $('.reset').addEventListener('click', function () { reset(); });

  // Trampa de foco + Esc
  panel.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { e.stopPropagation(); close(); return; }
    if (e.key !== 'Tab') return;
    var f = Array.prototype.filter.call(
      panel.querySelectorAll('button, textarea, [tabindex]:not([tabindex="-1"])'),
      function (n) { return !n.disabled && n.offsetParent !== null; });
    if (!f.length) return;
    var first = f[0], last = f[f.length - 1], a = shadow.activeElement;
    if (e.shiftKey && a === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && a === last) { e.preventDefault(); first.focus(); }
  });

  function open() {
    if (isOpen) return;
    isOpen = true;
    root.classList.add('open');
    bubble.setAttribute('aria-expanded', 'true');
    bubble.setAttribute('aria-label', 'Cerrar chat');
    setTimeout(function () { ta.focus(); scrollDown(); }, 60);
  }
  function close() {
    if (!isOpen) return;
    isOpen = false;
    root.classList.remove('open');
    bubble.setAttribute('aria-expanded', 'false');
    bubble.setAttribute('aria-label', 'Abrir chat');
    bubble.focus();
  }
  function toggle() { isOpen ? close() : open(); }

  function reset() {
    log.innerHTML = '';
    sessionId = uuid();
    if (LS) { try { LS.setItem(CFG.storageKey + '.sessionId', sessionId); } catch (e) {} }
    if (SS) { try { SS.removeItem(histKey); } catch (e) {} }
    if (CFG.greeting) addMsg('bot', CFG.greeting, true);
    ta.focus();
  }

  // ── Arranque ──────────────────────────────────────────────────────────────
  var mounted = false;
  document.addEventListener('DOMContentLoaded', mount);
  if (document.readyState !== 'loading') mount();
  function mount() {
    if (mounted) return;
    mounted = true;
    (document.body || document.documentElement).appendChild(host);
    if (!loadHistory() && CFG.greeting) addMsg('bot', CFG.greeting, true);
    updateCount();
    if (CFG.openOnLoad) open();
  }

  window.ChatWidget = {
    version: '1.0.0',
    open: open,
    close: close,
    toggle: toggle,
    reset: reset,
    send: function (t) { open(); send(t); },
    get sessionId() { return sessionId; },
    config: CFG
  };
})();
