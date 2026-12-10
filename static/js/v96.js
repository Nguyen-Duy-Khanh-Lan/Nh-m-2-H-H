/* V9.6: data from real Flask APIs, never substitute example figures. */
(()=>{
  'use strict';
  if(document.body.dataset.page!=='dashboard') return;
  const byId=id=>document.getElementById(id);
  const put=(id,value)=>{const el=byId(id);if(el)el.textContent=value;};
  const show=(value,suffix='')=>value===null||value===undefined||!Number.isFinite(Number(value))?'—':`${Number(value).toLocaleString('vi-VN',{maximumFractionDigits:2})}${suffix}`;
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const request=async url=>{let response=await fetch(url,{cache:'no-store'});if(!response.ok)throw Error(`HTTP ${response.status}`);const data=await response.json();if(data.ok===false)throw Error(data.error||'Lỗi API');return data;};
  const liveCpu=[];const liveRam=[];const maxSamples=50;let busy=false;
  const chartSource=byId('v96-chart-source');
  const chartInfo=byId('v96-chart-info');
  const selectedSource=()=>chartSource?.value||'recent';
  function drawSeries(data){
    const valid=data.filter(p=>Number.isFinite(p.cpu)&&Number.isFinite(p.ram));
    const coords=(key)=>valid.map((p,i)=>`${20+i*525/Math.max(1,valid.length-1)},${140-Math.max(0,Math.min(100,p[key]))*1.2}`).join(' ');
    byId('v96-cpu-line').setAttribute('points',coords('cpu'));
    byId('v96-ram-line').setAttribute('points',coords('ram'));
    return valid.length;
  }
  async function recentRun(){
    try {
      const list=await request('/api/os-lab/runs');
      // Show a single, named real session, never stitch different runs together.
      const run=(list.runs||[]).find(r=>Number(r.stats?.n)>0);
      if(!run){if(selectedSource()!=='recent')return;drawSeries([]);chartInfo.textContent='Chưa có thí nghiệm được lưu. Chạy video trong Phân tích video hoặc Thí nghiệm tài nguyên.';return;}
      const details=await request(`/api/os-lab/runs/${encodeURIComponent(run.id)}`);
      if(selectedSource()!=='recent')return;
      const samples=(details.run?.samples||[]).filter(s=>s.machine_cpu_pct!=null&&s.machine_ram_pct!=null);
      const n=drawSeries(samples.map(s=>({cpu:Number(s.machine_cpu_pct),ram:Number(s.machine_ram_pct)})));
      chartInfo.textContent=`Lần chạy đã lưu: ${run.provider||'—'} · ${run.worker_limit||'—'} worker · ${n} mẫu đo (${run.status==='running'?'đang xử lý':'đã kết thúc'}). Biểu đồ không gộp dữ liệu của các lần chạy khác nhau.`;
    } catch(error){drawSeries([]);chartInfo.textContent='Không tải được số liệu thí nghiệm: '+error.message;}
  }
  async function liveSample(){
    try{
      const r=await request('/api/system');
      const c=Number(r.system.cpu_percent),m=Number(r.system.ram_percent);
      if(Number.isFinite(c)&&Number.isFinite(m)){
        liveCpu.push(c);liveRam.push(m);
        if(liveCpu.length>maxSamples)liveCpu.shift();
        if(liveRam.length>maxSamples)liveRam.shift();
      }
      if(selectedSource()==='live'){
        const n=drawSeries(liveCpu.map((v,i)=>({cpu:v,ram:liveRam[i]})));
        chartInfo.textContent=`Theo dõi trực tiếp: ${n} mẫu, cách nhau khoảng 5 giây. Chỉ lấy mẫu khi trang này đang mở; tải lại trang sẽ bắt đầu từ đầu.`;
      }
    }catch(error){if(selectedSource()==='live')chartInfo.textContent='Không lấy được CPU/RAM trực tiếp: '+error.message;}
  }
  async function refreshChart(){
    if(selectedSource()==='recent')await recentRun();
    else {
      const n=drawSeries(liveCpu.map((v,i)=>({cpu:v,ram:liveRam[i]})));
      chartInfo.textContent=`Theo dõi trực tiếp: ${n} mẫu, cách nhau khoảng 5 giây. Chỉ lấy mẫu khi trang này đang mở.`;
    }
  }
  const load=async()=>{
    if(busy)return;busy=true;
    try{
      const d=await request('/api/performance/overview');
      put('v96-finished',show(d.video_jobs.finished));
      put('v96-wait',show(d.queue_wait_sec.average,' s'));
      put('v96-process',show(d.processing_sec.average,' s'));
      put('v96-success',show(d.video_jobs.success_rate,'%'));
      put('v96-queue',`${show(d.queue.queued)} / ${show(d.queue.running)}`);
      put('v96-workers',show(d.queue.worker_limit));
      put('v96-record',d.live_recording.recording?'Đang ghi':'Không ghi');
      put('v96-record-fps',show(d.live_recording.effective_fps,' FPS'));
      put('v96-dropped',show(d.live_recording.frames_dropped));
      put('v96-process-rss',show(d.process.rss_mb,' MB'));
      put('v96-measure-count',`${d.queue_wait_sec.samples} tác vụ có số đo chờ · ${d.processing_sec.samples} tác vụ có số đo xử lý`);
      const jobs=d.recent_jobs||[];
      byId('v96-job-rows').innerHTML=jobs.length?jobs.map(j=>`<tr><td title="${esc(j.filename||'')}">${esc(j.filename||'Video')}</td><td>${esc(j.status||'—')}</td><td>${show(j.queue_wait_sec,' s')}</td><td>${show(j.elapsed_sec,' s')}</td><td>${show(j.cpu_sec,' s')}</td><td>${show(j.rss_peak_mb,' MB')}</td></tr>`).join(''):'<tr><td colspan="6" class="empty-cell">Chưa có tác vụ video. Khi phân tích thật, số đo sẽ xuất hiện ở đây.</td></tr>';
    }catch(err){put('v96-measure-count','Không tải được Performance API: '+err.message)}
    finally{busy=false}
  };
  const benchmark=async()=>{
    try{
      const data=await request('/api/performance/benchmark/latest');
      if(!data.available){put('v96-bench-meta',data.message);return}
      const report=data.report;
      put('v96-bench-meta',`${report.video_filename} · ${report.generated_at} · Giải mã OpenCV, KHÔNG gọi Gemini.`);
      byId('v96-bench-results').innerHTML=(report.results||[]).map(r=>`<div class="v96-bench-item"><span>${show(r.workers)} worker</span><strong>${show(r.throughput_jobs_per_sec)} jobs/s</strong><small>${show(r.wall_sec)} giây · ${show(r.jobs)} tác vụ</small></div>`).join('');
    }catch(err){put('v96-bench-meta','Không đọc được benchmark: '+err.message)}
  };
  byId('v96-refresh')?.addEventListener('click',()=>{load();benchmark();liveSample();refreshChart()});
  chartSource?.addEventListener('change',refreshChart);
  load();liveSample();benchmark();refreshChart();
  setInterval(()=>{if(!document.hidden){liveSample();load();if(selectedSource()==='recent')recentRun();}},5000);
})();
