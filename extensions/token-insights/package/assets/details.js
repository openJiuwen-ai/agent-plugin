function drill(dim,g){
  if(!g?.key)return;
  state.view='session';state.sort='total';state.dir=-1;
  if(dim==='project')state.scope={dim,key:g.key};
  else $(dim).value=g.key;
  render();
}
function badge(s){return '<span class="badge"><i class="dot" style="background:'+color(s,'business')+'"></i><span title="'+esc(s)+'">'+esc(s)+'</span></span>';}
function columns(){
  return [['name',groupName[state.view],1],state.view==='session'?['business','所属业务',1]:['sessions','会话数'],
    ['calls','调用次数'],['input','输入'],['output','输出'],['total','Token 总量'],['share','占比']];
}
function table(){
  const cols=columns(),dim=state.view;
  activate('view','view',dim);
  $('scope').hidden=!(state.scope||state.undated);
  $('scope').innerHTML=state.scope||state.undated?'当前范围　'+esc([state.scope?.key,state.undated?'无时间戳的调用':''].filter(Boolean).join(' · '))+'　<button class="subtle" id="clearScope">取消限定 ×</button>':'';
  if($('clearScope'))$('clearScope').onclick=()=>{state.scope=null;state.undated=false;render();};
  $('head').innerHTML='<tr>'+cols.map(([k,label,left])=>'<th class="'+(left?'leftalign':'')+'" aria-sort="'+(state.sort===k?(state.dir===1?'ascending':'descending'):'none')+'"><button data-sort="'+k+'" class="'+(state.sort===k?'sorted':'')+'">'+label+(state.sort===k?(state.dir===1?' ↑':' ↓'):'')+'</button></th>').join('')+'</tr>';
  grouped=group(filtered,dim).map(g=>({...g,business:dim==='session'?index[g.key].business:'',sessions:g.sessionSet.size,share:g.total}));
  const k=state.sort;
  grouped.sort((a,b)=>state.dir*(typeof a[k]==='string'?alphabet(a[k],b[k]):a[k]-b[k])||alphabet(a.name,b.name));
  const n=Math.max(1,Math.ceil(grouped.length/state.size));
  state.page=Math.min(n,state.page);
  const start=(state.page-1)*state.size;
  $('rows').innerHTML=grouped.slice(start,start+state.size).map((g,i)=>{
    const title=dim==='business'?badge(g.name):esc(g.name);
    return '<tr data-row="'+(start+i)+'"><td><button class="cellTitle" title="'+esc(g.name)+'">'+title+
      (dim==='session'?'<small>'+esc(g.last?g.last.slice(0,16):'无时间戳')+' · '+esc(index[g.key].project)+'</small>':'')+
      '</button></td>'+(dim==='session'?'<td class="leftalign">'+badge(g.business)+'</td>':'<td>'+g.sessions+'</td>')+
      '<td>'+fmt(g.calls)+'</td><td>'+fmt(g.input)+'</td><td>'+fmt(g.output)+'</td><td class="sum">'+fmt(g.total)+'</td>'+
      '<td><div class="share"><span class="track"><i style="width:'+(overall.total?g.total/overall.total*100:0)+'%"></i></span><em>'+rate(g.total,overall.total)+'</em></div></td></tr>';
  }).join('');
  $('empty').hidden=grouped.length>0;
  $('count').textContent='共 '+fmt(grouped.length)+' '+(dim==='session'?'个会话':'项')+' · '+fmt(overall.calls)+' 次调用';
  $('pages').textContent=state.page+' / '+n;
  $('prev').disabled=state.page===1;$('nextPage').disabled=state.page>=n;
}
$('rows').onclick=e=>{
  const row=e.target.closest('tr');
  if(!row)return;
  const g=grouped[Number(row.dataset.row)];
  if(state.view==='session')showSession(g);
  else drill(state.view,g);
};
$('head').onclick=e=>{
  const k=e.target.closest('button')?.dataset.sort;
  if(k){state.dir=state.sort===k?-state.dir:(k==='name'||k==='business'?1:-1);state.sort=k;state.page=1;table();}
};
$('prev').onclick=()=>{state.page--;table();};
$('nextPage').onclick=()=>{state.page++;table();};
function modal(title,body){
  $('modalTitle').textContent=title;$('body').innerHTML=body;
  $('modal').showModal();$('modal').scrollTop=0;
}
$('close').onclick=()=>$('modal').close();
$('modal').onclick=e=>{if(e.target===$('modal')){
  const b=e.target.getBoundingClientRect();
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)$('modal').close();
}};
function showSession(g){
  const s=index[g.key],records=filtered.filter(r=>r.id===g.key);
  const undated=sum(records.filter(r=>!r.date));
  const models=group(records,'model');
  modal('会话用量','<h3>'+esc(s.title)+'</h3><p>'+esc(s.project)+' · 当前筛选内 '+fmt(g.calls)+' 次调用</p>'+
    '<div class="stats">'+[['Token 总量',fmt(g.total)],['缓存命中率',rate(g.read,g.observed)],['输入',fmt(g.input)],['输出',fmt(g.output)]].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('')+'</div>'+
    '<h3>调用归属</h3><div class="ratio"><i style="width:'+(g.total?g.main/g.total*100:0)+'%"></i></div>'+
    '<div class="bar"><span>主智能体　'+fmt(g.main)+'</span><span>协作智能体　'+fmt(g.others)+'</span></div>'+
    '<h3>模型用量</h3>'+models.map(m=>'<div class="bar"><span>'+esc(m.name)+'</span><b>'+fmt(m.total)+'</b></div>').join('')+
    '<small>缓存命中 '+fmt(g.read)+' / 已观测输入 '+fmt(g.observed)+(undated.calls?' · '+undated.calls+' 次无时间戳':'')+'</small>'+
    '<div class="rule"><label for="category"><b>所属业务</b></label><div class="bar"><input id="category" list="known" maxlength="28" autocomplete="off" value="'+esc(s.business)+'"><datalist id="known">'+dims([...defaultGroups,...raw.map(r=>r.business)]).map(name=>'<option value="'+esc(name)+'"></option>').join('')+'</datalist><button id="save" class="primary">保存分类</button></div>'+
    '<button class="subtle" id="auto">恢复自动分类 · '+esc(s.auto)+'</button><p><small>只修改本看板中的业务归类，适用于整个会话。WorkSwarm 原会话保持不变。</small></p><p id="saveError" role="alert"></p></div>');
  const save=async name=>{
    $('save').disabled=true;$('auto').disabled=true;
    try{
      const result=await request('business',{id:s.id,label:name});
      const newName=result.label||s.auto;
      data.sessions.find(item=>item.id===s.id).business=newName;
      $('modal').close();privacy();render();message('已归入「'+newName+'」');
    }catch(e){$('saveError').textContent=e.message;$('save').disabled=false;$('auto').disabled=false;}
  };
  $('save').onclick=()=>save($('category').value.trim());
  $('category').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)$('save').click();};
  $('auto').onclick=()=>save('');
}
$('method').onclick=()=>{
 const noDate=sum(raw.filter(r=>!r.date)),a=sum(raw);
 modal('统计口径','<h3>来自本机 WorkSwarm</h3><p>仅汇总当前保留的会话用量账本。现有 '+fmt(a.sessionSet.size)+' 个会话、'+fmt(a.calls)+' 次调用。已删除、未上报或没有账本的会话无法回溯。用量不等同于费用。</p>'+
 '<h3>每次调用只算一次</h3><p>总消耗 = 输入 + 输出。主智能体与协作智能体分别来自 main 和 others。输入包含缓存命中，命中率为有可靠记录的缓存读取量之和除以对应输入量之和。缺失字段不做估算。</p>'+
 '<h3>时间和模型</h3><p>按请求 ID 匹配 context.usage 事件，按电脑本地日期汇总。'+fmt(noDate.calls)+' 次调用共 '+fmt(noDate.total)+' Token 缺少时间戳，计入「全部」，不按会话结束日期补算。没有用量记录的日期在图中显示为零。没有模型记录的调用单列为「未标注模型」。</p>'+
 '<h3>自动分类</h3><p>按定时任务、团队协作、代码开发、日常对话的优先顺序归类。点会话行可以改为自己的业务名称。汇总行可下钻到会话。</p>'+
 '<h3>隐私与导出</h3><p>本机读取用量和会话元信息，不向模型发送请求。右上角眼睛按钮可隐藏会话标题及项目名，导出也沿用隐藏设置。CSV 覆盖当前筛选的所有记录，按会话、日期、模型、智能体汇总。</p>');
};
function csvField(v){
  let s=String(v??'');
  if(/^\s*[=+\-@＝＋－＠]/.test(s)) s="'"+s;
  return '"'+s.replaceAll('"','""')+'"';
}
$('download').onclick=()=>{
  const lines=[['本地日期','会话代号','会话','业务','项目','模型','智能体','调用次数','输入 Token','输出 Token','总 Token','缓存命中 Token','已观测输入 Token','部分上报次数']];
  for(const r of [...filtered].sort((a,b)=>b.date.localeCompare(a.date)||b.input-a.input)){
    lines.push([r.date||'无时间戳',r.id,r.title,r.business,r.project,r.model,roleName(r.role),r.calls,r.input,r.output,r.input+r.output,r.observed?r.read:'',r.observed||'',r.partial]);
  }
  const csv='\uFEFF'+lines.map(line=>line.map(csvField).join(',')).join('\r\n');
  const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  const el=document.createElement('a');el.href=url;el.download='WorkSwarm-Token-'+data.today+'.csv';
  document.body.append(el);el.click();el.remove();setTimeout(()=>URL.revokeObjectURL(url),2500);
};
$('period').onclick=e=>{
  const val=e.target.closest('button')?.dataset.period;
  if(val){state.period=val;state.undated=false;render();}
};
$('metric').onclick=e=>{if(e.target.dataset.key){state.metric=e.target.dataset.key;drawTrend();}};
$('view').onclick=e=>{
  const val=e.target.closest('button')?.dataset.view;
  if(val){state.view=val;state.page=1;state.sort='total';state.dir=-1;table();}
};
for(const k of ['business','model','role'])$(k).onchange=()=>render();
for(const k of ['from','to'])$(k).onchange=()=>{
  if(!$(k).value||!$(k).checkValidity()){$(k).value=data.today;}
  if($('from').value>$('to').value)$(k==='from'?'to':'from').value=$(k).value;
  render();
};
$('split').onchange=distribution;
$('query').oninput=()=>render();
$('refresh').onclick=()=>reload(true);
$('privacy').onclick=()=>{
  if(!data)return;
  state.private=!state.private;try{localStorage.setItem('hideNames',state.private?'y':'n')}catch{}
  state.scope=null;$('query').value='';privacy();render();
};
$('reset').onclick=$('clear').onclick=()=>{
  for(const id of ['query','role','model','business'])$(id).value='';
  state.period='all';state.undated=false;state.scope=null;state.metric='total';
  $('split').value='business';render();
};
new ResizeObserver(()=>{if(data&&!$('content').hidden)drawTrend();}).observe($('plot'));
setInterval(()=>{if(!document.hidden&&!$('modal').open)reload();},60000);
reload();
