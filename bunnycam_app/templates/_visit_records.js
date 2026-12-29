    const cameraNames = new Map(Object.entries({{ cameras|tojson }}));
    const rabbitNames = new Map([['aune', 'Aune'], ['dippi', 'Dippi']]);
    const form = document.querySelector('#visit-form');
    const saveButton = form.querySelector('button[type=submit]');
    const formTitle = document.querySelector('#visit-form-title');
    const saveStatus = document.querySelector('#save-status');
    const cancelEdit = document.querySelector('#cancel-edit');
    const recordsStatus = document.querySelector('#records-status');
    const recordRows = document.querySelector('#record-rows');
    const queryForm = document.querySelector('#query-form');
    const queryStatus = document.querySelector('#query-status');
    const queryResults = document.querySelector('#query-results');
    let editing = null;

    function cellText(value) {
      return value === null ? 'NULL' : String(value);
    }

    async function request(url, method = 'GET', payload) {
      const options = {method, cache:'no-store'};
      if (payload !== undefined) {
        options.headers = {'Content-Type':'application/json'};
        options.body = JSON.stringify(payload);
      }
      const response = await fetch(url, options);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(Array.isArray(data.detail)
          ? data.detail.map(issue => issue.msg).join(' · ')
          : data.detail || 'Request failed.');
      }
      return data;
    }

    function resetEditor() {
      editing = null;
      form.reset();
      formTitle.textContent = 'Log an observed visit';
      saveButton.textContent = 'Add record';
      cancelEdit.hidden = true;
    }

    function edit(visit) {
      editing = visit;
      formTitle.textContent = 'Edit visit';
      saveButton.textContent = 'Save changes';
      form.elements.rabbit.value = visit.rabbit_id;
      form.elements.box.value = visit.device_id;
      form.elements.start.value = visit.start_at.slice(0, 16);
      form.elements.duration.value = visit.duration_seconds;
      cancelEdit.hidden = false;
      saveStatus.textContent = '';
      form.scrollIntoView({block:'start'});
      form.elements.start.focus({preventScroll:true});
    }

    function action(text, handler) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = text;
      button.addEventListener('click', handler);
      return button;
    }

    async function loadRecords() {
      recordsStatus.textContent = 'Loading visits…';
      try {
        const {visits} = await request('/api/sighting-visits');
        recordRows.replaceChildren();
        for (const visit of [...visits].reverse()) {
          const row = recordRows.insertRow();
          for (const value of [
            visit.time_label, rabbitNames.get(visit.rabbit_id), cameraNames.get(visit.device_id) || visit.device_id,
            `${visit.duration_seconds} s`, visit.source,
          ]) row.insertCell().textContent = cellText(value);
          const controls = row.insertCell();
          controls.className = 'record-actions';
          controls.append(action('Edit', () => edit(visit)));
          const remove = action('Delete', async () => {
            if (!confirm(`Delete the ${rabbitNames.get(visit.rabbit_id)} visit from ${visit.time_label}?`)) return;
            remove.disabled = true;
            try {
              await request(`/api/visits/${encodeURIComponent(visit.visit_id)}`, 'DELETE');
              if (editing?.visit_id === visit.visit_id) resetEditor();
              await loadRecords();
            } catch (error) {
              recordsStatus.textContent = error.message;
              remove.disabled = false;
            }
          });
          controls.append(remove);
        }
        recordsStatus.textContent = visits.length ? `${visits.length} visits` : 'No visits recorded.';
      } catch (error) {
        recordsStatus.textContent = error.message;
      }
    }

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const submit = event.submitter;
      submit.disabled = true;
      saveStatus.textContent = 'Saving…';
      // The editor shows minutes. Preserve the original seconds and UTC offset
      // when the user edits another field without changing the start time.
      const start = form.elements.start.value;
      const payload = {
        rabbit_id:form.elements.rabbit.value,
        device_id:form.elements.box.value,
        start_at:editing && start === editing.start_at.slice(0, 16) ? editing.start_at : start,
        duration_seconds:form.elements.duration.valueAsNumber,
      };
      try {
        await request(editing ? `/api/visits/${encodeURIComponent(editing.visit_id)}` : '/api/visits',
          editing ? 'PUT' : 'POST', payload);
        resetEditor();
        saveStatus.textContent = 'Visit saved.';
        await loadRecords();
      } catch (error) {
        saveStatus.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    });
    cancelEdit.addEventListener('click', () => {
      resetEditor();
      saveStatus.textContent = '';
    });
    document.querySelector('#refresh-records').addEventListener('click', loadRecords);
    const sqlInput = document.querySelector('#visit-sql');
    const sqlHighlight = document.querySelector('#sql-highlight');
    const sqlTokens = /(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|('(?:''|[^'])*(?:'|$)|\b\d+(?:\.\d+)?\b)|\b(SELECT|FROM|WHERE|GROUP|BY|ORDER|HAVING|LIMIT|OFFSET|AS|AND|OR|NOT|NULL|IS|IN|BETWEEN|LIKE|DISTINCT|ASC|DESC|CASE|WHEN|THEN|ELSE|END|WITH|JOIN|ON|COUNT|AVG|SUM|MIN|MAX|ROUND)\b/gi;

    function syncSqlScroll() {
      sqlHighlight.scrollTop = sqlInput.scrollTop;
      sqlHighlight.scrollLeft = sqlInput.scrollLeft;
    }

    function highlightSql() {
      const fragment = document.createDocumentFragment();
      let previous = 0;
      for (const token of sqlInput.value.matchAll(sqlTokens)) {
        fragment.append(sqlInput.value.slice(previous, token.index));
        const span = document.createElement('span');
        span.className = token[1] ? 'comment' : token[2] ? 'literal' : 'keyword';
        span.textContent = token[0];
        fragment.append(span);
        previous = token.index + token[0].length;
      }
      fragment.append(sqlInput.value.slice(previous), '\n');
      sqlHighlight.replaceChildren(fragment);
      syncSqlScroll();
    }

    let leaveSqlEditor = false;
    sqlInput.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        leaveSqlEditor = true;
        return;
      }
      if (event.key !== 'Tab' || event.ctrlKey || event.altKey || event.metaKey) {
        leaveSqlEditor = false;
        return;
      }
      if (leaveSqlEditor) {
        leaveSqlEditor = false;
        return;
      }
      event.preventDefault();
      const {value, selectionStart:start, selectionEnd:end} = sqlInput;
      const lineStart = value.lastIndexOf('\n', start - 1) + 1;
      if (!event.shiftKey && start === end) {
        if (value.length < sqlInput.maxLength) sqlInput.setRangeText('\t', start, end, 'end');
      } else {
        const last = Math.max(start, end - 1);
        const firstNewline = value.indexOf('\n', last);
        const lineEnd = firstNewline < 0 ? value.length : firstNewline;
        const lines = value.slice(lineStart, lineEnd).split('\n');
        const replacement = lines.map(line => event.shiftKey
          ? line.replace(/^(?:\t| {1,4})/, '')
          : '\t' + line).join('\n');
        if (value.length - (lineEnd - lineStart) + replacement.length <= sqlInput.maxLength) {
          sqlInput.setRangeText(replacement, lineStart, lineEnd, 'select');
          if (start === end) {
            const removed = lines[0].length - replacement.length;
            const caret = Math.max(lineStart, start - removed);
            sqlInput.setSelectionRange(caret, caret);
          }
        }
      }
      highlightSql();
    });
    sqlInput.addEventListener('blur', () => { leaveSqlEditor = false; });
    sqlInput.addEventListener('input', highlightSql);
    sqlInput.addEventListener('scroll', syncSqlScroll);
    highlightSql();

    queryForm.addEventListener('submit', async event => {
      if (event.submitter?.id === 'export-query') return;
      event.preventDefault();
      event.submitter.disabled = true;
      queryResults.replaceChildren();
      queryStatus.textContent = 'Running query…';
      try {
        const data = await request('/api/visits/query', 'POST', {sql:sqlInput.value.trim().replace(/^```(?:sql)?[ \t]*\r?\n([\s\S]*?)\r?\n```$/i, '$1')});
        const table = document.createElement('table');
        const headings = table.createTHead().insertRow();
        for (const column of data.columns) {
          const label = document.createElement('th');
          label.scope = 'col';
          label.textContent = column;
          headings.append(label);
        }
        const body = table.createTBody();
        for (const record of data.rows) {
          const row = body.insertRow();
          for (const value of record) row.insertCell().textContent = cellText(value);
        }
        queryResults.append(table);
        queryStatus.textContent = data.truncated ? 'Showing the first 300 rows. Export CSV for the full result.' : `${data.rows.length} rows`;
      } catch (error) {
        queryStatus.textContent = error.message;
      } finally {
        event.submitter.disabled = false;
      }
    });
    loadRecords();
