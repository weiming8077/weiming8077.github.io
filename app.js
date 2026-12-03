(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  const route = BatteryLogic.parseShortCode(location.pathname);
  const requestedModel = query.get('m') || (route ? route.model_code : '');
  const requestedBatch = query.get('b') || '';
  const requestedDate = route ? route.manufacture_date : '';
  const stored = localStorage.getItem('boyan-language');
  let language = stored || BatteryLogic.detectLanguage(navigator.language);
  let model = null;
  let batch = null;
  let currentError = '';
  const sectionKeys = ['identity', 'technical', 'materials', 'safety', 'manufacturer', 'compliance'];
  const binIcon = '<svg viewBox="0 0 48 48" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2"><path d="M13 15h22l-2 25H15zM10 11h28M19 11V7h10v4M20 20v13M28 20v13M5 5l38 38"/></g></svg>';

  function t(key) {
    return (TRANSLATIONS[language] && TRANSLATIONS[language][key]) || TRANSLATIONS.en[key] || key;
  }

  // 内容多语言：数据中以 @ 开头的值（如 @li.instructions_safety）按当前语言从 CONTENT_I18N 取译文，
  // 缺语言时回退英文，未找到键则显示原文，保证旧数据兼容
  function localize(value) {
    if (typeof value === 'string' && value.startsWith('@')) {
      const key = value.slice(1);
      const pack = (typeof CONTENT_I18N !== 'undefined') ? CONTENT_I18N : {};
      const translated = (pack[language] && pack[language][key]) || (pack.en && pack.en[key]);
      return translated || '';
    }
    return value;
  }

  // 新板块文案同样走 CONTENT_I18N，键名不带 nimh./li. 前缀
  function c(key) { return localize('@' + key) || t(key); }
  let documentsCache = [];

  function initLanguages() {
    const select = $('language');
    select.replaceChildren();
    BatteryLogic.languages.forEach((code) => {
      const option = document.createElement('option');
      option.value = code;
      option.textContent = TRANSLATIONS[code].name;
      select.append(option);
    });
    select.value = language;
    select.addEventListener('change', () => {
      language = select.value;
      localStorage.setItem('boyan-language', language);
      render();
    });
  }

  function row(label, value, options = {}) {
    value = localize(value);
    const wrapper = document.createElement('div');
    wrapper.className = 'data-row';
    const term = document.createElement('dt');
    term.textContent = label;
    const detail = document.createElement('dd');
    const missing = value === undefined || value === null || String(value).trim() === '';
    if (missing) {
      detail.textContent = t('pending');
      detail.classList.add('pending');
    } else if (options.link) {
      const anchor = document.createElement('a');
      anchor.href = options.href || value;
      anchor.textContent = value;
      if (/^https?:/i.test(value)) {
        anchor.target = '_blank';
        anchor.rel = 'noopener noreferrer';
      }
      detail.append(anchor);
    } else {
      detail.textContent = value;
    }
    if (options.className) detail.classList.add(options.className);
    wrapper.append(term, detail);
    return wrapper;
  }

  function section(key, index, rows, note = false) {
    const element = document.createElement('section');
    element.className = 'data-section';
    element.id = key;
    const heading = document.createElement('div');
    heading.className = 'section-heading';
    const number = document.createElement('span');
    number.textContent = String(index + 1).padStart(2, '0');
    const title = document.createElement('h2');
    title.textContent = t(key);
    heading.append(number, title);
    const content = document.createElement('div');
    const list = document.createElement('dl');
    list.className = 'data-list';
    rows.forEach((item) => list.append(row(...item)));
    content.append(list);
    if (note) {
      const paragraph = document.createElement('p');
      paragraph.className = 'collection-note';
      paragraph.innerHTML = binIcon;
      paragraph.append(document.createTextNode(t('collectionText')));
      content.append(paragraph);
    }
    element.append(heading, content);
    return element;
  }

  // 自定义板块：用于检测数据表、文件区等非"标签-值"结构
  function customSection(index, titleText, node, id) {
    const element = document.createElement('section');
    element.className = 'data-section';
    if (id) element.id = id;
    const heading = document.createElement('div');
    heading.className = 'section-heading';
    const number = document.createElement('span');
    number.textContent = String(index + 1).padStart(2, '0');
    const title = document.createElement('h2');
    title.textContent = titleText;
    heading.append(number, title);
    const content = document.createElement('div');
    content.append(node);
    element.append(heading, content);
    return element;
  }

  // 重金属检测数据表：数值来自该化学体系的真实第三方报告，镍氢与锂电 MDL 不同
  function heavyMetalTable(hm) {
    const wrap = document.createElement('div');
    const meta = document.createElement('p');
    meta.className = 'hm-meta';
    meta.textContent = `${c('report_no')}: ${hm.report_no} · ${hm.lab} · ${hm.date}`;
    const method = document.createElement('p');
    method.className = 'hm-meta';
    method.textContent = `${c('test_method')}: ${hm.method}`;
    const table = document.createElement('table');
    table.className = 'hm-table';
    const thead = document.createElement('thead');
    const head = document.createElement('tr');
    ['', c('limit'), c('unit'), c('mdl'), c('result')].forEach((x) => {
      const th = document.createElement('th'); th.textContent = x; head.append(th);
    });
    thead.append(head); table.append(thead);
    const tbody = document.createElement('tbody');
    hm.rows.forEach((r) => {
      const tr = document.createElement('tr');
      [r.item, r.limit, r.unit, r.mdl, r.result].forEach((v) => {
        const td = document.createElement('td'); td.textContent = v; tr.append(td);
      });
      tbody.append(tr);
    });
    const concl = document.createElement('tr');
    concl.className = 'hm-pass';
    const c1 = document.createElement('td'); c1.textContent = c('conclusion');
    const c2 = document.createElement('td'); c2.colSpan = 4; c2.textContent = c('pass');
    concl.append(c1, c2); tbody.append(concl);
    table.append(tbody);
    const note = document.createElement('p');
    note.className = 'hm-meta';
    note.textContent = c('reach_statement');
    wrap.append(meta, method, table, note);
    return wrap;
  }

  // 文件区：清单由生成器扫描 site/docs/files 自动产出，放文件即可上线
  function documentsBlock(docs, chemistry) {
    const wrap = document.createElement('div');
    const group = chemistry === 'Li-ion' ? 'li' : 'nimh';
    const list = docs.filter((d) => d.group === group || d.group === 'common');
    if (!list.length) {
      const p = document.createElement('p');
      p.className = 'hm-meta';
      p.textContent = c('pending') || '';
      wrap.append(p);
      return wrap;
    }
    list.forEach((d) => {
      const a = document.createElement('a');
      a.className = 'doc-item';
      a.href = d.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = d.name;
      const size = document.createElement('span');
      size.className = 'doc-size';
      size.textContent = `${d.size_kb} KB`;
      a.append(size);
      wrap.append(a);
    });
    return wrap;
  }

  function render() {
    const dictionary = TRANSLATIONS[language] || TRANSLATIONS.en;
    document.documentElement.lang = language;
    document.title = model ? `BOYAN ${model.sales_model} — ${t('title')}` : `BOYAN — ${t('title')}`;
    $('print').textContent = t('print');
    $('language-label').textContent = t('language');
    $('loading-text').textContent = t('loading');
    $('error-title').textContent = t('errorTitle');
    if (currentError) $('error-message').textContent = t(currentError);
    if (!model || !batch) return;
    const category = model.category === 'Portable battery' ? t('portableBattery') : model.category;
    $('subtitle').textContent = t('subtitle');
    $('product-title').textContent = model.sales_model;
    $('product-title').classList.toggle('long-title', model.sales_model.length > 9);
    $('hero-chemistry').textContent = `${model.chemistry || 'Ni-MH'} / ${category || ''}`;
    $('hero-batch-label').textContent = t('batch');
    $('hero-date-label').textContent = t('manufactureDate');
    $('hero-batch').textContent = batch.batch;
    $('hero-date').textContent = batch.manufacture_date;
    const company = model.company || {};
    const brand = company.brand || 'BOYAN';
    const chemLabel = (company.chemistry_label || model.chemistry || 'Ni-MH').toUpperCase();
    document.querySelector('.wordmark').firstChild.textContent = company.wordmark_main || brand;
    $('brand-sub').textContent = company.wordmark_sub !== undefined ? company.wordmark_sub : 'POWER SUPPLY';
    $('brand-sub').hidden = !$('brand-sub').textContent;
    document.title = `${brand} ${model.sales_model} — ${t('title')}`;
    $('cell-brand').textContent = brand;
    $('cell-chem').textContent = chemLabel;
    $('footer-mark').textContent = brand.charAt(0);
    $('footer-company').textContent = company.footer_legal || company.manufacturer || '';
    $('footer-tags').textContent = `${brand} / ${chemLabel} / PRODUCT DATA`;
    const sections = [
      section('identity', 0, [
        [t('model'), model.sales_model], [t('modelCode'), model.model_code],
        [t('batch'), batch.batch], [t('manufactureDate'), batch.manufacture_date],
        [t('category'), category], [t('rechargeable'), t('yes')]
      ]),
      section('technical', 1, [
        [t('chemistry'), model.chemistry], [c('approx_weight'), model.mass_display || (model.mass_g ? `${model.mass_g} g` : '')],
        [t('nominalVoltage'), model.nominal_voltage_v ? `${model.nominal_voltage_v} V` : ''],
        [t('ratedCapacity'), model.rated_capacity_mah ? `${model.rated_capacity_mah} mAh` : ''],
        [c('dimensions'), model.dimensions_display || model.dimensions_mm]
      ]),
      section('materials', 2, [
        [t('criticalRawMaterials'), model.critical_raw_materials],
        [t('hazardousSubstances'), model.hazardous_substances]
      ]),
      section('safety', 3, [
        [t('instructionsSafety'), model.instructions_safety],
        [t('extinguishingAgent'), model.extinguishing_agent],
        [t('wastePrevention'), model.waste_prevention],
        [t('separateCollection'), model.separate_collection],
        [t('returnPoints'), model.collection_return_points],
        [t('wasteSafety'), model.waste_treatment_safety],
        [t('symbolsMeaning'), model.symbols_meaning],
        [t('environmentHealth'), model.environment_health_impacts]
      ], true),
      section('manufacturer', 4, [
        [t('manufacturer'), company.manufacturer, { className: 'company-name' }],
        [t('legalAddress'), company.legal_address], [t('manufacturingPlace'), company.manufacturing_place],
        [t('email'), company.email, { link: true, href: company.email ? `mailto:${company.email}` : '' }],
        [t('phone'), company.phone, { link: true, href: company.phone ? `tel:${company.phone}` : '' }],
        [t('website'), company.website, { link: true }]
      ]),
      section('compliance', 5, [
        [t('docNumber'), model.doc_reference],
        [t('docReference'), model.doc_url, { link: true }],
        [t('ceStatus'), model.ce_status],
        [t('dueDiligence'), String(model.due_diligence_applicable).toLowerCase() === 'no' ? t('notApplicable') : model.due_diligence_report,
          { link: /^https?:/i.test(model.due_diligence_report || '') }],
        ['Regulation (EU) 2023/1542', `@${model.chemistry === 'Li-ion' ? 'li' : 'nimh'}.doc_statement`]
      ])
    ];
    if (model.heavy_metals) {
      sections.push(customSection(6, c('heavy_metals_title'), heavyMetalTable(model.heavy_metals), 'heavymetals'));
    }
    sections.push(customSection(7, c('related_documents'), documentsBlock(documentsCache, model.chemistry), 'documents'));
    $('sections').replaceChildren(...sections);
    // 儿童误吞急救警告（醒目独立条）与产品图片占位
    let warn = $('child-warning');
    if (!warn) {
      warn = document.createElement('div');
      warn.id = 'child-warning';
      warn.className = 'child-warning';
      $('sections').before(warn);
    }
    warn.replaceChildren();
    const wt = document.createElement('strong');
    wt.textContent = c('child_safety_title');
    const wp = document.createElement('p');
    wp.textContent = c('child_safety_text');
    warn.append(wt, wp);
    let photo = $('product-photo');
    if (!photo) {
      photo = document.createElement('div');
      photo.id = 'product-photo';
      photo.className = 'product-photo';
      warn.after(photo);
    }
    photo.textContent = c('product_image');
    // 标志图例：CE 与打叉垃圾桶用图形展示，而非纯文字
    let legend = $('symbol-legend');
    if (!legend) {
      legend = document.createElement('div');
      legend.id = 'symbol-legend';
      legend.className = 'symbol-legend';
      const safetySection = document.getElementById('safety');
      if (safetySection) safetySection.append(legend);
    }
    legend.innerHTML = binIcon + '<span class="ce-mark">CE</span><span class="legend-text">' + localize('@' + (model.chemistry === 'Li-ion' ? 'li' : 'nimh') + '.symbols_meaning') + '</span>';
    document.querySelectorAll('[data-nav]').forEach((link) => {
      link.querySelector('b').textContent = dictionary[link.dataset.nav];
    });
    $('passport-note').textContent = t('passportNote');
    $('source-note').textContent = t('sourceNote');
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
      // 文件区清单独立加载，缺失时静默降级为空列表，不影响主数据
      try {
        const docRes = await fetch('docs/documents.json', { cache: 'no-cache' });
        if (docRes.ok) documentsCache = await docRes.json();
      } catch (e) { documentsCache = []; }
      const exactBatch = requestedBatch
        ? BatteryLogic.selectBatch(payload, requestedBatch)
        : BatteryLogic.selectBatchByDate(payload, requestedDate);
      if (!exactBatch) {
        fail('errorBatch');
        return;
      }
      model = payload;
      batch = exactBatch;
      render();
      $('loading').hidden = true;
      $('product').hidden = false;
      observeSections();
    } catch (error) {
      console.error('Battery information could not be loaded:', error);
      fail('errorFetch');
    }
  }

  function observeSections() {
    if (!('IntersectionObserver' in window)) return;
    const links = [...document.querySelectorAll('[data-nav]')];
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.filter((entry) => entry.isIntersecting).sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
      if (!visible) return;
      links.forEach((link) => link.classList.toggle('active', link.dataset.nav === visible.target.id));
    }, { rootMargin: '-20% 0px -65% 0px', threshold: [0, .1, .5] });
    sectionKeys.forEach((key) => {
      const element = $(key);
      if (element) observer.observe(element);
    });
  }

  load();
})();
