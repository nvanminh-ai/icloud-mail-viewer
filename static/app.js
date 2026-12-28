const $=s=>document.querySelector(s)
const form=$('form'), submit=$('button'), boxes=$('#boxes'), auto=$('#auto')
let timer, busy=false
function add(parent,tag,text){
  const el=document.createElement(tag)
  el.textContent=text
  parent.append(el)
  return el
}
async function call(i,token,data){
  const r=await fetch('/api/'+i,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify(data),signal:AbortSignal.timeout(25000)})
  const result=await r.json()
  if(!r.ok)throw Error(result.error||'Yêu cầu thất bại')
  return result
}
function error(e){
  return e.name==='TimeoutError'?'Quá 25 giây. Hãy thử lại.':e.name==='SyntaxError'?'Máy chủ chưa sẵn sàng.':e.message
}
function renderRow(s,token,row){
  const a=add(s,'article','')
  const b=add(a,'button',row.subject||'(Không có tiêu đề)')
  add(a,'p',row.sender+' → '+row.recipients.join(', ')+' · '+row.date)
  b.onclick=async()=>{
    const old=a.querySelector('pre')
    if(old){old.remove();return}
    clearTimeout(timer)
    auto.checked=false
    b.disabled=true
    const pre=add(a,'pre','Đang đọc…')
    try{
      const m=await call(row.box,token,{uid:row.uid,version:row.version})
      pre.textContent=(m.text||'Thư không có nội dung văn bản.')+(m.partial?'\n[Chỉ hiển thị phần đầu]':'')
    }catch(e){pre.textContent=error(e);pre.onclick=()=>pre.remove()}
    finally{b.disabled=false}
  }
}
async function searchAll(token,targets){
  const s=add(boxes,'section','')
  const state=add(s,'p','Đang tìm thư trên iCloud IMAP…')
  const outcomes=await Promise.allSettled([1,2].map(async i=>{
    const d=await call(i,token,{targets})
    return {box:i,version:d.version,total:d.total||0,rows:d.rows||[]}
  }))
  const ok=[], errs=[]
  for(const o of outcomes){
    if(o.status==='fulfilled')ok.push(o.value)
    else errs.push(error(o.reason))
  }
  if(!ok.length){
    state.textContent=errs[0]||'Không tìm được thư.'
    return false
  }
  const total=ok.reduce((sum,x)=>sum+x.total,0)
  const rows=ok.flatMap(x=>x.rows.map(r=>({...r,box:x.box,version:x.version})))
  rows.sort((a,b)=>(Date.parse(b.date)||0)-(Date.parse(a.date)||0)||Number(b.uid)-Number(a.uid))
  for(const row of rows)renderRow(s,token,row)
  state.textContent=(rows.length?`Tìm thấy ${rows.length} thư`:'Không tìm thấy thư khớp')+` · Tổng ${total} thư`
  return true
}
function schedule(){
  clearTimeout(timer)
  if(auto.checked&&!busy)timer=setTimeout(()=>form.requestSubmit(),30000)
}
auto.onchange=schedule
form.oninput=e=>{if(e.target!==auto){clearTimeout(timer);auto.checked=false}}
form.onsubmit=async e=>{
  e.preventDefault()
  if(busy)return
  clearTimeout(timer)
  const targets=[...new Set($('textarea').value.trim().toLowerCase().split(/[,\s]+/).filter(Boolean))]
  const token=$('[type=password]').value.trim()
  const status=$('#status')
  if(!token||!targets.length||targets.length>20||targets.some(t=>!/^\S+@[^@\s]+$/.test(t))){
    status.textContent='Kiểm tra địa chỉ và mã truy cập';return
  }
  boxes.replaceChildren()
  busy=submit.disabled=true
  status.textContent='Đang tra cứu…'
  try{
    const ok=await searchAll(token,targets)
    status.textContent=(ok?'Đã cập nhật · ':'Có lỗi · ')+new Date().toLocaleTimeString('vi-VN')
    if(!ok)auto.checked=false
  }finally{busy=submit.disabled=false;submit.textContent='Làm mới';schedule()}
}
