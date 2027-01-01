// Enhance the static directory in place. All report links come from the publisher.
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const results = byId('results');
  const search = byId('search');
  const project = byId('project');
  const directory = byId('projects');
  const pages = byId('pages');
  const scope = byId('scope');
  const views = byId('views');
  const perPage = 18;
  const perProject = 3;
  // Preserve the chosen overview when opening a single project and returning.
  let projectView = false;
  const dates = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'UTC', weekday: 'long', month: 'short', day: 'numeric', year: 'numeric'
  });
  const shortDates = new Intl.DateTimeFormat('en-GB', {timeZone: 'UTC', dateStyle: 'medium'});

  function element(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  }

  const links = [...directory.querySelectorAll('a[data-key]')];
  const labels = new Map(links.map(a => [a.dataset.key, a.querySelector('span').textContent]));
  const tones = new Map(links.map(a => [a.dataset.key, a.dataset.tone || 'neutral']));
  const groups = [...results.querySelectorAll('.project-group')];
  if (groups.length > 1) project.options[0].textContent = 'All ' + groups.length + ' projects';
  const recency = new Map(groups.map((g, i) => [g.dataset.project, i]));
  const reports = [];
  for (const group of groups) {
    const key = group.dataset.project;
    for (const row of group.querySelectorAll('li')) {
      const time = row.querySelector('time');
      const title = row.querySelector('.title').textContent;
      const date = new Date(time.dateTime);
      const valid = Number.isFinite(date.getTime());
      const day = valid ? dates.format(date) : 'Date unavailable';
      let clock = time.textContent, stamp = clock;
      if (valid) {
        time.title = time.textContent;
        time.setAttribute('aria-label', time.textContent);
        clock = date.toISOString().slice(11, 16);
        stamp = shortDates.format(date) + ' · ' + clock + ' UTC';
      }
      const chip = element('a', labels.get(key));
      chip.className = 'chip';
      chip.dataset.key = key;
      chip.dataset.tone = tones.get(key);
      row.prepend(chip);
      reports.push({key, row, day, chip, time, clock, stamp, rank: Number(row.dataset.rank),
                    match: (title + ' ' + labels.get(key)).toLocaleLowerCase()});
    }
  }
  reports.sort((a, b) => a.rank - b.rank);

  function url(key, query, page = 1, projects = projectView) {
    const params = new URLSearchParams();
    if (key.startsWith('p:')) params.set('project', key.slice(2));
    if (key === 'u:') params.set('uncategorized', '1');
    if (projects) params.set('view', 'projects');
    if (query) params.set('search', query);
    if (page > 1) params.set('page', page);
    const hash = params.toString();
    return location.pathname + location.search + (hash ? '#' + hash : '');
  }

  function showDirectory(key, query) {
    for (const item of [scope, project.parentElement]) {
      item.dataset.tone = tones.get(key) || 'neutral';
      item.classList.toggle('filtered', !!key);
    }
    for (const link of links) {
      link.href = url(link.dataset.key, query);
      if (link.dataset.key === key) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    project.querySelector('[data-missing]')?.remove();
    if (!labels.has(key)) {
      const label = key === 'u:' ? 'Uncategorized (no project)' : key.slice(2);
      const option = new Option(label + ' (0)', key);
      option.dataset.missing = 'true';
      project.add(option);
    }
    project.value = key;
  }

  function showPages(key, query, page, last, grouped) {
    pages.replaceChildren();
    pages.setAttribute('aria-label', grouped ? 'Project pages' : 'Report pages');
    pages.hidden = last === 1;
    if (last === 1) return;

    function link(n, text) {
      const valid = n >= 1 && n <= last;
      const item = element(valid ? 'a' : 'span', text);
      if (valid) {
        item.href = url(key, query, n);
        item.dataset.page = String(n);
      } else item.setAttribute('aria-disabled', 'true');
      return item;
    }
    const numbers = element('div', '');
    let previous = 0;
    for (let n = 1; n <= last; n++) {
      if (last > 7 && n !== 1 && n !== last && Math.abs(page - n) > 1) continue;
      if (previous + 1 !== n) numbers.append('…');
      const item = link(n, String(n));
      item.setAttribute('aria-label', 'Page ' + n);
      if (n === page) item.setAttribute('aria-current', 'page');
      numbers.append(item);
      previous = n;
    }
    pages.append(link(page - 1, '← Previous'), numbers,
                 element('span', page + ' of ' + last), link(page + 1, 'Next →'));
  }

  function timeline(items, key, query) {
    const view = document.createDocumentFragment();
    let day, list;
    for (const report of items) {
      if (day !== report.day) {
        day = report.day;
        list = document.createElement('ul');
        view.append(element('h3', day), list);
      }
      report.chip.hidden = !!key;
      report.chip.href = url(report.key, query);
      report.time.textContent = report.clock;
      list.append(report.row);
    }
    return view;
  }

  function byProject(matches) {
    // Insertion order puts the project with the newest matching report first.
    const buckets = new Map();
    for (const report of matches) {
      if (!buckets.has(report.key)) buckets.set(report.key, []);
      buckets.get(report.key).push(report);
    }
    return [...buckets.values()];
  }

  function projectSections(groups, query) {
    const view = document.createDocumentFragment();
    for (const group of groups) {
      const key = group[0].key;
      const heading = document.createElement('h3');
      const link = element('a', '');
      link.dataset.key = key;
      link.href = url(key, query);
      const chip = element('span', labels.get(key));
      chip.className = 'chip';
      chip.dataset.tone = tones.get(key);
      const count = group.length;
      const noun = query ? (count === 1 ? 'match' : 'matches') : (count === 1 ? 'report' : 'reports');
      link.append(chip, element('span', (count > perProject ? 'All ' : '') + count + ' ' + noun + ' →'));
      heading.append(link);
      const list = document.createElement('ul');
      for (const report of group.slice(0, perProject)) {
        report.chip.hidden = true;
        report.time.textContent = report.stamp;
        list.append(report.row);
      }
      view.append(heading, list);
    }
    return view;
  }

  function render() {
    const params = new URLSearchParams(location.hash.slice(1));
    const key = params.has('project') ? 'p:' + params.get('project') :
      params.get('uncategorized') === '1' ? 'u:' : '';
    projectView = params.get('view') === 'projects';
    const grouped = !key && projectView;
    const query = params.get('search') || '';
    const needle = query.toLocaleLowerCase();
    const matches = reports.filter(r => (!key || r.key === key) && r.match.includes(needle));
    const items = grouped ? byProject(matches) : matches;
    const last = Math.max(1, Math.ceil(items.length / perPage));
    const page = Math.max(1, Math.min(last, Math.trunc(Number(params.get('page')) || 1)));
    const start = (page - 1) * perPage;
    const end = Math.min(items.length, start + perPage);

    if (search.value !== query) search.value = query;
    byId('clear-search').hidden = !query;
    byId('clear').hidden = !key;
    byId('clear').textContent = query ? 'Clear filters' : 'All projects';
    views.hidden = !!key;
    for (const link of views.children) {
      const projects = link.dataset.view === 'projects';
      link.href = url('', query, 1, projects);
      if (projects === grouped) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    scope.textContent = key ? labels.get(key) || 'Unknown project' :
      grouped ? 'Reports by project' : query ? 'Search results' : 'Latest reports';
    document.title = (key || query || grouped ? scope.textContent + ' · ' : '') + 'Report library';
    showDirectory(key, query);
    const range = last > 1 ? (start + 1) + '–' + end + ' of ' : '';
    const unit = grouped ? 'project' : 'report';
    byId('count').textContent = range + items.length + ' ' + unit + (items.length === 1 ? '' : 's');
    byId('empty').hidden = matches.length !== 0;
    const visible = items.slice(start, end);
    results.classList.toggle('grouped', grouped);
    results.classList.toggle('timeline', !key && !grouped);
    results.replaceChildren(grouped ? projectSections(visible, query) : timeline(visible, key, query));
    showPages(key, query, page, last, grouped);
  }

  function navigate(href, replace = false) {
    const current = location.pathname + location.search + location.hash;
    if (href !== current) {
      if (replace) history.replaceState(null, '', href);
      else history.pushState(null, '', href);
    }
    render();
  }

  byId('sort').addEventListener('change', event => {
    const items = links.slice(1);
    if (event.target.value === 'recent') {
      items.sort((a, b) => recency.get(a.dataset.key) - recency.get(b.dataset.key));
    } else if (event.target.value === 'size') {
      items.sort((a, b) => Number(b.lastElementChild.textContent) - Number(a.lastElementChild.textContent));
    }
    directory.append(...items);
  });
  project.addEventListener('change', () => navigate(url(project.value, search.value)));
  search.addEventListener('input', () => navigate(url(project.value, search.value), true));
  byId('clear-search').addEventListener('click', () => {
    navigate(url(project.value, ''), true);
    search.focus();
  });
  byId('clear').addEventListener('click', () => {
    navigate(url('', ''));
    search.focus();
  });
  document.addEventListener('click', event => {
    if (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    const link = event.target.closest('a');
    if (!link) return;
    if (link.matches('.skip, footer a')) {
      // Avoid replacing a shared filter with a local jump fragment.
      event.preventDefault();
      const target = link.matches('.skip') ? byId('feed') : document.querySelector('h1 a');
      target.focus({preventScroll: true});
      target.scrollIntoView();
    } else if (link.matches('a[data-key], a[data-page], a[data-view]')) {
      event.preventDefault();
      navigate(link.getAttribute('href'));
      if (!link.hasAttribute('data-view')) scope.focus({preventScroll: true});
      if (scope.getBoundingClientRect().top < 0) window.scrollTo(0, 0);
    }
  });
  document.addEventListener('keydown', event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if (event.key === '/' && !event.target.matches('input, select')) {
      event.preventDefault();
      search.focus();
      search.select();
    } else if (event.key === 'Escape' && event.target === search) {
      event.preventDefault();
      if (search.value) byId('clear-search').click();
      else search.blur();
    }
  });
  window.addEventListener('popstate', render);
  window.addEventListener('hashchange', render);
  render();
  document.documentElement.classList.add('interactive');
})();
