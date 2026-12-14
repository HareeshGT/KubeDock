(() => {
  "use strict";
  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const state = { page:"overview", token:localStorage.getItem("kubedock_session") || "", role:"viewer", theme:localStorage.getItem("kubedock_theme")||"midnight", connections:[], active:"", kubeContext:"", terminalSocket:null, terminalRaw:"", filePath:"", fileRoot:"", editingPath:"", shellEnabled:false };
  const content = $("#page-content");
  const toast = (message, error = false) => {
    const el = $("#toast"); el.textContent = message; el.className = "toast show" + (error ? " error" : "");
    clearTimeout(toast.timer); toast.timer = setTimeout(() => el.className = "toast", 3200);
  };
  const query = (params) => new URLSearchParams(params).toString();
  // In-page replacement for window.prompt/confirm. Resolves to the field values, or null if cancelled.
  function askForm({title, message = "", fields = [], submit = "Confirm", danger = false}) {
    return new Promise(resolve => {
      const dialog = document.createElement("dialog");
      dialog.className = "dialog ask-dialog";
      const control = f => {
        const attrs = ' name="' + esc(f.name) + '"' + (f.optional ? "" : " required") + ' spellcheck="false" autocomplete="off"';
        if (f.type === "textarea") return '<textarea class="code-editor" rows="' + (f.rows || 4) + '"' + attrs + ' placeholder="' + esc(f.placeholder || "") + '">' + esc(f.value || "") + '</textarea>';
        if (f.type === "select") return '<select' + attrs + '>' + f.options.map(o => '<option' + (o === f.value ? " selected" : "") + '>' + esc(o) + '</option>').join("") + '</select>';
        return '<input type="' + (f.type || "text") + '"' + attrs + (f.min !== undefined ? ' min="' + f.min + '"' : "") + (f.max !== undefined ? ' max="' + f.max + '"' : "") + ' value="' + esc(f.value ?? "") + '" placeholder="' + esc(f.placeholder || "") + '">';
      };
      dialog.innerHTML = '<form><div class="dialog-head"><h2>' + esc(title) + '</h2></div>' + (message ? '<p class="muted ask-message">' + esc(message) + '</p>' : "") +
        fields.map(f => '<label>' + esc(f.label) + control(f) + '</label>').join("") +
        '<div class="dialog-actions"><button type="button" class="button button-quiet" data-cancel>Cancel</button><button class="button ' + (danger ? "button-danger" : "button-primary") + '">' + esc(submit) + '</button></div></form>';
      document.body.appendChild(dialog);
      let result = null;
      const form = dialog.querySelector("form");
      // Fields with `match` must be typed exactly before the form submits.
      fields.filter(f => f.match !== undefined).forEach(f => {
        const input = form.elements[f.name];
        const check = () => input.setCustomValidity(input.value === f.match ? "" : "Type exactly: " + f.match);
        input.addEventListener("input", check); check();
      });
      form.addEventListener("submit", e => { e.preventDefault(); result = Object.fromEntries(new FormData(form)); dialog.close(); });
      dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
      dialog.addEventListener("close", () => { dialog.remove(); resolve(result); });
      dialog.showModal();
      // Destructive confirmations start on Cancel so a stray Enter does nothing.
      if (!fields.length && danger) dialog.querySelector("[data-cancel]").focus();
    });
  }
  const confirmAction = async (title, message = "", danger = false, submit = "Confirm") => (await askForm({title, message, danger, submit})) !== null;
  async function api(path, options = {}) {
    if (!state.token) { openSignIn(); throw new Error("Sign in with Google first."); }
    const headers = new Headers(options.headers || {});
    headers.set("Authorization", "Bearer " + state.token);
    if (options.body && typeof options.body !== "string") {
      headers.set("Content-Type", "application/json"); options.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, {...options, headers});
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) { clearSession(); openSignIn(); }
    if (!response.ok) throw new Error(data.detail || ("Request failed (" + response.status + ")"));
    return data;
  }
  function clearSession(){state.token="";state.connections=[];state.active="";localStorage.removeItem("kubedock_session");$("#active-connection").innerHTML='<option value="">Select host</option>';}
  let googleReady = null;
  function loadGoogle(){
    if(!googleReady)googleReady=new Promise((resolve,reject)=>{const s=document.createElement("script");s.src="https://accounts.google.com/gsi/client";s.async=true;s.onload=resolve;s.onerror=()=>{googleReady=null;s.remove();reject(new Error("Could not load Google sign-in. Check your internet connection."));};document.head.appendChild(s);});
    return googleReady;
  }
  async function openSignIn(){
    const dialog=$("#signin-dialog"),message=$("#signin-message");
    if(!dialog.open)dialog.showModal();
    message.textContent="";
    try{
      const config=await (await fetch("/api/auth/config")).json();
      if(!config.configured)throw new Error("The server needs KUBEDOCK_GOOGLE_CLIENT_ID and KUBEDOCK_ALLOWED_EMAILS.");
      await loadGoogle();
      google.accounts.id.initialize({client_id:config.client_id,callback:finishSignIn});
      google.accounts.id.renderButton($("#google-button"),{theme:"filled_blue",size:"large",width:280});
    }catch(e){message.textContent=e.message;}
  }
  async function finishSignIn(result){
    const response=await fetch("/api/auth/google",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({credential:result.credential})});
    const data=await response.json().catch(()=>({}));
    if(!response.ok){$("#signin-message").textContent=data.detail||"Sign-in failed.";return;}
    state.token=data.token;localStorage.setItem("kubedock_session",data.token);$("#signin-dialog").close();toast("Signed in as "+data.email);await render();
  }
  async function signOut(){
    if(state.terminalSocket)closeInteractiveTerminal();
    try{await api("/api/auth/logout",{method:"POST"});}catch(e){}
    clearSession();window.google?.accounts.id.disableAutoSelect();location.reload();
  }
  async function loadMachines(){
    const box=$("#machine-list");
    try{
      const items=(await api("/api/machines")).items;
      box.innerHTML=items.length?items.map(m=>'<div class="host-card"><div><strong>'+esc(m.alias||m.username+"@"+m.host)+'</strong><small>'+esc(m.username+"@"+m.host+" · SSH "+m.port)+'</small></div><div class="table-actions"><button class="button button-xs" data-machine-connect="'+m.id+'">Connect</button><button class="button button-xs" data-machine-rename="'+m.id+'">Rename</button><button class="button button-xs button-danger" data-machine-remove="'+m.id+'">Remove</button></div></div>').join(""):empty("No saved hosts","Hosts you connect to are saved here.");
      const find=id=>items.find(m=>String(m.id)===id);
      box.querySelectorAll("[data-machine-connect]").forEach(b=>b.addEventListener("click",()=>{const m=find(b.dataset.machineConnect),form=$("#connect-form");form.reset();form.elements.host.value=m.host;form.elements.port.value=m.port;form.elements.username.value=m.username;$("#auth-type").dispatchEvent(new Event("change"));openConnect();}));
      box.querySelectorAll("[data-machine-rename]").forEach(b=>b.addEventListener("click",async()=>{const m=find(b.dataset.machineRename);const v=await askForm({title:"Name this host",submit:"Save",fields:[{name:"alias",label:"Name",value:m.alias}]});if(!v)return;try{await api("/api/machines",{method:"POST",body:{alias:v.alias,host:m.host,port:m.port,username:m.username}});await loadMachines();}catch(e){toast(e.message,true);}}));
      box.querySelectorAll("[data-machine-remove]").forEach(b=>b.addEventListener("click",async()=>{if(!await confirmAction("Remove this saved host?","",true,"Remove"))return;try{await api("/api/machines/"+b.dataset.machineRemove,{method:"DELETE"});await loadMachines();}catch(e){toast(e.message,true);}}));
    }catch(e){box.innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  const active = () => state.active || state.connections[0]?.id || "";
  const requireHost = () => { if (!active()) { toast("Connect to an SSH host first.", true); return false; } return true; };
  const pageTitle = {overview:"Overview",kubernetes:"Kubernetes",docker:"Docker",compute:"Compute & SSH",files:"File Manager",terminal:"Terminal",ops:"Ops Mind",settings:"Settings"};
  async function savePreferences(){
    if(!state.token)return;
    try{await api("/api/preferences",{method:"PUT",body:{theme:state.theme,kube_context:state.kubeContext||""}});}
    catch(e){toast("Unable to sync preferences: "+e.message,true);}
  }
  function applyTheme(theme){
    state.theme=["midnight","cyberpunk","rose-gold"].includes(theme)?theme:"midnight";
    document.body.classList.remove("theme-cyberpunk","theme-rose-gold");
    if(state.theme==="cyberpunk")document.body.classList.add("theme-cyberpunk");
    if(state.theme==="rose-gold")document.body.classList.add("theme-rose-gold");
    localStorage.setItem("kubedock_theme",state.theme);
  }
  function setPage(page) {
    if (!pageTitle[page]) page = "overview";
    if (state.page === "terminal" && page !== "terminal" && state.terminalSocket) closeInteractiveTerminal();
    state.page = page;
    document.querySelectorAll(".nav-link").forEach(link => link.classList.toggle("active", link.dataset.page === page));
    $("#page-name").textContent = pageTitle[page];
    render();
  }
  function heading(title, subtitle, action = "") {
    return '<div class="page-heading"><div><div class="eyebrow">KUBEDOCK / ' + esc(title.toUpperCase()) + '</div><h1>' + esc(title) + '</h1><p>' + esc(subtitle) + '</p></div>' + action + '</div>';
  }
  function metric(label, value, foot) {
    return '<article class="metric-card"><div class="metric-label">' + esc(label) + '</div><div class="metric-value">' + esc(value) + '</div><div class="metric-foot">' + esc(foot) + '</div></article>';
  }
  function empty(title, message) {
    return '<div class="empty"><strong>' + esc(title) + '</strong><p>' + esc(message) + '</p></div>';
  }
  function connectionOptions() {
    return state.connections.map(c => '<option value="' + esc(c.id) + '" ' + (c.id === active() ? "selected" : "") + '>' + esc(c.username + "@" + c.host) + '</option>').join("");
  }
  async function refreshConnections() {
    const data = await api("/api/connections");
    state.connections = data;
    if (!state.connections.some(c => c.id === state.active)) state.active = state.connections[0]?.id || "";
    $("#active-connection").innerHTML = '<option value="">Select host</option>' + connectionOptions();
    const dot = $("#connection-dot"), label = $("#connection-label");
    dot.classList.toggle("live", !!active());
    label.textContent = state.connections.length ? state.connections.length + " host session" + (state.connections.length === 1 ? "" : "s") : "No active host";
  }
  async function render() {
    try {
      if (!state.token) {
        content.innerHTML = heading(pageTitle[state.page], "Connect to your infrastructure from a browser.") +
          '<div class="hero-panel"><div><h2>Welcome to KubeDock Web</h2><p>Sign in with Google, then connect to a remote host over SSH. Your credentials are held in memory for this session only.</p></div><button class="button button-primary" id="open-signin">Sign in with Google</button></div>';
        return;
      }
      await refreshConnections();
      const access = await api("/api/settings");
      state.role = access.access_role || "viewer";
      state.email = (await api("/api/auth/me")).email;
      $("#account-button").textContent = "Sign out";
      const preferences = await api("/api/preferences");
      if (preferences.updated_at) state.theme = preferences.theme || state.theme;
      state.kubeContext = preferences.kube_context || state.kubeContext;
      applyTheme(state.theme);
      $("#quick-connect").classList.toggle("hidden", !["admin","operator"].includes(state.role));
      $("#navigation [data-page=terminal]").classList.toggle("hidden", state.role !== "admin");
      const renderers = {overview:renderOverview,kubernetes:renderKubernetes,docker:renderDocker,compute:renderCompute,files:renderFiles,terminal:renderTerminal,ops:renderOps,settings:renderSettings};
      await renderers[state.page]();
    } catch (error) {
      content.innerHTML = heading(pageTitle[state.page], "The request could not be completed.") +
        '<div class="notice">' + esc(error.message) + '</div><button class="button" id="retry">Retry</button>';
      $("#retry")?.addEventListener("click", render);
    }
  }
  async function renderOverview() {
    let system = null, inventory = null;
    if (active()) {
      try { system = await api("/api/connections/" + encodeURIComponent(active()) + "/system"); } catch (e) { system = {error:e.message}; }
      try { inventory = await api("/api/overview?" + query({connection_id:active()})); } catch (e) { inventory = {}; }
    }
    const cpu = system?.cpu || "—";
    const host = inventory?.host || system?.hostname || "No host connected";
    const kube = inventory?.kubernetes;
    const docker = inventory?.docker;
    const disk = system?.disk ? system.disk.split("\n").slice(1,4).join("\n") : "—";
    const memory = system?.memory ? system.memory.split("\n").slice(1,3).join("\n") : "—";
    content.innerHTML = heading("Infrastructure overview","Live inventory is fetched from the selected SSH host.",'<button class="button button-primary" id="connect-action">＋ Connect host</button>') +
      '<section class="hero-panel"><div><div class="eyebrow">ACTIVE ENVIRONMENT</div><h2>' + esc(host) + '</h2><p>' + esc(system?.platform || (active() ? "SSH session connected" : "No active SSH session")) + '</p></div><span class="hero-mark">' + (active() ? "● CONNECTED" : "○ DISCONNECTED") + '</span></section>' +
      '<div class="metric-grid">' + metric("SSH sessions",state.connections.length,"Live in-memory sessions") + metric("CPU cores",cpu,"Reported by remote host") + metric("Kubernetes pods",kube?.pods ?? "—",kube ? kube.running_pods+" running · "+kube.nodes+" nodes" : (inventory?.kubernetes_error||"Not available")) + metric("Docker containers",docker ? docker.running_containers+" / "+docker.total_containers : "—",docker ? "Running / total" : (inventory?.docker_error||"Not available")) + '</div>' +
      '<div class="split"><section class="panel"><div class="panel-head"><div><h2>Connected hosts</h2><p>Active SSH sessions on this server process</p></div><button class="button button-xs" id="refresh-overview">Refresh</button></div>' +
      (state.connections.length ? state.connections.map(c => '<div class="host-card"><div><strong>' + esc(c.username + "@" + c.host) + '</strong><small>' + esc("Port " + c.port + " · Connected " + new Date(c.connected_at * 1000).toLocaleString()) + '</small></div>' + (state.role==="viewer" ? '' : '<button class="button button-xs button-danger" data-disconnect="' + esc(c.id) + '">Disconnect</button>') + '</div>').join("") : empty("No hosts connected","Connect to a Linux host to load live metrics and infrastructure inventory.")) +
      '</section><section class="panel"><div class="panel-head"><div><h2>Host snapshot</h2><p>Read-only host commands</p></div></div><div class="small muted">Memory</div><pre class="code-block">' + esc(memory) + '</pre><div class="small muted" style="margin-top:12px">Disk</div><pre class="code-block">' + esc(disk) + '</pre></section></div>' +
      '<div class="module-grid" style="margin-top:16px"><article class="module-card"><h3>Kubernetes</h3><p>Inspect cluster workloads, events, pod logs and deployment scale.</p><a class="module-link" href="#kubernetes">Open Kubernetes →</a></article><article class="module-card"><h3>Docker</h3><p>Browse containers, images, volumes and networks with guarded lifecycle actions.</p><a class="module-link" href="#docker">Open Docker →</a></article><article class="module-card"><h3>Remote files</h3><p>Browse and edit UTF-8 files within the configured remote home or file root.</p><a class="module-link" href="#files">Open file manager →</a></article></div>';
    $("#connect-action")?.classList.toggle("hidden",state.role==="viewer");$("#connect-action")?.addEventListener("click", openConnect);
    $("#refresh-overview")?.addEventListener("click", render);
    content.querySelectorAll("[data-disconnect]").forEach(b => b.addEventListener("click", () => disconnect(b.dataset.disconnect)));
  }
  async function renderKubernetes() {
    if (!requireHost()) { content.innerHTML = heading("Kubernetes","Connect to a host with kubectl configured.") + empty("No SSH host","Use Connect host to establish a remote session."); return; }
    content.innerHTML = heading("Kubernetes","Live cluster inventory via kubectl on the active SSH host.") +
      '<div class="toolbar"><select id="kube-context"><option value="">Default context</option></select><select id="kube-resource"><option value="pods">Pods</option><option value="deployments">Deployments</option><option value="services">Services</option><option value="nodes">Nodes</option><option value="namespaces">Namespaces</option><option value="events">Events</option><option value="ingresses">Ingresses</option><option value="statefulsets">StatefulSets</option><option value="daemonsets">DaemonSets</option></select><input id="kube-namespace" placeholder="Namespace (blank = all)" /><button class="button" id="kube-apply">Apply YAML manifest</button><button class="button button-primary" id="kube-refresh">Load resources</button></div><div class="toolbar"><button class="button button-xs" id="kube-context-inspect">Inspect selected context</button><button class="button button-xs" id="kube-context-register">＋ Register context</button><button class="button button-xs button-danger" id="kube-context-delete">Delete context</button></div><section class="panel"><div class="panel-head"><div><h2 id="kube-title">Pods</h2><p id="kube-count">Choose a resource to query the cluster.</p></div><span class="status">Read-only inventory</span></div><div id="kube-results">' + empty("Ready to query","No cluster data is cached; click Load resources.") + '</div></section><section class="panel hidden" id="kube-log-panel"><div class="panel-head"><h2 id="kube-log-title">Pod logs</h2><button class="button button-xs" id="close-kube-logs">Close</button></div><pre class="code-block" id="kube-log-output"></pre></section>';
    $("#kube-refresh").addEventListener("click", loadKube);
    $("#kube-apply").classList.toggle("hidden",state.role==="viewer");$("#kube-apply").addEventListener("click",applyKubeManifest);$("#kube-context-register").classList.toggle("hidden",state.role!=="admin");$("#kube-context-delete").classList.toggle("hidden",state.role!=="admin");$("#kube-context-inspect").addEventListener("click",inspectKubeContext);$("#kube-context-register").addEventListener("click",registerKubeContext);$("#kube-context-delete").addEventListener("click",deleteKubeContext);
    $("#kube-resource").addEventListener("change", loadKube);
    $("#kube-context").addEventListener("change", e => {state.kubeContext=e.target.value;savePreferences();loadKube();});
    await loadKubeContexts();
    $("#close-kube-logs").addEventListener("click", () => $("#kube-log-panel").classList.add("hidden"));
    await loadKube();
  }
  async function loadKubeContexts() {
    try {
      const d = await api("/api/kubernetes/contexts?" + query({connection_id:active()}));
      const select = $("#kube-context");
      select.innerHTML = '<option value="">Default context</option>' + (d.contexts||[]).map(x=>'<option value="'+esc(x)+'">'+esc(x)+'</option>').join("");
      select.value = state.kubeContext;
    } catch(e) { /* Context discovery may be unavailable when kubectl is not installed. */ }
  }
  async function loadKube() {
    const resource = $("#kube-resource").value, namespace = $("#kube-namespace").value.trim();
    $("#kube-title").textContent = resource[0].toUpperCase() + resource.slice(1);
    $("#kube-results").innerHTML = '<div class="empty">Loading live cluster data…</div>';
    try {
      const data = await api("/api/kubernetes/" + resource + "?" + query({connection_id:active(),namespace,context:state.kubeContext}));
      const items = data.items || []; $("#kube-count").textContent = items.length + " resources returned";
      if (!items.length) { $("#kube-results").innerHTML = empty("No resources found","The selected resource returned an empty list."); return; }
      let rows = "";
      if (resource === "pods") rows = items.map(x => {
        const m=x.metadata||{}, s=x.status||{};
        return '<tr><td><strong>' + esc(m.name) + '</strong></td><td>' + esc(m.namespace) + '</td><td><span class="status ' + (s.phase==="Running"?"good":s.phase==="Failed"?"bad":"warn") + '">' + esc(s.phase||"Unknown") + '</span></td><td>' + esc(x.spec?.nodeName||"—") + '</td><td>' + (state.role==="viewer" ? '<span class="muted">Read-only</span>' : '<div class="table-actions"><button class="button button-xs" data-pod-logs="' + esc(m.name) + '" data-ns="' + esc(m.namespace) + '">Logs</button><button class="button button-xs" data-pod-exec="' + esc(m.name) + '" data-ns="' + esc(m.namespace) + '">Exec</button><button class="button button-xs button-danger" data-pod-delete="' + esc(m.name) + '" data-ns="' + esc(m.namespace) + '">Delete</button></div>') + '</td></tr>';
      }).join("");
      else if (resource === "deployments") rows = items.map(x => {const m=x.metadata||{},s=x.status||{},spec=x.spec||{};const actions=state.role==="viewer"?'<span class="muted">Read-only</span>':'<button class="button button-xs" data-scale="'+esc(m.name)+'" data-ns="'+esc(m.namespace)+'">Scale</button><button class="button button-xs" data-deployment-restart="'+esc(m.name)+'" data-ns="'+esc(m.namespace)+'">Restart</button><button class="button button-xs button-danger" data-deployment-delete="'+esc(m.name)+'" data-ns="'+esc(m.namespace)+'">Delete</button>';return '<tr><td><strong>'+esc(m.name)+'</strong></td><td>'+esc(m.namespace)+'</td><td>'+esc((s.readyReplicas||0)+' / '+(spec.replicas??1))+'</td><td>'+esc(s.availableReplicas||0)+'</td><td>'+actions+'</td></tr>';}).join("");
      else {
        const deletable=["services","configmaps","secrets","jobs","cronjobs","ingresses","statefulsets","daemonsets","persistentvolumeclaims","networkpolicies","horizontalpodautoscalers","poddisruptionbudgets","replicasets","serviceaccounts","roles","rolebindings"].includes(resource);
        rows=items.map(x=>{const m=x.metadata||{},s=x.status||{};const actions=deletable&&state.role!=="viewer"?'<button class="button button-xs button-danger" data-kube-delete-resource="'+esc(m.name)+'" data-ns="'+esc(m.namespace||"default")+'">Delete</button>':'<span class="muted">—</span>';return '<tr><td><strong>'+esc(m.name)+'</strong></td><td>'+esc(m.namespace||"—")+'</td><td>'+esc(s.phase||s.type||x.spec?.type||"—")+'</td><td>'+esc(m.creationTimestamp||"—")+'</td><td>'+actions+'</td></tr>';}).join("");
      }
      const deletable=["services","configmaps","secrets","jobs","cronjobs","ingresses","statefulsets","daemonsets","persistentvolumeclaims","networkpolicies","horizontalpodautoscalers","poddisruptionbudgets","replicasets","serviceaccounts","roles","rolebindings"].includes(resource);
      const headers = resource==="pods" ? ["Name","Namespace","Phase","Node","Actions"] : resource==="deployments" ? ["Name","Namespace","Ready / Desired","Available","Actions"] : ["Name","Namespace","Status / Type","Created",deletable?"Actions":"Details"];
      $("#kube-results").innerHTML = '<div class="table-wrap"><table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>';
      $("#kube-results").querySelectorAll("[data-pod-logs]").forEach(b=>b.addEventListener("click",()=>loadPodLogs(b.dataset.podLogs,b.dataset.ns)));
      $("#kube-results").querySelectorAll("[data-pod-exec]").forEach(b=>b.addEventListener("click",()=>execPod(b.dataset.podExec,b.dataset.ns)));
      $("#kube-results").querySelectorAll("[data-pod-delete]").forEach(b=>b.addEventListener("click",()=>deletePod(b.dataset.podDelete,b.dataset.ns)));
      $("#kube-results").querySelectorAll("[data-scale]").forEach(b=>b.addEventListener("click",()=>scaleDeployment(b.dataset.scale,b.dataset.ns)));
      $("#kube-results").querySelectorAll("[data-kube-delete-resource]").forEach(b=>b.addEventListener("click",()=>deleteKubeResource(resource,b.dataset.kubeDeleteResource,b.dataset.ns)));
      $("#kube-results").querySelectorAll("[data-deployment-restart]").forEach(b=>b.addEventListener("click",()=>deploymentAction(b.dataset.deploymentRestart,b.dataset.ns,"restart")));
      $("#kube-results").querySelectorAll("[data-deployment-delete]").forEach(b=>b.addEventListener("click",()=>deploymentAction(b.dataset.deploymentDelete,b.dataset.ns,"delete")));
    } catch(e) { $("#kube-results").innerHTML = '<div class="notice">'+esc(e.message)+'</div>'; }
  }
  async function inspectKubeContext(){
    const name=state.kubeContext;if(!name){toast("Select a context first.",true);return;}
    try{const d=await api("/api/kubernetes/contexts/"+encodeURIComponent(name)+"?"+query({connection_id:active()}));toast(name+" · cluster "+(d.cluster||"—")+" · user "+(d.user||"—")+" · namespace "+(d.namespace||"default"));}catch(e){toast(e.message,true);}
  }
  async function registerKubeContext(){
    const v=await askForm({title:"Register Kubernetes context",message:"This changes the remote kubeconfig. Cluster and user must already exist in it.",submit:"Register",fields:[{name:"context_name",label:"New context name"},{name:"cluster",label:"Existing cluster name"},{name:"user",label:"Existing user name"},{name:"namespace",label:"Default namespace",value:"default"}]});
    if(!v)return;
    try{await api("/api/kubernetes/contexts/register?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,...v}});toast("Context registered.");await loadKubeContexts();$("#kube-context").value=v.context_name;state.kubeContext=v.context_name;await savePreferences();await loadKube();}catch(e){toast(e.message,true);}
  }
  async function deleteKubeContext(){
    const context_name=state.kubeContext;if(!context_name){toast("Select a context first.",true);return;}
    if(!await askForm({title:"Delete context",message:"Type the exact context name to delete: "+context_name,submit:"Delete",danger:true,fields:[{name:"typed",label:"Context name",match:context_name}]}))return;
    try{await api("/api/kubernetes/contexts/delete?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,context_name,confirm_target:context_name}});state.kubeContext="";toast("Context deleted.");await loadKubeContexts();await savePreferences();await loadKube();}catch(e){toast(e.message,true);}
  }
  async function applyKubeManifest(){
    const v=await askForm({title:"Apply manifest",message:"Namespaced YAML or JSON documents are validated, then applied to the selected cluster.",submit:"Validate and apply",fields:[{name:"manifest_yaml",label:"Manifest",type:"textarea",rows:16,placeholder:"apiVersion: v1\nkind: ConfigMap\n..."}]});
    if(!v)return;
    try{const d=await api("/api/kubernetes/apply-yaml?"+query({connection_id:active(),context:state.kubeContext}),{method:"POST",body:{confirm:true,manifest_yaml:v.manifest_yaml}});toast("Kubernetes manifest applied: "+d.resources.length+" resource(s).");showCommandResult("kubectl apply",{exit_code:0,stdout:d.output||d.resources.join("\n")});await loadKube();}catch(e){toast(e.message,true);}
  }
  async function deleteKubeResource(resource,name,namespace){
    const target=namespace+"/"+resource+"/"+name;
    if(!await askForm({title:"Delete resource",message:"Type the exact target to delete: "+target,submit:"Delete",danger:true,fields:[{name:"typed",label:"Target",match:target}]}))return;
    try{await api("/api/kubernetes/resources/"+encodeURIComponent(resource)+"/"+encodeURIComponent(name)+"?"+query({connection_id:active(),context:state.kubeContext}),{method:"DELETE",body:{confirm:true,namespace,confirm_target:target}});toast("Deleted "+target);await loadKube();}catch(e){toast(e.message,true);}
  }
  async function execPod(name,namespace){
    const v=await askForm({title:"Run command in pod",message:namespace+"/"+name+". Runs once and returns the output; it is not an interactive shell.",submit:"Run",fields:[{name:"command",label:"Command",placeholder:"ls -la /app"}]});if(!v)return;
    const command=v.command;
    try{const d=await api("/api/kubernetes/pods/"+encodeURIComponent(name)+"/exec?"+query({connection_id:active(),context:state.kubeContext}),{method:"POST",body:{confirm:true,namespace,command}});showCommandResult("kubectl exec · "+name,d);}catch(e){toast(e.message,true);}
  }
  async function deploymentAction(name,namespace,action){
    if(!await confirmAction(action.toUpperCase()+" deployment?",name+" in "+namespace,action==="delete"))return;
    try{await api("/api/kubernetes/deployments/"+encodeURIComponent(name)+"/"+action+"?"+query({connection_id:active(),namespace,context:state.kubeContext}),{method:"POST",body:{confirm:true}});toast("Deployment "+action+" requested.");await loadKube();}catch(e){toast(e.message,true);}
  }
  async function loadPodLogs(name, namespace) {
    try { const d=await api("/api/kubernetes/pods/"+encodeURIComponent(name)+"/logs?"+query({connection_id:active(),namespace,tail:300,context:state.kubeContext})); $("#kube-log-title").textContent="Logs · "+name; $("#kube-log-output").textContent=d.logs; $("#kube-log-panel").classList.remove("hidden"); }
    catch(e){toast(e.message,true);}
  }
  async function deletePod(name, namespace) {
    if (!await confirmAction("Delete pod?",name+" in namespace "+namespace+". This is a live cluster operation.",true,"Delete")) return;
    try { await api("/api/kubernetes/pods/"+encodeURIComponent(name)+"/delete?"+query({connection_id:active(),namespace,context:state.kubeContext}),{method:"POST",body:{confirm:true}}); toast("Pod deletion requested."); await loadKube(); }
    catch(e){toast(e.message,true);}
  }
  async function scaleDeployment(name, namespace) {
    const v=await askForm({title:"Scale deployment",message:name+" in "+namespace,submit:"Scale",fields:[{name:"replicas",label:"Desired replicas",type:"number",min:0,max:1000,value:2}]});
    if(!v)return; const replicas=Number(v.replicas);
    try{await api("/api/kubernetes/deployments/"+encodeURIComponent(name)+"/scale?"+query({connection_id:active(),context:state.kubeContext}),{method:"POST",body:{confirm:true,namespace,replicas}});toast("Deployment scale requested.");await loadKube();}catch(e){toast(e.message,true);}
  }
  async function renderDocker() {
    if (!requireHost()) {content.innerHTML=heading("Docker","Connect to a host with Docker CLI access.")+empty("No SSH host","Connect to a remote host first.");return;}
    content.innerHTML=heading("Docker","Inspect containers and images on the active remote host.")+
      '<div class="toolbar"><select id="docker-view"><option value="containers">Containers</option><option value="images">Images</option><option value="volumes">Volumes</option><option value="networks">Networks</option><option value="stats">Live stats</option><option value="compose">Compose projects</option></select><button class="button" id="docker-create">Create container</button><button class="button" id="docker-build">Build image</button><button class="button button-primary" id="docker-pull">＋ Pull image</button><button class="button button-primary" id="docker-refresh">Refresh inventory</button></div><section class="panel"><div class="panel-head"><div><h2 id="docker-title">Containers</h2><p id="docker-count">Live Docker CLI results</p></div><span class="status">Remote host</span></div><div id="docker-results">'+empty("Loading","Querying Docker on the active host…")+'</div></section>';
    $("#docker-refresh").addEventListener("click",loadDocker);$("#docker-view").addEventListener("change",loadDocker);$("#docker-pull").classList.toggle("hidden",state.role==="viewer");$("#docker-build").classList.toggle("hidden",state.role==="viewer");$("#docker-create").classList.toggle("hidden",state.role==="viewer");$("#docker-build").addEventListener("click",dockerBuild);$("#docker-create").addEventListener("click",dockerCreate);$("#docker-pull").addEventListener("click",dockerPull);await loadDocker();
  }
  async function loadDocker() {
    const view=$("#docker-view").value;$("#docker-title").textContent=view[0].toUpperCase()+view.slice(1);$("#docker-results").innerHTML='<div class="empty">Loading Docker inventory…</div>';
    try{
      const d=await api("/api/docker/"+view+"?"+query({connection_id:active(),all:true})),items=d.items||[];$("#docker-count").textContent=items.length+" items returned";
      if(!items.length){$("#docker-results").innerHTML=empty("No "+view,"Docker returned an empty inventory.");return;}
      let headers,rows;
      if(view==="containers"){headers=["Name","Image","Status","Ports","Actions"];rows=items.map(x=>'<tr><td><strong>'+esc(x.Names||x.ID)+'</strong><div class="muted small">'+esc(x.ID)+'</div></td><td>'+esc(x.Image)+'</td><td>'+esc(x.Status)+'</td><td>'+esc(x.Ports||"—")+'</td><td>'+(state.role==="viewer" ? '<span class="muted">Read-only</span>' : '<div class="table-actions"><button class="button button-xs" data-docker-logs="'+esc(x.ID)+'">Logs</button><button class="button button-xs" data-docker-inspect="'+esc(x.ID)+'">Inspect</button><button class="button button-xs" data-docker-exec="'+esc(x.ID)+'">Exec</button><button class="button button-xs" data-docker-action="start" data-id="'+esc(x.ID)+'">Start</button><button class="button button-xs" data-docker-action="restart" data-id="'+esc(x.ID)+'">Restart</button><button class="button button-xs button-danger" data-docker-action="stop" data-id="'+esc(x.ID)+'">Stop</button><button class="button button-xs button-danger" data-docker-action="remove" data-id="'+esc(x.ID)+'">Remove</button></div>')+'</td></tr>').join("");}
      else if(view==="images"){headers=["Repository","Tag","Image ID","Created","Size","Actions"];rows=items.map(x=>'<tr><td>'+esc(x.Repository)+'</td><td>'+esc(x.Tag)+'</td><td class="mono">'+esc(x.ID)+'</td><td>'+esc(x.CreatedSince)+'</td><td>'+esc(x.Size)+'</td><td>'+(state.role==="viewer" ? '<span class="muted">Read-only</span>' : '<button class="button button-xs button-danger" data-image-remove="'+esc(x.ID)+'">Remove</button>')+'</td></tr>').join("");}
      else if(view==="stats"){headers=["Container","CPU","Memory","Memory %","Network I/O","Block I/O","PIDs"];rows=items.map(x=>'<tr><td>'+esc(x.Name||x.Container)+'</td><td>'+esc(x.CPUPerc)+'</td><td>'+esc(x.MemUsage)+'</td><td>'+esc(x.MemPerc)+'</td><td>'+esc(x.NetIO)+'</td><td>'+esc(x.BlockIO)+'</td><td>'+esc(x.PIDs)+'</td></tr>').join("");}
      else if(view==="volumes"){headers=["Name","Driver","Mountpoint","Actions"];rows=items.map(x=>'<tr><td>'+esc(x.Name)+'</td><td>'+esc(x.Driver)+'</td><td class="mono">'+esc(x.Mountpoint||"—")+'</td><td>'+(state.role==="viewer"?'':'<button class="button button-xs button-danger" data-remove-resource="volumes" data-id="'+esc(x.Name)+'">Remove</button>')+'</td></tr>').join("");}
      else if(view==="networks"){headers=["Network","ID","Driver","Scope","Actions"];rows=items.map(x=>'<tr><td>'+esc(x.Name)+'</td><td class="mono">'+esc(x.ID)+'</td><td>'+esc(x.Driver)+'</td><td>'+esc(x.Scope)+'</td><td>'+(state.role==="viewer"?'':'<button class="button button-xs button-danger" data-remove-resource="networks" data-id="'+esc(x.ID)+'">Remove</button>')+'</td></tr>').join("");}
      else{headers=["Project","Status","Config files","Actions"];rows=items.map(x=>'<tr><td><strong>'+esc(x.Name||x.Project)+'</strong></td><td>'+esc(x.Status||"—")+'</td><td>'+esc(x.ConfigFiles||x.ConfigFile||"—")+'</td><td>'+(state.role==="viewer"?'':'<div class="table-actions"><button class="button button-xs" data-compose-action="start" data-project="'+esc(x.Name||x.Project)+'">Start</button><button class="button button-xs" data-compose-action="restart" data-project="'+esc(x.Name||x.Project)+'">Restart</button><button class="button button-xs button-danger" data-compose-action="down" data-project="'+esc(x.Name||x.Project)+'">Down</button></div>')+'</td></tr>').join("");}
      $("#docker-results").innerHTML='<div class="table-wrap"><table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join("")+'</tr></thead><tbody>'+rows+'</tbody></table></div>';
      $("#docker-results").querySelectorAll("[data-docker-action]").forEach(b=>b.addEventListener("click",()=>dockerAction(b.dataset.id,b.dataset.dockerAction)));
      $("#docker-results").querySelectorAll("[data-docker-logs]").forEach(b=>b.addEventListener("click",()=>dockerDetail(b.dataset.dockerLogs,"logs")));
      $("#docker-results").querySelectorAll("[data-docker-inspect]").forEach(b=>b.addEventListener("click",()=>dockerDetail(b.dataset.dockerInspect,"inspect")));
      $("#docker-results").querySelectorAll("[data-docker-exec]").forEach(b=>b.addEventListener("click",()=>dockerExec(b.dataset.dockerExec)));
      $("#docker-results").querySelectorAll("[data-image-remove]").forEach(b=>b.addEventListener("click",()=>dockerImageRemove(b.dataset.imageRemove)));
      $("#docker-results").querySelectorAll("[data-remove-resource]").forEach(b=>b.addEventListener("click",()=>dockerRemoveResource(b.dataset.removeResource,b.dataset.id)));
      $("#docker-results").querySelectorAll("[data-compose-action]").forEach(b=>b.addEventListener("click",()=>dockerComposeAction(b.dataset.project,b.dataset.composeAction)));
    }catch(e){$("#docker-results").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function dockerCreate(){
    const v=await askForm({title:"Create container",message:"The container is created stopped.",submit:"Create",fields:[{name:"image",label:"Image",placeholder:"nginx:latest"},{name:"name",label:"Container name (optional)",optional:true},{name:"ports",label:"Port mappings, comma-separated local:container (optional)",optional:true,placeholder:"8080:80"},{name:"environment",label:"Environment variables as a JSON object",type:"textarea",value:"{}",optional:true}]});
    if(!v)return;const {image,name}=v;let environment;
    try{environment=JSON.parse(v.environment||"{}");if(!environment||Array.isArray(environment)||typeof environment!=="object")throw new Error();}catch(e){toast("Environment variables must be a JSON object.",true);return;}
    const ports=v.ports.split(",").map(x=>x.trim()).filter(Boolean);
    try{const d=await api("/api/docker/containers/create?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,confirm_target:image,image,name,ports,environment}});toast("Container created: "+(d.container_id||d.name||image));await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerRemoveResource(kind,identifier){
    const target=kind+"/"+identifier;if(!await confirmAction("Remove Docker resource?",target+". This may be irreversible.",true,"Remove"))return;
    try{await api("/api/docker/resources/remove?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,kind,identifier,confirm_target:target}});toast("Docker resource removed.");await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerComposeAction(project,action){
    if(!await confirmAction("Compose "+action+"?","Project "+project,action!=="start"))return;
    try{const d=await api("/api/docker/compose/action?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,project,action,confirm_target:project}});toast("Compose "+action+" completed.");showCommandResult("Compose "+project,{exit_code:0,stdout:d.output||""});await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerBuild(){
    const v=await askForm({title:"Build image",message:"Runs docker build on the remote host.",submit:"Build",fields:[{name:"image",label:"Image tag",placeholder:"my-app:dev"},{name:"context_path",label:"Remote build context directory",value:state.filePath||"."}]});
    if(!v)return;const image=v.image,contextPath=v.context_path;
    try{const d=await api("/api/docker/build?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,image,context_path:contextPath}});showCommandResult("Docker build",d);await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerExec(id){
    const v=await askForm({title:"Run command in container",message:id+". Runs once and returns the output; it is not an interactive shell.",submit:"Run",fields:[{name:"command",label:"Command",placeholder:"ls -la /app"}]});if(!v)return;
    const command=v.command;
    try{const d=await api("/api/docker/containers/"+encodeURIComponent(id)+"/exec?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,command}});showCommandResult("Docker exec · "+id,d);}catch(e){toast(e.message,true);}
  }
  function showCommandResult(title,result){
    let panel=$("#command-result");if(!panel){panel=document.createElement("section");panel.id="command-result";panel.className="panel";content.appendChild(panel);}
    panel.innerHTML='<div class="panel-head"><h2>'+esc(title)+' · exit '+esc(result.exit_code)+'</h2><button class="button button-xs" id="close-command-result">Close</button></div><pre class="code-block"></pre>';
    panel.querySelector("pre").textContent=(result.stdout||"")+(result.stderr?"\n"+result.stderr:"");$("#close-command-result").addEventListener("click",()=>panel.remove());panel.scrollIntoView({behavior:"smooth",block:"start"});
  }
  async function dockerImageRemove(image){
    if(!await confirmAction("Remove image?",image,true,"Remove"))return;
    try{await api("/api/docker/images/remove?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,image}});toast("Image removed.");await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerPull(){
    const v=await askForm({title:"Pull image",submit:"Pull",fields:[{name:"image",label:"Image reference",placeholder:"nginx:latest"}]});if(!v)return;
    const image=v.image;
    try{await api("/api/docker/images/pull?"+query({connection_id:active()}),{method:"POST",body:{confirm:true,image}});toast("Image pull completed.");await loadDocker();}catch(e){toast(e.message,true);}
  }
  async function dockerDetail(id,kind){
    try{
      const d=await api("/api/docker/containers/"+encodeURIComponent(id)+"/"+kind+"?"+query({connection_id:active(),tail:300}));
      const value=kind==="logs"?d.logs:JSON.stringify(d.item,null,2);
      let panel=$("#docker-detail");if(!panel){panel=document.createElement("section");panel.id="docker-detail";panel.className="panel";content.appendChild(panel);}
      panel.innerHTML='<div class="panel-head"><div><h2>Container '+esc(kind)+' · '+esc(id)+'</h2></div><button class="button button-xs" id="close-docker-detail">Close</button></div><pre class="code-block"></pre>';
      panel.querySelector("pre").textContent=value;$("#close-docker-detail").addEventListener("click",()=>panel.remove());panel.scrollIntoView({behavior:"smooth",block:"start"});
    }catch(e){toast(e.message,true);}
  }
  async function dockerAction(id,action){if(!await confirmAction(action.toUpperCase()+" container?",id+". This changes the remote Docker host.",action!=="start"))return;try{await api("/api/docker/containers/"+encodeURIComponent(id)+"/actions/"+action+"?"+query({connection_id:active()}),{method:"POST",body:{confirm:true}});toast("Docker "+action+" completed.");await loadDocker();}catch(e){toast(e.message,true);}}
  async function renderCompute(){
    content.innerHTML=heading("Compute & SSH","Manage live remote sessions and inspect host health.",'<button class="button button-primary" id="compute-connect">＋ Connect host</button>')+
      '<div class="split"><section class="panel"><div class="panel-head"><div><h2>SSH sessions</h2><p>Credentials are not persisted by this web runtime.</p></div></div><div id="host-list"></div></section><section class="panel"><div class="panel-head"><div><h2>Host metrics</h2><p>Reported by remote Linux utilities.</p></div><button class="button button-xs" id="metrics-refresh">Refresh</button></div><div id="host-metrics">'+empty("Select a host","Host metrics appear here after connecting.")+'</div></section></div>'+
      '<section class="panel"><div class="panel-head"><div><h2>My hosts</h2><p>Saved on the KubeDock computer, visible only to you. Passwords and keys are not saved.</p></div></div><div id="machine-list"></div></section>'+
      '<section class="panel"><div class="panel-head"><div><h2>System inspection</h2><p>Processes, services, ports, network, logs and packages on the active host.</p></div><div class="toolbar"><select id="system-kind"><option value="metrics">Metrics</option><option value="processes">Processes</option><option value="disk">Disk</option><option value="ports">Listening ports</option><option value="services">Services</option><option value="network">Network</option><option value="logs">System logs</option><option value="packages">Packages</option></select><button class="button button-primary" id="system-inspect">Inspect</button></div></div><div class="toolbar"><button class="button button-xs" id="terminate-process">Terminate PID</button><button class="button button-xs" id="service-action">Service action</button><button class="button button-xs button-danger" id="power-action">Reboot / shutdown</button></div><pre class="code-block" id="system-output">Select a system inspection.</pre></section>';
    $("#compute-connect").classList.toggle("hidden",state.role==="viewer");$("#compute-connect").addEventListener("click",openConnect);$("#metrics-refresh").addEventListener("click",loadMetrics);loadMachines();
    $("#host-list").innerHTML=state.connections.length?state.connections.map(c=>'<div class="host-card"><div><strong>'+esc(c.username+"@"+c.host)+'</strong><small>'+esc("SSH "+c.port+" · "+new Date(c.connected_at*1000).toLocaleString())+'</small></div><div class="table-actions"><button class="button button-xs" data-select-host="'+esc(c.id)+'">Use</button>'+(state.role==="viewer"?'':'<button class="button button-xs button-danger" data-disconnect="'+esc(c.id)+'">Disconnect</button>')+'</div></div>').join(""):empty("No active sessions","Connect to a remote Linux machine.");
    $("#host-list").querySelectorAll("[data-select-host]").forEach(b=>b.addEventListener("click",()=>{state.active=b.dataset.selectHost;render();}));
    $("#host-list").querySelectorAll("[data-disconnect]").forEach(b=>b.addEventListener("click",()=>disconnect(b.dataset.disconnect)));
    $("#system-inspect").addEventListener("click",()=>loadSystemInspection($("#system-kind").value));
    $("#system-kind").addEventListener("change",()=>loadSystemInspection($("#system-kind").value));
    $("#terminate-process").classList.toggle("hidden",state.role==="viewer");$("#service-action").classList.toggle("hidden",state.role==="viewer");$("#power-action").classList.toggle("hidden",state.role!=="admin");
    $("#terminate-process").addEventListener("click",terminateRemoteProcess);
    $("#service-action").addEventListener("click",remoteServiceAction);
    $("#power-action").addEventListener("click",remotePowerAction);
    await loadMetrics();await loadSystemInspection("metrics");
  }
  async function loadMetrics(){
    if(!active()){$("#host-metrics").innerHTML=empty("No active host","Connect to a host first.");return;}
    try{const d=await api("/api/connections/"+encodeURIComponent(active())+"/system");$("#host-metrics").innerHTML='<div class="small muted">Hostname</div><div style="font-weight:700;margin-bottom:10px">'+esc(d.hostname)+'</div><div class="small muted">Operating system</div><div style="margin-bottom:10px">'+esc(d.platform)+'</div><div class="small muted">Uptime</div><div style="margin-bottom:10px">'+esc(d.uptime)+'</div><div class="small muted">CPU cores</div><div style="margin-bottom:10px">'+esc(d.cpu)+'</div><div class="small muted">Memory</div><pre class="code-block">'+esc(d.memory)+'</pre><div class="small muted" style="margin-top:10px">Disk usage</div><pre class="code-block">'+esc(d.disk)+'</pre>';}catch(e){$("#host-metrics").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function loadSystemInspection(kind){
    $("#system-output").textContent="Collecting "+kind+"…";
    try{const d=await api("/api/system/"+kind+"?"+query({connection_id:active()}));$("#system-output").textContent=d.output||"No output returned.";}catch(e){$("#system-output").textContent=e.message;}
  }
  async function terminateRemoteProcess(){
    const v=await askForm({title:"Terminate process",submit:"Terminate",danger:true,fields:[{name:"pid",label:"Process ID",type:"number",min:2}]});
    if(!v)return;const pid=Number(v.pid);if(!Number.isInteger(pid)||pid<=1){toast("Enter a valid PID greater than 1.",true);return;}
    if(!await confirmAction("Terminate PID "+pid+"?","A termination signal is sent on the remote host.",true,"Terminate"))return;
    try{const d=await api("/api/system/process/terminate?"+query({connection_id:active()}),{method:"POST",body:{pid,confirm_pid:pid}});toast("Termination signal sent to PID "+pid);$("#system-output").textContent=d.output||"Process termination requested.";}catch(e){toast(e.message,true);}
  }
  async function remoteServiceAction(){
    const v=await askForm({title:"Manage service",submit:"Run",fields:[{name:"name",label:"Service name"},{name:"action",label:"Action",type:"select",options:["restart","start","stop"]}]});
    if(!v)return;const name=v.name,normalized=v.action,confirm_target=normalized+" service/"+name;
    if(!await confirmAction("Confirm service action",confirm_target+" on the remote host",true))return;
    try{const d=await api("/api/system/service?"+query({connection_id:active()}),{method:"POST",body:{name,action:normalized,confirm_target}});toast("Service "+normalized+" requested.");$("#system-output").textContent=d.output||"Service action completed.";}catch(e){toast(e.message,true);}
  }
  async function remotePowerAction(){
    const choice=await askForm({title:"Power action",submit:"Continue",danger:true,fields:[{name:"action",label:"Action",type:"select",options:["reboot","shutdown"]}]});
    if(!choice)return;const action=choice.action;
    try{
      const identity=await api("/api/system/identity?"+query({connection_id:active()}));
      const phrase=action.toUpperCase()+" "+identity.hostname;
      if(!await askForm({title:"Schedule "+action+"?",message:"This interrupts all remote workloads. Type exactly: "+phrase,submit:"Schedule "+action,danger:true,fields:[{name:"typed",label:"Confirmation",match:phrase}]}))return;
      const d=await api("/api/system/power?"+query({connection_id:active()}),{method:"POST",body:{action,confirm_target:identity.hostname,confirm_phrase:phrase}});
      toast("Power action scheduled for "+identity.hostname);$("#system-output").textContent=d.output||"Power action scheduled.";
    }catch(e){toast(e.message,true);}
  }
  async function renderFiles(){
    if(!requireHost()){content.innerHTML=heading("File Manager","Connect to a host to browse remote files.")+empty("No host connected","Remote file access requires an SSH session.");return;}
    content.innerHTML=heading("Remote file manager","Browse and edit UTF-8 files within the configured server-side root.")+
      '<div class="toolbar"><input id="file-path" placeholder="Remote path" value="'+esc(state.filePath)+'"><button class="button button-primary" id="file-go">Open path</button><button class="button" id="file-up">Parent</button><button class="button" id="file-mkdir">＋ Folder</button><input type="file" id="file-upload-input" class="hidden"><button class="button" id="file-upload">Upload file</button><input id="file-search" placeholder="Search file names"><button class="button" id="file-search-go">Search</button></div><section class="panel"><div class="panel-head"><div><h2>Remote directory</h2><p id="file-current-path">Loading…</p></div><button class="button button-xs" id="file-refresh">Refresh</button></div><div id="file-results">'+empty("Loading","Reading remote directory…")+'</div></section><p class="footer-note">Directory deletion is disabled. Text editor is limited to UTF-8 files up to 2 MB. File root is controlled by KUBEDOCK_REMOTE_FILE_ROOT or defaults to the remote user&#39;s home directory.</p>';
    $("#file-go").addEventListener("click",()=>{state.filePath=$("#file-path").value;loadFiles();});
    $("#file-path").addEventListener("keydown",e=>{if(e.key==="Enter"){state.filePath=e.target.value;loadFiles();}});
    $("#file-up").addEventListener("click",()=>{if(state.filePath===state.fileRoot)return;const p=state.filePath.replace(/\/$/,"").split("/");p.pop();const parent=p.join("/")||"/";state.filePath=parent.length<state.fileRoot.length?state.fileRoot:parent;loadFiles();});
    $("#file-refresh").addEventListener("click",loadFiles);
    $("#file-mkdir").addEventListener("click",makeFolder);
    $("#file-upload").classList.toggle("hidden",state.role==="viewer");$("#file-mkdir").classList.toggle("hidden",state.role==="viewer");$("#file-upload").addEventListener("click",()=>$("#file-upload-input").click());
    $("#file-upload-input").addEventListener("change",uploadFile);
    $("#file-search-go").addEventListener("click",searchFiles);
    $("#file-search").addEventListener("keydown",e=>{if(e.key==="Enter")searchFiles();});
    await loadFiles();
  }
  async function loadFiles(){
    $("#file-results").innerHTML='<div class="empty">Loading directory…</div>';
    try{const d=await api("/api/files?"+query({connection_id:active(),path:state.filePath}));state.filePath=d.path;state.fileRoot=d.root;$("#file-path").value=d.path;$("#file-current-path").textContent=d.path;
      if(!d.items.length){$("#file-results").innerHTML=empty("Empty directory","There are no visible entries in this directory.");return;}
      $("#file-results").innerHTML='<div class="file-list">'+d.items.map(x=>'<div class="file-row"><span>'+(x.is_dir?"📁":"▤")+'</span><div class="file-name"><button data-open-file="'+esc(x.path)+'" data-dir="'+(x.is_dir?"1":"0")+'">'+esc(x.name)+'</button></div><span class="file-meta">'+(x.is_dir?"Directory":formatBytes(x.size))+'</span><div class="table-actions">'+(x.is_dir?'':(state.role==="viewer" ? '<button class="button button-xs" data-download-file="'+esc(x.path)+'">Download</button>' : '<button class="button button-xs" data-edit-file="'+esc(x.path)+'">Edit</button><button class="button button-xs" data-download-file="'+esc(x.path)+'">Download</button><button class="button button-xs" data-rename-file="'+esc(x.path)+'">Rename</button><button class="button button-xs button-danger" data-delete-file="'+esc(x.path)+'">Delete</button>'))+'</div></div>').join("")+'</div>';
      $("#file-results").querySelectorAll("[data-open-file]").forEach(b=>b.addEventListener("click",()=>{if(b.dataset.dir==="1"){state.filePath=b.dataset.openFile;loadFiles();}else openEditor(b.dataset.openFile);}));
      $("#file-results").querySelectorAll("[data-edit-file]").forEach(b=>b.addEventListener("click",()=>openEditor(b.dataset.editFile)));
      $("#file-results").querySelectorAll("[data-delete-file]").forEach(b=>b.addEventListener("click",()=>deleteFile(b.dataset.deleteFile)));
      $("#file-results").querySelectorAll("[data-download-file]").forEach(b=>b.addEventListener("click",()=>downloadFile(b.dataset.downloadFile)));
      $("#file-results").querySelectorAll("[data-rename-file]").forEach(b=>b.addEventListener("click",()=>renameFile(b.dataset.renameFile)));
    }catch(e){$("#file-results").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  function formatBytes(n){if(!n)return"0 B";const u=["B","KB","MB","GB"];const i=Math.min(Math.floor(Math.log(n)/Math.log(1024)),3);return (n/Math.pow(1024,i)).toFixed(i?1:0)+" "+u[i];}
  async function openEditor(path){try{const d=await api("/api/files/read?"+query({connection_id:active(),path}));state.editingPath=d.path;$("#editor-title").textContent=d.path;$("#editor-content").value=d.content;$("#editor-dialog").showModal();}catch(e){toast(e.message,true);}}
  $("#editor-form").addEventListener("submit",async e=>{e.preventDefault();if(e.submitter?.value==="cancel"){$("#editor-dialog").close();return;}if(!await confirmAction("Save changes?",state.editingPath))return;try{await api("/api/files/write?"+query({connection_id:active()}),{method:"POST",body:{path:state.editingPath,content:$("#editor-content").value,confirm:true}});$("#editor-dialog").close();toast("Remote file saved.");await loadFiles();}catch(err){toast(err.message,true);}});
  async function uploadFile(event){
    const file=event.target.files?.[0];event.target.value="";if(!file)return;
    if(file.size>8_000_000){toast("Uploads are limited to 8 MB.",true);return;}
    const path=(state.filePath.replace(/\/$/,"")+"/"+file.name).replace(/^\/\//,"/");
    if(!await confirmAction("Upload "+file.name+"?","To "+path+". An existing file will be overwritten.",true,"Upload"))return;
    try{
      const bytes=new Uint8Array(await file.arrayBuffer());let binary="";
      for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
      await api("/api/files/upload?"+query({connection_id:active()}),{method:"POST",body:{path,content_base64:btoa(binary),confirm:true}});
      toast("File uploaded.");await loadFiles();
    }catch(e){toast(e.message,true);}
  }
  async function downloadFile(path){
    try{
      const d=await api("/api/files/download?"+query({connection_id:active(),path}));
      const binary=atob(d.content_base64),bytes=new Uint8Array(binary.length);
      for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
      const blob=new Blob([bytes]);const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=path.split("/").pop();a.click();URL.revokeObjectURL(url);
    }catch(e){toast(e.message,true);}
  }
  async function renameFile(path){
    const v=await askForm({title:"Rename file",message:path,submit:"Rename",fields:[{name:"name",label:"New name or destination path",value:path}]});
    if(!v||v.name===path)return;const name=v.name;
    const destination=name.startsWith("/")?name:(state.filePath.replace(/\/$/,"")+"/"+name);
    try{await api("/api/files/rename?"+query({connection_id:active()}),{method:"POST",body:{source:path,destination,confirm:true}});toast("File renamed.");await loadFiles();}catch(e){toast(e.message,true);}
  }
  async function searchFiles(){
    const q=$("#file-search").value.trim();if(!q)return loadFiles();
    $("#file-results").innerHTML='<div class="empty">Searching remote file names…</div>';
    try{
      const d=await api("/api/files/search?"+query({connection_id:active(),q,path:state.filePath,limit:200}));
      $("#file-current-path").textContent="Search results · "+d.visited+" entries scanned"+(d.truncated?" · capped":"");
      if(!d.items.length){$("#file-results").innerHTML=empty("No matches","No file names matched your search.");return;}
      $("#file-results").innerHTML='<div class="file-list">'+d.items.map(x=>'<div class="file-row"><span>'+(x.is_dir?"📁":"▤")+'</span><div class="file-name"><button data-search-open="'+esc(x.path)+'" data-dir="'+(x.is_dir?"1":"0")+'">'+esc(x.path)+'</button></div><span class="file-meta">'+(x.is_dir?"Directory":formatBytes(x.size))+'</span><div class="table-actions">'+(x.is_dir?'':(state.role==="viewer" ? '<button class="button button-xs" data-download-file="'+esc(x.path)+'">Download</button>' : '<button class="button button-xs" data-edit-file="'+esc(x.path)+'">Edit</button><button class="button button-xs" data-download-file="'+esc(x.path)+'">Download</button>'))+'</div></div>').join("")+'</div>';
      $("#file-results").querySelectorAll("[data-search-open]").forEach(b=>b.addEventListener("click",()=>{if(b.dataset.dir==="1"){state.filePath=b.dataset.searchOpen;loadFiles();}else openEditor(b.dataset.searchOpen);}));
      $("#file-results").querySelectorAll("[data-edit-file]").forEach(b=>b.addEventListener("click",()=>openEditor(b.dataset.editFile)));
      $("#file-results").querySelectorAll("[data-download-file]").forEach(b=>b.addEventListener("click",()=>downloadFile(b.dataset.downloadFile)));
    }catch(e){$("#file-results").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function deleteFile(path){if(!await confirmAction("Delete file permanently?",path,true,"Delete"))return;try{await api("/api/files/delete?"+query({connection_id:active()}),{method:"POST",body:{path,confirm:true}});toast("File deleted.");await loadFiles();}catch(e){toast(e.message,true);}}
  async function makeFolder(){const v=await askForm({title:"New folder",submit:"Create",fields:[{name:"name",label:"Folder name"}]});if(!v)return;const name=v.name;const path=(state.filePath.replace(/\/$/,"")+"/"+name).replace(/^\/\//,"/");try{await api("/api/files/mkdir?"+query({connection_id:active()}),{method:"POST",body:{path,confirm:true}});toast("Folder created.");await loadFiles();}catch(e){toast(e.message,true);}}
  async function renderTerminal(){
    if(!requireHost()){content.innerHTML=heading("Terminal","Connect to a host first.")+empty("No host connected","Terminal commands run on the selected remote machine.");return;}
    let settings={};try{settings=await api("/api/settings");}catch(e){}
    content.innerHTML=heading("Remote terminal","Run commands or open a streamed interactive SSH shell.")+
      (settings.can_use_shell?'':'<div class="notice">Interactive shell is disabled by default. Set <code>KUBEDOCK_WEB_ALLOW_SHELL=1</code> on the server to enable it.</div>')+
      '<section class="panel"><div class="panel-head"><div><h2>Interactive SSH shell</h2><p>Stream input and output over an authenticated WebSocket.</p></div><div class="table-actions"><span class="status warn" id="terminal-stream-status">Disconnected</span><button class="button button-primary" id="terminal-stream-start" '+(settings.can_use_shell?'':'disabled')+'>Start shell</button><button class="button" id="terminal-stream-close" disabled>Close</button></div></div><pre class="code-block" id="terminal-stream-output">Interactive terminal output will appear here.</pre><div class="toolbar" style="margin-top:12px"><input id="terminal-stream-input" placeholder="Type a command or terminal input" disabled><button class="button" id="terminal-stream-send" disabled>Send</button></div></section>'+
      '<section class="panel"><div class="panel-head"><div><h2>One-shot command runner</h2><p>Each execution is audited separately.</p></div></div><form id="terminal-form"><label>Command<textarea id="terminal-command" rows="4" placeholder="kubectl get pods -A" '+(settings.can_use_shell?'':'disabled')+'></textarea></label><div class="dialog-actions"><button class="button button-primary" '+(settings.can_use_shell?'':'disabled')+'>Run command</button></div></form></section><section class="panel"><div class="panel-head"><h2>Command output</h2><span class="small muted" id="terminal-status">No command executed</span></div><pre class="code-block" id="terminal-output">Output will appear here.</pre></section>';
    $("#terminal-stream-start").addEventListener("click",startInteractiveTerminal);
    $("#terminal-stream-close").addEventListener("click",closeInteractiveTerminal);
    $("#terminal-stream-send").addEventListener("click",sendTerminalInput);
    $("#terminal-stream-input").addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();sendTerminalInput();}});
    $("#terminal-form").addEventListener("submit",async e=>{e.preventDefault();const command=$("#terminal-command").value.trim();if(!command)return;if(!await confirmAction("Execute on the remote host?",command,true,"Run"))return;$("#terminal-status").textContent="Running…";try{const d=await api("/api/terminal/execute?"+query({connection_id:active()}),{method:"POST",body:{command,confirm:true}});$("#terminal-output").textContent=d.stdout+(d.stderr?"\n"+d.stderr:"");$("#terminal-status").textContent="Exit code "+d.exit_code; }catch(err){$("#terminal-output").textContent=err.message;$("#terminal-status").textContent="Failed";}});
  }
  function startInteractiveTerminal(){
    if(state.terminalSocket && state.terminalSocket.readyState===WebSocket.OPEN)return;
    const scheme=location.protocol==="https:"?"wss:":"ws:";
    const socket=new WebSocket(scheme+"//"+location.host+"/api/terminal/ws?"+query({connection_id:active()}));
    state.terminalSocket=socket;state.terminalRaw="";$("#terminal-stream-output").textContent="";$("#terminal-stream-status").textContent="Connecting…";
    socket.addEventListener("open",()=>socket.send(JSON.stringify({token:state.token})));
    socket.addEventListener("message",event=>{
      let message;try{message=JSON.parse(event.data);}catch(e){return;}
      if(message.type==="ready"){
        $("#terminal-stream-status").textContent="Connected";
        $("#terminal-stream-input").disabled=false;$("#terminal-stream-send").disabled=false;$("#terminal-stream-close").disabled=false;$("#terminal-stream-start").disabled=true;
      }else if(message.type==="output"){
        const output=$("#terminal-stream-output");state.terminalRaw=(state.terminalRaw+message.data).slice(-200000);output.textContent=terminalText(state.terminalRaw);output.scrollTop=output.scrollHeight;
      }else if(message.type==="exit"){
        $("#terminal-stream-status").textContent="Exited ("+message.code+")";closeInteractiveTerminal(false);
      }else if(message.type==="error"){toast(message.message||"Terminal error",true);}
    });
    socket.addEventListener("close",()=>{if($("#terminal-stream-status"))$("#terminal-stream-status").textContent="Disconnected";if($("#terminal-stream-input"))$("#terminal-stream-input").disabled=true;if($("#terminal-stream-send"))$("#terminal-stream-send").disabled=true;if($("#terminal-stream-close"))$("#terminal-stream-close").disabled=true;if($("#terminal-stream-start"))$("#terminal-stream-start").disabled=false;});
    socket.addEventListener("error",()=>toast("Interactive terminal connection failed.",true));
  }
  function sendTerminalInput(){
    const socket=state.terminalSocket;if(!socket||socket.readyState!==WebSocket.OPEN)return;
    const input=$("#terminal-stream-input"),data=input.value;if(!data)return;
    socket.send(JSON.stringify({type:"input",data:data+"\n"}));input.value="";
  }
  function closeInteractiveTerminal(closeSocket=true){
    const socket=state.terminalSocket;state.terminalSocket=null;
    if(socket&&socket.readyState===WebSocket.OPEN){if(closeSocket)socket.send(JSON.stringify({type:"close"}));socket.close();}
    if($("#terminal-stream-status"))$("#terminal-stream-status").textContent="Disconnected";
    if($("#terminal-stream-input"))$("#terminal-stream-input").disabled=true;
    if($("#terminal-stream-send"))$("#terminal-stream-send").disabled=true;
    if($("#terminal-stream-close"))$("#terminal-stream-close").disabled=true;
    if($("#terminal-stream-start"))$("#terminal-stream-start").disabled=false;
  }
  async function renderOps(){
    if(!requireHost()){content.innerHTML=heading("Ops Mind","Read-only evidence collection from a remote host.")+empty("No host connected","Connect to a host to collect operational evidence.");return;}
    content.innerHTML=heading("Ops Mind","Collect infrastructure evidence without making changes.",'<button class="button button-primary" id="collect-evidence">Collect evidence</button>')+
      '<div class="notice info">AI analysis sends collected host, workload, event and Docker evidence to the server-configured provider. Use only a provider approved for your infrastructure data. AI output is advisory and never executes remediation.</div><section class="panel"><div class="panel-head"><div><h2>Evidence snapshot</h2><p id="evidence-time">No snapshot collected</p></div></div><label>Investigation question<textarea id="ops-question" rows="2" placeholder="What could explain the recent pod restarts?"></textarea></label><div class="dialog-actions"><button class="button button-primary" id="analyze-evidence">Analyze with configured AI</button></div><div id="ai-answer" class="hidden"></div><div id="evidence-results">'+empty("Ready","Select Collect evidence to query the host.")+'</div></section><section class="panel"><div class="panel-head"><div><h2>Recent operations</h2><p>Action metadata only; credentials and command output are excluded.</p></div><button class="button button-xs" id="audit-refresh">Refresh</button></div><div id="audit-results"></div></section>';
    $("#collect-evidence").addEventListener("click",collectEvidence);$("#analyze-evidence").classList.toggle("hidden",state.role==="viewer");$("#analyze-evidence").addEventListener("click",analyzeEvidence);$("#audit-refresh").addEventListener("click",loadAudit);await loadAudit();
  }
  async function analyzeEvidence(){
    const question=$("#ops-question").value.trim();if(!question){toast("Enter an investigation question first.",true);return;}
    $("#ai-answer").classList.remove("hidden");$("#ai-answer").innerHTML='<div class="empty">Analyzing collected infrastructure evidence…</div>';
    try{const d=await api("/api/ops-mind/analyze?"+query({connection_id:active()}),{method:"POST",body:{question}});
      $("#ai-answer").innerHTML='<section class="panel" style="margin-top:14px"><div class="panel-head"><div><h3>Ops Mind analysis</h3><p>'+esc(d.model)+' · '+esc(new Date(d.generated_at*1000).toLocaleString())+'</p></div><span class="status good">AI response</span></div><pre class="code-block"></pre></section>';
      $("#ai-answer").querySelector("pre").textContent=d.answer;
    }catch(e){$("#ai-answer").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function collectEvidence(){
    $("#evidence-results").innerHTML='<div class="empty">Collecting read-only evidence…</div>';
    try{const d=await api("/api/ops-mind/snapshot?"+query({connection_id:active()}));$("#evidence-time").textContent="Collected "+new Date(d.collected_at*1000).toLocaleString()+" · "+d.mode;$("#evidence-results").innerHTML='<div class="evidence-grid">'+Object.entries(d.evidence).map(([key,v])=>'<article class="evidence-card"><h3>'+esc(key.replaceAll("_"," "))+' <span class="status '+(v.status==="collected"?"good":"warn")+'">'+esc(v.status)+'</span></h3><pre>'+esc(v.output||v.reason||"No output")+'</pre></article>').join("")+'</div>';}catch(e){$("#evidence-results").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function loadAudit(){
    try{const d=await api("/api/operations?limit=100");const items=d.items||[];$("#audit-results").innerHTML=items.length?'<div class="table-wrap"><table><thead><tr><th>Time</th><th>Category</th><th>Action</th><th>Target</th><th>Status</th></tr></thead><tbody>'+items.map(x=>'<tr><td>'+esc(x.timestamp)+'</td><td>'+esc(x.category)+'</td><td>'+esc(x.action)+'</td><td>'+esc(x.target)+'</td><td><span class="status '+(x.status==="succeeded"?"good":"bad")+'">'+esc(x.status)+'</span></td></tr>').join("")+'</tbody></table></div>':empty("No operations recorded","Confirmed actions will appear here.");}catch(e){$("#audit-results").innerHTML='<div class="notice">'+esc(e.message)+'</div>';}
  }
  async function renderSettings(){
    let d={};try{d=await api("/api/settings");}catch(e){}
    content.innerHTML=heading("Settings","Runtime configuration and security posture.")+
      '<div class="split"><section class="panel"><div class="panel-head"><h2>Web runtime</h2><span class="status good">Standalone</span></div><div class="host-card"><div><strong>SSH host-key policy</strong><small>Unknown keys are rejected</small></div><span class="status good">Strict</span></div><div class="host-card"><div><strong>Remote HTTPS</strong><small>Required for non-loopback clients</small></div><span class="status good">Enforced</span></div><div class="host-card"><div><strong>Signed in with Google</strong><small>'+esc(state.email||"")+'</small></div></div><div class="host-card"><div><strong>Remote shell</strong><small>Environment-controlled capability</small></div><span class="status '+(d.can_use_shell?"warn":"good")+'">'+(d.can_use_shell?"Enabled":"Disabled for this session")+'</span></div></section><section class="panel"><div class="panel-head"><h2>Configuration</h2></div><div class="small muted">Appearance</div><select id="theme-select"><option value="midnight">Midnight</option><option value="cyberpunk">Cyberpunk Neon</option><option value="rose-gold">Rose Gold</option></select><div class="small muted">Remote file root</div><p>'+esc(d.file_root||"Not available")+'</p><div class="small muted">AI provider integration</div><p>'+esc(d.ai_provider||"Not available")+'</p><div class="small muted">Transport</div><p>'+esc(d.remote_transport||"Not available")+'</p><div class="notice info">Set server environment variables before startup. Secrets are never written to this browser&#39;s persistent storage.</div><button class="button button-danger" id="logout">Sign out</button></section></div><p class="footer-note">SSH sessions and credentials exist only in server memory and are removed when the web process stops. Audit metadata is stored in the server user&#39;s KubeDock data directory.</p>';
    $("#theme-select").value=state.theme;$("#theme-select").addEventListener("change",e=>{applyTheme(e.target.value);savePreferences();});
    $("#logout").addEventListener("click",signOut);
  }
  function openConnect(){if(!state.token){openSignIn();return;}$("#connect-dialog").showModal();}
  async function disconnect(id){if(!await confirmAction("Disconnect this SSH session?","",true,"Disconnect"))return;try{await api("/api/connections/"+encodeURIComponent(id),{method:"DELETE"});if(state.active===id)state.active="";toast("SSH session disconnected.");await render();}catch(e){toast(e.message,true);}}
  $("#connect-form").addEventListener("submit",async e=>{
    e.preventDefault();const formElement=e.currentTarget;if(e.submitter?.value==="cancel"){$("#connect-dialog").close();return;}const form=new FormData(formElement);const key=form.get("auth_type")==="key";
    const body={host:form.get("host"),port:Number(form.get("port")),username:form.get("username")};
    if(key){body.private_key=form.get("private_key");body.passphrase=form.get("passphrase")||null;}else body.password=form.get("password");
    $("#connect-submit").disabled=true;$("#connect-submit").textContent="Connecting…";
    try{const d=await api("/api/connections",{method:"POST",body});state.active=d.id;$("#connect-dialog").close();formElement.reset();$("#connect-form [name=port]").value="22";toast("Connected to "+d.host);await render();}
    catch(err){toast(err.message,true);}finally{$("#connect-submit").disabled=false;$("#connect-submit").textContent="Establish SSH session";$("#connect-form [name=password]").value="";$("#connect-form [name=private_key]").value="";$("#connect-form [name=passphrase]").value="";}
  });
  $("#auth-type").addEventListener("change",e=>{const key=e.target.value==="key";$("#password-field").classList.toggle("hidden",key);$("#key-field").classList.toggle("hidden",!key);$("#passphrase-field").classList.toggle("hidden",!key);});
  $("#account-button").addEventListener("click",()=>state.token?signOut():openSignIn());
  $("#quick-connect").addEventListener("click",openConnect);
  $("#navigation").addEventListener("click",e=>{const a=e.target.closest("[data-page]");if(!a)return;e.preventDefault();history.replaceState(null,"","#"+a.dataset.page);setPage(a.dataset.page);});
  $("#active-connection").addEventListener("change",e=>{state.active=e.target.value;render();});
  content.addEventListener("click",e=>{if(e.target.id==="open-signin")openSignIn();const link=e.target.closest(".module-link");if(link){const p=link.getAttribute("href").slice(1);setPage(p);}});
  $("#connect-dialog").addEventListener("click",e=>{if(e.target===e.currentTarget)e.currentTarget.close();});
  const initial=location.hash.replace("#","");if(pageTitle[initial])state.page=initial;
  applyTheme(state.theme);
  setPage(state.page);
  if(!state.token)openSignIn();
})();
