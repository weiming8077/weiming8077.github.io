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

  function t(key) {
    return (TRANSLATIONS[language] && TRANSLATIONS[language][key]) || TRANSLATIONS.en[key] || key;
  }

  // 新内容包同时包含字符串、数组和对象；缺语言时回退英文。
  function c(key) {
    const pack = (typeof CONTENT_I18N !== 'undefined') ? CONTENT_I18N : {};
    const translated = pack[language] && pack[language][key];
    if (translated !== undefined && translated !== '') return translated;
    const english = pack.en && pack.en[key];
    return english !== undefined ? english : key;
  }

  function localize(value) {
    return (typeof value === 'string' && value.startsWith('@')) ? c(value.slice(1)) : value;
  }

  // 公司名/地址/产地等数据字段：有对应语言版本（如 manufacturer_zh）就用，否则回退默认值。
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

  function block(node) {
    const wrapper = element('div', 'block');
    wrapper.append(node);
    return wrapper;
  }

  function row(label, value) {
    const wrapper = element('div', 'row');
    wrapper.append(element('span', 'l', label), element('span', 'v', localize(value)));
    return wrapper;
  }

  function label(text) {
    return element('div', 'ic-label', text);
  }

  function divider() {
    return element('div', 'divider');
  }

  function anchor(text, href, className = 'doc-btn', download = false) {
    const node = element('a', className, text);
    node.href = href;
    node.target = '_blank';
    node.rel = 'noopener noreferrer';
    if (download) node.setAttribute('download', '');
    return node;
  }

  // 语言下拉：单一权威来源是 .lang-dropdown.open 这一个 class，
  // 显隐只切换它，不再并行写 style.display，避免状态残留。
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

    // 集中关闭入口：点击外部 / Esc
    document.addEventListener('click', () => { if (isOpen()) closePanel(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && isOpen()) { closePanel(); trigger.focus(); }
    });

    // 键盘导航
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

  // 同步触发器显示（国旗 + 名称）与列表选中态；切换语言后由 render() 调用。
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

  function manufacturerCard(company) {
    const card = element('div', 'company-card');
    card.append(
      element('div', 'c-label', c('s1')),
      element('div', 'c-name', localizedField(company, 'manufacturer')),
      element('div', 'c-addr', localizedField(company, 'legal_address'))
    );
    const contact = element('div', 'c-row');
    if (company.phone) contact.append(element('span', '', `${c('ph')}: ${company.phone}`));
    if (company.mobile) contact.append(element('span', '', `${c('mob')}: ${company.mobile}`));
    if (company.contact_name) contact.append(element('span', '', `${c('ctc')}: ${company.contact_name}`));
    if (contact.childNodes.length) card.append(contact);
    if (company.email) {
      const emailRow = element('div', 'c-row');
      emailRow.append(element('span', '', `${c('email')}: `));
      emailRow.append(anchor(company.email, `mailto:${company.email}`, 'link'));
      card.append(emailRow);
    }
    if (company.website) {
      const webRow = element('div', 'c-row');
      const href = /^https?:/i.test(company.website) ? company.website : `https://${company.website}`;
      webRow.append(element('span', '', `${c('web')}: `), anchor(company.website.replace(/^https?:\/\//, ''), href, 'link'));
      card.append(webRow);
    }
    return block(card);
  }

  function heavyMetalTable(hm, chemistry) {
    const wrapper = element('div', 'hm-wrap');
    const translated = chemistry === 'Ni-MH' ? c('nimh.hazardous_table') : null;
    wrapper.append(element('div', 'hm-title', translated && translated.title ? translated.title : c('heavy_metals_title')));
    wrapper.append(element('p', 'hm-meta', `${c('report_no')}: ${hm.report_no} · ${hm.lab} · ${hm.date}`));
    wrapper.append(element('p', 'hm-meta', `${c('test_method')}: ${hm.method}`));

    const table = element('table', 'hm-table');
    const thead = document.createElement('thead');
    const head = document.createElement('tr');
    const headers = translated && translated.cols
      ? translated.cols
      : ['', c('limit'), c('unit'), 'MDL', c('result')];
    headers.forEach((value) => head.append(element('th', '', value)));
    thead.append(head);
    table.append(thead);

    const tbody = document.createElement('tbody');
    hm.rows.forEach((item, index) => {
      const tr = document.createElement('tr');
      const translatedName = translated && translated.rows && translated.rows[index]
        ? translated.rows[index][0]
        : item.item;
      [translatedName, item.limit, item.unit, item.mdl, item.result].forEach((value) => tr.append(element('td', '', value)));
      tbody.append(tr);
    });
    const conclusion = element('tr', 'hm-pass');
    const conclusionLabel = translated && translated.conclusion ? translated.conclusion.label : c('conclusion');
    const conclusionValue = translated && translated.conclusion ? translated.conclusion.value : c('pass');
    const first = element('td', '', conclusionLabel);
    const second = element('td', '', conclusionValue);
    second.colSpan = 4;
    conclusion.append(first, second);
    tbody.append(conclusion);
    table.append(tbody);
    wrapper.append(table);
    const reach = chemistry === 'Ni-MH' ? c('nimh.reach_statement') : c('reach_statement');
    if (reach) wrapper.append(element('p', 'hm-meta', reach));
    return wrapper;
  }

  function chemicalTable(composition) {
    const table = element('div', 'chem-tbl');
    const header = element('div', 'chem-hdr');
    header.append(element('span', 'ch-n', c('ch_nm')), element('span', 'ch-p', c('ch_pct')));
    table.append(header);
    composition.forEach((item) => {
      const line = element('div', 'chem-row');
      const name = element('span', 'ch-n');
      name.append(element('span', 'chem-name', c(item.name_key)));
      name.append(element('span', 'chem-formula', item.formula));
      if (item.cas) name.append(element('span', 'chem-cas', `CAS ${item.cas}`));
      line.append(name, element('span', 'ch-p', item.percentage));
      table.append(line);
    });
    return table;
  }

  function informationCard(payload) {
    const company = payload.company || {};
    const nimh = payload.chemistry === 'Ni-MH';
    const card = element('div', 'info-card');

    card.append(label(c('s2')));
    card.append(row(c('pn'), nimh ? c('nimh.battery_name') : c('pn_v')));
    card.append(row(c('cat'), nimh ? c('nimh.category') : c('cat_v')));
    card.append(row(c('mdl'), payload.sales_model));
    card.append(row(c('bch'), batch.batch));
    card.append(divider());

    card.append(label(c('s3')));
    card.append(row(c('loc'), localizedField(company, 'manufacturing_place')));
    card.append(row(c('dat'), formatDate(batch.manufacture_date)));
    card.append(divider());

    card.append(label(c('s4')));
    card.append(row(c('wt'), payload.mass_display));
    card.append(row(c('v'), `${payload.nominal_voltage_v} V`));
    card.append(row(c('cap'), payload.capacity_display));
    card.append(row(c('chem'), payload.chemistry_label));
    card.append(divider());

    card.append(label(c('s5')));
    const badges = element('div', 'hz');
    const heavyRows = payload.heavy_metals ? payload.heavy_metals.rows : [];
    [['Hg', 'hg', 2], ['Cd', 'cd', 1], ['Pb', 'pb', 0]].forEach(([symbol, key, index]) => {
      const item = element('div', 'hz-i');
      const result = heavyRows[index] ? heavyRows[index].result : 'ND';
      item.append(
        element('div', 'sym', symbol),
        element('div', 'nm', c(key)),
        element('div', 'st', result === 'ND' ? c('nd') : result)
      );
      badges.append(item);
    });
    card.append(badges);
    if (payload.heavy_metals) card.append(heavyMetalTable(payload.heavy_metals, payload.chemistry));

    card.append(label(c('hs_label')));
    const hazardous = element('div', 'hz hazardous-grid');
    (payload.hazardous_composition || []).forEach((item) => {
      const cardItem = element('div', 'hz-i warn');
      cardItem.append(element('div', 'hz-n', c(item.name_key)), element('div', 'hz-f', item.formula));
      hazardous.append(cardItem);
    });
    card.append(hazardous);
    card.append(divider());

    card.append(label(c('s6')));
    const agents = element('div', 'fr');
    if (nimh) {
      agents.style.gridTemplateColumns = '1fr';
      agents.append(element('div', 'fr-i ok', c('nimh.extinguisher_text')));
    } else {
      ['ex_water', 'ex_waterbased', 'ex_co2'].forEach((key) => agents.append(element('div', 'fr-i ok', c(key))));
    }
    card.append(agents);
    card.append(divider());

    card.append(label(c('s8')));
    card.append(chemicalTable(payload.chemical_composition || []));
    card.append(label(c('s7')));
    const tags = element('div', 'tags');
    (payload.critical_material_tags || []).forEach((key) => tags.append(element('span', '', c(key))));
    card.append(tags);
    return block(card);
  }

  function symbolItems(nimh) {
    const list = element('div', 'sym-list');
    const ce = element('div', 'sym-item');
    const ceIcon = element('span', 'sym-ico ce-mark', 'CE');
    const ceText = element('span', 'sym-txt');
    ceText.append(element('span', 'sym-n', c('sym_ce_n')), element('span', 'sym-d', c('sym_ce_d')));
    ce.append(ceIcon, ceText);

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

  function warningCard() {
    const details = element('details', 'block waste-card safety-card');
    details.open = true;
    details.append(element('summary', '', c('nimh.battery_warning')));
    const body = element('div', 'waste-body');
    body.append(appendLines(element('p', '', c('nimh.warning_desc'))));
    details.append(body);
    return details;
  }

  function wasteCard(chemistry) {
    const nimh = chemistry === 'Ni-MH';
    const details = element('details', 'block waste-card');
    details.open = true;
    details.append(element('summary', '', nimh ? c('nimh.waste_title') : c('waste_title')));
    const body = element('div', 'waste-body');

    if (nimh) {
      (c('nimh.waste_sections') || []).forEach((section, index) => {
        body.append(element('b', '', `${String.fromCharCode(97 + index)}) ${section.title}`));
        body.append(appendLines(element('p', '', section.content)));
      });
      body.append(element('b', '', c('sym_title')), symbolItems(true));
      body.append(element('b', '', c('waste_f_title')));
      body.append(appendLines(element('p', '', c('nimh.footer_text'))));
    } else {
      ['a', 'b', 'c', 'd'].forEach((letter) => {
        body.append(element('b', '', c(`waste_${letter}_title`)));
        body.append(appendLines(element('p', '', c(`waste_${letter}`))));
      });
      body.append(element('b', '', c('sym_title')), symbolItems(false));
      body.append(element('b', '', c('waste_f_title')));
      body.append(appendLines(element('p', '', c('waste_f'))));
    }
    details.append(body);
    return details;
  }

  function declarationCard(payload) {
    const nimh = payload.chemistry === 'Ni-MH';
    const card = element('div', 'company-card doc-card');
    card.append(element('div', 'c-label', c('doc_title')));
    card.append(appendLines(element('p', 'doc-text', nimh ? c('nimh.conformity_text') : c('doc_text'))));
    if (payload.doc_url) {
      const actions = element('div', 'doc-actions');
      actions.append(
        anchor(c('doc_view'), payload.doc_url),
        anchor(c('doc_dl'), payload.doc_url, 'doc-btn doc-dl', true)
      );
      card.append(actions);
    }
    return block(card);
  }

  function reportsCard(chemistry) {
    const group = chemistry === 'Li-ion' ? 'li' : 'nimh';
    const documents = documentsCache.filter((item) => item.group === group || item.group === 'common');
    const details = element('details', 'block waste-card reports-card');
    details.open = true;
    details.append(element('summary', '', c('rep_title')));
    const body = element('div', 'reports-body');
    body.append(element('p', 'rep-text', c('rep_text')));
    documents.forEach((item) => {
      const rowItem = element('div', 'rep-item');
      const name = item.name_key ? c(item.name_key) : item.name;
      rowItem.append(
        element('span', 'rep-name', name),
        anchor(c('rep_view'), item.url),
        anchor(c('rep_dl'), item.url, 'doc-btn doc-dl', true)
      );
      body.append(rowItem);
    });
    details.append(body);
    return details;
  }

  function complianceMarks() {
    const card = element('div', 'company-card marks-card');
    const icons = element('div', 'ico-row');
    icons.append(element('span', 'ce-mark large', 'CE'));
    const bin = element('span', 'footer-bin');
    bin.innerHTML = binIcon;
    icons.append(bin);
    card.append(icons);
    return block(card);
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
    $('print').textContent = t('print');
    $('language-label').textContent = t('language');
    syncLanguageUI();
    $('loading-text').textContent = t('loading');
    $('error-title').textContent = t('errorTitle');
    if (currentError) $('error-message').textContent = t(currentError);
    document.title = model ? `BOYAN ${model.sales_model} — ${t('title')}` : `BOYAN — ${t('title')}`;
    if (!model || !batch) return;

    const company = model.company || {};
    const nimh = model.chemistry === 'Ni-MH';
    $('brand').textContent = company.wordmark_main || company.brand || 'BOYAN';
    $('brand-sub').textContent = company.wordmark_sub || 'POWER SUPPLY';
    $('product-title').textContent = model.sales_model;
    $('product-type').textContent = nimh ? c('nimh.battery_name') : c('type');
    $('footer-company').textContent = `${localizedField(company, 'manufacturer')} · ${c('eu_regulation')}`;
    $('footer-note').textContent = t('passportNote');

    const sections = [
      manufacturerCard(company),
      informationCard(model)
    ];
    if (nimh) sections.push(warningCard());
    sections.push(
      wasteCard(model.chemistry),
      declarationCard(model),
      reportsCard(model.chemistry),
      complianceMarks()
    );
    $('sections').replaceChildren(...sections);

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
      if (!exactBatch) exactBatch = BatteryLogic.selectBatchByDate(payload, requestedDate);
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
