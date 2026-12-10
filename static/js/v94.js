/* V9.4 - session replay, real event analytics and human review. No mock events. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const fmt = v => { const n=Math.max(0,Number(v)||0);return `${String(Math.floor(n/60)).padStart(2,'0')}:${String(Math.floor(n%60)).padStart(2,'0')}`; };
  const labels={sport:'Di chuyển và vận động',work:'Học tập và làm việc',social:'Giao tiếp và tương tác',normal:'Sinh hoạt thường ngày',review:'Sự kiện bất thường'};
  const safe = v => String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const showError = e => { if(typeof toast==='function')toast(e.message||String(e),true); };
  const fetchJson = async (url, init) => { const r=await fetch(url,init);let result;try{result=await r.json()}catch{throw Error(`Server không trả JSON (HTTP ${r.status})`)}if(!r.ok||result.ok===false)throw Error(result.error||`HTTP ${r.status}`);return result;};

  // V11.5: System Monitor telemetry, recording and I/O use one live API.
  if(document.body.dataset.page!=='history')return;

  async function refreshAnalytics(){
    const btn=byId('v94-analytics-refresh');if(btn)btn.disabled=true;
    try{
      const r=await fetchJson('/api/analytics/overview');
      byId('v94-session-count').textContent=r.sessions;
      byId('v94-event-count').textContent=r.total_events;
      byId('v94-risk-count').textContent=Number(r.risk_counts.review||0)+Number(r.risk_counts.priority||0);
      byId('v94-recorded-count').textContent=r.recorded_camera_sessions;
      const current=r.fixed_category_counts||{};
      const total=Object.values(current).reduce((s,v)=>s+Number(v||0),0);
      const rows=Object.entries(current).filter(([,n])=>Number(n)>0);
      byId('v94-category-bars').innerHTML=rows.length?rows.map(([cat,n])=>
        `<div class="v94-bar-row"><div><span>${safe(r.fixed_category_labels?.[cat]||labels[cat]||cat)}</span><strong>${Number(n)}</strong></div><div class="v94-bar"><span style="width:${Math.max(2,Number(n)/total*100)}%"></span></div></div>`).join(''):
        '<div class="empty-state">Chưa có sự kiện theo bộ 5 nhóm mới. Lịch sử cũ được giữ nguyên.</div>';
      if(byId('v94-legacy-count'))byId('v94-legacy-count').textContent=Number(r.legacy_event_count||0)>0?`${Number(r.legacy_event_count)} sự kiện cũ được giữ lại, không tự chuyển nhãn.`:'';
    }catch(e){byId('v94-category-bars').textContent='Không tải được thống kê: '+e.message}
    finally{if(btn)btn.disabled=false}
  }
  byId('v94-analytics-refresh')?.addEventListener('click',refreshAnalytics);
  byId('history-refresh')?.addEventListener('click',()=>setTimeout(refreshAnalytics,350));
  refreshAnalytics();

  let activeSid=null;
  let renderSerial=0;
  // Existing V9.3 function regenerates history-detail after each user interaction.
  // Observe the new video element and inject an interactive timeline without replacing
  // any existing controls or event handlers.
  async function enrichHistory(){
    const detail=byId('history-detail');if(!detail)return;
    const video=detail.querySelector('#history-video');
    const sid=(video?.getAttribute('src')?.match(/\/api\/session\/([a-f0-9]{32})\/video/)||[])[1] || (byId('history-export')?.getAttribute('href')?.match(/\/api\/session\/([a-f0-9]{32})\/export/)||[])[1];
    if(!sid || detail.querySelector('.v94-verdict, .v94-replay'))return;
    if(video)video.dataset.v94Ready='1';
    const serial=++renderSerial;
    activeSid=sid;
    const cards=[...detail.querySelectorAll('.event-card')];
    if(!video && !cards.length)return;
    let result;
    try{result=await fetchJson(`/api/session/${sid}`)}catch(e){showError(e);return}
    if(serial!==renderSerial || !video.isConnected)return;
    const session=result.session;
    const events=session.analysis?.events||[];
    if(video){
    const box=document.createElement('section');box.className='v94-replay';box.setAttribute('aria-label','Timeline phân tích của video đã lưu');
    const title=document.createElement('div');title.className='v94-replay-title';
    title.innerHTML='<strong>Timeline phát lại hành vi</strong><small>Nhấn vào dấu sự kiện để tua video và đối chiếu bằng chứng.</small>';
    const rail=document.createElement('div');rail.className='v94-replay-track';
    const times=document.createElement('div');times.className='v94-replay-times';
    const caption=document.createElement('div');caption.className='v94-replay-caption';
    const duration=Math.max(1,Number(session.duration)||Number(video.duration)||1);
    const seek = (seconds) => {video.currentTime=Math.max(0,Math.min(duration,Number(seconds)||0)); video.play().catch(()=>{});};
    function renderMarkers(){
      const mediaDuration=Number.isFinite(video.duration)?video.duration:0;
      const max=Math.max(duration,mediaDuration,1);
      rail.replaceChildren();
      const player=document.createElement('div');player.className='v94-playhead';rail.append(player);
      if(!events.length){const empty=document.createElement('span');empty.className='v94-no-markers';empty.textContent='Chưa có sự kiện Gemini trong phiên này.';rail.append(empty)}
      events.forEach((e,i)=>{
        const start=Math.max(0,Math.min(max,Number(e.start_time)||0));
        const mark=document.createElement('button');mark.type='button';
        mark.className='v94-marker '+(e.risk_status==='priority'?'priority':e.risk_status==='review'?'review':'normal');
        mark.style.left=`${start/max*100}%`;
        mark.title=`${fmt(start)} · ${String(e.behavior||'Sự kiện')}`;
        mark.setAttribute('aria-label',`Chuyển đến ${fmt(start)}: ${e.behavior||'Sự kiện'}`);
        mark.addEventListener('click',ev=>{ev.stopPropagation();seek(start);caption.textContent=`${fmt(start)} · ${e.behavior||'Sự kiện'} — ${e.description||'Không có mô tả.'}`});
        rail.append(mark);
      });
      const sync=()=>{const progress=Math.max(0,Math.min(100,Number(video.currentTime||0)/max*100));player.style.left=progress+'%'};
      video.addEventListener('timeupdate',sync);sync();
      times.innerHTML=`<span>00:00</span><span>${fmt(max)}</span>`;
    }
    box.append(title,rail,times,caption);
    video.insertAdjacentElement('afterend',box);
    renderMarkers();video.addEventListener('loadedmetadata',renderMarkers,{once:true});
    caption.textContent=events.length?`${events.length} sự kiện được Gemini ghi nhận. Mốc thời gian là ước lượng.`:'Video đã lưu; chưa có sự kiện AI được ghi nhận.';
    }
    // Operator decisions remain independent of Gemini risk_status and source events.
    cards.forEach(card=>{
      const existing=card.querySelector('[data-verify-index]');if(!existing)return;
      const index=Number(existing.dataset.verifyIndex);const event=events[index];if(!event)return;
      const div=document.createElement('div');div.className='v94-verdict';
      const title=document.createElement('span');title.textContent='Kết luận của người xem:';div.append(title);
      const group=document.createElement('div');group.className='v94-verdict-buttons';
      for(const [value,label] of Object.entries(decisions)){
        const button=document.createElement('button');button.type='button';
        button.textContent=label;button.className='v94-verdict-btn'+(event.review_decision===value?' selected':'');
        button.addEventListener('click',async ev=>{
          ev.stopPropagation();
          if(!confirm(`Lưu đánh giá "${label}" cho sự kiện này?`))return;
          group.querySelectorAll('button').forEach(b=>b.disabled=true);
          try{
            await fetchJson(`/api/session/${sid}/event/${index}/decision`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({decision:value})});
            group.querySelectorAll('button').forEach(b=>{b.classList.toggle('selected',b===button);b.disabled=false});
            if(typeof refreshReview==='function')refreshReview();
            refreshAnalytics();
            if(typeof toast==='function')toast('Đã lưu đánh giá của người xem.');
          }catch(err){group.querySelectorAll('button').forEach(b=>b.disabled=false);showError(err)}
        });
        group.append(button);
      }
      div.append(group);card.append(div);
    });
  }
  const history=byId('history-detail');
  if(history){
    new MutationObserver(()=>{queueMicrotask(enrichHistory)}).observe(history,{childList:true,subtree:false});
    setTimeout(enrichHistory,400);
  }
})();
