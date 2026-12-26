'use strict';
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];

for (const field of $$('[data-timezone]')) {
  field.value = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
}
for (const form of $$('[data-confirm]')) {
  form.addEventListener('submit', event => {
    if (!confirm(form.dataset.confirm)) event.preventDefault();
  });
}

// ---------- setting a goal ----------
const category = $('[data-category]');
if (category) {
  const custom = $('[data-custom-category]'), field = $('input', custom);
  const showCustom = () => {
    const other = category.value === 'Other';
    custom.hidden = !other;
    field.required = other;
    field.disabled = !other;
  };
  category.addEventListener('change', showCustom);
  // The browser can restore an earlier choice when someone comes back to the page.
  addEventListener('pageshow', showCustom);
}

// ---------- typing the goal ----------
const oath = $('[data-oath]');
if (oath) {
  const box = $('#typed'), hint = $('#hint'), line = $('.wish-line');
  const wish = line.dataset.wish, button = $('[data-submit]');
  const progress = $('[data-progress]');  // the compass turns north as you type
  let inputs = 0, last = '';

  // Same rules as typing_check.py: case, spacing and curly quotes don't matter.
  const normal = text => text.normalize('NFC').replace(/[‘’]/g, "'").replace(/[“”]/g, '"')
    .trim().split(/\s+/).join(' ').toLowerCase();
  const letters = text => window.Intl && Intl.Segmenter
    ? [...new Intl.Segmenter().segment(text)].map(part => part.segment) : [...text];
  const wishLetters = letters(wish);

  const say = (text, bad) => {
    hint.textContent = text;
    hint.classList.toggle('bad', bad);
  };
  const refuse = event => {
    event.preventDefault();
    say('No pasting. Your goal only counts when you type it.', true);
  };
  for (const type of ['paste', 'drop']) box.addEventListener(type, refuse);
  for (const type of ['copy', 'dragstart', 'contextmenu']) {
    line.addEventListener(type, event => event.preventDefault());
  }

  // Phone keyboards add a whole word at a time when you swipe or tap a
  // suggestion, which is fine. Several words at once is a paste or dictation.
  const manyWords = text => /\S\s+\S/.test(text || '');
  box.addEventListener('beforeinput', event => {
    const pasted = /^insertFrom(Paste|Drop|Yank)/.test(event.inputType);
    if (event.cancelable && (pasted || (!event.isComposing && manyWords(event.data)))) refuse(event);
  });

  const show = () => {
    const typed = normal(box.value) + (/\S\s+$/.test(box.value) ? ' ' : '');
    let count = 0, lit = '';
    while (count < wishLetters.length) {
      const next = wishLetters.slice(0, count + 1).join('').toLowerCase().normalize('NFC')
        .replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, ' ');
      if (!typed.startsWith(next)) break;
      lit = next;
      count++;
    }
    $('.lit').textContent = wishLetters.slice(0, count).join('');
    $('.rest').textContent = wishLetters.slice(count).join('');
    const done = normal(box.value) === normal(wish);
    progress.style.setProperty('--p', done ? 1 : count / wishLetters.length);
    const wrong = !done && typed.length > lit.length;
    button.disabled = !done;
    say(done ? 'Ready to save.' : wrong ? 'Check the last letter you typed.'
      : 'Every word by hand. Pasting is switched off.', wrong);
  };

  box.addEventListener('input', event => {
    // Catches keyboards that don't let a page cancel the insert beforehand.
    const grown = box.value.length - last.length;
    if (grown > 0 && box.value.startsWith(last) && manyWords(box.value.slice(last.length))) {
      box.value = last;
      say('One word at a time. Your goal only counts when you type it.', true);
      return;
    }
    last = box.value;
    inputs++;
    oath.elements.inputs.value = inputs;
    show(event);
  });
  box.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) {
      // A goal written on several lines can be typed on several lines too.
      if (!button.disabled || !wish.includes('\n')) event.preventDefault();
      if (!button.disabled) oath.requestSubmit();
    }
  });
  oath.addEventListener('submit', () => { button.disabled = true; });
  // Coming back with the browser's Back button must not refill the box.
  addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  box.value = '';
  button.disabled = true;
  box.focus();
}

// ---------- reminders ----------
const statusLine = $('[data-push-status]');
if (statusLine) setUpReminders();

async function setUpReminders() {
  const on = $('[data-push-on]'), off = $('[data-push-off]'), test = $('[data-push-test]');
  const ask = $('[data-push-ask]');
  const say = text => { statusLine.textContent = text; };
  const post = async (url, body = {}) => {
    const reply = await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': $('meta[name=csrf-token]').content},
      body: JSON.stringify(body),
    });
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw new Error(data.error || 'Something went wrong. Try again.');
    return data;
  };
  const display = subscribed => {
    on.hidden = subscribed;
    if (off) off.hidden = !subscribed;
    if (test) test.hidden = !subscribed;
    if (off) say(subscribed ? 'Reminders are on for this device.' : 'Reminders are off on this device.');
  };

  const apple = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
    if (ask) { ask.hidden = false; on.hidden = true; }
    say(apple ? 'To get reminders on iPhone or iPad, tap Share, then Add to Home Screen, and open NorthStar from there.'
      : isSecureContext ? "This browser can't show reminders. Try Chrome, Edge or Firefox."
        : 'Reminders need a secure (https) address.');
    return;
  }
  const worker = await navigator.serviceWorker.register('/sw.js');
  const current = await worker.pushManager.getSubscription();
  if (current && Notification.permission === 'granted') {
    // Tie this browser to whoever is signed in now.
    await post('/push/subscribe', current.toJSON()).then(() => display(true), error => say(error.message));
    return;
  }
  if (ask) ask.hidden = false;
  display(false);
  if (Notification.permission === 'denied') {
    on.hidden = true;
    say("Notifications are blocked. Allow them for this site in your browser's settings.");
  }

  on.addEventListener('click', async () => {
    on.disabled = true;
    try {
      if (await Notification.requestPermission() !== 'granted') {
        throw new Error("Notifications weren't allowed, so reminders are still off.");
      }
      await navigator.serviceWorker.ready;
      const key = await (await fetch('/push/key')).json();
      const raw = atob(key.key.replace(/-/g, '+').replace(/_/g, '/'));
      const made = await worker.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: Uint8Array.from(raw, letter => letter.charCodeAt(0)),
      });
      await post('/push/subscribe', made.toJSON());
      display(true);
      if (ask) say('Reminders are on.');
    } catch (error) {
      say(error.message);
    }
    on.disabled = false;
  });
}

for (const button of $$('[data-push-test], [data-push-off]')) {
  button.addEventListener('click', async () => {
    const headers = {'Content-Type': 'application/json', 'X-CSRFToken': $('meta[name=csrf-token]').content};
    button.disabled = true;
    try {
      if ('pushTest' in button.dataset) {
        const reply = await fetch('/push/test', {method: 'POST', headers, body: '{}'});
        const {sent} = await reply.json();
        statusLine.textContent = sent ? 'Sent. It should appear in a few seconds.'
          : "It couldn't be sent. Turn reminders off and on again.";
      } else {
        const worker = await navigator.serviceWorker.ready;
        const made = await worker.pushManager.getSubscription();
        if (made) {
          await fetch('/push/unsubscribe', {method: 'POST', headers, body: JSON.stringify({endpoint: made.endpoint})});
          await made.unsubscribe();
        }
        location.reload();
      }
    } catch {
      statusLine.textContent = 'Something went wrong. Try again.';
    }
    button.disabled = false;
  });
}
