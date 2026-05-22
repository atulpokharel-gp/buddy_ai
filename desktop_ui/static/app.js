// Guide — front-end controller (continuous wake-word + voice dialog + animated UI)
function guide() {
  return {
    // ---------- state ----------
    tab: 'home',
    tabs: [
      { id: 'home', label: 'Home', icon: '🏠' },
      { id: 'chat', label: 'Chat', icon: '💬' },
      { id: 'agents', label: 'Agents', icon: '🤖' },
      { id: 'tasks', label: 'Tasks', icon: '📋' },
      { id: 'earnings', label: 'Earnings', icon: '💰' },
      { id: 'computer', label: 'Computer', icon: '🖥' },
      { id: 'files', label: 'Projects', icon: '📂' },
      { id: 'workflows', label: 'Workflows', icon: '🎬' },
      { id: 'graph', label: 'Memory', icon: '🕸' },
      { id: 'terminal', label: 'Terminal', icon: '⌨' },
      { id: 'browser', label: 'Browser', icon: '🌐' },
      { id: 'phone', label: 'Phone', icon: '📱' },
      { id: 'devices', label: 'Devices', icon: '🔌' },
      { id: 'network', label: 'Network', icon: '📡' },
      { id: 'self', label: 'Evolve', icon: '🧬' },
      { id: 'settings', label: 'Settings', icon: '⚙' },
    ],
    state: { stop: { stopped: false }, full_access: true, wake_phrases: ['hey guide', 'guide'] },
    port: location.port,
    setup: { show: false },
    mode: { mode: '', terminal_active: false, needs_setup: true },
    sysInfo: null, scanning: false,

    // chat
    sessionId: null, sessions: [], messages: [], input: '', thinking: false,

    // voice
    listening: false, mediaRec: null, audioChunks: [],
    wakeEnabled: true, autoSpeak: true, recognizer: null, wakeActive: false,
    speaking: false, _voicesReady: false, _preferredVoice: null,

    // workflows / graph
    recording: false, recName: 'Untitled workflow', workflows: [],
    graphStats: {}, graph: null,

    // terminal
    termCmd: '', termProposal: null, termHistory: [],

    // browser
    browserUrl: 'https://example.com', browserResult: null,

    // phone
    phoneInfo: {}, phoneDevices: [], uploads: [],

    // devices
    discoveredDevices: [], trustedDevices: [],

    // peer-to-peer Guides on LAN
    self_peer: { id: '', host: '', port: 0 },
    discoveredPeers: [],
    pairedPeers: [],
    incomingOffers: [],
    pendingOffer: null,
    pairForm: { host: '', port: 8000 },

    // files / projects
    indexForm: { root: '', project: '' }, projects: [],
    appFilter: '',

    // self
    sourceFiles: [], improvements: [], impFile: '', impIssue: '',

    // network scan
    netScan: null, netLoading: false, btScan: null, btLoading: false,
    netFilter: '',
    sshForm: { ip: '', username: '', password: '', command: 'whoami' },
    sshShow: false, sshResult: null,

    // remote desktop
    remoteShow: false, remotePeer: null, remoteShot: null,
    remoteSendInput: false, remoteMonitor: 1, remoteError: '',
    remoteTimer: null, remoteFps: 0, remoteText: '',

    // perms / audit
    permissions: {}, audit: [],

    // agents marketplace (U-1)
    agents: [], agentQ: '', agentCategory: '',
    agentCategories: ['', 'dev', 'writing', 'security', 'data', 'ops'],

    // tasks (U-2, U-3, U-4)
    tasks: [], taskModal: false,
    taskForm: { agent_id: '', agent_name: '', prompt: '', artifact_type: 'TEXT' },
    taskAgentQ: '', taskAgentResults: [],
    activeTask: null,

    // rating modal (U-5)
    ratingModal: false, ratingAgent: null,
    ratingForm: { stars: 5, comment: '' },

    // earnings (U-6)
    earnings: [], payouts: [],

    // worker doctor (U-7)
    doctorData: null, doctorLoading: false,

    ws: null,

    // ---------- computed-ish ----------
    get stopped() { return !!this.state?.stop?.stopped; },

    // ---------- init ----------
    async init() {
      this._initVoices();
      await this.loadHealth();
      await this.loadMode();
      if (this.mode.needs_setup) this.setup.show = true;
      await Promise.all([
        this.loadSessions(), this.loadWorkflows(), this.loadPhone(),
        this.loadPermissions(), this.loadAudit(), this.loadSourceFiles(),
        this.loadSysInfo(), this.loadProjects(), this.loadPeers(),
        this.loadAgents(), this.loadTasks(),
      ]);
      this.newSession();
      this.connectWS();
      this.startWakeListener();
      setInterval(() => this.loadHealth(), 15000);
      setInterval(() => this.loadAudit(), 5000);
      setInterval(() => { if (this.tab === 'self') this.loadImprovements(); }, 8000);
    },

    // ---------- helpers ----------
    render(text) { try { return marked.parse(text || ''); } catch { return (text || '').replace(/</g, '&lt;'); } },

    // Returns the tools_used list of the latest assistant message, used
    // by the chat sidebar's "Plan" panel as a Manus-style step list.
    lastPlan() {
      for (let i = this.messages.length - 1; i >= 0; i--) {
        const m = this.messages[i];
        if (m.role === 'assistant' && Array.isArray(m.tools_used) && m.tools_used.length) {
          return m.tools_used;
        }
      }
      return [];
    },

    async copyToClipboard(text) {
      try {
        await navigator.clipboard.writeText(text || '');
      } catch {
        const ta = document.createElement('textarea');
        ta.value = text || ''; document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); } catch {}
        document.body.removeChild(ta);
      }
    },

    async api(path, opts = {}) {
      const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
      if (!r.ok) throw new Error(`${r.status}: ${await r.text()}`);
      return r.json();
    },

    setTab(id) {
      this.tab = id;
      if (id === 'graph') this.loadGraph();
      if (id === 'terminal') this.loadTermHistory();
      if (id === 'devices') this.discoverDevices();
      if (id === 'self') this.loadImprovements();
      if (id === 'network' && !this.netScan) this.scanLan();
      if (id === 'computer' && !this.sysInfo) this.scanPC();
      if (id === 'agents') this.loadAgents();
      if (id === 'tasks') this.loadTasks();
      if (id === 'earnings') { this.loadEarnings(); this.loadPayouts(); }
      if (id === 'settings') this.loadDoctor();
    },

    // ---------- core loads ----------
    async loadHealth() { try { this.state = { ...this.state, ...await this.api('/health') }; } catch {} },
    async loadMode() { this.mode = await this.api('/api/mode'); },
    async loadSessions() { this.sessions = await this.api('/api/chat/sessions'); },
    async loadWorkflows() { this.workflows = await this.api('/api/workflows'); },
    async loadPermissions() { const r = await this.api('/api/permissions'); this.permissions = r.current; },
    async loadAudit() { try { this.audit = await this.api('/api/audit?n=80'); } catch {} },
    async loadSourceFiles() { try { this.sourceFiles = await this.api('/api/improvements/files'); } catch {} },
    async loadProjects() { try { this.projects = await this.api('/api/files/projects'); } catch {} },
    async loadSysInfo() {
      try { const r = await this.api('/api/system/info'); if (r.scanned) this.sysInfo = r.info; } catch {}
    },

    // ---------- mode ----------
    async chooseMode(m) {
      this.mode = await this.api('/api/mode', { method: 'POST', body: JSON.stringify({ mode: m }) });
      this.setup.show = false;
      this.toast(`Mode set to ${m}.`);
      this.speak(`${m === 'head' ? 'Head' : 'Headless'} mode activated.`);
    },

    async toggleTerminal() {
      this.mode = await this.api('/api/mode', { method: 'POST', body: JSON.stringify({ mode: '', terminal_active: !this.mode.terminal_active }) });
    },

    async toggleRemoteControl(allowed) {
      this.mode = await this.api('/api/mode', {
        method: 'POST',
        body: JSON.stringify({ mode: '', remote_control_allowed: !!allowed }),
      });
      this.toast(allowed ? 'Remote control enabled.' : 'Remote control disabled.');
    },

    // ---------- chat ----------
    newSession() { this.sessionId = 'sess_' + Date.now(); this.messages = []; },
    async loadSession(id) {
      this.sessionId = id;
      const msgs = await this.api(`/api/chat/sessions/${id}/messages`);
      this.messages = msgs.map(m => ({ ...m, id: m.id || Math.random() }));
    },
    async send(prefix) {
      const text = (prefix || this.input || '').trim(); if (!text) return;
      if (!prefix) this.input = '';
      this.messages.push({ id: Date.now(), role: 'user', content: text });
      this.thinking = true;
      try {
        const r = await this.api('/api/chat/message', {
          method: 'POST', body: JSON.stringify({ text, session_id: this.sessionId }),
        });
        this.sessionId = r.session_id;
        this.messages.push({ id: Date.now() + 1, role: 'assistant', content: r.reply, tools_used: r.tools_used });
        if (r.speak && this.autoSpeak) this.speak(r.reply);
        await this.loadSessions();
      } catch (e) {
        this.messages.push({ id: Date.now() + 1, role: 'assistant', content: 'Error: ' + e.message });
      } finally {
        this.thinking = false;
        this.$nextTick(() => { const el = document.getElementById('chatBox'); if (el) el.scrollTop = el.scrollHeight; });
      }
    },

    // ---------- voice (TTS) ----------
    _initVoices() {
      if (!('speechSynthesis' in window)) return;
      const pick = () => {
        const voices = window.speechSynthesis.getVoices();
        if (!voices.length) return;
        this._preferredVoice =
          voices.find(v => /female|samantha|zira|jenny|aria|nova|google.*english/i.test(v.name)) ||
          voices.find(v => v.lang && v.lang.startsWith('en')) || voices[0];
        this._voicesReady = true;
      };
      pick();
      window.speechSynthesis.onvoiceschanged = pick;
    },

    speak(text) {
      if (!this.autoSpeak || !text) return;
      // Browser TTS is instant and parallel; do not await.
      try {
        if ('speechSynthesis' in window) {
          const u = new SpeechSynthesisUtterance(String(text).slice(0, 600));
          u.rate = 1.1; u.pitch = 1.0; u.volume = 1.0;
          if (this._preferredVoice) u.voice = this._preferredVoice;
          this.speaking = true;
          u.onend = () => { this.speaking = false; };
          u.onerror = () => { this.speaking = false; };
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(u);
          return;
        }
      } catch {}
      // Fallback: server TTS (fire-and-forget, no await).
      fetch('/api/voice/tts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, voice: 'nova' }),
      }).then(r => r.blob()).then(b => new Audio(URL.createObjectURL(b)).play()).catch(() => {});
    },

    // ---------- voice (STT, push-to-talk) ----------
    async toggleListening() {
      if (this.listening) { this.mediaRec?.stop(); return; }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        this.audioChunks = [];
        this.mediaRec = new MediaRecorder(stream);
        this.mediaRec.ondataavailable = e => this.audioChunks.push(e.data);
        this.mediaRec.onstop = async () => {
          this.listening = false;
          stream.getTracks().forEach(t => t.stop());
          const blob = new Blob(this.audioChunks, { type: 'audio/webm' });
          const fd = new FormData(); fd.append('audio', blob, 'rec.webm');
          try {
            const r = await fetch('/api/voice/transcribe', { method: 'POST', body: fd });
            const j = await r.json();
            this.handleVoiceResult(j);
          } catch (e) { console.error(e); }
        };
        this.mediaRec.start(); this.listening = true;
      } catch (e) { alert('Mic blocked: ' + e.message); }
    },

    async handleVoiceResult(j) {
      if (!j) return;
      if (j.action === 'stop') { await this.loadHealth(); this.speak(j.response); return; }
      if (j.action === 'set_mode') { this.mode = await this.api('/api/mode'); this.speak(j.response); return; }
      if (j.action === 'activate_terminal' || j.action === 'deactivate_terminal') {
        this.mode = await this.api('/api/mode'); this.tab='terminal'; this.speak(j.response); return;
      }
      if (j.action === 'scan_pc') { this.speak(j.response); this.scanPC(); return; }
      if (j.action === 'index_files') { this.tab = 'files'; this.speak(j.response); return; }
      if (j.action === 'start_recording') { this.startRec(); this.speak(j.response); return; }
      if (j.action === 'stop_recording') { this.stopRec(); this.speak(j.response); return; }
      if (j.action === 'wake_ack') { this.speak(j.response); this.toggleListening(); return; }
      if (j.transcript) {
        // It's a chat message — but only forward if wake matched OR no wake required
        if (j.from_wake !== false) { this.input = j.transcript; this.send(); }
        else { this.input = j.transcript; }
      }
    },

    // ---------- continuous wake-word listener (browser SpeechRecognition) ----------
    startWakeListener() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR || !this.wakeEnabled) return;
      try {
        const r = new SR();
        r.continuous = true; r.interimResults = false; r.lang = 'en-US';
        r.onresult = async (e) => {
          for (let i = e.resultIndex; i < e.results.length; i++) {
            const text = (e.results[i][0].transcript || '').trim();
            if (!text) continue;
            // Stop wins
            try {
              const w = await this.api('/api/voice/wake', { method: 'POST', body: JSON.stringify({ text }) });
              if (w.stop) { this.speak('Stopped.'); await this.loadHealth(); continue; }
              if (w.wake) {
                this.speak('Yes?');
                if (w.remainder) {
                  // Send remainder as voice command
                  const cr = await this.api('/api/voice/command', { method:'POST', body: JSON.stringify({ text: w.remainder }) });
                  await this.handleVoiceResult({ ...cr, transcript: w.remainder, from_wake: true });
                } else {
                  // Open mic for follow-up
                  this.toggleListening();
                }
              }
            } catch {}
          }
        };
        r.onerror = (e) => { console.warn('wake error', e.error); };
        r.onend = () => { if (this.wakeEnabled) try { r.start(); } catch {} };
        r.start();
        this.recognizer = r; this.wakeActive = true;
      } catch (e) { console.warn('SpeechRecognition unavailable', e); }
    },

    stopWakeListener() {
      try { this.recognizer?.stop(); } catch {}
      this.wakeActive = false;
    },

    onWakeToggle() {
      if (this.wakeEnabled) this.startWakeListener();
      else this.stopWakeListener();
    },

    // ---------- emergency ----------
    async emergencyStop() {
      await this.api('/api/stop', { method: 'POST', body: JSON.stringify({ reason: 'ui_button' }) });
      await this.loadHealth(); this.speak('Stopped.');
    },
    async resume() { await this.api('/api/resume', { method: 'POST' }); await this.loadHealth(); this.speak('Resumed.'); },

    // ---------- recording ----------
    async startRec() { await this.api('/api/recording/start', { method: 'POST', body: JSON.stringify({ name: this.recName }) }); this.recording = true; },
    async stopRec() { await this.api('/api/recording/stop', { method: 'POST' }); this.recording = false; await this.loadWorkflows(); },
    async delWorkflow(id) { if (!confirm('Delete?')) return; await this.api(`/api/workflows/${id}`, { method: 'DELETE' }); await this.loadWorkflows(); },

    // ---------- system ----------
    async scanPC() {
      this.scanning = true;
      try {
        const r = await this.api('/api/system/scan', { method: 'POST' });
        this.sysInfo = r.info;
        this.speak('Computer scanned. ' + (r.summary || '').slice(0, 200));
      } finally { this.scanning = false; }
    },

    async indexFolder() {
      if (!this.indexForm.root) return alert('Folder path required');
      const r = await this.api('/api/files/index', { method: 'POST', body: JSON.stringify(this.indexForm) });
      if (!r.ok) return alert(r.error || 'failed');
      this.speak(`Indexed ${r.indexed} files from ${r.project}.`);
      await this.loadProjects();
    },

    indexCurrentProject() {
      this.tab = 'files';
      this.indexForm.root = this.indexForm.root || (this.sysInfo?.environment?.cwd || '');
    },

    // ---------- graph ----------
    async loadGraph() {
      this.graphStats = await this.api('/api/graph/stats');
      const data = await this.api('/api/graph');
      const el = document.getElementById('graph'); if (!el) return;
      const C = { User: '#7c5cff', App: '#4ade80', Website: '#60a5fa', File: '#fbbf24', Workflow: '#f472b6', Device: '#22d3ee', Capability: '#a78bfa', Concept: '#94a3b8', Project: '#ec4899' };
      const nodes = data.nodes.map(n => ({ id: n.id, label: n.label || n.id, color: C[n.type] || '#888', shape: 'dot', size: 12 }));
      const edges = data.edges.map(e => ({ from: e.source, to: e.target, label: e.relation || '', arrows: 'to', font: { color: '#666', size: 9 } }));
      this.graph = new vis.Network(el, { nodes: new vis.DataSet(nodes), edges: new vis.DataSet(edges) },
        { nodes: { font: { color: '#e6e9ef', size: 11 } }, edges: { color: '#374151' }, physics: { stabilization: { iterations: 100 } } });
    },

    // ---------- terminal ----------
    async proposeCmd() { this.termProposal = await this.api('/api/terminal/propose', { method: 'POST', body: JSON.stringify({ command: this.termCmd }) }); },
    async runCmd(approved) { await this.api(`/api/terminal/run?approved=${approved}`, { method: 'POST', body: JSON.stringify({ command: this.termCmd }) }); this.termProposal = null; this.termCmd = ''; await this.loadTermHistory(); },
    async loadTermHistory() { this.termHistory = await this.api('/api/terminal/history'); },

    // ---------- browser ----------
    async browseTo() { this.browserResult = await this.api('/api/browser/navigate', { method: 'POST', body: JSON.stringify({ url: this.browserUrl, headless: this.mode.mode === 'headless' }) }); },
    async browseInspect() { this.browserResult = await this.api('/api/browser/inspect'); },
    async browseClose() { await this.api('/api/browser/close', { method: 'POST' }); this.browserResult = null; },

    // ---------- phone ----------
    async loadPhone() {
      this.phoneInfo = await this.api('/api/phone/info');
      this.phoneDevices = await this.api('/api/phone/devices');
      this.uploads = await this.api('/api/files/uploads');
    },

    // ---------- devices ----------
    async discoverDevices() {
      const r = await this.api('/api/devices/discover?methods=mdns');
      this.discoveredDevices = r.methods?.mdns || [];
      this.trustedDevices = await this.api('/api/devices/trusted');
    },
    async revokeDevice(id) { if (!confirm('Revoke?')) return; await this.api(`/api/devices/${id}`, { method: 'DELETE' }); this.trustedDevices = await this.api('/api/devices/trusted'); },

    // ---------- LAN peers (Guide-to-Guide) ----------
    async loadPeers() {
      try { this.self_peer = await this.api('/api/peers/self'); } catch {}
      try {
        const list = await this.api('/api/peers');
        // preserve transient fields per peer
        const prev = Object.fromEntries((this.pairedPeers || []).map(p => [p.peer_id, p]));
        this.pairedPeers = (list || []).map(p => ({ ...p, _chat: prev[p.peer_id]?._chat || '', _term: prev[p.peer_id]?._term || '', _reply: prev[p.peer_id]?._reply || '' }));
      } catch {}
    },
    async discoverPeers() {
      try { this.discoveredPeers = await this.api('/api/peers/discover'); }
      catch (e) { alert('Discover failed: ' + e.message); }
    },
    async initiatePair(host, port) {
      if (!host) return alert('Need a host');
      try {
        this.pendingOffer = await this.api('/api/peers/pair/initiate', {
          method: 'POST', body: JSON.stringify({ host, port: port || 8000 })
        });
        this.speak('Pair offer sent. Confirm the code on the remote machine.');
      } catch (e) { alert('Pair failed: ' + e.message); }
    },
    async acceptOutgoing() {
      if (!this.pendingOffer) return;
      const r = await this.api('/api/peers/pair/accept', {
        method: 'POST',
        body: JSON.stringify({ peer_id: this.pendingOffer.peer_id, code: this.pendingOffer.code, role: 'out' }),
      });
      if (r.ok) { this.speak('Peer trusted.'); this.pendingOffer = null; await this.loadPeers(); }
      else alert(r.error || 'Failed');
    },
    async acceptIncoming(o) {
      const r = await this.api('/api/peers/pair/accept', {
        method: 'POST',
        body: JSON.stringify({ peer_id: o.peer_id, code: o.code, role: 'in' }),
      });
      if (r.ok) {
        this.speak('Peer trusted.');
        this.incomingOffers = this.incomingOffers.filter(x => x.peer_id !== o.peer_id);
        await this.loadPeers();
      } else alert(r.error || 'Failed');
    },
    async revokePeer(id) {
      if (!confirm('Revoke peer?')) return;
      await this.api(`/api/peers/${id}`, { method: 'DELETE' });
      await this.loadPeers();
    },
    async peerChat(p) {
      if (!p._chat) return;
      const r = await this.api(`/api/peers/${p.peer_id}/chat`, { method: 'POST', body: JSON.stringify({ text: p._chat }) });
      p._reply = r.ok ? (r.data?.reply || JSON.stringify(r.data)) : ('error: ' + (r.error || r.status));
      p._chat = '';
    },
    async peerTerm(p) {
      if (!p._term) return;
      const r = await this.api(`/api/peers/${p.peer_id}/terminal`, { method: 'POST', body: JSON.stringify({ command: p._term }) });
      p._reply = JSON.stringify(r.data || r, null, 2);
      p._term = '';
    },
    async peerScan(p) {
      const r = await this.api(`/api/peers/${p.peer_id}/scan`, { method: 'POST' });
      p._reply = r.ok ? (r.data?.summary || 'scan complete') : ('error: ' + (r.error || r.status));
    },

    // ---------- self ----------
    async loadImprovements() { this.improvements = await this.api('/api/improvements'); },
    async proposeImp() {
      if (!this.impFile || !this.impIssue) return alert('Pick a file and describe the issue.');
      const r = await this.api('/api/improvements/propose', { method: 'POST', body: JSON.stringify({ file: this.impFile, issue: this.impIssue }) });
      if (r.error) alert(r.error);
      this.impFile = ''; this.impIssue = ''; await this.loadImprovements();
    },
    async approveImp(id) { const r = await this.api(`/api/improvements/${id}/approve`, { method: 'POST' }); alert(r.note || (r.ok ? 'Applied.' : r.error || 'Failed')); await this.loadImprovements(); },
    async rejectImp(id) { await this.api(`/api/improvements/${id}/reject`, { method: 'POST' }); await this.loadImprovements(); },
    async rollbackImp(id) { await this.api(`/api/improvements/${id}/rollback`, { method: 'POST' }); await this.loadImprovements(); },
    async autoImp() {
      if (!this.impFile || !this.impIssue) return alert('Pick a file and describe the change.');
      if (!confirm(`Auto-fix ${this.impFile}?\n\nGuide will generate a patch and apply it immediately. A backup is written and the change is logged. You can roll back from the History column.`)) return;
      const r = await this.api('/api/improvements/auto', {
        method: 'POST',
        body: JSON.stringify({ file: this.impFile, issue: this.impIssue, reason: 'dashboard-auto' }),
      });
      if (r.ok) {
        this.impFile = ''; this.impIssue = '';
        alert(r.note || 'Auto-applied. Restart for changes to take effect.');
      } else {
        alert('Failed: ' + (r.error || 'unknown'));
      }
      await this.loadImprovements();
      await this.loadAudit();
    },

    // ---------- perms / startup ----------
    async grantPerm(name) { await this.api('/api/permissions/grant', { method: 'POST', body: JSON.stringify({ name, expires_in_seconds: 3600 }) }); await this.loadPermissions(); },
    async revokePerm(name) { await this.api('/api/permissions/revoke', { method: 'POST', body: JSON.stringify({ name }) }); await this.loadPermissions(); },
    async enableStartup() { const r = await this.api('/api/startup/enable', { method: 'POST' }); this.toast(JSON.stringify(r)); },
    async disableStartup() { const r = await this.api('/api/startup/disable', { method: 'POST' }); this.toast(JSON.stringify(r)); },

    // ---------- ws ----------
    connectWS() {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws';
      this.ws = new WebSocket(`${proto}://${location.host}/api/ws`);
      this.ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.type === 'stopped' || m.type === 'resumed') this.loadHealth();
        if (m.type === 'mode_changed') this.loadMode();
        if (m.type === 'system_scanned') this.loadSysInfo();
        if (m.type === 'file_received') this.loadPhone();
        if (m.type === 'task_progress' || m.type === 'task_done') {
          // update the task in the list
          const idx = this.tasks.findIndex(t => t.id === m.task_id);
          if (idx !== -1) {
            if (m.type === 'task_progress') {
              this.tasks[idx] = { ...this.tasks[idx], progress: m.progress, status_msg: m.status_msg };
            } else {
              this.tasks[idx] = { ...this.tasks[idx], status: 'done' };
              this.loadTasks(); // reload to get artifact
            }
          }
          if (this.activeTask && this.activeTask.id === m.task_id) {
            if (m.type === 'task_progress') {
              this.activeTask = { ...this.activeTask, progress: m.progress, status_msg: m.status_msg };
            } else {
              // fetch full task with artifact
              this.api('/api/tasks/' + m.task_id).then(t => { this.activeTask = t; }).catch(() => {});
            }
          }
        }
        if (m.type === 'peer_offer') {
          if (!this.incomingOffers.find(o => o.peer_id === m.peer_id)) {
            this.incomingOffers.push({ peer_id: m.peer_id, host: m.host, port: m.port, code: m.code });
            this.speak('Pair offer received. Confirm the code in Devices.');
          }
        }
      };
      this.ws.onclose = () => setTimeout(() => this.connectWS(), 3000);
    },

    // ---------- network scan (LAN + Bluetooth) ----------
    async scanLan(timeout = 12) {
      this.netLoading = true;
      try {
        this.netScan = await this.api(`/api/network/lan?timeout=${timeout}`);
      } catch (e) {
        alert('LAN scan failed: ' + e.message);
      } finally {
        this.netLoading = false;
      }
    },
    async scanBluetooth() {
      this.btLoading = true;
      try {
        this.btScan = await this.api('/api/network/bluetooth?timeout=6');
      } catch (e) {
        alert('Bluetooth scan failed: ' + e.message);
      } finally {
        this.btLoading = false;
      }
    },
    netFiltered() {
      const q = (this.netFilter || '').toLowerCase().trim();
      const list = this.netScan?.devices || [];
      if (!q) return list;
      return list.filter(d =>
        (d.ip || '').includes(q) ||
        (d.hostname || '').toLowerCase().includes(q) ||
        (d.vendor || '').toLowerCase().includes(q) ||
        (d.kind || '').toLowerCase().includes(q));
    },
    kindIcon(kind) {
      return ({
        ollama_host: '🧠', media_server: '🎬', printer: '🖨', chromecast: '📺',
        windows_pc: '🪟', linux_or_pc: '🐧', smb_share: '📁',
        router_or_iot: '📡', web_device: '🌐', raspberry_pi: '🍓',
        apple_device: '🍎', google_device: '🔵', amazon_echo: '🔊',
        smart_home_iot: '💡',
      })[kind] || '❓';
    },
    async connectDevice(dev, p) {
      if (p.path === 'http_portal' || p.path === 'https_portal') {
        // Open in dashboard's browser tab
        this.browserUrl = p.url;
        this.tab = 'browser';
        try { await this.browseTo(); } catch {}
        return;
      }
      if (p.path === 'ssh') {
        this.sshForm.ip = dev.ip;
        this.sshShow = true;
        return;
      }
      if (p.path === 'guide_peer') {
        if (!confirm(`Send a pair offer to ${dev.ip}? The other Guide must accept the code.`)) return;
        const r = await this.api('/api/network/connect', {
          method: 'POST',
          body: JSON.stringify({ ip: dev.ip, path: 'guide_peer' }),
        });
        alert(r.ok ? (r.note || 'Pair offer sent.') : 'Failed: ' + (r.error || ''));
        await this.loadPeers();
        return;
      }
      if (p.path === 'ollama') {
        alert('To use this Ollama backend, set OLLAMA_HOST=' + p.url + ' in your environment and restart Guide.');
        return;
      }
      if (p.path === 'rdp' || p.path === 'vnc') {
        const r = await this.api('/api/network/connect', {
          method: 'POST',
          body: JSON.stringify({ ip: dev.ip, path: p.path, url: p.url }),
        });
        if (!r.ok) alert('Failed: ' + (r.error || ''));
        else if (r.note) this.toast(r.note);
        return;
      }
      alert(p.note || 'No automated connect path available for this device.');
    },
    async sshRun() {
      if (!this.sshForm.username || !this.sshForm.password || !this.sshForm.command) {
        return alert('Username, password and command required.');
      }
      this.sshResult = { running: true };
      const r = await this.api('/api/network/connect', {
        method: 'POST',
        body: JSON.stringify({ ip: this.sshForm.ip, path: 'ssh', ...this.sshForm }),
      });
      this.sshResult = r;
    },

    // ---------- Remote Desktop (paired Guide peer, screenshot+input) ----------
    openRemote(peer) {
      this.remotePeer = peer;
      this.remoteShow = true;
      this.remoteError = '';
      this.remoteShot = null;
      this.remoteMonitor = 1;
      this.remoteFps = 0;
      this._remoteLastT = performance.now();
      this._remoteFrames = 0;
      this._remoteLoop();
    },
    closeRemote() {
      this.remoteShow = false;
      if (this.remoteTimer) { clearTimeout(this.remoteTimer); this.remoteTimer = null; }
      this.remotePeer = null;
      this.remoteShot = null;
    },
    async _remoteLoop() {
      if (!this.remoteShow || !this.remotePeer) return;
      try {
        const r = await this.api(`/api/peers/${encodeURIComponent(this.remotePeer.peer_id)}/screenshot`, {
          method: 'POST',
          body: JSON.stringify({ monitor: this.remoteMonitor, max_width: 1280, quality: 60 }),
        });
        if (r.ok && r.data?.ok) {
          this.remoteShot = r.data;
          this.remoteError = '';
          this._remoteFrames++;
          const now = performance.now();
          if (now - this._remoteLastT > 1000) {
            this.remoteFps = Math.round(this._remoteFrames * 1000 / (now - this._remoteLastT));
            this._remoteLastT = now; this._remoteFrames = 0;
          }
        } else {
          this.remoteError = r.data?.error || r.error || 'screenshot failed';
        }
      } catch (e) {
        this.remoteError = e.message;
      }
      // ~3 fps
      this.remoteTimer = setTimeout(() => this._remoteLoop(), 350);
    },
    _remoteCoords(ev) {
      const img = ev.currentTarget;
      const rect = img.getBoundingClientRect();
      const x = Math.round((ev.clientX - rect.left) * (this.remoteShot.width / rect.width));
      const y = Math.round((ev.clientY - rect.top) * (this.remoteShot.height / rect.height));
      return { x, y, src_width: this.remoteShot.width, src_height: this.remoteShot.height };
    },
    async _remoteSend(action) {
      if (!this.remoteSendInput || !this.remotePeer) return;
      try {
        await this.api(`/api/peers/${encodeURIComponent(this.remotePeer.peer_id)}/input`, {
          method: 'POST',
          body: JSON.stringify({ action }),
        });
      } catch (e) { this.remoteError = e.message; }
    },
    remoteClick(ev, button = 'left', dbl = false) {
      const c = this._remoteCoords(ev);
      const op = dbl ? 'double_click' : (button === 'right' ? 'right_click' : 'click');
      this._remoteSend({ op, button, ...c });
    },
    remoteType() {
      if (!this.remoteText) return;
      this._remoteSend({ op: 'type', text: this.remoteText });
      this.remoteText = '';
    },
    remoteKey(key) { this._remoteSend({ op: 'key', key }); },
    remoteHotkey(keys) { this._remoteSend({ op: 'hotkey', keys }); },

    toast(msg) { console.log('[guide]', msg); },

    // ---------- agents marketplace (U-1) ----------
    async loadAgents() {
      try {
        const params = new URLSearchParams();
        if (this.agentQ) params.set('q', this.agentQ);
        if (this.agentCategory) params.set('category', this.agentCategory);
        this.agents = await this.api('/api/agents?' + params.toString());
      } catch {}
    },
    filterAgents() { this.loadAgents(); },

    // ---------- tasks (U-2, U-3, U-4) ----------
    async loadTasks() {
      try { this.tasks = await this.api('/api/tasks'); } catch {}
    },
    openTaskModal() {
      this.taskForm = { agent_id: '', agent_name: '', prompt: '', artifact_type: 'TEXT' };
      this.taskAgentQ = ''; this.taskAgentResults = [];
      this.taskModal = true;
    },
    async searchTaskAgents() {
      if (!this.taskAgentQ) { this.taskAgentResults = []; return; }
      try {
        this.taskAgentResults = await this.api('/api/agents?q=' + encodeURIComponent(this.taskAgentQ));
      } catch {}
    },
    pickTaskAgent(a) {
      this.taskForm.agent_id = a.id;
      this.taskForm.agent_name = a.name;
      this.taskAgentQ = a.name;
      this.taskAgentResults = [];
    },
    async submitTask() {
      if (!this.taskForm.agent_id) return alert('Pick an agent first.');
      if (!this.taskForm.prompt.trim()) return alert('Enter a prompt.');
      try {
        const t = await this.api('/api/tasks', {
          method: 'POST',
          body: JSON.stringify({
            agent_id: this.taskForm.agent_id,
            prompt: this.taskForm.prompt,
            artifact_type: this.taskForm.artifact_type,
          }),
        });
        this.taskModal = false;
        this.tasks.unshift(t);
        this.activeTask = t;
        this.tab = 'tasks';
      } catch (e) { alert('Failed: ' + e.message); }
    },
    async openTask(t) {
      this.activeTask = await this.api('/api/tasks/' + t.id);
    },
    renderArtifact(task) {
      if (!task || !task.artifact) return '';
      if (task.artifact_type === 'SECURITY_REPORT') {
        try { return marked.parse(task.artifact); } catch { return task.artifact; }
      }
      if (task.artifact_type === 'PATCH') {
        return task.artifact.split('\n').map(line => {
          const esc = line.replace(/</g, '&lt;').replace(/>/g, '&gt;');
          if (line.startsWith('+') && !line.startsWith('+++'))
            return `<span style="color:#4ade80">${esc}</span>`;
          if (line.startsWith('-') && !line.startsWith('---'))
            return `<span style="color:#ef4444">${esc}</span>`;
          if (line.startsWith('@@'))
            return `<span style="color:#22d3ee">${esc}</span>`;
          return `<span style="color:#94a3b8">${esc}</span>`;
        }).join('\n');
      }
      return `<span style="color:#e8ecf2">${task.artifact.replace(/</g,'&lt;')}</span>`;
    },

    // ---------- rating (U-5) ----------
    openRatingModal(a) {
      this.ratingAgent = a;
      this.ratingForm = { stars: 5, comment: '' };
      this.ratingModal = true;
    },
    async submitRating() {
      if (!this.ratingAgent) return;
      try {
        const r = await this.api(`/api/agents/${this.ratingAgent.id}/rate`, {
          method: 'POST',
          body: JSON.stringify(this.ratingForm),
        });
        this.ratingModal = false;
        this.ratingAgent.ratingAvg = r.ratingAvg;
        this.ratingAgent.ratingCount = r.ratingCount;
        await this.loadAgents();
        this.toast(`Rated ${this.ratingAgent.name} ${this.ratingForm.stars}★`);
      } catch (e) { alert('Failed: ' + e.message); }
    },

    // ---------- earnings (U-6) ----------
    async loadEarnings() {
      try { this.earnings = await this.api('/api/earnings'); } catch {}
    },
    async loadPayouts() {
      try { this.payouts = await this.api('/api/payouts'); } catch {}
    },
    earningsByMonth() {
      const map = {};
      for (const e of this.earnings) {
        if (!map[e.month]) map[e.month] = { month: e.month, tasks: 0, revenueCents: 0 };
        map[e.month].tasks += e.tasks_completed;
        map[e.month].revenueCents += Math.round(e.revenue_usd * 100);
      }
      return Object.values(map)
        .map(r => ({ month: r.month, tasks: r.tasks, revenue: r.revenueCents / 100 }))
        .sort((a, b) => b.month.localeCompare(a.month));
    },
    earningsAgentFilter: '',
    earningsFiltered() {
      const q = (this.earningsAgentFilter || '').toLowerCase();
      return q ? this.earnings.filter(e => e.agent_name.toLowerCase().includes(q)) : this.earnings;
    },

    // ---------- worker doctor (U-7) ----------
    async loadDoctor() {
      this.doctorLoading = true;
      try { this.doctorData = await this.api('/api/doctor'); } catch {}
      this.doctorLoading = false;
    },
  };
}
