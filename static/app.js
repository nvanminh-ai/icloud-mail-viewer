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
async function box(i,token,targets){
  const s=add(boxes,'section','')
  add(s,'h2','Hộp thư '+i)
  const state=add(s,'p','Đang kết nối…')
  let cursor,version,total,scanned=0,skipped=0,stopped=false
  const seen=new Set(), found=new Set()
  const stop=add(s,'button','Dừng quét')
  stop.onclick=()=>{stopped=true;stop.disabled=true;stop.textContent='Đang dừng…'}
  async function scan(){
   stopped=false
   stop.hidden=false
   stop.disabled=false
   stop.textContent='Dừng quét'
   more.hidden=true
   try{
    do{
     if(!s.isConnected)return false
     const d=await call(i,token,{targets,cursor,version})
     total??=d.total
     version=d.version
     cursor=d.cursor
     scanned+=d.scanned
     skipped+=d.skipped||0
     for(const row of d.rows){
      if(seen.has(row.uid))continue
      seen.add(row.uid)
      row.recipients.forEach(t=>found.add(t))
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
          const m=await call(i,token,{uid:row.uid,version:d.version})
          pre.textContent=(m.text||'Thư không có nội dung văn bản.')+(m.partial?'\n[Chỉ hiển thị phần đầu]':'')
        }catch(e){pre.textContent=error(e);pre.onclick=()=>pre.remove()}
        finally{b.disabled=false}
      }
    }
     state.textContent=seen.size+' thư khớp · Đã đọc '+scanned+'/'+total+' header'+(skipped?' · Bỏ qua '+skipped+' thư':'')
    }while(cursor&&!stopped&&!targets.every(t=>found.has(t)))
    more.hidden=!cursor
    if(cursor)state.textContent+=stopped?' · Đã dừng':' · Đã tìm thấy'
    return true
   }catch(e){state.textContent=error(e);more.hidden=false;return false}
   finally{stop.hidden=true}
  }
  const more=add(s,'button','Tiếp tục quét')
  more.onclick=()=>{clearTimeout(timer);auto.checked=false;found.clear();scan()}
  return scan()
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
    const results=await Promise.all([1,2].map(i=>box(i,token,targets)))
    status.textContent=(results.includes(false)?'Có lỗi · ':'Đã cập nhật · ')+new Date().toLocaleTimeString('vi-VN')
    if(!results.includes(true))auto.checked=false
  }finally{busy=submit.disabled=false;submit.textContent='Làm mới';schedule()}
}
