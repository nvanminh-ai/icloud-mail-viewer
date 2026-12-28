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
  try{
    const d=await call(i,token,{targets})
    if(d.disabled){state.textContent='Chưa cấu hình hộp thư này';return}
    state.textContent=d.rows.length+' thư khớp · Đã quét '+d.scanned+'/'+d.total+' thư'
    for(const row of d.rows){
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
    return true
  }catch(e){state.textContent=error(e);return false}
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
