/* 版号管理：隐藏入口 + 全屏多页面。未登录不加载任何业务数据，不影响公开页面。 */
(function () {
  'use strict';

  var API_BASE = (window.BOYAN_LABELS_API || '') + '/api/labels';
  var TAP_WINDOW = 3000;
  var TAP_COUNT = 5;
  var state = {
    account: null,
    labels: [],
    printers: [],
    view: 'login',
    labelId: null,
    depth: 0,
    drafts: {},
    newDraft: null,
    orderDraft: null,
    viewerImage: null
  };
  var skipPopGuard = false;

  function context() {
    if (window.__BOYAN_CONTEXT__) return window.__BOYAN_CONTEXT__;
    var params = new URLSearchParams(location.search);
    return { model_code: params.get('m') || '', batch: params.get('b') || '', short_code: '' };
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function button(label, className) {
    var node = el('button', className || 'labels-btn', label);
    node.type = 'button';
    return node;
  }

  function canEdit() {
    return state.account && (state.account.role === 'admin' || state.account.role === 'editor');
  }

  function api(path, options) {
    var opts = options || {};
    opts.credentials = 'same-origin';
    opts.headers = opts.headers || {};
    if (opts.body && !(opts.body instanceof FormData)) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    return fetch(API_BASE + path, opts).then(function (response) {
      if (response.status === 204) return null;
      return response.json().catch(function () { return null; }).then(function (data) {
        if (!response.ok) {
          var message = (data && data.detail) || ('HTTP ' + response.status);
          throw new Error(typeof message === 'string' ? message : '请求失败');
        }
        return data;
      });
    });
  }

  function overlay() {
    var existing = document.getElementById('labels-overlay');
    if (existing) return existing;
    var root = el('div', 'labels-overlay');
    root.id = 'labels-overlay';
    root.hidden = true;
    root.innerHTML =
      '<div class="labels-sheet" role="dialog" aria-modal="true" aria-labelledby="labels-title">' +
      '  <header class="labels-head">' +
      '    <button type="button" class="labels-header-back" aria-label="返回">‹ 返回</button>' +
      '    <h2 id="labels-title">版号管理</h2>' +
      '    <div class="labels-head-actions">' +
      '      <button type="button" class="labels-logout">退出</button>' +
      '      <button type="button" class="labels-close" aria-label="关闭">关闭</button>' +
      '    </div>' +
      '  </header>' +
      '  <div class="labels-body"></div>' +
      '  <div class="labels-modal-root"></div>' +
      '</div>';
    document.body.appendChild(root);
    root.querySelector('.labels-close').addEventListener('click', requestExit);
    root.querySelector('.labels-header-back').addEventListener('click', function () { history.back(); });
    root.querySelector('.labels-logout').addEventListener('click', logout);
    return root;
  }

  function historyState(view, labelId, depth) {
    return { boyanLabels: true, view: view, labelId: labelId || null, depth: depth };
  }

  function open() {
    var root = overlay();
    if (!root.hidden) return;
    root.hidden = false;
    document.body.classList.add('labels-open');
    state.view = state.account ? 'home' : 'login';
    state.labelId = null;
    state.depth = 0;
    history.pushState(historyState(state.view, null, 0), '');
    render();
  }

  function hide() {
    var root = overlay();
    root.hidden = true;
    document.body.classList.remove('labels-open');
    state.view = 'login';
    state.labelId = null;
    state.depth = 0;
    clearModal();
  }

  function navigate(view, labelId) {
    state.view = view;
    state.labelId = labelId === undefined ? state.labelId : labelId;
    state.depth += 1;
    history.pushState(historyState(state.view, state.labelId, state.depth), '');
    render();
  }

  function replaceView(view) {
    state.view = view;
    state.labelId = null;
    history.replaceState(historyState(view, null, state.depth), '');
    render();
  }

  function applyPopTarget(target) {
    if (!target || !target.boyanLabels) {
      hide();
      return;
    }
    var same = target.view === state.view && (target.labelId || null) === state.labelId;
    state.view = target.view;
    state.labelId = target.labelId || null;
    state.depth = target.depth || 0;
    if (!same) render();
  }

  function onPopState(event) {
    var root = document.getElementById('labels-overlay');
    if (!root || root.hidden) return;
    var target = event.state && event.state.boyanLabels ? event.state : null;
    if (skipPopGuard) {
      skipPopGuard = false;
      applyPopTarget(target);
      return;
    }
    if (currentDirty()) {
      guardDirty(function () { applyPopTarget(target); }, function () {
        skipPopGuard = true;
        history.forward();
      });
      return;
    }
    applyPopTarget(target);
  }

  function requestExit() {
    guardDirty(function () {
      skipPopGuard = true;
      history.go(-(state.depth + 1));
    });
  }

  function body() {
    return overlay().querySelector('.labels-body');
  }

  function pageError(message) {
    var node = overlay().querySelector('.labels-page-error');
    if (node) node.textContent = message || '';
  }

  function clearModal() {
    var root = overlay().querySelector('.labels-modal-root');
    if (root) root.innerHTML = '';
  }

  function showDirtyModal(onDone, onContinue) {
    clearModal();
    var modal = el('div', 'labels-modal');
    modal.innerHTML =
      '<div class="labels-modal-card" role="alertdialog" aria-modal="true">' +
      '  <h3>有未保存的修改</h3><p>要先保存这次修改吗？</p>' +
      '  <button type="button" class="labels-primary labels-save-return">保存并返回</button>' +
      '  <button type="button" class="labels-btn labels-discard">放弃修改并返回</button>' +
      '  <button type="button" class="labels-btn labels-continue-edit">继续编辑</button>' +
      '</div>';
    overlay().querySelector('.labels-modal-root').appendChild(modal);
    modal.querySelector('.labels-save-return').addEventListener('click', function () {
      var saveButton = modal.querySelector('.labels-save-return');
      saveButton.disabled = true;
      saveCurrent(function () {
        clearModal();
        onDone();
      }, function (message) {
        saveButton.disabled = false;
        clearModal();
        pageError(message);
      });
    });
    modal.querySelector('.labels-discard').addEventListener('click', function () {
      discardCurrent();
      clearModal();
      onDone();
    });
    modal.querySelector('.labels-continue-edit').addEventListener('click', function () {
      clearModal();
      if (onContinue) onContinue();
    });
  }

  function guardDirty(onDone, onContinue) {
    if (!currentDirty()) {
      onDone();
      return;
    }
    showDirtyModal(onDone, onContinue);
  }

  function currentDirty() {
    if (state.view === 'new') return !!state.newDraft && draftDirty(state.newDraft);
    if (state.view === 'detail') return !!state.drafts[state.labelId] && draftDirty(state.drafts[state.labelId]);
    if (state.view === 'order') return !!state.orderDraft && draftDirty(state.orderDraft);
    return false;
  }

  function discardCurrent() {
    if (state.view === 'new') state.newDraft = null;
    if (state.view === 'detail') delete state.drafts[state.labelId];
    if (state.view === 'order') state.orderDraft = null;
  }

  function saveCurrent(onDone, onError) {
    if (state.view === 'new') return saveNew(onDone, onError);
    if (state.view === 'detail') return saveDetail(onDone, onError);
    if (state.view === 'order') return saveOrder(onDone, onError);
    onDone();
  }

  function fileSnapshot(file) {
    return [file.name, file.size, file.lastModified].join(':');
  }

  function newDraftSnapshot(draft) {
    return JSON.stringify({
      code: draft.code, name: draft.name, plate_date: draft.plate_date,
      images: draft.images.map(function (item) { return fileSnapshot(item.file); })
    });
  }

  function detailSnapshot(draft) {
    return JSON.stringify({
      code: draft.code, name: draft.name, plate_date: draft.plate_date,
      images: draft.images.filter(function (item) {
        return draft.deleteImageIds.indexOf(item.id) < 0;
      }).map(function (item) { return item.id; }),
      newImages: draft.newImages.map(function (item) { return fileSnapshot(item.file); }),
      deleteImages: draft.deleteImageIds.slice().sort(),
      orders: draft.orders.filter(function (item) {
        return draft.deleteOrderIds.indexOf(item.id) < 0;
      }).map(function (item) {
        return [item.id, item.quantity, item.printer_id, item.order_date, !!item.arrived, item.arrived_at || ''];
      }),
      deleteOrders: draft.deleteOrderIds.slice().sort()
    });
  }

  function orderSnapshot(draft) {
    return JSON.stringify({
      quantity: draft.quantity, printer_id: draft.printer_id, order_date: draft.order_date
    });
  }

  function draftDirty(draft) {
    var snapshot = draft.kind === 'new' ? newDraftSnapshot(draft)
      : draft.kind === 'order' ? orderSnapshot(draft) : detailSnapshot(draft);
    return snapshot !== draft.baseline;
  }

  function render() {
    clearModal();
    var root = overlay();
    var titles = { login: '版号管理', home: '版号管理', new: '新增版号', detail: '版号详情', order: '新增订单', viewer: '标签图片' };
    root.querySelector('#labels-title').textContent = titles[state.view] || '版号管理';
    root.querySelector('.labels-header-back').hidden = state.view === 'home' || state.view === 'login';
    root.querySelector('.labels-logout').hidden = state.view !== 'home';
    root.querySelector('.labels-sheet').classList.toggle('is-viewer', state.view === 'viewer');
    var box = body();
    box.innerHTML = '';
    if (!state.account) return renderLogin(box);
    if (state.view === 'new') return renderNew(box);
    if (state.view === 'detail') return renderDetail(box);
    if (state.view === 'order') return renderOrder(box);
    if (state.view === 'viewer') return renderViewer(box);
    return renderHome(box);
  }

  function rememberedUsername() {
    try { return localStorage.getItem('labels.remembered_username') || ''; } catch (e) { return ''; }
  }

  function saveRememberedUsername(username, remember) {
    try {
      if (remember) localStorage.setItem('labels.remembered_username', username);
      else localStorage.removeItem('labels.remembered_username');
    } catch (e) { /* 隐私模式等不可用时忽略 */ }
  }

  function renderLogin(box) {
    var form = el('form', 'labels-form labels-login');
    var remembered = rememberedUsername();
    form.innerHTML =
      '<p class="labels-hint">内部功能，请使用公司或印刷厂账号登录。</p>' +
      '<label>账号<input name="username" autocomplete="username" required></label>' +
      '<label>密码' +
      '  <span class="labels-password-wrap">' +
      '    <input name="password" type="password" autocomplete="current-password" required>' +
      '    <button type="button" class="labels-password-toggle" aria-label="显示密码" aria-pressed="false">显示</button>' +
      '  </span>' +
      '</label>' +
      '<label class="labels-remember"><input type="checkbox" name="remember"> 记住账号</label>' +
      '<button type="submit" class="labels-primary">登录</button>' +
      '<p class="labels-error" hidden></p>';
    form.querySelector('input[name=username]').value = remembered;
    if (remembered) form.querySelector('input[name=remember]').checked = true;
    var error = form.querySelector('.labels-error');
    var pwd = form.querySelector('input[name=password]');
    var toggle = form.querySelector('.labels-password-toggle');
    toggle.addEventListener('click', function () {
      var show = pwd.type === 'password';
      pwd.type = show ? 'text' : 'password';
      toggle.textContent = show ? '隐藏' : '显示';
      toggle.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
      toggle.setAttribute('aria-pressed', show ? 'true' : 'false');
    });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      var username = data.get('username');
      var remember = data.get('remember') === 'on';
      error.hidden = true;
      api('/login', { method: 'POST', body: { username: username, password: data.get('password') } })
        .then(function (account) {
          saveRememberedUsername(username, remember);
          state.account = account;
          state.depth = 0;
          replaceView('home');
        })
        .catch(function (err) {
          error.textContent = err.message;
          error.hidden = false;
        });
    });
    box.appendChild(form);
  }

  function logout() {
    api('/logout', { method: 'POST' }).then(function () {
      state.account = null;
      state.labels = [];
      state.drafts = {};
      state.newDraft = null;
      state.orderDraft = null;
      state.depth = 0;
      replaceView('login');
    });
  }

  function loadPrinters() {
    if (state.printers.length) return Promise.resolve(state.printers);
    return api('/printers/list').then(function (data) {
      state.printers = (data && data.items) || [];
      return state.printers;
    }).catch(function () {
      state.printers = [];
      return state.printers;
    });
  }

  function printerName(id) {
    for (var i = 0; i < state.printers.length; i += 1) {
      if (Number(state.printers[i].id) === Number(id)) return state.printers[i].name;
    }
    return '';
  }

  function renderHome(box) {
    var page = el('section', 'labels-page labels-home');
    if (canEdit()) {
      var add = button('＋ 新增版号', 'labels-primary labels-add-open');
      add.addEventListener('click', function () {
        state.newDraft = { kind: 'new', code: '', name: '', plate_date: '', images: [] };
        state.newDraft.baseline = newDraftSnapshot(state.newDraft);
        navigate('new', null);
      });
      page.appendChild(add);
    }
    var list = el('div', 'labels-code-list');
    list.appendChild(el('p', 'labels-loading', '加载中…'));
    page.appendChild(list);
    box.appendChild(page);

    loadPrinters().then(function () {
      return api('/?short_code=' + encodeURIComponent(context().short_code || ''));
    }).then(function (data) {
      state.labels = (data && data.items) || [];
      list.innerHTML = '';
      if (!state.labels.length && !canEdit()) {
        list.appendChild(el('p', 'labels-empty', '暂无可查看的版号'));
      }
      state.labels.forEach(function (label) {
        var item = button(label.code, 'labels-code-button');
        item.addEventListener('click', function () { navigate('detail', label.id); });
        list.appendChild(item);
      });
    }).catch(function (err) {
      list.innerHTML = '';
      list.appendChild(el('p', 'labels-error', err.message));
    });
  }

  function bindInput(root, selector, object, key, isCheckbox) {
    var input = root.querySelector(selector);
    if (!input) return;
    if (isCheckbox) input.checked = !!object[key];
    else input.value = object[key] === undefined || object[key] === null ? '' : object[key];
    input.addEventListener(isCheckbox ? 'change' : 'input', function () {
      object[key] = isCheckbox ? input.checked : input.value;
    });
  }

  function backButton() {
    var back = button('返回', 'labels-btn labels-back');
    back.addEventListener('click', function () { history.back(); });
    return back;
  }

  function localImage(file) {
    return { file: file, url: URL.createObjectURL(file) };
  }

  function renderNew(box) {
    var draft = state.newDraft;
    if (!draft) return;
    var form = el('form', 'labels-form labels-page labels-new');
    form.innerHTML =
      '<label>版号<input name="code" required></label>' +
      '<label>标签名称<input name="name"></label>' +
      '<label>制版日期<input name="plate_date" type="date"></label>' +
      '<div class="labels-image-section"><h3>标签图片</h3><div class="labels-thumbs"></div>' +
      '<label class="labels-upload">＋ 添加图片<input type="file" accept="image/*" multiple></label></div>' +
      '<p class="labels-page-error labels-error"></p>' +
      '<div class="labels-bottom-actions"><button type="submit" class="labels-primary">保存版号</button></div>';
    bindInput(form, 'input[name=code]', draft, 'code');
    bindInput(form, 'input[name=name]', draft, 'name');
    bindInput(form, 'input[name=plate_date]', draft, 'plate_date');
    draft.images.forEach(function (image, index) {
      var wrap = el('div', 'labels-image-item');
      var img = el('img');
      img.src = image.url;
      img.alt = '待上传标签图片';
      wrap.appendChild(img);
      var remove = button('删除', 'labels-btn labels-small labels-image-remove-new');
      remove.addEventListener('click', function () {
        URL.revokeObjectURL(draft.images[index].url);
        draft.images.splice(index, 1);
        render();
      });
      wrap.appendChild(remove);
      form.querySelector('.labels-thumbs').appendChild(wrap);
    });
    form.querySelector('input[type=file]').addEventListener('change', function (event) {
      Array.from(event.target.files || []).forEach(function (file) { draft.images.push(localImage(file)); });
      render();
    });
    form.querySelector('.labels-bottom-actions').appendChild(backButton());
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      saveNew(function () { history.back(); }, pageError);
    });
    box.appendChild(form);
  }

  function saveNew(onDone, onError) {
    var draft = state.newDraft;
    if (!draft.code.trim()) return onError('请填写版号');
    if (!draft.images.length) return onError('请至少添加一张标签图片');
    var fd = new FormData();
    fd.append('payload', JSON.stringify({
      code: draft.code, name: draft.name, plate_date: draft.plate_date,
      short_code: context().short_code || '', note: ''
    }));
    draft.images.forEach(function (image) { fd.append('files', image.file, image.file.name); });
    api('/bundle', { method: 'POST', body: fd }).then(function () {
      draft.images.forEach(function (image) { URL.revokeObjectURL(image.url); });
      state.newDraft = null;
      onDone();
    }).catch(function (err) { onError(err.message); });
  }

  function makeDetailDraft(label, images, orders) {
    var draft = {
      kind: 'detail', id: label.id, code: label.code, name: label.name || '',
      plate_date: label.plate_date || '', note: label.note || '',
      images: images.map(function (item) { return Object.assign({}, item); }),
      newImages: [], deleteImageIds: [],
      orders: orders.map(function (item) { return Object.assign({}, item); }),
      deleteOrderIds: []
    };
    draft.baseline = detailSnapshot(draft);
    return draft;
  }

  function renderDetail(box) {
    var page = el('section', 'labels-page labels-detail');
    box.appendChild(page);
    var cached = state.drafts[state.labelId];
    if (cached) {
      buildDetail(page, cached);
      return;
    }
    page.appendChild(el('p', 'labels-loading', '加载中…'));
    var label = state.labels.filter(function (item) { return item.id === state.labelId; })[0];
    if (!label) {
      page.innerHTML = '<p class="labels-error">版号不存在或已被删除</p>';
      return;
    }
    Promise.all([api('/' + label.id + '/images'), api('/' + label.id + '/orders')]).then(function (results) {
      var draft = makeDetailDraft(label, results[0].items || [], results[1].items || []);
      state.drafts[label.id] = draft;
      page.innerHTML = '';
      buildDetail(page, draft);
    }).catch(function (err) {
      page.innerHTML = '';
      page.appendChild(el('p', 'labels-error', err.message));
    });
  }

  function buildDetail(page, draft) {
    page.innerHTML = '';
    if (!canEdit()) return buildReadonlyDetail(page, draft);

    var form = el('div', 'labels-form');
    form.innerHTML =
      '<label>版号<input name="code" required></label>' +
      '<label>标签名称<input name="name"></label>' +
      '<label>制版日期<input name="plate_date" type="date"></label>';
    bindInput(form, 'input[name=code]', draft, 'code');
    bindInput(form, 'input[name=name]', draft, 'name');
    bindInput(form, 'input[name=plate_date]', draft, 'plate_date');
    page.appendChild(form);
    buildImageEditor(page, draft);
    buildOrderEditors(page, draft);
    page.appendChild(el('p', 'labels-page-error labels-error'));

    var actions = el('div', 'labels-bottom-actions labels-detail-actions');
    var order = button('下单', 'labels-primary labels-go-order');
    order.addEventListener('click', function () {
      guardDirty(function () { openOrderPage(draft.id); });
    });
    var remove = button('删除版号', 'labels-btn labels-danger labels-delete-label');
    remove.addEventListener('click', function () { deleteLabel(draft); });
    actions.appendChild(order);
    actions.appendChild(remove);
    actions.appendChild(backButton());
    page.appendChild(actions);
  }

  function buildReadonlyDetail(page, draft) {
    var info = el('dl', 'labels-readonly-info');
    [['版号', draft.code], ['标签名称', draft.name || '—'], ['制版日期', draft.plate_date || '—']].forEach(function (pair) {
      info.appendChild(el('dt', '', pair[0]));
      info.appendChild(el('dd', '', pair[1]));
    });
    page.appendChild(info);
    var images = el('div', 'labels-thumbs');
    draft.images.forEach(function (image) { images.appendChild(imageLink(image)); });
    page.appendChild(images);
    var list = el('div', 'labels-order-list');
    draft.orders.forEach(function (order) {
      var card = el('div', 'labels-order-editor labels-order-readonly');
      card.appendChild(el('strong', '', formatNumber(order.quantity) + ' 个'));
      card.appendChild(el('p', '', (printerName(order.printer_id) || '印刷厂') + ' · 下单 ' + (order.order_date || '未填')));
      card.appendChild(el('p', '', order.arrived ? '已到货 ' + (order.arrived_at || '') : '未到货'));
      list.appendChild(card);
    });
    if (!draft.orders.length) list.appendChild(el('p', 'labels-empty', '暂无订单'));
    page.appendChild(list);
    page.appendChild(backButton());
  }

  function imageLink(image) {
    var link = el('a', 'labels-thumb');
    link.href = image.url;
    link.target = '_blank';
    link.rel = 'noopener';
    var img = el('img');
    img.src = image.thumb || image.url;
    img.alt = '标签图片';
    link.appendChild(img);
    link.addEventListener('click', function (event) {
      event.preventDefault();
      state.viewerImage = image;
      navigate('viewer', state.labelId);
    });
    return link;
  }

  function buildImageEditor(page, draft) {
    var section = el('div', 'labels-image-section');
    section.appendChild(el('h3', '', '标签图片'));
    var thumbs = el('div', 'labels-thumbs');
    draft.images.forEach(function (image) {
      var wrap = el('div', 'labels-image-item');
      if (draft.deleteImageIds.indexOf(image.id) >= 0) {
        wrap.classList.add('labels-image-pending-delete');
        wrap.appendChild(el('span', '', '保存后删除'));
        var undo = button('撤销', 'labels-btn labels-small labels-image-undo');
        undo.addEventListener('click', function () {
          draft.deleteImageIds = draft.deleteImageIds.filter(function (id) { return id !== image.id; });
          render();
        });
        wrap.appendChild(undo);
      } else {
        wrap.appendChild(imageLink(image));
        var remove = button('删除', 'labels-btn labels-small labels-danger labels-image-delete');
        remove.addEventListener('click', function () {
          if (finalImageCount(draft) <= 1) {
            pageError('每个版号至少保留一张标签图片');
            return;
          }
          draft.deleteImageIds.push(image.id);
          render();
        });
        wrap.appendChild(remove);
      }
      thumbs.appendChild(wrap);
    });
    draft.newImages.forEach(function (image, index) {
      var wrap = el('div', 'labels-image-item labels-image-new');
      wrap.appendChild(imageLink({ url: image.url, thumb: image.url }));
      var remove = button('移除', 'labels-btn labels-small labels-image-remove-new');
      remove.addEventListener('click', function () {
        URL.revokeObjectURL(draft.newImages[index].url);
        draft.newImages.splice(index, 1);
        render();
      });
      wrap.appendChild(remove);
      thumbs.appendChild(wrap);
    });
    section.appendChild(thumbs);
    var upload = el('label', 'labels-upload', '＋ 添加图片');
    var input = el('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.multiple = true;
    input.addEventListener('change', function () {
      Array.from(input.files || []).forEach(function (file) { draft.newImages.push(localImage(file)); });
      render();
    });
    upload.appendChild(input);
    section.appendChild(upload);
    page.appendChild(section);
  }

  function finalImageCount(draft) {
    return draft.images.length - draft.deleteImageIds.length + draft.newImages.length;
  }

  function buildOrderEditors(page, draft) {
    var section = el('div', 'labels-order-section');
    section.appendChild(el('h3', '', '印刷订单'));
    var list = el('div', 'labels-order-list');
    if (!draft.orders.length) list.appendChild(el('p', 'labels-empty', '暂无订单'));
    draft.orders.forEach(function (order) {
      var card = el('div', 'labels-order-editor');
      if (draft.deleteOrderIds.indexOf(order.id) >= 0) {
        card.classList.add('labels-order-pending-delete');
        card.appendChild(el('span', '', formatNumber(order.quantity) + ' 个 · 保存后删除'));
        var undo = button('撤销', 'labels-btn labels-small');
        undo.addEventListener('click', function () {
          draft.deleteOrderIds = draft.deleteOrderIds.filter(function (id) { return id !== order.id; });
          render();
        });
        card.appendChild(undo);
        list.appendChild(card);
        return;
      }
      card.innerHTML =
        '<label>印刷厂<select name="printer_id"></select></label>' +
        '<label>数量<input name="quantity" type="number" min="1" required></label>' +
        '<label>下单日期<input name="order_date" type="date"></label>' +
        '<label class="labels-arrived"><input name="arrived" type="checkbox"><span>已到货</span></label>' +
        '<label>到货日期<input name="arrived_at" type="date"></label>' +
        '<button type="button" class="labels-btn labels-small labels-danger labels-order-delete">删除此订单</button>';
      var select = card.querySelector('select');
      state.printers.forEach(function (printer) {
        var option = el('option', '', printer.name);
        option.value = printer.id;
        select.appendChild(option);
      });
      select.value = order.printer_id;
      select.addEventListener('change', function () { order.printer_id = Number(select.value); });
      bindInput(card, 'input[name=quantity]', order, 'quantity');
      bindInput(card, 'input[name=order_date]', order, 'order_date');
      bindInput(card, 'input[name=arrived_at]', order, 'arrived_at');
      bindInput(card, 'input[name=arrived]', order, 'arrived', true);
      card.querySelector('input[name=arrived]').addEventListener('change', function (event) {
        if (event.target.checked && !order.arrived_at) order.arrived_at = today();
        if (!event.target.checked) order.arrived_at = '';
        card.querySelector('input[name=arrived_at]').value = order.arrived_at || '';
      });
      card.querySelector('.labels-order-delete').addEventListener('click', function () {
        draft.deleteOrderIds.push(order.id);
        render();
      });
      list.appendChild(card);
    });
    section.appendChild(list);
    page.appendChild(section);
  }

  function saveDetail(onDone, onError) {
    var draft = state.drafts[state.labelId];
    if (!draft) return onDone();
    if (!draft.code.trim()) return onError('版号不能为空');
    if (finalImageCount(draft) < 1) return onError('每个版号至少保留一张标签图片');
    var invalid = draft.orders.some(function (order) {
      return draft.deleteOrderIds.indexOf(order.id) < 0 && Number(order.quantity) < 1;
    });
    if (invalid) return onError('订单数量必须大于 0');
    var fd = new FormData();
    fd.append('payload', JSON.stringify({
      code: draft.code, name: draft.name, plate_date: draft.plate_date, note: draft.note,
      orders: draft.orders.filter(function (order) {
        return draft.deleteOrderIds.indexOf(order.id) < 0;
      }).map(function (order) {
        return {
          id: order.id, quantity: Number(order.quantity), printer_id: Number(order.printer_id),
          order_date: order.order_date || '', arrived: !!order.arrived,
          arrived_at: order.arrived_at || '', note: order.note || ''
        };
      }),
      delete_order_ids: draft.deleteOrderIds,
      delete_image_ids: draft.deleteImageIds
    }));
    draft.newImages.forEach(function (image) { fd.append('files', image.file, image.file.name); });
    api('/' + draft.id + '/commit', { method: 'POST', body: fd }).then(function () {
      draft.newImages.forEach(function (image) { URL.revokeObjectURL(image.url); });
      delete state.drafts[draft.id];
      onDone();
    }).catch(function (err) { onError(err.message); });
  }

  function deleteLabel(draft) {
    var imageCount = draft.images.length + draft.newImages.length;
    var orderCount = draft.orders.length;
    if (!window.confirm('确定删除版号 ' + draft.code + '？\n将同时删除 ' + imageCount + ' 张图片和 ' + orderCount + ' 条订单，且无法恢复。')) return;
    api('/' + draft.id, { method: 'DELETE' }).then(function () {
      delete state.drafts[draft.id];
      skipPopGuard = true;
      history.back();
    }).catch(function (err) { pageError(err.message); });
  }

  function today() {
    var date = new Date();
    var month = String(date.getMonth() + 1).padStart(2, '0');
    var day = String(date.getDate()).padStart(2, '0');
    return date.getFullYear() + '-' + month + '-' + day;
  }

  function openOrderPage(labelId) {
    var printerId = state.printers.length ? Number(state.printers[0].id) : '';
    state.orderDraft = { kind: 'order', label_id: labelId, quantity: '', printer_id: printerId, order_date: today() };
    state.orderDraft.baseline = orderSnapshot(state.orderDraft);
    navigate('order', labelId);
  }

  function renderOrder(box) {
    var draft = state.orderDraft;
    if (!draft) return;
    var form = el('form', 'labels-form labels-page labels-order-page');
    form.innerHTML =
      '<label>印刷厂<select name="printer_id" required></select></label>' +
      '<label>数量<input name="quantity" type="number" min="1" required></label>' +
      '<label>下单日期<input name="order_date" type="date"></label>' +
      '<p class="labels-hint">新订单保存后默认为“未到货”。</p>' +
      '<p class="labels-page-error labels-error"></p>' +
      '<div class="labels-bottom-actions"><button type="submit" class="labels-primary">确认下单</button></div>';
    var select = form.querySelector('select');
    state.printers.forEach(function (printer) {
      var option = el('option', '', printer.name);
      option.value = printer.id;
      select.appendChild(option);
    });
    select.value = draft.printer_id;
    select.addEventListener('change', function () { draft.printer_id = Number(select.value); });
    bindInput(form, 'input[name=quantity]', draft, 'quantity');
    bindInput(form, 'input[name=order_date]', draft, 'order_date');
    form.querySelector('.labels-bottom-actions').appendChild(backButton());
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      saveOrder(function () { history.back(); }, pageError);
    });
    box.appendChild(form);
  }

  function saveOrder(onDone, onError) {
    var draft = state.orderDraft;
    if (!draft.printer_id) return onError('请选择印刷厂');
    if (Number(draft.quantity) < 1) return onError('订单数量必须大于 0');
    api('/orders', {
      method: 'POST',
      body: {
        label_id: draft.label_id, quantity: Number(draft.quantity),
        printer_id: Number(draft.printer_id), order_date: draft.order_date || ''
      }
    }).then(function () {
      var labelId = draft.label_id;
      state.orderDraft = null;
      delete state.drafts[labelId];
      onDone();
    }).catch(function (err) { onError(err.message); });
  }

  function renderViewer(box) {
    var page = el('section', 'labels-page labels-viewer');
    if (state.viewerImage) {
      var img = el('img', 'labels-viewer-image');
      img.src = state.viewerImage.url;
      img.alt = '标签原图，可长按保存或转发';
      page.appendChild(img);
    }
    page.appendChild(backButton());
    box.appendChild(page);
  }

  function formatNumber(value) {
    return Number(value || 0).toLocaleString('zh-CN');
  }

  function bindTaps() {
    var card = document.querySelector('.verify');
    if (!card) return;
    var stamps = [];
    card.addEventListener('click', function (event) {
      if (event.target.closest('a, button, input, select, textarea')) return;
      var now = Date.now();
      stamps = stamps.filter(function (time) { return now - time <= TAP_WINDOW; });
      stamps.push(now);
      card.classList.add('labels-tap');
      setTimeout(function () { card.classList.remove('labels-tap'); }, 120);
      if (stamps.length >= TAP_COUNT) {
        stamps = [];
        open();
      }
    });
  }

  function start() {
    bindTaps();
    window.addEventListener('popstate', onPopState);
    if (new URLSearchParams(location.search).get('labels') === '1') open();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
