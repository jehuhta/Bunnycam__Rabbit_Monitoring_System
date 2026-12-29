    const themeSelect = document.querySelector('#theme-select');
    themeSelect.value = document.documentElement.dataset.theme;
    themeSelect.addEventListener('change', () => {
      document.documentElement.dataset.theme = themeSelect.value;
      try { localStorage.setItem('bunnycam-theme', themeSelect.value); } catch {}
    });
    const form = document.querySelector('#view-filters');
    const cardsElement = document.querySelector('#cards');
    const status = document.querySelector('#views-status');
    const today = {{ today|tojson }};
    const oldest = {{ oldest|tojson }};
    const yesterday = {{ yesterday|tojson }};
    const cameraLabels = new Map(Object.entries({{ cameras|tojson }}));
    const rabbitLabels = new Map([['aune', 'Aune'], ['dippi', 'Dippi']]);
    const storageKey = 'bunnycam-views-v1';
    const types = new Map([
      ['summary', 'Summary number'], ['breakdown', 'Breakdown chart'],
      ['comparison', 'Compare dates'], ['visits', 'Visit list'],
      ['line', 'Line chart'], ['scatter', 'Scatterplot'], ['pie', 'Pie chart'], ['bar', 'Grouped bar chart'],
    ]);
    const metrics = new Map([
      ['count', 'Visit count'], ['total', 'Total duration'], ['mean', 'Average duration'],
      ['median', 'Median duration'], ['longest', 'Longest visit'],
    ]);
    const gapMetrics = new Map([
      ['gap_mean', 'Average gap between visits'], ['gap_median', 'Median gap between visits'],
      ['gap_shortest', 'Shortest gap between visits'], ['gap_longest', 'Longest gap between visits'],
    ]);
    const chartMetrics = new Map([...metrics, ...gapMetrics]);
    const summaryMetrics = new Map([...chartMetrics, ['last_age', 'Time since last visit']]);
    const groups = new Map([
      ['day', 'Date'], ['hour', 'Hour of day'], ['rabbit', 'Rabbit'], ['box', 'Box'],
    ]);
    const defaults = [
      {type:'summary', metric:'count'}, {type:'summary', metric:'mean'},
      {type:'breakdown', metric:'count', group:'day'},
      {type:'comparison', metric:'count', dayA:yesterday, dayB:today, group:'total'},
    ];
    let cards = defaults;
    let visits = null;
    let loadError = false;
    let loading = false;
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey));
      if (Array.isArray(saved)) cards = saved.filter(card => card && types.has(card.type));
    } catch { /* The dashboard works without browser storage. */ }

    function element(tag, value) {
      const node = document.createElement(tag);
      if (value !== undefined) node.textContent = value;
      return node;
    }

    function options(select, choices) {
      for (const [value, label] of choices) select.add(new Option(label, value));
    }
    options(form.elements.box, cameraLabels);

    function storeCards() {
      try { localStorage.setItem(storageKey, JSON.stringify(cards)); } catch {}
    }

    function button(label, action) {
      const node = element('button', label);
      node.type = 'button';
      node.addEventListener('click', action);
      return node;
    }

    function control(text, input, parent) {
      const label = element('label', text);
      label.append(input);
      parent.append(label);
    }

    function cardSelect(parent, title, choices, card, key, fallback) {
      const select = element('select');
      options(select, choices);
      select.value = choices.has(card[key]) ? card[key] : fallback;
      card[key] = select.value;
      control(title, select, parent);
      select.addEventListener('change', () => {
        card[key] = select.value;
        storeCards();
        drawResults();
      });
    }

    function dateField(parent, title, card, key, fallback) {
      const input = element('input');
      input.type = 'date';
      input.min = oldest;
      input.max = today;
      input.value = card[key] || fallback;
      card[key] = input.value;
      control(title, input, parent);
      input.addEventListener('change', () => {
        card[key] = input.value;
        storeCards();
        drawResults();
      });
    }

    function timeframeControls(parent, card) {
      card.unit ??= card.lineUnit;
      const since = element('input');
      since.type = 'number';
      since.min = '1';
      since.step = '1';
      since.value = card.since ?? card.lineSince ?? 7;
      control('Since', since, parent);
      since.addEventListener('input', () => {
        card.since = since.value;
        storeCards();
        drawResults();
      });
      cardSelect(parent, 'Unit', new Map([
        ['hours', 'Hours'], ['days', 'Days'], ['weeks', 'Weeks'], ['months', 'Months'],
      ]), card, 'unit', 'days');
    }

    function renderCards() {
      cardsElement.replaceChildren();
      cards.forEach((card, index) => {
        const article = element('article');
        article.className = 'panel';
        article.dataset.index = index;
        applyCardSize(article, card);
        const header = element('div');
        header.className = 'row';
        const defaultName = types.get(card.type);
        const title = element('h3', card.name?.trim() || defaultName);
        header.append(title);
        const settings = element('details');
        settings.className = 'card-options';
        settings.open = card.optionsOpen === true;
        settings.append(element('summary', 'Card options'));
        settings.addEventListener('toggle', () => {
          card.optionsOpen = settings.open;
          storeCards();
        });
        const name = element('input');
        name.type = 'text';
        name.maxLength = 100;
        name.placeholder = defaultName;
        name.value = card.name ?? '';
        control('Card name', name, settings);
        name.addEventListener('input', () => {
          card.name = name.value.trim();
          title.textContent = card.name || defaultName;
          storeCards();
        });
        const actions = element('div');
        actions.className = 'card-actions';
        header.classList.add('card-handle');
        header.title = 'Drag this header to move the card';
        const grip = element('span', '⠿');
        grip.className = 'card-grip';
        grip.setAttribute('aria-hidden', 'true');
        header.append(grip);
        bindCardDrag(header, article, index);
        for (const [label, direction] of [['Move earlier', -1], ['Move later', 1]]) {
          const move = button(direction < 0 ? '↑' : '↓', () => {
            const target = index + direction;
            [cards[index], cards[target]] = [cards[target], cards[index]];
            storeCards();
            renderCards();
          });
          move.setAttribute('aria-label', label);
          move.title = label;
          move.disabled = index + direction < 0 || index + direction >= cards.length;
          actions.append(move);
        }
        actions.append(button('Remove', () => {
          cards.splice(index, 1);
          storeCards();
          renderCards();
        }));
        article.append(header, settings);
        if (card.type !== 'visits') {
          const fields = element('div');
          fields.className = 'fields';
          let choices = chartMetrics;
          let fallback = 'count';
          if (card.type === 'summary') choices = summaryMetrics;
          if (card.type === 'pie') choices = new Map([['count', 'Visit count'], ['total', 'Total duration']]);
          if (card.type === 'scatter') {
            choices = new Map([['duration', 'Observed duration'], ['gap', 'Time since previous visit']]);
            fallback = 'duration';
          }
          cardSelect(fields, card.type === 'scatter' ? 'Vertical axis' : 'Metric', choices, card, 'metric', fallback);
          if (['breakdown', 'bar', 'pie'].includes(card.type)) {
            cardSelect(fields, 'Group by', groups, card, 'group', 'day');
          }
          if (card.type === 'line' || card.type === 'scatter') timeframeControls(fields, card);
          if (card.type === 'line') {
            cardSelect(fields, 'Rabbits', new Map([
              ['inherit', 'Use visit filter'], ['both', 'Aune and Dippi'],
              ...rabbitLabels,
            ]), card, 'lineRabbit', 'inherit');
            const dots = element('input');
            dots.type = 'checkbox';
            dots.checked = card.lineDots !== false;
            control('Show dots', dots, fields);
            dots.addEventListener('change', () => {
              card.lineDots = dots.checked;
              storeCards();
              drawResults();
            });
          }
          if (card.type === 'comparison') {
            cardSelect(fields, 'Compare by', new Map([
              ['total', 'Whole day'], ['hour', 'Hour of day'],
              ['rabbit', 'Rabbit'], ['box', 'Box'],
            ]), card, 'group', 'total');
            dateField(fields, 'First date', card, 'dayA', yesterday);
            dateField(fields, 'Second date', card, 'dayB', today);
            const note = element('p', 'Uses these dates with the rabbit, box, daily hours, and duration filters above.');
            note.className = 'muted';
            settings.append(fields, note);
          } else {
            settings.append(fields);
          }
        }
        if (['summary', 'breakdown', 'bar', 'pie', 'visits'].includes(card.type)) {
          const useSince = element('input');
          useSince.type = 'checkbox';
          useSince.checked = card.useSince === true;
          control('Use a Since timeframe', useSince, settings);
          const timeframe = element('div');
          timeframe.className = 'fields';
          timeframe.hidden = !useSince.checked;
          timeframeControls(timeframe, card);
          settings.append(timeframe);
          useSince.addEventListener('change', () => {
            card.useSince = useSince.checked;
            timeframe.hidden = !useSince.checked;
            storeCards();
            drawResults();
          });
        }
        if (card.type === 'line' || card.type === 'scatter') {
          const invert = element('input');
          invert.type = 'checkbox';
          invert.checked = card.invertX === true;
          control('Invert X-axis', invert, settings);
          invert.addEventListener('change', () => {
            card.invertX = invert.checked;
            storeCards();
            drawResults();
          });
        }
        if (card.type === 'scatter') {
          const dotSize = element('input');
          dotSize.type = 'range';
          dotSize.min = '6';
          dotSize.max = '24';
          dotSize.value = card.dotSize ?? 12;
          const label = element('span', `Dot size · ${dotSize.value} px`);
          const control = element('label');
          control.append(label, dotSize);
          settings.append(control);
          dotSize.addEventListener('input', () => {
            card.dotSize = Number(dotSize.value);
            label.textContent = `Dot size · ${dotSize.value} px`;
            applyCardSize(article, card);
            storeCards();
          });
        }
        const scale = element('input');
        scale.type = 'range';
        scale.min = '60';
        scale.max = '150';
        scale.step = '5';
        scale.value = card.scale ?? 100;
        const scaleField = element('div');
        const scaleLabel = element('span', `Display scale · ${scale.value}%`);
        const scaleControl = element('label');
        scaleControl.append(scaleLabel, scale);
        scaleField.append(scaleControl);
        settings.append(scaleField);
        scale.addEventListener('input', () => {
          card.scale = Number(scale.value);
          scaleLabel.textContent = `Display scale · ${scale.value}%`;
          applyCardSize(article, card);
          storeCards();
        });
        const width = element('select');
        width.dataset.cardWidth = '';
        options(width, [['1', 'One column'], ['2', 'Two columns'], ['3', 'Full row']]);
        width.value = String(cardColumns(card));
        control('Card width', width, settings);
        width.addEventListener('change', () => {
          card.columns = Number(width.value);
          applyCardSize(article, card);
          storeCards();
        });
        const alignment = element('select');
        options(alignment, [['default', 'Default'], ['left', 'Left'], ['center', 'Center'], ['right', 'Right']]);
        alignment.value = card.align || 'default';
        control('Content alignment', alignment, settings);
        settings.append(actions);
        const result = element('div');
        result.className = 'result';
        result.classList.add('card-body');
        if (card.type === 'scatter') result.classList.add('scatter-body');
        function alignContent() {
          if (alignment.value === 'default') result.removeAttribute('data-align');
          else result.dataset.align = alignment.value;
        }
        alignContent();
        alignment.addEventListener('change', () => {
          card.align = alignment.value;
          alignContent();
          storeCards();
        });
        article.append(result);
        const resize = button('↘', () => {
          card.columns = (cardColumns(card) % columnCount()) + 1;
          applyCardSize(article, card);
          storeCards();
        });
        resize.className = 'card-resize';
        resize.title = 'Drag to resize, or click to change width';
        resize.setAttribute('aria-label', 'Change card size');
        bindCardResize(resize, article, result, card);
        article.append(resize);
        cardsElement.append(article);
      });
      drawResults();
    }

    function columnCount() {
      return getComputedStyle(cardsElement).gridTemplateColumns.split(' ').length;
    }

    function cardColumns(card) {
      return Math.max(1, Math.min(3, Number(card.columns) || (card.type === 'visits' ? 3 : 1)));
    }

    function applyCardSize(article, card) {
      const columns = cardColumns(card);
      article.dataset.columns = columns;
      article.style.setProperty('--card-columns', columns);
      const width = article.querySelector('[data-card-width]');
      if (width) width.value = String(columns);
      const scale = Math.min(150, Math.max(60, Number(card.scale) || 100)) / 100;
      article.style.setProperty('--visual-scale', scale);
      if (card.type === 'scatter') {
        article.style.setProperty('--scatter-dot-size', `${Math.min(24, Math.max(6, Number(card.dotSize) || 12))}px`);
      }
      if (card.height) article.style.setProperty('--card-height', `${card.height}px`);
    }

    function bindCardDrag(handle, article, index) {
      let drag = null;

      function targetAt(x, y) {
        const board = cardsElement.getBoundingClientRect();
        if (x < board.left - 10 || x > board.right + 10 ||
            y < board.top - 10 || y > board.bottom + 10) return null;
        let nearest = null;
        let distance = Infinity;
        for (const candidate of cardsElement.children) {
          const rect = candidate.getBoundingClientRect();
          const dx = Math.max(rect.left - x, 0, x - rect.right);
          const dy = Math.max(rect.top - y, 0, y - rect.bottom);
          const offset = Math.hypot(dx, dy);
          if (offset < distance) {
            nearest = candidate;
            distance = offset;
          }
        }
        return nearest;
      }

      handle.addEventListener('pointerdown', event => {
        if (event.button !== 0 || drag) return;
        drag = {id:event.pointerId, x:event.clientX, y:event.clientY, target:null, ghost:null};
        handle.setPointerCapture(event.pointerId);
      });
      handle.addEventListener('pointermove', event => {
        if (drag?.id !== event.pointerId) return;
        const {clientX:x, clientY:y} = event;
        if (!drag.ghost) {
          if (Math.hypot(x - drag.x, y - drag.y) < 5) return;
          drag.ghost = element('div', handle.querySelector('h3').textContent);
          drag.ghost.className = 'card-drag-preview';
          drag.ghost.setAttribute('aria-hidden', 'true');
          document.body.append(drag.ghost);
          article.setAttribute('data-moving', '');
        }
        drag.ghost.style.transform = `translate(${x + 12}px, ${y + 12}px)`;
        drag.target?.removeAttribute('data-drop');
        drag.target = targetAt(x, y);
        if (drag.target !== article) drag.target?.setAttribute('data-drop', '');
      });
      function end(event, cancelled) {
        if (drag?.id !== event.pointerId) return;
        const target = !cancelled && drag.ghost ? targetAt(event.clientX, event.clientY) : null;
        drag.target?.removeAttribute('data-drop');
        drag.ghost?.remove();
        article.removeAttribute('data-moving');
        drag = null;
        if (target && target !== article) {
          const destination = Number(target.dataset.index);
          const [card] = cards.splice(index, 1);
          cards.splice(destination, 0, card);
          storeCards();
          renderCards();
        }
      }
      handle.addEventListener('pointerup', event => end(event, false));
      handle.addEventListener('pointercancel', event => end(event, true));
      handle.addEventListener('lostpointercapture', event => end(event, true));
    }

    function bindCardResize(handle, article, result, card) {
      let drag = null;
      let moved = false;
      handle.addEventListener('pointerdown', event => {
        if (event.button !== 0 || drag) return;
        moved = false;
        const columns = columnCount();
        drag = {
          id:event.pointerId, x:event.clientX, y:event.clientY,
          columns, startColumns:Math.min(columns, cardColumns(card)),
          height:result.offsetHeight,
          oldColumns:card.columns, oldHeight:card.height,
        };
        handle.setPointerCapture(drag.id);
      });
      handle.addEventListener('pointermove', event => {
        if (drag?.id !== event.pointerId) return;
        const x = event.clientX - drag.x;
        const y = event.clientY - drag.y;
        if (!moved && Math.hypot(x, y) < 6) return;
        moved = true;
        if (drag.columns > 1) {
          const columnsMoved = Math.sign(x) * Math.floor(Math.abs(x) / 40);
          card.columns = columnsMoved === 0
            ? drag.oldColumns
            : Math.max(1, Math.min(drag.columns, drag.startColumns + columnsMoved));
        }
        if (Math.abs(y) >= 6) card.height = Math.min(800, Math.max(70, drag.height + y));
        applyCardSize(article, card);
      });
      function end(event, cancelled) {
        if (drag?.id !== event.pointerId) return;
        if (cancelled) {
          card.columns = drag.oldColumns;
          card.height = drag.oldHeight;
          article.style.removeProperty('--card-height');
          applyCardSize(article, card);
        } else if (moved) storeCards();
        drag = null;
      }
      handle.addEventListener('pointerup', event => end(event, false));
      handle.addEventListener('pointercancel', event => end(event, true));
      handle.addEventListener('lostpointercapture', event => end(event, true));
      handle.addEventListener('click', event => {
        if (moved && event.detail) event.stopImmediatePropagation();
      }, true);
    }

    function duration(seconds) {
      seconds = Math.round(seconds);
      const days = Math.floor(seconds / 86400);
      const hours = Math.floor(seconds % 86400 / 3600);
      const minutes = Math.floor(seconds % 3600 / 60);
      return [days && `${days}d`, hours && `${hours}h`, minutes && `${minutes}m`, `${seconds % 60}s`].filter(Boolean).join(' ');
    }

    function format(value, metric) {
      if (value === null) return '—';
      return metric === 'count' ? String(value) : duration(value);
    }

    function aggregate(rows, metric) {
      if (metric === 'count') return rows.length;
      if (metric === 'last_age') {
        const latestEnd = rows.reduce((latest, visit) => Math.max(latest, visit.endTime), -Infinity);
        return Number.isFinite(latestEnd) ? Math.max(0, (Date.now() - latestEnd) / 1000) : null;
      }
      const isGap = gapMetrics.has(metric);
      const values = rows.map(visit => isGap ? visit.gapSeconds : visit.duration_seconds).filter(Number.isFinite);
      const total = values.reduce((sum, value) => sum + value, 0);
      if (metric === 'total') return total;
      if (!values.length) return null;
      if (metric === 'mean' || metric === 'gap_mean') return total / values.length;
      if (metric === 'longest' || metric === 'gap_longest') return values.reduce((longest, value) => Math.max(longest, value), 0);
      if (metric === 'gap_shortest') return values.reduce((shortest, value) => Math.min(shortest, value), Infinity);
      values.sort((a, b) => a - b);
      const middle = Math.floor(values.length / 2);
      return values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2;
    }

    function filterVisits(filter) {
      return visits.filter(visit => {
        const clock = visit.start_at.slice(11, 16);
        const overnight = filter.start && filter.end && filter.start > filter.end;
        const withinHours = overnight
          ? clock >= filter.start || clock <= filter.end
          : (!filter.start || clock >= filter.start) && (!filter.end || clock <= filter.end);
        return withinHours
          && (!filter.rabbit || visit.rabbit_id === filter.rabbit)
          && (!filter.box || visit.device_id === filter.box)
          && (!filter.minimum || visit.duration_seconds >= Number(filter.minimum))
          && (!filter.maximum || visit.duration_seconds <= Number(filter.maximum));
      });
    }

    // Track the latest end per rabbit across boxes. Overlapping visits have
    // a zero gap and cannot move that rabbit’s previous end backward.
    function withVisitGaps(rows) {
      const previousEnds = new Map();
      return [...rows].sort((a, b) => Date.parse(a.start_at) - Date.parse(b.start_at)).map(visit => {
        const start = Date.parse(visit.start_at);
        const endTime = start + visit.duration_seconds * 1000;
        const previous = previousEnds.get(visit.rabbit_id);
        previousEnds.set(visit.rabbit_id, Math.max(endTime, previous ?? endTime));
        return {
          ...visit,
          endTime,
          gapSeconds:previous === undefined ? null : Math.max(0, (start - previous) / 1000),
        };
      });
    }

    function inDates(visit, from, through) {
      const day = visit.start_at.slice(0, 10);
      return (!from || day >= from) && (!through || day <= through);
    }

    function bucketName(visit, group) {
      if (group === 'hour') return visit.start_at.slice(11, 13) + ':00';
      if (group === 'rabbit') return rabbitLabels.get(visit.rabbit_id) || visit.rabbit_id;
      if (group === 'box') return cameraLabels.get(visit.device_id) || visit.device_id;
      return visit.start_at.slice(0, 10);
    }

    function buckets(rows, group) {
      const result = new Map();
      for (const row of rows) {
        const key = bucketName(row, group);
        if (!result.has(key)) result.set(key, []);
        result.get(key).push(row);
      }
      return result;
    }

    const barTooltip = element('div');
    barTooltip.className = 'bar-tooltip';
    barTooltip.hidden = true;
    barTooltip.setAttribute('aria-hidden', 'true');
    document.body.append(barTooltip);

    function hideBarTooltip() {
      barTooltip.hidden = true;
    }

    function showChartTooltip(label, rect) {
      barTooltip.textContent = label;
      barTooltip.hidden = false;
      const {offsetWidth:width, offsetHeight:height} = barTooltip;
      const centered = rect.left + (rect.width - width) / 2;
      const left = Math.max(8, Math.min(window.innerWidth - width - 8, centered));
      const top = rect.top >= height + 12 ? rect.top - height - 8 : rect.bottom + 8;
      barTooltip.style.left = `${left}px`;
      barTooltip.style.top = `${Math.max(8, Math.min(window.innerHeight - height - 8, top))}px`;
    }

    function bindBarTooltip(bar, label) {
      const show = () => showChartTooltip(label, bar.getBoundingClientRect());
      bar.tabIndex = 0;
      bar.setAttribute('role', 'img');
      bar.setAttribute('aria-label', label);
      bar.addEventListener('pointerenter', show);
      bar.addEventListener('pointerleave', hideBarTooltip);
      bar.addEventListener('focus', show);
      bar.addEventListener('blur', hideBarTooltip);
      bar.addEventListener('keydown', event => {
        if (event.key === 'Escape') hideBarTooltip();
      });
    }
    window.addEventListener('scroll', hideBarTooltip, true);
    window.addEventListener('resize', hideBarTooltip);

    function bars(result, entries, metric, scale = entries.reduce((max, entry) => Math.max(max, entry.value || 0), 1)) {
      const list = element('div');
      list.setAttribute('role', 'list');
      for (const {label, value, second, rabbit} of entries) {
        const row = element('div');
        row.className = 'bar-row';
        row.setAttribute('role', 'listitem');
        const track = element('div');
        track.className = 'bar-track';
        bindBarTooltip(track, `${label} · ${value === null ? 'No data' : format(value, metric)}`);
        const fill = element('div');
        fill.className = second ? 'bar-fill second-day' : 'bar-fill';
        if (rabbit) fill.dataset.rabbit = rabbit;
        fill.style.width = `${(value || 0) / scale * 100}%`;
        track.append(fill);
        row.append(element('span', label), track, element('strong', format(value, metric)));
        list.append(row);
      }
      result.append(list);
    }

    function showVisits(result, rows) {
      const table = element('table');
      const heading = table.createTHead().insertRow();
      for (const label of ['Started', 'Rabbit', 'Box', 'Observed duration']) {
        const cell = element('th', label);
        cell.scope = 'col';
        heading.append(cell);
      }
      const body = table.createTBody();
      for (const visit of [...rows].reverse()) {
        const row = body.insertRow();
        const started = row.insertCell();
        const label = visit.time_label;
        if (visit.start_capture_id) {
          const link = element('a', label);
          const query = new URLSearchParams({device:visit.device_id});
          link.href = `/annotate/${encodeURIComponent(visit.start_capture_id)}?${query}`;
          started.append(link);
        } else started.textContent = label;
        row.insertCell().textContent = rabbitLabels.get(visit.rabbit_id) || visit.rabbit_id;
        row.insertCell().textContent = cameraLabels.get(visit.device_id) || visit.device_id;
        row.insertCell().textContent = duration(visit.duration_seconds);
      }
      result.append(table);
    }

    function rabbitSeries(rows, selectedRabbit) {
      const rabbits = selectedRabbit ? [selectedRabbit] : [...rabbitLabels.keys()];
      return rabbits.map(rabbit => ({
        rabbit,
        label:rabbitLabels.get(rabbit),
        rows:rows.filter(visit => visit.rabbit_id === rabbit),
      }));
    }

    function rabbitKey(result, series) {
      const key = element('div');
      key.className = 'rabbit-key';
      for (const {rabbit, label} of series) {
        const name = element('span', label);
        name.dataset.rabbit = rabbit;
        key.append(name);
      }
      result.append(key);
    }

    function groupedBarChart(result, series, group, metric) {
      const byRabbit = series.map(item => ({...item, groups:buckets(item.rows, group)}));
      const keys = [...new Set(byRabbit.flatMap(item => [...item.groups.keys()]))].sort();
      const values = keys.map(key => byRabbit.map(item => aggregate(item.groups.get(key) || [], metric)));
      const peak = values.flat().reduce((max, value) => Math.max(max, value ?? 0), 0);
      const step = Math.max(1, Math.ceil(peak / 4));
      const ceiling = step * 4;

      const heading = element('div');
      heading.className = 'grouped-bar-heading';
      heading.append(element('strong', chartMetrics.get(metric)));
      rabbitKey(heading, series);

      const chart = element('div');
      chart.className = 'grouped-bar-chart';
      chart.setAttribute('role', 'group');
      chart.setAttribute('aria-label', `${chartMetrics.get(metric)} by ${groups.get(group)}`);

      const axis = element('div');
      axis.className = 'grouped-bar-axis';
      axis.setAttribute('aria-hidden', 'true');
      for (let tick = 4; tick >= 0; tick--) axis.append(element('span', format(step * tick, metric)));

      const scroll = element('div');
      scroll.className = 'grouped-bar-scroll';
      const plot = element('div');
      plot.className = 'grouped-bar-plot';
      plot.style.setProperty('--bar-groups', keys.length);
      keys.forEach((key, index) => {
        const cluster = element('div');
        cluster.className = 'grouped-bar-cluster';
        const columns = element('div');
        columns.className = 'grouped-bar-columns';
        byRabbit.forEach(({rabbit, label}, seriesIndex) => {
          const value = values[index][seriesIndex];
          const bar = element('div');
          bar.className = 'grouped-bar-column';
          bar.dataset.rabbit = rabbit;
          bar.style.height = `${100 * (value ?? 0) / ceiling}%`;
          bindBarTooltip(bar, `${key} · ${label} · ${value === null ? 'No data' : format(value, metric)}`);
          columns.append(bar);
        });
        const label = element('span', key);
        label.className = 'grouped-bar-category';
        cluster.append(columns, label);
        plot.append(cluster);
      });
      scroll.append(plot);
      chart.append(axis, scroll);
      result.append(heading, chart);
    }

    function pieCards(result, series, group, metric) {
      const caption = element('p', `${metrics.get(metric)} by ${groups.get(group).toLowerCase()}`);
      caption.className = 'chart-caption';
      result.append(caption);
      const grid = element('div');
      grid.className = 'pie-grid';
      for (const {rabbit, label, rows} of series) {
        const section = element('section');
        section.dataset.rabbit = rabbit;
        section.append(element('h4', label));
        const values = [...buckets(rows, group)].sort(([a], [b]) => a.localeCompare(b))
          .map(([name, matches]) => ({name, value:aggregate(matches, metric)}))
          .filter(item => item.value > 0);
        const total = values.reduce((sum, item) => sum + item.value, 0);
        if (!total) {
          section.append(element('p', 'No values to chart.'));
        } else {
          const pie = element('div');
          pie.className = 'pie';
          pie.setAttribute('aria-hidden', 'true');
          const legend = element('ul');
          legend.className = 'pie-list';
          let offset = 0;
          const slices = values.map(({name, value}, index) => {
            const shade = Math.round(100 - (index / Math.max(1, values.length - 1)) * 70);
            const color = `color-mix(in srgb, var(--series-color) ${shade}%, var(--panel))`;
            const end = offset + value / total * 100;
            const slice = `${color} ${offset}% ${end}%`;
            offset = end;
            const detail = `${name} · ${format(value, metric)} · ${(value / total * 100).toFixed(1)}%`;
            const entry = element('li', `${name} · ${format(value, metric)}`);
            entry.style.setProperty('--swatch', color);
            legend.append(entry);
            return {slice, end, detail};
          });
          pie.style.background = `conic-gradient(${slices.map(item => item.slice).join(',')})`;
          pie.addEventListener('pointermove', event => {
            const rect = pie.getBoundingClientRect();
            const x = event.clientX - rect.left - rect.width / 2;
            const y = event.clientY - rect.top - rect.height / 2;
            if (Math.hypot(x, y) > rect.width / 2) {
              hideBarTooltip();
              return;
            }
            const position = (Math.atan2(x, -y) / (2 * Math.PI) + 1) % 1 * 100;
            const slice = slices.find(item => position < item.end) || slices.at(-1);
            showChartTooltip(slice.detail, {left:event.clientX, top:event.clientY, bottom:event.clientY, width:0});
          });
          pie.addEventListener('pointerleave', hideBarTooltip);
          section.append(pie, legend);
        }
        grid.append(section);
      }
      result.append(grid);
    }

    const hourMs = 3600000;
    const dayMs = 24 * hourMs;
    const visitDay = new Intl.DateTimeFormat('sv-SE', {
      timeZone: {{ timezone|tojson }}, year:'numeric', month:'2-digit', day:'2-digit',
    });

    function chartWindow(amount, unit, now) {
      const oldestTime = now - 30 * dayMs;
      const unitMs = {hours:hourMs, days:dayMs, weeks:7 * dayMs};
      let requestedStart = now - amount * unitMs[unit];
      if (unit === 'months') {
        if (amount > 2) requestedStart = oldestTime - dayMs;
        else {
          const month = new Date(now);
          const day = month.getUTCDate();
          // Move to the first before changing months so dates like March 31
          // can be clamped to the last day of the target month.
          month.setUTCDate(1);
          month.setUTCMonth(month.getUTCMonth() - amount);
          const lastDay = new Date(month);
          lastDay.setUTCMonth(lastDay.getUTCMonth() + 1, 0);
          month.setUTCDate(Math.min(day, lastDay.getUTCDate()));
          requestedStart = month.getTime();
        }
      }
      const start = Math.max(oldestTime, requestedStart);
      return {start, now, limited:requestedStart < oldestTime, hourly:now - start <= 2 * dayMs};
    }

    function cardWindow(card) {
      const amount = Number(card.since ?? card.lineSince ?? 7);
      const unit = card.unit || 'days';
      if (!Number.isSafeInteger(amount) || amount < 1) return null;
      const range = chartWindow(amount, unit, Date.now());
      const elapsed = amount === 1 ? unit.slice(0, -1) : unit;
      return {...range, label:range.limited ? 'Last 30 days available' : `Last ${amount} ${elapsed}`};
    }

    function withinWindow(rows, timeframe) {
      return rows.filter(visit => {
        const started = Date.parse(visit.start_at);
        return started >= timeframe.start && started <= timeframe.now;
      });
    }

    function lineChart(result, series, metric, window, showDots, invertX) {
      // Build a shared axis for all rabbits, including empty periods.
      // Short ranges use elapsed hours. Longer ranges use local calendar days.
      const periods = [];
      let keyFor;
      if (window.hourly) {
        const hours = Math.ceil((window.now - window.start) / hourMs);
        for (let index = 0; index < hours; index++) {
          const older = hours - index;
          periods.push({key:index, label:older === 1 ? 'Last hour' : `${older}h ago`});
        }
        keyFor = visit => Math.min(hours - 1, Math.floor((Date.parse(visit.start_at) - window.start) / hourMs));
      } else {
        const last = visitDay.format(window.now);
        const date = new Date(visitDay.format(window.start) + 'T00:00:00Z');
        while (date.toISOString().slice(0, 10) <= last) {
          const day = date.toISOString().slice(0, 10);
          periods.push({key:day, label:day.slice(5)});
          date.setUTCDate(date.getUTCDate() + 1);
        }
        keyFor = visit => visit.start_at.slice(0, 10);
      }
      const lines = series.map(({rabbit, label, rows}) => {
        const grouped = new Map();
        for (const visit of rows) {
          const key = keyFor(visit);
          if (!grouped.has(key)) grouped.set(key, []);
          grouped.get(key).push(visit);
        }
        return {rabbit, label, values:periods.map(({key}) => aggregate(grouped.get(key) || [], metric))};
      });
      const maximum = lines.flatMap(line => line.values).reduce((max, value) => Math.max(max, value || 0), 1);
      const chart = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      chart.setAttribute('viewBox', '0 0 400 180');
      chart.setAttribute('class', 'line-chart');
      chart.setAttribute('role', 'group');
      chart.setAttribute('aria-label', chartMetrics.get(metric) + (window.hourly ? ' by hour' : ' by day'));
      function draw(tag, attrs, parent = chart) {
        const node = document.createElementNS(chart.namespaceURI, tag);
        for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
        parent.append(node);
        return node;
      }
      const x = index => {
        if (periods.length === 1) return 206;
        const fraction = index / (periods.length - 1);
        return 66 + 316 * (invertX ? 1 - fraction : fraction);
      };
      const y = value => 145 - 124 * value / maximum;
      for (const value of [0, maximum / 2, maximum]) {
        const tick = y(value);
        draw('line', {x1:66, x2:382, y1:tick, y2:tick, class:'line-grid'});
        draw('text', {x:62, y:tick + 4, 'text-anchor':'end'}).textContent =
          metric === 'count' ? String(value) : duration(value);
      }
      const ticks = new Set([0, Math.floor((periods.length - 1) / 2), periods.length - 1]);
      for (const index of ticks) {
        draw('text', {x:x(index), y:169, 'text-anchor':'middle'}).textContent = periods[index].label;
      }
      for (const {rabbit, label, values} of lines) {
        const group = draw('g', {'data-rabbit':rabbit});
        let previous = null;
        values.forEach((value, index) => {
          // Break the line when a metric has no value for this period.
          if (value === null) {
            previous = null;
            return;
          }
          const point = [x(index), y(value)];
          if (previous) draw('line', {x1:previous[0], y1:previous[1], x2:point[0], y2:point[1], class:'line-series'}, group);
          previous = point;
          const name = `${label} · ${periods[index].label} · ${format(value, metric)}`;
          if (!showDots) {
            if ((index === 0 || values[index - 1] === null) &&
                (index === values.length - 1 || values[index + 1] === null)) {
              const mark = draw('line', {x1:point[0] - 4, x2:point[0] + 4, y1:point[1], y2:point[1], class:'line-series'}, group);
              draw('title', {}, mark).textContent = name;
            }
            return;
          }
          const dot = draw('circle', {cx:point[0], cy:point[1], r:4, tabindex:0, 'aria-label':name}, group);
          draw('title', {}, dot).textContent = name;
        });
      }
      rabbitKey(result, series);
      result.append(chart);
    }

    function scatter(result, rows, series, invertX, metric, timeframe) {
      rabbitKey(result, series);
      const valueFor = visit => metric === 'gap' ? visit.gapSeconds : visit.duration_seconds;
      const label = metric === 'gap' ? 'Time since previous visit' : 'Observed duration';
      const points = rows.filter(visit => Number.isFinite(valueFor(visit)));
      if (!points.length) {
        result.append(element('p', 'No previous matching visit in the available history.'));
        return;
      }
      const maximum = points.reduce((max, visit) => Math.max(max, valueFor(visit)), 1);
      const plot = element('div');
      plot.className = 'scatter';
      plot.setAttribute('role', 'group');
      plot.setAttribute('aria-label', 'Time before now versus ' + label.toLowerCase());
      const lookback = timeframe.now - timeframe.start;
      for (const visit of points) {
        // Each point links to the first frame for review. Manual visits have no frame.
        if (!visit.start_capture_id) continue;
        const dot = element('a');
        dot.dataset.rabbit = visit.rabbit_id;
        const position = (Date.parse(visit.start_at) - timeframe.start) / lookback * 100;
        dot.style.left = `${invertX ? 100 - position : position}%`;
        dot.style.bottom = `${valueFor(visit) / maximum * 100}%`;
        const query = new URLSearchParams({device:visit.device_id});
        dot.href = `/annotate/${encodeURIComponent(visit.start_capture_id)}?${query}`;
        dot.title = `${rabbitLabels.get(visit.rabbit_id)} · ${visit.time_label} · ${duration(valueFor(visit))}`;
        dot.setAttribute('aria-label', dot.title);
        plot.append(dot);
      }
      const ticks = element('div');
      ticks.className = 'scatter-ticks';
      const labels = [1, .75, .5, .25, 0].map(fraction => {
        if (fraction === 0) return 'Now';
        const minutes = Math.round(lookback * fraction / 60000);
        const days = Math.floor(minutes / 1440);
        const hours = Math.floor(minutes % 1440 / 60);
        const remainder = minutes % 60;
        const elapsed = [days && `${days}d`, hours && `${hours}h`, remainder && `${remainder}m`].filter(Boolean).join(' ');
        return `${elapsed} ago`;
      });
      if (invertX) labels.reverse();
      for (const label of labels) ticks.append(element('span', label));
      result.append(element('p', `${label} · 0s to ${duration(maximum)}`), plot, ticks);
    }

    function drawResults() {
      hideBarTooltip();
      const results = [...cardsElement.querySelectorAll('.result')];
      results.forEach(result => result.replaceChildren());
      const message = loading ? 'Loading visits…' : loadError ? 'Could not load visits. Try Refresh data.' : '';
      if (!visits) {
        status.textContent = message;
        return;
      }
      const filter = Object.fromEntries(new FormData(form));
      if (!form.checkValidity() || (filter.from && filter.through && filter.from > filter.through)
          || (filter.minimum && filter.maximum && Number(filter.minimum) > Number(filter.maximum))) {
        status.textContent = 'Check that date and duration ranges are valid and in order.';
        return;
      }
      // Apply rabbit, box, clock and duration filters before measuring gaps.
      // Apply dates afterward so the first visible visit can use an earlier visit.
      const matching = withVisitGaps(filterVisits(filter));
      const pageRows = matching.filter(visit => inDates(visit, filter.from, filter.through));
      status.textContent = [message, `${pageRows.length} matching visits`, cards.length ? '' : 'Add a card to get started.'].filter(Boolean).join(' · ');
      cards.forEach((card, index) => {
        const result = results[index];
        const metric = card.metric;
        if (card.type === 'comparison') {
          if (![card.dayA, card.dayB].every(day => day && day >= oldest && day <= today)) {
            result.textContent = 'Choose two dates in the available range.';
            return;
          }
          const first = matching.filter(visit => inDates(visit, card.dayA, card.dayA));
          const second = matching.filter(visit => inDates(visit, card.dayB, card.dayB));
          const firstSeries = rabbitSeries(first, filter.rabbit);
          const secondSeries = rabbitSeries(second, filter.rabbit);
          rabbitKey(result, firstSeries);
          result.append(element('p', 'Solid bars show the first date. Striped bars show the second.'));
          const entries = [];
          firstSeries.forEach(({rabbit, label, rows}, index) => {
            const other = secondSeries[index].rows;
            if (card.group === 'total') {
              entries.push(
                {rabbit, label:`${label} · ${card.dayA}`, value:aggregate(rows, metric)},
                {rabbit, label:`${label} · ${card.dayB}`, value:aggregate(other, metric), second:true},
              );
              return;
            }
            const a = buckets(rows, card.group);
            const b = buckets(other, card.group);
            const keys = [...new Set([...a.keys(), ...b.keys()])].sort();
            for (const key of keys) {
              entries.push(
                {rabbit, label:`${label} · ${key} · ${card.dayA}`, value:aggregate(a.get(key) || [], metric)},
                {rabbit, label:`${label} · ${key} · ${card.dayB}`, value:aggregate(b.get(key) || [], metric), second:true},
              );
            }
          });
          if (entries.length) bars(result, entries, metric);
          else result.append(element('p', 'No matching visits on either date.'));
          return;
        }
        if (card.type === 'line' || card.type === 'scatter') {
          const window = cardWindow(card);
          if (!window) {
            result.textContent = 'Enter a whole number greater than zero for Since.';
            return;
          }
          const chartFilter = {
            ...filter,
            rabbit:card.type === 'scatter' || card.lineRabbit === 'inherit' ? filter.rabbit
              : card.lineRabbit === 'both' ? '' : card.lineRabbit,
          };
          const chartRows = withinWindow(withVisitGaps(filterVisits(chartFilter)), window);
          const caption = element('p', card.type === 'line' ? `${chartMetrics.get(metric)} · ${window.label}` : window.label);
          caption.className = 'chart-caption';
          result.append(caption);
          const chartSeries = rabbitSeries(chartRows, chartFilter.rabbit);
          if (!chartRows.length) {
            result.append(element('p', 'No visits match this timeframe and filters.'));
          } else if (card.type === 'line') {
            lineChart(result, chartSeries, metric, window, card.lineDots !== false, card.invertX);
          } else {
            scatter(result, chartRows, chartSeries, card.invertX, metric, window);
          }
          return;
        }
        let rows = pageRows;
        if (card.useSince) {
          const window = cardWindow(card);
          if (!window) {
            result.textContent = 'Enter a whole number greater than zero for Since.';
            return;
          }
          rows = withinWindow(matching, window);
          const caption = element('p', window.label);
          caption.className = 'chart-caption';
          result.append(caption);
        }
        const series = rabbitSeries(rows, filter.rabbit);
        if (card.type === 'summary') {
          const summary = element('div');
          summary.className = 'rabbit-summary';
          for (const {rabbit: rabbitId, label, rows} of series) {
            const rabbit = element('div');
            rabbit.dataset.rabbit = rabbitId;
            const value = element('div', format(aggregate(rows, metric), metric));
            value.className = 'summary';
            rabbit.append(element('strong', label), value);
            summary.append(rabbit);
          }
          const caption = element('p', summaryMetrics.get(metric));
          caption.className = 'chart-caption';
          result.append(caption, summary);
        } else if (!rows.length) {
          result.append(element('p', 'No visits match these filters.'));
        } else if (card.type === 'visits') {
          showVisits(result, rows);
        } else if (card.type === 'pie') {
          pieCards(result, series, card.group, metric);
        } else if (card.type === 'bar') {
          groupedBarChart(result, series, card.group, metric);
        } else {
          const sections = series.map(({rabbit, label, rows}) => ({
            rabbit, label,
            entries:[...buckets(rows, card.group)].sort(([a], [b]) => a.localeCompare(b))
              .map(([key, visits]) => ({
                rabbit, label:card.group === 'rabbit' ? 'All matching visits' : key,
                value:aggregate(visits, metric),
              })),
          }));
          const scale = sections.flatMap(section => section.entries)
            .reduce((max, entry) => Math.max(max, entry.value || 0), 1);
          for (const {rabbit, label, entries} of sections) {
            const section = element('section');
            section.className = 'breakdown-rabbit';
            section.dataset.rabbit = rabbit;
            section.append(element('h4', label));
            if (entries.length) bars(section, entries, metric, scale);
            else section.append(element('p', 'No matching visits.'));
            result.append(section);
          }
        }
      });
    }

    async function refresh() {
      if (loading) return;
      loading = true;
      loadError = false;
      drawResults();
      try {
        const response = await fetch('/api/sighting-visits', {cache:'no-store'});
        if (!response.ok) throw new Error('Visit request failed');
        const data = await response.json();
        visits = data.visits;
      } catch {
        loadError = true;
      } finally {
        loading = false;
        drawResults();
      }
    }

    form.addEventListener('submit', event => event.preventDefault());
    form.addEventListener('input', drawResults);
    document.querySelector('#reset-filters').addEventListener('click', () => {
      form.reset();
      drawResults();
    });
    document.querySelector('#add-card').addEventListener('click', () => {
      cards.push({type:document.querySelector('#card-type').value, optionsOpen:true});
      renderCards();
      storeCards();
    });
    document.querySelector('#refresh-views').addEventListener('click', refresh);
    renderCards();
    refresh();
    setInterval(() => {
      if (!document.hidden && cards.some(card => card.type === 'summary' && card.metric === 'last_age')) refresh();
    }, 60000);
