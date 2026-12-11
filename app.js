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
  let scrollFrame = 0;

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

  function contentSection(id, index, title, ...nodes) {
    const section = element('section', 'content-section');
    section.id = id;
    section.append(
      element('div', 'section-label', String(index).padStart(2, '0')),
      element('h2', 'section-heading', title),
      ...nodes
    );
    return section;
  }

  const navigationItems = [
    ['overview', 'nav_overview'],
    ['manufacturer', 's1'],
    ['specs', 's4'],
    ['safety', 'nav_safety'],
    ['chemistry', 'nav_chemistry'],
    ['waste', 'nav_recycling'],
    ['declaration', 'doc_title'],
    ['reports', 'rep_title']
  ];

  function jumpToSection(button) {
    const target = $(button.dataset.target);
    if (!target) return;
    document.querySelectorAll('.section-nav-button').forEach((item) => {
      const active = item === button;
      item.classList.toggle('active', active);
      if (active) item.setAttribute('aria-current', 'location');
      else item.removeAttribute('aria-current');
    });

    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const nav = button.closest('.section-nav');
    const buttonLeft = button.getBoundingClientRect().left - nav.getBoundingClientRect().left + nav.scrollLeft;
    const navLeft = buttonLeft - (nav.clientWidth - button.offsetWidth) / 2;
    nav.scrollTo({ left: Math.max(0, navLeft), behavior: reduce ? 'auto' : 'smooth' });

    const scroller = document.querySelector('.main');
    const navWrap = document.querySelector('.section-nav-wrap');
    const offset = navWrap.offsetHeight + 20;
    const rawDestination = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - offset;
    const destination = Math.max(0, Math.min(rawDestination, scroller.scrollHeight - scroller.clientHeight));
    const start = scroller.scrollTop;
    const distance = destination - start;
    cancelAnimationFrame(scrollFrame);
    if (reduce || Math.abs(distance) < 2) {
      scroller.scrollTop = destination;
      scrollFrame = 0;
      return;
    }
    const startedAt = performance.now();
    function step(now) {
      const progress = Math.min(1, (now - startedAt) / 180);
      const eased = 1 - Math.pow(1 - progress, 3);
      scroller.scrollTop = start + distance * eased;
      if (progress < 1) scrollFrame = requestAnimationFrame(step);
      else scrollFrame = 0;
    }
    scrollFrame = requestAnimationFrame(step);
  }

  function renderNavigation() {
    const nav = $('section-nav');
    const track = $('section-nav-track');
    const previous = track.querySelector('.section-nav-button.active');
    const activeTarget = previous ? previous.dataset.target : 'overview';
    const horizontalPosition = nav.scrollLeft;
    nav.setAttribute('aria-label', c('nav_label'));
    const buttons = navigationItems.map(([target, labelKey]) => {
      const button = element('button', 'section-nav-button', c(labelKey));
      button.type = 'button';
      button.dataset.target = target;
      const active = target === activeTarget;
      button.classList.toggle('active', active);
      if (active) button.setAttribute('aria-current', 'location');
      button.addEventListener('click', () => jumpToSection(button));
      return button;
    });
    track.replaceChildren(...buttons);
    nav.scrollLeft = horizontalPosition;
  }

  function manufacturerCard(company) {
    const card = element('div', 'company-card');
    card.append(
      element('div', 'c-label', c('s1')),
      element('div', 'c-name', localizedField(company, 'manufacturer')),
      element('div', 'c-addr', localizedField(company, 'legal_address'))
    );
    const contact = element('div', 'contact-group');
    function contactLine(labelText, value, href) {
      if (!value) return;
      const line = element('div', 'c-row');
      const content = href ? anchor(value, href, 'link') : element('b', '', value);
      line.append(element('span', '', labelText), content);
      contact.append(line);
    }
    contactLine(c('ph'), company.phone);
    contactLine(c('mob'), company.mobile);
    contactLine(c('ctc'), company.contact_name);
    contactLine(c('email'), company.email, company.email ? `mailto:${company.email}` : '');
    if (company.website) {
      const href = /^https?:/i.test(company.website) ? company.website : `https://${company.website}`;
      contactLine(c('web'), company.website.replace(/^https?:\/\//, ''), href);
    }
    if (contact.childNodes.length) card.append(contact);
    return block(card);
  }

  function heavyMetalTable(hm, chemistry) {
    const wrapper = element('details', 'hm-wrap');
    wrapper.open = true;
    const translated = chemistry === 'Ni-MH' ? c('nimh.hazardous_table') : null;
    wrapper.append(element('summary', 'hm-title', translated && translated.title ? translated.title : c('heavy_metals_title')));
    const body = element('div', 'hm-body');
    body.append(element('p', 'hm-meta', `${c('report_no')}: ${hm.report_no} · ${hm.lab} · ${hm.date}`));
    body.append(element('p', 'hm-meta', `${c('test_method')}: ${hm.method}`));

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
    const tableScroll = element('div', 'hm-table-scroll');
    tableScroll.append(table);
    body.append(tableScroll);
    const reach = chemistry === 'Ni-MH' ? c('nimh.reach_statement') : c('reach_statement');
    if (reach) body.append(element('p', 'hm-meta', reach));
    wrapper.append(body);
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

  function metricCard(labelText, value, note, accent = false) {
    const card = element('div', `metric${accent ? ' metric-accent' : ''}`);
    card.append(
      element('div', 'metric-label', labelText),
      element('div', 'metric-value', value),
      element('div', 'metric-note', note)
    );
    return card;
  }

  function overviewSection(payload) {
    const grid = element('div', 'metrics-grid');
    const [capacity, energy] = payload.capacity_display.split(' / ');
    grid.append(
      metricCard(c('cap'), capacity, payload.chemistry_label, true),
      metricCard(c('v'), `${payload.nominal_voltage_v} V`, payload.sales_model),
      metricCard('Wh', energy, nimhCategory(payload)),
      metricCard(c('approx_weight'), payload.mass_display, payload.dimensions_display)
    );
    return contentSection('overview', 1, c('nav_overview'), grid);
  }

  function nimhCategory(payload) {
    return payload.chemistry === 'Ni-MH' ? c('nimh.category') : c('cat_v');
  }

  function technicalSection(payload) {
    const company = payload.company || {};
    const nimh = payload.chemistry === 'Ni-MH';
    const card = element('div', 'info-card');

    const identity = element('div', 'spec-group');
    identity.append(label(c('s2')));
    identity.append(row(c('pn'), nimh ? c('nimh.battery_name') : c('pn_v')));
    identity.append(row(c('cat'), nimhCategory(payload)));
    identity.append(row(c('mdl'), payload.sales_model));
    identity.append(row(c('bch'), batch.batch));
    identity.append(row(c('dimensions'), payload.dimensions_display));

    const manufacturing = element('div', 'spec-group');
    manufacturing.append(label(c('s3')));
    manufacturing.append(row(c('loc'), localizedField(company, 'manufacturing_place')));
    manufacturing.append(row(c('dat'), formatDate(batch.manufacture_date)));
    if (batch.short_code) manufacturing.append(row('SN', batch.short_code));

    const specifications = element('div', 'spec-group');
    specifications.append(label(c('s4')));
    specifications.append(row(c('wt'), payload.mass_display));
    specifications.append(row(c('v'), `${payload.nominal_voltage_v} V`));
    specifications.append(row(c('cap'), payload.capacity_display));
    specifications.append(row(c('chem'), payload.chemistry_label));
    card.append(identity, manufacturing, specifications);
    return contentSection('specs', 3, c('s4'), card);
  }

  function safetySection(payload) {
    const nimh = payload.chemistry === 'Ni-MH';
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

    const nodes = [badges];
    if (payload.heavy_metals) nodes.push(heavyMetalTable(payload.heavy_metals, payload.chemistry));
    if (nimh) nodes.push(warningCard());

    nodes.push(label(c('hs_label')));
    nodes[nodes.length - 1].classList.add('safety-subtitle');
    const hazardous = element('div', 'hz hazardous-grid');
    (payload.hazardous_composition || []).forEach((item) => {
      const cardItem = element('div', 'hz-i warn');
      cardItem.append(element('div', 'hz-n', c(item.name_key)), element('div', 'hz-f', item.formula));
      hazardous.append(cardItem);
    });
    nodes.push(hazardous);

    const extinguishingLabel = label(c('s6'));
    extinguishingLabel.classList.add('safety-subtitle');
    nodes.push(extinguishingLabel);
    const agents = element('div', 'fr');
    if (nimh) {
      agents.style.gridTemplateColumns = '1fr';
      agents.append(element('div', 'fr-i ok', c('nimh.extinguisher_text')));
    } else {
      ['ex_water', 'ex_waterbased', 'ex_co2'].forEach((key) => agents.append(element('div', 'fr-i ok', c(key))));
    }
    nodes.push(agents);
    return contentSection('safety', 4, c('nav_safety'), ...nodes);
  }

  function chemicalSection(payload) {
    const materialLabel = label(c('s7'));
    materialLabel.classList.add('safety-subtitle');
    const tags = element('div', 'tags');
    (payload.critical_material_tags || []).forEach((key) => tags.append(element('span', '', c(key))));
    return contentSection(
      'chemistry',
      5,
      c('nav_chemistry'),
      chemicalTable(payload.chemical_composition || []),
      materialLabel,
      tags
    );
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
      const reportName = element('div', 'rep-name', name);
      if (item.size_kb) reportName.append(element('span', 'rep-meta', `PDF · ${item.size_kb} KB`));
      rowItem.append(
        reportName,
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
    const nimh = model.chemistry === 'Ni-MH';
    $('brand').textContent = company.wordmark_main || company.brand || 'BOYAN';
    $('brand-sub').textContent = company.wordmark_sub || 'POWER SUPPLY';
    $('product-eyebrow').textContent = t('subtitle');
    $('product-title').textContent = model.sales_model;
    $('product-type').textContent = nimh ? c('nimh.battery_name') : c('type');
    $('product-code').textContent = model.model_code;
    $('hero-voltage-label').textContent = c('v');
    $('hero-weight-label').textContent = c('wt');
    $('hero-batch-label').textContent = c('bch');
    $('hero-voltage').textContent = `${model.nominal_voltage_v} V`;
    $('hero-weight').textContent = model.mass_display;
    $('hero-batch').textContent = batch.batch;
    $('footer-company').textContent = `${localizedField(company, 'manufacturer')} · ${c('eu_regulation')}`;
    $('footer-note').textContent = t('passportNote');

    const sections = [
      overviewSection(model),
      contentSection('manufacturer', 2, c('s1'), manufacturerCard(company)),
      technicalSection(model),
      safetySection(model),
      chemicalSection(model),
      contentSection('waste', 6, c('nav_recycling'), wasteCard(model.chemistry), complianceMarks()),
      contentSection('declaration', 7, c('doc_title'), declarationCard(model)),
      contentSection('reports', 8, c('rep_title'), reportsCard(model.chemistry))
    ];
    $('sections').replaceChildren(...sections);
    renderNavigation();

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
