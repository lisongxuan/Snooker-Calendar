const root = document.documentElement;
const titleEn = document.title;
const formatLocale = () => root.dataset.lang === 'zh' ? 'zh-CN' : 'en-GB';

function localize() {
  const zh = root.dataset.lang === 'zh';
  root.lang = zh ? 'zh-Hans' : 'en';
  document.title = zh ? root.dataset.titleZh : titleEn;
  document.querySelectorAll('[data-label-en]').forEach((element) => {
    element.setAttribute('aria-label', zh ? element.dataset.labelZh : element.dataset.labelEn);
  });
  document.querySelectorAll('[data-placeholder-en]').forEach((element) => {
    element.placeholder = zh ? element.dataset.placeholderZh : element.dataset.placeholderEn;
  });
  const timeOptions = {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
  };
  const matchFormatter = new Intl.DateTimeFormat(formatLocale(), timeOptions);
  const snapshotFormatter = new Intl.DateTimeFormat(formatLocale(), { ...timeOptions, year: 'numeric' });
  document.querySelectorAll('[data-local-time]').forEach((element) => {
    const date = new Date(element.dateTime);
    const formatter = element.dataset.localTime === 'snapshot' ? snapshotFormatter : matchFormatter;
    if (!Number.isNaN(date.getTime())) element.textContent = formatter.format(date);
  });
}

function searchKey(value) {
  const folds = { ł: 'l', ø: 'o', đ: 'd', ð: 'd', ß: 'ss', æ: 'ae', œ: 'oe', þ: 'th', ı: 'i' };
  return value.normalize('NFKC').normalize('NFKD').toLowerCase()
    .replace(/[łøđðßæœþı]/g, (character) => folds[character])
    .replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

function setUpDirectory(section) {
  const input = section.querySelector('input[type=search]');
  if (!input) return;

  const rows = Array.from(section.querySelectorAll('[data-player-key]'));
  const ranked = rows.filter((row) => row.dataset.ranked === 'true');
  const defaultRows = ranked.length ? ranked : rows;
  const empty = section.querySelector('[data-empty]');
  const toggle = section.querySelector('[data-expand-rankings]');
  const previewSize = 16;
  let expanded = false;

  function render() {
    const query = searchKey(input.value).split(' ').filter(Boolean);
    const matches = query.length
      ? rows.filter((row) => query.every((part) => row.dataset.playerKey.includes(part)))
      : defaultRows;
    const canExpand = toggle && !query.length && matches.length > previewSize;
    const visibleRows = new Set(canExpand && !expanded ? matches.slice(0, previewSize) : matches);
    rows.forEach((row) => { row.hidden = !visibleRows.has(row); });
    empty.hidden = matches.length !== 0;
    if (toggle) {
      toggle.hidden = !canExpand;
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.querySelector('[data-expand-label]').hidden = expanded;
      toggle.querySelector('[data-collapse-label]').hidden = !expanded;
    }
  }

  input.addEventListener('input', render);
  toggle?.addEventListener('click', () => {
    expanded = !expanded;
    render();
    const target = expanded
      ? defaultRows[previewSize].querySelector('.player-name')
      : section.querySelector('#directory-heading');
    target.focus();
  });
  render();
}

const directory = document.querySelector('[data-directory]');
if (directory) setUpDirectory(directory);
const events = document.querySelector('[data-events]');
const eventSearch = events?.querySelector('input[type=search]');
if (eventSearch) {
  const cards = Array.from(events.querySelectorAll('[data-event-key]'));
  const empty = events.querySelector('[data-event-empty]');
  const details = events.querySelector('details');
  const summary = details.querySelector('summary');
  eventSearch.addEventListener('input', () => {
    const query = searchKey(eventSearch.value).split(' ').filter(Boolean);
    cards.forEach((card) => {
      card.hidden = !query.every((part) => card.dataset.eventKey.includes(part));
    });
    empty.hidden = cards.some((card) => !card.hidden);
    summary.hidden = query.length > 0;
    details.open = query.length > 0;
  });
}
localize();

document.querySelector('[data-language-toggle]').addEventListener('click', () => {
  root.dataset.lang = root.dataset.lang === 'zh' ? 'en' : 'zh';
  try {
    localStorage.setItem('sa-lang', root.dataset.lang);
  } catch {
    // The in-page language toggle also works without storage.
  }
  localize();
  document.dispatchEvent(new Event('almanac:language-change'));
});

const status = document.querySelector('[data-copy-status]');
const dialog = document.querySelector('[data-copy-dialog]');
const manual = dialog.querySelector('input');
let feedbackTimer;
let copyTrigger;
dialog.addEventListener('close', () => copyTrigger?.focus());

document.addEventListener('click', async (event) => {
  const link = event.target.closest('[data-copy-url]');
  if (!link || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
  event.preventDefault();
  try {
    await navigator.clipboard.writeText(link.href);
    status.textContent = root.dataset.lang === 'zh' ? '已复制日历链接' : 'Calendar link copied';
    clearTimeout(feedbackTimer);
    feedbackTimer = setTimeout(() => { status.textContent = ''; }, 2800);
  } catch {
    if (typeof dialog.showModal !== 'function') {
      window.prompt(root.dataset.lang === 'zh' ? '复制日历链接' : 'Copy calendar link', link.href);
      return;
    }
    copyTrigger = link;
    manual.value = link.href;
    if (!dialog.open) dialog.showModal();
    manual.focus();
    manual.select();
  }
});
