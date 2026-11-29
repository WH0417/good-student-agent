/* Short microphone recordings are transcribed by the loopback service. */
(() => {
  'use strict';
  const { t } = window.workbenchI18n;

  const fields = 'textarea, input:not([type]), input[type="text"], input[type="search"]';
  const formats = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'];
  const recordingLimit = 29000;
  const maxBytes = 4 * 1024 * 1024;
  let active = null;

  function microphone() {
    const namespace = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(namespace, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(namespace, 'path');
    path.setAttribute('d', 'M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4m-4 0h8');
    svg.append(path);
    return svg;
  }

  function label(button, title, phase = '') {
    button.setAttribute('aria-label', title);
    button.title = title;
    button.dataset.phase = phase;
    button.setAttribute('aria-pressed', String(phase === 'recording'));
  }

  function release(session) {
    clearTimeout(session.timer);
    for (const track of session.stream?.getTracks() || []) track.stop();
  }

  function finish(session) {
    release(session);
    if (active === session) active = null;
    if (active?.button !== session.button) label(session.button, t('语音输入'));
  }

  function cancel() {
    if (!active) return;
    const session = active;
    session.cancelled = true;
    session.controller.abort();
    if (session.recorder?.state === 'recording') session.recorder.stop();
    finish(session);
  }

  function stop(session) {
    if (session.recorder?.state !== 'recording') return;
    label(session.button, t('正在转写'), 'working');
    session.recorder.stop();
    release(session);
  }

  function insert(session, text) {
    const { field, start, end, original } = session;
    // Preserve edits made while the server was transcribing.
    const unchanged = field.value === original;
    const from = unchanged ? start : field.selectionStart ?? field.value.length;
    const to = unchanged ? end : field.selectionEnd ?? from;
    if (field.maxLength >= 0) text = text.slice(0, Math.max(0, field.maxLength - field.value.length + to - from));
    if (!text) throw new Error(t('已达到输入长度上限。'));
    field.focus();
    field.setRangeText(text, from, to, 'end');
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }

  async function start(field, button, token, notify) {
    if (active?.field === field) {
      if (active.recorder?.state === 'recording') stop(active);
      else if (!active.recorder) cancel();
      return;
    }
    cancel();
    const mimeType = formats.find(type => window.MediaRecorder?.isTypeSupported(type));
    if (!navigator.mediaDevices?.getUserMedia || !mimeType) {
      notify(t('此浏览器无法使用录音功能。'), true);
      return;
    }
    const original = field.value;
    const session = { field, button, original, start: field.selectionStart ?? original.length,
      end: field.selectionEnd ?? original.length, controller: new AbortController() };
    active = session;
    label(button, t('正在申请麦克风权限'), 'working');
    notify(t('使用麦克风在本机转写。再次点击停止。'));
    try {
      session.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (session.cancelled || !field.isConnected) { finish(session); return; }
      const recorder = new MediaRecorder(session.stream, { mimeType, audioBitsPerSecond: 64000 });
      session.recorder = recorder;
      const chunks = [];
      recorder.addEventListener('dataavailable', event => {
        if (event.data.size) chunks.push(event.data);
      });
      recorder.addEventListener('error', () => {
        if (active === session) { cancel(); notify(t('录音失败，请检查麦克风。'), true); }
      }, { once: true });
      recorder.addEventListener('stop', async () => {
        release(session);
        if (session.cancelled || !field.isConnected) return;
        try {
          const audio = new Blob(chunks, { type: recorder.mimeType || mimeType });
          if (!audio.size) throw new Error(t('未录到语音，请重试。'));
          if (audio.size > maxBytes) throw new Error(t('录音太大，请缩短后重试。'));
          const response = await fetch('/api/dictation', { method: 'POST', credentials: 'same-origin',
            headers: { 'X-Session-Token': token(), 'Content-Type': audio.type }, body: audio, signal: session.controller.signal });
          const data = await response.json();
          if (!response.ok || data.ok === false) throw new Error(data.error?.message || data.error || t('转写失败。'));
          const text = (data.data?.text || '').trim();
          if (!text) throw new Error(t('未识别到语音，请重试。'));
          if (field.isConnected && !session.cancelled) insert(session, text);
        } catch (error) {
          if (!session.cancelled) notify(error.message || t('转写失败。'), true);
        } finally { finish(session); }
      }, { once: true });
      recorder.start();
      label(button, t('停止录音'), 'recording');
      session.timer = setTimeout(() => stop(session), recordingLimit);
    } catch (error) {
      if (!session.cancelled) {
        notify(error.name === 'NotAllowedError' ? t('浏览器未允许使用麦克风。')
          : error.name === 'NotFoundError' ? t('未检测到麦克风。') : t('麦克风无法使用。'), true);
      }
      finish(session);
    }
  }

  function setup(token, notify) {
    function mount(field) {
      if (field.closest('.dictation-field') || field.hidden) return;
      const wrapper = document.createElement('span');
      wrapper.className = 'dictation-field';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'dictation-button';
      label(button, t('语音输入'));
      button.append(microphone());
      button.addEventListener('click', event => {
        event.preventDefault();
        if (!field.disabled && !field.readOnly) start(field, button, token, notify);
      });
      field.replaceWith(wrapper);
      wrapper.append(field, button);
    }
    function inspect(node) {
      if (!(node instanceof Element) || !node.isConnected) return;
      if (node.matches(fields)) mount(node);
      else node.querySelectorAll(fields).forEach(mount);
    }
    inspect(document.body);
    new MutationObserver(records => {
      if (active && !active.field.isConnected) cancel();
      for (const record of records) record.addedNodes.forEach(inspect);
    }).observe(document.body, { childList: true, subtree: true });
    window.addEventListener('pagehide', cancel);
    document.addEventListener('close', event => {
      if (active && event.target.contains(active.field)) cancel();
    }, true);
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && active) { event.preventDefault(); cancel(); }
    });
  }

  function refreshLabels() {
    for (const button of document.querySelectorAll('.dictation-button')) label(button, t('语音输入'));
  }
  window.workbenchDictation = { setup, cancel, refreshLabels, isActive: () => Boolean(active) };
})();
