'use strict';
const $=id=>document.getElementById(id);
const connection=new URLSearchParams(location.hash.slice(1));
const token=connection.get('key'), port=Number(connection.get('port'));
function hideNames(){
  try {return localStorage.getItem('hideNames')==='y'}catch{return false}
}
const fmt=n=>n.toLocaleString('zh-CN');
const rate=(n,d)=>!d?'—':(n>0 && n/d<.0005?'<0.1%':(n/d*100).toFixed(1)+'%');
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icon=name=>'<svg aria-hidden="true"><use href="#'+name+'"/></svg>';
const colorList=['#4466df','#11ae9b','#9972ed','#f1aa48','#ea7584','#7099bf','#53647f'];
const defaultGroups=['定时任务','代码开发','日常对话','团队协作','其他业务'];
const roleName=k=>({main:'主智能体',others:'协作智能体'}[k]||'未分类');
const metricName={total:'总量',input:'输入',output:'输出'};
const groupName={session:'会话',business:'业务',model:'模型',project:'项目',role:'智能体'};
const state={period:'all',metric:'total',view:'session',sort:'total',dir:-1,page:1,size:10,scope:null,undated:false,private:hideNames()};
let data, index={}, raw=[], filtered=[], grouped=[], overall, daily=[], series, refreshBusy=false, timeout;
const alphabet=(a,b)=>a.localeCompare(b,'zh-CN');
const bySum=(a,b)=>b.total-a.total;
const daysBetween=(d,e)=>Math.round((Date.parse(e)-Date.parse(d))/86400000);
const shift=(s,n)=>new Date(Date.parse(s)+86400000*n).toISOString().slice(0,10);
const ymd=s=>s.replaceAll('-','.');
function dims(l){
  const sorted=[...new Set(l)].sort(alphabet);
  return sorted;
}
function blank(){
  return {total:0,input:0,output:0,calls:0,read:0,observed:0,main:0,others:0,partial:0,last:'',sessionSet:new Set()};
}
function plus(a,r){
  for(const k of ['input','output','calls','read','observed','partial']) a[k]+=r[k];
  a.total+=r.input+r.output;
  if(r.role==='main') a.main+=r.input+r.output;
  if(r.role==='others') a.others+=r.input+r.output;
  if(r.last>a.last) a.last=r.last;
  a.sessionSet.add(r.id);
  return a;
}
const sum=rows=>rows.reduce(plus,blank());
function group(rows,dim){
  const result=new Map();
  for(const r of rows){
    const key=dim==='session'?r.id:r[dim];
    if(!result.has(key)) result.set(key,{...blank(),key,name:dim==='session'?r.title:dim==='role'?roleName(key):key});
    plus(result.get(key),r);
  }
  return [...result.values()].sort(bySum);
}
async function request(op,params={}){
  if(!token||!Number.isInteger(port)||port<=0||port>65535)throw Error('请从 WorkSwarm 侧栏点击「Token」。');
  const res=await fetch('http://127.0.0.1:'+port+'/api/'+op,{credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',method:'POST',headers:{'Content-Type':'application/json','X-Insights':token},
          cache:'no-store',body:JSON.stringify(params),signal:AbortSignal.timeout(22000)});
  const obj=await res.json();
  if(!res.ok) throw Error(obj.error||'请求失败');
  return obj;
}
function message(s){
  clearTimeout(timeout);
  $('toast').textContent=s;$('toast').hidden=false;
  timeout=setTimeout(()=>$('toast').hidden=true,3200);
}
function options(id,label,values){
  const el=$(id), prev=el.value;
  el.replaceChildren(new Option(label,''));
  values.forEach(v=>el.add(new Option(v,v)));
  if(values.includes(prev)) el.value=prev;
}
function privacy(){
  const hidden=state.private;
  $('privacy').innerHTML=icon(hidden?'private':'hide');
  $('privacy').title=hidden?'显示会话标题和项目名':'隐藏会话标题和项目名';
  $('privacy').setAttribute('aria-label',$('privacy').title);
  const projects=dims(data.sessions.map(s=>s.project));
  index=Object.fromEntries(data.sessions.map(s=>[s.id,{...s,
       title:hidden?'会话 '+s.id.slice(0,6).toUpperCase():s.title,
       project:hidden?'项目 '+(projects.indexOf(s.project)+1):s.project}]));
  raw=data.rows.map(r=>({...r,title:index[r.id].title,project:index[r.id].project,business:index[r.id].business}));
  options('business','全部业务',dims(raw.map(r=>r.business)));
  options('model','全部模型',dims(raw.map(r=>r.model)));
}
async function reload(manual=false){
  if(refreshBusy)return;
  refreshBusy=true;
  $('refresh').disabled=true;
  $('refresh').firstElementChild.style.animation='rotate .75s linear infinite';
  try{
    const fresh=await request('usage');
    data=fresh;
    const first=raw.length===0;
    privacy();
    if(first&&!$('from').value){
      $('from').value=shift(data.today,-29);$('to').value=data.today;
    }
    $('from').max=$('to').max=data.today;
    $('updated').textContent='本机同步 '+data.updated.slice(11);
    $('updated').parentElement.classList.remove('off');
    $('content').hidden=false;
    $('loading').hidden=true;
    const warnings=[];
    if(data.skipped)warnings.push(data.skipped+' 个会话暂时无法读取');
    if(data.stale)warnings.push(data.stale+' 个会话沿用上次数据');
    if(data.invalid)warnings.push(data.invalid+' 条无有效用量的记录已跳过');
    if(!raw.length)warnings.push('尚未发现用量记录。请在 WorkSwarm 完成一次有用量回执的模型调用后刷新。');
    $('error').textContent=warnings.join('，');$('error').hidden=!warnings.length;
    render(false);
    if(manual)message('已刷新本机用量');
  }catch(e){
    $('loading').hidden=true;
    $('updated').parentElement.classList.add('off');
    $('updated').textContent=data?'上次同步 '+data.updated.slice(11):'未同步';
    $('error').textContent=(data?'刷新失败，保留上次数据。':'无法加载用量。')+(e instanceof TypeError?'请重新打开侧栏的「Token」，或在「我的扩展」重新加载看板。':e.message);
    $('error').hidden=false;
  }finally{
    $('refresh').disabled=false;$('refresh').firstElementChild.style.animation='';
    refreshBusy=false;
  }
}
function dates(){
  const today=data.today;
  if(state.period==='all')return [raw.map(r=>r.date).filter(Boolean).sort()[0]||today,today];
  if(state.period==='range')return [$('from').value||today,$('to').value||today];
  return [shift(today,state.period==='week'?-6:state.period==='month'?-29:0),today];
}
function activate(id,key,value){
  $(id).querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset[key]===value)));
}
function render(reset=true){
  if(!data)return;
  if(reset)state.page=1;
  const [start,end]=dates();
  $('dates').textContent=state.period==='range'?'':ymd(start)+(start===end?'':' – '+ymd(end));
  $('range').hidden=state.period!=='range';
  activate('period','period',state.period);
  const query=$('query').value.trim().toLowerCase();
  const subset=raw.filter(r=>['business','role','model'].every(k=>!$(k).value||r[k]===$(k).value)
    &&(!state.scope||r[state.scope.dim]===state.scope.key)
    &&(!query||[r.title,r.business,r.model,r.project,roleName(r.role)].join(' ').toLowerCase().includes(query)));
  const unplaced=sum(subset.filter(r=>!r.date));
  filtered=subset.filter(r=>state.undated?!r.date:state.period==='all'||(r.date&&r.date>=start&&r.date<=end));
  overall=sum(filtered);
  $('download').disabled=!filtered.length;
  $('coverage').innerHTML='本机用量账本 · 每分钟更新'+(unplaced.calls?
     ' <span>·</span> <button id="noDate" class="subtle">'+(state.undated?'返回全部记录':fmt(unplaced.calls)+' 次无时间戳（'+fmt(unplaced.total)+' Token）')+'</button>'
     +(state.undated?'':state.period==='all'?'计入总量，不计入趋势。':'未纳入日期筛选。'):'')
     +(overall.partial?' · '+fmt(overall.partial)+' 次仅有部分用量':'');
  if($('noDate'))$('noDate').onclick=()=>{state.undated=!state.undated;state.period='all';render();};
  renderMetrics();
  const dated=filtered.filter(r=>!!r.date);
  const monthly=daysBetween(start,end)>120;
  const byDate=new Map();
  for(const r of dated){
    const date=monthly?r.date.slice(0,7)+'-01':r.date;
    if(!byDate.has(date))byDate.set(date,blank());
    plus(byDate.get(date),r);
  }
  const months=d=>shift(d.slice(0,7)+'-28',4).slice(0,7)+'-01';
  daily=[];
  if(dated.length)for(let d=monthly?start.slice(0,7)+'-01':start;d<=end;d=monthly?months(d):shift(d,1)){
    daily.push({date:d,label:monthly?d.slice(0,7):d,...(byDate.get(d)||blank())});
  }
  $('trendTitle').textContent=monthly?'月度消耗趋势':'每日消耗趋势';
  drawTrend();
  distribution();
  table();
}
function renderMetrics(){
  const a=overall;
  const cells=[
    ['layers','总消耗 Token',fmt(a.total),fmt(a.calls)+' 次调用 · '+fmt(a.sessionSet.size)+' 个会话','#395ada','#eaf0ff'],
    ['input','输入 Token',fmt(a.input),'占总消耗 '+rate(a.input,a.total),'#008e7d','#def8f3'],
    ['output','输出 Token',fmt(a.output),'占总消耗 '+rate(a.output,a.total),'#8052d9','#f2ebff'],
    ['cache','缓存命中率',rate(a.read,a.observed),'已观测输入占比 '+rate(a.observed,a.input),'#bf7418','#fff2da']
  ];
  $('metrics').innerHTML=cells.map(([ic,title,n,desc,c,bg])=>'<div class="kpi" style="--accent:'+c+';--pale:'+bg+'"><div><i>'+icon(ic)+'</i>'+title+'</div><strong>'+n+'</strong><small>'+desc+'</small></div>').join('');
}
function short(n){
  if(n>=1e8)return +(n/1e8).toFixed(2)+' 亿';
  if(n>=1e4)return +(n/1e4).toFixed(1)+' 万';
  return fmt(n);
}
function drawTrend(){
  const el=$('plot'),metric=state.metric,tip=$('tip');
  activate('metric','key',metric);tip.hidden=true;
  if(!daily.length){
    el.innerHTML='<div class="blank">暂无带日期的记录</div>';
    $('trendNote').textContent='';series=null;return;
  }
  const values=daily.map(r=>r[metric]);
  const peak=Math.max(...values);
  const idx=values.indexOf(peak);
  const digits=10**Math.floor(Math.log10(Math.max(1,peak)/4));
  const step=[1,1.5,2,2.5,3,4,5,6,8,10].map(x=>Math.max(1,Math.ceil(x*digits))).find(x=>x*4>=peak)||1;
  const w=el.clientWidth||550,h=el.clientHeight||210,L=53,R=13,T=15,B=25,bottom=h-B;
  const x=i=>daily.length===1?(L+w-R)/2:L+(w-L-R)*i/(daily.length-1);
  const y=n=>T+(1-n/(step*4))*(bottom-T);
  const c={total:'#4466df',input:'#0b9f8c',output:'#8952d5'}[metric];
  const peakDate=daily[idx].label;
  const dated=values.reduce((a,b)=>a+b,0);
  $('trendNote').innerHTML='<i class="dot" style="background:'+c+'"></i> '+(daily.length===1?'当日':'峰值')+' '+peakDate+'　'+fmt(peak)+' Token'+(overall[metric]>dated?'<span title="缺少时间戳的调用只计入总数，详见底部统计口径">有日期的用量占 '+rate(dated,overall[metric])+'</span>':'');
  let html='<defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="'+c+'" stop-opacity=".21"/><stop offset="100%" stop-color="'+c+'" stop-opacity=".015"/></linearGradient></defs>';
  for(let i=0;i<=4;i++){
    const yy=y(i*step);
    html+='<path stroke="#e4eaf4" stroke-width="1" stroke-dasharray="4 4" d="M'+L+' '+yy+'H'+(w-R)+'"/><text text-anchor="end" x="'+(L-8)+'" y="'+(yy+4)+'">'+short(i*step)+'</text>';
  }
  const nLabels=Math.min(daily.length, Math.max(2,Math.floor((w-L)/74)));
  for(let n=0;n<nLabels;n++){
    const i=nLabels===1?0:Math.round(n*(daily.length-1)/(nLabels-1));
    const d=daily[i].label;
    html+='<text x="'+x(i)+'" y="'+(h-3)+'" text-anchor="'+(nLabels>1&&i===daily.length-1?'end':'middle')+'">'+(d.length===7?d:d.slice(5).replace('-','/'))+'</text>';
  }
  if(daily.length>1){
    let line=values.map((n,i)=>(i===0?'M':'L')+x(i).toFixed(2)+' '+y(n).toFixed(2)).join(' ');
    html+='<path d="'+line+' L'+x(daily.length-1)+' '+bottom+' H'+L+' Z" fill="url(#shade)"/><path stroke="'+c+'" stroke-width="2.5" fill="none" d="'+line+'"/>';
  }else{
    html+='<rect x="'+(x(0)-23)+'" y="'+y(peak)+'" width="46" height="'+(bottom-y(peak))+'" rx="4" fill="'+c+'" opacity=".75"/>';
  }
  const marker=(xx,yy)=>'<circle cx="'+xx+'" cy="'+yy+'" r="7" fill="'+c+'" opacity=".16"/><circle cx="'+xx+'" cy="'+yy+'" r="4" fill="'+c+'" stroke="white" stroke-width="1.5"/>';
  html+=marker(x(idx),y(peak))+'<g id="cursor" visibility="hidden"><path d="M0 '+T+'V'+bottom+'" stroke="#8391af" stroke-width="1" stroke-dasharray="3 4"/><g id="pin">'+marker(0,0)+'</g></g>';
  el.innerHTML='<svg viewBox="0 0 '+w+' '+h+'" aria-hidden="true">'+html+'</svg>';
  series={x,y,L,R,w,values,index:idx};
}
function showPoint(i){
  if(!series)return;
  const {x,y,values,w}=series;
  i=Math.max(0,Math.min(daily.length-1,i));
  series.index=i;
  $('cursor').setAttribute('visibility','visible');
  $('cursor').setAttribute('transform','translate('+x(i)+' 0)');
  $('pin').setAttribute('transform','translate(0 '+y(values[i])+')');
  const row=daily[i],tip=$('tip'),el=$('plot');
  tip.innerHTML='<b>'+row.label+'</b>'+['total','input','output','calls'].map(k=>'<div>'+(metricName[k]||'调用次数')+'<b>'+fmt(row[k])+'</b></div>').join('');
  tip.hidden=false;
  tip.style.left=el.offsetLeft+Math.max(0,Math.min(w-tip.offsetWidth,x(i)+(x(i)>w*.57?-tip.offsetWidth-10:12)))+'px';
  tip.style.top=el.offsetTop+Math.max(0,Math.min(el.clientHeight-tip.offsetHeight,y(values[i])-56))+'px';
}
$('plot').onpointermove=e=>{
  if(!series)return;
  const x=e.clientX-$('plot').getBoundingClientRect().left;
  showPoint(Math.round((x-series.L)/(series.w-series.L-series.R)*(daily.length-1)));
};
$('plot').onpointerleave=$('plot').onblur=()=>{$('tip').hidden=true;$('cursor')?.setAttribute('visibility','hidden');};
$('plot').onkeydown=e=>{if(series&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();showPoint(series.index+(e.key==='ArrowRight'?1:-1));}};
function color(key,dim){
  const known=dim==='business'?defaultGroups.indexOf(key):-1;
  const n=known<0?dims(raw.map(r=>r[dim])).indexOf(key)+(dim==='business'?5:0):known;
  return colorList[n%colorList.length];
}
function distribution(){
  const dim=$('split').value,el=$('distChart');
  $('distTitle').textContent=groupName[dim]+'占比';
  if(!overall.total){el.innerHTML='<div class="blank">暂无消耗数据</div>';return;}
  const all=group(filtered,dim);
  const groups=all.length>5?[...all.slice(0,4),{name:'其余 '+(all.length-4)+' 项',total:all.slice(4).reduce((v,g)=>v+g.total,0)}]:all;
  let offset=0,arcs='',legend='';
  groups.forEach((g,i)=>{
    const value=g.total*100/overall.total,space=groups.length===1?0:Math.min(.65,value*.15);
    const c=g.key?color(g.key,dim):'#aeb9cb';
    if(value)arcs+='<circle cx="60" cy="60" r="50" fill="none" pathLength="100" stroke="'+c+'" stroke-width="14" stroke-linecap="butt" stroke-dasharray="'+(value-space)+' '+(100-value+space)+'" stroke-dashoffset="'+(-offset)+'"><title>'+esc(g.name)+' '+fmt(g.total)+'</title></circle>';
    offset+=value;
    legend+='<button data-d="'+i+'" '+(!g.key?'disabled':'')+' title="'+esc(g.name)+' · '+fmt(g.total)+' Token"><i class="dot" style="background:'+c+'"></i><span>'+esc(g.name)+'</span><b>'+rate(g.total,overall.total)+'</b><small>'+fmt(g.total)+'</small></button>';
  });
  el.innerHTML='<div class="ring"><svg viewBox="0 0 120 120">'+arcs+'</svg><div class="center"><strong>'+all.length+'</strong>'+groupName[dim]+'类别</div></div><div class="legend '+(groups.length>4?'tall':'')+'">'+legend+'</div>';
  el.querySelectorAll('button').forEach(b=>b.onclick=()=>drill(dim,groups[+b.dataset.d]));
}
