/* Behavior Vision OS Research: measured data ONLY, never substitute test values. */
(() => {
  'use strict';
  if (document.body.dataset.page !== 'oslab') return;
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = (n, suffix = '', digits = 1) => n === null || n === undefined || !Number.isFinite(Number(n))
    ? '—' : `${Number(n).toFixed(digits).replace(/\.0+$/, '')}${suffix}`;
  const kb = n => n === null || n === undefined || !Number.isFinite(Number(n)) ? '—'
    : `${(Number(n) / 1048576).toFixed(2)} MB`;
  const dt = value => { try { return value ? new Date(value).toLocaleString('vi-VN') : '—'; } catch { return '—'; } };
  let selectedRun = null, runs = [], polling = false, currentSamples=[], runLoadSerial=0;
  let videoList = [], pageMode = 'compare', currentBatchId = null, showingBatchRunId = null;
  const statuses = {running:'Đang đo',completed:'Hoàn tất',completed_with_errors:'Có lỗi',
                    failed:'Thất bại',interrupted:'Bị gián đoạn'};

  async function fetchJSON(url, options) {
    const res = await fetch(url, {...options, cache:'no-store'});
    let data;
    try { data = await res.json(); }
    catch { throw new Error(`Máy chủ không trả JSON (HTTP ${res.status}).`); }
    if (!res.ok || data.ok === false) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }
  function feedback(message,error = false){$('os-message').textContent=message || ''; $('os-message').classList.toggle('error',error);}
  function num(id,val,suffix='',digits=1){ $(id).textContent=fmt(val,suffix,digits); }
  function providerState(){
    const local=$('os-provider').value==='ollama';
    [...$('os-workers').options].forEach(opt => opt.disabled=local && opt.value!=='1');
    if(local)$('os-workers').value='1';
    $('os-provider-hint').textContent=local
      ? 'Ollama sử dụng tối đa 1 worker để hạn chế quá tải VRAM.'
      : 'Gemini gọi API thật và có thể dùng quota.';
  }
  async function loadVideos(){
    const root=$('os-videos');
    const chosen=new Set([...root.querySelectorAll('input:checked')].map(c=>c.value));
    const oldShort=$('os-video-short').value, oldLong=$('os-video-long').value;
    root.textContent='Đang tải video...';
    try{
      const data=await fetchJSON('/api/os-lab/videos');
      videoList=data.videos||[];
      root.replaceChildren();
      if(!videoList.length){root.textContent='Chưa có video gốc. Hãy tải video tại trang Phân tích video trước.';}
      videoList.forEach(v=>{
        const row=document.createElement('div');row.className='os-video-option';
        const label=document.createElement('label');label.className='os-video-label';
        const box=document.createElement('input');box.type='checkbox';box.value=v.id;box.checked=chosen.has(v.id);
        const block=document.createElement('span');const name=document.createElement('strong');name.textContent=v.filename;
        const sub=document.createElement('small');sub.textContent=`${fmt(v.duration_sec,' giây',1)} · ${kb(v.size_bytes)} · ${v.status}`;
        block.append(name,sub);label.append(box,block);
        const priority=document.createElement('select');priority.className='os-priority';priority.dataset.sessionId=v.id;
        [{v:0,t:'Ưu tiên thường'},{v:5,t:'Ưu tiên cao'},{v:10,t:'Ưu tiên rất cao'}].forEach(x=>{
          const opt=document.createElement('option');opt.value=x.v;opt.textContent=x.t;priority.append(opt);
        });
        row.append(label,priority);root.append(row);
        box.addEventListener('change',()=>{
          const selected=[...root.querySelectorAll('input:checked')];
          if(selected.length>6){box.checked=false;feedback('Tối đa 6 video mỗi lượt.',true);}
          updateEstimate();
        });
      });
      const short=$('os-video-short'),long=$('os-video-long');
      for(const selector of [short,long]){
        selector.replaceChildren(new Option('— Chọn video —',''));
        videoList.forEach(v=>selector.add(new Option(`${v.filename} (${fmt(v.duration_sec,' giây',1)})`,v.id)));
      }
      const sorted=videoList.filter(v=>Number(v.duration_sec)>0).slice().sort((a,b)=>Number(a.duration_sec)-Number(b.duration_sec));
      short.value=videoList.some(v=>v.id===oldShort)?oldShort:sorted[0]?.id||'';
      long.value=videoList.some(v=>v.id===oldLong)?oldLong:sorted[sorted.length-1]?.id||'';
      updateEstimate();
    }catch(e){root.textContent=e.message;videoList=[];feedback('Không tải được video: '+e.message,true);}
  }
  const chartKinds={
    cpu_machine:{key:'machine_cpu_pct',name:'CPU toàn máy',unit:'%',explain:'Tỷ lệ dùng CPU của toàn máy, gồm cả Windows và các ứng dụng khác; không chỉ riêng Behavior Vision.',fixedMax:100},
    cpu_flask:{key:'flask_cpu_pct_onecore',name:'CPU Flask',unit:'%',explain:'CPU của tiến trình Flask. 100% tương ứng một lõi logic, nên giá trị có thể vượt 100%.'},
    cpu_ollama:{key:'ollama_cpu_pct_onecore',name:'CPU Ollama',unit:'%',explain:'CPU các tiến trình Ollama mà hệ thống quan sát được; có thể bao gồm các yêu cầu Ollama khác.'},
    ram_flask:{key:'flask_rss_mb',name:'RAM Flask',unit:'MB',explain:'Bộ nhớ vật lý quan sát được của tiến trình Flask, không bao gồm riêng bộ nhớ mô hình Ollama.'},
    ram_ollama:{key:'ollama_rss_mb',name:'RAM Ollama',unit:'MB',explain:'Tổng bộ nhớ vật lý quan sát được của các tiến trình Ollama; không nhất thiết toàn bộ do lần chạy này sử dụng.'},
    gpu:{key:'gpu_pct_device',name:'GPU toàn máy',unit:'%',explain:'Mức sử dụng GPU NVIDIA trên toàn máy; không thể quy toàn bộ cho video hoặc tiến trình được chọn.',fixedMax:100},
    vram:{key:'vram_used_mb_device',name:'VRAM toàn GPU',unit:'MB',explain:'Bộ nhớ đồ họa đang dùng trên toàn GPU, bao gồm cả tiến trình khác. Giá trị này không phải VRAM riêng của Gemini/Ollama.'}
  };
  function chart(samples){
    currentSamples=Array.isArray(samples)?samples:[];
    const conf=chartKinds[$('os-chart-mode').value]||chartKinds.cpu_machine;
    $('os-chart-explanation').textContent=conf.explain;
    const available=currentSamples.filter(s=>Number.isFinite(Number(s.at_sec))&&s.at_sec!==null);
    $('os-samples-count').textContent=available.length+ ' mẫu đo thực';
    const t0=Number(available[0]?.at_sec||0),t1=Number(available[available.length-1]?.at_sec||t0);
    $('os-chart-start').textContent=available.length?fmt(t0,' giây',1):'—';
    $('os-chart-end').textContent=available.length?fmt(t1,' giây',1):'—';
    const data=available.filter(s=>s[conf.key]!==null&&s[conf.key]!==undefined&&Number.isFinite(Number(s[conf.key])));
    const isReady=data.length>=2 && t1>t0;
    const peak=data.length?Math.max(0,...data.map(s=>Number(s[conf.key]))):0;
    const maxv=conf.fixedMax||Math.max(10,Math.ceil((peak*1.15)/10)*10);
    $('os-ymax').textContent=fmt(maxv,conf.unit,0);$('os-ymid').textContent=fmt(maxv/2,conf.unit,0);$('os-ymin').textContent='0';
    $('os-chart-empty').style.display=isReady?'none':'block';
    $('os-chart-empty').textContent=available.length<2?'Cần ít nhất 2 mẫu đo thực để vẽ biểu đồ.':`Không có đủ số đo ${conf.name} cho lần chạy này.`;
    const pts=isReady?data.map(s=>{
      const x=35+(Number(s.at_sec)-t0)/(t1-t0)*587;
      const y=168-Math.max(0,Math.min(maxv,Number(s[conf.key])))/maxv*152;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }):[];
    $('os-line-cpu').setAttribute('points',pts.join(' '));
  }
  // Wall-clock duration of the ENTIRE run: measured persisted timestamps, never a fabricated sample.
  function runElapsedSeconds(run){
    if(!run || !run.created_at || !run.finished_at)return null;
    const from=Date.parse(run.created_at),to=Date.parse(run.finished_at);
    if(!Number.isFinite(from)||!Number.isFinite(to)||to<from)return null;
    return (to-from)/1000;
  }
  function sameWorkload(a,b){
    const aIds=Array.isArray(a.input_sessions)?a.input_sessions.map(String).sort():[];
    const bIds=Array.isArray(b.input_sessions)?b.input_sessions.map(String).sort():[];
    return a.kind===b.kind && aIds.length>0 && JSON.stringify(aIds)===JSON.stringify(bIds);
  }
  function wholeRunLabel(run){
    const elapsed=runElapsedSeconds(run);
    return elapsed===null?'—':fmt(elapsed,' giây',2);
  }
  function measuredDelta(samples,key){
    const good=samples.filter(s=>s[key]!==null && s[key]!==undefined && Number.isFinite(Number(s[key])));
    if(good.length<2 || good[good.length-1][key]<good[0][key])return null;
    return good[good.length-1][key]-good[0][key];
  }
  function tableForJobs(run){
    if(!run.jobs.length){$('os-jobs').textContent='Chưa có tác vụ.';return;}
    $('os-jobs').innerHTML=`<table class="os-table"><thead><tr><th>Video</th><th>Trạng thái</th><th>Chờ (s)</th><th>Xử lý (s)</th><th>Tổng thời gian (s)</th></tr></thead><tbody>${run.jobs.map(j=>
      `<tr><td>${esc(j.video_name||j.session_id)}</td><td>${esc(j.status)}</td><td>${fmt(j.waiting_sec,'',3)}</td><td>${fmt(j.processing_sec,'',3)}</td><td>${fmt(j.turnaround_sec,'',3)}</td></tr>`).join('')}</tbody></table>`;
  }
  function markerTrace(run){
    if(!(run.markers||[]).length){$('os-markers').textContent='Chưa có mốc thực thi.';return;}
    $('os-markers').innerHTML=run.markers.map(m=>`<div class="os-marker"><time>${esc(dt(m.at))}</time><strong>${esc(m.phase)}</strong> ${esc(m.note||'')}</div>`).join('');
  }
  async function loadRun(id){
    if(!id)return;
    selectedRun=id;
    const serial=++runLoadSerial;
    try{
      const {run}=await fetchJSON(`/api/os-lab/runs/${encodeURIComponent(id)}`);
      // Out-of-order network responses must not overwrite a newer selection.
      if(serial!==runLoadSerial || selectedRun!==id)return;
      $('os-run-title').textContent=run.kind==='camera'?'Phiên Camera':run.kind==='analysis'?'Phân tích video':'Thí nghiệm video';
      const files=[...new Set((run.jobs||[]).map(j=>j.video_name).filter(Boolean))];
      const fileLabel=files.length===1?files[0]:files.length>1?`${files.length} video`:(run.kind==='camera'?'Camera AI':'Video không xác định');
      $('os-run-subtitle').textContent=`${fileLabel} · ${run.provider||'—'} · ${run.policy||'—'} · ${run.worker_limit} worker · ${dt(run.created_at)}`;
      const badge=$('os-run-status');badge.textContent=statuses[run.status]||run.status;
      badge.className='os-pill '+(run.status==='running'?'active':run.status==='completed'?'complete':'');
      const host=run.host_info||{};
      const specs=[host.os,host.cpu_name,host.cpu_physical!=null?`${host.cpu_physical} nhân vật lý`:null,
                   host.cpu_logical!=null?`${host.cpu_logical} luồng logic`:null,
                   host.ram_total_gb!=null?`${host.ram_total_gb} GB RAM`:null].filter(Boolean);
      $('os-host-specs').textContent=specs.length?'Máy thí nghiệm: '+specs.join(' · '):'Không có thông tin cấu hình phần cứng cho lần chạy này.';
      const st=run.stats;
      $('os-run-overview').hidden=false;
      $('os-run-elapsed').textContent=wholeRunLabel(run);
      num('os-cpu-avg',st.cpu_system_avg,'%');
      num('os-flask-peak',st.flask_peak_observed,' MB');
      // An idle background Ollama process is not evidence of GPU/CPU usage by a Gemini task.
      if(run.provider==='ollama')num('os-ollama-peak',st.ollama_peak_observed,' MB');
      else $('os-ollama-peak').textContent='Không dùng';
      num('os-vram-peak',st.vram_peak_observed,' MB');
      num('os-wait-avg',st.mean_wait_sec,' s',3);
      num('os-processing-avg',st.mean_processing_sec,' s',3);
      num('os-flask-cpu',st.cpu_flask_avg,'%');
      if(run.provider==='ollama')num('os-ollama-cpu',st.cpu_ollama_avg,'%');
      else $('os-ollama-cpu').textContent='Không dùng';
      const ss=run.samples || [];
      chart(ss);
      const last=ss[ss.length-1];
      num('os-camera-frames',last?.recording_frames,'',0);
      num('os-flask-pid',run.host_info.flask_pid,'',0);
      num('os-flask-threads',last?.flask_threads,'',0);
      num('os-user-delta',measuredDelta(ss,'flask_user_cpu_sec'),' s',3);
      num('os-kernel-delta',measuredDelta(ss,'flask_kernel_cpu_sec'),' s',3);
      num('os-ctx-vol',measuredDelta(ss,'flask_ctx_voluntary'),'',0);
      num('os-ctx-invol',measuredDelta(ss,'flask_ctx_involuntary'),'',0);
      num('os-pagefaults',measuredDelta(ss,'flask_pagefaults'),'',0);
      num('os-camera-fps',last?.recording_fps_observed,' FPS');
      $('os-net-delta').textContent=kb(measuredDelta(ss,'net_sent_bytes_machine'));
      $('os-write-delta').textContent=kb(measuredDelta(ss,'flask_write_bytes'));
      tableForJobs(run);markerTrace(run);
      const exportLink=$('os-export');exportLink.hidden=false;
      exportLink.href=`/api/os-lab/runs/${encodeURIComponent(id)}/summary.csv`;
      const rawLink=$('os-export-samples'); if(rawLink){rawLink.hidden=false;rawLink.href=`/api/os-lab/runs/${encodeURIComponent(id)}/samples.csv`;}
      const exportJobs=$('os-export-jobs');exportJobs.hidden=false;
      exportJobs.href=`/api/os-lab/runs/${encodeURIComponent(id)}/jobs.csv`;
      // Button availability is controlled by batch/queue state, not a historical run.
    }catch(e){feedback('Không tải được kết quả đo: '+e.message,true);}
  }
  // Presets select a controlled comparison, not just another view of the same generic table.
  const studyQuestions={
    workers:'1. Số worker ảnh hưởng đến thời gian thế nào?',
    engines:'2. Gemini và Ollama dùng tài nguyên khác nhau ra sao?',
    inputs:'3. Video ngắn và dài ảnh hưởng hiệu năng thế nào?'
  };
  function compareUI(ids){
    const target=$('os-compare');
    const study=$('os-study-mode').value;
    if(ids.length!==2){
      target.hidden=true;target.replaceChildren();
      return;
    }
    const choices=ids.map(id=>runs.find(r=>r.id===id));
    if(choices.some(r=>!r)){
      target.hidden=true;
      return;
    }
    const [a,b]=choices;
    const names=choices.map(r=>`${r.provider||r.kind} / ${(r.policy||'fifo').toUpperCase()} / ${r.worker_limit} worker`);
    const jobCount=r=>(r.jobs||[]).length;
    const durations=r=>(r.jobs||[]).map(j=>Number(j.estimated_seconds)).filter(x=>Number.isFinite(x)&&x>0);
    const duration=r=>jobCount(r)===1&&durations(r).length===1?durations(r)[0]:null;
    const ratio=r=>duration(r)>0 && r.stats?.mean_processing_sec!=null && Number.isFinite(Number(r.stats.mean_processing_sec))
      ?Number(r.stats.mean_processing_sec)/duration(r):null;
    const metric=(r,key)=>key==='__elapsed__'?runElapsedSeconds(r)
      :key==='__duration__'?duration(r)
      :key==='__ratio__'?ratio(r)
      :r.provider!=='ollama'&&['ollama_peak_observed','cpu_ollama_avg'].includes(key)?null:r.stats?.[key];
    const definitions={
      workers:[
        ['Thời gian hoàn tất cả lượt','__elapsed__',' giây'],
        ['Chờ hàng đợi trung bình','mean_wait_sec',' giây'],
        ['Xử lý trung bình/video','mean_processing_sec',' giây'],
        ['CPU toàn máy trung bình','cpu_system_avg','%'],
        ['RAM Flask cao nhất','flask_peak_observed',' MB']
      ],
      engines:[
        ['Xử lý trung bình/video','mean_processing_sec',' giây'],
        ['Thời gian hoàn tất cả lượt','__elapsed__',' giây'],
        ['CPU toàn máy trung bình','cpu_system_avg','%'],
        ['CPU Flask trung bình (theo 1 lõi)','cpu_flask_avg','%'],
        ['CPU Ollama trung bình (theo 1 lõi)','cpu_ollama_avg','%'],
        ['RAM Flask cao nhất','flask_peak_observed',' MB'],
        ['RAM Ollama cao nhất','ollama_peak_observed',' MB'],
        ['GPU toàn máy cao nhất','gpu_peak_observed','%'],
        ['VRAM GPU toàn máy cao nhất','vram_peak_observed',' MB']
      ],
      inputs:[
        ['Thời lượng video nguồn','__duration__',' giây'],
        ['Xử lý trung bình/video','mean_processing_sec',' giây'],
        ['Xử lý / 1 giây video','__ratio__',' giây/giây'],
        ['Thời gian hoàn tất cả lượt','__elapsed__',' giây'],
        ['CPU toàn máy trung bình','cpu_system_avg','%'],
        ['RAM Flask cao nhất','flask_peak_observed',' MB']
      ]
    };
    const metrics=definitions[study]||definitions.workers;
    const completed=choices.every(r=>r.status==='completed');
    let controlled=false;
    if(study==='workers'){
      controlled=completed&&sameWorkload(a,b)&&a.provider==='gemini'&&b.provider==='gemini'&&
        a.policy==='fifo'&&b.policy==='fifo'&&
        [Number(a.worker_limit),Number(b.worker_limit)].sort().join(',')==='1,2'&&jobCount(a)>=2;
    }else if(study==='engines'){
      controlled=completed&&sameWorkload(a,b)&&a.policy==='fifo'&&b.policy==='fifo'&&
        Number(a.worker_limit)===1&&Number(b.worker_limit)===1&&
        [a.provider,b.provider].sort().join(',')==='gemini,ollama'&&jobCount(a)===1;
    }else{
      controlled=completed&&jobCount(a)===1&&jobCount(b)===1&&duration(a)>0&&duration(b)>0&&duration(a)!==duration(b)&&
        a.provider===b.provider&&Number(a.worker_limit)===1&&Number(b.worker_limit)===1&&
        a.policy==='fifo'&&b.policy==='fifo';
    }
    target.hidden=false;
    target.innerHTML=`<h3>So sánh theo câu hỏi nghiên cứu</h3><p class="os-compare-caption">${esc(studyQuestions[study]||studyQuestions.workers)} — số liệu từ hai lần chạy thật.</p>`+
      (!controlled?'<p class="os-comparison-warning">Hai lượt được chọn chưa đáp ứng điều kiện so sánh của mục tiêu này hoặc có lỗi. Chỉ xem số liệu tham khảo; không kết luận yếu tố nào tốt hơn.</p>':'')+
      `<div class="os-compare-row os-compare-header"><strong>Chỉ số</strong><strong>A · ${esc(names[0])}</strong><strong>B · ${esc(names[1])}</strong></div>`+
      metrics.map(([label,key,suffix])=>`<div class="os-compare-row"><span>${esc(label)}</span><strong>${fmt(metric(a,key),suffix,['__elapsed__','__ratio__'].includes(key)?2:1)}</strong><strong>${fmt(metric(b,key),suffix,['__elapsed__','__ratio__'].includes(key)?2:1)}</strong></div>`).join('');
    // A/B only visualizes recorded numbers; no hidden AI call or automated interpretation.

  }
  async function loadRuns(){
    try{
      const data=await fetchJSON('/api/os-lab/runs');runs=data.runs;
      const root=$('os-runs');
      $('os-runs-count').textContent=`${runs.length} lần chạy`;
      const chosen=new Set([...root.querySelectorAll('.os-compare-check:checked')].map(x=>x.value));
      root.replaceChildren();
      if(!runs.length){root.textContent='Chưa có lần phân tích nào được ghi dữ liệu OS. Hãy chạy video hoặc ghi phiên Camera.';return;}
      const table=document.createElement('table');table.className='os-table';
      table.innerHTML='<thead><tr><th>Xem</th><th>Chọn so sánh</th><th>Thời gian</th><th>Tác vụ</th><th>AI</th><th>Lập lịch / Worker</th><th>Trạng thái</th><th>Chờ TB</th><th>Xử lý TB</th></tr></thead>';
      const tbody=document.createElement('tbody');table.append(tbody);
      runs.forEach(r=>{
        const row=document.createElement('tr');
        const cell1=document.createElement('td');const btn=document.createElement('button');btn.type='button';btn.textContent='Xem';btn.addEventListener('click',()=>loadRun(r.id));cell1.append(btn);
        const cell2=document.createElement('td');const check=document.createElement('input');check.type='checkbox';check.className='os-compare-check';check.value=r.id;check.checked=chosen.has(r.id);
        check.addEventListener('change',()=>{const selected=[...root.querySelectorAll('.os-compare-check:checked')];if(selected.length>2)selected[0].checked=false;compareUI([...root.querySelectorAll('.os-compare-check:checked')].map(x=>x.value));});cell2.append(check);
        row.append(cell1,cell2);
        [dt(r.created_at),({experiment:'Thí nghiệm video',analysis:'Phân tích video',camera:'Camera AI'}[r.kind]||r.kind),r.provider||'—',`${r.policy||'—'} / ${r.worker_limit}`,statuses[r.status]||r.status,
          fmt(r.stats.mean_wait_sec,' s',3),fmt(r.stats.mean_processing_sec,' s',3)].forEach(value=>{const td=document.createElement('td');td.textContent=value;row.append(td);});
        tbody.append(row);
      });root.append(table);
      compareUI([...chosen]);
      if(!selectedRun || !runs.some(r=>r.id===selectedRun))selectedRun=data.controller.active_run_id||(runs[0]?.id);
      if(selectedRun)await loadRun(selectedRun);
      $('os-start').disabled=!!data.controller.active_run_id;
    }catch(e){feedback('Không tải được lịch sử đo: '+e.message,true);}
  }
  const studies={
    workers:{
      info:'Cùng ít nhất 2 video, Gemini và FIFO; chỉ thay đổi số worker (A: 1, B: 2). Tổng thời gian và chờ hàng đợi là các chỉ số chính.',
      a:['Gemini · 1 worker','FIFO · cùng bộ video'],
      b:['Gemini · 2 workers','FIFO · cùng bộ video']
    },
    engines:{
      info:'Cùng một video, 1 worker và FIFO; A dùng Gemini API, B dùng Ollama cục bộ. Gemini có thể tiêu thụ quota.',
      a:['Gemini API','1 worker · FIFO'],b:['Ollama Local AI','1 worker · FIFO']
    },
    inputs:{
      info:'Cùng Ollama, 1 worker và FIFO; chỉ thay đổi video nguồn (A ngắn hơn B). Nên chọn video có FPS và độ phân giải gần nhau.',
      a:['Video ngắn','Ollama · 1 worker · FIFO'],b:['Video dài','Ollama · 1 worker · FIFO']
    }
  };
  const isCloud=()=>pageMode==='compare'?$('os-study-mode').value!=='inputs':$('os-provider').value==='gemini';
  const checkedVideos=()=>[...$('os-videos').querySelectorAll('input:checked')].map(x=>x.value);
  function providerState(){
    const local=$('os-provider').value==='ollama';
    [...$('os-workers').options].forEach(opt=>opt.disabled=local&&opt.value!=='1');
    if(local)$('os-workers').value='1';
    $('os-provider-hint').textContent=local
      ?'Ollama sử dụng tối đa 1 worker suy luận để hạn chế quá tải VRAM.'
      :'Gemini dùng API thực và có thể tiêu thụ quota.';
    updateEstimate();
  }
  function policyState(){
    const isPriority=$('os-policy').value==='priority';
    $('os-form').classList.toggle('os-policy-priority',isPriority);
    $('os-policy-badge').textContent=$('os-policy').value.toUpperCase();
  }
  function changeMode(mode){
    pageMode=mode;
    $('os-mode-compare').classList.toggle('os-mode-active',mode==='compare');
    $('os-mode-quick').classList.toggle('os-mode-active',mode==='quick');
    $('os-mode-compare').setAttribute('aria-pressed',String(mode==='compare'));
    $('os-mode-quick').setAttribute('aria-pressed',String(mode==='quick'));
    $('os-ab-fields').hidden=mode!=='compare';
    $('os-quick-fields').hidden=mode!=='quick';
    $('os-repeat-box').hidden=mode!=='compare';
    $('os-batch-start').hidden=mode!=='compare';
    $('os-start').hidden=mode!=='quick';
    $('os-study-mode').disabled=mode==='quick';
    $('os-form').classList.toggle('os-mode-compare',mode==='compare');
    updateEstimate();
    if(currentBatchId)void loadBatch();
  }
  function studyState(){
    const key=$('os-study-mode').value, study=studies[key]||studies.workers;
    $('os-study-hint').textContent=study.info;
    $('os-a-name').textContent=study.a[0];$('os-a-description').textContent=study.a[1];
    $('os-b-name').textContent=study.b[0];$('os-b-description').textContent=study.b[1];
    $('os-ab-video-hint').textContent={
      workers:'Chọn ít nhất 2 video; A và B dùng cùng bộ video.',
      engines:'Chọn đúng 1 video; A và B dùng cùng video đó.',
      inputs:'Chọn hai video khác nhau: A ngắn hơn, B dài hơn.'
    }[key];
    $('os-duration-picker').hidden=pageMode==='quick'||key!=='inputs';
    $('os-video-picker').hidden=pageMode==='compare'&&key==='inputs';
    compareUI([...$('os-runs').querySelectorAll('.os-compare-check:checked')].map(x=>x.value));
    updateEstimate();
    if(currentBatchId)void loadBatch();
  }
  function updateEstimate(){
    if(!$('os-form'))return;
    const key=$('os-study-mode').value;
    $('os-duration-picker').hidden=pageMode==='quick'||key!=='inputs';
    $('os-video-picker').hidden=pageMode==='compare'&&key==='inputs';
    const repeats=Number($('os-repeats').value)||1;
    const selected=checkedVideos();
    let count=0;
    if(pageMode==='quick')count=selected.length;
    else if(key==='workers')count=selected.length*2*repeats;
    else if(key==='engines'||key==='inputs')count=2*repeats;
    $('os-run-estimate').textContent=pageMode==='quick'
      ?`${count} video được chọn · sẽ gọi AI thật ${count} lần. Không thay đổi kết quả nhận diện đã lưu.`
      :`Dự kiến ${2*repeats} lượt đo A/B · ${count} lần xử lý video thật. ${isCloud()?'Có sử dụng Gemini API.':'Chỉ dùng Ollama tại máy.'}`;
  }
  function verifySelected(){
    if(pageMode==='quick'){
      const ids=checkedVideos();
      if(!ids.length)throw new Error('Hãy chọn ít nhất một video.');
      return {session_ids:ids};
    }
    const key=$('os-study-mode').value;
    if(key==='inputs'){
      const shortId=$('os-video-short').value, longId=$('os-video-long').value;
      const a=videoList.find(v=>v.id===shortId),b=videoList.find(v=>v.id===longId);
      if(!a||!b||shortId===longId)throw new Error('Cần hai video khác nhau cho phép thử ngắn/dài.');
      if(!(Number(a.duration_sec)>0&&Number(b.duration_sec)>Number(a.duration_sec)))
        throw new Error('Video A phải ngắn hơn video B và có thời lượng hợp lệ.');
      return {short_id:shortId,long_id:longId};
    }
    const ids=checkedVideos();
    if(key==='workers'&&ids.length<2)throw new Error('Cần ít nhất 2 video để so sánh 1 và 2 worker.');
    if(key==='engines'&&ids.length!==1)throw new Error('Chọn đúng 1 video chung để so sánh Gemini/Ollama.');
    return {session_ids:ids};
  }
  async function startExperiment(event){
    event.preventDefault();
    try{
      const selection=verifySelected();
      // No persistent opt-in checkbox or distracting banners on the main form.
      // Ask for consent immediately before any actual cloud processing.
      const cloudApproved=!isCloud() || window.confirm(
        'Phép đo sẽ phân tích lại video bằng Gemini API. Dữ liệu video sẽ được gửi tới dịch vụ đám mây và có thể tiêu thụ quota. Bạn đồng ý chạy chứ?'
      );
      if(!cloudApproved)return;
      if(pageMode==='compare'){
        const repeats=Number($('os-repeats').value),study=$('os-study-mode').value;
        const button=$('os-batch-start');button.disabled=true;
        feedback('Đang tạo các lượt đo A/B...');
        try{
          const data=await fetchJSON('/api/os-lab/batch/start',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({study,repeats,...selection,confirm_real_ai:true,confirm_cloud:isCloud()&&cloudApproved})});
          currentBatchId=data.batch_id;showingBatchRunId=null;
          feedback('Đã bắt đầu đo A/B thật. Có thể tải lại trang để xem tiến độ.');
          await loadBatch();
        }finally{button.disabled=false;}
      }else{
        const priorities={};
        $('os-videos').querySelectorAll('.os-priority').forEach(sel=>{priorities[sel.dataset.sessionId]=Number(sel.value);});
        const button=$('os-start');button.disabled=true;
        feedback('Đang tạo lượt đo nhanh...');
        try{
          const result=await fetchJSON('/api/os-lab/run',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({...selection,priorities,provider:$('os-provider').value,workers:Number($('os-workers').value),policy:$('os-policy').value})});
          selectedRun=result.run_id;await loadRuns();feedback('AI đang phân tích lại video và đo tài nguyên mới.');
        }finally{button.disabled=false;}
      }
    }catch(e){feedback(e.message,true);}
  }
  function median(values){
    const good=values.filter(x=>x!==null&&x!==undefined&&Number.isFinite(Number(x))).map(Number).sort((a,b)=>a-b);
    if(!good.length)return null;
    return good.length%2?good[(good.length-1)/2]:(good[good.length/2-1]+good[good.length/2])/2;
  }
  function renderBatchComparison(batch){
    const target=$('os-batch-comparison');
    const a=batch.results.filter(x=>x.label==='A'&&x.run?.status==='completed').map(x=>x.run);
    const b=batch.results.filter(x=>x.label==='B'&&x.run?.status==='completed').map(x=>x.run);
    if(!a.length||!b.length){target.hidden=true;target.replaceChildren();return;}
    const rElapsed=r=>runElapsedSeconds(r);
    const ratio=r=>{
      const jobs=r.jobs||[];
      if(jobs.length!==1||!Number(jobs[0].estimated_seconds))return null;
      const raw=r.stats?.mean_processing_sec;
      if(raw===null||raw===undefined)return null;
      const t=Number(raw);
      return Number.isFinite(t)?t/Number(jobs[0].estimated_seconds):null;
    };
    const metrics={
      workers:[['Hoàn tất lượt (giây)',rElapsed],['Chờ hàng đợi TB (giây)',r=>r.stats?.mean_wait_sec],['Xử lý TB/video (giây)',r=>r.stats?.mean_processing_sec],['CPU toàn máy TB (%)',r=>r.stats?.cpu_system_avg],['RAM Flask cao nhất (MB)',r=>r.stats?.flask_peak_observed]],
      engines:[['Hoàn tất lượt (giây)',rElapsed],['Xử lý TB/video (giây)',r=>r.stats?.mean_processing_sec],['CPU toàn máy TB (%)',r=>r.stats?.cpu_system_avg],['RAM Flask cao nhất (MB)',r=>r.stats?.flask_peak_observed],['VRAM toàn GPU cao nhất (MB)',r=>r.stats?.vram_peak_observed]],
      inputs:[['Thời lượng video (giây)',r=>r.jobs?.[0]?.estimated_seconds],['Xử lý/video (giây)',r=>r.stats?.mean_processing_sec],['Xử lý / 1 giây video',ratio],['CPU toàn máy TB (%)',r=>r.stats?.cpu_system_avg],['RAM Flask cao nhất (MB)',r=>r.stats?.flask_peak_observed]]
    };
    const rows=(metrics[batch.study]||metrics.workers).map(([name,calc])=>{
      const av=median(a.map(calc)),bv=median(b.map(calc));
      const diff=av===null||bv===null?null:bv-av;
      return `<div class="os-compare-row"><span>${esc(name)}</span><strong>${fmt(av,'',2)}</strong><strong>${fmt(bv,'',2)}</strong><strong>${diff===null?'—':`${diff>0?'+':''}${fmt(diff,'',2)}`}</strong></div>`;
    });
    const complete=batch.status==='completed'&&a.length===batch.repeats&&b.length===batch.repeats;
    target.hidden=false;
    target.innerHTML=`<h3>So sánh A/B ${complete?'đã hoàn tất':'(kết quả tạm thời)'}</h3>`+
      `<p class="os-note">A: ${a.length}/${batch.repeats} lượt đạt · B: ${b.length}/${batch.repeats} lượt đạt. ${batch.repeats===3?'Dùng trung vị của các lượt đạt, không lấy trung bình.':'Dữ liệu từ một lượt đo mỗi cấu hình.'}</p>`+
      `<div class="os-compare-row os-compare-header"><strong>Chỉ số</strong><strong>A</strong><strong>B</strong><strong>B − A</strong></div>${rows.join('')}`+
      `<p class="os-note">${complete?'Chênh lệch được tính từ các lần AI xử lý thật.':'Chưa đủ lượt để kết luận về hiệu năng.'} CPU/GPU toàn máy có thể bao gồm chương trình khác. ${batch.study==='inputs'?'Thời lượng không phải yếu tố duy nhất nếu video khác FPS, độ phân giải hoặc nội dung.':''}</p>`+
      `<div class="os-batch-run-links"><a class="btn secondary os-mini" href="/api/os-lab/batch/${encodeURIComponent(batch.id)}/comparison.csv">Tải CSV A/B</a>${batch.results.map(x=>`<button class="btn secondary os-mini" type="button" data-os-run="${esc(x.run_id)}">Xem ${esc(x.label)} · lần ${x.round}</button>`).join('')}</div>`;
    target.querySelectorAll('[data-os-run]').forEach(btn=>btn.addEventListener('click',()=>loadRun(btn.dataset.osRun)));
  }
  async function loadBatch(){
    try{
      const data=await fetchJSON(currentBatchId?`/api/os-lab/batch/${encodeURIComponent(currentBatchId)}`:'/api/os-lab/batch/latest');
      const batch=data.batch;
      if(!batch)return;
      currentBatchId=batch.id;
      const running=['running','stopping'].includes(batch.status);
      const displayStatus={running:'Đang chạy',stopping:'Đang dừng',completed:'Hoàn tất',failed:'Có lỗi',cancelled:'Đã dừng',interrupted:'Gián đoạn'};
      const finished=batch.finished_legs||0;
      $('os-batch-caption').textContent=`${({workers:'So sánh worker',engines:'So sánh Gemini/Ollama',inputs:'So sánh video ngắn/dài'}[batch.study]||'Thí nghiệm')} · ${finished}/${batch.total_legs} lượt hoàn tất`;
      $('os-batch-status').textContent=displayStatus[batch.status]||batch.status;
      $('os-batch-status').className='os-pill'+(running?' active':batch.status==='completed'?' complete':'');
      const progress=$('os-batch-progress');progress.max=batch.total_legs;progress.value=finished;
      $('os-batch-cancel').hidden=!running;
      $('os-mode-compare').disabled=running;$('os-mode-quick').disabled=running;
      $('os-batch-start').disabled=running;$('os-start').disabled=running;
      $('os-study-mode').disabled=running||pageMode==='quick';
      const steps=$('os-batch-steps');steps.replaceChildren();
      batch.plan.forEach((step,i)=>{
        const result=batch.results.find(x=>x.round===step.round&&x.label===step.label);
        const node=document.createElement('span');
        node.textContent=`${step.label} · lần ${step.round}: ${result?(statuses[result.run?.status]||result.run?.status||'Đang chờ'):'Chưa chạy'}`;
        node.className=result?.run?.status==='completed'?'os-step-done':result?.run?.status==='running'?'os-step-running':'';
        steps.append(node);
      });
      $('os-a-status').textContent=`${batch.results.filter(x=>x.label==='A'&&x.run?.status==='completed').length}/${batch.repeats} lượt`;
      $('os-b-status').textContent=`${batch.results.filter(x=>x.label==='B'&&x.run?.status==='completed').length}/${batch.repeats} lượt`;
      // A completed batch belongs to its own study and selected videos. Changing
      // the study must never make the old comparison appear to be a new result.
      const isHistorical=!running;
      const studyChanged=batch.study!==$('os-study-mode').value;
      const quickView=pageMode==='quick';
      if(isHistorical){
        if(studyChanged || quickView){
          $('os-batch-comparison').hidden=true;
          $('os-batch-comparison').replaceChildren();
          $('os-batch-caption').textContent=quickView
            ?'Đo nhanh: chọn video rồi chạy để nhận số liệu mới.'
            :'Chưa có kết quả A/B cho mục tiêu đang chọn. Có thể xem lượt cũ trong Lịch sử lần đo.';
          $('os-batch-status').textContent='Lượt trước đã lưu';
          $('os-batch-progress').value=0;
          $('os-batch-steps').replaceChildren();
          $('os-a-status').textContent='Chưa chạy';
          $('os-b-status').textContent='Chưa chạy';
        }else{
          $('os-batch-caption').textContent='Kết quả A/B đã lưu · '+$('os-batch-caption').textContent;
          renderBatchComparison(batch);
        }
      }else{
        renderBatchComparison(batch);
      }
      const latest=batch.results[batch.results.length-1];
      if(latest&&latest.run_id&&(showingBatchRunId!==latest.run_id || running)){
        showingBatchRunId=latest.run_id;
        if(selectedRun===null||selectedRun===latest.run_id||running)await loadRun(latest.run_id);
      }
      if(batch.error&&batch.status!=='running'){
        const failure=$('os-batch-caption');failure.textContent+=` · ${batch.error}`;
      }
    }catch(e){feedback('Không tải được tiến độ A/B: '+e.message,true);}
  }
  $('os-mode-compare').addEventListener('click',()=>changeMode('compare'));
  $('os-mode-quick').addEventListener('click',()=>changeMode('quick'));
  $('os-study-mode').addEventListener('change',studyState);
  $('os-provider').addEventListener('change',providerState);
  $('os-repeats').addEventListener('change',updateEstimate);
  $('os-video-short').addEventListener('change',updateEstimate);
  $('os-video-long').addEventListener('change',updateEstimate);
  $('os-policy').addEventListener('change',policyState);
  $('os-chart-mode').addEventListener('change',()=>chart(currentSamples));
  $('os-reload-videos').addEventListener('click',loadVideos);
  $('os-form').addEventListener('submit',startExperiment);
  $('os-refresh').addEventListener('click',()=>{loadRuns();loadVideos();loadBatch();});
  $('os-batch-cancel').addEventListener('click',async()=>{
    try{await fetchJSON('/api/os-lab/batch/cancel',{method:'POST'});feedback('Đã yêu cầu dừng. Lượt đang chạy không bị hủy.');await loadBatch();}
    catch(e){feedback(e.message,true);}
  });
  changeMode('compare');studyState();policyState();providerState();chart([]);
  loadVideos();loadRuns();loadBatch();
  setInterval(async()=>{if(polling)return;polling=true;try{await Promise.all([loadRuns(),loadBatch()]);}finally{polling=false;}},3000);
})();
