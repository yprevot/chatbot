/*
 * Tablas con búsqueda, orden y paginación. Sin dependencias.
 *
 * Se activa en cualquier <table data-tabla>. Atributos opcionales:
 *   data-tabla-pagina="25"     filas por página (0 = sin paginar)
 *   data-tabla-buscar="no"     oculta el buscador
 * En las celdas:
 *   data-orden="<valor>"       clave de orden explícita (fechas, precios)
 * En las cabeceras:
 *   data-no-orden              esa columna no se ordena (la de acciones)
 *
 * Solo oculta y reordena <tr>. Los formularios de cada fila se asocian por el
 * atributo form=, no por anidamiento, asi que reordenar no los rompe.
 */
(function () {
  'use strict';

  function sinAcentos(s) {
    return (s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  }

  function clave(celda) {
    if (!celda) return '';
    var e = celda.getAttribute('data-orden');
    return e !== null ? e : celda.textContent.trim();
  }

  // Devuelve numero si todo el valor lo es (admite $ 1.234,56 y 1,234.56)
  function comoNumero(v) {
    var t = String(v).replace(/[\s$€]/g, '');
    if (!t) return null;
    if (/^-?\d{1,3}(\.\d{3})*(,\d+)?$/.test(t)) t = t.replace(/\./g, '').replace(',', '.');
    else t = t.replace(/,/g, '');
    if (!/^-?\d*\.?\d+$/.test(t)) return null;
    var n = parseFloat(t);
    return isNaN(n) ? null : n;
  }

  function crear(tag, clase, texto) {
    var el = document.createElement(tag);
    if (clase) el.className = clase;
    if (texto != null) el.textContent = texto;
    return el;
  }

  function montar(tabla) {
    var tbody = tabla.tBodies[0];
    if (!tbody) return;
    var filas = Array.prototype.slice.call(tbody.rows);
    // Las filas de formulario "añadir" se quedan siempre al final y no se filtran.
    var fijas = filas.filter(function (f) { return f.hasAttribute('data-fija'); });
    var datos = filas.filter(function (f) { return !f.hasAttribute('data-fija'); });
    if (!datos.length) return;

    var porPagina = parseInt(tabla.getAttribute('data-tabla-pagina') || '25', 10);
    var conBuscador = tabla.getAttribute('data-tabla-buscar') !== 'no' && datos.length > 8;
    var pagina = 1, orden = { col: -1, asc: true }, visibles = datos;

    // ── Barra superior ─────────────────────────────────────────────────────
    var barra = crear('div', 'tabla-barra');
    var buscador = null;
    if (conBuscador) {
      var lupa = crear('label', 'tabla-buscar');
      lupa.appendChild(crear('span', null, 'Buscar'));
      buscador = document.createElement('input');
      buscador.type = 'search';
      buscador.placeholder = 'Escribe para filtrar…';
      buscador.setAttribute('aria-label', 'Filtrar la tabla');
      lupa.appendChild(buscador);
      barra.appendChild(lupa);
    }
    var estado = crear('div', 'tabla-estado');
    barra.appendChild(estado);
    tabla.parentNode.insertBefore(barra, tabla);

    var pie = crear('div', 'tabla-pie');
    tabla.parentNode.insertBefore(pie, tabla.nextSibling);

    var sinRes = crear('div', 'tabla-vacio', 'Nada coincide con esa búsqueda.');
    sinRes.hidden = true;
    tabla.parentNode.insertBefore(sinRes, pie);

    // ── Cabeceras ordenables ───────────────────────────────────────────────
    var ths = tabla.tHead ? Array.prototype.slice.call(tabla.tHead.rows[0].cells) : [];
    ths.forEach(function (th, i) {
      if (th.hasAttribute('data-no-orden') || !th.textContent.trim()) return;
      th.classList.add('ord');
      th.tabIndex = 0;
      th.setAttribute('role', 'button');
      th.setAttribute('aria-label', 'Ordenar por ' + th.textContent.trim());
      var activar = function () {
        orden = { col: i, asc: orden.col === i ? !orden.asc : true };
        ths.forEach(function (o) { o.classList.remove('asc', 'desc'); });
        th.classList.add(orden.asc ? 'asc' : 'desc');
        ordenar(); pagina = 1; pintar();
      };
      th.addEventListener('click', activar);
      th.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); activar(); }
      });
    });

    function ordenar() {
      if (orden.col < 0) return;
      var c = orden.col, signo = orden.asc ? 1 : -1;
      visibles.sort(function (a, b) {
        var va = clave(a.cells[c]), vb = clave(b.cells[c]);
        var na = comoNumero(va), nb = comoNumero(vb);
        if (na !== null && nb !== null) return (na - nb) * signo;
        return sinAcentos(va).localeCompare(sinAcentos(vb), 'es') * signo;
      });
    }

    function filtrar() {
      var q = sinAcentos(buscador ? buscador.value.trim() : '');
      visibles = !q ? datos.slice() : datos.filter(function (f) {
        return sinAcentos(f.textContent).indexOf(q) !== -1;
      });
      ordenar();
    }

    function pintar() {
      var total = visibles.length;
      var paginas = porPagina > 0 ? Math.max(1, Math.ceil(total / porPagina)) : 1;
      if (pagina > paginas) pagina = paginas;
      var desde = porPagina > 0 ? (pagina - 1) * porPagina : 0;
      var hasta = porPagina > 0 ? Math.min(desde + porPagina, total) : total;

      datos.forEach(function (f) { f.hidden = true; });
      var enPagina = visibles.slice(desde, hasta);
      enPagina.forEach(function (f) { f.hidden = false; tbody.appendChild(f); });
      fijas.forEach(function (f) { tbody.appendChild(f); });

      sinRes.hidden = total > 0;
      estado.textContent = total === 0 ? ''
        : (total === datos.length
            ? 'Mostrando ' + (desde + 1) + '–' + hasta + ' de ' + total
            : 'Mostrando ' + (desde + 1) + '–' + hasta + ' de ' + total +
              ' (filtradas de ' + datos.length + ')');

      pie.textContent = '';
      if (paginas <= 1) return;
      var nav = crear('nav', 'tabla-pag');
      nav.setAttribute('aria-label', 'Paginación');
      var boton = function (txt, destino, activo, deshab) {
        var b = crear('button', activo ? 'on' : null, txt);
        b.type = 'button';
        if (deshab) b.disabled = true;
        else b.addEventListener('click', function () { pagina = destino; pintar(); });
        nav.appendChild(b);
      };
      boton('‹', pagina - 1, false, pagina === 1);
      var ini = Math.max(1, pagina - 2), fin = Math.min(paginas, ini + 4);
      ini = Math.max(1, fin - 4);
      for (var p = ini; p <= fin; p++) boton(String(p), p, p === pagina, false);
      boton('›', pagina + 1, false, pagina === paginas);
      pie.appendChild(nav);
    }

    if (buscador) {
      var t;
      buscador.addEventListener('input', function () {
        clearTimeout(t);
        t = setTimeout(function () { filtrar(); pagina = 1; pintar(); }, 120);
      });
    }
    filtrar(); pintar();
  }

  document.addEventListener('DOMContentLoaded', function () {
    Array.prototype.forEach.call(document.querySelectorAll('table[data-tabla]'), montar);
  });
})();
