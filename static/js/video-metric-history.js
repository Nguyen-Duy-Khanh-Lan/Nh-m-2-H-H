/* V11.9 – persisted OS measurements for prior video sessions, not mock data. */
(() => {
  'use strict';
  if (document.body.dataset.page !== 'dashboard') return;
  const el=id=>document.getElementById(id);
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const number=x=>(x!==null&&x!==undefined&&x!==''&&Number.isFinite(Number(x)))?Number(x):null;
  const fmt=(x,unit='',digits=1)=>number(x)===null?'—':number(x).toLocaleString('vi-VN',{maximumFractionDigits:digits})+unit;
  const humanDate=x=>{try{return x?new Date(x).toLocaleString('vi-VN'):'—'}catch{return '—'}};
  const chart=el('vh-chart');const NS='http://www.w3.org/2000/svg';
  const node=(tag,attrs={},content)=>{const n=document.createElementNS(NS,tag);for(const [key,value]of Object.entries(attrs))n.setAttribute(key,String(value));if(content!==undefined)n.textContent=content;return n};
  let serial=0, chosen=(new URLSearchParams(window.location.search)).get('video');
  async function get(url){const response=await fetch(url,{cache:'no-store'});let data;try{data=await response.json()}catch{throw Error('Máy chủ không trả JSON')};if(!response.ok||data.ok===false)throw Error(data.error||'Không lấy được dữ liệu');return data}
  async function list(){
    const select=el('vh-session');if(!select)return;
    const current=chosen||select.value;
    select.disabled=true;
    try{
      const result=await get('/api/performance/video-history');
      const items=result.items||[];
      select.replaceChildren();
      if(!items.length){select.append(new Option('Chưa có phiên video đã lưu',''));el('vh-state').textContent='Chưa có dữ liệu lịch sử.';return}
      for(const s of items){const label=`${s.kind==='camera'?'Camera':s.filename||'Video'} · ${humanDate(s.created_at)} · ${s.has_saved_samples?'Có mẫu đo':'Chỉ số tổng hợp'}`;select.append(new Option(label,s.id));}
      select.value=items.some(x=>x.id===current)?current:items[0].id;
      await detail(select.value);
    }catch(error){el('vh-state').textContent=error.message;}
    finally{select.disabled=false;}
  }
  function plot(samples, key, label){
    chart.replaceChildren();
    const rows=(samples||[]).map(x=>[number(x.at_sec),number(x[key])]).filter(([t,v])=>t!==null&&v!==null);
    const left=48,right=855,top=18,bottom=200;
    if(rows.length<2){chart.append(node('text',{x:440,y:117,'text-anchor':'middle',fill:'currentColor','font-size':14},'Chưa đủ mẫu đo để vẽ biểu đồ.'));return}
    const minT=Math.min(...rows.map(x=>x[0])),maxT=Math.max(...rows.map(x=>x[0]));
    const mx=Math.max(label.includes('(%)')?100:0,...rows.map(x=>x[1]),1),mxRound=Math.ceil(mx/5)*5;
    for(let i=0;i<=4;i++){
      const y=bottom-(i/4)*(bottom-top);
      chart.append(node('line',{x1:left,y1:y,x2:right,y2:y,stroke:'var(--line)'}));
      chart.append(node('text',{x:38,y:y+4,'text-anchor':'end',fill:'var(--muted)','font-size':11},String(Math.round(mxRound*i/4))));
    }
    let points='';
    for(const [t,v]of rows){const x=left+(t-minT)/Math.max(.01,maxT-minT)*(right-left),y=bottom-v/mxRound*(bottom-top);points+=`${x.toFixed(1)},${y.toFixed(1)} `}
    chart.append(node('polyline',{points:points.trim(),fill:'none',stroke:'#35c7dc','stroke-width':3,'stroke-linejoin':'round','stroke-linecap':'round'}));
    chart.append(node('text',{x:left,y:226,fill:'var(--muted)','font-size':11},`${fmt(minT,'s')}`));
    chart.append(node('text',{x:right,y:226,fill:'var(--muted)','font-size':11,'text-anchor':'end'},`${fmt(maxT,'s')}`));
  }
  async function detail(id){
    if(!/^[a-f0-9]{32}$/.test(id))return;
    const seq=++serial;chosen=id;
    el('vh-state').textContent='Đang đọc số đo đã lưu…';
    try{
      const r=await get(`/api/performance/video-history/${id}`);if(seq!==serial)return;
      const x=r.detail,stats=x.stats||{};
      el('vh-title').textContent=`${x.kind==='camera'?'Camera AI':x.filename||'Video'} · ${humanDate(x.created_at)}`;
      el('vh-summary').innerHTML=[
        ['Xử lý',fmt(x.elapsed_sec,' s',2)],
        ['Chờ hàng đợi',fmt(x.queue_wait_sec,' s',3)],
        ['CPU toàn máy TB',fmt(stats.cpu_system_avg,'%',1)],
        ['RAM Flask cao nhất',fmt(stats.flask_peak_observed??x.rss_peak_mb,' MB',1)],
        ['GPU cao nhất',fmt(stats.gpu_peak_observed,'%',1)],
        ['VRAM cao nhất',fmt(stats.vram_peak_observed,' MB',1)]
      ].map(([key,value])=>`<div class="vh-metric"><span>${esc(key)}</span><strong>${esc(value)}</strong></div>`).join('');
      el('vh-state').textContent=x.has_saved_samples?`${x.samples.length} mẫu thực đã lưu · Số đo toàn máy có thể bao gồm ứng dụng khác.`:(x.message||'Không có mẫu chi tiết.');
      const csv=el('vh-csv');csv.hidden=!x.has_saved_samples;if(x.has_saved_samples){csv.href=`/api/os-lab/runs/${x.run_id}/samples.csv`}
      const pick=el('vh-metric'); const render=()=>plot(x.samples,pick.value,pick.selectedOptions[0]?.textContent||'');
      pick.onchange=render;render();
    }catch(error){if(seq===serial){el('vh-state').textContent='Không đọc được lịch sử: '+error.message;el('vh-summary').replaceChildren();chart.replaceChildren()}}
  }
  el('vh-session')?.addEventListener('change',e=>detail(e.target.value));
  el('vh-refresh')?.addEventListener('click',list);
  list();
})();
