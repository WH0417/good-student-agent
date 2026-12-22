/* Recognize mathematical notation in existing notes, without changing stored text.
 * Explicit TeX, Markdown links and code are handled by the reader before this step. */
(() => {
  'use strict';

  const functions = new Set('ln log lg exp sqrt sin cos tan cot max min lim det argmin argmax sign sigmoid softmax Ent Gain Gini Gini_index Var Cov'.split(' '));
  const metrics = /^(?:TPR?|FPR?|TN|FN|PR|JC|RI|FM|DI|DBI|AUC|MSE|RMSE|MAE|SSE|RSS|SST|SSR|ACC|MinPts|avg|dcen)$/;
  const relation = /^(?:[=≈∝≠≤≥<>]|>=|<=|!=)$/;
  // SI symbols and combinations are units only after a quantity in a relation.
  const unit = /^(?:°[CF]?|[fpnµμmcdhkMGT]?(?:mol|kat|rad|Hz|Pa|Wb|lm|lx|Bq|Gy|Sv|cd|[mgKsANJWCVFSTHLlΩ])|min|h|eV|atm|bar|cal)(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)?(?![A-Za-z0-9_])/u;
  const greek = /[Α-Ωα-ωϕϵℓ]/;
  const supers = '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵀᵗⁱʲᵏᵐⁿᵖʳˢᵘᵛʷˣʸᶻ';
  const subs = '₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ';
  const operators = {
    '−': '-', '－': '-', '＋': '+', '＝': '=', '／': '/', '＊': '*', '（': '(', '）': ')',
    '｜': '|', '∣': '|', '∥': '‖', '≤': '\\le ', '≥': '\\ge ', '≠': '\\ne ', '≈': '\\approx ',
    '→': '\\to ', '←': '\\leftarrow ', '∝': '\\propto ', '±': '\\pm ', '∞': '\\infty ',
    '∈': '\\in ', '∉': '\\notin ', '∩': '\\cap ', '∪': '\\cup ', '∇': '\\nabla ', '∂': '\\partial ',
    'Σ': '\\sum ', '∑': '\\sum ', '∏': '\\prod ', '∫': '\\int ', '×': '\\times ', '÷': '\\div ',
    '·': '\\cdot ', '*': '\\cdot ', '%': '\\%', '½': '\\frac{1}{2}', '¼': '\\frac{1}{4}', '¾': '\\frac{3}{4}',
    '√': '\\sqrt ', '⌊': '\\lfloor ', '⌋': '\\rfloor ', '⌈': '\\lceil ', '⌉': '\\rceil ',
    '‖': '\\Vert ', '′': "'", '…': '\\ldots ', '>=': '\\ge ', '<=': '\\le ', '!=': '\\ne ',
  };
  const open = { '(': ')', '[': ']', '{': '}', '⌊': '⌋', '⌈': '⌉' };
  const close = new Set(Object.values(open));
  const isOp = /^(?:[=+*/÷×·<>≈∝≠≤≥±∈∉∩∪←→,|-]|>=|<=|!=)$/;
  const command = /^\\(?:frac|dfrac|tfrac|sqrt|sum|prod|int|partial|nabla|infty|[a-zA-Z]*hat|bar|overline|vec|theta|alpha|beta|pi|sigma|Sigma|mu|eta|gamma|delta|lambda|phi|epsilon|omega|ell|cdot|times|div|leq?|geq?|neq?|mid|pm|approx|ldots|in|ln|log|lim|sin|cos|tan|exp|max|min|left|right|Vert|mathbb|mathbf|mathrm|operatorname|text|quad|[,!;|])$/;
  const token = /\\(?:[a-zA-Z]+|.)|Gini_index|[a-zA-Z]+|\d+(?:\.\d+)?|>=|<=|!=|[^\s]/gu;
  // Skip the entire literal, so that a suffix of a date, version or URL cannot
  // become a separate expression. Keep normal prose on either side eligible.
  const protectedText = /(?:https?:\/\/|www\.|[A-Za-z]:[\\/])[^\s，。；、）]+|(?:^|[\s（(])\/[A-Za-z][\w./-]*|\b[\w.-]+@[\w.-]+|\b\d{4}[-/.]\d{1,2}(?:[-/.]\d{1,2})?\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b(?:\d+\.){2,}\d+\b|\b[\w.-]+\.(?:py|sql|java|pptx?|pdf|docx?|txt|md|json|xlsx?|html?|js|css|sh|ipynb)\b|(?:\\?\$)[\w.]+|\b(?:[\w.-]+\/){2,}[\w.-]+/gi;

  function word(value) {
    return value.length === 1 || functions.has(value) || metrics.test(value)
      || /^(?:[wxyzuvWXQ][xyztvT]|[a-zA-Z][ijt]|[yw]f|[A-Z]v)$/.test(value);
  }
  function inRelation(value, prev, hasRelation, tail) {
    // Permit adjacent variables such as products and capitalized quantities
    // only in the immediate context of an equation, never in ordinary prose.
    if (!/^(?:[A-Za-z]{2,3}|[a-z]?[A-Z]{3,5})$/.test(value)) return false;
    if (/^\s*[=＝≈∝≠≤≥<>]/.test(tail)) return !/^[a-z]+$/.test(value);
    return hasRelation && (isOp.test(prev) || open[prev])
      && !/^\s*\(/.test(tail) && !/^(?:is|in|of|as|to|on|an|by|or|do|at|the|and|for|not|var|let|new)$/.test(value);
  }
  function atom(t) {
    if (functions.has(t)) {
      if (t === 'sqrt') return '\\sqrt ';
      if (/^(?:ln|log|exp|sin|cos|tan|cot|max|min|lim|det)$/.test(t)) return '\\' + t + ' ';
      if (t === 'Gini_index') return '\\mathrm{Gini}_{\\mathrm{index}}';
      return '\\operatorname{' + t + '}';
    }
    if (metrics.test(t) && t !== 'PR') return '\\mathrm{' + t + '}';
    if (/^\p{Script=Han}+$/u.test(t)) return '\\text{' + t + '}';
    if (t.startsWith('\\')) return t + ' ';
    return operators[t] ?? t;
  }

  // Fractions bind within a term. Keep ambiguous chained divisions in their
  // original order. A parenthesized numerator/denominator needs no extra fence.
  function renderTokens(tokens, batch) {
    let i = 0;
    function group(end, depth) {
      if (depth > 32) throw new Error('deep nesting');
      let result = '', parts = [];
      function operand(a) {
        return a.length === 1 && a[0].inside ? a[0].inside : a.map(p => p.tex).join('');
      }
      function flush() {
        const slash = parts.findIndex(p => p.tex === '/');
        if (slash > 0 && slash < parts.length - 1 && !parts.slice(slash + 1).some(p => p.tex === '/')) {
          result += '\\frac{' + operand(parts.slice(0, slash)) + '}{' + operand(parts.slice(slash + 1)) + '}';
        } else result += parts.map(p => p.tex).join('');
        parts = [];
      }
      while (i < tokens.length) {
        const t = tokens[i++];
        if (batch[i - 1].unit) {
          const [, symbol, power] = /^([^⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)(.*)$/u.exec(t);
          const base = symbol.replace('°', '^\\circ ').replace(/[µμ]/g, '\\mu ').replace('Ω', '\\Omega ');
          const exponent = power ? '^{' + power.normalize('NFKC').replaceAll('−', '-') + '}' : '';
          parts.push({tex: '\\,\\mathrm{' + base + '}' + exponent});
          continue;
        }
        if (t === end) { flush(); return result; }
        if (close.has(t)) throw new Error('unmatched group');
        if (open[t]) {
          const inside = group(open[t], depth + 1);
          if (t === '{') parts.push({ tex: '{' + inside + '}' });
          else if (parts.at(-1)?.tex === '\\sqrt ') parts[parts.length - 1] = { tex: '\\sqrt{' + inside + '}' };
          else parts.push({ tex: '\\left' + atom(t) + inside + '\\right' + atom(open[t]), inside: t === '(' ? inside : null });
        } else if (isOp.test(t) && t !== '/' && !(t === '-' && parts.at(-1)?.tex === '/')) {
          flush();
          result += atom(t);
        } else if (supers.includes(t) || subs.includes(t)) {
          const upper = supers.includes(t), alphabet = upper ? supers : subs;
          let run = t;
          while (i < tokens.length && alphabet.includes(tokens[i])) run += tokens[i++];
          parts.push({ tex: (upper ? '^' : '_') + '{' + run.normalize('NFKC').replaceAll('−', '-') + '}' });
        } else if (t === '^' || t === '_') {
          if (tokens[i] === '{') parts.push({ tex: t });
          else {
            const sign = tokens[i] === '-' ? tokens[i++] : '';
            if (!tokens[i]) throw new Error('missing script');
            if (tokens[i] === '(') {
              i++;
              parts.push({ tex: t + '{' + sign + group(')', depth + 1) + '}' });
            } else parts.push({ tex: t + '{' + sign + atom(tokens[i++]) + '}' });
          }
        } else if (t === '\u0302' || t === '\u0304') {
          const last = parts.pop();
          if (!last) throw new Error('missing accent base');
          // Combining marks modify the preceding letter, e.g. w times x-bar.
          const accent = t === '\u0302' ? '\\hat{' : '\\bar{';
          if (/^[a-zA-Z]{2,}$/.test(last.tex)) {
            parts.push({ tex: last.tex.slice(0, -1) + accent + last.tex.at(-1) + '}' });
          } else parts.push({ tex: accent + last.tex + '}' });
        } else if ((t === '新' || t === '旧') && greek.test(tokens[i-2])) {
          parts.push({ tex: '_{' + atom(t) + '}' });
        } else if (parts.at(-1)?.tex === '\\sqrt ') {
          parts[parts.length - 1] = { tex: '\\sqrt{' + atom(t) + '}' };
        } else if (/^\d+$/.test(t) && /^(?:[A-Za-z]|log)$/.test(tokens[i-2]) && tokens[i-3] !== '^') {
          parts.push({ tex: '_{' + t + '}' });
        } else if (t === 'β' && parts.at(-1)?.tex === 'F') parts.push({ tex: '_{\\beta}' });
        else {
          const space = /^(?:ln|log|exp|sin|cos|tan)$/.test(tokens[i - 2]) ? '\\,' : '';
          parts.push({ tex: space + atom(t) });
        }
      }
      if (end) throw new Error('unclosed group');
      flush();
      return result;
    }
    return group('', 0);
  }

  function recognizable(source, a, b, items) {
    const raw = source.slice(a, b), s = raw.replace(/\s+/g, '');
    if (!s || s.length > 1024 || /(?:==|=>|:=|\+\+|--|__|\.{2}|[=+*/^_-]$)/.test(s)) return false;
    if (/^[→←]|[→←]$/.test(s)) return false;
    if (supers.includes(items[0]) || subs.includes(items[0])) return false;
    // An isolated identifier assignment, member access or the unconsumed
    // tail of a code statement is insufficient evidence of a formula.
    if (/[A-Za-z0-9_.$]/.test(source[a-1] || '') && /[=＝]/.test(s)) return false;
    if (/(?:[\w$]\.|(?:[\w$]|\])\s*[+*/-]?=\s*)$/.test(source.slice(Math.max(0, a - 64), a))) return false;
    if (/^[A-Z]{2,}=(?:[A-Z]{2,}|[a-z]{2,}|-?\d+(?:\.\d+)?)$/.test(s) && !word(items[0])) return false;
    if (/^-[A-Za-z0-9]+$/.test(s) && /[\w-]/.test(source[a-1] || '')) return false;
    if (/^(?:C\+\+|[A-Z]-[A-Z]|[A-Za-z]\d+-\d+)$/.test(s)) return false;
    if (/^(?:\d+(?:-\d+)+|[A-Z]\/[A-Z]|[a-zA-Z]\+{1,2}|\d+[xX]\d+)$/.test(s)) return false;
    if (source[a-1] === '$' || source[b] === '$' || source[a-1] === '\\') return false;
    if (/\\[A-Za-z]/.test(raw)) return true;
    if (items.length === 1 && /^[A-Za-z]$/.test(s)) {
      return /(?:对|令|设|代入|变量|概率|参数|向量|系数|函数|样本|矩阵|记作|记为|权重|求)\s*$/.test(source.slice(Math.max(0, a - 12), a))
        || /^\s*(?:取对数|的导数|的梯度|的值|的平方|的取值)/.test(source.slice(b, b + 12));
    }
    if (greek.test(s) || /[∂∇∑∏‖∫ŷȳ\u0302\u0304]/.test(s) || items.some(t => supers.includes(t) || subs.includes(t))) return true;
    if (/^(?:ln|log|exp|sin|cos|tan|sqrt)\s+[\dA-Za-z]/.test(raw) || /^(?:[PpfFgGhHKRsEL]|[a-zA-Z]{2,})\(.+\)/.test(s)) return true;
    if (/^(?:[wxyzXWDvFh]\d+|\(.*,.+\))$/.test(s)) return true;
    if (/^[A-Za-z]+[-/][A-Za-z]+$/.test(s) && s.length > 3) return false;
    return items.length > 1 && /[=＝＋+*×·÷/／−－<>≤≥≈≠∝±√^_∈∩∪→←-]/.test(s) && /[a-zA-Z\d]/.test(s);
  }

  function scan(source) {
    const matches = [];
    if (!source || !/[A-Za-zΑ-ω∂∇∑∏‖√=＝×+*/÷−⁰-ₜ¹²³ŷȳ→←≤≥≈^]/.test(source)) return matches;
    if (/^\s*(?:[{[]\s*["']|(?:SELECT|UPDATE|INSERT|DELETE|CREATE|ALTER|DROP|SET|WHERE|FROM|JOIN|ORDER BY|def|import|return|const|var|let|class|if|for|while|export|echo)\s|#!)/i.test(source)) return matches;
    if (/^\s*[\w$.]+\s*=(?!=).*;\s*(?:[\w$.]+\s*=|$)/.test(source)) return matches;
    const visible = source.replace(protectedText, value => '。'.repeat(value.length));
    let seq = [], level = 0, unitEnd = 0, hasRelation = false;
    function finish() {
      const batch = seq;
      seq = []; level = 0; hasRelation = false;
      if (!batch.length || batch.length > 480) return;
      while (batch.length && /^[=+*/·,|]$/.test(batch[0].value)) batch.shift();
      while (batch.length && /^[=+*/·,-]$/.test(batch.at(-1).value)) batch.pop();
      if (!batch.length) return;
      const start = batch[0].start, end = batch.at(-1).end;
      const values = batch.map(item => item.value);
      if (!recognizable(source, start, end, values)) return;
      const raw = source.slice(start, end);
      try {
        // Commands in older material may already be TeX without delimiters.
        const tex = values.some(t => t.startsWith('\\')) ? raw : renderTokens(values, batch);
        if (tex) matches.push({start, end, tex});
      } catch { /* Unbalanced or uncertain notation stays literal. */ }
    }
    for (const match of visible.matchAll(token)) {
      const start = match.index, raw = match[0], end = start + raw.length;
      if (start < unitEnd) continue;
      const t = /^[−－＋＝／（）｜∣∥＊]$/.test(raw) ? operators[raw] : raw;
      const prev = seq.at(-1);
      if (hasRelation && prev && (/^\d/.test(prev.value) || (prev.value === '/' || prev.value === '·') && seq.at(-2)?.unit)) {
        const symbol = unit.exec(visible.slice(start, start + 32));
        if (symbol) {
          unitEnd = start + symbol[0].length;
          seq.push({start, end: unitEnd, value: symbol[0], unit: true});
          continue;
        }
      }
      // Preserve labels in probabilities such as P(A=晴|y=是). The label is
      // bounded by the arguments; never absorb Chinese prose after the group.
      if (level && /^\p{Script=Han}$/u.test(t) && prev && /^(?:[=|,(]|\p{Script=Han}+)$/u.test(prev.value)
          && /^\p{Script=Han}{1,12}\s*[=|｜∣,）)]/u.test(visible.slice(start, start + 16))) {
        if (/^\p{Script=Han}/u.test(prev.value)) { prev.value += t; prev.end = end; }
        else seq.push({start, end, value: t});
        continue;
      }
      const accepted = /^[a-zA-Z]/.test(t) ? word(t) || inRelation(t, prev?.value, hasRelation, visible.slice(end, end + 20))
        : t.startsWith('\\') ? command.test(t)
        : /^\d/.test(t) || greek.test(t) || supers.includes(t) || subs.includes(t)
          || open[t] || close.has(t) || isOp.test(t) || operators[t] || /^[_^%‖ŷȳ\u0302\u0304]$/.test(t)
          || (t === '新' || t === '旧') && prev && greek.test(prev.value);
      if (!accepted || (!level && (close.has(t) || t === ',' || t === '|' && !seq.length && !visible.slice(end).includes('|')))) {
        finish(); continue;
      }
      if (prev && start > prev.end && level === 0 && !isOp.test(t) && !isOp.test(prev.value)
          && !functions.has(prev.value) && !functions.has(t) && !prev.value.startsWith('\\')
          && !/^[½¼¾∑Σ∇∂√]$/.test(prev.value) && !open[t]) finish();
      if (relation.test(t)) hasRelation = true;
      if (open[t]) level++;
      if (close.has(t)) level--;
      if (t === 'ŷ' || t === 'ȳ') {
        seq.push({start, end, value: 'y'}, {start, end, value: t === 'ŷ' ? '\u0302' : '\u0304'});
      } else seq.push({start, end, value: t});
    }
    finish();
    return matches;
  }

  window.workbenchMath = {scan};
})();
