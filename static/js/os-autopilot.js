/* BehaviorVision V11.2: compact, opt-in OS Autopilot controller. */
'use strict';
(() => {
  const toggle = document.getElementById('bv-autopilot-toggle');
  if (!toggle) return;
  const switchLabel = document.getElementById('bv-auto-switch-label');
  const mode = document.getElementById('bv-auto-mode');
  const engineIds = ['video-engine', 'camera-engine'];
  let current = null, busy = false, requestInFlight = false, requestVersion = 0;
  window.__bvAutopilot = {enabled: false};

  const storageKey = id => 'bv11_manual_' + id;
  const save = (key,value) => {try {localStorage.setItem(key,value)} catch (_) {}};
  const load = key => {try {return localStorage.getItem(key)} catch (_) {return null}};
  function rememberManual(){
    if (current?.enabled) return;
    for (const id of engineIds){
      const el = document.getElementById(id);
      if(el && ['ollama','gemini'].includes(el.value))save(storageKey(id),el.value);
    }
  }
  function restoreManual(){
    for (const id of engineIds){
      const el = document.getElementById(id);
      if(!el) continue;
      const saved = load(storageKey(id));
      if(['ollama','gemini'].includes(saved))el.value = saved;
    }
  }
  engineIds.forEach(id=>{
    const el=document.getElementById(id);
    if(el)el.addEventListener('change',()=>{if(!current?.enabled)save(storageKey(id),el.value)});
  });
  function applyState(state){
    const prior=current;
    if(prior && !prior.enabled && state.enabled)rememberManual();
    if(prior && prior.enabled && !state.enabled)restoreManual();
    current=state;
    window.__bvAutopilot={enabled:!!state.enabled};
    toggle.checked=!!state.enabled;
    toggle.disabled=busy;
    switchLabel.textContent=state.enabled?'ON':'OFF';
    mode.textContent=state.enabled?'Đang bật · Tự điều phối tác vụ mới':'Đang tắt · Bạn tự chọn cấu hình';
    for (const id of engineIds){
      const el=document.getElementById(id);
      if(!el)continue;
      el.disabled=!!state.enabled;
      el.title=state.enabled?'Tắt Autopilot để chọn AI thủ công.':'';
    }
  }
  async function reload(){
    if (busy || requestInFlight) return;
    requestInFlight=true;
    const version=requestVersion;
    try {
      const result=await requestJSON('/api/autopilot');
      if (!busy && version===requestVersion)applyState(result.autopilot);
    }catch(err){
      if (!busy && version===requestVersion){
        toggle.disabled=true;
        mode.textContent='Không kết nối được bộ điều phối';
      }
    }finally{requestInFlight=false}
  }
  async function configure(enabled){
    requestVersion++;
    busy=true;
    toggle.disabled=true;
    try {
      // Compact mode has no cloud-consent control: never grant automatic Gemini access.
      const result=await POST('/api/autopilot',{enabled,allow_gemini:false});
      busy=false;
      applyState(result.autopilot);
      toast(enabled?'Đã bật OS Autopilot.':'Đã tắt OS Autopilot; trở lại chế độ thủ công.');
    }catch(err){
      busy=false;
      toast(err.message,true);
      await reload();
    }
  }
  toggle.addEventListener('change',()=>{
    if(busy || !current)return;
    if(!current.enabled && toggle.checked)rememberManual();
    configure(toggle.checked);
  });
  reload();
  setInterval(reload,4000);
})();
