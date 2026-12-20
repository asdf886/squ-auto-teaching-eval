"""
注入浏览器页面的 DOM 检测与全自动评教 JavaScript 脚本集合。
兼容常见高校教务系统（树维/金智/正方/强智，Vue/ElementUI/AntDesign/iView/原生表单）。
"""
import json

# 通用工具函数片段（在各个脚本中复用）
_COMMON_HELPERS = r"""
function isElVisible(el) {
  if (!el || el.nodeType !== 1) return false;
  const style = window.getComputedStyle(el);
  if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) {
    return false;
  }
  const rect = el.getBoundingClientRect();
  return rect.width > 0 && rect.height > 0;
}

function isRadioAccessible(input) {
  if (!input || input.disabled) return false;
  if (isElVisible(input)) return true;
  const wrap = input.closest('label, .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper, [role="radio"], li, div');
  return !!(wrap && isElVisible(wrap));
}

function cleanText(s) {
  return (s || '').replace(/\s+/g, ' ').trim();
}

function parseScoreFromText(text) {
  if (!text) return null;
  let m = text.match(/[（(]\s*([+-]?\d+(?:\.\d+)?)\s*分\s*[)）]/);
  if (m) return parseFloat(m[1]);
  m = text.match(/([+-]?\d+(?:\.\d+)?)\s*分/);
  if (m) return parseFloat(m[1]);
  return null;
}

function sentimentScore(text) {
  const t = cleanText(text);
  if (!t) return -999;
  if (/非常不符合|完全不符合|非常不满意|很不满意|完全不同意|极不满意|极差/.test(t)) return -100;
  if (/较不符合|比较不符合|不太符合|不符合|不满意|不同意|较差|很差|从不|很少/.test(t)) return -50;
  if (/一般|中等|中立|基本符合|偶尔|尚可/.test(t)) return 0;
  if (/非常符合|完全符合|非常满意|很满意|完全同意|非常赞同|十分满意|极好|优秀|很好|总是|完全达成/.test(t)) return 100;
  if (/较符合|比较符合|较满意|比较满意|符合|满意|同意|赞同|良好|经常|好/.test(t)) return 50;
  if (/^[AＡ][\.\s、]?/.test(t)) return 90;
  if (/^[BＢ][\.\s、]?/.test(t)) return 60;
  if (/^[CＣ][\.\s、]?/.test(t)) return 30;
  if (/^[DＤ][\.\s、]?/.test(t)) return 10;
  return -10;
}

function getOptionLabelText(optionEl, inputEl) {
  if (inputEl && inputEl.id) {
    try {
      const lbl = document.querySelector(`label[for="${CSS.escape(inputEl.id)}"]`);
      if (lbl) {
        const t = cleanText(lbl.innerText || lbl.textContent);
        if (t) return t;
      }
    } catch (e) {}
  }
  const wrap = (inputEl || optionEl).closest('label, .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper, [role="radio"]');
  if (wrap) {
    const t = cleanText(wrap.innerText || wrap.textContent);
    if (t) return t;
  }
  const parent = (inputEl || optionEl).parentElement;
  if (parent) {
    const t = cleanText(parent.innerText || parent.textContent);
    if (t && t.length <= 80) return t;
  }
  return cleanText((optionEl || inputEl).innerText || (optionEl || inputEl).textContent || '');
}

function collectRadioGroups() {
  const groups = [];
  const handledInputs = new Set();

  // 1) 标准组件库 radio-group 容器
  const groupContainers = Array.from(document.querySelectorAll(
    '.el-radio-group, .ant-radio-group, .ivu-radio-group, [role="radiogroup"]'
  ));

  for (const container of groupContainers) {
    if (!isElVisible(container)) continue;
    const inputs = Array.from(container.querySelectorAll('input[type="radio"]')).filter(isRadioAccessible);
    if (inputs.length >= 2) {
      const items = inputs.map(inp => {
        handledInputs.add(inp);
        const clickTarget = inp.closest('label, .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper, [role="radio"]') || inp;
        return {
          input: inp,
          clickTarget,
          text: getOptionLabelText(clickTarget, inp),
        };
      });
      groups.push({ container, items });
      continue;
    }
    const customRadios = Array.from(container.querySelectorAll('[role="radio"], .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper')).filter(isElVisible);
    if (customRadios.length >= 2) {
      const items = customRadios.map(el => ({
        input: el.querySelector('input[type="radio"]'),
        clickTarget: el,
        text: cleanText(el.innerText || el.textContent),
      }));
      groups.push({ container, items });
    }
  }

  // 2) 剩余原生 input[type="radio"]
  const remainingInputs = Array.from(document.querySelectorAll('input[type="radio"]'))
    .filter(inp => !handledInputs.has(inp) && isRadioAccessible(inp));

  const byName = new Map();
  const unnamed = [];
  for (const inp of remainingInputs) {
    if (inp.name) {
      if (!byName.has(inp.name)) byName.set(inp.name, []);
      byName.get(inp.name).push(inp);
    } else {
      unnamed.push(inp);
    }
  }

  for (const [name, list] of byName.entries()) {
    if (list.length >= 2 && list.length <= 12) {
      groups.push({
        container: list[0].closest('form, div, section, li, tr') || list[0].parentElement,
        items: list.map(inp => {
          const clickTarget = inp.closest('label, .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper') || inp;
          return {
            input: inp,
            clickTarget,
            text: getOptionLabelText(clickTarget, inp),
          };
        }),
      });
    } else {
      unnamed.push(...list);
    }
  }

  // 3) 没有 name 的 radio 按最近的题目父容器聚合
  if (unnamed.length >= 2) {
    const byContainer = new Map();
    for (const inp of unnamed) {
      const c = inp.closest('[class*="question"], [class*="topic"], [class*="item"], .el-form-item, .ant-form-item, fieldset, ul, ol, tr, section')
        || (inp.parentElement && inp.parentElement.parentElement)
        || inp.parentElement;
      if (!c) continue;
      if (!byContainer.has(c)) byContainer.set(c, []);
      byContainer.get(c).push(inp);
    }
    for (const [container, list] of byContainer.entries()) {
      if (list.length >= 2) {
        groups.push({
          container,
          items: list.map(inp => {
            const clickTarget = inp.closest('label, .el-radio, .ant-radio-wrapper, .ivu-radio-wrapper') || inp;
            return {
              input: inp,
              clickTarget,
              text: getOptionLabelText(clickTarget, inp),
            };
          }),
        });
      }
    }
  }

  return groups.filter(g => g.items.length >= 2);
}

function findSubmitButtons() {
  const candidates = Array.from(document.querySelectorAll('button, a, input[type="button"], input[type="submit"], [role="button"], .el-button, .ant-btn'));
  const result = [];
  for (const el of candidates) {
    if (!isElVisible(el) || el.disabled) continue;
    const text = cleanText(el.tagName === 'INPUT' ? el.value : (el.innerText || el.textContent));
    if (!text || text.length > 16) continue;
    if (/^(匿名提交|提交|确认提交|提交评教|提交评价|保存并提交)$/.test(text)) {
      result.push({ el, text });
    }
  }
  return result;
}

function findUnfinishedRows() {
  const allEls = Array.from(document.querySelectorAll('span, div, td, a, p, label, i, b, em, strong'));
  const badges = [];
  for (const el of allEls) {
    if (!isElVisible(el)) continue;
    if (el.children.length > 1) continue;
    const txt = cleanText(el.innerText || el.textContent);
    if (/^(未完成|未评|未评价|待评价|待评教)$/.test(txt)) {
      badges.push(el);
    }
  }

  // 去除嵌套外层元素（如 <td><span>未完成</span></td> 只保留最内层的 <span>）
  const leafBadges = badges.filter(b => !badges.some(other => other !== b && b.contains(other)));

  const rows = [];
  const seenRowEls = new Set();

  for (const badge of leafBadges) {
    let cur = badge.parentElement;
    let bestRow = null;
    for (let depth = 0; depth < 8 && cur && cur !== document.body; depth++) {
      const rect = cur.getBoundingClientRect();
      const containedBadges = leafBadges.filter(b => cur.contains(b));
      if (containedBadges.length > 1) break;
      if (rect.width >= 260 && rect.height >= 32 && rect.height <= 320) {
        bestRow = cur;
        if (cur.tagName === 'TR' || cur.tagName === 'LI' || /row|item|card/i.test(cur.className || '')) {
          break;
        }
      }
      cur = cur.parentElement;
    }
    if (bestRow && !seenRowEls.has(bestRow)) {
      seenRowEls.add(bestRow);
      rows.push({ rowEl: bestRow, badgeEl: badge });
    }
  }
  return rows;
}
"""


DETECT_PAGE_JS = r"""
(() => {
  __HELPERS__
  const radioGroups = collectRadioGroups();
  const submitBtns = findSubmitButtons();
  const textareas = Array.from(document.querySelectorAll('textarea')).filter(el => isElVisible(el) && !el.disabled && !el.readOnly);
  const unfinishedRows = findUnfinishedRows();
  const bodyText = cleanText(document.body ? document.body.innerText : '').slice(0, 2000);

  const dialogSelectors = '.el-message-box__wrapper, .el-message-box, .ant-modal-wrap, .ant-modal-confirm, .ivu-modal-wrap, .layui-layer, .swal2-container, [role="dialog"], [role="alertdialog"]';
  const visibleDialogs = Array.from(document.querySelectorAll(dialogSelectors)).filter(isElVisible);

  // 检测右上角“菜单搜索”输入框或触发按钮（常见于新一代高校教务系统首页）
  const searchInput = Array.from(document.querySelectorAll('input')).find(el => {
    if (!isElVisible(el) || el.disabled) return false;
    const ph = cleanText(el.getAttribute('placeholder') || el.getAttribute('aria-label') || '');
    return /菜单搜索|搜索菜单/.test(ph);
  });
  const searchTrigger = !searchInput && Array.from(document.querySelectorAll('div, span, button, a, label')).find(el => {
    if (!isElVisible(el) || el.children.length > 2) return false;
    return /^菜单搜索$/.test(cleanText(el.innerText || el.textContent));
  });
  const hasMenuSearch = !!(searchInput || searchTrigger);

  const isQuestionnaire = radioGroups.length >= 2 || (radioGroups.length >= 1 && submitBtns.length >= 1);
  const isListPage = !isQuestionnaire && (
    unfinishedRows.length > 0 ||
    (/(我的评教|学生评教|学生总结性评教|教学评价)/.test(bodyText) && /只看未评|评教结果|教学质量评价|思政课程教学质量评价|暂无数据|已完成评教|当主讲人数/.test(bodyText))
  );
  const isPortalHome = !isQuestionnaire && !isListPage && hasMenuSearch;

  let pageHeading = '';
  const headingEl = document.querySelector('h1, h2, h3, .title, [class*="header-title"], [class*="eval-title"], [class*="course-name"]');
  if (headingEl && isElVisible(headingEl)) {
    pageHeading = cleanText(headingEl.innerText || headingEl.textContent).slice(0, 80);
  }

  const hasSuccessHint = /提交成功|评价成功|评教成功|已完成评价/.test(bodyText);

  return {
    url: window.location.href,
    title: document.title || '',
    pageHeading,
    isQuestionnaire,
    isListPage,
    isPortalHome,
    hasMenuSearch,
    radioGroupCount: radioGroups.length,
    textareaCount: textareas.length,
    submitButtonTexts: submitBtns.map(b => b.text),
    unfinishedCount: unfinishedRows.length,
    hasVisibleDialog: visibleDialogs.length > 0,
    hasSuccessHint,
  };
})()
""".replace("__HELPERS__", _COMMON_HELPERS)


FILL_QUESTIONNAIRE_JS = r"""
(() => {
  __HELPERS__
  const groups = collectRadioGroups();
  let selectedCount = 0;
  let totalScore = 0;
  let scoredQuestions = 0;
  const details = [];

  for (let i = 0; i < groups.length; i++) {
    const g = groups[i];
    const itemsWithScore = g.items.map((item, idx) => ({
      item,
      idx,
      numScore: parseScoreFromText(item.text),
      sentScore: sentimentScore(item.text),
    }));

    const numericItems = itemsWithScore.filter(x => x.numScore !== null);
    let best = null;
    if (numericItems.length >= 2) {
      numericItems.sort((a, b) => b.numScore - a.numScore);
      best = numericItems[0];
      totalScore += best.numScore;
      scoredQuestions += 1;
    } else {
      itemsWithScore.sort((a, b) => b.sentScore - a.sentScore);
      best = itemsWithScore[0];
      if (best.numScore !== null) {
        totalScore += best.numScore;
        scoredQuestions += 1;
      }
    }

    if (best && best.item) {
      const { input, clickTarget, text } = best.item;
      try {
        (clickTarget || input).scrollIntoView({ block: 'center', behavior: 'instant' });
      } catch (e) {}

      try {
        (clickTarget || input).click();
      } catch (e) {}

      if (input) {
        if (!input.checked) {
          try {
            input.click();
          } catch (e) {}
        }
        if (!input.checked) {
          input.checked = true;
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
        }
      }
      selectedCount += 1;
      details.push({
        questionIndex: i + 1,
        chosenText: text.slice(0, 40),
        score: best.numScore,
      });
    }
  }

  // 兼容星级评分组件（.el-rate / .ant-rate）
  let starCount = 0;
  const rateGroups = Array.from(document.querySelectorAll('.el-rate, .ant-rate')).filter(isElVisible);
  for (const rg of rateGroups) {
    const stars = Array.from(rg.querySelectorAll('.el-rate__item, .ant-rate-star')).filter(isElVisible);
    if (stars.length > 0) {
      try {
        stars[stars.length - 1].click();
        starCount += 1;
      } catch (e) {}
    }
  }

  // 兼容下拉打分框（select）
  let selectCount = 0;
  const selects = Array.from(document.querySelectorAll('select')).filter(el => isElVisible(el) && !el.disabled);
  for (const sel of selects) {
    const opts = Array.from(sel.options).filter(o => o.value && !o.disabled && !/请选择/.test(o.text));
    if (opts.length >= 2) {
      const scored = opts.map(o => ({
        opt: o,
        num: parseScoreFromText(o.text),
        sent: sentimentScore(o.text),
      }));
      const nums = scored.filter(x => x.num !== null);
      const best = nums.length >= 2
        ? nums.sort((a, b) => b.num - a.num)[0]
        : scored.sort((a, b) => b.sent - a.sent)[0];
      if (best) {
        sel.value = best.opt.value;
        sel.dispatchEvent(new Event('input', { bubbles: true }));
        sel.dispatchEvent(new Event('change', { bubbles: true }));
        selectCount += 1;
      }
    }
  }

  return {
    questionCount: groups.length,
    selectedCount,
    starCount,
    selectCount,
    scoredQuestions,
    totalScore,
    details: details.slice(0, 20),
  };
})()
""".replace("__HELPERS__", _COMMON_HELPERS)


_FILL_REASON_TEMPLATE = r"""
(() => {
  __HELPERS__
  const rawComment = __COMMENT_JSON__;
  const textareas = Array.from(document.querySelectorAll('textarea'))
    .filter(el => isElVisible(el) && !el.disabled && !el.readOnly);

  const desc = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');
  const nativeSetter = desc && desc.set;
  let filledCount = 0;
  let finalLen = 0;

  for (const ta of textareas) {
    let maxLen = 100;
    const attrMax = parseInt(ta.getAttribute('maxlength') || '', 10);
    if (!isNaN(attrMax) && attrMax > 0) {
      maxLen = attrMax;
    } else {
      const ph = ta.getAttribute('placeholder') || '';
      const m = ph.match(/(\d+)\s*[~\-至到]\s*(\d+)\s*个?字/);
      if (m) {
        const upper = parseInt(m[2], 10);
        if (!isNaN(upper) && upper >= 30) maxLen = upper;
      }
    }

    let textToFill = rawComment;
    if (textToFill.length > maxLen) {
      textToFill = textToFill.slice(0, maxLen);
    }

    try { ta.scrollIntoView({ block: 'center', behavior: 'instant' }); } catch (e) {}
    ta.focus();
    if (nativeSetter) {
      nativeSetter.call(ta, textToFill);
    } else {
      ta.value = textToFill;
    }
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    ta.dispatchEvent(new Event('change', { bubbles: true }));
    try {
      ta.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: textToFill }));
    } catch (e) {}
    ta.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, key: ' ' }));
    ta.blur();

    filledCount += 1;
    finalLen = ta.value.length;
  }

  return {
    textareaCount: textareas.length,
    filledCount,
    charCount: finalLen,
    preview: rawComment.slice(0, 32),
  };
})()
"""


def build_fill_reason_js(comment_text: str) -> str:
    """生成填写高分评价理由文本框的 JS（严格兼容 Vue/React/ElementUI/AntDesign）。"""
    return (
        _FILL_REASON_TEMPLATE.replace("__HELPERS__", _COMMON_HELPERS)
        .replace("__COMMENT_JSON__", json.dumps(comment_text, ensure_ascii=False))
    )


_CLICK_SUBMIT_TEMPLATE = r"""
(() => {
  __HELPERS__
  const mode = __MODE_JSON__;
  const btns = findSubmitButtons();
  if (!btns.length) {
    return { clicked: false, reason: '未找到提交按钮' };
  }

  let target = null;
  if (mode === 'anonymous') {
    target = btns.find(b => b.text === '匿名提交')
      || btns.find(b => /匿名/.test(b.text))
      || btns.find(b => b.text === '提交')
      || btns[0];
  } else {
    target = btns.find(b => b.text === '提交')
      || btns.find(b => !/匿名/.test(b.text))
      || btns[0];
  }

  try { target.el.scrollIntoView({ block: 'center', behavior: 'instant' }); } catch (e) {}
  target.el.click();
  return { clicked: true, buttonText: target.text };
})()
"""


def build_click_submit_js(submit_mode: str = "anonymous") -> str:
    """生成点击“匿名提交”或“提交”按钮的 JS。"""
    return (
        _CLICK_SUBMIT_TEMPLATE.replace("__HELPERS__", _COMMON_HELPERS)
        .replace("__MODE_JSON__", json.dumps(submit_mode, ensure_ascii=False))
    )


CLICK_CONFIRM_MODAL_JS = r"""
(() => {
  __HELPERS__
  const dialogSelectors = [
    '.el-message-box__wrapper',
    '.el-message-box',
    '.ant-modal-wrap',
    '.ant-modal-confirm',
    '.ivu-modal-wrap',
    '.layui-layer',
    '.swal2-container',
    '[role="dialog"]',
    '[role="alertdialog"]',
  ].join(',');

  const dialogs = Array.from(document.querySelectorAll(dialogSelectors)).filter(isElVisible);
  for (const dlg of dialogs) {
    const btns = Array.from(dlg.querySelectorAll('button, a, .el-button, .ant-btn, .layui-layer-btn0'));
    for (const btn of btns) {
      if (!isElVisible(btn) || btn.disabled) continue;
      const txt = cleanText(btn.innerText || btn.textContent);
      if (/^(确定|确认|提交|是的|好|好的|我知道了|OK|Confirm)$/i.test(txt)) {
        btn.click();
        return { clicked: true, buttonText: txt };
      }
    }
  }
  return { clicked: false };
})()
""".replace("__HELPERS__", _COMMON_HELPERS)


_OPEN_NEXT_TEMPLATE = r"""
(() => {
  __HELPERS__
  const skipSet = new Set(__SKIP_JSON__);
  const rows = findUnfinishedRows();

  if (!rows.length) {
    return { found: false, totalUnfinished: 0, reason: '当前页没有未完成课程' };
  }

  for (const { rowEl, badgeEl } of rows) {
    const rowText = cleanText(rowEl.innerText || rowEl.textContent);
    const clickableSelectors = 'a, button, [role="button"], [onclick], span, div';
    const rawEls = Array.from(rowEl.querySelectorAll(clickableSelectors));
    const candidates = [];

    for (const el of rawEls) {
      if (el === badgeEl || el.contains(badgeEl) || badgeEl.contains(el)) continue;
      if (!isElVisible(el) || el.disabled) continue;
      const txt = cleanText(el.innerText || el.textContent);
      if (!txt || txt.length > 24) continue;
      if (/^(未完成|已完成|已评|已评价|已提交|查看|取消|教学质量评价|思政课程教学质量评价|\d+天后结束|\d+小时后结束|今天结束)$/.test(txt)) continue;
      if (/^[0-9A-Za-z._-]+\.[0-9A-Za-z]+$/.test(txt)) continue;

      const style = window.getComputedStyle(el);
      const isNativeClickable = el.tagName === 'A' || el.tagName === 'BUTTON' || el.getAttribute('role') === 'button' || !!el.getAttribute('onclick');
      const isPointer = style.cursor === 'pointer';

      if (!isNativeClickable && !isPointer) continue;
      if (el.children.length > 2) continue;
      if (txt.length === 1 && !/评/.test(txt)) continue;

      const cls = String(el.className || '') + ' ' + String((el.parentElement && el.parentElement.className) || '');
      if (/done|finish|complete|disabled|evaluated|checked/i.test(cls) && !/unfinish|incomplete/i.test(cls)) continue;

      let priority = 10;
      if (/^(去评教|开始评教|进入评教|立即评教|评教|评价|填写)$/.test(txt)) {
        priority = 100;
      } else if (isNativeClickable) {
        priority = 80;
      } else if (isPointer) {
        const color = style.color || '';
        const isBlueish = /rgb\(\s*[0-8]?\d,\s*(?:9\d|1\d\d|2\d\d),\s*(?:1\d\d|2\d\d)/.test(color);
        priority = isBlueish ? 75 : 50;
      }

      candidates.push({ el, txt, priority });
    }

    if (!candidates.length) continue;
    candidates.sort((a, b) => b.priority - a.priority);

    const lines = (rowEl.innerText || '').split(/\n+/).map(cleanText).filter(Boolean);
    const courseName = lines.find(l => !/^(未完成|未评|待评|教学质量评价|思政课程教学质量评价|\d+天后结束|[0-9.\-]+)$/.test(l)) || rowText.slice(0, 24);

    for (const cand of candidates) {
      const key = `${courseName}||${cand.txt}`;
      if (skipSet.has(key)) continue;

      try { cand.el.scrollIntoView({ block: 'center', behavior: 'instant' }); } catch (e) {}
      cand.el.click();
      return {
        found: true,
        totalUnfinished: rows.length,
        key,
        courseName,
        targetText: cand.txt,
      };
    }
  }

  return {
    found: false,
    totalUnfinished: rows.length,
    reason: '当前页剩余未完成项均已尝试过或无可点击教师链接',
  };
})()
"""


def build_open_next_unfinished_js(skip_keys: list) -> str:
    """在评教列表页查找下一门“未完成”课程并点击教师链接或评教入口。"""
    return (
        _OPEN_NEXT_TEMPLATE.replace("__HELPERS__", _COMMON_HELPERS)
        .replace("__SKIP_JSON__", json.dumps(skip_keys, ensure_ascii=False))
    )


CLICK_REFRESH_OR_NEXT_PAGE_JS = r"""
(() => {
  __HELPERS__
  const nextBtns = Array.from(document.querySelectorAll('button, a, li')).filter(el => {
    if (!isElVisible(el)) return false;
    if (el.disabled || /disabled|is-disabled/i.test(String(el.className || ''))) return false;
    const t = cleanText(el.innerText || el.textContent);
    return /^(下一页|下页|>|›)$/.test(t) || /btn-next|ant-pagination-next/.test(String(el.className || ''));
  });
  for (const btn of nextBtns) {
    if (btn.getAttribute('aria-disabled') === 'true') continue;
    btn.click();
    return { action: 'next_page' };
  }
  return { action: 'none' };
})()
""".replace("__HELPERS__", _COMMON_HELPERS)


_TYPE_MENU_SEARCH_TEMPLATE = r"""
(() => {
  __HELPERS__
  const keyword = __KEYWORD_JSON__;

  function findSearchInput() {
    const inputs = Array.from(document.querySelectorAll('input')).filter(el => isElVisible(el) && !el.disabled && !el.readOnly);
    let inp = inputs.find(el => /菜单搜索|搜索菜单/.test(cleanText(el.getAttribute('placeholder') || el.getAttribute('aria-label') || '')));
    if (inp) return inp;
    inp = inputs.find(el => {
      const rect = el.getBoundingClientRect();
      const ph = cleanText(el.getAttribute('placeholder') || '');
      return rect.top < 120 && /搜索|search/i.test(ph);
    });
    return inp || null;
  }

  let inp = findSearchInput();
  if (!inp) {
    // 若“菜单搜索”是点击后展开输入框的触发区，先点击展开
    const trigger = Array.from(document.querySelectorAll('div, span, button, a, label')).find(el => {
      if (!isElVisible(el) || el.children.length > 2) return false;
      return /^菜单搜索$/.test(cleanText(el.innerText || el.textContent));
    });
    if (trigger) {
      trigger.click();
      inp = findSearchInput();
      if (!inp && document.activeElement && document.activeElement.tagName === 'INPUT') {
        inp = document.activeElement;
      }
    }
  }

  if (!inp) {
    return { ok: false, reason: '未找到右上角“菜单搜索”输入框' };
  }

  inp.focus();
  inp.click();
  const desc = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
  const nativeSetter = desc && desc.set;
  if (nativeSetter) {
    nativeSetter.call(inp, keyword);
  } else {
    inp.value = keyword;
  }
  inp.dispatchEvent(new Event('input', { bubbles: true }));
  inp.dispatchEvent(new Event('change', { bubbles: true }));
  try {
    inp.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: keyword }));
  } catch (e) {}
  inp.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'a' }));
  inp.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, key: 'a' }));

  const rect = inp.getBoundingClientRect();
  return {
    ok: true,
    value: inp.value,
    x: Math.round(rect.left + rect.width / 2),
    y: Math.round(rect.top + rect.height / 2),
  };
})()
"""


def build_type_menu_search_js(keyword: str = "学生总结性评教") -> str:
    """在右上角“菜单搜索”框内输入目标菜单关键词触发下拉搜索。"""
    return (
        _TYPE_MENU_SEARCH_TEMPLATE.replace("__HELPERS__", _COMMON_HELPERS)
        .replace("__KEYWORD_JSON__", json.dumps(keyword, ensure_ascii=False))
    )


_CLICK_MENU_RESULT_TEMPLATE = r"""
(() => {
  __HELPERS__
  const keyword = __KEYWORD_JSON__;
  const allEls = Array.from(document.querySelectorAll('a, li, div, span, p, button, [role="option"]'));
  const matches = [];

  for (const el of allEls) {
    if (!isElVisible(el)) continue;
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') continue;
    const txt = cleanText(el.innerText || el.textContent);
    if (!txt || txt.length > 40) continue;
    if (!txt.includes(keyword)) continue;

    // 排除面包屑“您的当前位置”
    const parentTxt = cleanText((el.parentElement && el.parentElement.innerText) || '');
    if (/您的当前位置/.test(parentTxt)) continue;

    // 过滤包含过多子节点的容器，只留叶子或条目节点
    if (el.querySelectorAll('li, a, tr').length > 1) continue;

    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    let score = 0;
    if (txt === keyword) score += 100;
    else score += 60;

    // 处于下拉联想菜单/弹出层中的优先级最高
    const inDropdown = !!el.closest(
      '.el-autocomplete-suggestion, .el-select-dropdown, .ant-select-dropdown, .ivu-select-dropdown, .dropdown-menu, [role="listbox"], [class*="search"], [class*="suggest"], [class*="result"], [class*="popover"], [class*="dropdown"], [class*="menu"]'
    );
    if (inDropdown) score += 80;
    if (el.tagName === 'A' || el.tagName === 'LI' || el.tagName === 'BUTTON' || el.getAttribute('role') === 'option') score += 40;
    if (style.cursor === 'pointer') score += 30;
    // 下拉结果一般出现在顶部搜索框下方或页面上中部
    if (rect.top >= 30 && rect.top <= 600) score += 15;
    // 越靠叶子节点（子元素越少）越精准
    score -= el.children.length * 5;

    matches.push({ el, txt, score });
  }

  if (!matches.length) {
    return { clicked: false, reason: '暂未出现“' + keyword + '”下拉搜索结果' };
  }

  matches.sort((a, b) => b.score - a.score);
  const best = matches[0];
  try { best.el.scrollIntoView({ block: 'center', behavior: 'instant' }); } catch (e) {}
  best.el.click();
  // 若点击的是高亮 <span>/<em>，同时尝试触发其最近可点击父项
  const parentClickable = best.el.closest('a, li, button, [role="option"]');
  if (parentClickable && parentClickable !== best.el) {
    try { parentClickable.click(); } catch (e) {}
  }

  return { clicked: true, text: best.txt, score: best.score };
})()
"""


def build_click_menu_search_result_js(keyword: str = "学生总结性评教") -> str:
    """点击搜索下拉结果中的“学生总结性评教”。"""
    return (
        _CLICK_MENU_RESULT_TEMPLATE.replace("__HELPERS__", _COMMON_HELPERS)
        .replace("__KEYWORD_JSON__", json.dumps(keyword, ensure_ascii=False))
    )

