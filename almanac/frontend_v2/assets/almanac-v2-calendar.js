(() => {
  const data = JSON.parse(document.querySelector('#calendar-data').textContent);
  const weekdays = document.querySelector('[data-calendar-weekdays]');
  const days = document.querySelector('[data-calendar-days]');
  const agenda = document.querySelector('[data-calendar-matches]');
  const undated = document.querySelector('[data-calendar-undated]');
  const monthHeading = document.querySelector('#calendar-month');
  const dateHeading = document.querySelector('#calendar-date');
  const countHeading = document.querySelector('[data-calendar-count]');
  const mobile = window.matchMedia('(max-width: 760px)');

  function parseDate(iso) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(iso || '')) return null;
    const date = new Date(iso);
    return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === iso ? date : null;
  }

  function today() {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    }).formatToParts(new Date());
    const fields = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
    return parseDate(`${fields.year}-${fields.month}-${fields.day}`) || parseDate(data.today);
  }

  let selected = parseDate(new URLSearchParams(location.search).get('date')) || today();

  function node(tag, className, content) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (content) element.textContent = content;
    return element;
  }

  function dateKey(date) {
    return date.toISOString().slice(0, 10);
  }

  function offsetDate(date, daysToAdd) {
    const result = new Date(date);
    result.setUTCDate(result.getUTCDate() + daysToAdd);
    return result;
  }

  function matchCount(count, zh) {
    return zh ? `${count} 场比赛` : `${count} ${count === 1 ? 'match' : 'matches'}`;
  }

  function matchList(matches, language) {
    const list = node('ul', 'calendar-matches');
    const zh = language === 1;
    for (const match of matches) {
      const row = node('li');
      const link = node('a', 'calendar-match');
      link.href = `events/${encodeURIComponent(match.slug)}.html`;
      link.append(
        node('span', 'calendar-match-meta', [match.time || (zh ? '时间待定' : 'Time TBC'), match.event[language], match.round[language]].filter(Boolean).join(' · ')),
        node('strong', 'calendar-match-title', match.players.map((player) => player[language]).join(' – ')),
        node('span', 'calendar-match-status', [match.score === '—' ? '' : match.score, match.status[language]].filter(Boolean).join(' · ')),
      );
      row.append(link);
      list.append(row);
    }
    return list;
  }

  function render() {
    const zh = document.documentElement.dataset.lang === 'zh';
    const language = Number(zh);
    const locale = zh ? 'zh-CN' : 'en-GB';
    const month = selected.getUTCMonth();
    const first = new Date(selected);
    first.setUTCDate(1);
    const last = new Date(first);
    last.setUTCMonth(month + 1, 0);
    const leading = (first.getUTCDay() + 6) % 7;
    const slots = Math.ceil((leading + last.getUTCDate()) / 7) * 7;
    const start = offsetDate(first, -leading);
    const selectedKey = dateKey(selected);
    const todayKey = dateKey(today());
    const format = (options) => new Intl.DateTimeFormat(locale, { timeZone: 'UTC', ...options });
    const fullDate = format({ dateStyle: 'full' });
    const weekdayFormat = format({ weekday: 'short' });
    monthHeading.textContent = format({ year: 'numeric', month: 'long' }).format(selected);

    weekdays.replaceChildren(...Array.from({ length: 7 }, (_, index) => {
      const heading = node('th', '', weekdayFormat.format(offsetDate(start, index)));
      heading.scope = 'col';
      return heading;
    }));

    const weeks = [];
    for (let index = 0; index < slots; index += 1) {
      if (index % 7 === 0) weeks.push(node('tr'));
      const date = offsetDate(start, index);
      const key = dateKey(date);
      const matches = data.days[key] || [];
      const cell = node('td', date.getUTCMonth() !== month ? 'calendar-adjacent' : '');
      const button = node('button', 'calendar-day');
      button.type = 'button';
      button.dataset.day = key;
      button.setAttribute('aria-pressed', String(key === selectedKey));
      button.setAttribute('aria-label', `${fullDate.format(date)}, ${matchCount(matches.length, zh)}`);
      if (key === todayKey) button.setAttribute('aria-current', 'date');
      button.append(node('span', 'calendar-number', String(date.getUTCDate())));

      if (matches.length) {
        button.append(node('span', 'calendar-day-count', matchCount(matches.length, zh)));
        for (const match of matches.slice(0, 3)) {
          const label = [match.time, match.players.map((player) => player[language]).join(' – ')].join(' ');
          const preview = node('span', 'calendar-match-preview', label);
          preview.title = label;
          button.append(preview);
        }
        if (matches.length > 3) {
          button.append(node('span', 'calendar-day-more', zh ? `另有 ${matches.length - 3} 场` : `+${matches.length - 3} more`));
        }
      }
      cell.append(button);
      weeks.at(-1).append(cell);
    }
    days.replaceChildren(...weeks);

    const matches = data.days[selectedKey] || [];
    dateHeading.textContent = fullDate.format(selected);
    countHeading.textContent = matchCount(matches.length, zh);
    agenda.replaceChildren(matches.length ? matchList(matches, language) : node('p', 'calendar-empty', zh ? '这一天没有比赛。' : 'No matches on this day.'));
    if (undated) undated.replaceChildren(matchList(data.undated, language));
  }

  function select(date, action) {
    selected = date;
    const key = dateKey(date);
    const url = new URL(location.href);
    url.searchParams.set('date', key);
    history.replaceState(null, '', url);
    render();
    trackEvent('calendar-browse', { action, date: key });
  }

  function changeMonth(delta) {
    const month = new Date(selected);
    month.setUTCDate(1);
    month.setUTCMonth(month.getUTCMonth() + delta);
    if (month.getUTCFullYear() < 1000 || month.getUTCFullYear() > 9999) return;
    select(month, delta < 0 ? 'previous-month' : 'next-month');
  }

  document.querySelector('[data-calendar-prev]').addEventListener('click', () => changeMonth(-1));
  document.querySelector('[data-calendar-next]').addEventListener('click', () => changeMonth(1));
  document.querySelector('[data-calendar-today]').addEventListener('click', () => select(today(), 'today'));
  days.addEventListener('click', (event) => {
    const button = event.target.closest('[data-day]');
    if (!button) return;
    const date = parseDate(button.dataset.day);
    if (!date) return;
    select(date, 'select-day');
    if (mobile.matches) {
      dateHeading.focus();
    } else {
      days.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
    }
  });
  document.addEventListener('almanac:language-change', render);
  render();
})();
