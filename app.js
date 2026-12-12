(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  const route = BatteryLogic.parseShortCode(location.pathname);
  const requestedModel = query.get('m') || (route ? route.model_code : '');
  const requestedBatch = query.get('b') || '';
  const requestedDate = route ? route.manufacture_date : '';
  const requestedShortCode = route ? route.short_code : '';
  const stored = localStorage.getItem('boyan-language');
  let language = stored || BatteryLogic.detectLanguage(navigator.language);
  let model = null;
  let batch = null;
  let currentError = '';
  let documentsCache = [];

  const binIcon = '<svg viewBox="0 0 48 48" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2"><path d="M13 15h22l-2 25H15zM10 11h28M19 11V7h10v4M20 20v13M28 20v13M5 5l38 38"/></g></svg>';

  // B 方案新增文案：仅中英双语，其余语言由 c() 回退英文，避免触碰 466KB 的 content.js。
  const EXTRA_I18N = {
    zh: {
      verify_eyebrow: '欧盟电池法规 · 产品信息',
      ce_compliant: 'CE 符合',
      chip_heavy_nd: '重金属 {n} 项未检出',
      chip_decl_signed: '声明已签署',
      chip_batch_traceable: '批次可追溯',
      verify_hint: '向下查看完整证据与合规文件',
      g2_tail: '{n} 项',
      g5_tail: '必读',
      g6_tail: '法规第 6 / 13 条',
      g7_tail: '{n} 份可下载',
      sub_reports: '测试报告',
      view_declaration: '查看声明',
      field_capacity: '容量',
      registered_address: '注册地址',
      complies_regulation: '符合欧盟法规 (EU) 2023/1542'
    },
    en: {
      verify_eyebrow: 'EU Battery Regulation · Product Information',
      ce_compliant: 'CE Compliant',
      chip_heavy_nd: '{n} heavy metals not detected',
      chip_decl_signed: 'Declaration signed',
      chip_batch_traceable: 'Batch traceable',
      verify_hint: 'Scroll for full evidence and compliance documents',
      g2_tail: '{n} items',
      g5_tail: 'Must read',
      g6_tail: 'Regulation Art. 6 / 13',
      g7_tail: '{n} downloadable',
      sub_reports: 'Test reports',
      view_declaration: 'View declaration',
      field_capacity: 'Capacity',
      registered_address: 'Registered address',
      complies_regulation: 'Complies with EU Regulation (EU) 2023/1542'
    }
  };

  function t(key) {
    return (TRANSLATIONS[language] && TRANSLATIONS[language][key]) || TRANSLATIONS.en[key] || key;
  }

  // 内容包：先查 CONTENT_I18N，再查 EXTRA_I18N，缺语言回退英文。
  function c(key) {
    const pack = (typeof CONTENT_I18N !== 'undefined') ? CONTENT_I18N : {};
    const langPack = pack[language] || {};
    const extraLang = EXTRA_I18N[language] || {};
    let translated = langPack[key];
    if (translated === undefined || translated === '') translated = extraLang[key];
    if (translated !== undefined && translated !== '') return translated;
    const english = pack.en && pack.en[key];
    if (english !== undefined) return english;
    const extraEn = EXTRA_I18N.en || {};
    return extraEn[key] !== undefined ? extraEn[key] : key;
  }

  // 导航短标签：26 语齐全，位于 content.js 的 NAVIGATION_I18N（独立于 CONTENT_I18N）。
  function nav(key) {
    const pack = (typeof NAVIGATION_I18N !== 'undefined') ? NAVIGATION_I18N : {};
    return (pack[language] && pack[language][key]) || (pack.en && pack.en[key]) || key;
  }

  // 带占位符替换：cf('chip_heavy_nd', { n: 3 })
  function cf(key, vars) {
    let text = c(key);
    Object.keys(vars || {}).forEach((k) => {
      text = text.replace(new RegExp(`\\{${k}\\}`, 'g'), String(vars[k]));
    });
    return text;
  }

  function localize(value) {
    return (typeof value === 'string' && value.startsWith('@')) ? c(value.slice(1)) : value;
  }

  function localizedField(obj, base) {
    if (!obj) return '';
    const localized = obj[`${base}_${language}`];
    return (localized !== undefined && localized !== '') ? localized : (obj[base] || '');
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function appendLines(node, value) {
    const lines = String(value || '').split(/<br\s*\/?>|\n/i);
    lines.forEach((line, index) => {
      if (index) node.append(document.createElement('br'));
      node.append(document.createTextNode(line));
    });
    return node;
  }

  function anchor(text, href, className = 'doc-act', download = false) {
    const node = element('a', className, text);
    node.href = href;
    node.target = '_blank';
    node.rel = 'noopener noreferrer';
    if (download) node.setAttribute('download', '');
    return node;
  }

  // ---- 语言下拉（单一权威来源：.lang-dropdown.open） ----
  function initLanguages() {
    const dropdown = $('lang-dropdown');
    const trigger = $('lang-trigger');
    const panel = $('lang-panel');

    panel.replaceChildren();
    BatteryLogic.languages.forEach((code) => {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'lang-item';
      item.dataset.code = code;
      item.setAttribute('role', 'option');
      item.tabIndex = -1;

      const flag = document.createElement('img');
      flag.className = 'lang-flag';
      flag.src = `./assets/flags/${code}.svg`;
      flag.alt = '';
      flag.loading = 'lazy';

      const badge = document.createElement('span');
      badge.className = 'lang-code';
      badge.textContent = code.toUpperCase();

      const name = document.createElement('span');
      name.className = 'lang-name';
      name.textContent = (TRANSLATIONS[code] && TRANSLATIONS[code].name) || code;

      const check = document.createElement('span');
      check.className = 'lang-check';
      check.setAttribute('aria-hidden', 'true');
      check.textContent = '✓';

      item.append(flag, badge, name, check);
      item.addEventListener('click', () => selectLanguage(code));
      panel.append(item);
    });

    function isOpen() { return dropdown.classList.contains('open'); }
    function openPanel() {
      dropdown.classList.add('open');
      trigger.setAttribute('aria-expanded', 'true');
      panel.hidden = false;
    }
    function closePanel() {
      dropdown.classList.remove('open');
      trigger.setAttribute('aria-expanded', 'false');
      panel.hidden = true;
    }
    function togglePanel() { isOpen() ? closePanel() : openPanel(); }

    trigger.addEventListener('click', (e) => { e.stopPropagation(); togglePanel(); });
    panel.addEventListener('click', (e) => e.stopPropagation());

    document.addEventListener('click', () => { if (isOpen()) closePanel(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && isOpen()) { closePanel(); trigger.focus(); }
    });

    function focusItem(delta) {
      const items = [...panel.querySelectorAll('.lang-item')];
      if (!items.length) return;
      let idx = items.indexOf(document.activeElement);
      if (idx < 0) idx = items.findIndex((el) => el.classList.contains('active'));
      if (idx < 0) idx = 0;
      idx = (idx + delta + items.length) % items.length;
      items[idx].focus();
    }
    trigger.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen()) openPanel();
        focusItem(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        togglePanel();
      }
    });
    panel.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        focusItem(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const el = document.activeElement;
        if (el && el.dataset && el.dataset.code) selectLanguage(el.dataset.code);
      }
    });

    syncLanguageUI();

    function selectLanguage(code) {
      if (!BatteryLogic.languages.includes(code)) return;
      language = code;
      localStorage.setItem('boyan-language', language);
      closePanel();
      render();
    }
  }

  function syncLanguageUI() {
    const flag = $('lang-trigger-flag');
    const name = $('lang-trigger-name');
    if (!flag || !name) return;
    const meta = TRANSLATIONS[language] || TRANSLATIONS.en;
    flag.src = `./assets/flags/${language}.svg`;
    name.textContent = (meta && meta.name) || language;
    document.querySelectorAll('.lang-item').forEach((el) => {
      const active = el.dataset.code === language;
      el.classList.toggle('active', active);
      el.setAttribute('aria-selected', active ? 'true' : 'false');
    });
  }

  // ---- B 方案渲染积木 ----
  function field(labelText, value) {
    const wrap = element('div', 'field');
    wrap.append(element('span', 'k', labelText), element('span', 'v', localize(value)));
    return wrap;
  }
  function subhead(text) { return element('div', 'subhead', text); }
  function valueLine(...nodes) {
    const wrap = element('div', 'value-line');
    wrap.append(...nodes);
    return wrap;
  }
  function tag(text, kind) { return element('span', `tag ${kind || ''}`.trim(), text); }

  function group(id, index, title, tail, open, ...nodes) {
    const d = element('details', 'group');
    d.id = id;
    if (open) d.open = true;
    const summary = element('summary', 'g-head');
    summary.append(
      element('span', 'idx', String(index).padStart(2, '0')),
      element('span', 'title', title)
    );
    if (tail) summary.append(element('span', 'tail', tail));
    summary.append(element('span', 'caret', ''));
    const body = element('div', 'g-body');
    body.append(...nodes);
    d.append(summary, body);
    return d;
  }

  function nimhCategory(payload) {
    return payload.chemistry === 'Ni-MH' ? c('nimh.category') : c('cat_v');
  }

  function renderVerify() {
    const heavyRows = (model.heavy_metals && model.heavy_metals.rows) || [];
    const ndCount = heavyRows.filter((r) => r.result === 'ND').length;
    const chips = [];
    if (ndCount > 0) chips.push(element('span', 'status-chip ok', cf('chip_heavy_nd', { n: ndCount })));
    if (model.doc_url) chips.push(element('span', 'status-chip', c('chip_decl_signed')));
    if (batch.short_code) chips.push(element('span', 'status-chip', c('chip_batch_traceable')));
    $('status-row').replaceChildren(...chips);

    const cells = [
      [c('bch'), batch.batch, 'verify-batch', false],
      [c('dat'), formatDate(batch.manufacture_date), '', false],
      ['', c('complies_regulation'), '', true]
    ];
    const grid = $('verify-grid');
    grid.replaceChildren();
    cells.forEach(([k, v, idAttr, wide]) => {
      const cell = element('div', wide ? 'verify-cell wide' : 'verify-cell');
      const val = element('span', 'v', v);
      if (idAttr) val.id = idAttr;
      if (k) cell.append(element('span', 'k', k));
      cell.append(val);
      grid.append(cell);
    });

    $('product-eyebrow').textContent = c('verify_eyebrow');
    $('ce-pill').textContent = c('ce_compliant');
    $('verify-hint').textContent = c('verify_hint');
  }

  function g1Manufacturer(company) {
    const nodes = [
      field(c('s1'), localizedField(company, 'manufacturer')),
      field(c('registered_address'), localizedField(company, 'legal_address')),
      field(c('loc'), localizedField(company, 'manufacturing_place'))
    ];
    if (company.phone) nodes.push(field(c('ph'), company.phone));
    if (company.mobile) nodes.push(field(c('mob'), company.mobile));
    if (company.contact_name) nodes.push(field(c('ctc'), company.contact_name));
    if (company.email) nodes.push(field(c('email'), company.email));
    if (company.website) nodes.push(field(c('web'), company.website.replace(/^https?:\/\//, '')));
    return group('g1', 1, c('s1'), '', false, ...nodes);
  }

  function g2Specs() {
    const company = model.company || {};
    const nimh = model.chemistry === 'Ni-MH';
    const nodes = [
      field(c('pn'), nimh ? c('nimh.battery_name') : c('pn_v')),
      field(c('cat'), nimhCategory(model)),
      field(c('mdl'), model.sales_model),
      field(c('bch'), batch.batch),
      field(c('dat'), formatDate(batch.manufacture_date)),
      field(c('loc'), localizedField(company, 'manufacturing_place')),
      field(c('chem'), model.chemistry_label),
      field(c('dimensions'), model.dimensions_display),
      field(c('wt'), model.mass_display),
      field(c('v'), `${model.nominal_voltage_v} V`),
      field(c('cap'), model.capacity_display)
    ];
    if (batch.short_code) nodes.push(field('SN', batch.short_code));
    return group('g2', 2, c('s2'), cf('g2_tail', { n: nodes.length }), false, ...nodes);
  }

  function g3HeavyMetals() {
    const hm = model.heavy_metals;
    const nimh = model.chemistry === 'Ni-MH';
    const empty = element('p', 'value-line', c('nd'));
    if (!hm) return group('g3', 3, c('heavy_metals_title'), '', false, empty);

    const translated = nimh ? c('nimh.hazardous_table') : null;
    const conclusionLabel = translated && translated.conclusion ? translated.conclusion.label : c('conclusion');
    const conclusionValue = translated && translated.conclusion ? translated.conclusion.value : c('pass');

    const nodes = [];
    const note = element('div', 'note');
    note.append(element('span', '', `${c('report_no')}: ${hm.report_no} · ${hm.lab} · ${hm.date}`));
    if (hm.method) note.append(element('span', '', `${c('test_method')}: ${hm.method}`));
    nodes.push(note);

    const table = element('table', 'hm-table');
    const thead = document.createElement('thead');
    const head = document.createElement('tr');
    const headers = translated && translated.cols ? translated.cols : ['', c('limit'), c('unit'), 'MDL', c('result')];
    headers.forEach((value) => head.append(element('th', '', value)));
    thead.append(head);
    table.append(thead);

    const tbody = document.createElement('tbody');
    hm.rows.forEach((item, index) => {
      const tr = document.createElement('tr');
      const name = translated && translated.rows && translated.rows[index]
        ? translated.rows[index][0]
        : item.item;
      [name, item.limit, item.unit, item.mdl, item.result].forEach((value) => tr.append(element('td', '', value)));
      tbody.append(tr);
    });
    const cRow = element('tr', 'hm-pass');
    const cFirst = element('td', '', conclusionLabel);
    const cSecond = element('td', '', conclusionValue);
    cSecond.colSpan = 4;
    cRow.append(cFirst, cSecond);
    tbody.append(cRow);
    table.append(tbody);

    const scroll = element('div', 'tbl-scroll');
    scroll.append(table);
    nodes.push(scroll);
    nodes.push(valueLine(tag(conclusionValue, 'ok')));
    const reach = nimh ? c('nimh.reach_statement') : c('reach_statement');
    if (reach) nodes.push(appendLines(element('p', 'value-line', reach)));

    const tail = hm.lab ? `${hm.lab} · ${conclusionValue}` : '';
    return group('g3', 3, c('heavy_metals_title'), tail, false, ...nodes);
  }

  function chemistryTable(composition) {
    const table = element('table', 'chem-tbl');
    const thead = document.createElement('thead');
    const head = document.createElement('tr');
    [c('ch_nm'), 'CAS', c('ch_pct')].forEach((value) => head.append(element('th', '', value)));
    thead.append(head);
    table.append(thead);
    const tbody = document.createElement('tbody');
    composition.forEach((item) => {
      const tr = document.createElement('tr');
      const name = element('td', '');
      name.append(element('span', 'chem-name', c(item.name_key)));
      if (item.formula) name.append(element('span', 'chem-formula', ` ${item.formula}`));
      tr.append(name, element('td', '', item.cas || '—'), element('td', '', item.percentage || ''));
      tbody.append(tr);
    });
    table.append(tbody);
    return table;
  }

  function g4Chemistry() {
    const nodes = [];
    const scroll = element('div', 'tbl-scroll');
    scroll.append(chemistryTable(model.chemical_composition || []));
    nodes.push(scroll);

    const materialTags = model.critical_material_tags || [];
    if (materialTags.length) {
      const tags = element('div', 'value-line tags');
      materialTags.forEach((key) => tags.append(tag(c(key), 'ok')));
      nodes.push(subhead(c('s7')), tags);
    }
    const hazardous = model.hazardous_composition || [];
    if (hazardous.length) {
      const tags = element('div', 'value-line tags');
      hazardous.forEach((item) => tags.append(tag(c(item.name_key), 'warn')));
      nodes.push(subhead(c('hs_label')), tags);
    }
    return group('g4', 4, nav('nav_chemistry'), cf('g2_tail', { n: (model.chemical_composition || []).length }), false, ...nodes);
  }

  function symbolItems(nimh) {
    const list = element('div', 'sym-list');
    const ce = element('div', 'sym-item');
    ce.append(element('span', 'sym-ico ce-mark', 'CE'));
    const ceText = element('span', 'sym-txt');
    ceText.append(element('span', 'sym-n', c('sym_ce_n')), element('span', 'sym-d', c('sym_ce_d')));
    ce.append(ceText);

    const bin = element('div', 'sym-item');
    const binWrap = element('span', 'sym-ico');
    binWrap.innerHTML = binIcon;
    const binText = element('span', 'sym-txt');
    binText.append(element('span', 'sym-n', c('sym_bin_n')), element('span', 'sym-d', c('sym_bin_d')));
    bin.append(binWrap, binText);
    list.append(ce, bin);
    if (nimh) list.append(appendLines(element('p', 'symbol-extra', c('nimh.disclaimer_text'))));
    return list;
  }

  function g5Safety() {
    const nimh = model.chemistry === 'Ni-MH';
    const nodes = [];
    nodes.push(valueLine(tag(c('nimh.battery_warning'), 'bad')));
    if (nimh) nodes.push(appendLines(element('p', 'value-line', c('nimh.warning_desc'))));
    const instructions = nimh ? c('nimh.instructions_safety') : c('li.instructions_safety');
    if (typeof instructions === 'string' && instructions) {
      nodes.push(appendLines(element('p', 'value-line', instructions)));
    }
    return group('g5', 5, nav('nav_safety'), c('g5_tail'), false, ...nodes);
  }

  function g6Waste() {
    const nimh = model.chemistry === 'Ni-MH';
    const nodes = [];
    nodes.push(valueLine(tag(nimh ? c('nimh.separate_collection') : t('separateCollection'), 'bad')));
    nodes.push(subhead(nimh ? c('nimh.waste_title') : c('waste_title')));
    if (nimh) {
      (c('nimh.waste_sections') || []).forEach((section, index) => {
        nodes.push(element('b', '', `${String.fromCharCode(97 + index)}) ${section.title}`));
        nodes.push(appendLines(element('p', 'value-line', section.content)));
      });
      nodes.push(subhead(c('sym_title')), symbolItems(true));
      nodes.push(subhead(c('waste_f_title')));
      nodes.push(appendLines(element('p', 'value-line', c('nimh.footer_text'))));
    } else {
      ['a', 'b', 'c', 'd'].forEach((letter) => {
        nodes.push(subhead(c(`waste_${letter}_title`)));
        nodes.push(appendLines(element('p', 'value-line', c(`waste_${letter}`))));
      });
      nodes.push(subhead(c('sym_title')), symbolItems(false));
      nodes.push(subhead(c('waste_f_title')));
      nodes.push(appendLines(element('p', 'value-line', c('waste_f'))));
    }
    return group('g6', 6, nav('nav_recycling'), c('g6_tail'), false, ...nodes);
  }

  function g7Compliance() {
    const nimh = model.chemistry === 'Ni-MH';
    const nodes = [];
    nodes.push(subhead(c('doc_title')));
    nodes.push(appendLines(element('p', 'value-line', nimh ? c('nimh.conformity_text') : c('doc_text'))));
    if (model.doc_url) {
      const line = element('div', 'value-line');
      line.append(anchor(c('view_declaration'), model.doc_url, 'doc-act primary'));
      nodes.push(line);
    }
    const groupKey = model.chemistry === 'Li-ion' ? 'li' : 'nimh';
    const documents = documentsCache.filter((item) => item.group === groupKey || item.group === 'common');
    nodes.push(subhead(c('sub_reports')));
    documents.forEach((item) => {
      const rowEl = element('div', 'doc');
      const name = item.name_key ? c(item.name_key) : item.name;
      const nameEl = element('div', 'doc-name');
      nameEl.append(element('span', '', name));
      if (item.size_kb) nameEl.append(element('span', 'doc-meta', `PDF · ${item.size_kb} KB`));
      rowEl.append(
        nameEl,
        anchor(c('rep_view'), item.url),
        anchor(c('rep_dl'), item.url, 'doc-act', true)
      );
      nodes.push(rowEl);
    });
    return group('g7', 7, c('doc_title'), cf('g7_tail', { n: documents.length }), false, ...nodes);
  }

  function formatDate(value) {
    try {
      return new Intl.DateTimeFormat(language, { year: 'numeric', month: 'long', day: 'numeric' }).format(new Date(`${value}T00:00:00`));
    } catch (error) {
      return value;
    }
  }

  function render() {
    document.documentElement.lang = language;
    $('print-label').textContent = t('print');
    $('print').setAttribute('aria-label', t('print'));
    $('language-label').textContent = t('language');
    syncLanguageUI();
    $('loading-text').textContent = t('loading');
    $('error-title').textContent = t('errorTitle');
    if (currentError) $('error-message').textContent = t(currentError);
    document.title = model ? `BOYAN ${model.sales_model} — ${t('title')}` : `BOYAN — ${t('title')}`;
    if (!model || !batch) return;

    const company = model.company || {};
    $('brand').textContent = company.wordmark_main || company.brand || 'BOYAN';
    $('brand-sub').textContent = company.wordmark_sub || 'POWER SUPPLY';
    $('product-title').textContent = `${model.chemistry} ${model.sales_model}`;
    $('product-code').textContent = model.model_code;
    $('footer-company').textContent = `${localizedField(company, 'manufacturer')} · ${c('eu_regulation')}`;

    renderVerify();
    // 重建分组前快照展开状态，避免切换语言时丢失用户已展开的分组。
    const groupsEl = $('groups');
    const openState = {};
    groupsEl.querySelectorAll('details.group').forEach((d) => { openState[d.id] = d.hasAttribute('open'); });
    const groups = [
      g1Manufacturer(company),
      g2Specs(),
      g3HeavyMetals(),
      g4Chemistry(),
      g5Safety(),
      g6Waste(),
      g7Compliance()
    ];
    groups.forEach((d) => { if (openState[d.id]) d.open = true; });
    groupsEl.replaceChildren(...groups);

    // 手风琴互斥：展开一个板块时自动收起其余已展开的板块（toggle 不冒泡，用捕获阶段）。
    if (!groupsEl.dataset.accordion) {
      groupsEl.dataset.accordion = '1';
      groupsEl.addEventListener('toggle', (event) => {
        const current = event.target;
        if (!current.classList || !current.classList.contains('group') || !current.open) return;
        groupsEl.querySelectorAll('details.group[open]').forEach((other) => {
          if (other !== current) other.open = false;
        });
      }, true);
    }

    const demo = batch.status === 'demo';
    $('demo-banner').hidden = !demo;
    $('demo-title').textContent = demo ? t('demo') : '';
    $('demo-note').textContent = demo ? t('demoNote') : '';
  }

  function fail(key) {
    currentError = key;
    $('loading').hidden = true;
    $('product').hidden = true;
    $('demo-banner').hidden = true;
    $('error').hidden = false;
    $('error-title').textContent = t('errorTitle');
    $('error-message').textContent = t(key);
  }

  async function load() {
    initLanguages();
    $('print').addEventListener('click', () => window.print());
    if (!requestedModel || (!requestedBatch && !requestedDate)) {
      fail('errorParams');
      return;
    }
    if (!/^[A-Z0-9][A-Z0-9._-]{0,79}$/.test(requestedModel)) {
      fail('errorFetch');
      return;
    }
    try {
      const response = await fetch(`data/${encodeURIComponent(requestedModel)}.json`, { cache: 'no-cache' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = await response.json();
      try {
        const docRes = await fetch('docs/documents.json', { cache: 'no-cache' });
        if (docRes.ok) documentsCache = await docRes.json();
      } catch (error) {
        documentsCache = [];
      }

      let exactBatch = null;
      if (requestedBatch) exactBatch = BatteryLogic.selectBatch(payload, requestedBatch);
      if (!exactBatch && requestedShortCode) exactBatch = BatteryLogic.selectBatchByShortCode(payload, requestedShortCode);
      if (!exactBatch && requestedDate) exactBatch = BatteryLogic.selectBatchByDate(payload, requestedDate);
      if (!exactBatch && payload.batches && payload.batches.length === 1) exactBatch = payload.batches[0];
      if (!exactBatch) {
        fail('errorBatch');
        return;
      }
      model = payload;
      batch = exactBatch;
      render();
      $('loading').hidden = true;
      $('product').hidden = false;
    } catch (error) {
      console.error('Battery information could not be loaded:', error);
      fail('errorFetch');
    }
  }

  load();
})();
