/* Behavior Vision V9.0 — four focused screens, no fake metrics. */
'use strict';
const $=(id)=>document.getElementById(id);
const esc=(s)=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const page=document.body.dataset.page;
const categories={sport:'Di chuyển và vận động',work:'Học tập và làm việc',social:'Giao tiếp và tương tác',normal:'Sinh hoạt thường ngày',review:'Sự kiện bất thường'};
const legacyCategories={normal:'Sinh hoạt (nhãn cũ)',work:'Học tập / Làm việc (nhãn cũ)',sport:'Thể thao (nhãn cũ)',social:'Tương tác (nhãn cũ)',review:'Cần xem lại (nhãn cũ)'};
const risks={normal:'Thông thường',review:'Cần xem lại',priority:'Ưu tiên kiểm tra',unverified:'Chưa xác minh'};
const aiLabel=(engine)=>engine==='ollama'?'Ollama · Local AI':engine==='gemini'?'Gemini API':engine==='mixed'?'Gemini + Ollama':'Chưa chọn AI';
const statuses={uploaded:'Đã tải lên',queued:'Đang chờ',analyzing:'Đang phân tích',completed:'Hoàn thành',failed:'Thất bại',running:'Đang giám sát',paused:'AI tạm dừng',interrupted:'Bị gián đoạn'};
const sec=(s)=>{let n=Math.max(0,Number(s)||0);return `${Math.floor(n/60).toString().padStart(2,'0')}:${Math.floor(n%60).toString().padStart(2,'0')}`};
const shortDate=(v)=>v?new Date(v).toLocaleString('vi-VN'):'—';
async function requestJSON(url,opts={}){const res=await fetch(url,opts);let data;try{data=await res.json()}catch{throw Error('Máy chủ không trả về JSON.')}if(!res.ok||data.ok===false)throw Error(data.error||`HTTP ${res.status}`);return data}
const POST=(url,body)=>requestJSON(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
function toast(msg,error=false){const el=$('toast');if(!el)return;el.textContent=String(msg);el.className=`toast${error?' error':''}`;clearTimeout(window.__toastTimer);window.__toastTimer=setTimeout(()=>el.classList.add('hidden'),6500)}
function badge(status,analysis=null){const noEvents=status==='completed'&&analysis?.provider==='ollama'&&analysis?.analysis_completeness==='no_events';return `<span class="pill ${esc(status)}">${esc(noEvents?'Chưa nhận diện':statuses[status]||status||'Chưa rõ')}</span>`}
function categoryBars(stats,labels){
 const defined=Object.entries(stats||{}).filter(([k,n])=>k!=='unknown'&&Number(n)>0&&Object.prototype.hasOwnProperty.call(categories,k));
 if(labels)defined.sort((a,b)=>['sport','work','social','normal','review'].indexOf(a[0])-['sport','work','social','normal','review'].indexOf(b[0]));
 const total=defined.reduce((sum,[,n])=>sum+Number(n),0);
 const missing=Number(stats?.unknown||0);
 if(!total)return `<div class="empty-state">${missing?'Chưa đủ dữ liệu để phân nhóm '+missing+' sự kiện.':'Chưa có hành vi nào được ghi nhận.'}</div>`;
 const bars=defined.map(([cat,n])=>`<div class="category-item"><div class="category-heading"><span>${esc(labels?.[cat]||legacyCategories[cat]||cat)}</span><strong>${Number(n)}</strong></div><div class="category-line"><div style="width:${Math.min(100,Number(n)/total*100)}%"></div></div></div>`).join('');
 return bars+(missing?`<small class="subtle">${missing} sự kiện chưa đủ dữ liệu (không phải nhóm thứ sáu).</small>`:'');
}
function eventsHTML(events,options={}){
 if(!events?.length)return '<div class="empty-state">Chưa phát hiện sự kiện đủ rõ trong phần dữ liệu đã phân tích.</div>';
 return events.slice().reverse().map((e,i)=>{
   let risk=e.risk_status||'unverified';let rclass=risk==='priority'?'priority':risk==='review'?'review':'';
   return `<article class="event-card" data-start="${Number(e.start_time)||0}"><div class="event-head"><strong>${esc(e.behavior)}</strong><span class="pill ${rclass}">${esc(risks[risk]||risk)}</span></div><div class="event-meta">${sec(e.start_time)} – ${sec(e.end_time)} · ${esc(e.subject||'')}</div><div class="fixed-labels"><span class="fixed-label">${e.behavior_group?esc(e.behavior_group)+' · ':''}${esc(e.category_label || legacyCategories[e.category] || 'Chưa đủ dữ liệu')}</span></div><p>${esc(e.description)}</p>${e.evidence?`<div class="event-footer">Bằng chứng: ${esc(e.evidence)}</div>`:''}${e.provider?`<div class="event-footer">Nguồn: ${esc(aiLabel(e.provider))}</div>`:''}${options.clickable?'<div class="event-footer">▸ Nhấn để tua video đến mốc sự kiện</div>':''}${options.verify?`<div class="event-footer">${e.verified?'Đã xem bởi người dùng':'Chưa được xem'} · <button class="verify-button btn secondary" data-verify-index="${(events.length-1-i)}" data-verified="${e.verified?'1':'0'}">${e.verified?'Bỏ xác minh':'Đánh dấu đã xem'}</button></div>`:''}</article>`
 }).join('')
}
async function sidebarStatus(){try{const r=await requestJSON('/api/system');const x=r.provider, el=$('sidebar-api-state');if(!el)return;el.textContent=(r.ai?.ollama?.available&&r.ai?.ollama?.installed?'Local AI sẵn sàng':'Local AI chưa sẵn sàng')+' · '+(x.configured?'Gemini đã cấu hình':'Gemini chưa cấu hình');$('sidebar-api-dot').style.background=r.ai?.ollama?.available&&r.ai?.ollama?.installed||x.configured?'#3ad4a3':'#ecb36b';const panel=$('provider-panel');if(panel){panel.style.borderColor=!x.configured||!x.available?'rgba(164,120,70,.65)':'rgba(60,176,139,.45)';panel.style.boxShadow=!x.configured||!x.available?'none':'inset 0 0 0 1px rgba(75,225,165,.08)'}}catch{}}
if($('mobile-menu'))$('mobile-menu').onclick=()=>$('sidebar').classList.toggle('open');
setTimeout(sidebarStatus,400);setInterval(sidebarStatus,30000);

// --------------------------------- CAMERA --------------------------------
let liveID=null,liveStatus=null,cameraOn=false;
async function toggleCamera(){const button=$('camera-toggle');button.disabled=true;try{
 const r=await POST(cameraOn?'/api/camera/stop':'/api/camera/start');cameraOn=r.running;
 updateCameraUI(r);if(cameraOn){$('camera-preview').src='/video_feed?ts='+Date.now();$('camera-placeholder').classList.add('hidden');$('camera-preview').classList.remove('hidden')}else{$('camera-preview').removeAttribute('src');$('camera-preview').classList.add('hidden');$('camera-placeholder').classList.remove('hidden')}
 }catch(e){toast(e.message,true)}finally{button.disabled=false}}
function updateCameraUI(r){cameraOn=!!r.running;$('camera-state').textContent=cameraOn?'Đang chạy':'Đã tắt';$('camera-state').className=`pill ${cameraOn?'active':''}`;$('camera-toggle').textContent=cameraOn?'Tắt camera':'Bật camera';$('camera-subtitle').textContent=r.error||(!cameraOn?'Camera chưa được bật':'Camera đang truyền hình ảnh');}
async function startLive(){try{const r=await POST('/api/live/start',{provider:$('camera-engine')?.value||'gemini'});liveID=r.session.id;$('record-history')?.classList.add('hidden');toast((r.autopilot?.mode==='auto'?`OS Autopilot đã chọn ${aiLabel(r.session.ai_provider)}. `:'')+'Đã bắt đầu ghi video toàn phiên.');await pollLive()}catch(e){toast(e.message,true)}}
async function stopLive(){try{const r=await POST('/api/live/stop');liveID=null;if(r.recording?.ok){$('record-history')?.classList.remove('hidden');toast('Đã lưu video camera. Mở Lịch sử & Báo cáo để xem và tải.')}else{toast('Phiên đã dừng nhưng video có lỗi: '+(r.recording?.error||'không rõ'),true)}await pollLive()}catch(e){toast(e.message,true)}}
async function pollLive(){if(page!=='camera')return;try{
 const r=await requestJSON('/api/live/status');const s=r.session;liveID=s?.id||null;const running=s?.status==='running';
 $('live-start').disabled=!!s&&['running','paused'].includes(s.status)||!r.camera.running;$('live-stop').disabled=!s||!['running','paused'].includes(s.status);
 $('live-state').textContent=s?(statuses[s.status]||s.status):'Chưa bắt đầu';$('live-state').className=`pill ${s?.status||''}`;
 $('record-dot')?.classList.toggle('active',!!r.recording?.recording);
 if($('record-state'))$('record-state').textContent=r.recording?.recording?'ĐANG GHI VIDEO':'Chưa ghi hình';
 if($('record-detail'))$('record-detail').textContent=r.recording?.recording?`Đã mã hóa ${r.recording.frames_written||0} khung hình${r.recording.frames_dropped?' · Bỏ '+r.recording.frames_dropped+' khung khi quá tải':''}`:(r.recording?.error||'Khi bắt đầu phiên, camera sẽ tự ghi video đến lúc bạn dừng.');
 $('live-count').textContent=s?.analysis?.event_count??0;$('live-review').textContent=s?.analysis?.review_count??0;$('live-requests').textContent=s?.request_count??0;
 if(s?.ai_provider&&$('camera-engine')&&document.activeElement!==$('camera-engine'))$('camera-engine').value=s.ai_provider;
 if($('camera-dispatch-banner')){const n=$('camera-dispatch-banner');n.hidden=s?.dispatch_mode!=='auto';if(!n.hidden)n.textContent=`OS Autopilot → ${aiLabel(s.ai_provider)}. ${s.dispatch_reason||'Đã chọn cấu hình khi bắt đầu phiên.'}`;}
 if(s?.analysis){$('live-summary').textContent=s.analysis.summary||'Không đủ dữ liệu';$('live-events').innerHTML=eventsHTML(s.analysis.events);$('live-categories').innerHTML=categoryBars(s.analysis.category_stats,s.analysis.category_labels);}
 if(r.last_error){$('live-updated').textContent=r.last_error.code;$('live-summary').textContent=r.last_error.message+'\nCác kết quả ghi nhận trước đó vẫn được giữ lại.'}
 if(r.camera.running&&!cameraOn){cameraOn=true;$('camera-preview').src='/video_feed?ts='+Date.now();$('camera-placeholder').classList.add('hidden');$('camera-preview').classList.remove('hidden')}
 if(r.camera.running!==cameraOn||r.camera.error)updateCameraUI(r.camera);
 }catch(e){$('live-updated').textContent='Mất kết nối máy chủ'}}
async function liveAsk(){if(!liveID)return toast('Hãy bắt đầu một phiên có kết quả trước.',true);let q=$('live-question').value.trim();if(!q)return toast('Vui lòng nhập câu hỏi.',true);let b=$('live-ask');b.disabled=true;try{const r=await POST(`/api/session/${liveID}/ask`,{question:q,provider:$('live-ask-engine')?.value||'gemini'});$('live-answer').textContent=r.answer;$('live-answer').classList.remove('hidden')}catch(e){toast(e.message,true)}finally{b.disabled=false}}
if(page==='camera'){$('camera-toggle').onclick=toggleCamera;$('live-start').onclick=startLive;$('live-stop').onclick=stopLive;$('live-ask').onclick=liveAsk;pollLive();setInterval(pollLive,3500)}

// --------------------------------- VIDEO ---------------------------------
let uploadedVideo=null,videoTimer=null,previewUrl=null;
function selectedVideo(file){if(!file)return;const allowed=['mp4','mov','avi','webm','mkv','m4v'];if(!allowed.includes((file.name.split('.').pop()||'').toLowerCase()))return toast('Định dạng video không được hỗ trợ.',true);
 $('video-info').textContent=`${file.name} · ${(file.size/1024**2).toFixed(2)} MB`;
 if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=URL.createObjectURL(file);$('video-preview').src=previewUrl;$('video-preview').classList.remove('hidden');
 $('upload-btn').disabled=false;$('analyze-btn').disabled=true;uploadedVideo=null;
 // A new file must not inherit the old job's progress or AI identity.
 if(videoTimer){clearInterval(videoTimer);videoTimer=null;}
 $('analysis-state').textContent='Chưa phân tích';$('analysis-state').className='pill';delete $('analysis-state').dataset.provider;
 if($('video-dispatch-banner'))$('video-dispatch-banner').hidden=true;
 $('upload-status').textContent='Đã chọn file. Nhấn Tải video lên.';
}
async function uploadVideo(){const f=$('video-file').files[0];if(!f)return toast('Hãy chọn video.',true);let btn=$('upload-btn');btn.disabled=true;try{let form=new FormData();form.append('video',f);const r=await requestJSON('/api/video/upload',{method:'POST',body:form});uploadedVideo=r.session.id;$('upload-status').textContent=window.__bvAutopilot?.enabled?'Upload thành công. OS Autopilot sẽ chọn AI khi bạn nhấn Phân tích.':'Upload thành công. Hãy chọn AI và nhấn Phân tích.';$('analyze-btn').disabled=false;toast('Video đã lưu trên máy chủ.')}catch(e){toast(e.message,true);$('upload-status').textContent=e.message}finally{btn.disabled=false}}
async function analyzeVideo(){if(!uploadedVideo)return;let btn=$('analyze-btn');btn.disabled=true;try{
 const chosen=$('video-engine')?.value||'gemini';
 const response=await POST(`/api/video/analyze/${uploadedVideo}`,{provider:chosen});
 // Use the provider accepted by the server, not just the current dropdown value.
 $('analysis-state').dataset.provider=response.session?.ai_provider||response.provider||chosen;
 $('upload-status').textContent=response.autopilot?.mode==='auto'
   ? `OS Autopilot đã chọn ${aiLabel(response.provider)}. ${response.autopilot.reason}`
   : 'Đã xếp hàng. AI đã chọn sẽ xử lý trong worker nền.';
 if(videoTimer)clearInterval(videoTimer);await pollVideo();videoTimer=setInterval(pollVideo,2200);
 }catch(e){btn.disabled=false;toast(e.message,true);$('upload-status').textContent=e.message}}
function renderVideoResults(s){let a=s.analysis||{};
 $('video-events-count').textContent=a.event_count??0;$('video-review-count').textContent=a.review_count??0;$('video-duration').textContent=sec(s.duration);
 if(window.renderV10Comparison)window.renderV10Comparison(s,'video');
 $('video-summary').textContent=(a.analysis_completeness==='partial'?'Phân tích mới hoàn tất một phần. '+(a.analysis_limitations||'')+'\n':a.analysis_completeness==='no_events'?'Không có sự kiện đủ bằng chứng được xác nhận từ các khung hình đã xem. '+(a.analysis_limitations||'')+'\n':'')+(a.summary||'Không có kết quả tóm tắt.');
 let events=a.events||[];
 $('video-events').innerHTML=eventsHTML(events,{clickable:true});$('video-categories').innerHTML=categoryBars(a.category_stats,a.category_labels);
 const track=$('video-timeline');track.innerHTML='';let duration=s.duration||Math.max(...events.map(e=>e.end_time),0);
 if(!events.length)track.innerHTML='<div class="empty-state">Không có sự kiện đủ rõ để tạo timeline.</div>';
 else events.forEach(e=>{const b=document.createElement('div');b.className='timeline-segment '+(e.risk_status==='priority'?'priority':e.risk_status==='review'?'risk':e.category==='unknown'?'unknown':'');b.style.flex=String(Math.max(.5,Number(e.end_time)-Number(e.start_time)));b.title=`${sec(e.start_time)}: ${e.behavior}`;b.onclick=()=>{$('video-preview').currentTime=e.start_time;$('video-preview').play().catch(()=>{})};track.appendChild(b)});
 $('video-events').querySelectorAll('.event-card').forEach(card=>{card.style.cursor='pointer';card.onclick=()=>{$('video-preview').currentTime=Number(card.dataset.start)||0;$('video-preview').play().catch(()=>{})}});

 $('video-export').href=`/api/session/${s.id}/export`;$('video-export').classList.remove('hidden');
}
async function pollVideo(){if(!uploadedVideo)return;try{let r=await requestJSON(`/api/session/${uploadedVideo}`),s=r.session;
 if($('video-dispatch-banner')){const n=$('video-dispatch-banner');n.hidden=s.dispatch_mode!=='auto';if(!n.hidden)n.textContent=`OS Autopilot → ${aiLabel(s.ai_provider)}. ${s.dispatch_reason||'Đã chọn cấu hình khi nhận tác vụ.'}`;}
 if(s.ai_provider)$('analysis-state').dataset.provider=s.ai_provider;
 $('analysis-state').textContent=s.status==='completed'&&s.analysis?.analysis_completeness==='partial'?'Một phần':s.status==='completed'&&s.analysis?.analysis_completeness==='no_events'?'Chưa ghi nhận hành vi':(statuses[s.status]||s.status);$('analysis-state').className=`pill ${s.status}`;
 if(s.status==='completed'){clearInterval(videoTimer);videoTimer=null;$('upload-status').textContent=s.analysis?.analysis_completeness==='no_events'?'Chưa nhận diện được sự kiện đủ bằng chứng; dữ liệu video vẫn được lưu để xem lại.':'Phân tích hoàn thành. Hãy xem lại video tại các sự kiện được AI nêu.';renderVideoResults(s)}
 else if(['failed','interrupted'].includes(s.status)) {clearInterval(videoTimer);videoTimer=null;$('upload-status').textContent=s.error||'Phân tích thất bại';$('analyze-btn').disabled=false;toast(s.error||`Lỗi phân tích ${aiLabel(s.ai_provider)}`,true)}
 else $('upload-status').textContent=`Trạng thái: ${statuses[s.status]||s.status}`;
 }catch(e){$('upload-status').textContent='Không đọc được trạng thái phân tích.'}}
async function videoAsk(){if(!uploadedVideo)return toast('Chưa có video.',true);const q=$('video-question').value.trim();if(!q)return toast('Nhập câu hỏi trước.',true);$('video-ask').disabled=true;try{const r=await POST(`/api/session/${uploadedVideo}/ask`,{question:q,provider:$('video-ask-engine')?.value||'gemini'});$('video-answer').textContent=r.answer;$('video-answer').classList.remove('hidden')}catch(e){toast(e.message,true)}finally{$('video-ask').disabled=false}}
if(page==='analyze'){$('video-file').addEventListener('change',e=>selectedVideo(e.target.files[0]));$('drop-zone').addEventListener('dragover',e=>{e.preventDefault();$('drop-zone').classList.add('dragover')});$('drop-zone').addEventListener('dragleave',()=>$('drop-zone').classList.remove('dragover'));$('drop-zone').addEventListener('drop',e=>{e.preventDefault();$('drop-zone').classList.remove('dragover');if(e.dataTransfer.files[0]){$('video-file').files=e.dataTransfer.files;selectedVideo(e.dataTransfer.files[0])}});$('upload-btn').onclick=uploadVideo;$('analyze-btn').onclick=analyzeVideo;$('video-ask').onclick=videoAsk}

// -------------------------------- HISTORY --------------------------------
let historySelected=null;
let reviewItems=[];
function renderReview(){
 const filter=$('review-filter')?.value||'pending';
 const selected=reviewItems.filter(e=>filter==='all'||(filter==='pending'&&!e.verified)||(filter==='reviewed'&&e.verified)||(filter==='priority'&&e.risk_status==='priority'));
 const box=$('review-feed');if(!box)return;
 if(!selected.length){box.innerHTML='<div class="empty-state">Không có sự kiện phù hợp với bộ lọc. Đây không phải bằng chứng hệ thống không có rủi ro.</div>';return}
 box.innerHTML=selected.map(e=>`<button type="button" class="review-entry ${e.risk_status==='priority'?'priority':''}" data-review-session="${esc(e.session_id)}" data-review-index="${Number(e.event_index)}"><div class="review-title"><strong>${esc(e.behavior||'Sự kiện chưa rõ')}</strong><span class="pill ${e.risk_status==='priority'?'priority':'review'}">${e.risk_status==='priority'?'Ưu tiên':'Cần xem lại'}</span></div><div class="event-meta">${esc(e.filename)} · ${sec(e.start_time)}–${sec(e.end_time)} · ${esc(shortDate(e.created_at))}</div><div class="review-evidence">${esc(e.evidence||e.description||'Chưa có mô tả bằng chứng')}</div><div class="review-open">${e.verified?'✓ Đã được xem':'◌ Chưa xem'} · Mở video & sự kiện ↗</div></button>`).join('');
 box.querySelectorAll('[data-review-session]').forEach(btn=>btn.onclick=async()=>{await openHistory(btn.dataset.reviewSession,Number(btn.dataset.reviewIndex));});
}
async function refreshReview(){
 if(page!=='history')return;
 try{
  const r=await requestJSON('/api/review/overview');reviewItems=r.items||[];
  $('review-pending').textContent=r.pending;
  $('review-reviewed').textContent=r.reviewed;
  $('review-priority').textContent=r.priority;
  $('review-updated').textContent=r.truncated?'Đang hiển thị 120 cảnh báo mới nhất':`${r.total} sự kiện cần chú ý đã lưu`;
  renderReview();
 }catch(e){$('review-feed').innerHTML=`<div class="empty-state">Không tải được danh sách bằng chứng: ${esc(e.message)}</div>`}
}
async function refreshHistory(){try{const r=await requestJSON('/api/sessions');$('history-total').textContent=`${r.sessions.length} phiên`;$('history-list').innerHTML=r.sessions.length?r.sessions.map(s=>`<button class="history-item ${s.id===historySelected?'active':''}" data-id="${esc(s.id)}"><div class="item-row"><div><strong class="history-name">${esc(s.kind==='video'?s.filename:'Camera AI')}</strong><div class="history-meta-chips"><span class="meta-chip">${esc(shortDate(s.created_at))}</span><span class="meta-chip">${s.event_count||0} sự kiện</span><span class="meta-chip">${s.review_count||0} cần xem lại</span><span class="meta-chip">${esc(aiLabel(s.ai_provider))}</span></div></div>${badge(s.status,{provider:s.ai_provider,analysis_completeness:s.analysis_completeness})}</div><small>${esc(s.summary||'Chưa có tóm tắt ngắn cho phiên này.')}</small></button>`).join(''):'<div class="empty-state">Chưa có phiên phân tích nào.</div>';$('history-list').querySelectorAll('[data-id]').forEach(b=>b.onclick=()=>openHistory(b.dataset.id));}catch(e){toast(e.message,true)}}
async function openHistory(id,targetEventIndex=null){historySelected=id;try{const r=await requestJSON(`/api/session/${id}`),s=r.session,a=s.analysis||{};
 $('history-list').querySelectorAll('[data-id]').forEach(x=>x.classList.toggle('active',x.dataset.id===id));$('history-export').classList.remove('hidden');$('history-csv').classList.remove('hidden');$('history-delete').classList.remove('hidden');$('history-export').href=`/api/session/${id}/export`;$('history-csv').href=`/api/session/${id}/events.csv`;
 if($('history-sessions-list'))$('history-sessions-list').open=true; if($('history-detail-panel'))$('history-detail-panel').hidden=false; if($('history-grid'))$('history-grid').classList.remove('history-collapsed'); $('history-detail').className='';
 const hasVideo=!!s.stored_filename;
 const video=hasVideo?`<video controls playsinline class="detail-video" id="history-video" src="/api/session/${id}/video"></video><div class="history-video-actions"><a class="btn secondary" href="/api/session/${id}/video?download=1">↓ Tải video gốc / video phiên</a><span class="subtle">${s.kind==='camera'?'Camera AI · Ghi hình toàn phiên (không thu âm)':'Video được tải lên'}</span></div>`:'';
 $('history-detail').innerHTML=`${video}<div class="history-video-actions"><a class="btn secondary" href="/dashboard?video=${encodeURIComponent(id)}#video-metrics-history">Xem hiệu năng video</a></div><div class="detail-meta"><div><label>Nguồn dữ liệu</label>${esc(s.kind==='video'?s.filename:'Camera trực tiếp')}</div><div><label>Trạng thái</label>${badge(s.status,a)}</div><div><label>AI đã dùng</label>${esc(aiLabel(a.provider||s.ai_provider||'gemini'))}</div><div><label>Số sự kiện</label>${a.event_count??0}</div><div><label>Cần xem lại</label>${a.review_count??0}</div><div><label>Thời gian xử lý</label>${s.elapsed_sec!=null?`${s.elapsed_sec}s`:'—'}</div><div><label>Thời điểm</label>${esc(shortDate(s.created_at))}</div></div>${s.error?`<div class="notice error">${esc(s.error)}</div>`:''}<div class="analysis-summary">${esc(a.summary||'Chưa có kết quả phân tích.')}</div><div id="history-comparison" class="v10-comparison" hidden></div><div class="section-title-row"><h3>Các sự kiện</h3><span class="subtle">Có thể xác minh thủ công từng sự kiện</span></div><div class="events-list" id="history-events">${eventsHTML(a.events,{verify:true})}</div><div class="notice subtle-notice">${esc(a.analysis_limitations||'Kết quả AI cần đối chiếu video gốc.')}</div><div class="assistant-panel ai-query-panel"><div class="eyebrow">ASK AI</div><h3>Hỏi về phiên đã lưu</h3><label class="v10-inline-select">Trả lời bằng <select id="history-ask-engine" class="engine-select"><option value="ollama">Local AI</option><option value="gemini">Gemini API</option></select></label><div class="chat-form"><input id="history-question" maxlength="700" placeholder="Có sự kiện đáng chú ý nào?"/><button class="btn secondary" id="history-ask" ${a.event_count===undefined?'disabled':''}>Hỏi AI</button></div><div class="answer-box hidden" id="history-answer"></div></div>`;
 if(hasVideo)$('history-events').querySelectorAll('.event-card').forEach(el=>{el.style.cursor='pointer';el.onclick=()=>{const video=$('history-video');video.currentTime=Number(el.dataset.start)||0;video.play().catch(()=>{})}});

 if(window.renderV10Comparison)window.renderV10Comparison(s,'history');
 $('history-ask').onclick=async()=>{const q=$('history-question').value.trim();if(!q)return toast('Hãy nhập câu hỏi.',true);const b=$('history-ask');b.disabled=true;try{let result=await POST(`/api/session/${id}/ask`,{question:q,provider:$('history-ask-engine')?.value||'gemini'});$('history-answer').textContent=result.answer;$('history-answer').classList.remove('hidden')}catch(e){toast(e.message,true)}finally{b.disabled=false}};
 $('history-events').querySelectorAll('[data-verify-index]').forEach(b=>b.onclick=async(ev)=>{ev.stopPropagation();const index=Number(b.dataset.verifyIndex);const verified=b.dataset.verified!=='1';b.disabled=true;try{await POST(`/api/session/${id}/event/${index}/verify`,{verified});await openHistory(id,index);await refreshReview();toast(verified?'Đã đánh dấu sự kiện được người dùng xem':'Đã bỏ đánh dấu')}catch(e){b.disabled=false;toast(e.message,true)}});
 if(Number.isInteger(targetEventIndex)&&targetEventIndex>=0){
   const target=$('history-events').querySelector(`[data-verify-index="${targetEventIndex}"]`);
   const card=target?.closest('.event-card');
   if(card){card.style.borderColor='#54cddb';card.scrollIntoView({behavior:'smooth',block:'center'});}
   if(hasVideo&&a.events?.[targetEventIndex]&&$('history-video')){
      $('history-video').currentTime=Number(a.events[targetEventIndex].start_time)||0;
   }
 }

 }catch(e){toast(e.message,true)}}
async function deleteHistory(){if(!historySelected||!confirm('Xóa phiên và video đã tải lên? Thao tác không thể hoàn tác.'))return;try{await requestJSON(`/api/session/${historySelected}`,{method:'DELETE'});historySelected=null;if($('history-detail-panel'))$('history-detail-panel').hidden=true; if($('history-grid'))$('history-grid').classList.add('history-collapsed'); $('history-detail').className='empty-state large-empty';$('history-detail').textContent='Chọn một phiên để xem chi tiết.';$('history-export').classList.add('hidden');$('history-csv').classList.add('hidden');$('history-delete').classList.add('hidden');await refreshHistory();toast('Đã xóa dữ liệu phiên.')}catch(e){toast(e.message,true)}}
if(page==='history'){$('history-refresh').onclick=async()=>{await refreshHistory();await refreshReview()};$('history-delete').onclick=deleteHistory;$('review-refresh').onclick=refreshReview;$('review-filter').onchange=renderReview;refreshHistory();refreshReview()}

// V11.5: dashboard live telemetry moved to monitor-v11-5.js.
