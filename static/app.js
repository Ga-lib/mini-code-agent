const $ = (id) => document.getElementById(id);
const START_TEXT = 'Pick a repository and describe a task, or paste a GitHub issue link. I will read the files first, then show you a diff.';

const DEMO_TEXT = 'Ask about this repository or describe a change. I will read the files first, then show you a diff. Pick an idea below or write your own.';

let password = '';
let history = [];
let proposals = [];
let issue = null;
let busy = false;
let demo = false;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json', 'X-App-Password': password },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error('Could not reach the server. Check your connection and try again.');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : `The request failed (${response.status}).`;
    throw new Error(detail);
  }
  return data;
}

function setStatus(id, text, isError = false) {
  $(id).textContent = text;
  $(id).classList.toggle('error', isError);
}

function say(text, className = '') {
  const node = element('p', `msg ${className}`.trim(), text);
  $('log').append(node);
  $('log').scrollTop = $('log').scrollHeight;
  return node;
}

function setBusy(value) {
  busy = value;
  for (const id of ['send', 'save', 'discard', 'clear', 'repo']) $(id).disabled = value;
}

/* Sign in */

api('/api/demo').then(({ repo }) => { $('demo-offer').hidden = !repo; }).catch(() => {});

$('try-demo').addEventListener('click', async () => {
  setStatus('gate-status', 'Opening the demo.');
  try {
    const { repo } = await api('/api/demo');
    demo = true;
    $('repo').replaceChildren(new Option(repo));
    $('signout').textContent = 'Leave demo';
    $('prompt').maxLength = 500;
    openDesk();
  } catch (error) {
    setStatus('gate-status', error.message, true);
  }
});

$('ideas').addEventListener('click', ({ target }) => {
  if (target.tagName !== 'BUTTON' || busy) return;
  $('prompt').value = target.textContent;
  $('ask').requestSubmit();
});

function openDesk() {
  setStatus('gate-status', '');
  $('gate').hidden = true;
  $('desk').hidden = $('tools').hidden = false;
  resetChat();
  $('prompt').focus();
}

$('signin').addEventListener('submit', async (event) => {
  event.preventDefault();
  password = $('password').value;
  setStatus('gate-status', 'Checking. A sleeping server can take a minute to wake up.');
  try {
    const config = await api('/api/config');
    $('repo').replaceChildren(...config.repos.map((repo) => new Option(repo)));
    $('password').value = '';
    openDesk();
    if (config.missing.length) say(`The server still needs: ${config.missing.join(', ')}.`, 'error');
    if (!config.repos.length) say('ALLOWED_REPOS is empty on the server, so there is no repository to work on.', 'error');
  } catch (error) {
    password = '';
    setStatus('gate-status', error.message, true);
  }
});

$('signout').addEventListener('click', () => location.reload());

/* Conversation */

function resetChat() {
  history = [];
  $('log').replaceChildren();
  say(demo ? DEMO_TEXT : START_TEXT);
  $('ideas').hidden = !demo;
  setProposals([]);
  setStatus('review-status', '');
}

const canLeaveProposals = () => !proposals.length || confirm('Discard the proposed changes?');

$('clear').addEventListener('click', () => canLeaveProposals() && resetChat());

let currentRepo = '';
$('repo').addEventListener('focus', () => { currentRepo = $('repo').value; });
$('repo').addEventListener('change', () => {
  if (canLeaveProposals()) resetChat();
  else $('repo').value = currentRepo;
  currentRepo = $('repo').value;
});

function showSteps(steps) {
  if (!steps.length) return;
  const list = element('ul', 'steps');
  for (const step of steps) {
    list.append(element('li', step.ok ? '' : 'failed', `${step.tool} ${step.target}${step.ok ? '' : ' (failed)'}`));
  }
  $('log').append(list);
}

$('ask').addEventListener('submit', async (event) => {
  event.preventDefault();
  const message = $('prompt').value.trim();
  if (busy || !message || !canLeaveProposals()) return;
  setProposals([]);
  setStatus('review-status', '');
  say(message, 'user');
  $('ideas').hidden = true;
  $('prompt').value = '';
  setBusy(true);
  const waiting = say('Reading the repository…');
  try {
    const data = demo
      ? await api('/api/demo/chat', { message, history: history.slice(-8) })
      : await api('/api/chat', { message, repo: $('repo').value, history });
    waiting.remove();
    history = data.history;
    showSteps(data.steps);
    say(data.reply);
    if (data.issue && !demo) $('repo').value = data.issue.repo;
    setProposals(data.proposals, data.issue);
  } catch (error) {
    waiting.remove();
    say(error.message, 'error');
    $('prompt').value = message;
  } finally {
    setBusy(false);
    refreshSave();
  }
});

$('prompt').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('ask').requestSubmit();
  }
});

/* Review */

function renderDiff(diff) {
  const code = element('code');
  // The first two lines only repeat the file name.
  for (const line of diff.split('\n').slice(2)) {
    const kind = { '+': 'add', '-': 'del', '@': 'hunk' }[line[0]] || '';
    code.append(element('span', kind, line));
  }
  if (!code.childElementCount) code.append(element('span', 'hunk', 'Only line endings or an empty file changed.'));
  const pre = element('pre', 'diff');
  pre.tabIndex = 0;
  pre.append(code);
  return pre;
}

function renderFile(proposal, index) {
  const card = element('article', 'file');
  const head = element('div', 'file-head');
  const label = element('label');
  const box = element('input');
  box.type = 'checkbox';
  box.checked = true;
  box.dataset.index = index;
  box.addEventListener('change', refreshSave);
  box.hidden = demo;
  label.append(box, proposal.path + (proposal.is_new ? ' (new)' : ''));
  head.append(label, element('span', 'plus', `+${proposal.additions}`), element('span', 'minus', `−${proposal.deletions}`));
  card.append(head);
  if (proposal.reason) card.append(element('p', 'why', proposal.reason));
  const diff = renderDiff(proposal.diff);
  diff.setAttribute('aria-label', `Diff for ${proposal.path}`);
  card.append(diff);
  if (proposal.warning) card.insertBefore(element('p', 'warning', proposal.warning), diff);
  return card;
}

const selected = () => [...document.querySelectorAll('#files input:checked')].map((box) => proposals[box.dataset.index]);
const mode = () => document.querySelector('input[name="mode"]:checked').value;

function renderIssue() {
  const box = $('issue');
  box.hidden = !issue;
  box.replaceChildren();
  // A fix for an issue always goes through a pull request.
  const commit = document.querySelector('input[name="mode"][value="commit"]');
  commit.disabled = Boolean(issue);
  if (issue) document.querySelector('input[name="mode"][value="pull_request"]').checked = true;
  if (!issue) return;
  const link = element('a', '', `#${issue.number} ${issue.title}`);
  link.href = issue.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  const text = [issue.body, ...issue.comments.map((c) => `${c.author}: ${c.body}`)].join('\n\n');
  const details = element('details');
  details.append(element('summary', '', 'What the issue says (not checked, anyone can write it)'),
    element('p', 'issue-text', text || 'No description.'));
  box.append(link, details);
  if (issue.truncated) box.append(element('p', 'fine', 'The issue is long, so only the first part was read.'));
}

function setProposals(next, nextIssue = null) {
  proposals = next;
  issue = nextIssue;
  renderIssue();
  $('files').replaceChildren(...next.map(renderFile));
  $('empty').hidden = next.length > 0;
  $('approve').hidden = demo || !next.length;
  $('demo-note').hidden = !demo || !next.length;
  $('message').value = next.length ? (next[0].reason || `Update ${next[0].path}`).slice(0, 120) : '';
  refreshSave();
}

function refreshSave() {
  const count = selected().length;
  $('count').textContent = proposals.length && !demo ? `${count} of ${proposals.length} selected` : '';
  $('save').disabled = busy || !count;
  $('save').textContent = mode() === 'commit' ? 'Commit changes' : 'Open pull request';
}

document.querySelectorAll('input[name="mode"]').forEach((radio) => radio.addEventListener('change', refreshSave));

$('discard').addEventListener('click', () => setProposals([]));

$('approve').addEventListener('submit', async (event) => {
  event.preventDefault();
  const files = selected().map(({ path, content, sha }) => ({ path, content, sha }));
  if (busy || !files.length) return;
  const repo = $('repo').value;
  if (mode() === 'commit' && !confirm(`Commit ${files.length} file(s) straight to the default branch of ${repo}?`)) return;
  setBusy(true);
  setStatus('review-status', 'Saving to GitHub…');
  try {
    const result = await api('/api/apply', { repo, files, message: $('message').value, mode: mode(), issue: issue?.number });
    setProposals([]);
    setStatus('review-status', result.status === 'committed' ? 'Committed. ' : 'Pull request opened. ');
    const link = element('a', '', 'View on GitHub');
    link.href = result.url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    $('review-status').append(link);
  } catch (error) {
    setStatus('review-status', error.message, true);
  } finally {
    setBusy(false);
    refreshSave();
  }
});
