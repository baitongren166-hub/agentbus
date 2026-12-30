// 只提取悬浮窗折叠态渲染，不启动客户端、真实服务或会话。
const src=require('fs').readFileSync(require('path').join(__dirname,'../ui/hud.js'),'utf8'),assert=require('node:assert/strict')
const S={running:[],agents:[],offices:[]}
const A=id=>({id,name:id,color:'x'}), crew=()=>[], activeFaces=()=>[],avatar=a=>a.id,esc=x=>x, troupe=()=>false, directSince=new Map(), newsHTML=()=>''
let showingOffice=true,rotation=0,officeMode=false,dock='top',aimed=''
const jobs=[],ball=false,soloFaces=()=>[],lastDone=()=>null
const AURA='',nowJob=()=>null,officeOf=()=>null,tip=()=>'',sessionDots=()=>'',faceCap=()=>5,ABFig={html:()=>''}
let view='avatar',front='',spread=false,lit={key:'',t:0}
const {getOffices,render}=eval(src.slice(src.indexOf('  const offices ='),src.indexOf('  let joinNote ='))+
  src.slice(src.indexOf('  function roomsHTML()'),src.indexOf('  const roomIds ='))+'\n({getOffices:offices,render:roomsHTML})')
const group=(id,owner,props={})=>({id,active:true,members:[owner],...props})
function add(agent,groups,attrs={}){
  S.agents.push({id:agent,...attrs})
  S.offices.push({id:agent,agent,name:agent,groups})
}
add("codex",[group("c1","codex",{live:true}),group("c2","codex",{live:true})])
add("gemini",[group("direct:gemini","gemini",{direct:true})])
assert.equal(getOffices().length,0,"a desktop turn and an open app are not evidence of a Bus office")
S.offices[0].groups.forEach(g=>g.joined=true)
assert.equal(getOffices().length,1,"two linked conversations belong to one lead")
assert.equal(getOffices()[0].groups.length,2)
S.offices[1].groups.push(group("g1","gemini",{dispatched:true}))
officeMode=getOffices().length>=2
assert.equal(officeMode,true)
assert.equal((render().join("").match(/data-office="codex"/g)||[]).length,1)
assert(!render().join("").includes('data-group="c1"'),"clicking a shared office should show both conversations")
for(const agent of ["opencode","zcode"]){
  add(agent,[group(agent+"-1",agent,{live:true,joined:true})])
  assert.equal((render().join("").match(/data-office="[^"]+"/g)||[]).length,S.offices.length)
}
add("disabled",[group("extra","disabled",{dispatched:true})],{sealed:true})
add("unrelated",[group("old","unrelated",{live:true,joined:true,active:false}),group("missing","unrelated",{joined:true})])
assert.equal(getOffices().length,4)
assert(!render().join("").includes('data-group="old"')&&!render().join("").includes('data-group="extra"'))
assert(render().join("").includes('data-group="g1"'),"single-group office retains direct navigation")
console.log("PASS personal chats, verified joins, dispatch, one roof per lead, four simultaneous offices")
