/* V9.5 — Ground truth annotation and event-level category IoU evaluation.
   This only reads real Gemini results; no demo data or fake confidence values. */
(()=>{
'use strict';
if(document.body.dataset.page!=='history')return;
const $=id=>document.getElementById(id);
const categories=[['normal','Sinh hoạt thông thường'],['work','Học tập / công việc'],['sport','Thể thao / vận động'],['social','Tương tác xã hội'],['review','Cần xem lại'],['unknown','Chưa phân loại']];
let active=null, duration=0;
const safe=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>n==null?'—':(Number(n)*100).toFixed(1)+'%';
const setStatus=(message,isError=false)=>{const el=$('v95-status');el.textContent=message;el.style.color=isError?'#ff9aaa':'';};
const getJSON=async (url,opts)=>{
  const r=await fetch(url,opts);
  const body=await r.json().catch(()=>({ok:false,error:'Máy chủ không trả về JSON.'}));
  if(!r.ok||!body.ok)throw new Error(body.error||`HTTP ${r.status}`);
  return body;
};
const seek=(time)=>{const v=$('v95-player');if(v){v.currentTime=Number(time)||0;v.play().catch(()=>{});}};
function newLabel(item={}){
  const row=document.createElement('div');row.className='v95-label-row';
  row.innerHTML=`<label>Bắt đầu (s)<input class="v95-start" type="number" step="0.1" min="0" placeholder="0" required></label>
  <label>Kết thúc (s)<input class="v95-end" type="number" step="0.1" min="0" placeholder="5" required></label>
  <label>Nhóm hành vi<select class="v95-category">${categories.map(([v,t])=>`<option value="${v}">${t}</option>`).join('')}</select></label>
  <label class="v95-behavior-field">Mô tả hành vi<input class="v95-behavior" type="text" maxlength="180" placeholder="Ví dụ: Một người đang chuyền bóng" required></label>
  <label class="v95-alert-toggle"><input class="v95-alert" type="checkbox"> Có dấu hiệu cần cảnh báo</label>
  <button type="button" class="v95-remove" aria-label="Xóa sự kiện này">×</button>`;
  row.querySelector('.v95-start').value=item.start_time??'';
  row.querySelector('.v95-end').value=item.end_time??'';
  row.querySelector('.v95-category').value=item.category||'normal';
  row.querySelector('.v95-behavior').value=item.behavior||'';
  row.querySelector('.v95-alert').checked=item.alert===true;
  row.querySelector('.v95-remove').onclick=()=>row.remove();
  $('v95-label-rows').append(row);
}
function showMetrics(metrics){
  const result=$('v95-report');result.classList.toggle('hidden',!metrics);
  $('v95-report-json').classList.toggle('hidden',!metrics);
  $('v95-report-csv').classList.toggle('hidden',!metrics);
  if(!metrics)return;
  const cells=[['Sự kiện · Precision',fmt(metrics.event.precision)],['Sự kiện · Recall',fmt(metrics.event.recall)],['Sự kiện · F1',fmt(metrics.event.f1)],
    ['Cảnh báo nhầm',metrics.alerts.false_alerts],['Cảnh báo · Recall',fmt(metrics.alerts.recall)],
    ['IoU trung bình của cặp ghép',fmt(metrics.matched_mean_iou)],['Lệch bắt đầu trung bình',metrics.mean_abs_start_offset_sec==null?'—':metrics.mean_abs_start_offset_sec+' giây']];
  $('v95-results-grid').innerHTML=cells.map(([k,v])=>`<div><small>${safe(k)}</small><strong>${safe(v)}</strong></div>`).join('');
  $('v95-category-table').innerHTML=(metrics.categories||[]).map(r=>`<tr><td>${safe(categories.find(c=>c[0]===r.category)?.[1]||r.category)}</td><td>${r.tp}</td><td>${r.fp}</td><td>${r.fn}</td><td>${fmt(r.precision)}</td><td>${fmt(r.recall)}</td><td>${fmt(r.f1)}</td></tr>`).join('')||'<tr><td colspan="7">Không có sự kiện ở cả video lẫn kết quả AI. Không xác định được các tỷ lệ.</td></tr>';
  $('v95-limitations').textContent=`Ghép một-một theo nhóm hành vi & IoU ≥ ${metrics.iou_threshold}. TP=${metrics.event.tp}, FP=${metrics.event.fp}, FN=${metrics.event.fn}. Không đo độ đúng ngữ nghĩa hành vi cụ thể hay trạng thái cảm xúc; điểm trống = mẫu số bằng 0.`;
}
async function overview(){
  try{
    const r=await getJSON('/api/evaluation/overview');
    $('v95-labeled-count').textContent=r.labeled_sessions;
    $('v95-micro-f1').textContent=fmt(r.event.f1);
    $('v95-alert-fp').textContent=r.alerts.fp;
  }catch(e){setStatus('Không tải được thống kê đánh giá: '+e.message,true)}
}
async function refreshSessions(){
  const selector=$('v95-session-select');const previous=selector.value;
  try{
    const r=await getJSON('/api/sessions');
    selector.replaceChildren(new Option('Chọn một phiên...',''));
    (r.sessions||[]).filter(s=>['completed','interrupted'].includes(s.status)).forEach(s=>{
      const title=(s.kind==='camera'?'Camera AI':s.filename||'Video')+' · '+(s.created_at||'')+' · '+(s.event_count||0)+' sự kiện';
      selector.add(new Option(title,s.id));
    });
    if([...selector.options].some(o=>o.value===previous))selector.value=previous;
    await overview();
  }catch(e){setStatus('Không tải được danh sách phiên: '+e.message,true)}
}
async function openSelected(){
  const sid=$('v95-session-select').value;
  active=sid||null;duration=0;showMetrics(null);
  $('v95-workspace').classList.toggle('hidden',!sid);
  if(!sid){setStatus('Chọn một phiên đã phân tích để bắt đầu.');return}
  try{
    const r=await getJSON(`/api/evaluation/${sid}`);
    if(active!==sid)return;
    duration=Number(r.session.duration)||0;
    if(!duration){setStatus('Phiên không có thời lượng video, không thể gắn nhãn thời gian.',true);return}
    const vid=$('v95-player');vid.src=`/api/session/${sid}/video`;vid.load();
    const predictions=r.predicted_events||[];
    $('v95-predictions').innerHTML=predictions.length?predictions.map((e,i)=>
      `<button type="button" class="v95-prediction" data-time="${Number(e.start_time)||0}">
      <span>${safe(Number(e.start_time).toFixed(1))}–${safe(Number(e.end_time).toFixed(1))}s · ${safe(categories.find(c=>c[0]===e.category)?.[1]||e.category)}</span>
      <strong>${safe(e.behavior||'Không rõ')}</strong></button>`).join(''):'<div class="empty-state">Gemini không ghi nhận sự kiện trong video này.</div>';
    $('v95-predictions').querySelectorAll('[data-time]').forEach(btn=>btn.onclick=()=>seek(btn.dataset.time));
    $('v95-label-rows').replaceChildren();
    (r.ground_truth?.events||[]).forEach(newLabel);
    $('v95-notes').value=r.ground_truth?.notes||'';
    $('v95-confirm').checked=!!r.ground_truth?.complete;
    const json=$('v95-report-json'), csv=$('v95-report-csv');
    json.href=`/api/evaluation/${sid}/export.json`;csv.href=`/api/evaluation/${sid}/export.csv`;
    showMetrics(r.metrics);
    setStatus(`Phiên có ${predictions.length} sự kiện AI. Video dài ${duration.toFixed(1)} giây. ${r.ground_truth?'Đã lưu nhãn đúng và có thể chấm lại.':'Chưa có nhãn đúng.'}`);
  }catch(e){setStatus('Không mở được phiên: '+e.message,true)}
}
async function save(){
  if(!active)return setStatus('Hãy chọn một phiên trước.',true);
  if(!$('v95-confirm').checked)return setStatus('Bạn cần xác nhận đã xem toàn bộ video (kể cả khi không có sự kiện).',true);
  const rows=[...$('v95-label-rows').querySelectorAll('.v95-label-row')];
  const events=rows.map(row=>({
    start_time:Number(row.querySelector('.v95-start').value),
    end_time:Number(row.querySelector('.v95-end').value),
    category:row.querySelector('.v95-category').value,
    behavior:row.querySelector('.v95-behavior').value.trim(),
    alert:row.querySelector('.v95-alert').checked
  }));
  for(let i=0;i<rows.length;i++){
    const row=rows[i];const st=row.querySelector('.v95-start').value, en=row.querySelector('.v95-end').value;
    if(st===''||en===''||!events[i].behavior||!Number.isFinite(events[i].start_time)||!Number.isFinite(events[i].end_time)||events[i].start_time<0||events[i].start_time>=events[i].end_time||events[i].end_time>duration+0.000001){
      setStatus(`Sự kiện ${i+1}: hãy nhập thời gian và mô tả hợp lệ trong video.`,true);return;
    }
  }
  const sid=active;const saveBtn=$('v95-save');saveBtn.disabled=true;
  try{
    const r=await getJSON(`/api/evaluation/${sid}/ground-truth`,{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({complete:true,events,notes:$('v95-notes').value})
    });
    if(sid!==active)return;
    showMetrics(r.metrics);await overview();
    setStatus(`Đã lưu ${events.length} nhãn kiểm chứng và chấm kết quả trên video này.`);
  }catch(e){setStatus('Không thể lưu: '+e.message,true)}
  finally{saveBtn.disabled=false}
}
$('v95-session-select').addEventListener('change',openSelected);
$('v95-add-label').onclick=()=>newLabel();
$('v95-save').onclick=save;
$('v95-refresh').onclick=async()=>{await refreshSessions();await openSelected()};
refreshSessions();
})();
