/* 版号管理（分支 labels）：隐藏入口 + 全屏面板。后端不可达时整体静默失效，不影响任何公开页面。 */
(function () {
  'use strict';

  var API_BASE = (window.BOYAN_LABELS_API || '') + '/api/labels';
  var TAP_WINDOW = 3000;
  var TAP_COUNT = 5;
  var state = { account: null, context: null, labels: [], printers: [] };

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
      '  <header class="labels-head"><h2 id="labels-title">版号管理</h2>' +
      '  <button type="button" class="labels-close" aria-label="关闭">关闭</button></header>' +
      '  <div class="labels-body"></div>' +
      '</div>';
    document.body.appendChild(root);
    root.querySelector('.labels-close').addEventListener('click', close);
    return root;
  }

  function open() {
    var root = overlay();
    root.hidden = false;
    document.body.classList.add('labels-open');
    render();
  }

  function close() {
    var root = document.getElementById('labels-overlay');
    if (root) root.hidden = true;
    document.body.classList.remove('labels-open');
  }

  function body() {
    return overlay().querySelector('.labels-body');
  }

  function render() {
    var box = body();
    box.innerHTML = '';
    if (!state.account) {
      renderLogin(box);
      return;
    }
    renderPanel(box);
  }

  function renderLogin(box) {
    var form = el('form', 'labels-form labels-login');
    form.innerHTML =
      '<p class="labels-hint">内部功能，请使用公司账号登录。</p>' +
      '<label>账号<input name="username" autocomplete="username" required></label>' +
      '<label>密码<input name="password" type="password" autocomplete="current-password" required></label>' +
      '<button type="submit" class="labels-primary">登录</button>' +
      '<p class="labels-error" hidden></p>';
    var error = form.querySelector('.labels-error');
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      error.hidden = true;
      api('/login', {
        method: 'POST',
        body: { username: data.get('username'), password: data.get('password') }
      })
        .then(function (account) {
          state.account = account;
          render();
        })
        .catch(function (err) {
          error.textContent = err.message;
          error.hidden = false;
        });
    });
    box.appendChild(form);
  }

  function renderPanel(box) {
    var ctx = context();
    var head = el('div', 'labels-toolbar');
    head.appendChild(el('span', 'labels-who', state.account.username + '（' + roleName(state.account.role) + '）'));
    var logout = button('退出', 'labels-btn labels-logout');
    logout.addEventListener('click', function () {
      api('/logout', { method: 'POST' }).then(function () {
        state.account = null;
        render();
      });
    });
    head.appendChild(logout);
    box.appendChild(head);

    box.appendChild(el(
      'p',
      'labels-context',
      ctx.short_code
        ? '当前二维码：' + ctx.short_code + (ctx.model_code ? ' · ' + ctx.model_code : '')
        : '未识别到二维码，显示全部版号。'
    ));

    var list = el('div', 'labels-list');
    list.appendChild(el('p', 'labels-loading', '加载中…'));
    box.appendChild(list);

    loadPrinters()
      .then(function () {
        return api('/?short_code=' + encodeURIComponent(ctx.short_code || ''));
      })
      .then(function (data) {
        state.labels = (data && data.items) || [];
        list.innerHTML = '';
        if (!state.labels.length) {
          list.appendChild(el('p', 'labels-empty', '该二维码暂无版号。'));
        }
        state.labels.forEach(function (label) {
          list.appendChild(labelCard(label));
        });
        if (state.account.role !== 'printer') list.appendChild(addLabelForm());
      })
      .catch(function (err) {
        list.innerHTML = '';
        list.appendChild(el('p', 'labels-error', err.message));
      });
  }

  function loadPrinters() {
    if (state.printers.length) return Promise.resolve(state.printers);
    return api('/printers/list')
      .then(function (data) {
        state.printers = (data && data.items) || [];
        return state.printers;
      })
      .catch(function () {
        state.printers = [];
        return state.printers;
      });
  }

  function printerName(printerId) {
    for (var i = 0; i < state.printers.length; i += 1) {
      if (Number(state.printers[i].id) === Number(printerId)) return state.printers[i].name;
    }
    return '';
  }

  function roleName(role) {
    if (role === 'admin') return '管理员';
    if (role === 'editor') return '编辑';
    return '印刷厂';
  }

  function labelCard(label) {
    var card = el('section', 'labels-card');

    var head = el('div', 'labels-card-head');
    var title = el('div', 'labels-card-title');
    title.appendChild(el('strong', 'labels-code', label.code));
    if (label.name) title.appendChild(el('span', 'labels-name', label.name));
    var meta = [];
    if (label.plate_date) meta.push('制版 ' + label.plate_date);
    if (label.created_at) meta.push('录入 ' + String(label.created_at).slice(0, 10));
    if (meta.length) title.appendChild(el('span', 'labels-meta', meta.join(' · ')));
    head.appendChild(title);
    head.appendChild(el(
      'span',
      'labels-status' + (label.status === 'void' ? ' is-void' : ''),
      label.status === 'void' ? '已作废' : '在用'
    ));
    card.appendChild(head);

    var editForm = null;
    if (state.account.role !== 'printer') {
      var actions = el('div', 'labels-card-actions');
      var edit = button('编辑版号', 'labels-btn');
      var remove = button('删除版号', 'labels-btn labels-danger');
      actions.appendChild(edit);
      actions.appendChild(remove);
      card.appendChild(actions);

      editForm = labelEditForm(label);
      edit.addEventListener('click', function () {
        editForm.hidden = !editForm.hidden;
        if (!editForm.hidden) editForm.querySelector('input[name=code]').focus();
      });
      remove.addEventListener('click', function () {
        if (!window.confirm('删除版号 ' + label.code + '？\n该版号的标签图片与订单记录会一并删除，且无法恢复。')) return;
        api('/' + label.id, { method: 'DELETE' }).then(render).catch(function (err) { alert(err.message); });
      });
      card.appendChild(editForm);
    }

    var thumbs = el('div', 'labels-thumbs');
    thumbs.appendChild(el('span', 'labels-thumbs-loading', '图片加载中…'));
    card.appendChild(thumbs);
    api('/' + label.id + '/images')
      .then(function (data) {
        thumbs.innerHTML = '';
        var items = (data && data.items) || [];
        if (!items.length) {
          thumbs.appendChild(el('span', 'labels-empty', '暂无标签图片'));
        }
        items.forEach(function (image) {
          var link = el('a', 'labels-thumb');
          link.href = image.url;
          link.target = '_blank';
          link.rel = 'noopener';
          var img = el('img');
          img.src = image.thumb;
          img.alt = label.code + ' 标签图片';
          img.loading = 'lazy';
          link.appendChild(img);
          thumbs.appendChild(link);
        });
        if (state.account.role !== 'printer') thumbs.appendChild(uploadControl(label));
      })
      .catch(function (err) {
        thumbs.innerHTML = '';
        thumbs.appendChild(el('p', 'labels-error', err.message));
      });

    var orders = el('div', 'labels-orders');
    card.appendChild(orders);
    loadOrders(label, orders);
    return card;
  }

  function labelEditForm(label) {
    var form = el('form', 'labels-form labels-edit');
    form.hidden = true;
    form.innerHTML =
      '<h3>修改版号</h3>' +
      '<label>版号<input name="code" required></label>' +
      '<label>标签名称<input name="name"></label>' +
      '<label>制版日期<input name="plate_date" type="date"></label>' +
      '<div class="labels-form-actions">' +
      '  <button type="submit" class="labels-primary">保存修改</button>' +
      '  <button type="button" class="labels-btn labels-cancel">取消</button>' +
      '</div>' +
      '<p class="labels-error" hidden></p>';

    var codeInput = form.querySelector('input[name=code]');
    var nameInput = form.querySelector('input[name=name]');
    var dateInput = form.querySelector('input[name=plate_date]');
    codeInput.value = label.code || '';
    nameInput.value = label.name || '';
    dateInput.value = label.plate_date || '';

    var error = form.querySelector('.labels-error');
    form.querySelector('.labels-cancel').addEventListener('click', function () {
      form.hidden = true;
    });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      error.hidden = true;
      api('/' + label.id, {
        method: 'PATCH',
        body: {
          code: codeInput.value,
          name: nameInput.value,
          plate_date: dateInput.value
        }
      })
        .then(render)
        .catch(function (err) {
          error.textContent = err.message;
          error.hidden = false;
        });
    });
    return form;
  }

  function loadOrders(label, box) {
    box.innerHTML = '';
    api('/' + label.id + '/orders')
      .then(function (data) {
        var items = (data && data.items) || [];
        if (!items.length) {
          box.appendChild(el('p', 'labels-empty', '暂无订单'));
        }
        items.forEach(function (order) {
          box.appendChild(orderItem(label, order, function () { loadOrders(label, box); }));
        });
        if (state.account.role !== 'printer') box.appendChild(addOrderForm(label, box));
      })
      .catch(function (err) {
        box.appendChild(el('p', 'labels-error', err.message));
      });
  }

  function formatNumber(value) {
    var number = Number(value || 0);
    return number.toLocaleString('zh-CN');
  }

  function orderItem(label, order, reload) {
    var wrap = el('div', 'labels-order-item');
    var row = el('div', 'labels-order');
    var main = el('div', 'labels-order-main');
    main.appendChild(el('span', 'labels-qty', formatNumber(order.quantity) + ' 个'));
    var bits = ['下单 ' + (order.order_date || '未填')];
    var name = printerName(order.printer_id);
    if (name) bits.push(name);
    main.appendChild(el('span', 'labels-order-meta', bits.join(' · ')));
    row.appendChild(main);

    var arrived = el('label', 'labels-arrived');
    var checkbox = el('input');
    checkbox.type = 'checkbox';
    checkbox.checked = !!order.arrived;
    checkbox.disabled = state.account.role === 'printer';
    checkbox.addEventListener('change', function () {
      api('/orders/' + order.id, { method: 'PATCH', body: { arrived: checkbox.checked } })
        .then(reload)
        .catch(function (err) {
          checkbox.checked = !checkbox.checked;
          alert(err.message);
        });
    });
    arrived.appendChild(checkbox);
    arrived.appendChild(el('span', 'labels-arrived-text', order.arrived ? '已到货 ' + (order.arrived_at || '') : '未到货'));
    row.appendChild(arrived);
    wrap.appendChild(row);

    if (state.account.role === 'printer') return wrap;

    var actions = el('div', 'labels-order-actions');
    var edit = button('编辑', 'labels-btn labels-small');
    var remove = button('删除', 'labels-btn labels-small labels-danger');
    actions.appendChild(edit);
    actions.appendChild(remove);
    row.appendChild(actions);

    var form = orderEditForm(order, reload);
    edit.addEventListener('click', function () {
      form.hidden = !form.hidden;
      if (!form.hidden) form.querySelector('input[name=quantity]').focus();
    });
    remove.addEventListener('click', function () {
      if (!window.confirm('删除这条订单？\n' + formatNumber(order.quantity) + ' 个 · 下单 ' + (order.order_date || '未填') + '\n删除后不可恢复。')) return;
      api('/orders/' + order.id, { method: 'DELETE' }).then(reload).catch(function (err) { alert(err.message); });
    });
    wrap.appendChild(form);
    return wrap;
  }

  function orderEditForm(order, reload) {
    var form = el('form', 'labels-form labels-order-edit');
    form.hidden = true;
    form.innerHTML =
      '<div class="labels-form-actions">' +
      '  <button type="submit" class="labels-primary labels-small">保存</button>' +
      '  <button type="button" class="labels-btn labels-small labels-cancel">取消</button>' +
      '</div>' +
      '<label>数量<input name="quantity" type="number" min="1" required></label>' +
      '<label>下单日期<input name="order_date" type="date"></label>' +
      '<label>印刷厂<select name="printer_id" required></select></label>' +
      '<p class="labels-error" hidden></p>';

    var select = form.querySelector('select');
    state.printers.forEach(function (printer) {
      var option = el('option', '', printer.name);
      option.value = printer.id;
      select.appendChild(option);
    });
    form.querySelector('input[name=quantity]').value = order.quantity;
    form.querySelector('input[name=order_date]').value = order.order_date || '';
    select.value = order.printer_id;

    form.querySelector('.labels-cancel').addEventListener('click', function () {
      form.hidden = true;
    });
    var error = form.querySelector('.labels-error');
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      error.hidden = true;
      api('/orders/' + order.id, {
        method: 'PATCH',
        body: {
          quantity: Number(form.querySelector('input[name=quantity]').value),
          order_date: form.querySelector('input[name=order_date]').value,
          printer_id: Number(select.value)
        }
      })
        .then(reload)
        .catch(function (err) {
          error.textContent = err.message;
          error.hidden = false;
        });
    });
    return form;
  }

  function addLabelForm() {
    var form = el('form', 'labels-form labels-new');
    form.innerHTML =
      '<h3>新增版号</h3>' +
      '<label>版号<input name="code" required></label>' +
      '<label>标签名称<input name="name"></label>' +
      '<label>制版日期<input name="plate_date" type="date"></label>' +
      '<label>标签图片<input name="file" type="file" accept="image/*" capture="environment"></label>' +
      '<button type="submit" class="labels-primary">保存版号</button>' +
      '<p class="labels-error" hidden></p>';
    var error = form.querySelector('.labels-error');
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      var payload = {
        code: data.get('code'),
        name: data.get('name') || '',
        plate_date: data.get('plate_date') || '',
        short_code: context().short_code || ''
      };
      api('', { method: 'POST', body: payload })
        .then(function (label) {
          var file = form.querySelector('input[type=file]').files[0];
          var upload = file
            ? (function () {
                var fd = new FormData();
                fd.append('file', file);
                return api('/' + label.id + '/images', { method: 'POST', body: fd });
              })()
            : Promise.resolve(null);
          return upload.then(function () { render(); });
        })
        .catch(function (err) {
          error.textContent = err.message;
          error.hidden = false;
        });
    });
    return form;
  }

  function uploadControl(label) {
    var wrap = el('label', 'labels-upload');
    wrap.appendChild(el('span', '', '添加图片'));
    var input = el('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.addEventListener('change', function () {
      var file = input.files[0];
      if (!file) return;
      var fd = new FormData();
      fd.append('file', file);
      api('/' + label.id + '/images', { method: 'POST', body: fd })
        .then(function () { render(); })
        .catch(function (err) { alert(err.message); });
    });
    wrap.appendChild(input);
    return wrap;
  }

  function addOrderForm(label, box) {
    var form = el('form', 'labels-form labels-order-form');
    form.innerHTML =
      '<h4>新增订单</h4>' +
      '<label>数量<input name="quantity" type="number" min="1" required></label>' +
      '<label>下单日期<input name="order_date" type="date"></label>' +
      '<label>印刷厂<select name="printer_id" required></select></label>' +
      '<button type="submit" class="labels-primary">添加订单</button>';
    var select = form.querySelector('select');
    state.printers.forEach(function (printer) {
      var option = el('option', '', printer.name);
      option.value = printer.id;
      select.appendChild(option);
    });
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var data = new FormData(form);
      api('/orders', {
        method: 'POST',
        body: {
          label_id: label.id,
          quantity: Number(data.get('quantity')),
          printer_id: Number(data.get('printer_id')),
          order_date: data.get('order_date') || ''
        }
      })
        .then(function () { loadOrders(label, box); form.reset(); })
        .catch(function (err) { alert(err.message); });
    });
    return form;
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
    state.context = context();
    bindTaps();
    if (new URLSearchParams(location.search).get('labels') === '1') open();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
