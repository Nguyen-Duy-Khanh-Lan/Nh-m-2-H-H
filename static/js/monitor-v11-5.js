/* BehaviorVision V11.5 – System Monitor. All values originate from live telemetry. */
(() => {
  'use strict';
  if (document.body.dataset.page !== 'dashboard') return;
  const el = id => document.getElementById(id);
  const set = (id, value) => { const node = el(id); if (node) node.textContent = value; };
  const num = value => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value)) ? Number(value) : null;
  const pct = v => num(v) === null ? '—' : `${num(v).toLocaleString('vi-VN',{maximumFractionDigits:1,minimumFractionDigits:1})}%`;
  const size = v => num(v) === null ? '—' : `${num(v).toLocaleString('vi-VN',{maximumFractionDigits:1})} MB`;
  const rate = v => num(v) === null ? '—' : `${num(v).toLocaleString('vi-VN',{maximumFractionDigits:2})} MB/s`;
  const meter = (id, v, max=100) => {const node=el(id);if(node)node.style.width=(num(v)===null||!num(max)?0:Math.max(0,Math.min(100,num(v)/num(max)*100)))+'%'};
  const pad = n => String(n).padStart(2,'0');
  const duration = v => { if (num(v)===null) return '—'; const x=Math.max(0,Math.floor(num(v)));return `${Math.floor(x/3600)}g ${pad(Math.floor(x%3600/60))}p ${pad(x%60)}s`; };
  const NS = 'http://www.w3.org/2000/svg';
  const svgNode = (tag, attrs, body) => { const node=document.createElementNS(NS,tag); Object.entries(attrs).forEach(([k,v])=>node.setAttribute(k,String(v))); if(body!==undefined)node.textContent=body; return node; };
  let selectedSeconds = 60;
  let busy = false;
  let lastEpoch = null;
  const chart = el('v115-chart');
  const ranges = document.querySelectorAll('[data-monitor-range]');
  ranges.forEach(b=>b.addEventListener('click',()=>{selectedSeconds=Number(b.dataset.monitorRange)||60;ranges.forEach(x=>x.classList.toggle('active',x===b));if(window.__bvLastSamples)drawChart(window.__bvLastSamples)}));

  function drawChart(history) {
    if (!chart) return;
    chart.replaceChildren();
    const right=813,left=54,top=22,bottom=228;
    for (const v of [0,25,50,75,100]) {
      const y=bottom-(v/100)*(bottom-top);
      chart.appendChild(svgNode('line',{x1:left,x2:right,y1:y,y2:y,class:'grid'}));
      chart.appendChild(svgNode('text',{x:40,y:y+4,'text-anchor':'end',class:'tick'},`${v}%`));
    }
    const valid=(history||[]).filter(x=>num(x?.sample_epoch)!==null).sort((a,b)=>a.sample_epoch-b.sample_epoch);
    const end=valid.length?valid[valid.length-1].sample_epoch:Date.now()/1000;
    const start=end-selectedSeconds;
    const windowed=valid.filter(x=>x.sample_epoch>=start);
    for(let i=0;i<=4;i++) {
      const at=start+i*selectedSeconds/4;
      const date=new Date(at*1000);
      chart.appendChild(svgNode('text',{x:left+i*(right-left)/4,y:257,'text-anchor':i===0?'start':i===4?'end':'middle',class:'tick'},`${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`));
    }
    for (const [key,color] of [['cpu_percent','cpu'],['ram_percent','ram'],['gpu_percent','gpu']]) {
      let fragment=[];
      const add=()=>{if(fragment.length>=2)chart.appendChild(svgNode('polyline',{points:fragment.join(' '),class:`trace ${color}`}));fragment=[]};
      for (const point of windowed) {
        const val=num(point[key]);
        if(val===null){add();continue;}
        const x=left+(point.sample_epoch-start)/selectedSeconds*(right-left);
        const y=bottom-(Math.max(0,Math.min(100,val))/100)*(bottom-top);
        fragment.push(`${x.toFixed(1)},${y.toFixed(1)}`);
      }
      add();
    }
    if(windowed.length<2)chart.appendChild(svgNode('text',{x:423,y:132,class:'v115-chart-placeholder','text-anchor':'middle'},'Đang tích lũy mẫu đo thực tế…'));
    const per=Math.max(0,Math.round(selectedSeconds));
    set('v115-sample-count',`${windowed.length} mẫu trong ${per} giây gần nhất · Lịch sử trong bộ nhớ máy chủ`);
  }

  async function refresh() {
    if(busy||document.hidden)return;
    busy=true;
    try {
      const response=await fetch('/api/system/live',{cache:'no-store'});
      const json=await response.json();
      if(!response.ok||json.ok===false)throw Error(json.error||`HTTP ${response.status}`);
      const t=json.telemetry||{},current=t.latest||{},g=json.gpu||{},q=json.queue||{},p=json.process||{},r=json.recording||{},provider=json.provider||{};
      if(!t.ready || num(current.sample_epoch)===null){set('v114-last-updated','Đang đo CPU · Chờ mẫu đầu tiên');return;}
      const secondsOld=Date.now()/1000-current.sample_epoch;
      const stale=secondsOld>Math.max(8,(Number(t.sample_interval_sec)||1)*6);
      const state=el('v114-last-updated');
      if(state){el('v115-connection')?.classList.toggle('error',stale);state.textContent=(stale?'Số liệu tạm ngừng · ':'Đang đo trực tiếp · ')+new Date(current.sample_epoch*1000).toLocaleTimeString('vi-VN');}
      if(stale){return;}
      lastEpoch=current.sample_epoch;
      set('cpu',pct(current.cpu_percent));set('ram',pct(current.ram_percent));
      set('cpu-inline',pct(current.cpu_percent));set('ram-inline',pct(current.ram_percent));
      meter('cpu-meter-fill',current.cpu_percent);meter('ram-meter-fill',current.ram_percent);
      set('v115-cpu-sub',`${t.logical_cpus||'—'} CPU logic · lấy mẫu liên tục`);
      set('v115-ram-sub',`${size(current.ram_used_mb)} / ${size(current.ram_total_mb)}`);
      set('gpu-inline-live',g.available?pct(g.gpu_util_percent):'—');
      set('vram-inline-live',g.available&&num(g.vram_used_mb)!==null&&num(g.vram_total_mb)!==null?`${(num(g.vram_used_mb)/1024).toLocaleString('vi-VN',{maximumFractionDigits:2})} / ${(num(g.vram_total_mb)/1024).toLocaleString('vi-VN',{maximumFractionDigits:2})} GB`:'—');
      meter('v115-gpu-fill',g.available?g.gpu_util_percent:null);
      meter('v115-vram-fill',g.available?g.vram_used_mb:null,g.vram_total_mb);
      set('v115-process-cpu',pct(p.cpu_percent));
      set('rss-inline',size(p.rss_mb));set('threads-inline',p.threads??'—');set('v115-cores',t.logical_cpus??'—');set('v115-uptime',duration(json.system?.uptime_sec));set('v115-pid',p.pid??'—');
      set('queued',q.queued??'—');set('running',q.running??'—');set('worker-limit',q.worker_limit??'—');set('queue-policy-pill',String(q.policy||'—').toUpperCase());
      set('v115-disk-read',rate(current.disk_read_mb_s));set('v115-disk-write',rate(current.disk_write_mb_s));
      set('v115-net-recv',rate(current.network_recv_mb_s));set('v115-net-send',rate(current.network_send_mb_s));
      set('v94-disk-free',num(json.storage?.free_bytes)===null?'—':`${(num(json.storage.free_bytes)/(1024**3)).toLocaleString('vi-VN',{maximumFractionDigits:1})} GB`);
      set('v94-recording-state',r.recording?'Đang ghi':'Không ghi');set('v94-recording-frames',num(r.frames_written)===null?'—':num(r.frames_written).toLocaleString('vi-VN'));
      set('v94-recording-drops',num(r.frames_dropped)===null?'—':num(r.frames_dropped).toLocaleString('vi-VN'));
      set('v115-camera-state',json.camera?.running?'Đang bật':'Đang tắt');
      set('provider-model',provider.model||'—');set('provider-calls',provider.requests??'—');
      set('provider-status',provider.available?'Có thể sử dụng':provider.retry_after_sec?`Tạm ngừng ${provider.retry_after_sec}s`:'Chưa sẵn sàng');
      set('provider-error',provider.error||'Không có lỗi Gemini được ghi nhận.');
      const badge=el('provider-badge');if(badge){badge.textContent=provider.configured?'Đã cấu hình':'Chưa cấu hình';badge.classList.toggle('active',!!provider.configured);}
      window.__bvLastSamples=t.samples||[];
      drawChart(window.__bvLastSamples);
    } catch(error) {
      const status=el('v114-last-updated');if(status){el('v115-connection')?.classList.add('error');status.textContent='Mất kết nối · '+error.message;}
    } finally {busy=false;}
  }
  refresh();setInterval(refresh,2000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
})();
