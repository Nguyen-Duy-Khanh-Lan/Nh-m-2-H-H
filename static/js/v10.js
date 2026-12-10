/* V10.0: optional offline Ollama engine; explicit cloud choice per feature. */
'use strict';
let v10ProviderStatus=null;
let v10Pollers=new Map();
const v10Other=p=>p==='ollama'?'gemini':'ollama';
const v10Name=p=>p==='ollama'?'Local AI · Qwen3-VL':'Gemini API';

async function v10RefreshProviders(){
  try{
    const r=await requestJSON('/api/ai/providers');
    v10ProviderStatus=r.providers;
    const local=r.providers?.ollama;
    const localReady=local?.available&&local?.installed;
    const gemini=r.providers?.gemini;
    for(const id of ['camera-engine-health','video-engine-health']){
      const el=$(id);if(!el)continue;
      el.textContent=localReady?`✓ Ollama sẵn sàng · ${local.model}`:
        local?.available?`Cần tải model: ollama pull ${local.model}`:'Ollama chưa chạy · Gemini vẫn dùng được nếu có key';
    }
    if(!window.__v10EngineInitial){
      window.__v10EngineInitial=true;
      const preference=localReady?'ollama':gemini?.configured?'gemini':'ollama';
      ['camera-engine','video-engine','live-ask-engine','video-ask-engine'].forEach(id=>{if($(id)){let saved=null;try{if(['camera-engine','video-engine'].includes(id))saved=localStorage.getItem('bv11_manual_'+id)}catch(_){};$(id).value=['ollama','gemini'].includes(saved)?saved:preference;}});
    }
  }catch(error){
    for(const id of ['camera-engine-health','video-engine-health'])if($(id))$(id).textContent='Chưa đọc được trạng thái AI';
  }
}

function v10EventRows(analysis){
  const events=(analysis?.events||[]).slice(0,8);
  if(!events.length)return '<p class="subtle">Không có sự kiện đủ rõ.</p>';
  return `<div class="v10-event-brief">${events.map(e=>`<div>${sec(e.start_time)}–${sec(e.end_time)} · ${esc(e.behavior||'Chưa rõ')} <small>(${esc(e.category_label || ({normal:'Sinh hoạt (cũ)',work:'Học/Làm (cũ)',sport:'Thể thao (cũ)',social:'Tương tác (cũ)',review:'Cần xem lại (cũ)'})[e.category] || 'Chưa đủ dữ liệu')})</small></div>`).join('')}</div>`;
}
function renderV10Comparison(session,placement){
  const a=session.analysis||{};
  const origin=a.provider||session.ai_provider||'gemini';
  const target=placement==='video'?$('video-comparison'):$('history-comparison');
  if(!target)return;
  if(placement==='history'&&session.kind!=='video'){target.hidden=true;return}
  if(!session.analysis || session.status!=='completed'){target.hidden=true;return}
  target.hidden=false;
  const alt=v10Other(origin);
  const compared=(a.comparisons||{})[alt];
  const original=`<div class="v10-compare-card"><strong>${v10Name(origin)} · Kết quả gốc</strong><p>${esc(a.summary||'Không có mô tả')}</p><span class="v10-ai-chip">${Number(a.event_count)||0} sự kiện</span>${v10EventRows(a)}</div>`;
  const second=compared?.status==='completed'?`<div class="v10-compare-card"><strong>${v10Name(alt)} · Kết quả bổ sung</strong><p>${esc(compared.analysis?.summary||'Không có mô tả')}</p><span class="v10-ai-chip">${Number(compared.analysis?.event_count)||0} sự kiện · ${compared.elapsed_sec??'—'} giây</span>${v10EventRows(compared.analysis)}</div>`:
    `<div class="v10-compare-card"><strong>${v10Name(alt)}</strong><p>${compared?.status==='failed'?esc(compared.error||'Phân tích thất bại'):compared?.status==='queued'?'Đang chờ trong hàng đợi…':compared?.status==='analyzing'?'AI đang phân tích đối chiếu…':'Chưa phân tích bằng AI còn lại.'}</p></div>`;
  const button=`<button type="button" class="btn secondary" data-v10-compare="${session.id}" data-provider="${alt}" ${['queued','analyzing'].includes(compared?.status)?'disabled':''}>${compared?.status==='completed'?'Phân tích lại':'Chạy phân tích '+v10Name(alt)}</button>`;
  const body=`<div class="eyebrow">V10.0 · DUAL AI</div><h3>So sánh hai bộ máy AI</h3><div class="v10-compare-grid">${original}${second}</div><p class="subtle">Hai kết quả giữ riêng trong SQLite. So sánh số sự kiện không chứng minh AI nào chính xác hơn.</p>${button}`;
  if(placement==='video'){
    const bodyNode=$('video-comparison-body');if(bodyNode)bodyNode.innerHTML=body;
    const old=$('video-compare-btn');if(old){old.hidden=true;old.style.display='none'}
  }else target.innerHTML=body;
  const parent=placement==='video'?$('video-comparison-body'):target;
  parent?.querySelectorAll('[data-v10-compare]').forEach(btn=>btn.onclick=async()=>{
    const provider=btn.dataset.provider;
    if(provider==='gemini'&&!confirm('Bạn đồng ý gửi video gốc đến dịch vụ Gemini để so sánh?'))return;
    btn.disabled=true;
    try{
      await POST(`/api/session/${session.id}/compare`,{provider});
      toast('Đã gửi video cho AI còn lại. Kết quả sẽ được lưu riêng.');
      v10PollComparison(session.id,placement);
    }catch(e){toast(e.message,true);btn.disabled=false;}
  });

}
window.renderV10Comparison=renderV10Comparison;

function v10PollComparison(sid,placement){
  const key=sid+'-'+placement;
  clearInterval(v10Pollers.get(key));
  let ticks=0;
  const timer=setInterval(async()=>{
    if(++ticks>130){clearInterval(timer);v10Pollers.delete(key);return}
    try{
      const r=await requestJSON(`/api/session/${sid}`),a=r.session.analysis||{};
      if(placement==='video'&&uploadedVideo===sid)renderV10Comparison(r.session,'video');
      if(placement==='history'&&historySelected===sid)renderV10Comparison(r.session,'history');
      const comparisons=Object.values(a.comparisons||{});
      if(comparisons.length&&comparisons.every(x=>['completed','failed'].includes(x.status))){clearInterval(timer);v10Pollers.delete(key)}
    }catch{clearInterval(timer);v10Pollers.delete(key)}
  },2200);
  v10Pollers.set(key,timer);
}

if(page==='camera'&&$('camera-engine')){
  $('camera-engine').onchange=async()=>{
    if(!liveID)return;
    try{
      const r=await POST('/api/live/provider',{provider:$('camera-engine').value});
      toast(`${v10Name(r.provider)} sẽ phân tích ở cửa sổ camera tiếp theo; video tiếp tục ghi.`);
    }catch(e){toast(e.message,true);await pollLive()}
  };
}
v10RefreshProviders();
setInterval(v10RefreshProviders,30000);

// V11.5: the old injected GPU panel was removed to avoid duplicate telemetry.
