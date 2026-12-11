(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.BatteryLogic = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  // 中文、英文置顶，其余语言保持欧盟语言代码顺序。
  const languages = ['zh', 'en', 'bg', 'cs', 'da', 'de', 'el', 'es', 'et', 'fi', 'fr', 'ga', 'hr', 'hu', 'it', 'lt', 'lv', 'mt', 'nl', 'pl', 'pt', 'ro', 'sk', 'sl', 'sv', 'ru'];

  // 尺寸代号按长度降序排列，避免 AA 抢先匹配 AAA；B 代表纽扣电池
  const SIZE_PREFIXES = ['23AAA', '13AAA', '23AA', '13AA', 'AAA', 'AA', '18', '14', '16', '21', '26', '10', 'B'];

  function detectLanguage(locale) {
    const language = String(locale || '').toLowerCase().split('-')[0];
    return languages.includes(language) ? language : 'en';
  }

  function selectBatch(model, batch) {
    if (!model || !Array.isArray(model.batches) || !batch) return null;
    return model.batches.find((item) => item.batch === batch) || null;
  }

  function selectBatchByDate(model, manufactureDate) {
    if (!model || !Array.isArray(model.batches) || !manufactureDate) return null;
    return model.batches.find((item) => item.manufacture_date === manufactureDate) || null;
  }

  // 按短码精确匹配（短码永久锁定，编辑内容不影响匹配）
  function selectBatchByShortCode(model, shortCode) {
    if (!model || !Array.isArray(model.batches) || !shortCode) return null;
    return model.batches.find((item) => item.short_code === shortCode) || null;
  }

  // 从路径解析紧凑短码，例如 /23AAA300261102 -> BY-NM-23AAA-0300 + 2026-11-02
  function parseShortCode(pathname) {
    const match = String(pathname || '').match(/\/([A-Za-z0-9]+)\/?$/);
    if (!match) return null;
    const code = match[1].toUpperCase();
    for (const prefix of SIZE_PREFIXES) {
      if (!code.startsWith(prefix)) continue;
      const rest = code.slice(prefix.length);
      if (rest.length < 7 || !/^\d+$/.test(rest)) continue;
      const date = rest.slice(-6);
      const capacity = rest.slice(0, -6);
      const month = Number(date.slice(2, 4));
      const day = Number(date.slice(4, 6));
      if (month < 1 || month > 12 || day < 1 || day > 31) continue;
      const lithium = ['10', '14', '16', '18', '21', '26'].includes(prefix);
      const modelCode = prefix === 'B'
        ? `BY-NM-${capacity.padStart(4, '0')}`
        : `BY-${lithium ? 'LI' : 'NM'}-${prefix}-${capacity.padStart(4, '0')}`;
      return {
        model_code: modelCode,
        manufacture_date: `20${date.slice(0, 2)}-${date.slice(2, 4)}-${date.slice(4, 6)}`,
        short_code: code
      };
    }
    return null;
  }

  return { languages, detectLanguage, selectBatch, selectBatchByDate, selectBatchByShortCode, parseShortCode };
});
